"""The ``lng.local.execution_fact/v1`` contract."""

from __future__ import annotations

from typing import Any, Mapping

from pydantic import Field, model_validator

from app.l2.models.contracts import EXECUTION_FACT_SCHEMA, ExecutionFactStatus, _ContractModel
from app.l2.models.redaction import _redact_text


class ExecutionFact(_ContractModel):
    """A redacted, replayable fact about one executed plan step."""

    schema_: str = Field(default=EXECUTION_FACT_SCHEMA, alias="schema")
    step_id: str = Field(min_length=1, max_length=128)
    demand_index: int | None = Field(default=None, ge=0)
    path: str | None = Field(default=None, max_length=32)
    status: ExecutionFactStatus
    leaf_ids: list[str] = Field(default_factory=list, max_length=200)
    error_code: str | None = Field(default=None, max_length=128)
    elapsed_ms: float = Field(default=0, ge=0)
    completed_reason: str | None = Field(default=None, max_length=256)
    query: str = Field(default="", max_length=4000)

    @model_validator(mode="before")
    @classmethod
    def normalize_fact_keys(cls, value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        normalized = dict(value)
        if "step_id" not in normalized and "stepId" in normalized:
            normalized["step_id"] = normalized.pop("stepId")
        if "leaf_ids" not in normalized and "hit_leaf_ids" in normalized:
            normalized["leaf_ids"] = normalized.pop("hit_leaf_ids")
        return normalized

    @property
    def hit_leaf_ids(self) -> list[str]:
        """Name used by execution observers and diagnostics."""

        return list(self.leaf_ids)

    @property
    def schema(self) -> str:
        return self.schema_

    @model_validator(mode="after")
    def redact_query(self) -> "ExecutionFact":
        if self.path is not None and self.path not in {"ontology", "relation", "vector"}:
            raise ValueError("path 必须是 ontology、relation 或 vector")
        object.__setattr__(self, "query", _redact_text(self.query))
        return self
