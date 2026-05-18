from __future__ import annotations

import json
import logging
from typing import Any

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langgraph.types import Command

from src.config import settings
from src.state import SemanticState
from src.skills.manager import SkillManager
from src.tools.registry import get_all_tools, get_tools_by_names, list_tool_names

logger = logging.getLogger(__name__)

CLASSIFIER_SYSTEM_PROMPT = """You are an intent classifier for a semantic processor agent. Analyze the user message and classify it into exactly one intent.

Available skills:
{skills_list}

Available atomic tools: {tools_list}

Intent definitions:
- "tool_call": User wants to directly use atomic tools (read/write files, execute commands, web search, git clone). Choose this ONLY when the user explicitly asks to perform a concrete action that requires tools, AND the request does NOT match add_skill.
- "use_skill": User wants to invoke an existing skill by name. Specify the skill name.
  Available skills: {skills_list}
- "create_skill": User wants to create a brand new skill from a description (e.g. "帮我创建一个XX skill", "create a skill that...").
- "add_skill": User wants to import/register/install an existing skill from a file path or directory. Keywords include: 添加skill, 导入skill, 注册skill, 加到skills库, add skill, import skill, install skill. If the message contains a file/directory path AND mentions adding/importing/registering a skill, it MUST be add_skill, NOT tool_call.
- "chat": User is just chatting or asking a question that needs neither tools nor skills.

Key distinction: If the user provides a PATH and wants to ADD/IMPORT/REGISTER it → use "add_skill". If the user wants to USE tools directly → use "tool_call".

Respond in JSON format:
{{"intent": "<intent>", "skill_name": "<skill name if use_skill, otherwise null>", "reasoning": "<brief reasoning>"}}"""


def _make_chat_anthropic(**kwargs):
    base_kwargs = {
        "api_key": settings.anthropic_api_key,
        "temperature": 0,
    }
    if settings.anthropic_base_url:
        base_kwargs["base_url"] = settings.anthropic_base_url
    base_kwargs.update(kwargs)
    return ChatAnthropic(**base_kwargs)


def _make_classifier():
    return _make_chat_anthropic(
        model=settings.classifier_model_name,
        max_tokens=256,
    )


def _make_agent_model(tools: list):
    return _make_chat_anthropic(
        model=settings.model_name,
    ).bind_tools(tools)


def _make_creator_model():
    return _make_chat_anthropic(
        model=settings.model_name,
        max_tokens=4096,
    )


