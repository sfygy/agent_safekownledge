"""Single-process L1 diagnostic. Run python -m scripts.trace_retrieval --help."""

import argparse
import json
import logging
import math
import os
import statistics
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

from scripts import run_lng_kb_eval_fresh as fresh


def cases(path, ids):
    missing = set(ids)
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        row = json.loads(line)
        key = row["question_id"]
        if not ids or key in ids:
            missing.discard(key)
            yield key, row.get("colloquial_question") or row["question"], row["gold_leaf_id"]
    if missing:
        raise ValueError(f"题号不存在 {sorted(missing)}")


def leaf_ids(rows):
    return [row["leaf_id"] for row in rows]


def locate(step, gold):
    if not gold:
        return None
    if gold not in step["keyword"] + step["vector"]:
        return "recall"
    for stage in ("merged", "filtered_rrf", "competitive", "chosen"):
        if gold not in step[stage]:
            return {"merged": "vector_gate", "filtered_rrf": "selection_filter",
                    "competitive": "competitive", "chosen": "top_k"}[stage]
    return "selected"


def trace(key, text, gold, settings, recall=8, benchmark=False):
    """Wrap the real join and selection calls only in this isolated CLI process."""
    from app.agent_graph import paths
    from app.query import classify_query, composer, preflight_query, selection, switches
    from app.query.question_types import has_numeric_expression
    from app.query.rules import _QUESTION_TYPE_RULES

    intent = classify_query(text)
    plan = preflight_query(text)
    steps = []
    gate = paths.filter_vector_hits
    select = composer.select_citations
    competitive = selection._competitive

    def record_gate(kind, keywords, vectors):
        admitted = gate(kind, keywords, vectors)
        steps.append(dict(gate_type=kind, keyword=leaf_ids(keywords), vector=leaf_ids(vectors),
                          vector_scores=[row.get("score") for row in vectors],
                          admitted=leaf_ids(admitted)))
        return admitted

    def record_order(pool, scores):
        ranked = competitive(pool, scores)
        steps[-1].update(filtered_rrf=leaf_ids(pool), scores=scores, competitive=leaf_ids(ranked))
        return ranked

    def record_select(hits, kind, limit, query=""):
        step = steps[-1]
        step.update(query=query, question_type=kind, merged=leaf_ids(hits),
                    cues=[cue for name, cues in _QUESTION_TYPE_RULES if name == kind
                          for cue in cues if cue in "".join(query.split())])
        if kind == "数值参数类":
            step["complete"] = leaf_ids(filter(selection._complete_limit, hits))
            step["numbered"] = [h["leaf_id"] for h in hits if has_numeric_expression(h.get("text") or "")]
        chosen = select(hits, kind, limit, query)
        step["chosen"] = leaf_ids(chosen)
        step["diagnostics"] = selection.get_last_select_diagnostics()
        step["gold_stage"] = locate(step, gold)
        stages = ("keyword", "vector", "admitted", "filtered_rrf", "competitive", "chosen")
        step["gold_ranks"] = {name: step[name].index(gold) + 1 if gold in step[name] else None
                              for name in stages}
        return chosen

    question = dict(question_id=key, question=text, correct_leaf_ids_mapped=[gold])
    if benchmark:
        result = fresh.answer_one(question, recall_limit=recall, settings=settings)
    else:
        with (
            patch.object(paths, "filter_vector_hits", record_gate),
            patch.object(composer, "select_citations", record_select),
            patch.object(selection, "_competitive", record_order),
        ):
            result = fresh.answer_one(question, recall_limit=recall, settings=settings)
    final = result["returned_leaf_ids"]
    if plan.route == "knowledge" and result["completed_searches"] != ["keyword", "vector"]:
        raise RuntimeError(f"{key} 检索未完成，不能计作未命中")
    if plan.route == "knowledge" and not benchmark and not steps:
        raise RuntimeError(f"{key} 未采集到检索阶段")
    return dict(question_id=key, question=text, gold=gold, scope=intent.scope, route=plan.route,
                question_type=plan.question_type, entities=plan.entities, conditions=plan.conditions,
                gate=switches.vector_gate_mode(), threshold=switches.vector_min_score(),
                steps=steps, final=final, status=result["answer_status"], latency_ms=result["latency_ms"],
                rank=final.index(gold) + 1 if gold in final else None)


def metrics(ranks, times):
    times = sorted(times)
    return {
        "n": len(ranks),
        **{f"hit@{k}": sum(rank is not None and rank <= k for rank in ranks) for k in (1, 3, 5)},
        "mrr@5": statistics.mean(1 / rank if rank else 0 for rank in ranks),
        "p50_ms": statistics.median(times),
        "p95_ms": times[math.ceil(len(times) * .95) - 1],
    }


def main():
    parser = argparse.ArgumentParser(description="只读 L1 RRF 诊断，标准输出每题一行 JSON")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--dataset", type=Path)
    source.add_argument("--question")
    parser.add_argument("--id", action="append", default=[])
    parser.add_argument("--gold")
    parser.add_argument("--misses", action="store_true")
    parser.add_argument("--benchmark", action="store_true", help="关闭逐阶段采集，仅计时计分")
    parser.add_argument("--env-root", type=Path, default=fresh.ROOT)
    parser.add_argument("--recall", type=int, default=8)
    args = parser.parse_args()
    if args.question and (args.id or (args.misses and not args.gold)):
        parser.error("单问不能指定题号，筛选未命中需 --gold")
    if args.dataset and args.gold:
        parser.error("题集使用各题自带的 gold")
    logging.disable(logging.CRITICAL)
    fresh._prepare_process_env(main_root=args.env_root, force_eval_stores=True)
    fresh._assert_eval_stores()
    from app.config import load_settings
    from app.query.orchestrator import load_mock_qa
    from app.query.switches import fusion_mode

    settings = replace(load_settings(fresh.ROOT), l2_planner_enabled=False, l2_executor_enabled=False)
    local = {"localhost", "127.0.0.1", "::1"}
    if os.getenv("OPENGAUSS_HOST", "127.0.0.1") not in local or urlparse(settings.milvus_uri).hostname not in local:
        parser.error("仅允许本地评测库")
    if load_mock_qa().enabled or fusion_mode() != "rrf":
        parser.error("请关闭 Mock 并启用 RRF")
    if args.recall < 1:
        parser.error("召回深度必须为正")
    rows = cases(args.dataset, args.id) if args.dataset else [("manual", args.question, args.gold)]
    ranks, times = [], []
    ids, _, _ = fresh.inventory_leaf_ids()
    print("运行前 903/903，ID 一致", file=sys.stderr)
    try:
        for key, text, gold in rows:
            if gold and gold not in ids:
                raise ValueError(f"{key} 标准条款缺失")
            result = trace(key, text, gold, settings, args.recall, args.benchmark)
            if gold:
                ranks.append(result["rank"])
                times.append(result["latency_ms"])
            if not args.misses or result["rank"] is None:
                print(json.dumps(result, ensure_ascii=False))
    finally:
        fresh.inventory_leaf_ids()
        print("运行后 903/903，ID 一致", file=sys.stderr)
    if ranks:
        print(json.dumps(metrics(ranks, times)), file=sys.stderr)


if __name__ == "__main__":
    main()
