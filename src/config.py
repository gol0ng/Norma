from __future__ import annotations

import os
from pathlib import Path

import yaml

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_CONFIG_PATHS = [
    _PROJECT_ROOT / "norma.yaml",
    Path.home() / ".norma" / "config.yaml",
]

_ENV_KEY_MAP = {
    "ANTHROPIC_API_KEY": "api_key",
    "ANTHROPIC_BASE_URL": "base_url",
    "TAVILY_API_KEY": "tavily_api_key",
    "MODEL_NAME": "model",
    "CLASSIFIER_MODEL_NAME": "classifier_model",
    "WORKSPACE_ROOT": "workspace",
    "SKILLS_DIR": "skills_dir",
}


def _find_config() -> Path | None:
    for p in _DEFAULT_CONFIG_PATHS:
        if p.exists():
            return p
    return None


def _load_config_file(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if v is not None}


def _load_dotenv(path: Path) -> dict:
    """Parse .env file into dict (subset of keys only)."""
    result = {}
    if not path.exists():
        return result
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key in _ENV_KEY_MAP and val:
            result[_ENV_KEY_MAP[key]] = val
    return result


class Settings:
    """Application settings.

    Priority: norma.yaml > ~/.norma/config.yaml > .env (legacy) > env vars > defaults.
    """

    def __init__(self) -> None:
        self._data: dict = {}
        config_path = _find_config()
        if config_path:
            self._data = _load_config_file(config_path)

        # Legacy .env fallback
        env_file = _PROJECT_ROOT / ".env"
        self._env_data = _load_dotenv(env_file)

        self._project_root = _PROJECT_ROOT

    # -- helpers --

    def _get(self, key: str, default: str) -> str:
        # 1. norma.yaml config file
        if key in self._data and self._data[key]:
            return str(self._data[key])
        # 2. legacy .env
        if key in self._env_data and self._env_data[key]:
            return str(self._env_data[key])
        # 3. OS env var
        env_val = os.environ.get(key.upper())
        if env_val:
            return env_val
        # 4. default
        return default

    # -- properties --

    @property
    def anthropic_api_key(self) -> str:
        return self._get("api_key", "")

    @property
    def anthropic_base_url(self) -> str:
        return self._get("base_url", "")

    @property
    def tavily_api_key(self) -> str:
        return self._get("tavily_api_key", "")

    @property
    def model_name(self) -> str:
        return self._get("model", "claude-sonnet-4-20250514")

    @property
    def classifier_model_name(self) -> str:
        return self._get("classifier_model", self.model_name)

    @property
    def workspace_root(self) -> str:
        return self._get("workspace", str(_PROJECT_ROOT / "workspace"))

    @property
    def skills_dir(self) -> str:
        return self._get("skills_dir", str(_PROJECT_ROOT / "skill_definitions"))

    # -- resolved paths --

    @property
    def resolved_skills_dir(self) -> Path:
        p = Path(self.skills_dir)
        if not p.is_absolute():
            p = _PROJECT_ROOT / p
        return p.resolve()

    @property
    def resolved_workspace_root(self) -> Path:
        p = Path(self.workspace_root)
        if not p.is_absolute():
            p = _PROJECT_ROOT / p
        return p.resolve()

    @property
    def project_root(self) -> Path:
        return _PROJECT_ROOT

    # -- config file management --

    @property
    def config_path(self) -> Path:
        p = _find_config()
        if p:
            return p
        return _PROJECT_ROOT / "norma.yaml"

    def save_config(self, updates: dict) -> Path:
        path = self.config_path
        current = {}
        if path.exists():
            current = _load_config_file(path)
        current.update(updates)
        current = {k: v for k, v in current.items() if v}
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(current, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
        self._data = current
        return path

    def get_all(self) -> dict:
        return {
            "api_key": self.anthropic_api_key,
            "base_url": self.anthropic_base_url,
            "tavily_api_key": self.tavily_api_key,
            "model": self.model_name,
            "classifier_model": self.classifier_model_name,
            "workspace": self.workspace_root,
            "skills_dir": self.skills_dir,
            "config_path": str(self.config_path),
        }


settings = Settings()
