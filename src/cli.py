"""Norma CLI — Semantic Processor Agent command-line interface.

Usage:
    norma run "list files in the current directory"
    norma run --skill code-reviewer "review the src/ directory"
    norma watch --interval 60
    norma skills list
    norma skills create "a skill that summarizes text files"
    norma skills add ./my-skill.yaml
    norma skills invoke code-reviewer "review src/tools/"
    norma skills delete old-skill
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

import click

# Force UTF-8 on Windows to avoid GBK encoding errors with emoji/CJK
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from src.config import settings
from src.skills.manager import SkillManager
from src.graph.builder import build_graph
from src.checkpoint import FileCheckpointSaver
from src.state import SemanticState
from langchain_core.messages import HumanMessage

# Fix Windows asyncio event loop issue
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def _setup(workspace: Path | None = None):
    """Initialize skill_manager and graph. Uses workspace override if given."""
    if workspace:
        # Patch settings for this session
        import src.config as cfg_module
        orig_ws = settings._data.get("workspace")
        settings._data["workspace"] = str(workspace.resolve())
    try:
        settings.resolved_workspace_root.mkdir(parents=True, exist_ok=True)
        skill_manager = SkillManager()
        skill_manager.init()
        checkpointer = FileCheckpointSaver(base_dir=settings.resolved_workspace_root / ".norma_checkpoints")
        graph = build_graph(skill_manager, checkpointer=checkpointer)
        return skill_manager, graph
    finally:
        if workspace:
            if orig_ws is not None:
                settings._data["workspace"] = orig_ws
            else:
                settings._data.pop("workspace", None)


def _extract_text_content(message) -> str:
    """Extract readable text from an AI message, skipping thinking/tool_use blocks."""
    content = message.content if hasattr(message, "content") else str(message)

    # String content — return directly
    if isinstance(content, str):
        return content

    # List of content blocks — only keep "text" type
    if isinstance(content, list):
        texts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    texts.append(block.get("text", ""))
                elif block.get("type") == "tool_use":
                    texts.append(f"[调用工具: {block.get('name', '?')}]")
            elif hasattr(block, "type"):
                if block.type == "text":
                    texts.append(block.text if hasattr(block, "text") else str(block))
                elif block.type == "tool_use":
                    name = block.name if hasattr(block, "name") else "?"
                    texts.append(f"[调用工具: {name}]")
        return "\n".join(texts) if texts else ""

    return str(content)


@click.group()
@click.version_option(version="1.0.0")
def cli():
    """Norma — Semantic Processor Agent."""


@cli.command()
@click.option("--interval", default=60, help="Heartbeat check interval in seconds")
@click.option("--heartbeat-file", default=None, help="Path to HEARTBEAT.md (default: project root)")
def watch(interval, heartbeat_file):
    """Start long-running mode with background heartbeat monitor.

    Periodically checks HEARTBEAT.md for pending tasks and executes them
    automatically. Press Ctrl+C to stop.
    """
    skill_manager, graph = _setup()

    from src.config import settings as cfg
    from src.heartbeat import Heartbeater

    if heartbeat_file:
        hb_path = Path(heartbeat_file).resolve()
    else:
        # Default to project root / HEARTBEAT.md
        from pathlib import Path as _PP
        _proj_root = _PP(__file__).resolve().parent.parent
        hb_path = _proj_root / "HEARTBEAT.md"

    hb = Heartbeater(hb_path, interval, skill_manager, graph)
    hb.start()

    import time
    print(f"Heartbeat started — watching {hb_path} every {interval}s. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        hb.stop()
        print("Heartbeat stopped.")


def _style(text: str, color: str = "") -> str:
    """Apply click style if available."""
    colors = {"dim": "white", "green": "green", "blue": "blue",
              "yellow": "yellow", "red": "red", "cyan": "cyan"}
    c = colors.get(color, "")
    if c:
        return click.style(text, fg=c)
    return text


@cli.command()
@click.argument("message")
@click.option("--skill", "-s", default=None, help="Skill name to invoke")
@click.option("--conversation-id", "-c", default="cli-default", help="Conversation thread ID")
@click.option("--workspace", "-w", default=None, type=click.Path(exists=True),
              help="Working directory (workspace root). Default: project root/workspace")
def run(message, skill, conversation_id, workspace):
    """Send a message to the agent and get a response (streaming)."""
    ws = Path(workspace) if workspace else None
    skill_manager, graph = _setup(workspace=ws)

    async def _stream():
        config = {"configurable": {"thread_id": conversation_id}, "recursion_limit": 50}
        initial = {"messages": [HumanMessage(content=message)]}
        if skill:
            initial["intent"] = "use_skill"
            initial["active_skill"] = skill

        current_node = ""
        tool_count = 0
        streamed_text = False

        async for event in graph.astream_events(initial, config, version="v2"):
            kind = event.get("event", "")

            # --- Node transitions ---
            if kind == "on_chain_start":
                node_name = event.get("name", "")
                if node_name in ("classify_intent", "load_skill", "prepare_tool_context",
                                 "skill_creator", "add_skill", "agent", "tool_executor"):
                    current_node = node_name
                    labels = {
                        "classify_intent": "分析意图",
                        "load_skill": "加载技能",
                        "prepare_tool_context": "准备工具",
                        "agent": "思考中",
                        "tool_executor": "执行工具",
                        "skill_creator": "创建技能",
                        "add_skill": "注册技能",
                    }
                    label = labels.get(node_name, node_name)
                    click.echo(_style(f"\n◆ {label}", "cyan"), err=True)
                    streamed_text = False

            # --- LLM streaming text ---
            if kind == "on_chat_model_stream":
                chunk = event.get("data", {}).get("chunk")
                if chunk is None:
                    continue
                content = getattr(chunk, "content", None)

                if isinstance(content, str) and content.strip():
                    streamed_text = True
                    click.echo(content, nl=False)
                elif isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict):
                            if block.get("type") == "text" and block.get("text"):
                                streamed_text = True
                                click.echo(block["text"], nl=False)
                            elif block.get("type") == "text_delta" and block.get("text"):
                                streamed_text = True
                                click.echo(block["text"], nl=False)
                        elif hasattr(block, "type") and block.type == "text":
                            streamed_text = True
                            click.echo(getattr(block, "text", ""), nl=False)

            # --- Non-streaming text fallback: agent node ---
            if not streamed_text and kind == "on_chain_end" and event.get("name") == "agent":
                output = event.get("data", {}).get("output")
                if output and isinstance(output, dict):
                    messages = output.get("messages", [])
                    for m in messages:
                        if hasattr(m, "type") and m.type == "ai":
                            content = m.content if hasattr(m, "content") else ""
                            if isinstance(content, list):
                                for block in content:
                                    t = block.get("text") if isinstance(block, dict) else getattr(block, "text", None)
                                    if t:
                                        click.echo(t)
                            elif isinstance(content, str) and not content.startswith("[调用工具"):
                                click.echo(content)

            # --- Terminal node output: add_skill, skill_creator ---
            if kind == "on_chain_end" and event.get("name") in ("add_skill", "skill_creator"):
                output = event.get("data", {}).get("output")
                if output and isinstance(output, dict):
                    messages = output.get("messages", [])
                    for m in messages:
                        text = _extract_text_content(m)
                        if text:
                            click.echo(f"\n{text}")

            # --- Tool call start ---
            if kind == "on_tool_start":
                tool_count += 1
                tool_name = event.get("name", "?")
                tool_input = event.get("data", {}).get("input", {})
                if tool_input:
                    first_key = list(tool_input.keys())[0] if tool_input else ""
                    first_val = str(tool_input.get(first_key, ""))[:60]
                    click.echo(_style(
                        f"\n  ⚙ #{tool_count} {tool_name}({first_key}={first_val})",
                        "yellow"), err=True)
                else:
                    click.echo(_style(f"\n  ⚙ #{tool_count} {tool_name}()", "yellow"), err=True)

            # --- Tool call end ---
            if kind == "on_tool_end":
                output = event.get("data", {}).get("output")
                preview = ""
                if hasattr(output, "content"):
                    preview = str(output.content)
                elif isinstance(output, str):
                    preview = output
                preview = preview[:120].replace("\n", " ").strip()
                if preview:
                    click.echo(_style(f"    → {preview}", "dim"), err=True)

        click.echo(err=True)

    asyncio.run(_stream())


@cli.group()
def config():
    """Manage Norma configuration."""


@config.command("setup")
def config_setup():
    """Interactive setup — configure API key, model, and other settings."""
    from src.config import settings as cfg

    click.echo("=== Norma Setup ===\n")

    current = {
        "api_key": cfg.anthropic_api_key,
        "base_url": cfg.anthropic_base_url,
        "tavily_api_key": cfg.tavily_api_key,
        "model": cfg.model_name,
        "classifier_model": cfg.classifier_model_name,
    }

    api_key = click.prompt(
        "API key (Anthropic-compatible)",
        default=current["api_key"] or "",
        show_default=False,
    )
    base_url = click.prompt(
        "Base URL (leave empty for Anthropic official)",
        default=current["base_url"] or "",
        show_default=False,
    )
    model = click.prompt(
        "Model name",
        default=current["model"],
    )
    classifier = click.prompt(
        "Classifier model (smaller/faster)",
        default=current["classifier_model"] or model,
    )
    tavily = click.prompt(
        "Tavily API key (for web search, optional)",
        default=current["tavily_api_key"] or "",
        show_default=False,
    )

    updates = {"api_key": api_key, "model": model, "classifier_model": classifier}
    if base_url:
        updates["base_url"] = base_url
    if tavily:
        updates["tavily_api_key"] = tavily

    path = cfg.save_config(updates)
    click.echo(f"\nConfiguration saved to {path}")


@config.command("set")
@click.argument("key")
@click.argument("value")
def config_set(key, value):
    """Set a config value. Keys: api_key, base_url, model, classifier_model, tavily_api_key, workspace, skills_dir"""
    from src.config import settings as cfg

    valid = {"api_key", "base_url", "model", "classifier_model", "tavily_api_key", "workspace", "skills_dir"}
    if key not in valid:
        click.echo(f"Invalid key: {key}. Valid keys: {', '.join(sorted(valid))}")
        sys.exit(1)

    path = cfg.save_config({key: value})
    click.echo(f"Set {key} = {value}")
    click.echo(f"Saved to {path}")


@config.command("show")
def config_show():
    """Show current configuration (secrets masked)."""
    from src.config import settings as cfg

    all_config = cfg.get_all()
    for key, val in all_config.items():
        if key in ("api_key", "tavily_api_key") and val:
            val = val[:8] + "..." + val[-4:] if len(val) > 16 else "***"
        click.echo(f"  {key}: {val or '(not set)'}")


@config.command("path")
def config_path():
    """Show config file path."""
    from src.config import settings as cfg

    click.echo(cfg.config_path)


@cli.group()
def skills():
    """Manage skills."""


@skills.command("list")
def skills_list():
    """List all available skills."""
    skill_manager, _ = _setup()
    all_skills = skill_manager.list_skills()
    if not all_skills:
        click.echo("No skills available.")
        return
    for s in all_skills:
        code_marker = " [code]" if s.code else ""
        click.echo(f"  {s.name}{code_marker}")
        click.echo(f"    {s.description}")
        click.echo(f"    tools: {', '.join(s.tools) if s.tools else '(none)'}")
        click.echo()


@skills.command("create")
@click.argument("description")
def skills_create(description):
    """Create a new skill from a description."""
    skill_manager, graph = _setup()

    async def _create():
        initial: SemanticState = {
            "messages": [HumanMessage(content=f"Create a skill that does: {description}")],
            "intent": "create_skill",
            "active_skill": "",
            "active_tools": [],
            "skill_instructions": "",
            "conversation_id": "cli-create",
        }
        config = {"configurable": {"thread_id": "cli-create"}}
        result = await graph.ainvoke(initial, config)
        messages = result.get("messages", [])
        for m in messages:
            if m.type == "ai" and m.content:
                text = _extract_text_content(m)
                if text:
                    click.echo(text)

    asyncio.run(_create())


@skills.command("add")
@click.argument("path", type=click.Path(exists=True))
def skills_add(path):
    """Add an existing skill file or directory."""
    skill_manager, _ = _setup()
    p = Path(path)

    try:
        skill = skill_manager.import_skill_from_path(p)
        click.echo(f"Imported skill: {skill.name}")
        click.echo(f"  Description: {skill.description}")
        click.echo(f"  Tools: {', '.join(skill.tools) if skill.tools else '(none)'}")
    except Exception as e:
        click.echo(f"Error: {e}")
        sys.exit(1)


@skills.command("invoke")
@click.argument("name")
@click.argument("message")
def skills_invoke(name, message):
    """Invoke a skill with a message."""
    skill_manager, graph = _setup()

    try:
        skill_manager.get_skill(name)
    except KeyError:
        click.echo(f"Error: skill '{name}' not found. Available: {[s.name for s in skill_manager.list_skills()]}")
        sys.exit(1)

    async def _invoke():
        initial: SemanticState = {
            "messages": [HumanMessage(content=message)],
            "intent": "use_skill",
            "active_skill": name,
            "active_tools": [],
            "skill_instructions": "",
            "conversation_id": "cli-invoke",
        }
        config = {"configurable": {"thread_id": "cli-invoke"}}
        result = await graph.ainvoke(initial, config)
        messages = result.get("messages", [])
        for m in messages:
            if m.type == "ai" and m.content:
                text = _extract_text_content(m)
                if text:
                    click.echo(text)

    asyncio.run(_invoke())


@skills.command("delete")
@click.argument("name")
@click.confirmation_option(prompt="Are you sure you want to delete this skill?")
def skills_delete(name):
    """Delete a skill."""
    skill_manager, _ = _setup()
    try:
        skill_manager.delete_skill(name)
        click.echo(f"Deleted skill: {name}")
    except KeyError:
        click.echo(f"Error: skill '{name}' not found")
        sys.exit(1)


if __name__ == "__main__":
    cli()
