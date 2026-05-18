from __future__ import annotations

import logging
import shutil
from pathlib import Path

import yaml

from src.config import settings
from src.skills.schema import SkillDefinition
from src.skills.loader import load_skill_file, load_skill_from_text
from src.skills.sandbox import execute_skill_code, extract_tools
from src.tools.registry import (
    register_dynamic_tool,
    unregister_dynamic_tool,
    clear_dynamic_tools,
    get_tools_by_names,
    list_tool_names,
)

logger = logging.getLogger(__name__)


class SkillManager:
    def __init__(self, skills_dir: Path | str | None = None):
        if skills_dir is None:
            self.skills_dir = settings.resolved_skills_dir
        else:
            self.skills_dir = Path(skills_dir)
        self._skills: dict[str, SkillDefinition] = {}

    def init(self) -> None:
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self._skills.clear()
        for file in sorted(self.skills_dir.glob("*")):
            if file.suffix.lower() in (".yaml", ".yml", ".md"):
                try:
                    skill = load_skill_file(file)
                    self._skills[skill.name] = skill
                    logger.info("Loaded skill: %s from %s", skill.name, file.name)
                except Exception as e:
                    logger.warning("Failed to load skill %s: %s", file.name, e)
            elif file.is_dir():
                # Also scan subdirectories for SKILL.md (imported directory skills)
                skill_md = file / "SKILL.md"
                if skill_md.exists():
                    try:
                        skill = load_skill_file(skill_md)
                        self._skills[skill.name] = skill
                        logger.info("Loaded dir skill: %s from %s", skill.name, file.name)
                    except Exception as e:
                        logger.warning("Failed to load dir skill %s: %s", file.name, e)

    def list_skills(self) -> list[SkillDefinition]:
        return list(self._skills.values())

    def get_skill(self, name: str) -> SkillDefinition:
        if name not in self._skills:
            raise KeyError(f"Skill '{name}' not found. Available: {list(self._skills.keys())}")
        return self._skills[name]

    def save_skill(self, skill: SkillDefinition) -> Path:
        file_path = self.skills_dir / f"{skill.name}.yaml"
        data = skill.model_dump(exclude_none=True)
        file_path.write_text(
            yaml.dump(data, default_flow_style=False, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        self._skills[skill.name] = skill
        logger.info("Saved skill: %s -> %s", skill.name, file_path)
        return file_path

    def save_skill_from_text(self, content: str, format: str = "yaml") -> SkillDefinition:
        skill = load_skill_from_text(content, format)
        self.save_skill(skill)
        return skill

    def delete_skill(self, name: str) -> None:
        if name not in self._skills:
            raise KeyError(f"Skill '{name}' not found")
        file_path = self.skills_dir / f"{name}.yaml"
        if file_path.exists():
            file_path.unlink()
        md_path = self.skills_dir / f"{name}.md"
        if md_path.exists():
            md_path.unlink()
        del self._skills[name]
        logger.info("Deleted skill: %s", name)

    def reload(self, name: str) -> SkillDefinition:
        for ext in (".yaml", ".yml", ".md"):
            file_path = self.skills_dir / f"{name}{ext}"
            if file_path.exists():
                skill = load_skill_file(file_path)
                self._skills[name] = skill
                return skill
        raise FileNotFoundError(f"Skill file not found for: {name}")

    def load_skill_tools(self, skill_name: str) -> tuple[list, str]:
        skill = self.get_skill(skill_name)
        tool_objects: list = []

        if skill.tools:
            try:
                tool_objects.extend(get_tools_by_names(skill.tools))
            except KeyError as e:
                raise KeyError(f"Skill '{skill_name}' references unknown tool: {e}")

        if skill.code:
            skill_prefix = f"skill.{skill_name}."
            clear_dynamic_tools(prefix=skill_prefix)
            namespace = execute_skill_code(skill.code)
            custom_tools = extract_tools(namespace)
            for t in custom_tools:
                t.name = f"{skill_prefix}{t.name}"
                t.description = f"[Skill: {skill_name}] {t.description or ''}"
                register_dynamic_tool(t)
                tool_objects.append(t)

        return tool_objects, skill.instructions

    def unload_skill_tools(self, skill_name: str) -> None:
        clear_dynamic_tools(prefix=f"skill.{skill_name}.")

    def import_skill_from_path(self, path: Path) -> SkillDefinition:
        """Import a skill from a file or directory path.

        If path is a directory, looks for SKILL.md first, then *.yaml/*.yml files.
        Copies the entire directory when importing a directory-based skill.
        If path is a file, reads and registers it directly.
        """
        path = path.resolve()
        if not path.exists():
            raise FileNotFoundError(f"Path not found: {path}")

        if path.is_dir():
            # Look for SKILL.md first (Claude Code / Trae skill format)
            skill_md = path / "SKILL.md"
            if skill_md.exists():
                skill = load_skill_file(skill_md)
                # Copy entire directory to skills dir
                dest_dir = self.skills_dir / skill.name
                _copy_directory(path, dest_dir)
                # Re-read from the copied location
                copied_skill_md = dest_dir / "SKILL.md"
                skill = load_skill_file(copied_skill_md)
                self._skills[skill.name] = skill
                logger.info("Imported directory skill '%s' from %s -> %s", skill.name, path, dest_dir)
                return skill

            # Look for YAML files
            yaml_files = list(path.glob("*.yaml")) + list(path.glob("*.yml"))
            if yaml_files:
                skill = load_skill_file(yaml_files[0])
                dest = self.skills_dir / f"{skill.name}.yaml"
                _copy_file(yaml_files[0], dest)
                skill = load_skill_file(dest)
                self._skills[skill.name] = skill
                logger.info("Imported skill '%s' from %s -> %s", skill.name, yaml_files[0], dest)
                return skill

            raise FileNotFoundError(f"No SKILL.md or .yaml/.yml files found in directory: {path}")

        # Single file
        skill = load_skill_file(path)
        dest = self.skills_dir / f"{skill.name}{path.suffix}"
        _copy_file(path, dest)
        skill = load_skill_file(dest)
        self._skills[skill.name] = skill
        logger.info("Imported skill '%s' from %s -> %s", skill.name, path, dest)
        return skill


def _copy_file(src: Path, dest: Path) -> None:
    """Copy a single file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def _copy_directory(src: Path, dest: Path) -> None:
    """Copy entire directory tree, skipping common VCS/IDE junk."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(
        ".git", ".svn", "__pycache__", "*.pyc", ".DS_Store",
        "node_modules", ".idea", ".vscode", ".trae",
    ))
