"""The evidence observation record shared by the observer and replanning."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EvidenceObservation:
    """The evidence state for one Demand after a plan has run."""

    demand_index: int
    answer_status: str
    sufficient: bool
    required_paths: tuple[str, ...] = ()
    executed_paths: tuple[str, ...] = ()
    missing_paths: tuple[str, ...] = ()
    can_replan: bool = False
    reason: str = ""
    keyword_error: bool = False
    vector_ok: bool = True
    hit_leaf_ids: tuple[str, ...] = ()
    result: dict[str, Any] = field(default_factory=dict)

    @property
    def remaining_paths(self) -> tuple[str, ...]:
        """Alias used by replanning callers when describing the evidence gap."""

        return self.missing_paths
