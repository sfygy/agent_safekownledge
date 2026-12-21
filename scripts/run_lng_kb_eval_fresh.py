"""Fresh lng_kb_eval run for LNG-020: answer_question only, no archive replay.

Calls the full ``answer_question`` entry (Validator / L1 fallback / Kingbase
``valid='现行'`` re-read). Never calls ``search_keywords`` / ``search_vectors``
directly for scoring. Writes under a new output directory; ``--fresh`` never
reads prior interaction caches.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db_schema import OPENGAUSS_SCHEMA

DEFAULT_MAIN_ROOT = Path(r"G:\实习工作\lng_fastapi")
DEFAULT_SOURCE = DEFAULT_MAIN_ROOT / "导入文件lng_kb_eval"
DEFAULT_TEAM_EVAL = DEFAULT_MAIN_ROOT / "artifacts" / "team_eval"
DEFAULT_ARCHIVE = DEFAULT_MAIN_ROOT / "artifacts" / "eval" / "team_current_full_10_20261207"
DEFAULT_OUT = Path(r"C:\Users\10650\AppData\Local\Temp\lng020_eval")
EVAL_DB = "agents"
EVAL_COLLECTION = "clause_chunks_eval"
EXPECTED_LEAVES = 903
DOC_SPECS = (
    "fire",
    "it",
    "qggw02062",
    "qggw040083",
    "training",
    "szlng_asset",
    "syt6934",
    "hg20516",
    "hazchem2013",
    "safety_law",
)


def _load_dotenv_readonly(path: Path) -> None:
    """Load KEY=VALUE into os.environ without writing secrets to disk or logs."""

    if not path.is_file():
        raise SystemExit(f"缺少只读环境文件: {path}")
    from app.env import _load_dotenv

    _load_dotenv(path)


def _prepare_process_env(*, main_root: Path, force_eval_stores: bool) -> None:
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PGOPTIONS"] = "-c default_transaction_read_only=on"
    _load_dotenv_readonly(main_root / ".env")
    if force_eval_stores:
        os.environ["OPENGAUSS_DB"] = EVAL_DB
        os.environ["MILVUS_COLLECTION"] = EVAL_COLLECTION
    # Ensure storage_mapping / retrieval see the eval collection even if imported early.
    os.environ["MILVUS_COLLECTION"] = os.environ.get("MILVUS_COLLECTION", EVAL_COLLECTION)


def _assert_eval_stores() -> tuple[str, str]:
    db = os.environ.get("OPENGAUSS_DB", "").strip()
    coll = os.environ.get("MILVUS_COLLECTION", "").strip()
    if db != EVAL_DB:
        raise SystemExit(f"拒绝启动：OPENGAUSS_DB={db!r}，必须是 {EVAL_DB!r}")
    if coll != EVAL_COLLECTION:
        raise SystemExit(f"拒绝启动：MILVUS_COLLECTION={coll!r}，必须是 {EVAL_COLLECTION!r}")
    if OPENGAUSS_SCHEMA != "safeqa" or os.getenv("OPENGAUSS_SCHEMA", "safeqa") != "safeqa":
        raise SystemExit("仅允许只读评测 agents.safeqa")
    if os.getenv("PGOPTIONS") != "-c default_transaction_read_only=on":
        raise SystemExit("评测要求默认只读事务")
    return db, coll


def inventory_leaf_ids() -> tuple[set[str], set[str], dict[str, Any]]:
    """Read-only count of Kingbase + Milvus leaf ids (must both be 903 and equal).

    Kingbase alignment uses ``valid='现行'`` so the countable set matches the
    citeable rows that vector re-read and keyword search can return.
    """

    from pymilvus import MilvusClient

    from app.config import load_settings
    from app.retrieval import connect_kingbase

    settings = load_settings(ROOT)
    with connect_kingbase(readonly=True) as connection:
        state = connection.execute(
            "SELECT current_database() AS db, current_setting('transaction_read_only') AS ro"
        ).fetchone()
        if state["db"] != EVAL_DB or state["ro"] != "on":
            raise SystemExit("数据库或只读事务检查失败")
        total_row = connection.execute(f"SELECT COUNT(*) AS n FROM {OPENGAUSS_SCHEMA}.kb_leaf").fetchone()
        rows = connection.execute(
            f"SELECT leaf_id FROM {OPENGAUSS_SCHEMA}.kb_leaf WHERE valid = '现行'"
        ).fetchall()
    kb_ids = {str(row["leaf_id"]) for row in rows}
    kingbase_total = int(total_row["n"] if total_row else 0)
    client = MilvusClient(uri=settings.milvus_uri, token=settings.milvus_token or None)
    try:
        milvus_rows = client.query(
            collection_name=EVAL_COLLECTION,
            filter="",
            limit=EXPECTED_LEAVES + 1,
            output_fields=["leaf_id"],
            consistency_level="Strong",
        )
    finally:
        client.close()
    milvus_ids = {str(row["leaf_id"]) for row in milvus_rows}
    payload = {
        "kingbase_db": EVAL_DB,
        "opengauss_schema": OPENGAUSS_SCHEMA,
        "transaction_read_only": state["ro"],
        "milvus_collection": EVAL_COLLECTION,
        "kingbase_total_rows": kingbase_total,
        "kingbase_current_count": len(kb_ids),
        "kingbase_count": len(kb_ids),
        "milvus_count": len(milvus_ids),
        "leaf_id_sets_match": kb_ids == milvus_ids,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    if (
        len(kb_ids) != EXPECTED_LEAVES
        or kingbase_total != EXPECTED_LEAVES
        or len(milvus_ids) != EXPECTED_LEAVES
        or kb_ids != milvus_ids
    ):
        raise SystemExit(f"inventory 断言失败: {payload}")
    return kb_ids, milvus_ids, payload


class _PlanCaptureReporter:
    """Capture the published L2 plan_source without emitting artifacts."""

    def __init__(self) -> None:
        self.plan_source: str | None = None
        self.fallback_reason: str | None = None

    def bind_plan(self, plan: Any) -> None:
        return

    def bind_l2_plan(self, plan: Any) -> None:
        source = getattr(plan, "plan_source", None)
        value = getattr(source, "value", None)
        if value is None and source is not None:
            value = str(source)
        if value:
            self.plan_source = str(value)
        reason = getattr(plan, "fallback_reason", None)
        if reason:
            self.fallback_reason = str(reason)

    def publish_l2_replan(self, plan: Any) -> None:
        self.bind_l2_plan(plan)

    def on_step_start(self, step_id: str, milestone: str) -> None:
        return

    def on_step_end(self, step_id: str, milestone: str) -> None:
        return

    def on_parallel(self, branch: str, state: str) -> None:
        return


def load_questions(team_eval: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    from scripts.g1_eval_ground_truth import build_leaf_indexes, classify_question_mapping
    from scripts.run_retrieval_eval_mvp import _read_leaves, _read_questions_any

    leaves: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    for name in DOC_SPECS:
        folder = team_eval / name
        doc_leaves = _read_leaves(folder / "leaves.jsonl")
        doc_questions = _read_questions_any(folder / "questions.jsonl")
        by_id, by_locator = build_leaf_indexes(doc_leaves)
        locator_to_id = {loc: ids[0] for loc, ids in by_locator.items()}
        for question in doc_questions:
            status, ids, failures = classify_question_mapping(
                question,
                leaf_by_id=by_id,
                locator_to_id=locator_to_id,
            )
            if status != "ok" or failures or len(ids) != 1:
                raise SystemExit(f"题面映射失败: {question.get('question_id')} status={status} {failures}")
            row = dict(question)
            if "question_id" not in row and "case_id" in row:
                row["question_id"] = row["case_id"]
            row["correct_leaf_ids_mapped"] = ids
            row["doc_key"] = name
            questions.append(row)
        leaves.extend(doc_leaves)
    if len(questions) != 858:
        raise SystemExit(f"题量应为 858，实际 {len(questions)}")
    if len({leaf["leaf_id"] for leaf in leaves}) != EXPECTED_LEAVES:
        raise SystemExit(f"叶子应为 {EXPECTED_LEAVES}，实际 {len(leaves)}")
    return questions, leaves


def load_archive_hits(archive_dir: Path) -> set[str]:
    path = archive_dir / "details.csv"
    if not path.is_file():
        raise SystemExit(f"缺少归档 details.csv: {path}")
    hits: set[str] = set()
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if str(row.get("question_hit", "")).strip() in {"1", "true", "True"}:
                hits.add(str(row["question_id"]))
    if len(hits) != 714:
        raise SystemExit(f"归档命中集合应为 714，实际 {len(hits)}")
    return hits


def _candidate_rows(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, hit in enumerate(hits, start=1):
        rows.append(
            {
                "leaf_id": str(hit.get("leaf_id") or ""),
                "rank": index,
                "score": hit.get("score"),
                "locator": hit.get("locator"),
            }
        )
    return rows


def _gold_rank(rows: list[dict[str, Any]], gold_id: str) -> int | None:
    for row in rows:
        if row["leaf_id"] == gold_id:
            return int(row["rank"])
    return None


def answer_one(
    question: dict[str, Any],
    *,
    recall_limit: int,
    settings: Any,
) -> dict[str, Any]:
    """Run one question through answer_question with instrumented searches."""

    from app import retrieval
    from app.query import answer_question, classify_query, get_last_select_diagnostics, preflight_query

    qid = str(question["question_id"])
    text = str(question["question"]).strip()
    gold_id = str(question["correct_leaf_ids_mapped"][0])
    keyword_hits: list[dict[str, Any]] = []
    vector_hits: list[dict[str, Any]] = []
    original_keyword = retrieval.search_keywords
    original_vector = retrieval.search_vectors
    plan_capture = _PlanCaptureReporter()

    def keyword_search(query: str, limit: int = 5) -> list[dict[str, Any]]:
        nonlocal keyword_hits
        keyword_hits = original_keyword(query, limit=limit)
        return keyword_hits

    def vector_search(query: str, limit: int = 5) -> list[dict[str, Any]]:
        nonlocal vector_hits
        vector_hits = original_vector(query, limit=limit)
        return vector_hits

    intent = classify_query(text)
    preflight = preflight_query(text)
    started = time.perf_counter()
    result = answer_question(
        text,
        limit=5,
        recall_limit=recall_limit,
        conclude=None,
        keyword_search=keyword_search,
        vector_search=vector_search,
        l2_settings=settings,
        l1=plan_capture if getattr(settings, "l2_planner_enabled", False) else None,
    )
    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    output = result.get("output") if isinstance(result.get("output"), dict) else {}
    citations = output.get("citations") if isinstance(output.get("citations"), list) else []
    returned = []
    for item in citations:
        leaf_id = item.get("leaf_id") if isinstance(item, dict) else None
        if leaf_id and leaf_id not in returned:
            returned.append(str(leaf_id))
        if len(returned) >= 5:
            break

    kw_rows = _candidate_rows(keyword_hits)
    vec_rows = _candidate_rows(vector_hits)
    kw_ids = {row["leaf_id"] for row in kw_rows}
    drop_reasons: list[dict[str, str]] = []
    for row in vec_rows:
        if row["leaf_id"] not in kw_ids and (output.get("question_type") or intent.question_type) in {
            "条款规定类",
            "数值参数类",
            "物料设备属性类",
        }:
            drop_reasons.append({"leaf_id": row["leaf_id"], "reason": "recall_only"})

    select_diag = {}
    raw_diag = output.get("selection_diagnostics")
    if isinstance(raw_diag, dict) and raw_diag:
        select_diag = dict(raw_diag)
    else:
        select_diag = get_last_select_diagnostics()
    fallback_fired = list(select_diag.get("fallback_fired") or [])
    hit_positions = [returned.index(gold_id) + 1] if gold_id in returned else []
    question_hit = 1 if hit_positions else 0
    plan_source = output.get("plan_source") or plan_capture.plan_source
    fallback_reason = output.get("fallback_reason") or plan_capture.fallback_reason
    ontology = output.get("ontology") if isinstance(output.get("ontology"), dict) else {}
    if plan_source is None:
        if output.get("answer_status") == "out_of_scope":
            plan_source = "out_of_scope"
        elif getattr(settings, "l2_planner_enabled", False):
            plan_source = "l2_enabled"
        else:
            plan_source = "l1_graph"

    predicted_type = output.get("question_type") or intent.question_type
    if predicted_type in {"条款规定类", "数值参数类", "物料设备属性类"}:
        admitted = gold_id in kw_ids
    else:
        admitted = gold_id in kw_ids or any(row["leaf_id"] == gold_id for row in vec_rows)

    funnel = {
        "question_id": qid,
        "scope": intent.scope,
        "preflight_route": preflight.route,
        "predicted_question_type": predicted_type,
        "keyword_candidates": kw_rows,
        "vector_candidates": vec_rows,
        "drop_reasons": drop_reasons,
        "fallback_fired": fallback_fired,
        "pool_size_after": select_diag.get("pool_size_after"),
        "strong_hit_truncated": select_diag.get("strong_hit_truncated"),
        "final_citation_ids": returned,
        "gold_id": gold_id,
        "gold_keyword_rank": _gold_rank(kw_rows, gold_id),
        "gold_vector_rank": _gold_rank(vec_rows, gold_id),
        "plan_source": plan_source,
        "fallback_reason": fallback_reason,
        "ontology_adapter": ontology.get("adapter"),
    }

    detail = {
        "question_id": qid,
        "question": text,
        "doc_key": question.get("doc_key"),
        "question_type": output.get("question_type") or intent.question_type,
        "notes": question.get("notes", ""),
        "eval_status": "valid",
        "answer_status": output.get("answer_status", "unknown"),
        "status": result.get("status"),
        "returned_count": len(returned),
        "returned_leaf_ids": returned,
        "correct_leaf_ids": [gold_id],
        "hit_leaf_ids": [gold_id] if question_hit else [],
        "hit_positions": [str(pos) for pos in hit_positions],
        "question_hit": question_hit,
        "latency_ms": latency_ms,
        "top1": returned[0] if len(returned) > 0 else "",
        "top2": returned[1] if len(returned) > 1 else "",
        "top3": returned[2] if len(returned) > 2 else "",
        "top4": returned[3] if len(returned) > 3 else "",
        "top5": returned[4] if len(returned) > 4 else "",
        "completed_searches": sorted(set(output.get("paths_used") or []) & {"keyword", "vector"}),
        "plan_source": plan_source,
        "fallback_reason": fallback_reason,
        "fallback_fired": fallback_fired,
        "admitted": int(bool(admitted)),
        "gold_keyword_rank": funnel["gold_keyword_rank"],
        "gold_vector_rank": funnel["gold_vector_rank"],
        "funnel": funnel,
        "speech_preview": str(result.get("speech") or "")[:240],
    }
    return detail


def reciprocal_rank(hit_positions: list[str]) -> float:
    if not hit_positions:
        return 0.0
    return 1.0 / float(hit_positions[0])


def compute_rich_metrics(details: list[dict[str, Any]], archive_hits: set[str]) -> dict[str, Any]:
    total = len(details)
    knowledge = [row for row in details if row.get("answer_status") != "out_of_scope"]
    routed = [row for row in details if row.get("answer_status") == "out_of_scope"]
    hit_at = {k: 0 for k in (1, 3, 5)}
    mrr_sum = 0.0
    citation_total = 0
    correct_citations = 0
    fallback_counter: Counter[str] = Counter()
    admitted = 0
    recall_at_k = 0
    for row in details:
        positions = [int(pos) for pos in row.get("hit_positions") or []]
        rank = positions[0] if positions else None
        if rank is not None:
            if rank <= 1:
                hit_at[1] += 1
            if rank <= 3:
                hit_at[3] += 1
            if rank <= 5:
                hit_at[5] += 1
            mrr_sum += 1.0 / rank
        citation_total += int(row.get("returned_count") or 0)
        correct_citations += len(row.get("hit_leaf_ids") or [])
        for item in row.get("fallback_fired") or []:
            fallback_counter[str(item)] += 1
        if row.get("admitted"):
            admitted += 1
        kw_rank = row.get("gold_keyword_rank")
        vec_rank = row.get("gold_vector_rank")
        if (isinstance(kw_rank, int) and kw_rank <= int(row.get("recall_limit") or 8)) or (
            isinstance(vec_rank, int) and vec_rank <= int(row.get("recall_limit") or 8)
        ):
            recall_at_k += 1

    evaluated_ids = {str(row["question_id"]) for row in details}
    archive_subset = archive_hits & evaluated_ids
    fresh_hits = {str(row["question_id"]) for row in details if row.get("question_hit")}
    added = sorted(fresh_hits - archive_subset)
    regressed = sorted(archive_subset - fresh_hits)

    per_doc: dict[str, dict[str, Any]] = {}
    for row in details:
        key = str(row.get("doc_key") or "unknown")
        bucket = per_doc.setdefault(key, {"total": 0, "hits": 0})
        bucket["total"] += 1
        bucket["hits"] += int(row.get("question_hit") or 0)
    for key, bucket in per_doc.items():
        bucket["hit_at_5"] = bucket["hits"] / bucket["total"] if bucket["total"] else 0.0

    lowest = min(per_doc.items(), key=lambda item: item[1]["hit_at_5"]) if per_doc else ("", {"hit_at_5": 0.0})

    return {
        "total_questions": total,
        "knowledge_questions": len(knowledge),
        "routed_questions": len(routed),
        "hit_at_1": hit_at[1],
        "hit_at_3": hit_at[3],
        "hit_at_5": hit_at[5],
        "hit_at_1_rate": hit_at[1] / total if total else 0.0,
        "hit_at_3_rate": hit_at[3] / total if total else 0.0,
        "hit_at_5_rate": hit_at[5] / total if total else 0.0,
        "mrr": mrr_sum / total if total else 0.0,
        "recall_at_k": recall_at_k,
        "recall_at_k_rate": recall_at_k / total if total else 0.0,
        "admission_survival": admitted,
        "admission_survival_rate": admitted / total if total else 0.0,
        "citation_total": citation_total,
        "citation_precision": (correct_citations / citation_total) if citation_total else 0.0,
        "fallback_fired_counts": dict(fallback_counter),
        "answer_status_distribution": dict(Counter(str(row.get("answer_status")) for row in details)),
        "knowledge_hit_at_5": sum(1 for row in knowledge if row.get("question_hit")),
        "routed_hit_at_5": sum(1 for row in routed if row.get("question_hit")),
        "per_doc": per_doc,
        "per_doc_lowest": {"doc_key": lowest[0], **lowest[1]},
        "vs_archive_714": {
            "archive_hits_full": len(archive_hits),
            "archive_hits_in_eval_subset": len(archive_subset),
            "fresh_hits": len(fresh_hits),
            "evaluated_questions": len(evaluated_ids),
            "added": added,
            "added_count": len(added),
            "regressed": regressed,
            "regressed_count": len(regressed),
        },
        "note": "hit@K 是 gold 叶子是否出现在最多 K 条引用中，不是回答正确率。",
    }


def write_run_outputs(out_dir: Path, summary: dict[str, Any], details: list[dict[str, Any]]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with (out_dir / "funnel.jsonl").open("w", encoding="utf-8") as handle:
        for row in details:
            handle.write(json.dumps(row.get("funnel") or {}, ensure_ascii=False) + "\n")
    fieldnames = [
        "question_id",
        "doc_key",
        "question",
        "question_type",
        "answer_status",
        "question_hit",
        "hit_positions",
        "returned_leaf_ids",
        "correct_leaf_ids",
        "admitted",
        "gold_keyword_rank",
        "gold_vector_rank",
        "fallback_fired",
        "plan_source",
        "latency_ms",
        "top1",
        "top2",
        "top3",
        "top4",
        "top5",
    ]
    with (out_dir / "details.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in details:
            flat = {name: row.get(name, "") for name in fieldnames}
            for key in ("returned_leaf_ids", "correct_leaf_ids", "hit_positions", "fallback_fired"):
                if isinstance(flat.get(key), list):
                    flat[key] = ";".join(str(item) for item in flat[key])
            writer.writerow(flat)
    metrics = summary.get("metrics") or {}
    lines = [
        f"# LNG-020 fresh eval — recall_limit={summary.get('recall_limit')}",
        "",
        f"- started: {summary.get('started_at')}",
        f"- finished: {summary.get('finished_at')}",
        f"- l2_planner_enabled: {summary.get('l2_planner_enabled')}",
        f"- l2_executor_enabled: {summary.get('l2_executor_enabled')}",
        f"- hit@1: {metrics.get('hit_at_1')} ({metrics.get('hit_at_1_rate')})",
        f"- hit@3: {metrics.get('hit_at_3')} ({metrics.get('hit_at_3_rate')})",
        f"- hit@5: {metrics.get('hit_at_5')} ({metrics.get('hit_at_5_rate')})",
        f"- MRR: {metrics.get('mrr')}",
        f"- Recall@K: {metrics.get('recall_at_k')} ({metrics.get('recall_at_k_rate')})",
        f"- admission survival: {metrics.get('admission_survival')} ({metrics.get('admission_survival_rate')})",
        f"- citation precision: {metrics.get('citation_precision')}",
        f"- vs archive added/regressed: {metrics.get('vs_archive_714', {}).get('added_count')}/"
        f"{metrics.get('vs_archive_714', {}).get('regressed_count')}",
        f"- per-doc lowest: {metrics.get('per_doc_lowest')}",
        "",
        metrics.get("note", ""),
        "",
    ]
    (out_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


def run_recall(
    *,
    recall_limit: int,
    questions: list[dict[str, Any]],
    archive_hits: set[str],
    out_dir: Path,
    settings: Any,
    inventory_before: dict[str, Any],
    inventory_after_fn: Any,
    limit: int | None,
) -> dict[str, Any]:
    started = datetime.now(timezone.utc)
    details: list[dict[str, Any]] = []
    subset = questions[:limit] if limit else questions
    for index, question in enumerate(subset, start=1):
        detail = answer_one(question, recall_limit=recall_limit, settings=settings)
        detail["recall_limit"] = recall_limit
        details.append(detail)
        if index % 25 == 0 or index == len(subset):
            print(
                json.dumps(
                    {
                        "recall_limit": recall_limit,
                        "progress": index,
                        "total": len(subset),
                        "last_id": detail["question_id"],
                        "hit": detail["question_hit"],
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    inventory_after = inventory_after_fn()
    metrics = compute_rich_metrics(details, archive_hits)
    summary = {
        "dataset_id": f"lng020_fresh_recall_{recall_limit}",
        "kingbase_db": EVAL_DB,
        "milvus_collection": EVAL_COLLECTION,
        "recall_limit": recall_limit,
        "fresh": True,
        "total_questions": len(details),
        "started_at": started.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "l2_planner_enabled": bool(getattr(settings, "l2_planner_enabled", False)),
        "l2_executor_enabled": bool(getattr(settings, "l2_executor_enabled", False)),
        "planner_provider": getattr(settings, "planner_provider", ""),
        "planner_model": getattr(settings, "planner_model", ""),
        "inventory_before": inventory_before,
        "inventory_after": inventory_after,
        "metrics": metrics,
        "avg_latency_ms": round(sum(float(row["latency_ms"]) for row in details) / len(details), 2)
        if details
        else 0.0,
    }
    write_run_outputs(out_dir, summary, details)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", action="store_true", help="禁缓存实跑（本脚本默认不读旧 interaction）")
    parser.add_argument("--main-root", type=Path, default=DEFAULT_MAIN_ROOT)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE, help="导入文件lng_kb_eval 根目录（可核对）")
    parser.add_argument("--team-eval", type=Path, default=DEFAULT_TEAM_EVAL)
    parser.add_argument("--archive-dir", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--recall-limits", type=int, nargs="+", default=[8, 12, 15])
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 题（烟测）")
    parser.add_argument(
        "--l2-mode",
        choices=("env", "on", "off"),
        default="env",
        help="env=跟随主 .env；on/off 强制开关 L2 planner+executor",
    )
    parser.add_argument("--inventory-only", action="store_true")
    args = parser.parse_args(argv)

    if not args.fresh and not args.inventory_only:
        raise SystemExit("必须显式传入 --fresh（禁缓存实跑）")
    if not args.source_dir.is_dir():
        raise SystemExit(f"源目录不存在: {args.source_dir}")

    _prepare_process_env(main_root=args.main_root, force_eval_stores=True)
    _assert_eval_stores()

    # Import app only after env is pinned.
    from app.config import load_settings

    _, _, before = inventory_leaf_ids()
    (args.out).mkdir(parents=True, exist_ok=True)
    (args.out / "inventory_before.json").write_text(
        json.dumps(before, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if args.inventory_only:
        print(json.dumps(before, ensure_ascii=False))
        return 0

    questions, _leaves = load_questions(args.team_eval)
    archive_hits = load_archive_hits(args.archive_dir)
    settings = load_settings(ROOT)
    if args.l2_mode == "on":
        settings = replace(settings, l2_planner_enabled=True, l2_executor_enabled=True)
    elif args.l2_mode == "off":
        settings = replace(settings, l2_planner_enabled=False, l2_executor_enabled=False)

    summaries: dict[str, Any] = {
        "worktree": str(ROOT),
        "fresh": True,
        "source_dir": str(args.source_dir),
        "team_eval": str(args.team_eval),
        "archive_dir": str(args.archive_dir),
        "l2_mode": args.l2_mode,
        "l2_planner_enabled": settings.l2_planner_enabled,
        "l2_executor_enabled": settings.l2_executor_enabled,
        "planner_provider_set": bool(settings.planner_provider),
        "planner_model_set": bool(settings.planner_model),
        "runs": {},
    }

    def after_inventory() -> dict[str, Any]:
        _, _, payload = inventory_leaf_ids()
        return payload

    for recall_limit in args.recall_limits:
        out_dir = args.out / f"recall_{recall_limit}"
        summary = run_recall(
            recall_limit=recall_limit,
            questions=questions,
            archive_hits=archive_hits,
            out_dir=out_dir,
            settings=settings,
            inventory_before=before,
            inventory_after_fn=after_inventory,
            limit=args.limit,
        )
        summaries["runs"][str(recall_limit)] = {
            "out_dir": str(out_dir),
            "metrics": summary["metrics"],
            "avg_latency_ms": summary["avg_latency_ms"],
            "l2_planner_enabled": summary["l2_planner_enabled"],
            "l2_executor_enabled": summary["l2_executor_enabled"],
        }

    _, _, after = inventory_leaf_ids()
    summaries["inventory_before"] = before
    summaries["inventory_after"] = after
    (args.out / "inventory_after.json").write_text(
        json.dumps(after, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (args.out / "comparison.json").write_text(
        json.dumps(summaries, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"out": str(args.out), "runs": list(summaries["runs"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
