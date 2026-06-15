"""Configuration loading for nlsh.

Resolution order for every setting:
  1. Environment variable
  2. Config file (~/.config/nlsh/config.toml or $NLSH_CONFIG)
  3. Built-in default
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - fallback for 3.9/3.10
    tomllib = None


DEFAULT_BASE_URL = "https://api.deepseek.com"
# deepseek-chat / deepseek-reasoner are deprecated on 2026-07-24;
# v4 models are the current generation (…-flash is the cheaper/faster tier).
DEFAULT_MODEL = "deepseek-v4-flash"


def config_path() -> Path:
    override = os.environ.get("NLSH_CONFIG")
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME", "~/.config")
    return Path(base).expanduser() / "nlsh" / "config.toml"


def _load_file() -> dict:
    path = config_path()
    if not path.is_file() or tomllib is None:
        return {}
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except (OSError, ValueError):
        return {}
    # Accept either top-level keys or a [deepseek] table.
    section = data.get("deepseek", {})
    merged = {**data, **section}
    return merged


@dataclass
class Config:
    api_key: str | None
    base_url: str
    model: str

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)


def load_config() -> Config:
    file_cfg = _load_file()
    api_key = (
        os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("NLSH_API_KEY")
        or file_cfg.get("api_key")
    )
    base_url = (
        os.environ.get("DEEPSEEK_BASE_URL")
        or file_cfg.get("base_url")
        or DEFAULT_BASE_URL
    )
    model = (
        os.environ.get("NLSH_MODEL")
        or file_cfg.get("model")
        or DEFAULT_MODEL
    )
    return Config(api_key=api_key, base_url=base_url.rstrip("/"), model=model)
