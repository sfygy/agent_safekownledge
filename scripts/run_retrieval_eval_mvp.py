"""Gate retrieval eval MVP: in-process answer_question, Top-5 citations, G1.0 inputs."""

from __future__ import annotations

import argparse
import csv
import json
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

from app.config import Settings, load_settings
from app.l2.prompts import PLANNER_PROMPT_VERSION
from app.query import answer_question
from scripts.confirm_g1_data_contract import (
    _manifest_doc_id,
    _read_leaves,
    _read_questions,
)
from scripts.g1_eval_ground_truth import (
    build_leaf_indexes,
    classify_question_mapping,
    ground_truth_tokens,
)
from scripts.g1_eval_env import assert_dataset_label, require_isolated_eval_process
from scripts.l2_eval import EvalTrace, citation_metrics, comparison_checks, plan_metrics

TOP_K = 5
PLAN_METRICS = (
    "plan_valid_rate",
    "required_path_recall",
    "unauthorized_path_rate",
    "execution_success_rate",
    "replan_rate",
)


def _normalize_question_row(record: dict[str, object]) -> dict[str, object]:
    row = dict(record)
    if "question_id" not in row and "case_id" in row:
        row["question_id"] = row["case_id"]
    if "notes" not in row and "note" in row:
        row["notes"] = row["note"]
    return row


def _read_questions_any(path: Path) -> list[dict[str, object]]:
    if path.suffix.lower() not in {".jsonl", ".ndjson", ".xlsx", ".xlsm"}:
        raise SystemExit(f"不支持的 --questions 格式: {path}")
    records = [_normalize_question_row(record) for record in _read_questions(path)]
    question_ids = [str(record.get("question_id", "")).strip() for record in records]
    if any(not question_id for question_id in question_ids):
        raise SystemExit("问题集存在空 question_id")
    duplicates = sorted(
        question_id
        for question_id, count in Counter(question_ids).items()
        if count > 1
    )
    if duplicates:
        raise SystemExit(f"问题集存在重复 question_id: {duplicates}")
    return records


def citation_leaf_ids(citations: list[dict[str, Any]]) -> list[str]:
    returned: list[str] = []
    for item in citations:
        leaf_id = item.get("leaf_id")
        if leaf_id and leaf_id not in returned:
            returned.append(str(leaf_id))
    return returned[:TOP_K]


def compute_metrics(valid_details: list[dict[str, object]]) -> dict[str, Any]:
    if not valid_details:
        return {
            "valid_questions": 0,
            "hit_questions": 0,
            "returned_total": 0,
            "correct_total": 0,
            "ground_truth_total": 0,
            "question_accuracy": "N/A",
            "retrieval_accuracy": "N/A",
            "avg_returned": "N/A",
        }
    hit_questions = sum(1 for row in valid_details if row.get("question_hit"))
    returned_total = sum(int(row.get("returned_count", 0)) for row in valid_details)
    correct_total = sum(len(row.get("hit_leaf_ids", [])) for row in valid_details)  # type: ignore[arg-type]
    ground_truth_total = sum(len(row.get("correct_leaf_ids", [])) for row in valid_details)  # type: ignore[arg-type]
    valid_count = len(valid_details)
    question_accuracy = hit_questions / valid_count
    retrieval_accuracy = (
        correct_total / returned_total if returned_total > 0 else "N/A"
    )
    avg_returned = returned_total / valid_count
    return {
        "valid_questions": valid_count,
        "hit_questions": hit_questions,
        "returned_total": returned_total,
        "correct_total": correct_total,
        "ground_truth_total": ground_truth_total,
        "question_accuracy": question_accuracy,
        "retrieval_accuracy": retrieval_accuracy,
        "avg_returned": avg_returned,
    }


def _mapping_record(row: dict[str, object]) -> dict[str, object]:
    mapped = dict(row)
    if "case_id" not in mapped and "question_id" in mapped:
        mapped["case_id"] = mapped["question_id"]
    return mapped


