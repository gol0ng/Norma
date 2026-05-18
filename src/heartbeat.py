"""Heartbeat engine — monitors HEARTBEAT.md and executes pending tasks."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage

from src.state import SemanticState

logger = logging.getLogger(__name__)

# Regex to find pending tasks: - [ ] TASK: <text>
PENDING_RE = re.compile(r"^- \[ \] TASK:\s*(.+)$", re.MULTILINE)
# Regex to find running tasks: - [>] TASK: <text>
RUNNING_RE = re.compile(r"^- \[>\] TASK:\s*(.+)$", re.MULTILINE)
# Regex to find done tasks: - [x] TASK: <text>
DONE_RE = re.compile(r"^- \[x\] TASK:\s*(.+)$", re.MULTILINE)


class Heartbeater:
    """Monitors a HEARTBEAT.md file and executes pending tasks with the agent."""

    def __init__(
        self,
        heartbeat_file: Path,
        interval: int,
        skill_manager: Any,
        graph: Any,
    ):
        self.file = Path(heartbeat_file)
        self.interval = interval
        self.skill_manager = skill_manager
        self.graph = graph
        self._running = False
        self._timer: threading.Thread | None = None
        self._lock = threading.Lock()

    def _task_id(self, text: str) -> str:
        """Stable ID for a task based on its text."""
        return hashlib.md5(text.encode()).hexdigest()[:12]

    def _read(self) -> str:
        """Read heartbeat file content, or empty string if missing."""
        if not self.file.exists():
            return ""
        try:
            return self.file.read_text(encoding="utf-8")
        except Exception as e:
            logger.warning("Failed to read heartbeat file: %s", e)
            return ""

    def _write(self, content: str) -> None:
        """Write content back to heartbeat file."""
        try:
            self.file.write_text(content, encoding="utf-8")
        except Exception as e:
            logger.error("Failed to write heartbeat file: %s", e)

    def _parse_tasks(self, content: str) -> list[dict[str, Any]]:
        """Find all pending tasks in the file.

        Returns list of dicts with keys: text, marker (e.g. "- [ ] TASK: ...")
        """
        tasks = []
        for line in content.splitlines():
            m = PENDING_RE.match(line.strip())
            if m:
                tasks.append({"text": m.group(1).strip(), "line": line})
        return tasks

    def _has_pending(self) -> bool:
        """Return True if there are any pending tasks in the file."""
        content = self._read()
        return bool(self._parse_tasks(content))

    def _mark_running(self, task_text: str) -> None:
        """Change - [ ] TASK: <text> to - [>] TASK: <text>."""
        content = self._read()
        marker_old = f"- [ ] TASK: {task_text}"
        marker_new = f"- [>] TASK: {task_text}"
        if marker_old in content:
            content = content.replace(marker_old, marker_new, 1)
            self._write(content)

    def _mark_done(self, task_text: str, result: str) -> None:
        """Change - [>] TASK: <text> to - [x] TASK: <text>, append result."""
        content = self._read()
        marker_old = f"- [>] TASK: {task_text}"
        marker_new = f"- [x] TASK: {task_text}"
        if marker_old in content:
            result_block = f"\n<!-- result\n{result}\n-->\n"
            content = content.replace(marker_old, marker_new + result_block, 1)
            self._write(content)

    def _mark_failed(self, task_text: str, error: str) -> None:
        """Mark a task as failed with an error message."""
        content = self._read()
        marker_old = f"- [>] TASK: {task_text}"
        marker_new = f"- [x] TASK: {task_text} [FAILED]"
        if marker_old in content:
            result_block = f"\n<!-- error\n{error}\n-->\n"
            content = content.replace(marker_old, marker_new + result_block, 1)
            self._write(content)

    async def _execute_async(self, task_text: str) -> str:
        """Execute a single task by invoking the agent graph."""
        task_id = self._task_id(task_text)
        conversation_id = f"heartbeat-{task_id}"

        initial: SemanticState = {
            "messages": [HumanMessage(content=task_text)],
            "intent": "chat",
            "active_skill": "",
            "active_tools": [],
            "skill_instructions": "",
            "conversation_id": conversation_id,
            "skill_stack": [],
        }
        config = {
            "configurable": {"thread_id": conversation_id},
            "recursion_limit": 50,
        }

        try:
            result = await self.graph.ainvoke(initial, config)
            messages = result.get("messages", [])
            # Collect all AI text responses
            outputs = []
            for m in reversed(messages):
                if hasattr(m, "type") and m.type == "ai":
                    content = m.content if hasattr(m, "content") else ""
                    if isinstance(content, list):
                        for block in content:
                            if isinstance(block, dict) and block.get("type") == "text":
                                t = block.get("text", "").strip()
                                if t:
                                    outputs.append(t)
                            elif hasattr(block, "text"):
                                t = str(getattr(block, "text", "")).strip()
                                if t:
                                    outputs.append(t)
                    elif isinstance(content, str) and content.strip():
                        # Skip tool call markers
                        if not content.startswith("[调用工具"):
                            outputs.append(content.strip())
            return outputs[0] if outputs else "(无输出)"
        except Exception as e:
            logger.error("Heartbeat task '%s' failed: %s", task_text, e)
            return f"执行出错：{e}"

    def _execute_task(self, task_text: str) -> str:
        """Synchronous wrapper for _execute_async."""
        return asyncio.run(self._execute_async(task_text))

    def check(self) -> None:
        """Check for pending tasks and execute them.

        Called on each heartbeat tick. Runs in the heartbeat thread.
        """
        with self._lock:
            if not self._has_pending():
                return

            content = self._read()
            tasks = self._parse_tasks(content)
            if not tasks:
                return

            for task in tasks:
                task_text = task["text"]
                logger.info("Heartbeat: executing task '%s'", task_text)

                # Mark as running
                self._mark_running(task_text)

                # Execute
                result = self._execute_task(task_text)

                # Mark done (or failed if result starts with "执行出错")
                if result.startswith("执行出错"):
                    self._mark_failed(task_text, result)
                else:
                    self._mark_done(task_text, result)

                logger.info("Heartbeat: task '%s' completed", task_text)

    def _tick(self) -> None:
        """Timer callback: run check() then schedule the next tick."""
        if not self._running:
            return
        try:
            self.check()
        except Exception as e:
            logger.error("Heartbeat tick error: %s", e)
        if self._running:
            self._timer = threading.Timer(self.interval, self._tick)
            self._timer.start()

    def start(self) -> None:
        """Start the heartbeat loop in a background thread."""
        self._running = True
        logger.info(
            "Heartbeat starting — watching %s every %ds",
            self.file,
            self.interval,
        )
        self._timer = threading.Timer(self.interval, self._tick)
        self._timer.start()

    def stop(self) -> None:
        """Stop the heartbeat loop."""
        self._running = False
        if self._timer:
            self._timer.cancel()
            self._timer = None
        logger.info("Heartbeat stopped.")