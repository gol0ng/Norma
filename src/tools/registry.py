from typing import Callable
from langchain_core.tools import BaseTool

from src.tools.atomic import (
    read_file,
    write_file,
    delete_file,
    list_directory,
    execute_shell,
    web_search,
    clone_git,
)

_all_tools: dict[str, BaseTool] = {}
_dynamic_tools: dict[str, BaseTool] = {}


def _register(t: BaseTool) -> BaseTool:
    _all_tools[t.name] = t
    return t


_read_file = _register(read_file)
_write_file = _register(write_file)
_delete_file = _register(delete_file)
_list_directory = _register(list_directory)
_execute_shell = _register(execute_shell)
_web_search = _register(web_search)
_clone_git = _register(clone_git)


def get_tool(name: str) -> BaseTool:
    if name in _all_tools:
        return _all_tools[name]
    if name in _dynamic_tools:
        return _dynamic_tools[name]
    raise KeyError(f"Unknown tool: {name}")


def get_all_tools() -> list[BaseTool]:
    combined = list(_all_tools.values()) + list(_dynamic_tools.values())
    return combined


def get_tools_by_names(names: list[str]) -> list[BaseTool]:
    return [get_tool(n) for n in names]


def list_tool_names() -> list[str]:
    names = list(_all_tools.keys()) + list(_dynamic_tools.keys())
    return names


def register_dynamic_tool(tool: BaseTool) -> None:
    _dynamic_tools[tool.name] = tool


def unregister_dynamic_tool(name: str) -> None:
    _dynamic_tools.pop(name, None)


def clear_dynamic_tools(prefix: str | None = None) -> None:
    if prefix is None:
        _dynamic_tools.clear()
    else:
        to_remove = [k for k in _dynamic_tools if k.startswith(prefix)]
        for k in to_remove:
            del _dynamic_tools[k]
