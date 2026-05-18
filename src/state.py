from typing import Annotated, TypedDict
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage


class SemanticState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    intent: str
    active_skill: str
    active_tools: list[str]
    skill_instructions: str
    conversation_id: str
    skill_stack: list[str]  # tracks skills used so far, allows multi-skill composition
