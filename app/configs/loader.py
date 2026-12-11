"""Load the static YAML metadata that ships under ``app/configs``.

Environment settings and secrets stay in ``app.config``. These files hold
non-secret metadata only, are read with ``yaml.safe_load``, and are checked
by a Pydantic model before any caller sees them.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, TypeVar

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

CONFIG_DIR = Path(__file__).resolve().parent
AGENT_CARD_FILE = "agent_card.yaml"
LEAF_SPLITTER_FILE = "leaf_splitter.yaml"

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


def _non_blank_terms(values: list[str]) -> list[str]:
    if any(not value.strip() for value in values):
        raise ValueError("词表不能包含空字符串")
    return values


TermList = Annotated[list[str], Field(min_length=1), AfterValidator(_non_blank_terms)]


class ArticleRange(BaseModel):
    """One inclusive article-number range and the heading it maps to."""

    model_config = ConfigDict(extra="forbid")

    start: int = Field(ge=1)
    end: int = Field(ge=1)
    title: str = Field(min_length=1)

    @model_validator(mode="after")
    def _ordered(self) -> "ArticleRange":
        if self.end < self.start:
            raise ValueError("end 不能小于 start")
        return self


class ObligationTerms(BaseModel):
    """Obligation words, checked in ``shall_not`` → ``shall`` → ``may`` order."""

    model_config = ConfigDict(extra="forbid")

    shall_not: TermList
    shall: TermList
    may: TermList


class LeafSplitterConfig(BaseModel):
    """Static domain data behind ``app/leaf_splitter``.

    Term order is the match priority, so lists are kept in file order.
    """

    model_config = ConfigDict(extra="forbid")

    doc_name: str = Field(min_length=1)
    doc_level: str = Field(min_length=1)
    doc_valid: str = Field(min_length=1)
    keyword_terms: TermList
    work_types: TermList
    post_terms: TermList
    equipment_terms: TermList
    area_terms: TermList
    hazard_terms: TermList
    obligation_terms: ObligationTerms
    chapter_ranges: list[ArticleRange] = Field(min_length=1)
    section_ranges: list[ArticleRange] = Field(min_length=1)
    article_context_headings: TermList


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


@lru_cache(maxsize=None)
def _leaf_splitter_config(path: Path | None) -> LeafSplitterConfig:
    return load_config(LEAF_SPLITTER_FILE, LeafSplitterConfig, path=path)


def load_agent_card_config(path: Path | None = None) -> AgentCardConfig:
    """Return the validated agent card metadata, cached per path."""

    return _agent_card_config(path)


def load_leaf_splitter_config(path: Path | None = None) -> LeafSplitterConfig:
    """Return the validated splitter domain data, cached per path."""

    return _leaf_splitter_config(path)


def clear_config_cache() -> None:
    """Forget cached configuration so tests can reload or switch paths."""

    from app.configs.question_rules import _question_rules_config

    _agent_card_config.cache_clear()
    _leaf_splitter_config.cache_clear()
    _question_rules_config.cache_clear()