def run_eval(
    *,
    leaves: list[dict[str, object]],
    questions: list[dict[str, object]],
    dataset_id: str,
    kingbase_db: str,
    milvus_collection: str,
    overlap_warning: str | None,
    dry_run: bool,
    comparison_settings: Settings | None = None,
) -> tuple[dict[str, Any], list[dict[str, object]]]:
    leaf_by_id, locator_to_ids = build_leaf_indexes(leaves)
    locator_to_id = {loc: ids[0] for loc, ids in locator_to_ids.items()}

    started = datetime.now(timezone.utc)
    details: list[dict[str, object]] = []
    unmapped: list[dict[str, object]] = []
    not_current: list[dict[str, object]] = []
    status_dist: Counter[str] = Counter()
    latencies: list[float] = []

    for row in questions:
        qid = str(row.get("question_id", ""))
        mapping_row = _mapping_record(row)
        status, correct_ids, failures = classify_question_mapping(
            mapping_row,
            leaf_by_id=leaf_by_id,
            locator_to_id=locator_to_id,
        )
        tokens = ground_truth_tokens(mapping_row)
        base = {
            "question_id": qid,
            "question": row.get("question", ""),
            "question_type": row.get("question_type", ""),
            "notes": row.get("notes", ""),
            "ground_truth_tokens": tokens,
        }
        if status == "unmapped_empty":
            unmapped.append({**base, "reason": "empty_tokens"})
            details.append({**base, "eval_status": "unmapped_empty", "answer_status": "skipped"})
            continue
        if status == "unmapped_locator":
            unmapped.append({**base, "reason": "mapping_failed", "failed_tokens": failures})
            details.append({**base, "eval_status": "unmapped", "answer_status": "skipped"})
            continue
        if status == "not_current":
            not_current.append({**base, "non_current_leaf_ids": failures})
            details.append({**base, "eval_status": "not_current", "answer_status": "skipped"})
            continue

        question_text = str(row.get("question", "")).strip()
        trace = EvalTrace(comparison_settings) if comparison_settings is not None and not dry_run else None
        t0 = time.perf_counter()
        if dry_run:
            result = {
                "output": {
                    "answer_status": "dry_run",
                    "citations": [],
                }
            }
        else:
            options = trace.answer_options() if trace is not None else {}
            result = answer_question(question_text, limit=TOP_K, conclude=None, **options)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(latency_ms)

        output = result.get("output") or {}
        answer_status = str(output.get("answer_status", "unknown"))
        status_dist[answer_status] += 1
        citations = output.get("citations") or []
        returned_ids = citation_leaf_ids(citations)
        hit_ids = [leaf_id for leaf_id in returned_ids if leaf_id in set(correct_ids)]
        hit_positions = [str(returned_ids.index(leaf_id) + 1) for leaf_id in hit_ids]
        question_hit = 1 if hit_ids else 0

        tops = {f"top{idx}": returned_ids[idx - 1] if idx <= len(returned_ids) else "" for idx in range(1, 6)}
        details.append(
            {
                **base,
                "eval_status": "valid",
                "answer_status": answer_status,
                "returned_count": len(returned_ids),
                "returned_leaf_ids": returned_ids,
                "correct_leaf_ids": correct_ids,
                "hit_leaf_ids": hit_ids,
                "hit_positions": hit_positions,
                "question_hit": question_hit,
                "latency_ms": round(latency_ms, 2),
                **tops,
                **(trace.detail(result) if trace is not None else {}),
            }
        )

    valid_details = [row for row in details if row.get("eval_status") == "valid"]
    metrics = compute_metrics(valid_details)
    finished = datetime.now(timezone.utc)

    summary: dict[str, Any] = {
        "dataset_id": dataset_id,
        "kingbase_db": kingbase_db,
        "milvus_collection": milvus_collection,
        "dry_run": dry_run,
        "total_questions": len(questions),
        **metrics,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "answer_status_distribution": dict(status_dist),
        "unmapped_ground_truth": unmapped,
        "ground_truth_not_current": not_current,
        "leaf_id_overlap_warning": overlap_warning,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
    }
    if comparison_settings is not None:
        summary.update(citation_metrics(valid_details))
        if comparison_settings.l2_planner_enabled:
            summary.update(plan_metrics(valid_details))
    return summary, details


