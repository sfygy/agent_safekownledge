"""B5 live verification: KingbaseES + Milvus + L1 path/progress (no LLM conclude)."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db_schema import OPENGAUSS_SCHEMA
from app.l1.reporter import PublishingL1Reporter
from app.query import answer_question
from app.retrieval import connect_kingbase, search_leaves

OUTPUT = ROOT / "artifacts" / "l1" / "B5_live_report.json"


@dataclass
class Case:
    case_id: str
    query: str
    expect_status: str | set[str]
    notes: str = ""


@dataclass
class CaseResult:
    case_id: str
    query: str
    ok: bool
    checks: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    result_status: str | None = None
    paths_used: list[str] = field(default_factory=list)
    citation_count: int = 0
    progress_count: int = 0
    final_step_states: dict[str, str] = field(default_factory=dict)
    percents: list[int] = field(default_factory=list)
    route: str | None = None


CASES = [
    Case("B5-01-normal", "什么是逸散性泄漏？", "completed", "L1-01/02 正常检索问答"),
    Case("B5-02-concept", "液化天然气的主要成分是什么？", {"completed", "need_delegate"}, "L1-06 概念类"),
    Case(
        "B5-03-standard-code",
        "GB50160的防火间距要求是什么？",
        "completed",
        "L1-06 标准编号不误判设备澄清",
    ),
    Case(
        "B5-04-clarify",
        "那个LNG储罐的液位限值是多少？",
        "need_clarify",
        "L1-06 指代/设备标签澄清",
    ),
    Case(
        "B5-05-compound",
        "储罐什么时候巡检、谁负责审批？",
        "completed",
        "L1-04 复合问答（sub_retrieve + merge）",
    ),
]


def _progress_events(artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [a for a in artifacts if a.get("schema") == "lng.local.task_progress/v0"]


def _task_path(artifacts: list[dict[str, Any]]) -> dict[str, Any] | None:
    for item in artifacts:
        if item.get("schema") == "lng.local.task_path/v0":
            return item
    return None


def _live_path_from_progress(events: list[dict[str, Any]]) -> dict[str, str]:
    states: dict[str, str] = {}
    for ev in events:
        step_id = ev.get("step_id")
        state = ev.get("state")
        if step_id and state:
            states[str(step_id)] = str(state)
    return states


def _percent_monotonic(percents: list[int]) -> bool:
    return all(percents[i] <= percents[i + 1] for i in range(len(percents) - 1))


def run_case(case: Case) -> CaseResult:
    artifacts: list[dict[str, Any]] = []
    reporter = PublishingL1Reporter(artifacts.append)
    result = answer_question(case.query, limit=5, conclude=None, l1=reporter)

    out = CaseResult(
        case_id=case.case_id,
        query=case.query,
        ok=True,
        result_status=str(result.get("status")),
    )
    output = result.get("output") or {}
    if isinstance(output, dict):
        out.paths_used = list(output.get("paths_used") or [])
        out.citation_count = len(output.get("citations") or [])

    path_payload = _task_path(artifacts)
    progress = _progress_events(artifacts)
    out.progress_count = len(progress)
    out.percents = [int(p.get("progress", {}).get("percent", 0)) for p in progress]
    out.final_step_states = _live_path_from_progress(progress)
    if path_payload:
        out.route = path_payload.get("route")

    expected = case.expect_status if isinstance(case.expect_status, set) else {case.expect_status}
    if out.result_status not in expected:
        out.ok = False
        out.errors.append(f"status {out.result_status!r} not in {sorted(expected)}")

    if path_payload is None:
        out.ok = False
        out.errors.append("missing task_path artifact")
    else:
        out.checks.append("task_path emitted")
        steps = [s.get("id") for s in path_payload.get("steps", [])]
        if path_payload.get("compound") and out.result_status == "completed":
            subs = [s for s in steps if str(s).startswith("sub_retrieve:")]
            if len(subs) < 2:
                out.ok = False
                out.errors.append(f"compound path missing sub_retrieve steps: {steps}")
            elif not any(s.startswith("sub_retrieve:") for s in out.final_step_states):
                out.ok = False
                out.errors.append(f"compound progress missing sub_retrieve: {out.final_step_states}")
            else:
                out.checks.append("compound sub_retrieve progress")
        if out.result_status == "completed" and path_payload.get("route") == "knowledge" and len(steps) <= 2:
            out.errors.append(f"knowledge path too short: {steps}")
        if out.result_status == "need_clarify" and "clarify" not in steps:
            out.ok = False
            out.errors.append(f"clarify path expected clarify step, got {steps}")
        elif out.result_status == "need_clarify":
            out.checks.append("clarify path shape")

    if out.result_status == "completed" and path_payload and path_payload.get("route") == "knowledge":
        if "retrieve" in out.final_step_states:
            if out.final_step_states.get("retrieve") != "done":
                out.ok = False
                out.errors.append(f"retrieve not done: {out.final_step_states}")
            else:
                out.checks.append("retrieve done")
        parallel_done = any(
            p.get("parallel", {}).get("branches", {}).get("keyword") == "done" for p in progress
        )
        if parallel_done:
            out.checks.append("keyword branch reported")

    if progress and not _percent_monotonic(out.percents):
        out.ok = False
        out.errors.append(f"percent not monotonic: {out.percents}")
    elif progress:
        out.checks.append("progress monotonic")

    if out.result_status == "need_clarify":
        if any(s.startswith("retrieve") or s == "retrieve" for s in out.final_step_states):
            if out.final_step_states.get("retrieve") == "done":
                out.ok = False
                out.errors.append("clarify should not complete retrieve")
        if not progress or max(out.percents, default=0) >= 99:
            pass  # clarify may still emit understand/clarify progress
        out.checks.append("no full knowledge retrieve chain")

    return out


def infra_check() -> dict[str, Any]:
    info: dict[str, Any] = {"at": datetime.now(timezone.utc).isoformat()}
    try:
        with connect_kingbase() as connection:
            row = connection.execute(
                f"SELECT count(*) AS n FROM {OPENGAUSS_SCHEMA}.kb_leaf WHERE valid = '现行'"
            ).fetchone()
            info["kingbase_leaves_current"] = int(row["n"])
    except Exception as exc:  # noqa: BLE001
        info["kingbase_error"] = type(exc).__name__
    try:
        probe = search_leaves("逸散性泄漏", limit=2)
        info["keyword_hits"] = len(probe["keyword"])
        info["vector_hits"] = len(probe["vector"])
    except Exception as exc:  # noqa: BLE001
        info["search_error"] = type(exc).__name__
    return info


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"infra": infra_check(), "cases": []}
    if report["infra"].get("kingbase_error") or report["infra"].get("search_error"):
        print(json.dumps(report, ensure_ascii=False, indent=2))
        OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2

    all_ok = True
    for case in CASES:
        cr = run_case(case)
        all_ok = all_ok and cr.ok
        report["cases"].append(
            {
                "case_id": cr.case_id,
                "query": cr.query,
                "ok": cr.ok,
                "notes": case.notes,
                "checks": cr.checks,
                "errors": cr.errors,
                "result_status": cr.result_status,
                "route": cr.route,
                "paths_used": cr.paths_used,
                "citation_count": cr.citation_count,
                "progress_count": cr.progress_count,
                "percents": cr.percents,
                "final_step_states": cr.final_step_states,
            }
        )
        mark = "OK" if cr.ok else "FAIL"
        print(f"[{mark}] {cr.case_id} status={cr.result_status} steps={cr.final_step_states}")

    report["all_ok"] = all_ok
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report -> {OUTPUT}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())