"""Gate G1.2 isolation acceptance (I1–I5, I7). Does not touch production writers."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import load_settings
from app.retrieval import fetch_leaves, get_current_leaf
from app.storage_mapping import MILVUS_PRIMARY_KEY
from scripts.g1_eval_env import (
    EVAL_KINGBASE_DB,
    EVAL_MILVUS_COLLECTION,
    FAKE_LEAF_ID_FOR_I4,
    current_kingbase_db,
    current_milvus_collection,
    dotenv_lacks_eval_variables,
)
from scripts.load_guards import PRODUCTION_KINGBASE_DB, PRODUCTION_MILVUS_COLLECTION

BASELINE_JSONL = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_EXPECTED_JSONL = ROOT / "artifacts" / "gate1_eval_smoke" / "smoke_leaves.jsonl"


def leaf_ids_from_jsonl(path: Path) -> tuple[int, set[str]]:
    if not path.is_file():
        raise SystemExit(f"JSONL 不存在: {path}")
    ids: set[str] = set()
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                ids.add(str(json.loads(line)["leaf_id"]))
    return len(ids), ids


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


def _milvus_leaf_ids(collection: str) -> tuple[int, set[str]]:
    from pymilvus import MilvusClient

    settings = load_settings(ROOT)
    client = MilvusClient(uri=settings.milvus_uri, token=settings.milvus_token or None)
    if not client.has_collection(collection):
        return -1, set()
    stats = client.get_collection_stats(collection)
    row_count = int(stats.get("row_count", 0))
    if row_count <= 0:
        return row_count, set()
    found: set[str] = set()
    batch = 16384
    offset = 0
    while offset < row_count + batch:
        rows = client.query(
            collection_name=collection,
            filter=f"{MILVUS_PRIMARY_KEY} != ''",
            output_fields=[MILVUS_PRIMARY_KEY],
            limit=batch,
            offset=offset,
        )
        if not rows:
            break
        for row in rows:
            found.add(str(row[MILVUS_PRIMARY_KEY]))
        if len(rows) < batch:
            break
        offset += batch
    return row_count, found


def check_i2_eval_kingbase(
    eval_fp: dict[str, object],
    *,
    expected_count: int,
    expected_ids: set[str],
) -> dict[str, object]:
    eval_ids = set(eval_fp["leaf_ids"])  # type: ignore[arg-type]
    count = int(eval_fp["count"])
    ids_equal = eval_ids == expected_ids
    count_equal = count == expected_count
    ok = count_equal and ids_equal and count == len(expected_ids)
    return {
        "ok": ok,
        "expected_count": expected_count,
        "actual_count": count,
        "expected_ids_sorted": sorted(expected_ids),
        "actual_ids_sorted": sorted(eval_ids),
        "count_matches_batch": count_equal,
        "leaf_id_set_matches_batch": ids_equal,
        "eval_fingerprint": eval_fp,
    }


def check_i3_milvus_vs_kingbase(
    kingbase_ids: set[str],
    *,
    milvus_row_count: int,
    milvus_ids: set[str],
    collection: str,
) -> dict[str, object]:
    if milvus_row_count < 0:
        return {
            "ok": False,
            "eval_milvus_collection": collection,
            "milvus_row_count": milvus_row_count,
            "milvus_leaf_ids_count": 0,
            "kingbase_leaf_count": len(kingbase_ids),
            "ids_match": False,
            "kingbase_only": sorted(kingbase_ids),
            "milvus_only": [],
            "note": "collection 不存在",
        }
    kingbase_only = kingbase_ids - milvus_ids
    milvus_only = milvus_ids - kingbase_ids
    ids_match = kingbase_ids == milvus_ids
    count_match = len(kingbase_ids) == milvus_row_count == len(milvus_ids)
    ok = ids_match and count_match
    return {
        "ok": ok,
        "eval_milvus_collection": collection,
        "milvus_row_count": milvus_row_count,
        "milvus_leaf_ids_count": len(milvus_ids),
        "kingbase_leaf_count": len(kingbase_ids),
        "ids_match": ids_match,
        "row_count_matches_kingbase": count_match,
        "kingbase_only": sorted(kingbase_only)[:20],
        "milvus_only": sorted(milvus_only)[:20],
    }


def pick_i4_cross_lookup_id(
    baseline_ids: set[str],
    eval_ids: set[str],
) -> tuple[str, str]:
    """Return (leaf_id, strategy)."""
    baseline_only = sorted(baseline_ids - eval_ids)
    if baseline_only:
        return baseline_only[0], "baseline_only_not_in_eval"
    return FAKE_LEAF_ID_FOR_I4, "synthetic_fake_id"


def check_i4_cross_store(baseline_ids: set[str], eval_ids: set[str]) -> dict[str, object]:
    probe_id, strategy = pick_i4_cross_lookup_id(baseline_ids, eval_ids)
    cross = get_current_leaf(probe_id)
    empty_fetch = fetch_leaves([probe_id])
    # 评测进程内：baseline 独有 id 在评测库应查不到；若查到说明连错库或数据串库。
    if strategy == "baseline_only_not_in_eval":
        ok = cross is None and not empty_fetch
        expect = "production baseline id absent in eval DB"
    else:
        ok = cross is None and not empty_fetch
        expect = "synthetic id absent everywhere (all ids overlap baseline)"
    return {
        "ok": ok,
        "strategy": strategy,
        "probe_leaf_id": probe_id,
        "get_current_leaf": cross,
        "fetch_leaves_len": len(empty_fetch),
        "expectation": expect,
        "baseline_leaf_count": len(baseline_ids),
        "eval_leaf_count": len(eval_ids),
        "baseline_eval_overlap": len(baseline_ids & eval_ids),
    }


def check_i5_default_production_targets() -> dict[str, object]:
    """Spawn a clean subprocess without eval env vars (Gate §6.1 I5)."""
    snippet = (
        "import os\n"
        "for key in ('KINGBASE_DB', 'MILVUS_COLLECTION'):\n"
        "    os.environ.pop(key, None)\n"
        "from scripts.load_guards import kingbase_database_name, milvus_collection_name\n"
        f"assert kingbase_database_name() == {PRODUCTION_KINGBASE_DB!r}\n"
        f"assert milvus_collection_name() == {PRODUCTION_MILVUS_COLLECTION!r}\n"
    )
    child_env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("KINGBASE_DB", "MILVUS_COLLECTION")
    }
    completed = subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    ok = completed.returncode == 0
    return {
        "ok": ok,
        "returncode": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip()[-500:] if completed.stderr else "",
        "default_kingbase_db": PRODUCTION_KINGBASE_DB,
        "default_milvus_collection": PRODUCTION_MILVUS_COLLECTION,
    }


def _baseline_leaf_ids() -> set[str]:
    if not BASELINE_JSONL.is_file():
        raise SystemExit(f"baseline JSONL 不存在: {BASELINE_JSONL}")
    _, ids = leaf_ids_from_jsonl(BASELINE_JSONL)
    return ids


def _overlap_warning(eval_ids: set[str], baseline_ids: set[str]) -> str | None:
    overlap = sorted(eval_ids & baseline_ids)
    if overlap:
        return (
            f"评测库 leaf_id 与 baseline 重叠 {len(overlap)} 条（方案 §2.7 仅告警，不 fail）"
        )
    return None


def _finalize_passed(report: dict[str, object]) -> None:
    checks = report.get("checks", {})
    if not isinstance(checks, dict):
        report["passed"] = False
        return
    status_checks = [
        check
        for check in checks.values()
        if isinstance(check, dict) and ("ok" in check or "skipped" in check)
    ]
    incomplete = any(bool(check.get("skipped")) for check in status_checks)
    if incomplete:
        report["passed"] = False
        report["gate_status"] = "incomplete"
        return
    report["passed"] = all(
        bool(check.get("ok")) for check in status_checks
    )
    report["gate_status"] = "passed" if report["passed"] else "failed"


def run_checks(
    *,
    snapshot_production: bool,
    expected_jsonl: Path,
) -> dict[str, object]:
    expected_count, expected_ids = leaf_ids_from_jsonl(expected_jsonl)
    baseline_ids = _baseline_leaf_ids()

    report: dict[str, object] = {
        "checks": {},
        "expected_jsonl": str(expected_jsonl.relative_to(ROOT)),
        "expected_leaf_count": expected_count,
    }

    ok, violations = dotenv_lacks_eval_variables(ROOT / ".env")
    report["checks"]["I7"] = {"ok": ok, "violations": violations}

    prod_before = None
    if snapshot_production:
        try:
            prod_before = _leaf_fingerprint(PRODUCTION_KINGBASE_DB)
            report["checks"]["I1_production_snapshot"] = prod_before
        except SystemExit as exc:
            report["checks"]["I1"] = {"ok": False, "skipped": False, "error": str(exc)}
            _finalize_passed(report)
            return report
    else:
        report["checks"]["I1"] = {
            "ok": False,
            "skipped": True,
            "note": "未执行生产前后指纹；不能认定 I1 通过",
        }

    eval_fp = _leaf_fingerprint(EVAL_KINGBASE_DB)
    eval_ids = set(eval_fp["leaf_ids"])  # type: ignore[arg-type]
    report["checks"]["I2"] = check_i2_eval_kingbase(
        eval_fp,
        expected_count=expected_count,
        expected_ids=expected_ids,
    )
    overlap = _overlap_warning(eval_ids, baseline_ids)
    if overlap:
        report["leaf_id_overlap_warning"] = overlap

    milvus_row_count, milvus_ids = _milvus_leaf_ids(EVAL_MILVUS_COLLECTION)
    report["checks"]["I3"] = check_i3_milvus_vs_kingbase(
        eval_ids,
        milvus_row_count=milvus_row_count,
        milvus_ids=milvus_ids,
        collection=EVAL_MILVUS_COLLECTION,
    )

    report["checks"]["I4"] = check_i4_cross_store(baseline_ids, eval_ids)
    report["checks"]["I5"] = check_i5_default_production_targets()

    if snapshot_production and prod_before is not None:
        try:
            prod_after = _leaf_fingerprint(PRODUCTION_KINGBASE_DB)
            i1_ok = prod_before == prod_after
            report["checks"]["I1"] = {
                "ok": i1_ok,
                "skipped": False,
                "before": prod_before,
                "after": prod_after,
            }
        except SystemExit as exc:
            report["checks"]["I1"] = {"ok": False, "skipped": False, "error": str(exc)}

    _finalize_passed(report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jsonl",
        type=Path,
        default=DEFAULT_EXPECTED_JSONL,
        help="本批次导入的叶子 JSONL（I2 对照 N 与 leaf_id 集合）",
    )
    parser.add_argument(
        "--skip-production-snapshot",
        action="store_true",
        help="不连生产库做 I1（总 passed 将为 false，gate_status=incomplete）",
    )
    parser.add_argument("--report-json", type=Path, default=None)
    args = parser.parse_args()

    if current_kingbase_db() != EVAL_KINGBASE_DB:
        raise SystemExit(f"请先设 KINGBASE_DB={EVAL_KINGBASE_DB}")
    if current_milvus_collection() != EVAL_MILVUS_COLLECTION:
        raise SystemExit(f"请先设 MILVUS_COLLECTION={EVAL_MILVUS_COLLECTION}")

    expected_jsonl = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    report = run_checks(
        snapshot_production=not args.skip_production_snapshot,
        expected_jsonl=expected_jsonl,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.report_json:
        path = args.report_json if args.report_json.is_absolute() else ROOT / args.report_json
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    return 0 if report.get("passed") else 2


if __name__ == "__main__":
    raise SystemExit(main())
