"""Configuration loading and management for BuildToPost."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

from pydantic import BaseModel, field_validator

# Use tomllib (stdlib Python 3.11+) or tomli backport for 3.10
if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

CONFIG_DIR = Path.home() / ".buildtopost"
CONFIG_FILE = CONFIG_DIR / "config.toml"

_DEFAULT_EXCLUDED_DIRS = [
    ".git",
    "node_modules",
    "venv",
    ".venv",
    "dist",
    "build",
    "__pycache__",
    ".next",
    ".nuxt",
    "target",
    "out",
    ".cache",
    "coverage",
    ".tox",
    "eggs",
    "*.egg-info",
]


class BuildToPostConfig(BaseModel):
    """Validated configuration model."""

    omniroute_base_url: str = "http://localhost:20128/v1"
    api_key: str = ""  # Optional — needed for cloud providers like OpenRouter
    draft_model: str = "gpt-4o"
    confirm_model: str = "gpt-4o-mini"
    max_files_scanned: int = 300
    max_file_size_bytes: int = 512_000  # 500 KB
    excluded_dirs: List[str] = _DEFAULT_EXCLUDED_DIRS

    @field_validator("omniroute_base_url")
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")


def _default_toml() -> str:
    """Return the default config.toml contents as a TOML string."""
    excluded = "\n".join(f'  "{d}",' for d in _DEFAULT_EXCLUDED_DIRS)
    return f"""\
# BuildToPost configuration
# Edit these values to match your setup.

# LLM API endpoint — OpenRouter: https://openrouter.ai/api/v1
#                  — Local OmniRoute: http://localhost:20128/v1
omniroute_base_url = "http://localhost:20128/v1"

# API key for the endpoint above (leave empty for local OmniRoute)
api_key = ""

# Model used for full LinkedIn post draft generation
draft_model = "gpt-4o"

# Model used for the cheap stack-confirmation step (can be smaller/faster)
confirm_model = "gpt-4o-mini"

# Scanner limits
max_files_scanned = 300
max_file_size_bytes = 512000  # 500 KB

# Directories to skip during project scan
excluded_dirs = [
{excluded}
]
"""


def load_config() -> BuildToPostConfig:
    """Load config from ~/.buildtopost/config.toml, creating defaults if missing."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(_default_toml(), encoding="utf-8")

    raw = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    return BuildToPostConfig(**raw)


def save_config_value(key: str, value: object) -> None:
    """Persist a single top-level key back to config.toml.

    This is a simple line-replacement approach that avoids a full TOML writer dep.
    For simple scalar/list values, it rewrites the whole file from the current model.
    """
    config = load_config()
    updated = config.model_copy(update={key: value})
    _write_config(updated)


def _write_config(config: BuildToPostConfig) -> None:
    """Write a BuildToPostConfig back to disk as TOML."""
    excluded = "\n".join(f'  "{d}",' for d in config.excluded_dirs)
    content = f"""\
# BuildToPost configuration

omniroute_base_url = "{config.omniroute_base_url}"
api_key = "{config.api_key}"
draft_model = "{config.draft_model}"
confirm_model = "{config.confirm_model}"
max_files_scanned = {config.max_files_scanned}
max_file_size_bytes = {config.max_file_size_bytes}

excluded_dirs = [
{excluded}
]
"""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(content, encoding="utf-8")