def make_nodes(skill_manager: SkillManager):
    classifier = _make_classifier()
    creator = _make_creator_model()

    async def classify_intent_node(state: SemanticState) -> dict[str, Any]:
        skills = skill_manager.list_skills()
        skills_list = ", ".join(s.name for s in skills) if skills else "(none)"
        tools_list = ", ".join(list_tool_names())

        prompt = CLASSIFIER_SYSTEM_PROMPT.format(
            skills_list=skills_list,
            tools_list=tools_list,
        )
        # Include conversation context (last 3 exchanges) for better classification
        history = state.get("messages", [])
        if history:
            recent = history[-6:] if len(history) > 6 else history
            messages = [SystemMessage(content=prompt)] + list(recent)
        else:
            messages = [SystemMessage(content=prompt)]

        # Merge ALL system messages into one at the start (MiniMax requirement)
        sys_texts: list[str] = []
        non_sys: list = []
        for m in messages:
            if isinstance(m, SystemMessage):
                sys_texts.append(str(m.content))
            else:
                non_sys.append(m)
        messages = [SystemMessage(content="\n\n".join(sys_texts))] + non_sys

        try:
            response = await classifier.ainvoke(messages)
            content = response.content if hasattr(response, "content") else str(response)
        except Exception as e:
            logger.error("Classifier LLM call failed: %s", e)
            return {
                "intent": "chat",
                "messages": [AIMessage(content=(
                    f"抱歉，处理您的请求时遇到了问题（分类器错误）：{e}。"
                    "我将改用直接对话模式，请告诉我您需要什么帮助。"
                ))],
            }

        intent = "chat"
        skill_name = ""
        content_str = str(content).strip()

        # Try JSON parsing first
        try:
            # Strip code fences
            if "```" in content_str:
                parts = content_str.split("```")
                content_str = parts[1] if len(parts) > 1 else content_str
                if content_str.startswith("json"):
                    content_str = content_str[4:]
            data = json.loads(content_str)
            intent = data.get("intent", "chat")
            skill_name = data.get("skill_name", "")
        except (json.JSONDecodeError, ValueError):
            # Fallback: extract intent from JSON-like patterns in the response
            import re
            match = re.search(r'"intent"\s*:\s*"(\w+)"', content_str)
            if match:
                intent = match.group(1)
            # Otherwise default to chat — safer than misclassifying

        # Validate intent is one of the known values
        if intent not in ("tool_call", "use_skill", "create_skill", "add_skill", "chat"):
            intent = "chat"

        logger.info("Classified intent: %s, skill: %s", intent, skill_name)
        return {
            "intent": intent,
            "active_skill": skill_name,
        }

    async def prepare_tool_context_node(state: SemanticState) -> dict[str, Any]:
        return {
            "active_tools": list_tool_names(),
            "skill_instructions": "",
            "active_skill": "",
        }

    async def load_skill_node(state: SemanticState) -> dict[str, Any]:
        import re
        skill_name = state.get("active_skill", "")

        if not skill_name:
            # Check for [SWITCH_SKILL: name] marker from agent output
            messages = state.get("messages", [])
            for m in reversed(messages):
                if hasattr(m, "content") and m.content:
                    match = re.search(r"\[SWITCH_SKILL:\s*([a-z0-9_-]+)\]", str(m.content))
                    if match:
                        skill_name = match.group(1)
                        break

        if not skill_name:
            messages = state.get("messages", [])
            last_msg = messages[-1] if messages else None
            content = str(last_msg.content) if last_msg else ""
            available = {s.name for s in skill_manager.list_skills()}
            for name in available:
                if name.lower() in content.lower():
                    skill_name = name
                    break

        if not skill_name:
            return {
                "intent": "chat",
                "messages": [AIMessage(content="Which skill would you like to use? Available: " +
                    ", ".join(s.name for s in skill_manager.list_skills()))],
            }

        # Skip if skill is already loaded (avoids duplicate SWITCH_SKILL loops)
        prev_skill = state.get("active_skill", "")
        if prev_skill == skill_name:
            logger.info("Skill '%s' already loaded, skipping duplicate load", skill_name)
            return {
                "messages": [SystemMessage(content=(
                    f"Skill '{skill_name}' is already active. Continue with the current task."
                ))],
            }

        # Unload previous skill tools before loading new ones
        if prev_skill and prev_skill != skill_name:
            skill_manager.unload_skill_tools(prev_skill)

        try:
            tool_objects, instructions = skill_manager.load_skill_tools(skill_name)
        except Exception as e:
            return {
                "intent": "chat",
                "messages": [AIMessage(content=f"加载技能 '{skill_name}' 时出错：{e}。请重试或换用其他技能。")],
            }

        tool_names = [t.name for t in tool_objects]
        logger.info("Loaded skill '%s' with tools: %s", skill_name, tool_names)

        # Track skill usage
        skill_stack = list(state.get("skill_stack", [])) + [skill_name]

        return {
            "active_skill": skill_name,
            "active_tools": tool_names,
            "skill_instructions": instructions,
            "skill_stack": skill_stack,
            "messages": [SystemMessage(content=instructions)],
        }

    async def agent_node(state: SemanticState) -> dict[str, Any]:
        active_tool_names = state.get("active_tools", [])
        skill_name = state.get("active_skill", "")
        tool_objects = get_tools_by_names(active_tool_names) if active_tool_names else []
        model = _make_agent_model(tool_objects)

        # Build skills context for the system prompt
        all_skills = skill_manager.list_skills()
        if all_skills:
            skills_desc = "\n".join(
                f"  - {s.name}: {s.description}" for s in all_skills
            )
            skills_context = (
                f"Installed Norma skills (use [SWITCH_SKILL: name] to switch):\n{skills_desc}\n"
            )
        else:
            skills_context = "No Norma skills are currently installed. Users can create or add skills.\n"

        import platform
        system_prompt = (
            "You are a semantic processor agent. "
            f"Running on {platform.system()} ({'PowerShell' if platform.system() == 'Windows' else 'bash'}). "
            "Use write_file to create files instead of shell redirection/heredoc. "
            "On Windows, use PowerShell commands; on Unix, use bash commands. "
        )
        if skill_name:
            system_prompt += (
                f"You are currently using the '{skill_name}' skill. "
                f"If you determine that completing the user's request requires a different skill, "
                f"include [SWITCH_SKILL: skill_name] in your response to switch. "
                f"Do NOT use [SWITCH_SKILL] if the current skill is sufficient. "
                f"Skills already used in this conversation: {state.get('skill_stack', [])}. "
            )
        else:
            system_prompt += (
                "You have no active skill loaded. You can answer directly or suggest a skill to use. "
            )

        # Always include the skills context
        system_prompt += skills_context

        messages = [SystemMessage(content=system_prompt)] + list(state.get("messages", []))

        # Merge ALL system messages into one at the start. Providers like MiniMax
        # reject non-consecutive system messages.
        sys_texts: list[str] = []
        non_sys: list = []
        for m in messages:
            if isinstance(m, SystemMessage):
                sys_texts.append(str(m.content))
            else:
                non_sys.append(m)
        messages = [SystemMessage(content="\n\n".join(sys_texts))] + non_sys

        try:
            response = await model.ainvoke(messages)
        except Exception as e:
            logger.error("Agent LLM call failed: %s", e)
            return {
                "messages": [AIMessage(content=(
                    f"处理请求时遇到问题：{e}\n"
                    f"请重试或尝试其他方式提出您的请求。"
                ))],
            }
        return {"messages": [response]}

    async def skill_creator_node(state: SemanticState) -> dict[str, Any]:
        messages = state.get("messages", [])
        user_message = ""
        for m in reversed(messages):
            if isinstance(m, HumanMessage):
                user_message = str(m.content)
                break

        tools_list = ", ".join(list_tool_names())
        skills_list = ", ".join(s.name for s in skill_manager.list_skills())

        prompt = f"""You are a skill designer for a semantic processor agent. Create a complete skill definition based on the user's request.

Available atomic tools: {tools_list}
Existing skills (for reference): {skills_list}

A skill definition is a YAML file with the following structure:

```yaml
name: <lowercase-hyphenated-name>
description: <one-line description of what the skill does>
version: "1.0.0"
tools:
  - <tool_name_1>
  - <tool_name_2>
instructions: |
  <detailed system prompt for the agent when using this skill>
code: |
  <optional Python code defining custom @tool functions>
```

Guidelines:
- The `name` must be lowercase, using only letters, numbers, hyphens, and underscores.
- The `description` is a short summary shown in skill listings.
- `tools` lists which atomic tools the skill can access. Choose only relevant ones.
- `instructions` is the system prompt the agent follows when the skill is active. Make it detailed and actionable.
- `code` is OPTIONAL. Only include it if the skill needs custom Python functions. If included, the code must:
  - Use the `@tool` decorator from `langchain_core.tools` to define tools
  - Export tools via `__export_tools__ = [tool_func1, tool_func2]`
  - Only use standard library or the allowed imports (json, csv, math, statistics, collections, itertools, functools, datetime, re)
  - NOT use eval, exec, __import__, open (use the read_file/write_file tools instead)
  - NOT make network calls or spawn processes (use execute_shell or web_search tools instead)

User request: {user_message}

Output ONLY the YAML content, no other text. Start with the YAML directly."""

        try:
            response = await creator.ainvoke([HumanMessage(content=prompt)])
            content = str(response.content) if hasattr(response, "content") else str(response)
        except Exception as e:
            logger.error("Skill creator LLM call failed: %s", e)
            return {
                "messages": [AIMessage(content=f"创建技能时出错：{e}")],
            }

        yaml_content = content.strip()
        if "```yaml" in yaml_content:
            yaml_content = yaml_content.split("```yaml")[1].split("```")[0].strip()
        elif "```" in yaml_content:
            yaml_content = yaml_content.split("```")[1].split("```")[0].strip()

        # Fix literal \n escape sequences (some models output these instead of real newlines)
        if "\\n" in yaml_content and yaml_content.count("\n") < 3:
            yaml_content = yaml_content.replace("\\n", "\n")

        try:
            skill = skill_manager.save_skill_from_text(yaml_content, format="yaml")
            return {
                "messages": [AIMessage(content=(
                    f"Skill '{skill.name}' created successfully!\n"
                    f"Description: {skill.description}\n"
                    f"Tools: {', '.join(skill.tools) if skill.tools else '(none)'}\n"
                    f"Has custom code: {'yes' if skill.code else 'no'}\n"
                    f"File: {skill_manager.skills_dir / f'{skill.name}.yaml'}"
                ))],
            }
        except Exception as e:
            return {
                "messages": [AIMessage(content=f"Failed to create skill: {e}\n\nGenerated content:\n```yaml\n{yaml_content}\n```")],
            }

    async def add_skill_node(state: SemanticState) -> dict[str, Any]:
        import re
        from pathlib import Path as _Path

        messages = state.get("messages", [])
        user_message = ""
        for m in reversed(messages):
            if isinstance(m, HumanMessage):
                user_message = str(m.content)
                break

        # Detect file/directory paths in the user message.
        # Match Windows absolute paths: drive letter + colon + backslash + components.
        # Components exclude: \, /, :, *, ?, ", <, >, |, whitespace, and CJK characters.
        # CJK ranges stop the match at Chinese/Japanese/Korean text.
        path_pattern = re.compile(
            r'([A-Za-z]:[\\/](?:[^\\/:*?"<>|\s一-鿿　-〿＀-￯]+[\\/])*'
            r'[^\\/:*?"<>|\s一-鿿　-〿＀-￯]+)'
        )
        raw_matches = path_pattern.findall(user_message)
        # If strict pattern fails, try allowing spaces in components
        if not raw_matches:
            path_pattern_broad = re.compile(
                r'([A-Za-z]:[\\/](?:[^\\/:*?"<>|一-鿿　-〿＀-￯]+[\\/])*'
                r'[^\\/:*?"<>|一-鿿　-〿＀-￯]+)'
            )
            raw_matches = path_pattern_broad.findall(user_message)

        path_matches = [p.strip() for p in raw_matches if len(p.strip()) > 3]

        # Filter to paths that actually exist
        existing_paths = []
        for p_str in path_matches:
            candidate = _Path(p_str.strip())
            if candidate.exists():
                existing_paths.append(candidate)

        if existing_paths:
            errors = []
            imported = []
            for path in existing_paths:
                try:
                    skill = skill_manager.import_skill_from_path(path)
                    imported.append(skill)
                except Exception as e:
                    errors.append(f"{path}: {e}")

            if imported:
                lines = [f"Imported {len(imported)} skill(s):"]
                for s in imported:
                    lines.append(f"  - {s.name}: {s.description}")
                if errors:
                    lines.append(f"Warnings: {'; '.join(errors)}")
                return {"messages": [AIMessage(content="\n".join(lines))]}

            if errors:
                # Paths were found but none imported — fall through to YAML parsing
                logger.warning("add_skill path import failed: %s", errors)

        # Fall back to parsing the message as YAML content
        yaml_content = user_message
        if "```yaml" in user_message:
            yaml_content = user_message.split("```yaml")[1].split("```")[0].strip()
        elif "```" in user_message:
            yaml_content = user_message.split("```")[1].split("```")[0].strip()

        try:
            skill = skill_manager.save_skill_from_text(yaml_content, format="yaml")
            return {
                "messages": [AIMessage(content=f"Skill '{skill.name}' registered successfully. Use it with: invoke the {skill.name} skill")],
            }
        except Exception as e:
            return {
                "messages": [AIMessage(content=f"Failed to register skill: {e}")],
            }

    return {
        "classify_intent": classify_intent_node,
        "prepare_tool_context": prepare_tool_context_node,
        "load_skill": load_skill_node,
        "agent": agent_node,
        "skill_creator": skill_creator_node,
        "add_skill": add_skill_node,
    }
