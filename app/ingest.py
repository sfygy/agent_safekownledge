"""Idempotent load of reviewed leaves into KingbaseES and Milvus.

Leaf ids come from the reviewed JSONL. A repeated import updates the same
ids and does not allocate new ones. Only rows whose review status is 通过
are written. Vectors are refreshed only when the cited sentence changes.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.db_schema import OPENGAUSS_SCHEMA, normalize_leaf_row
from app.ingest_store import count_leaves, insert_batch, upsert_document, upsert_leaves
from app.leaf_schema import LEAF_FIELDS, validate_leaf_record
from app.site_databases import guard_knowledge_write
from app.storage_mapping import MILVUS_COLLECTION, MILVUS_PRIMARY_KEY, MILVUS_VECTOR_FIELD


APPROVED = "通过"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LEAVES = PROJECT_ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_REVIEW = PROJECT_ROOT / "artifacts" / "phase2" / "leaf_review.xlsx"
DEFAULT_MANIFEST = PROJECT_ROOT / "artifacts" / "phase2" / "leaf_manifest.json"


@dataclass
class IngestPlan:
    skipped: Counter[str] = field(default_factory=Counter)
    inserted: list[dict[str, Any]] = field(default_factory=list)
    updated: list[dict[str, Any]] = field(default_factory=list)
    unchanged: list[dict[str, Any]] = field(default_factory=list)
    vector_records: list[dict[str, Any]] = field(default_factory=list)

    @property
    def approved_count(self) -> int:
        return len(self.inserted) + len(self.updated) + len(self.unchanged)


def _canonical(record: dict[str, Any]) -> str:
    record = normalize_leaf_row(record)
    payload = {}
    for name in LEAF_FIELDS:
        value = record.get(name)
        if isinstance(value, tuple):
            value = list(value)
        payload[name] = value
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def plan_ingest(
    records: list[dict[str, Any]],
    review_status: dict[str, str],
    existing: dict[str, dict[str, Any]],
) -> IngestPlan:
    """Choose inserts and updates without minting leaf ids."""

    plan = IngestPlan()
    for record in records:
        status = (review_status.get(str(record["leaf_id"])) or "待复核").strip() or "待复核"
        if status != APPROVED:
            plan.skipped[status] += 1
            continue
        current = existing.get(str(record["leaf_id"]))
        if current is None:
            plan.inserted.append(record)
            plan.vector_records.append(record)
            continue
        if _canonical(current) == _canonical(record):
            plan.unchanged.append(record)
            continue
        plan.updated.append(record)
        if current.get("text") != record.get("text"):
            plan.vector_records.append(record)
    return plan


def _within_project(path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(PROJECT_ROOT):
        raise ValueError("path is outside the project")
    return resolved


def _read_leaves(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        record = json.loads(line)
        errors.extend(validate_leaf_record(record, line_number=line_number))
        records.append(record)
    if errors:
        raise ValueError("\n".join(errors))
    return records


def _read_review_status(path: Path) -> dict[str, str]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["复核清单"]
        rows = sheet.iter_rows(values_only=True)
        header = next(rows, None)
        if not header:
            return {}
        names = ["" if value is None else str(value) for value in header]
        id_index = names.index("leaf_id")
        status_index = names.index("复核状态")
        status: dict[str, str] = {}
        for row in rows:
            if not row or row[id_index] in (None, ""):
                continue
            value = row[status_index]
            status[str(row[id_index])] = "" if value is None else str(value).strip()
        return status
    finally:
        workbook.close()


def ingest_reviewed(
    leaves_path: Path | None = None,
    review_path: Path | None = None,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Upsert approved leaves and refresh vectors for changed sentences."""

    guard_knowledge_write()
    leaves_file = _within_project(leaves_path or DEFAULT_LEAVES)
    review_file = _within_project(review_path or DEFAULT_REVIEW)
    manifest_file = _within_project(manifest_path or DEFAULT_MANIFEST)
    records = _read_leaves(leaves_file)
    review_status = _read_review_status(review_file)
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    source = manifest["source_pdf"]

    from app.retrieval import connect_kingbase

    with connect_kingbase(readonly=False) as connection:
        existing_rows = connection.execute(
            f"SELECT {', '.join(LEAF_FIELDS)} FROM {OPENGAUSS_SCHEMA}.kb_leaf WHERE leaf_id = ANY(%s)",
            ([str(record["leaf_id"]) for record in records],),
        ).fetchall()
        existing = {row["leaf_id"]: row for row in existing_rows}
        plan = plan_ingest(records, review_status, existing)
        to_write = plan.inserted + plan.updated
        if to_write:
            upsert_document(connection, source)
            insert_batch(connection, source, plan.approved_count, str(leaves_file.relative_to(PROJECT_ROOT)))
            upsert_leaves(connection, to_write)
        leaf_count = count_leaves(connection)
        connection.commit()

    milvus_upserted = 0
    if plan.vector_records:
        from app.retrieval import _embedder, _milvus

        vectors = _embedder().encode([str(record["text"]) for record in plan.vector_records])
        _milvus().upsert(
            MILVUS_COLLECTION,
            [
                {MILVUS_PRIMARY_KEY: record["leaf_id"], MILVUS_VECTOR_FIELD: vector}
                for record, vector in zip(plan.vector_records, vectors)
            ],
        )
        milvus_upserted = len(plan.vector_records)

    return {
        "status": "completed",
        "approved": plan.approved_count,
        "skipped": sum(plan.skipped.values()),
        "skipped_by_status": dict(plan.skipped),
        "inserted": len(plan.inserted),
        "updated": len(plan.updated),
        "unchanged": len(plan.unchanged),
        "milvus_upserted": milvus_upserted,
        "generated_leaf_ids": 0,
        "leaf_count": int(leaf_count),
    }
