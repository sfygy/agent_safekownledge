"""Load the static YAML metadata that ships under ``app/configs``.

Environment settings and secrets stay in ``app.config``. These files hold
non-secret metadata only, are read with ``yaml.safe_load``, and are checked
by a Pydantic model before any caller sees them.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

CONFIG_DIR = Path(__file__).resolve().parent
AGENT_CARD_FILE = "agent_card.yaml"

_ModelT = TypeVar("_ModelT", bound=BaseModel)


class ConfigError(Exception):
    """A configuration file is missing, malformed, or fails validation."""


class SkillConfig(BaseModel):
    """One skill advertised on the agent card."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    tags: list[str] = Field(min_length=1)


class AgentCardConfig(BaseModel):
    """Static metadata behind ``/.well-known/agent-card.json``."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    version: str = Field(min_length=1)
    cache_control: str = Field(min_length=1)
    default_public_url: str = Field(min_length=1)
    skills: list[SkillConfig] = Field(min_length=1)


def read_yaml(path: Path) -> dict[str, Any]:
    """Return the top-level mapping of one YAML file."""

    if not path.is_file():
        raise ConfigError(f"配置文件不存在: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"配置文件 YAML 语法错误: {path}: {exc}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"配置文件读取失败: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"配置文件顶层必须是映射: {path}")
    return data


def load_config(file_name: str, model: type[_ModelT], *, path: Path | None = None) -> _ModelT:
    """Validate ``path``, or ``CONFIG_DIR / file_name`` when no path is given."""

    target = Path(path) if path is not None else CONFIG_DIR / file_name
    try:
        return model.model_validate(read_yaml(target))
    except ValidationError as exc:
        raise ConfigError(f"配置文件字段校验失败: {target}: {exc}") from exc


@lru_cache(maxsize=None)
def _agent_card_config(path: Path | None) -> AgentCardConfig:
    return load_config(AGENT_CARD_FILE, AgentCardConfig, path=path)


def load_agent_card_config(path: Path | None = None) -> AgentCardConfig:
    """Return the validated agent card metadata, cached per path."""

    return _agent_card_config(path)


def clear_config_cache() -> None:
    """Forget cached configuration so tests can reload or switch paths."""

    _agent_card_config.cache_clear()
