from __future__ import annotations

import logging
from fastapi import APIRouter, Request, HTTPException
from langchain_core.messages import HumanMessage

from src.api.models import (
    InvokeRequest,
    InvokeResponse,
    SkillSummary,
    CreateSkillRequest,
    CreateSkillResponse,
    AddSkillRequest,
    AddSkillResponse,
    InvokeSkillRequest,
    InvokeSkillResponse,
    ErrorResponse,
    HealthResponse,
)
from src.state import SemanticState

logger = logging.getLogger(__name__)
router = APIRouter()


def _get_graph(request: Request):
    return request.app.state.graph


def _get_skill_manager(request: Request):
    return request.app.state.skill_manager


def _skill_to_summary(skill) -> SkillSummary:
    return SkillSummary(
        name=skill.name,
        description=skill.description,
        version=skill.version,
        tools=skill.tools,
        has_code=skill.code is not None,
    )


@router.post("/invoke", response_model=InvokeResponse, responses={500: {"model": ErrorResponse}})
async def invoke_endpoint(req: InvokeRequest, request: Request):
    graph = _get_graph(request)
    skill_manager = _get_skill_manager(request)

    config = {"configurable": {"thread_id": req.conversation_id}, "recursion_limit": 50}
    initial_state: SemanticState = {
        "messages": [HumanMessage(content=req.message)],
        "intent": "",
        "active_skill": "",
        "active_tools": [],
        "skill_instructions": "",
        "conversation_id": req.conversation_id,
        "skill_stack": [],
    }

    try:
        result = await graph.ainvoke(initial_state, config)
        messages = result.get("messages", [])
        last_ai = ""
        for m in reversed(messages):
            if hasattr(m, "content") and m.type == "ai":
                last_ai = str(m.content)
                break

        return InvokeResponse(
            conversation_id=req.conversation_id,
            response=last_ai,
            intent=result.get("intent"),
            active_skill=result.get("active_skill") or None,
        )
    except Exception as e:
        logger.exception("Invoke failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/skills", response_model=list[SkillSummary])
async def list_skills_endpoint(request: Request):
    skill_manager = _get_skill_manager(request)
    return [_skill_to_summary(s) for s in skill_manager.list_skills()]


@router.post("/skills/create", response_model=CreateSkillResponse, responses={400: {"model": ErrorResponse}})
async def create_skill_endpoint(req: CreateSkillRequest, request: Request):
    graph = _get_graph(request)
    skill_manager = _get_skill_manager(request)

    config = {"configurable": {"thread_id": "skill-create"}, "recursion_limit": 50}
    initial_state: SemanticState = {
        "messages": [HumanMessage(content=f"Create a skill that does: {req.description}")],
        "intent": "create_skill",
        "active_skill": "",
        "active_tools": [],
        "skill_instructions": "",
        "conversation_id": "skill-create",
    }

    try:
        result = await graph.ainvoke(initial_state, config)
        messages = result.get("messages", [])
        last_ai = ""
        for m in reversed(messages):
            if hasattr(m, "content") and m.type == "ai":
                last_ai = str(m.content)
                break

        # extract skill name from response
        skill_name = result.get("active_skill", "")
        if not skill_name:
            import re
            match = re.search(r"Skill '([^']+)' created", last_ai)
            if match:
                skill_name = match.group(1)

        if skill_name:
            try:
                skill = skill_manager.get_skill(skill_name)
                return CreateSkillResponse(
                    skill=_skill_to_summary(skill),
                    file_path=str(skill_manager.skills_dir / f"{skill_name}.yaml"),
                )
            except KeyError:
                pass

        return CreateSkillResponse(
            skill=SkillSummary(name="unknown", description=last_ai, version="1.0.0", tools=[], has_code=False),
            file_path="",
        )
    except Exception as e:
        logger.exception("Skill creation failed")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/skills/add", response_model=AddSkillResponse, responses={400: {"model": ErrorResponse}})
async def add_skill_endpoint(req: AddSkillRequest, request: Request):
    graph = _get_graph(request)
    skill_manager = _get_skill_manager(request)

    config = {"configurable": {"thread_id": "skill-add"}, "recursion_limit": 50}
    message = f"Add this skill:\n```yaml\n{req.content}\n```"
    initial_state: SemanticState = {
        "messages": [HumanMessage(content=message)],
        "intent": "add_skill",
        "active_skill": "",
        "active_tools": [],
        "skill_instructions": "",
        "conversation_id": "skill-add",
    }

    try:
        result = await graph.ainvoke(initial_state, config)
        messages = result.get("messages", [])
        last_ai = ""
        for m in reversed(messages):
            if hasattr(m, "content") and m.type == "ai":
                last_ai = str(m.content)
                break

        import re
        match = re.search(r"Skill '([^']+)' registered", last_ai)
        skill_name = match.group(1) if match else ""

        if skill_name:
            try:
                skill = skill_manager.get_skill(skill_name)
                return AddSkillResponse(
                    skill=_skill_to_summary(skill),
                    file_path=str(skill_manager.skills_dir / f"{skill_name}.yaml"),
                )
            except KeyError:
                pass

        raise HTTPException(status_code=400, detail=f"Failed to register skill: {last_ai}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Add skill failed")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/skills/{name}/invoke", response_model=InvokeSkillResponse, responses={404: {"model": ErrorResponse}})
async def invoke_skill_endpoint(name: str, req: InvokeSkillRequest, request: Request):
    graph = _get_graph(request)
    skill_manager = _get_skill_manager(request)

    try:
        skill_manager.get_skill(name)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")

    config = {"configurable": {"thread_id": req.conversation_id}, "recursion_limit": 50}
    initial_state: SemanticState = {
        "messages": [HumanMessage(content=req.message)],
        "intent": "use_skill",
        "active_skill": name,
        "active_tools": [],
        "skill_instructions": "",
        "conversation_id": req.conversation_id,
        "skill_stack": [],
    }

    try:
        result = await graph.ainvoke(initial_state, config)
        messages = result.get("messages", [])
        last_ai = ""
        for m in reversed(messages):
            if hasattr(m, "content") and m.type == "ai":
                last_ai = str(m.content)
                break

        return InvokeSkillResponse(
            conversation_id=req.conversation_id,
            response=last_ai,
            skill_name=name,
        )
    except Exception as e:
        logger.exception("Skill invocation failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/skills/{name}", responses={404: {"model": ErrorResponse}})
async def delete_skill_endpoint(name: str, request: Request):
    skill_manager = _get_skill_manager(request)
    try:
        skill_manager.delete_skill(name)
        return {"status": "deleted", "skill": name}
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/health", response_model=HealthResponse)
async def health_endpoint(request: Request):
    skill_manager = _get_skill_manager(request)
    from src.tools.registry import list_tool_names
    return HealthResponse(
        status="ok",
        skills_loaded=len(skill_manager.list_skills()),
        tools_available=len(list_tool_names()),
    )
