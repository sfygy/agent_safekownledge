"""Evidence observation for Gate E.

``observation`` holds the record, ``paths`` decides which knowledge paths a
Demand requires and which ones actually ran, and ``observer`` reads the
execution facts and answers with the same rules as ``app.query``. The path
helpers stay importable from ``app.l2.observer`` for callers that used the
single-module layout.
"""

from app.l2.observer.observation import EvidenceObservation
from app.l2.observer.observer import EvidenceObserver, observe_evidence
from app.l2.observer.paths import (
    _executed_paths,
    _fact_from_mapping,
    _is_optional_path,
    _required_paths,
)

__all__ = [
    "EvidenceObservation",
    "EvidenceObserver",
    "observe_evidence",
]
