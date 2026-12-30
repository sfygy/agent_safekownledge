"""Pydantic model and loader for ``app/configs/question_rules.yaml``.

The file holds term lists, the ten-type cue rules, the path mode table, and
the default retrieval limits. Regular expressions, state checks, fusion, and
selection algorithms stay in Python.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, AfterValidator, model_validator

from app.configs.loader import TermList, _non_blank_terms, load_config

QUESTION_RULES_FILE = "question_rules.yaml"

# The ten knowledge types are fixed by the design; a rule may only name one of them.
TEN_QUESTION_TYPES = (
    "条款规定类",
    "数值参数类",
    "流程步骤类",
    "职责归属类",
    "是否判定类",
    "概念原理类",
    "比较差异类",
    "查找定位类",
    "物料设备属性类",
    "案例经验类",
)
Path3Mode = Literal["recall_only", "required", "optional"]
OutOfScopeRoute = Literal["emergency", "realtime_query", "equipment_control"]
LeafTypeList = Annotated[list[str], Field(min_length=1), AfterValidator(_non_blank_terms)]


class TypeCard(BaseModel):
    """One equipment type card. The id is never an instance object id."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    label: str = Field(min_length=1)


class EquipmentCard(TypeCard):
    aliases: TermList


class EntityTerms(BaseModel):
    """Domain term lists used by entity extraction and anaphora checks."""

    model_config = ConfigDict(extra="forbid")

    work_types: TermList
    equipment: TermList
    hazards: TermList
    posts: TermList
    areas: TermList
    env_conditions: TermList
    clarify_equipment: TermList
    equipment_catalog: list[EquipmentCard] = Field(min_length=1)
    unspecified_card: TypeCard


class ReadingCues(BaseModel):
    """Cue words for splitting, negation, false premises, and conditions."""

    model_config = ConfigDict(extra="forbid")

    compound_cues: TermList
    false_negation: TermList
    negative_markers: TermList
    asks_for_conditions: TermList
    premise_cues: TermList
    procedure_cues: TermList
    ventilation_absent: TermList
    ventilation_present: str = Field(min_length=1)


class PathRules(BaseModel):
    """Path 1 table and the path 3 evidence mode per question type."""

    model_config = ConfigDict(extra="forbid")

    path3_mode: dict[str, Path3Mode]
    path1_never: TermList
    path1_always: TermList


class RealtimeContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge: TermList
    data: TermList


class IntentCues(BaseModel):
    """Scope markers and the fixed out-of-scope sentences."""

    model_config = ConfigDict(extra="forbid")

    emergency_markers: TermList
    realtime_markers: TermList
    realtime_context: dict[str, RealtimeContext] = Field(default_factory=dict)
    knowledge_cues: TermList
    opening_question_cues: TermList
    full_question_cues: TermList
    equipment_hints: TermList
    out_of_scope_speech: dict[OutOfScopeRoute, str] = Field(min_length=1)

    @model_validator(mode="after")
    def _known_markers(self) -> "IntentCues":
        if self.realtime_context.keys() - set(self.realtime_markers):
            raise ValueError("realtime_context 只能配置已有的 realtime_markers")
        return self


class QuestionTypeRule(BaseModel):
    """One question type and its cue words. File order is the match order."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1)
    markers: TermList


class SelectionRules(BaseModel):
    """Leaf-type pools per question type and the default retrieval limits."""

    model_config = ConfigDict(extra="forbid")

    exclusive_leaf_types: dict[str, LeafTypeList]
    boost_leaf_types: dict[str, LeafTypeList]
    vector_recall_only: TermList
    max_citations: int = Field(ge=1)
    strong_keyword_score: int = Field(ge=1)
    recall_floor: int = Field(ge=1)


class QuestionRulesConfig(BaseModel):
    """The validated content of ``question_rules.yaml``."""

    model_config = ConfigDict(extra="forbid")

    entities: EntityTerms
    reading: ReadingCues
    paths: PathRules
    intent: IntentCues
    question_types: list[QuestionTypeRule] = Field(min_length=1)
    selection: SelectionRules

    @model_validator(mode="after")
    def _types_are_consistent(self) -> "QuestionRulesConfig":
        named = {rule.type for rule in self.question_types} | {"条款规定类"}
        if named != set(TEN_QUESTION_TYPES):
            raise ValueError(f"question_types 必须恰好覆盖十类题型，实际为 {sorted(named)}")
        used = (
            set(self.paths.path3_mode)
            | set(self.paths.path1_never)
            | set(self.paths.path1_always)
            | set(self.selection.exclusive_leaf_types)
            | set(self.selection.boost_leaf_types)
            | set(self.selection.vector_recall_only)
        )
        unknown = sorted(used - set(TEN_QUESTION_TYPES))
        if unknown:
            raise ValueError(f"出现了十类题型之外的题型: {unknown}")
        if len(self.question_types) != len({rule.type for rule in self.question_types}):
            raise ValueError("question_types 中题型不能重复")
        recall_only = {kind for kind, mode in self.paths.path3_mode.items() if mode == "recall_only"}
        if recall_only != set(self.selection.vector_recall_only):
            raise ValueError("vector_recall_only 必须与 path3_mode 中 recall_only 的题型一致")
        return self


@lru_cache(maxsize=None)
def _question_rules_config(path: Path | None) -> QuestionRulesConfig:
    return load_config(QUESTION_RULES_FILE, QuestionRulesConfig, path=path)


def load_question_rules_config(path: Path | None = None) -> QuestionRulesConfig:
    """Return the validated question rules, cached per path."""

    return _question_rules_config(path)