def write_outputs(out_dir: Path, summary: dict[str, Any], details: list[dict[str, object]]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    fieldnames = [
        "question_id",
        "question",
        "question_type",
        "eval_status",
        "answer_status",
        "returned_count",
        "returned_leaf_ids",
        "correct_leaf_ids",
        "hit_leaf_ids",
        "hit_positions",
        "question_hit",
        "latency_ms",
        "top1",
        "top2",
        "top3",
        "top4",
        "top5",
        "notes",
    ]
    trace_fields = []
    if "final_citations" in summary:
        trace_fields.extend(("citation_audit", "completed_searches"))
    if "plan_valid_rate" in summary:
        trace_fields.append("plan_evaluation")
    fieldnames.extend(trace_fields)
    with (out_dir / "details.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        for row in details:
            flat = dict(row)
            for key in ("returned_leaf_ids", "correct_leaf_ids", "hit_leaf_ids", "hit_positions"):
                if key in flat and isinstance(flat[key], list):
                    flat[key] = ";".join(str(item) for item in flat[key])
            for key in trace_fields:
                if key in flat:
                    flat[key] = json.dumps(flat[key], ensure_ascii=False)
            writer.writerow({name: flat.get(name, "") for name in fieldnames})

    qa = summary.get("question_accuracy")
    ra = summary.get("retrieval_accuracy")
    def markdown_cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        f"# 检索评测报告 — {summary.get('dataset_id')}",
        "",
        f"- Kingbase: `{summary.get('kingbase_db')}`",
        f"- Milvus: `{summary.get('milvus_collection')}`",
        f"- 运行模式: {'dry-run' if summary.get('dry_run') else '真实检索'}",
        f"- 总题数: {summary.get('total_questions')}",
        f"- 有效题数: {summary.get('valid_questions')}",
        f"- 命中题数: {summary.get('hit_questions')}",
        f"- 实际检索切片数量: {summary.get('returned_total')}",
        f"- 正确切片数量: {summary.get('correct_total')}",
        f"- 标准答案切片数量: {summary.get('ground_truth_total')}",
        f"- 问题准确率: {qa}",
        f"- 检索准确率: {ra}（分母为实际返回条数 {summary.get('returned_total')}）",
        f"- 平均返回条数 avg_returned: {summary.get('avg_returned')}",
        f"- 平均延迟 ms: {summary.get('avg_latency_ms')}",
        "",
    ]
    if summary.get("input_files"):
        lines.extend(
            [
                "## 输入文件",
                "",
                f"- 叶子 JSONL: `{summary['input_files'].get('jsonl')}`",
                f"- Manifest: `{summary['input_files'].get('manifest')}`",
                f"- 问题集: `{summary['input_files'].get('questions')}`",
                "",
            ]
        )
    if "final_citations" in summary:
        lines.extend([
            "## 最终引用回查",
            "",
            f"- 现行叶子原文核验通过 {summary['verified_current_citations']} / {summary['final_citations']} 条",
            "",
        ])
    if "plan_valid_rate" in summary:
        lines.extend(["## L2 计划指标", ""])
        lines.extend(f"- `{metric}` = {summary[metric]}" for metric in PLAN_METRICS)
        lines.append("")
    if summary.get("leaf_id_overlap_warning"):
        lines.append(f"## 数据说明\n\n- {summary['leaf_id_overlap_warning']}\n")
    if summary.get("unmapped_ground_truth"):
        lines.append("## unmapped_ground_truth\n")
        for item in summary["unmapped_ground_truth"]:
            lines.append(f"- `{item.get('question_id')}`: {item.get('reason')}")
    if summary.get("ground_truth_not_current"):
        lines.append("\n## ground_truth_not_current\n")
        for item in summary["ground_truth_not_current"]:
            lines.append(f"- `{item.get('question_id')}`")
    missed = [
        row
        for row in details
        if row.get("eval_status") == "valid" and not row.get("question_hit")
    ]
    lines.append("\n## 未命中问题\n")
    if missed:
        lines.extend(
            [
                "| question_id | question | answer_status | correct_leaf_ids | returned_leaf_ids |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for row in missed:
            lines.append(
                "| "
                + " | ".join(
                    markdown_cell(row.get(name, ""))
                    for name in (
                        "question_id",
                        "question",
                        "answer_status",
                        "correct_leaf_ids",
                        "returned_leaf_ids",
                    )
                )
                + " |"
            )
    else:
        lines.append("- 无")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _overlap_warning(leaves: list[dict[str, object]], baseline_path: Path) -> str | None:
    if not baseline_path.is_file():
        return None
    baseline_ids = {json.loads(line)["leaf_id"] for line in baseline_path.read_text(encoding="utf-8").splitlines() if line.strip()}
    eval_ids = {str(leaf["leaf_id"]) for leaf in leaves}
    overlap = sorted(baseline_ids & eval_ids)
    if overlap:
        return f"评测 JSONL 与 baseline 样例 leaf_id 重叠 {len(overlap)} 条（方案 §2.7 告警）"
    return None


def run_comparison(
    out_dir: Path,
    input_files: dict[str, str],
    **eval_args: Any,
) -> dict[str, Any]:
    """Run both modes over the same parsed inputs and isolated stores."""
    settings = load_settings()
    runs = {}
    for mode, enabled in (("l1", False), ("l2", True)):
        selected = replace(settings, l2_planner_enabled=enabled, l2_executor_enabled=enabled)
        summary, details = run_eval(comparison_settings=selected, **eval_args)
        summary["mode"] = mode
        summary["input_files"] = input_files
        if enabled:
            summary["planner_prompt_version"] = PLANNER_PROMPT_VERSION
        runs[mode] = (summary, details)

    l1, l2 = runs["l1"][0], runs["l2"][0]
    checks = comparison_checks(l1, l2)
    compared_metrics = (
        "valid_questions", "question_accuracy", "retrieval_accuracy",
        "final_citations", "verified_current_citations", "completed_searches",
    )
    comparison = {
        "dataset_id": l1["dataset_id"],
        "dry_run": l1["dry_run"],
        "kingbase_db": l1["kingbase_db"],
        "milvus_collection": l1["milvus_collection"],
        "ontology_adapter": "empty",
        "input_files": input_files,
        "l1": {metric: l1[metric] for metric in compared_metrics},
        "l2": {
            metric: l2[metric]
            for metric in (*compared_metrics, *PLAN_METRICS, "initial_plan_sources", "planner_prompt_version")
        },
        "checks": checks,
        "passed": not l1["dry_run"] and all(checks.values()),
    }
    for mode, (summary, details) in runs.items():
        write_outputs(out_dir / mode, summary, details)
    (out_dir / "comparison.json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return comparison


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, required=True, help="团队审核切片 JSONL")
    parser.add_argument("--manifest", type=Path, required=True, help="manifest JSON（校验 doc_id）")
    parser.add_argument("--questions", type=Path, required=True, help="问题 JSONL 或 Excel")
    parser.add_argument("--dataset-id", type=str, required=True, help="报告标签，如 team_batch_v1")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "eval" / "latest")
    parser.add_argument(
        "--compare-l2",
        action="store_true",
        help="复用同一题集和评测库运行 L1 与 L2，输出计划指标及最终引用回查",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只映射标准答案与写报告骨架，不调用 answer_question",
    )
    parser.add_argument(
        "--baseline-jsonl",
        type=Path,
        default=ROOT / "artifacts" / "phase2" / "leaves.jsonl",
        help="leaf_id 重叠告警对照",
    )
    args = parser.parse_args()

    if args.top_k != TOP_K:
        raise SystemExit(f"本 MVP 固定 top-k={TOP_K}，收到 {args.top_k}")

    assert_dataset_label(args.dataset_id)
    kingbase_db, milvus_collection = require_isolated_eval_process()

    jsonl_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    manifest_path = args.manifest if args.manifest.is_absolute() else ROOT / args.manifest
    questions_path = args.questions if args.questions.is_absolute() else ROOT / args.questions

    leaves = _read_leaves(jsonl_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_doc = _manifest_doc_id(manifest)
    doc_ids = {str(record["doc_id"]) for record in leaves}
    if len(doc_ids) != 1 or next(iter(doc_ids)) != manifest_doc:
        raise SystemExit("JSONL doc_id 与 manifest 不一致")

    questions = _read_questions_any(questions_path)
    overlap = _overlap_warning(leaves, args.baseline_jsonl if args.baseline_jsonl.is_absolute() else ROOT / args.baseline_jsonl)

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out if args.out.is_absolute() else ROOT / args.out
    if out_dir.name == "latest":
        out_dir = out_dir.parent / run_id

    eval_args = dict(
        leaves=leaves,
        questions=questions,
        dataset_id=args.dataset_id,
        kingbase_db=kingbase_db,
        milvus_collection=milvus_collection,
        overlap_warning=overlap,
        dry_run=args.dry_run,
    )
    input_paths = {"jsonl": jsonl_path, "manifest": manifest_path, "questions": questions_path}
    out_label = str(out_dir.relative_to(ROOT) if out_dir.is_relative_to(ROOT) else out_dir)
    if args.compare_l2:
        comparison_inputs = {
            name: path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)
            for name, path in input_paths.items()
        }
        comparison = run_comparison(out_dir, comparison_inputs, **eval_args)
        print(json.dumps({"out": out_label, "passed": comparison["passed"]}, ensure_ascii=False))
        return 0 if args.dry_run or comparison["passed"] else 1

    summary, details = run_eval(**eval_args)
    summary["input_files"] = {name: str(path) for name, path in input_paths.items()}
    write_outputs(out_dir, summary, details)
    print(json.dumps({"out": out_label, "valid_questions": summary["valid_questions"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
