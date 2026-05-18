from __future__ import annotations

import re
from pathlib import Path

import yaml

from src.skills.schema import SkillDefinition


def load_skill_file(path: Path) -> SkillDefinition:
    content = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()

    if suffix in (".yaml", ".yml"):
        data = yaml.safe_load(content)
        if data is None:
            raise ValueError(f"Empty YAML file: {path}")
        return SkillDefinition(**data)

    if suffix == ".md":
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)", content, re.DOTALL)
        if not match:
            raise ValueError(
                f"Markdown skill '{path.name}' lacks YAML frontmatter. "
                f"Expected: ---\\n<yaml>\\n---\\n<instructions>"
            )
        frontmatter = match.group(1)
        body = match.group(2).strip()
        data = yaml.safe_load(frontmatter)
        if data is None:
            raise ValueError(f"Empty YAML frontmatter in: {path}")
        data["instructions"] = body
        return SkillDefinition(**data)

    raise ValueError(f"Unsupported skill format: {suffix}. Use .yaml, .yml, or .md")


def load_skill_from_text(content: str, format: str = "yaml") -> SkillDefinition:
    if format == "yaml":
        data = yaml.safe_load(content)
        if data is None:
            raise ValueError("Empty YAML content")
        return SkillDefinition(**data)
    if format == "markdown":
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)", content, re.DOTALL)
        if not match:
            raise ValueError("Markdown skill lacks YAML frontmatter")
        frontmatter = match.group(1)
        body = match.group(2).strip()
        data = yaml.safe_load(frontmatter)
        data["instructions"] = body
        return SkillDefinition(**data)
    raise ValueError(f"Unsupported format: {format}")
