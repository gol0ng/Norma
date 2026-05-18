"""File-based checkpoint saver for conversation persistence."""
from __future__ import annotations

import json
import pickle
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)

from src.config import settings


class FileCheckpointSaver(BaseCheckpointSaver):
    """Persist LangGraph checkpoints to local JSON files.

    Each thread_id is stored as workspace/.norma_checkpoints/<thread_id>.json
    """

    def __init__(self, base_dir: Path | None = None):
        super().__init__()
        self._base = base_dir or (settings.resolved_workspace_root / ".norma_checkpoints")
        self._base.mkdir(parents=True, exist_ok=True)

    def _thread_file(self, thread_id: str) -> Path:
        safe = thread_id.replace("/", "_").replace("\\", "_").replace(":", "_")
        return self._base / f"{safe}.json"

    def _load(self, thread_id: str) -> dict | None:
        path = self._thread_file(thread_id)
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save(self, thread_id: str, data: dict) -> None:
        path = self._thread_file(thread_id)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def get_tuple(self, config: dict) -> CheckpointTuple | None:
        thread_id = config.get("configurable", {}).get("thread_id", "default")
        data = self._load(thread_id)
        if data is None:
            return None

        checkpoint = pickle.loads(bytes.fromhex(data["checkpoint"]))
        metadata = data.get("metadata", {})
        parent_id = data.get("parent_id")
        pending_writes = data.get("pending_writes", [])

        return CheckpointTuple(
            config={"configurable": {"thread_id": thread_id}},
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config={"configurable": {"thread_id": thread_id, "checkpoint_id": parent_id}} if parent_id else None,
            pending_writes=[(tid, cid, pw) for tid, cid, pw in pending_writes] if pending_writes else None,
        )

    def put(
        self,
        config: dict,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: dict,
    ) -> dict:
        thread_id = config.get("configurable", {}).get("thread_id", "default")
        existing = self._load(thread_id) or {}

        existing["checkpoint"] = pickle.dumps(checkpoint).hex()
        existing["metadata"] = metadata if isinstance(metadata, dict) else vars(metadata)
        existing["parent_id"] = checkpoint.get("id")
        existing["pending_writes"] = []

        self._save(thread_id, existing)
        return {"configurable": {"thread_id": thread_id, "checkpoint_id": checkpoint.get("id", "")}}

    def put_writes(self, config: dict, writes: list[tuple[str, Any]], task_id: str) -> None:
        thread_id = config.get("configurable", {}).get("thread_id", "default")
        existing = self._load(thread_id)
        if existing:
            existing.setdefault("pending_writes", [])
            for cid, value in writes:
                existing["pending_writes"].append((task_id, cid, pickle.dumps(value).hex()))

    async def aget_tuple(self, config: dict) -> CheckpointTuple | None:
        return self.get_tuple(config)

    async def aput(
        self,
        config: dict,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: dict,
    ) -> dict:
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config: dict, writes: list[tuple[str, Any]], task_id: str) -> None:
        self.put_writes(config, writes, task_id)

    def list(self, config: dict | None = None, *, limit: int = 10) -> list[CheckpointTuple]:
        results = []
        for path in sorted(self._base.glob("*.json"), reverse=True):
            if limit and len(results) >= limit:
                break
            thread_id = path.stem
            data = self._load(thread_id)
            if data and "checkpoint" in data:
                cp = pickle.loads(bytes.fromhex(data["checkpoint"]))
                results.append(CheckpointTuple(
                    config={"configurable": {"thread_id": thread_id}},
                    checkpoint=cp,
                    metadata=data.get("metadata", {}),
                ))
        return results
