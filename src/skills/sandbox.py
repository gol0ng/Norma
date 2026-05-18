from __future__ import annotations

import ast
import builtins
import importlib
from typing import Any

_SAFE_MODULE_WHITELIST = {
    "json", "csv", "math", "statistics", "collections",
    "itertools", "functools", "datetime", "re", "textwrap",
    "string", "pathlib", "typing", "dataclasses", "enum",
    "hashlib", "base64", "uuid", "random",
    "langchain_core.tools",
}


def _safe_import(name, *args, **kwargs):
    if name not in _SAFE_MODULE_WHITELIST:
        raise ImportError(f"Import of '{name}' is not allowed in skill code")
    return importlib.import_module(name)


def _safe_open(file, mode="r", *args, **kwargs):
    if "w" in mode or "a" in mode or "+" in mode:
        raise PermissionError(f"File write mode '{mode}' not allowed in skill code. Use the write_file tool.")
    return builtins.open(file, mode, *args, **kwargs)


SAFE_BUILTINS = {
    "abs": builtins.abs,
    "all": builtins.all,
    "any": builtins.any,
    "bool": builtins.bool,
    "bytes": builtins.bytes,
    "chr": builtins.chr,
    "complex": builtins.complex,
    "dict": builtins.dict,
    "divmod": builtins.divmod,
    "enumerate": builtins.enumerate,
    "filter": builtins.filter,
    "float": builtins.float,
    "format": builtins.format,
    "frozenset": builtins.frozenset,
    "getattr": builtins.getattr,
    "hasattr": builtins.hasattr,
    "hash": builtins.hash,
    "hex": builtins.hex,
    "int": builtins.int,
    "isinstance": builtins.isinstance,
    "issubclass": builtins.issubclass,
    "iter": builtins.iter,
    "len": builtins.len,
    "list": builtins.list,
    "map": builtins.map,
    "max": builtins.max,
    "min": builtins.min,
    "next": builtins.next,
    "object": builtins.object,
    "oct": builtins.oct,
    "ord": builtins.ord,
    "pow": builtins.pow,
    "print": builtins.print,
    "range": builtins.range,
    "repr": builtins.repr,
    "reversed": builtins.reversed,
    "round": builtins.round,
    "set": builtins.set,
    "slice": builtins.slice,
    "sorted": builtins.sorted,
    "str": builtins.str,
    "sum": builtins.sum,
    "tuple": builtins.tuple,
    "type": builtins.type,
    "zip": builtins.zip,
    "Exception": Exception,
    "ValueError": ValueError,
    "TypeError": TypeError,
    "KeyError": KeyError,
    "IndexError": IndexError,
    "RuntimeError": RuntimeError,
    "True": True,
    "False": False,
    "None": None,
    "__import__": _safe_import,
    "open": _safe_open,
}


class _SandboxValidator(ast.NodeVisitor):
    def __init__(self) -> None:
        self.errors: list[str] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name not in _SAFE_MODULE_WHITELIST:
                self.errors.append(f"Import of '{alias.name}' is not allowed in skill code")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module and node.module not in _SAFE_MODULE_WHITELIST:
            self.errors.append(f"Import from '{node.module}' is not allowed in skill code")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name):
            if node.func.id in ("eval", "exec", "__import__", "compile", "input"):
                self.errors.append(f"Call to '{node.func.id}' is not allowed in skill code")
        self.generic_visit(node)


def validate_code(code: str) -> list[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"Syntax error: {e}"]
    validator = _SandboxValidator()
    validator.visit(tree)
    return validator.errors


def execute_skill_code(code: str) -> dict[str, Any]:
    import importlib

    errors = validate_code(code)
    if errors:
        raise ValueError(f"Skill code validation failed:\n" + "\n".join(f"  - {e}" for e in errors))

    namespace: dict[str, Any] = {"__builtins__": SAFE_BUILTINS}

    for mod_name in _SAFE_MODULE_WHITELIST:
        if mod_name == "langchain_core.tools":
            continue
        try:
            namespace[mod_name] = importlib.import_module(mod_name)
        except ImportError:
            pass

    exec(compile(code, "<skill>", "exec"), namespace)
    return namespace


def extract_tools(namespace: dict[str, Any]) -> list:
    export_list = namespace.get("__export_tools__")
    if export_list is None:
        return []
    if not isinstance(export_list, list):
        raise ValueError("__export_tools__ must be a list of tool functions")
    return export_list
