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


PROVIDER_PRESETS = {
    "1": {
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "draft_model": "openai/gpt-oss-120b",
        "confirm_model": "openai/gpt-oss-20b",
        "key_url": "https://console.groq.com/keys",
        "needs_key": True,
    },
    "2": {
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "draft_model": "gemini-3.5-flash-lite",
        "confirm_model": "gemini-3.5-flash-lite",
        "key_url": "https://aistudio.google.com/apikey",
        "needs_key": True,
    },
    "3": {
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "draft_model": "meta-llama/llama-3.3-70b-instruct:free",
        "confirm_model": "meta-llama/llama-3.2-3b-instruct:free",
        "key_url": "https://openrouter.ai/keys",
        "needs_key": True,
    },
    "4": {
        "name": "Ollama (local, no API key)",
        "base_url": "http://localhost:11434/v1",
        "draft_model": "llama3.2",
        "confirm_model": "llama3.2",
        "key_url": "https://ollama.com",
        "needs_key": False,
    },
    "5": {
        "name": "Custom OpenAI-compatible API",
        "base_url": "",
        "draft_model": "",
        "confirm_model": "",
        "key_url": "",
        "needs_key": True,
    },
}


class BuildToPostConfig(BaseModel):
    """Validated configuration model."""

    api_base_url: str = "https://api.groq.com/openai/v1"
    api_key: str = ""  # Optional for local providers like Ollama
    draft_model: str = "openai/gpt-oss-120b"
    confirm_model: str = "openai/gpt-oss-20b"
    max_files_scanned: int = 300
    max_file_size_bytes: int = 512_000  # 500 KB
    excluded_dirs: List[str] = _DEFAULT_EXCLUDED_DIRS

    @field_validator("api_base_url")
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")


def _default_toml() -> str:
    """Return the default config.toml contents as a TOML string."""
    excluded = "\n".join(f'  "{d}",' for d in _DEFAULT_EXCLUDED_DIRS)
    return f"""\
# BuildToPost configuration
# Edit these values to match your LLM provider, or run `buildtopost config`.

# Any OpenAI-compatible API endpoint:
#   Groq          : https://api.groq.com/openai/v1
#   Google Gemini : https://generativelanguage.googleapis.com/v1beta/openai
#   OpenRouter    : https://openrouter.ai/api/v1
#   Ollama (local): http://localhost:11434/v1
api_base_url = "https://api.groq.com/openai/v1"

# API key for the endpoint above (leave empty for local providers like Ollama)
api_key = ""

# Model used for full LinkedIn post draft generation
draft_model = "openai/gpt-oss-120b"

# Model used for the quick stack-confirmation step (can be smaller/faster)
confirm_model = "openai/gpt-oss-20b"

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

api_base_url = "{config.api_base_url}"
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
