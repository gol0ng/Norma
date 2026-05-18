from __future__ import annotations

import re
from typing import Literal

from src.state import SemanticState


def route_after_classify(state: SemanticState) -> Literal[
    "prepare_tool_context", "load_skill", "skill_creator", "add_skill", "agent"
]:
    intent = state.get("intent", "chat")
    mapping = {
        "tool_call": "prepare_tool_context",
        "use_skill": "load_skill",
        "create_skill": "skill_creator",
        "add_skill": "add_skill",
        "chat": "agent",
    }
    return mapping.get(intent, "agent")  # type: ignore[return-value]


def route_after_agent(state: SemanticState) -> Literal["tool_executor", "load_skill", "__end__"]:
    messages = state.get("messages", [])
    if not messages:
        return "__end__"

    last = messages[-1]

    # Agent wants to call tools -> execute them
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "tool_executor"

    # Check for explicit skill-switch marker: [SWITCH_SKILL: skill_name]
    if hasattr(last, "content") and last.content:
        match = re.search(r"\[SWITCH_SKILL:\s*([a-z0-9_-]+)\]", str(last.content))
        if match:
            return "load_skill"

    return "__end__"


def route_after_tool(state: SemanticState) -> Literal["agent", "classify_intent"]:
    """After tool execution, either continue the agent loop or re-classify intent.

    If the last tool result indicates the current skill is insufficient (e.g.,
    tool returned an error that suggests a different approach), re-classify.
    """
    messages = state.get("messages", [])
    if not messages:
        return "agent"

    last = messages[-1]

    # Check if last AI message (before tool result) requested a skill switch
    if len(messages) >= 2:
        prev_ai = messages[-2]
        if hasattr(prev_ai, "content") and prev_ai.content:
            if re.search(r"\[SWITCH_SKILL:\s*([a-z0-9_-]+)\]", str(prev_ai.content)):
                return "classify_intent"

    return "agent"
