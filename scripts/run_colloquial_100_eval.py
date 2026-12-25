"""Run the fixed LNG-096 pairs from the repository root with Python -B."""

import csv
import hashlib
import json
import logging
import math
import random
import statistics
import subprocess
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
import run_lng_kb_eval_fresh as fresh

ROOT = fresh.ROOT
OUT = ROOT / "docs/architecture/评测/基准/口语改写100题"
SOURCE = ROOT / "artifacts/eval/fresh_20261218_133840/recall_8/details.csv"
PAIRS = OUT / "colloquial_100.jsonl"
VARIANTS = {"original": "原题", "colloquial": "口语"}
CUTOFFS = (1, 3, 5)


def sample():
    with SOURCE.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    groups = {}
    for row in rows:
        if row["answer_status"] != "out_of_scope":
            groups.setdefault(row["doc_key"], []).append(row)
    if len(rows) != 858 or sum(map(len, groups.values())) != 855 or len(groups) != 10:
        raise ValueError("抽样母集已变动")
    quotas = {key: len(group) * 100 // 855 for key, group in groups.items()}
    order = sorted(groups, key=lambda key: len(groups[key]) * 100 % 855, reverse=True)
    for key in order[:100 - sum(quotas.values())]:
        quotas[key] += 1
    if min(quotas.values()) < 3:
        raise ValueError("分层数量不足")
    rng = random.Random(20261220)
    return [row for key, group in groups.items() for row in rng.sample(group, quotas[key])]


def load_pairs():
    pairs = [json.loads(line) for line in PAIRS.read_text(encoding="utf-8").splitlines()]
    if len(pairs) != 100 or len({p["question_id"] for p in pairs}) != 100:
        raise ValueError("需要 100 个不同题号")
    for pair, row in zip(pairs, sample()):
        expected = (row["question_id"], row["doc_key"], row["correct_leaf_ids"], row["question"])
        actual = tuple(pair[key] for key in ("question_id", "source_key", "gold_leaf_id", "original_question"))
        if actual != expected or not pair["colloquial_question"].strip() or pair["colloquial_question"] == row["question"]:
            raise ValueError(row["question_id"])
    return pairs


def pending_row(pair, variant):
    original, spoken = [
        {char.lower() for char in pair[key + "_question"] if char.isalnum()}
        for key in VARIANTS
    ]
    return dict(
        **pair, variant=variant, question=pair[variant + "_question"],
        char_overlap=round(len(original & spoken) / len(original | spoken), 4),
        run_status="not_run", gold_locator="", gold_rank=None, answer_status="",
        top1_leaf_id="", top1_locator="", latency_ms=None, returned_leaf_ids="",
        completed_searches="", **{f"hit@{k}": None for k in CUTOFFS},
    )


def read_locators():
    from app.retrieval import connect_kingbase

    with connect_kingbase(readonly=True) as connection:
        rows = connection.execute(
            "SELECT leaf_id, doc_name, locator FROM safeqa.kb_leaf WHERE valid = '现行'"
        ).fetchall()
    return {row["leaf_id"]: f"{row['doc_name']} {row['locator']}" for row in rows}


def evaluate(row, settings, locators):
    gold = row["gold_leaf_id"]
    result = fresh.answer_one(
        dict(question_id=row["question_id"], question=row["question"],
             doc_key=row["source_key"], correct_leaf_ids_mapped=[gold]),
        recall_limit=8, settings=settings,
    )
    ids = result["returned_leaf_ids"]
    rank = ids.index(gold) + 1 if gold in ids else None
    row.update(
        run_status="done", gold_locator=locators[gold], gold_rank=rank,
        answer_status=result["answer_status"], top1_leaf_id=result["top1"],
        top1_locator=locators[result["top1"]] if ids else "",
        latency_ms=result["latency_ms"], returned_leaf_ids=";".join(ids),
        completed_searches=";".join(result["completed_searches"]),
    )
    for k in CUTOFFS:
        row[f"hit@{k}"] = int(rank is not None and rank <= k)


def metrics(rows):
    times = sorted(row["latency_ms"] for row in rows)
    hits = [100 * statistics.mean(row[f"hit@{k}"] for row in rows) for k in CUTOFFS]
    mrr = statistics.mean(1 / row["gold_rank"] if row["gold_rank"] else 0 for row in rows)
    return [*hits, mrr, statistics.median(times), times[math.ceil(.95 * len(times)) - 1]]


def cell(value):
    return str(value).replace("|", "&#124;").replace("\n", " ")


def report(rows, fingerprint, error):
    groups = [[row for row in rows if row["variant"] == variant] for variant in VARIANTS]
    original, spoken = groups
    overlap = statistics.mean(row["char_overlap"] for row in original)
    lines = [
        "# LNG-096　换成现场说法，还能找到同一条吗？", "",
        fingerprint, "",
        "从 fresh_20261218_133840/recall_8/details.csv 的 858 题中排除 3 道 out_of_scope。"
        "按文件首次出现顺序，用最大余数法分配 100 题，按 seed=20261220 分层无放回抽样。"
        "先固定改写和标准 ID，再跑原题和口语各 100 题。只用最终去重的前五条引用计分，未命中倒数排名为 0。"
        "P50 取中位数，P95 取排序后第 95 项，计时包含首次加载。", "",
        f"两版去标点、空白并忽略大小写后，字符集合交集除以并集，平均重合度 {overlap:.1%}。", "",
    ]
    if error:
        lines += [f"**未完成**　{error}。已完成 {sum(r['run_status']=='done' for r in rows)}/200 次调用。"
                  "明细中 not_run 的空值不计作未命中。无法判断掉点或原题成绩是否虚高。", ""]
    lines += ["|题组|Hit@1|Hit@3|Hit@5|MRR@5|P50 ms|P95 ms|", "|---|---:|---:|---:|---:|---:|---:|"]
    for label, group in zip(VARIANTS.values(), groups):
        values = "—|—|—|—|—|—"
        if not error:
            a, b, c, mrr, median, p95 = metrics(group)
            values = f"{a:g}%|{b:g}%|{c:g}%|{mrr:.4f}|{median:.1f}|{p95:.1f}"
        lines.append(f"|{label} 100|{values}|")
    if not error:
        delta = [x - y for x, y in zip(metrics(original), metrics(spoken))]
        lines.append(f"|原题减口语|{delta[0]:g} pp|{delta[1]:g} pp|{delta[2]:g} pp|{delta[3]:.4f}|—|—|")
    lines += ["", "## 各来源净掉点（原题减口语，百分点）", "",
              "|来源|题数|Hit@1|Hit@3|Hit@5|", "|---|---:|---:|---:|---:|"]
    for key in dict.fromkeys(row["source_key"] for row in original):
        left, right = [[r for r in group if r["source_key"] == key] for group in groups]
        values = "—|—|—"
        if not error:
            values = "|".join(f"{x-y:.1f}" for x, y in zip(metrics(left)[:3], metrics(right)[:3]))
        lines.append(f"|{key}|{len(left)}|{values}|")
    lines += ["", "## 原题命中、口语漏掉的全部题目", ""]
    if error:
        lines.append("尚未取得完整结果，清单待核验。")
    else:
        lines += ["|题号|丢首位|丢前五|原题|口语|标准条款|口语首引|", "|---|---|---|---|---|---|---|"]
        losses = 0
        for left, right in zip(original, spoken):
            flags = ["是" if left[k] and not right[k] else "否" for k in ("hit@1", "hit@5")]
            if "是" in flags:
                losses += 1
                fields = [left["question_id"], *flags, left["question"], right["question"],
                          left["gold_locator"], right["top1_locator"] or "无引用"]
                lines.append("|" + "|".join(map(cell, fields)) + "|")
        conclusion = "原题高估了这批口语题的前五命中率" if delta[2] > 0 else "这批题没显示原题前五命中率虚高"
        lines += ["", f"共 {losses} 题丢首位或丢前五。原题首位命中率比口语高 {delta[0]:g} 个百分点，"
                  f"前五高 {delta[2]:g} 个百分点。{conclusion}。样本是人工改写，不能直接推算真实员工提问的准确率。"]
    return "\n".join(lines) + "\n"


def main():
    pairs = load_pairs()
    rows = [pending_row(pair, variant) for variant in VARIANTS for pair in pairs]
    fresh._prepare_process_env(main_root=ROOT, force_eval_stores=True)
    fresh._assert_eval_stores()
    from app.config import load_settings

    settings = replace(load_settings(ROOT), l2_planner_enabled=False, l2_executor_enabled=False)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    digest = hashlib.sha256(Path(fresh.__file__).read_bytes()).hexdigest()
    model = "BGE-M3" if "bge-m3" in settings.bge_model_path.lower() else "本地 BGE"
    fingerprint = (
        f"启动 {datetime.now().astimezone().isoformat(timespec='seconds')}，HEAD `{head}`。"
        f"复用工作区 run_lng_kb_eval_fresh.py（SHA256 `{digest}`）。"
        f"{model}，L2 关闭，recall=8，agents.safeqa.kb_leaf（只读事务）与 clause_chunks_eval。"
    )
    error = ""
    stage = "运行前库存核验"
    logging.disable(logging.CRITICAL)
    try:
        ids, _, _ = fresh.inventory_leaf_ids()
        fingerprint += "运行前 903/903，ID 集合一致。"
        stage = "读取条款位置"
        locators = read_locators()
        if set(locators) != ids or any(p["gold_leaf_id"] not in ids for p in pairs):
            raise ValueError("标准条款缺失")
        for index, row in enumerate(rows, 1):
            stage = f"检索第 {index} 题"
            evaluate(row, settings, locators)
            if index % 10 == 0:
                print(index, flush=True)
        stage = "运行后库存核验"
        fresh.inventory_leaf_ids()
        fingerprint += "运行后 903/903，ID 集合一致。"
    except (Exception, SystemExit) as exc:
        name = type(exc).__name__
        error = f"{stage}失败（{name}）"
        if name == "ConnectionTimeout" and type(exc).__module__.startswith("psycopg"):
            error += "，openGauss 连接超时"
        if stage == "运行前库存核验":
            fingerprint += "未完成 903/903 库存核验。"
    with (OUT / "details.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (OUT / "report.md").write_text(report(rows, fingerprint, error), encoding="utf-8")
    print(error or "完成")
    return int(bool(error))


if __name__ == "__main__":
    sys.exit(main())
