"""Convert team chunk JSONL into Gate leaf records.

Parent chapter/section containers are dropped. leaf_id follows
kb-safety-2026-<12 hex> from document name, locator, and text.
Platform chunk_id is not reused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from app.leaf_schema import LEAF_FIELDS, validate_leaf_record

ROOT = Path(__file__).resolve().parents[1]


def _doc_name(source_file: str) -> str:
    name = Path(source_file).name
    if name.lower().endswith(".pdf"):
        name = name[:-4]
    return name.strip()


def _title_name(heading_path: str, doc_name: str, article: str) -> str:
    parts = [part.strip() for part in str(heading_path).split(">") if part.strip()]
    if parts and parts[0] == doc_name:
        parts = parts[1:]
    if parts and parts[-1] == article:
        parts = parts[:-1]
    return " ".join(parts) or doc_name


def _leaf_id(doc_name: str, locator: str, text: str) -> str:
    digest = hashlib.sha256(f"{doc_name}\n{locator}\n{text}".encode("utf-8")).hexdigest()
    return f"kb-safety-2026-{digest[:12]}"


def _doc_id(doc_name: str) -> str:
    digest = hashlib.sha256(doc_name.encode("utf-8")).hexdigest()
    return f"doc-{digest[:16]}"


def _compact(value: object) -> str:
    return "".join(str(value or "").split())


def _container_parent_ids(rows: list[dict[str, object]]) -> set[str]:
    """Drop a parent when it repeats a child, or when it is only an outline heading."""
    children_of: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        parent_id = str(row.get("parent_id") or "")
        if parent_id:
            children_of.setdefault(parent_id, []).append(row)
    by_id = {str(row.get("chunk_id") or ""): row for row in rows}
    dropped: set[str] = set()
    for parent_id, children in children_of.items():
        parent = by_id.get(parent_id)
        if parent is None:
            continue
        parent_text = _compact(parent.get("text"))
        heading = _compact(parent.get("heading_path"))
        repeats_child = any(
            child_text and child_text in parent_text
            for child_text in (_compact(child.get("text")) for child in children)
        )
        outline_stub = bool(parent_text) and parent_text in heading
        if repeats_child or outline_stub:
            dropped.add(parent_id)
    return dropped


def _dedupe_text(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    kept: list[dict[str, object]] = []
    seen: set[str] = set()
    for row in rows:
        text = _compact(row.get("text"))
        if not text or text in seen:
            continue
        seen.add(text)
        kept.append(row)
    return kept


def _article_label(row: dict[str, object], doc_name: str) -> str:
    article = str(row.get("article") or "").strip()
    if article:
        return article
    parts = [part.strip() for part in str(row.get("heading_path") or "").split(">") if part.strip()]
    if parts and parts[0] == doc_name:
        parts = parts[1:]
    return "·".join(parts)


def _locator(doc_name: str, article: str, heading_path: str, used: set[str], repeated: bool) -> str:
    base = f"{doc_name}·{article}"
    if not repeated and base not in used:
        used.add(base)
        return base
    parts = [part.strip() for part in heading_path.split(">") if part.strip()]
    tail = parts[-1] if parts else "重复"
    candidate = f"{base}·{tail}"
    if candidate not in used:
        used.add(candidate)
        return candidate
    number = 2
    while f"{candidate}·{number}" in used:
        number += 1
    candidate = f"{candidate}·{number}"
    used.add(candidate)
    return candidate


def convert_rows(rows: list[dict[str, object]]) -> tuple[list[dict[str, object]], dict[str, object]]:
    dropped = _container_parent_ids(rows)
    leaves = _dedupe_text([row for row in rows if str(row.get("chunk_id") or "") not in dropped])
    if not leaves:
        raise SystemExit("转换后没有条款叶子")
    doc_name = _doc_name(str(leaves[0].get("_source_file") or "未命名文档"))
    doc_id = _doc_id(doc_name)
    labeled: list[tuple[dict[str, object], str]] = []
    article_counts: dict[str, int] = {}
    for row in leaves:
        article = _article_label(row, doc_name)
        if not article:
            raise SystemExit(f"条款叶子缺少 article: heading={row.get('heading_path')!r}")
        labeled.append((row, article))
        article_counts[article] = article_counts.get(article, 0) + 1
    records: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    used_locators: set[str] = set()
    for row, article in labeled:
        heading = str(row.get("heading_path") or "")
        locator = _locator(doc_name, article, heading, used_locators, article_counts[article] > 1)
        text = str(row.get("text") or "").strip()
        leaf_id = _leaf_id(doc_name, locator, text)
        if leaf_id in seen_ids:
            raise SystemExit(f"leaf_id 冲突: {leaf_id}")
        seen_ids.add(leaf_id)
        record = {
            "leaf_id": leaf_id,
            "doc_id": doc_id,
            "doc_name": doc_name,
            "title_name": _title_name(str(row.get("heading_path") or ""), doc_name, article),
            "locator": locator,
            "leaf_type": "clause",
            "question_types": ["条款规定类"],
            "text": text,
            "keywords": [],
            "obligation": "",
            "limit_name": None,
            "limit_value": None,
            "limit_unit": None,
            "limit_condition": None,
            "work_type": [],
            "post": [],
            "equipment_type": [],
            "area": [],
            "hazard": [],
            "safety_topic": [],
            "level": str(row.get("authority_level") or "企业标准").strip() or "企业标准",
            "valid": "现行",
            "ontology_refs": [],
        }
        if set(record) != set(LEAF_FIELDS):
            raise SystemExit("转换结果字段与 LEAF_FIELDS 不一致")
        errors = validate_leaf_record(record)
        if errors:
            raise SystemExit("\n".join(errors))
        records.append(record)

    manifest = {
        "source_pdf": {
            "path": str(leaves[0].get("_source_file") or doc_name),
            "sha256": hashlib.sha256(
                "\n".join(str(row["leaf_id"]) for row in records).encode("utf-8")
            ).hexdigest(),
            "doc_id": doc_id,
            "doc_name": doc_name,
            "level": records[0]["level"],
            "valid": "现行",
            "pages": 0,
        }
    }
    return records, manifest


def _article_of(locator: str) -> str:
    parts = str(locator).split("·")
    return parts[1] if len(parts) > 1 else ""


def _match_question(
    article: str,
    answer_text: str,
    records: list[dict[str, object]],
) -> tuple[dict[str, object], str]:
    """Match the workbook slice text to one leaf. 出处 is only a tie-break."""
    answer = _compact(answer_text)
    if not answer:
        raise SystemExit(f"对应切片内容为空: 出处={article}")
    exact = [record for record in records if _compact(record["text"]) == answer]
    if len(exact) > 1 and article:
        narrowed = [record for record in exact if _article_of(str(record["locator"])) == article]
        if len(narrowed) == 1:
            exact = narrowed
    if len(exact) == 1:
        return exact[0], "exact"
    if len(exact) > 1:
        raise SystemExit(f"对应切片内容命中多条叶子: 出处={article}")
    contained = [
        record
        for record in records
        if _compact(record["text"]) and _compact(record["text"]) in answer
    ]
    if article:
        same_article = [record for record in contained if _article_of(str(record["locator"])) == article]
        if len(same_article) == 1:
            return same_article[0], "contained"
    if contained:
        return max(contained, key=lambda record: len(_compact(record["text"]))), "contained"
    raise SystemExit(f"对应切片内容无法对应条款叶子: 出处={article}")


def questions_for_workbook(
    workbook_path: Path,
    records: list[dict[str, object]],
) -> list[dict[str, object]]:
    from openpyxl import load_workbook

    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        rows = workbook.active.iter_rows(values_only=True)
        header = [str(cell).strip() if cell is not None else "" for cell in next(rows)]
        index = {name: idx for idx, name in enumerate(header)}
        missing = [name for name in ("问题", "出处", "对应切片内容") if name not in index]
        if missing:
            raise SystemExit(f"问题表缺少列: {missing}")
        questions: list[dict[str, object]] = []
        for number, cells in enumerate(rows, start=1):
            if not cells or all(cell is None or str(cell).strip() == "" for cell in cells):
                continue
            article = str(cells[index["出处"]] or "").strip()
            answer_text = str(cells[index["对应切片内容"]] or "")
            record, slice_check = _match_question(article, answer_text, records)
            questions.append(
                {
                    "case_id": f"{record['doc_id']}-{number:03d}",
                    "question": str(cells[index["问题"]]).strip(),
                    "question_type": "条款规定类",
                    "doc_name": record["doc_name"],
                    "correct_locators": record["locator"],
                    "notes": f"slice_check={slice_check};出处={article}",
                }
            )
        return questions
    finally:
        workbook.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, required=True)
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    rows = [
        json.loads(line)
        for line in args.jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    records, manifest = convert_rows(rows)
    questions = questions_for_workbook(args.questions, records)
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    leaves_path = out_dir / "leaves.jsonl"
    with leaves_path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    questions_path = out_dir / "questions.jsonl"
    with questions_path.open("w", encoding="utf-8") as stream:
        for row in questions:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    checks = [str(row["notes"]).split(";", 1)[0].removeprefix("slice_check=") for row in questions]
    slice_summary = {
        "questions": len(questions),
        "exact": checks.count("exact"),
        "contained": checks.count("contained"),
    }
    (out_dir / "slice_check.json").write_text(
        json.dumps(slice_summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "leaves": len(records),
                "questions": len(questions),
                "slice_check": slice_summary,
                "doc_id": manifest["source_pdf"]["doc_id"],
                "out": str(out_dir),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
