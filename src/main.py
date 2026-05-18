from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.config import settings
from src.skills.manager import SkillManager
from src.graph.builder import build_graph
from src.api.routes import router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Semantic Processor...")
    logger.info("Workspace root: %s", settings.resolved_workspace_root)
    logger.info("Skills dir: %s", settings.resolved_skills_dir)

    settings.resolved_workspace_root.mkdir(parents=True, exist_ok=True)

    app.state.skill_manager = SkillManager()
    app.state.skill_manager.init()
    logger.info("Loaded %d skills", len(app.state.skill_manager.list_skills()))

    app.state.graph = build_graph(app.state.skill_manager)
    logger.info("Graph compiled successfully")

    yield

    logger.info("Shutting down...")


app = FastAPI(
    title="Norma - Semantic Processor Agent",
    description="LangGraph-based agent with atomic tools and Anthropic-style skills",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


def main():
    import uvicorn
    uvicorn.run("src.main:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main()
