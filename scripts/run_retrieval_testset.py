"""Run the PLAN.MD retrieval test against the live safety-experience agent.

Scope is the first ten knowledge types plus the seven phrasing styles in
处理文件lng_kb/泄漏细则测试用例.jsonl. Pending cross-file cases stay out.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "处理文件lng_kb" / "泄漏细则测试用例.jsonl"
# LNG-121: keep the pre-move data path usable in an older checkout.
LEGACY_CASES_PATH = ROOT / "处理文件" / CASES_PATH.name
if not CASES_PATH.is_file() and LEGACY_CASES_PATH.is_file():
    CASES_PATH = LEGACY_CASES_PATH
LEAVES_PATH = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
OUTPUT_PATH = ROOT / "artifacts" / "phase2" / "retrieval_test_report.json"
ENDPOINT = "http://127.0.0.1:8000/v1/agent/safety_experience_kb/invoke"

TEN_TYPES = {
    "条款规定类",
    "数值参数类",
    "流程步骤类",
    "职责归属类",
    "是否判定类",
    "概念原理类",
    "比较差异类",
    "查找定位类",
    "物料设备属性类",
    "案例经验类",
}
SEVEN_PHRASINGS = {
    "口语或别称",
    "错误前提",
    "否定式",
    "复合提问",
    "多轮追问",
    "指代模糊",
    "极简紧急",
}

_DIGITS = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_ARTICLE = re.compile(r"第([一二三四五六七八九十百零]+)条(?:（([一二三四五六七八九十]+)）)?")
_RANGE = re.compile(r"第([一二三四五六七八九十百零]+)条[—\-至到]+第([一二三四五六七八九十百零]+)条")
_ATTACH_METHOD = re.compile(r"附件\s*(\d+)\s*第\s*(\d+)\s*条")
_ATTACH = re.compile(r"附件\s*(\d+)")
_CHAPTER = re.compile(r"第([一二三四五六七八九十]+)章")
_SECTION = re.compile(r"第([一二三四五六七八九十]+)节")
_QUOTE = re.compile(r"[“\"]([^”\"]+)[”\"]")
_PUNCT = re.compile(r"[\s，。；、：:；,.;\"“”‘’（）()\[\]【】《》<>—\-·×=／/]+")

# Scoring notes that are not facts the quote itself has to repeat.
_META_HINTS = (
    "answer_status",
    "义务词",
    "不择一",
    "并列引用",
    "并列给出",
    "不合成",
    "由大脑",
    "不检索",
    "返回 status",
    "三个子问",
    "第一轮",
    "第二轮",
    "总引用不超过",
    "一次回答引用",
    "不给“全流程",
    "不给条款",
    "如被误派",
    "不承接",
    "mode =",
    "可说明",
    "可引用",
    "两条按层级",
    "不重复第一轮",
)
_SHORT_ALIASES = {
    "不能": ("不得", "严禁", "必须更换"),
    "不可以": ("严禁", "不得"),
    "不合格": ("无可见泄漏",),
    "需要": ("应检测", "需要检测"),
    "不是": ("不是", "并非", "不同"),
    "算泄漏": ("泄漏",),
}


def compact(text: str) -> str:
    return _PUNCT.sub("", text or "")


def cn_to_int(value: str) -> int:
    if value.isdigit():
        return int(value)
    if value == "十":
        return 10
    if "十" in value:
        left, _, right = value.partition("十")
        tens = _DIGITS.get(left, 1) if left else 1
        ones = _DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    result = 0
    for char in value:
        result = result * 10 + _DIGITS.get(char, 0)
    return result


def article_num(locator: str) -> int | None:
    match = re.search(r"第([一二三四五六七八九十百零]+)条", locator or "")
    if not match:
        return None
    return cn_to_int(match.group(1))


def load_cases() -> list[dict]:
    cases = []
    for line in CASES_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        if case.get("section") == "pending":
            continue
        if case.get("question_type") in TEN_TYPES or case.get("phrasing") in SEVEN_PHRASINGS:
            cases.append(case)
    return cases


def load_titles() -> dict[str, str]:
    titles: dict[str, str] = {}
    for line in LEAVES_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        titles[row["locator"]] = row.get("title_name") or ""
    return titles


def post_turn(case_id: str, turn_index: int, question: str, prior: dict | None) -> dict:
    payload = {
        "task_id": f"retrieval-{case_id}",
        "request_id": f"retrieval-{case_id}-t{turn_index}",
        "trace_id": f"retrieval-{case_id}-t{turn_index}",
        "actor": {"user_id": "retrieval-test"},
        "step_input": {
            "mode": "answer",
            "question": question,
            "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
            "prior_turn": prior,
        },
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        ENDPOINT,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            body = json.loads(response.read().decode("utf-8"))
            http_status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"status": "failed", "speech": raw, "output": {}}
        http_status = exc.code
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    output = body.get("output") if isinstance(body.get("output"), dict) else {}
    citations = output.get("citations") if isinstance(output.get("citations"), list) else []
    ontology = output.get("ontology") if isinstance(output.get("ontology"), dict) else {}
    return {
        "question": question,
        "http_status": http_status,
        "elapsed_ms": elapsed_ms,
        "status": body.get("status"),
        "answer_status": output.get("answer_status"),
        "question_type": output.get("question_type"),
        "suggest_intent": output.get("suggest_intent"),
        "paths_used": output.get("paths_used") or [],
        "ontology_ran": bool(ontology.get("ran")),
        "locators": [item.get("locator") for item in citations if isinstance(item, dict)],
        "speech": body.get("speech") or "",
        "cards": body.get("cards") or [],
        "error": output.get("error"),
    }


def label_hit(label: str, locators: list[str], titles: dict[str, str]) -> bool:
    text = compact(label)
    method = _ATTACH_METHOD.search(text)
    if method:
        return f"附件{method.group(1)}/方法{method.group(2)}" in locators
    span = _RANGE.search(label)
    if span:
        start, end = cn_to_int(span.group(1)), cn_to_int(span.group(2))
        found = {article_num(item) for item in locators}
        return all(number in found for number in range(start, end + 1))
    chapter, section = _CHAPTER.search(label), _SECTION.search(label)
    if chapter and section:
        for locator in locators:
            title = titles.get(locator) or ""
            if f"第{chapter.group(1)}章" in title and f"第{section.group(1)}节" in title:
                return True
        return False
    attachment = _ATTACH.search(text)
    if attachment and "条" not in text:
        prefix = f"附件{attachment.group(1)}"
        return any(str(item).startswith(prefix) for item in locators)
    article = _ARTICLE.search(label)
    if article:
        base = f"第{article.group(1)}条"
        sub = article.group(2)
        if sub:
            target = f"{base}（{sub}）"
            return any(str(item) == target or str(item).startswith(target) for item in locators)
        return any(str(item) == base or str(item).startswith(base) for item in locators)
    return False


def citation_gate(case: dict, locators: list[str], titles: dict[str, str]) -> tuple[bool, list[str]]:
    expected = case.get("expected_citations") or []
    status = case["expected_status"]
    if status in {"not_found", "need_clarify", "out_of_scope"}:
        if not locators:
            return True, []
        extras = [item for item in locators if expected and not label_hit_any(item, expected)]
        if not expected:
            return False, locators
        return (not extras), extras
    missing = [label for label in expected if not label_hit(label, locators, titles)]
    return (not missing), missing


def label_hit_any(locator: str, labels: list[str]) -> bool:
    """Whether one returned locator is allowed by any expected label."""

    for label in labels:
        if label_hit(label, [locator], {}):
            return True
        chapter, section = _CHAPTER.search(label), _SECTION.search(label)
        if chapter and section:
            continue
    return False


def is_meta_point(point: str) -> bool:
    return any(hint in point for hint in _META_HINTS)


def point_hit(point: str, speech: str) -> tuple[bool, float]:
    if is_meta_point(point):
        return True, 1.0
    speech_c = compact(speech)
    quotes = [compact(item) for item in _QUOTE.findall(point) if len(compact(item)) >= 2]
    if quotes and any(item not in speech_c for item in quotes if len(item) >= 4):
        # A long quoted fragment must show up; short obligation words are checked below.
        long_quotes = [item for item in quotes if len(item) >= 4]
        if long_quotes and any(item not in speech_c for item in long_quotes):
            return False, 0.0
    body = _QUOTE.sub("", point)
    body = re.sub(r"^(先纠正前提|先纠正|说明|指出|明确回答|至少列出)\s*[：:]\s*", "", body)
    chunks = [compact(part) for part in re.split(r"[；;。]", body)]
    chunks = [item for item in chunks if item]
    if not chunks:
        return True, 1.0
    scores: list[float] = []
    for chunk in chunks:
        if len(chunk) <= 3:
            aliases = _SHORT_ALIASES.get(chunk, (chunk,))
            scores.append(1.0 if any(alias in speech_c for alias in aliases) else 0.0)
            continue
        if chunk in speech_c:
            scores.append(1.0)
            continue
        bigrams = [chunk[i : i + 2] for i in range(len(chunk) - 1)]
        scores.append(sum(1 for item in bigrams if item in speech_c) / len(bigrams))
    score = sum(scores) / len(scores)
    return score >= 0.62, round(score, 3)


def forbidden_hits(case: dict, speech: str) -> list[str]:
    speech_c = compact(speech)
    expected_blob = compact("".join(case.get("expected_points") or []))
    found: list[str] = []
    for item in case.get("must_not") or []:
        for quote in _QUOTE.findall(item):
            folded = compact(quote)
            if len(folded) >= 4 and folded in speech_c and folded not in expected_blob:
                found.append(quote)
    if case["expected_status"] != "conflict" and "冲突" in speech and "请对照原文判断" in speech:
        found.append("误报数值冲突")
    return found


def paths_of(turn: dict) -> set[str]:
    found = set(turn.get("paths_used") or [])
    if turn.get("ontology_ran"):
        found.add("ontology")
    return found


def score_case(case: dict, turns: list[dict], titles: dict[str, str]) -> dict:
    locators: list[str] = []
    speeches: list[str] = []
    path_sets: list[set[str]] = []
    for turn in turns:
        locators.extend(item for item in turn["locators"] if item)
        speeches.append(turn["speech"])
        path_sets.append(paths_of(turn))
    speech = "\n".join(speeches)
    actual_status = turns[-1]["answer_status"]
    if case["expected_status"] == "need_clarify":
        status_ok = turns[-1]["status"] == "need_clarify" or actual_status == "need_clarify"
    else:
        status_ok = all(turn["answer_status"] == case["expected_status"] for turn in turns)
    citation_ok, citation_gaps = citation_gate(case, locators, titles)
    point_rows = []
    missed_points = []
    for point in case.get("expected_points") or []:
        ok, score = point_hit(point, speech)
        point_rows.append({"point": point, "ok": ok, "score": score})
        if not ok:
            missed_points.append(point)
    boundary = forbidden_hits(case, speech)
    expected_paths = set(case.get("expected_paths") or [])
    if expected_paths:
        covered = set.intersection(*path_sets) if path_sets else set()
        missing_paths = sorted(expected_paths - covered)
    else:
        missing_paths = sorted(set.union(*path_sets)) if any(path_sets) else []
    path_ok = not missing_paths
    passed = status_ok and citation_ok and not missed_points and path_ok and not boundary
    return {
        "case_id": case["case_id"],
        "question_type": case["question_type"],
        "phrasing": case["phrasing"],
        "priority": case["priority"],
        "section": case["section"],
        "question": case["question"],
        "expected_status": case["expected_status"],
        "passed": passed,
        "gates": {
            "status": status_ok,
            "citation": citation_ok,
            "points": not missed_points,
            "paths": path_ok,
            "boundary": not boundary,
        },
        "citation_gaps": citation_gaps,
        "missed_points": missed_points,
        "point_scores": point_rows,
        "forbidden_hits": boundary,
        "missing_paths": missing_paths,
        "turns": turns,
    }


def summarize(records: list[dict]) -> dict:
    def pack(rows: list[dict]) -> dict:
        return {
            "total": len(rows),
            "passed": sum(1 for row in rows if row["passed"]),
            "failed": [row["case_id"] for row in rows if not row["passed"]],
        }

    by_type = {}
    for name in sorted(TEN_TYPES):
        rows = [row for row in records if row["question_type"] == name]
        if rows:
            by_type[name] = pack(rows)
    by_phrasing = {}
    for name in ("直问", *SEVEN_PHRASINGS):
        rows = [row for row in records if row["phrasing"] == name]
        if rows:
            by_phrasing[name] = pack(rows)
    gates = {name: 0 for name in ("status", "citation", "points", "paths", "boundary")}
    for row in records:
        for name, ok in row["gates"].items():
            if not ok:
                gates[name] += 1
    return {
        "total": len(records),
        "passed": sum(1 for row in records if row["passed"]),
        "p0": pack([row for row in records if row["priority"] == "P0"]),
        "p1": pack([row for row in records if row["priority"] == "P1"]),
        "by_type": by_type,
        "by_phrasing": by_phrasing,
        "gate_failures": gates,
    }


def main() -> int:
    cases = load_cases()
    titles = load_titles()
    records: list[dict] = []
    started = datetime.now(timezone.utc).isoformat()
    print(f"cases {len(cases)}", flush=True)
    for index, case in enumerate(cases, start=1):
        turns_in = case.get("turns") or [case["question"]]
        turns: list[dict] = []
        prior = None
        for turn_index, question in enumerate(turns_in, start=1):
            turn = post_turn(case["case_id"], turn_index, question, prior)
            turns.append(turn)
            prior = {"question": question, "speech": turn["speech"]}
        record = score_case(case, turns, titles)
        records.append(record)
        mark = "PASS" if record["passed"] else "FAIL"
        print(
            f"{index:02d}/{len(cases)} {case['case_id']} {mark} "
            f"status={turns[-1]['answer_status']} loc={turns[-1]['locators']}",
            flush=True,
        )
    report = {
        "endpoint": ENDPOINT,
        "started_at": started,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "scope": {
            "types": sorted(TEN_TYPES),
            "phrasings": sorted(SEVEN_PHRASINGS),
            "excluded": "section=pending，以及不属于前十类且问法为直问的分流题",
        },
        "summary": summarize(records),
        "cases": records,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = report["summary"]
    print(
        f"passed {summary['passed']}/{summary['total']} "
        f"P0 {summary['p0']['passed']}/{summary['p0']['total']} "
        f"P1 {summary['p1']['passed']}/{summary['p1']['total']}",
        flush=True,
    )
    print(f"wrote {OUTPUT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
