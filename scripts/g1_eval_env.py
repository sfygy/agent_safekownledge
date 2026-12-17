"""Kingbase / Milvus eval isolation checks (Gate G1.2)."""

from __future__ import annotations

import os
import re
from pathlib import Path

from scripts.load_guards import PROTECTED_DATABASES, PRODUCTION_OPENGAUSS_DB, PRODUCTION_MILVUS_COLLECTION

EVAL_OPENGAUSS_DB = "lng_kb_eval"
EVAL_MILVUS_COLLECTION = "clause_chunks_eval"

FORBIDDEN_DATASET_LABELS = frozenset(
    {
        "baseline",
        "baseline_v1",
        "production",
        *PROTECTED_DATABASES,
        "clause_chunks",
    }
)

FAKE_LEAF_ID_FOR_I4 = "kb-safety-2026-000000000000"


def current_kingbase_db() -> str:
    raw = os.getenv("OPENGAUSS_DB", PRODUCTION_OPENGAUSS_DB).strip()
    return raw or PRODUCTION_OPENGAUSS_DB


def current_milvus_collection() -> str:
    raw = os.getenv("MILVUS_COLLECTION", PRODUCTION_MILVUS_COLLECTION).strip()
    return raw or PRODUCTION_MILVUS_COLLECTION


def require_isolated_eval_process() -> tuple[str, str]:
    """Refuse to run retrieval eval while pointed at production stores."""
    kb = current_kingbase_db()
    coll = current_milvus_collection()
    if kb in PROTECTED_DATABASES:
        raise SystemExit(
            f"评测拒绝：OPENGAUSS_DB={kb!r}；请设 OPENGAUSS_DB={EVAL_OPENGAUSS_DB}"
        )
    if coll == PRODUCTION_MILVUS_COLLECTION:
        raise SystemExit(
            f"评测拒绝：MILVUS_COLLECTION={coll!r}；"
            f"请设 MILVUS_COLLECTION={EVAL_MILVUS_COLLECTION}"
        )
    return kb, coll


def assert_dataset_label(dataset_id: str) -> None:
    normalized = dataset_id.strip().lower()
    if not normalized:
        raise SystemExit("--dataset-id 不能为空")
    if normalized in FORBIDDEN_DATASET_LABELS:
        raise SystemExit(
            f"--dataset-id={dataset_id!r} 为生产/baseline 标签，禁止在评测脚本中使用"
        )


def dotenv_lacks_eval_variables(env_path: Path) -> tuple[bool, list[str]]:
    """I7: project .env must not pin eval isolation variables."""
    if not env_path.is_file():
        return True, []
    violations: list[str] = []
    pattern = re.compile(r"^\s*(OPENGAUSS_DB|MILVUS_COLLECTION)\s*=", re.IGNORECASE)
    for line_number, line in enumerate(env_path.read_text(encoding="utf-8").splitlines(), start=1):
        if pattern.match(line):
            violations.append(f"line {line_number}: {line.strip()}")
    return len(violations) == 0, violations