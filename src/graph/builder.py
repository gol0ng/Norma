from __future__ import annotations

from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.memory import MemorySaver

from src.state import SemanticState
from src.checkpoint import FileCheckpointSaver

# Singleton — persists conversations across CLI invocations
_checkpointer = FileCheckpointSaver()
from src.skills.manager import SkillManager
from src.tools.registry import get_all_tools
from src.graph.router import route_after_classify, route_after_agent, route_after_tool
from src.graph.nodes import make_nodes


def build_graph(skill_manager: SkillManager, checkpointer=None):
    all_tools = get_all_tools()
    tool_node = ToolNode(all_tools)
    nodes = make_nodes(skill_manager)

    graph = StateGraph(SemanticState)

    graph.add_node("classify_intent", nodes["classify_intent"])
    graph.add_node("prepare_tool_context", nodes["prepare_tool_context"])
    graph.add_node("load_skill", nodes["load_skill"])
    graph.add_node("agent", nodes["agent"])
    graph.add_node("tool_executor", tool_node)
    graph.add_node("skill_creator", nodes["skill_creator"])
    graph.add_node("add_skill", nodes["add_skill"])

    # Entry: always classify first
    graph.add_edge(START, "classify_intent")

    # After classify: route to the right context node
    graph.add_conditional_edges(
        "classify_intent",
        route_after_classify,
        {
            "prepare_tool_context": "prepare_tool_context",
            "load_skill": "load_skill",
            "skill_creator": "skill_creator",
            "add_skill": "add_skill",
            "agent": "agent",
        },
    )

    # Context nodes feed into agent
    graph.add_edge("prepare_tool_context", "agent")
    graph.add_edge("load_skill", "agent")

    # Agent node: either call tools, switch skill, or end
    graph.add_conditional_edges(
        "agent",
        route_after_agent,
        {
            "tool_executor": "tool_executor",
            "load_skill": "load_skill",      # NEW: skill switch mid-conversation
            "__end__": END,
        },
    )

    # Tool executor: either continue loop or re-classify for skill switch
    graph.add_conditional_edges(
        "tool_executor",
        route_after_tool,
        {
            "agent": "agent",
            "classify_intent": "classify_intent",  # NEW: re-evaluate intent after tool use
        },
    )

    # Terminal nodes
    graph.add_edge("skill_creator", END)
    graph.add_edge("add_skill", END)

    checkpointer = checkpointer or _checkpointer
    return graph.compile(checkpointer=checkpointer)
