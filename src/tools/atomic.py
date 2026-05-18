import os
import shlex
import subprocess
from pathlib import Path

from langchain_core.tools import tool
from langchain_tavily import TavilySearch

from src.config import settings


def _validate_path(target: str) -> Path:
    root = settings.resolved_workspace_root
    full = (root / target).resolve()
    if not str(full).startswith(str(root)):
        raise ValueError(f"Path '{target}' escapes workspace root")
    return full


def _get_workspace_relative(path: Path) -> str:
    try:
        return str(path.relative_to(settings.resolved_workspace_root))
    except ValueError:
        return str(path)


@tool
def read_file(file_path: str, encoding: str = "utf-8") -> str:
    """Read the full contents of a file at the given path (relative to workspace root)."""
    try:
        full = _validate_path(file_path)
        if not full.exists():
            return f"Error: file not found: {file_path}"
        if full.stat().st_size > 1_000_000:
            return f"Error: file too large ({full.stat().st_size} bytes). Use execute_shell with head/tail for large files."
        return full.read_text(encoding=encoding)
    except ValueError as e:
        return f"Error: {e}"


@tool
def write_file(file_path: str, content: str, encoding: str = "utf-8") -> str:
    """Write content to a file at the given path (relative to workspace root). Creates parent directories as needed."""
    try:
        full = _validate_path(file_path)
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding=encoding)
        return f"Successfully wrote {len(content)} bytes to {file_path}"
    except ValueError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error writing file: {e}"


@tool
def delete_file(file_path: str) -> str:
    """Delete a file at the given path (relative to workspace root)."""
    try:
        full = _validate_path(file_path)
        if not full.exists():
            return f"Error: file not found: {file_path}"
        if not full.is_file():
            return f"Error: not a file: {file_path}"
        full.unlink()
        return f"Successfully deleted {file_path}"
    except ValueError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error deleting file: {e}"


@tool
def list_directory(directory_path: str = ".", recursive: bool = False) -> str:
    """List contents of a directory (relative to workspace root). Set recursive=true for nested listing."""
    try:
        full = _validate_path(directory_path)
        if not full.exists():
            return f"Error: directory not found: {directory_path}"
        if not full.is_dir():
            return f"Error: not a directory: {directory_path}"

        entries = []
        pattern = "**/*" if recursive else "*"
        for p in sorted(full.glob(pattern)):
            rel = _get_workspace_relative(p)
            entry_type = "DIR" if p.is_dir() else "FILE"
            size = p.stat().st_size if p.is_file() else None
            line = f"{entry_type:4}  {rel}"
            if size is not None:
                line += f"  ({size} bytes)"
            entries.append(line)

        return "\n".join(entries) if entries else "(empty directory)"
    except ValueError as e:
        return f"Error: {e}"


_BLOCKED_COMMANDS = [
    "rm -rf /", "rm -rf --no-preserve-root", "sudo", "mkfs", "dd if=",
    ":(){ :|:& };:", "chmod 777 /", "> /dev/sda",
]


def _is_dangerous(command: str) -> str | None:
    lower = command.lower()
    for blocked in _BLOCKED_COMMANDS:
        if blocked in lower:
            return blocked
    if "rm" in lower and ("-rf" in lower or "-r" in lower) and "/" in lower:
        return "rm -rf with absolute path"
    return None


@tool
def execute_shell(command: str, timeout_seconds: int = 30) -> str:
    """Execute a shell command in the workspace root directory. Commands are sandboxed for safety.

    IMPORTANT: On Windows, use PowerShell syntax, not bash. For writing files, prefer
    the write_file tool instead of shell redirections or heredocs.
    """
    danger = _is_dangerous(command)
    if danger:
        return f"Error: blocked dangerous command pattern: '{danger}'"

    # Detect unsupported shell patterns
    if "<<" in command or "<<<" in command:
        return (
            "Error: heredoc (<<) and herestring (<<<) are not supported. "
            "Use the write_file tool to create files, or use PowerShell syntax on Windows."
        )
    if ">" in command and ("cat " in command or "echo " in command):
        return (
            "Error: shell redirection with cat/echo detected. "
            "Use the write_file tool to write files instead."
        )

    try:
        args = shlex.split(command)
    except ValueError as e:
        return f"Error parsing command: {e}"

    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            cwd=str(settings.resolved_workspace_root),
            shell=False,
        )
        output = result.stdout
        if result.stderr:
            output += f"\n[stderr]\n{result.stderr}"
        output += f"\n[exit code: {result.returncode}]"
        return output
    except subprocess.TimeoutExpired:
        return f"Error: command timed out after {timeout_seconds}s"
    except FileNotFoundError:
        return f"Error: command not found: {args[0]}"


@tool
def web_search(query: str, max_results: int = 5) -> str:
    """Search the web using Tavily. Returns relevant results with URLs and snippets."""
    if not settings.tavily_api_key:
        return "Error: TAVILY_API_KEY not configured"
    try:
        search = TavilySearch(
            api_key=settings.tavily_api_key,
            max_results=max_results,
        )
        results = search.invoke(query)
        if not results:
            return "No results found."
        lines = []
        for i, r in enumerate(results, 1):
            lines.append(f"{i}. {r.get('title', 'Untitled')}")
            lines.append(f"   URL: {r.get('url', 'N/A')}")
            lines.append(f"   {r.get('content', '')}")
            lines.append("")
        return "\n".join(lines)
    except Exception as e:
        return f"Search error: {e}"


@tool
def clone_git(repo_url: str, target_dir: str | None = None, branch: str = "main") -> str:
    """Clone a git repository into the workspace. Uses shallow clone (--depth 1) for speed."""
    if not target_dir:
        target_dir = repo_url.rstrip("/").split("/")[-1].removesuffix(".git")

    full_target = settings.resolved_workspace_root / target_dir
    if full_target.exists():
        return f"Error: target directory already exists: {target_dir}"

    try:
        result = subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", branch, repo_url, str(full_target)],
            capture_output=True, text=True, timeout=120,
        )
        output = result.stdout + result.stderr
        output += f"\n[exit code: {result.returncode}]"
        if result.returncode == 0:
            output += f"\nSuccessfully cloned to {target_dir}"
        return output
    except subprocess.TimeoutExpired:
        return "Error: clone timed out after 120s"
    except FileNotFoundError:
        return "Error: git not found. Please install git."
