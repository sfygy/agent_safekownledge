"""Gate §3.4 ground-truth token merge, mapping, and valid checks."""

from __future__ import annotations

import re
from typing import Any

LEAF_ID_PATTERN = re.compile(r"^kb-safety-2026-[0-9a-f]{12}$")


def split_answer_tokens(raw: object) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        tokens: list[str] = []
        for item in raw:
            tokens.extend(split_answer_tokens(item))
        return tokens
    text = str(raw).strip()
    if not text:
        return []
    parts = re.split(r"[;,]", text)
    return [part.strip() for part in parts if part.strip()]


def uses_legacy_expected_citations(record: dict[str, object]) -> bool:
    """Only read expected_citations when modern answer columns are absent as keys."""
    return "correct_leaf_ids" not in record and "correct_locators" not in record


def ground_truth_tokens(record: dict[str, object]) -> list[str]:
    """Merge correct_leaf_ids + correct_locators; split on ';' and ','."""
    merged: list[str] = []
    merged.extend(split_answer_tokens(record.get("correct_leaf_ids")))
    merged.extend(split_answer_tokens(record.get("correct_locators")))
    if not merged and uses_legacy_expected_citations(record):
        merged.extend(split_answer_tokens(record.get("expected_citations")))
    seen: set[str] = set()
    ordered: list[str] = []
    for token in merged:
        if token not in seen:
            seen.add(token)
            ordered.append(token)
    return ordered


def build_leaf_indexes(
    leaves: list[dict[str, object]],
) -> tuple[dict[str, dict[str, object]], dict[str, list[str]]]:
    by_id: dict[str, dict[str, object]] = {}
    locator_to_ids: dict[str, list[str]] = {}
    for leaf in leaves:
        leaf_id = str(leaf["leaf_id"])
        by_id[leaf_id] = leaf
        locator = str(leaf["locator"])
        locator_to_ids.setdefault(locator, []).append(leaf_id)
    ambiguous = {loc: ids for loc, ids in locator_to_ids.items() if len(ids) > 1}
    if ambiguous:
        sample = next(iter(ambiguous.items()))
        raise SystemExit(f"ambiguous locator in baseline leaves: {sample[0]!r} -> {sample[1]}")
    return by_id, locator_to_ids


def classify_question_mapping(
    record: dict[str, object],
    *,
    leaf_by_id: dict[str, dict[str, object]],
    locator_to_id: dict[str, str],
) -> tuple[str, list[str], list[str]]:
    """
    Returns (status, correct_leaf_ids, detail_tokens).

    status: ok | unmapped_empty | unmapped_locator | not_current
    """
    tokens = ground_truth_tokens(record)
    if not tokens:
        return "unmapped_empty", [], []

    mapped_ids: list[str] = []
    failures: list[str] = []
    for token in tokens:
        if LEAF_ID_PATTERN.fullmatch(token):
            if token not in leaf_by_id:
                failures.append(token)
            else:
                mapped_ids.append(token)
            continue
        leaf_id = locator_to_id.get(token)
        if leaf_id is None:
            failures.append(token)
        else:
            mapped_ids.append(leaf_id)

    if failures:
        return "unmapped_locator", [], failures

    excel_doc = str(record.get("doc_name", "")).strip()
    if excel_doc:
        for leaf_id in mapped_ids:
            if str(leaf_by_id[leaf_id].get("doc_name", "")).strip() != excel_doc:
                return "unmapped_locator", [], [f"doc_name mismatch @ {leaf_id}"]

    for leaf_id in mapped_ids:
        if str(leaf_by_id[leaf_id].get("valid", "")).strip() != "现行":
            return "not_current", [], [leaf_id]

    return "ok", mapped_ids, []


def contract_exit_code(
    *,
    is_example_placeholder: bool,
    unmapped_empty: list[str],
    unmapped_locator: list[Any],
    not_current: list[Any],
) -> int:
    """Placeholder default paths exit 1 when any row fails mapping; formal batches exit 0."""
    if is_example_placeholder and (unmapped_empty or unmapped_locator or not_current):
        return 1
    return 0