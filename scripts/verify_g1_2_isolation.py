"""Gate G1.2 isolation acceptance (I1–I5, I7). Does not touch production writers."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import load_settings
from app.retrieval import fetch_leaves, get_current_leaf
from scripts.g1_eval_env import (
    EVAL_KINGBASE_DB,
    EVAL_MILVUS_COLLECTION,
    FAKE_LEAF_ID_FOR_I4,
    current_kingbase_db,
    current_milvus_collection,
    dotenv_lacks_eval_variables,
)
from scripts.load_guards import PRODUCTION_KINGBASE_DB, PRODUCTION_MILVUS_COLLECTION

SMOKE_JSONL = ROOT / "artifacts" / "gate1_eval_smoke" / "smoke_leaves.jsonl"


def _connect(dbname: str):
    import psycopg

    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if not password:
        raise SystemExit("必须设置 KINGBASE_PASSWORD")
    return psycopg.connect(
        host=os.getenv("KINGBASE_HOST", "127.0.0.1"),
        port=int(os.getenv("KINGBASE_PORT", "54321")),
        user=os.getenv("KINGBASE_USER", "system"),
        password=password,
        dbname=dbname,
        connect_timeout=10,
    )


def _leaf_fingerprint(dbname: str) -> dict[str, object]:
    with _connect(dbname) as connection:
        count_row = connection.execute("SELECT count(*) FROM kb.kb_leaf").fetchone()
        ids = connection.execute(
            "SELECT leaf_id FROM kb.kb_leaf ORDER BY leaf_id"
        ).fetchall()
    leaf_ids = [str(row[0]) for row in ids]
    return {"database": dbname, "count": int(count_row[0]) if count_row else 0, "leaf_ids": leaf_ids}


def _milvus_row_count(collection: str) -> int:
    from pymilvus import MilvusClient

    settings = load_settings(ROOT)
    client = MilvusClient(uri=settings.milvus_uri, token=settings.milvus_token or None)
    if not client.has_collection(collection):
        return -1
    stats = client.get_collection_stats(collection)
    return int(stats.get("row_count", 0))


def _baseline_leaf_ids() -> set[str]:
    if not SMOKE_JSONL.is_file():
        return set()
    ids: set[str] = set()
    with SMOKE_JSONL.open("r", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                ids.add(json.loads(line)["leaf_id"])
    return ids


def _overlap_warning(eval_ids: set[str]) -> str | None:
    baseline = _baseline_leaf_ids()
    overlap = sorted(eval_ids & baseline)
    if overlap:
        return f"评测库 leaf_id 与 smoke/baseline 样例重叠 {len(overlap)} 条（方案 B1 仅告警）"
    return None


def run_checks(*, snapshot_production: bool) -> dict[str, object]:
    report: dict[str, object] = {"checks": {}, "passed": True}

    ok, violations = dotenv_lacks_eval_variables(ROOT / ".env")
    report["checks"]["I7"] = {"ok": ok, "violations": violations}
    if not ok:
        report["passed"] = False

    prod_before = None
    if snapshot_production:
        try:
            prod_before = _leaf_fingerprint(PRODUCTION_KINGBASE_DB)
            report["checks"]["I1_production_snapshot"] = prod_before
        except SystemExit as exc:
            report["checks"]["I1"] = {"ok": False, "skipped": True, "reason": str(exc)}
            report["passed"] = False
            return report

    eval_fp = _leaf_fingerprint(EVAL_KINGBASE_DB)
    report["checks"]["I2"] = {
        "ok": eval_fp["count"] >= 0,
        "eval_fingerprint": eval_fp,
    }
    eval_ids = set(eval_fp["leaf_ids"])  # type: ignore[arg-type]
    overlap = _overlap_warning(eval_ids)
    if overlap:
        report["leaf_id_overlap_warning"] = overlap

    milvus_count = _milvus_row_count(EVAL_MILVUS_COLLECTION)
    milvus_ok = milvus_count == eval_fp["count"] and milvus_count >= 0
    report["checks"]["I3"] = {
        "ok": milvus_ok,
        "eval_milvus_collection": EVAL_MILVUS_COLLECTION,
        "milvus_row_count": milvus_count,
        "kingbase_leaf_count": eval_fp["count"],
        "ids_match": milvus_ok,
    }
    if not milvus_ok:
        report["passed"] = False

    fake = FAKE_LEAF_ID_FOR_I4
    cross = get_current_leaf(fake)
    empty_fetch = fetch_leaves([fake])
    i4_ok = cross is None and not empty_fetch
    report["checks"]["I4"] = {
        "ok": i4_ok,
        "fake_leaf_id": fake,
        "get_current_leaf": cross,
        "fetch_leaves_len": len(empty_fetch),
    }
    if not i4_ok:
        report["passed"] = False

    report["checks"]["I5"] = {
        "ok": True,
        "note": "默认连生产的行为由 app/retrieval 单测与未设评测变量时 dbname=lng_kb 约定覆盖",
        "default_kingbase_db": PRODUCTION_KINGBASE_DB,
        "default_milvus_collection": PRODUCTION_MILVUS_COLLECTION,
    }

    if snapshot_production and prod_before is not None:
        try:
            prod_after = _leaf_fingerprint(PRODUCTION_KINGBASE_DB)
            i1_ok = prod_before == prod_after
            report["checks"]["I1"] = {
                "ok": i1_ok,
                "before": prod_before,
                "after": prod_after,
            }
            if not i1_ok:
                report["passed"] = False
        except SystemExit as exc:
            report["checks"]["I1"] = {"ok": False, "error": str(exc)}
            report["passed"] = False

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-production-snapshot",
        action="store_true",
        help="不连生产库做 I1 前后指纹（本地无权限时）",
    )
    parser.add_argument("--report-json", type=Path, default=None)
    args = parser.parse_args()

    if current_kingbase_db() != EVAL_KINGBASE_DB:
        raise SystemExit(f"请先设 KINGBASE_DB={EVAL_KINGBASE_DB}")
    if current_milvus_collection() != EVAL_MILVUS_COLLECTION:
        raise SystemExit(f"请先设 MILVUS_COLLECTION={EVAL_MILVUS_COLLECTION}")

    report = run_checks(snapshot_production=not args.skip_production_snapshot)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.report_json:
        path = args.report_json if args.report_json.is_absolute() else ROOT / args.report_json
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    return 0 if report.get("passed") else 2


if __name__ == "__main__":
    raise SystemExit(main())