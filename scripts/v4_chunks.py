"""Normalize delivered fields, validate the complete forest, then route chunks."""

import hashlib
import logging
import json
from collections import defaultdict
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

from app.configs.v4_ingest import V4Rules
from app.leaf_schema import LEAF_FIELDS, validate_leaf_record
from app.storage_mapping import STRING_LIST_FIELDS


class Chunk(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    chunk_id: str
    doc_id: str
    parent_id: str | None = None
    block_type: str
    text: str
    source_file: str
    heading_path: list[str] = []
    locator: str = ""
    page_no: int | None = None
    category: str | None = None
    ledger_row: int | None = None
    sub_category: str | None = None
    doc_no: str | None = None
    version: str | None = None
    publish_level: str | None = None
    issue_date: str | None = None
    effective_date: str | None = None
    status: str | None = None
    citable_as_source: bool | None = None
    department: str | None = None
    original_format: str | None = None
    security_level: str | None = None
    business_domains: list[str] = []
    notes: str | None = None
    rule_version: str | None = None
    related_table_ids: list[str] = []
    related_figure_ids: list[str] = []

    @field_validator("locator", "related_table_ids", "related_figure_ids", mode="before")
    @classmethod
    def null_defaults(cls, value, info):
        if value is None:
            return "" if info.field_name == "locator" else []
        return value

    @field_validator("related_table_ids", "related_figure_ids")
    @classmethod
    def unique_links(cls, values):
        return list(dict.fromkeys(value.strip() for value in values if value.strip()))

    @field_validator("page_no", "ledger_row", mode="before")
    @classmethod
    def decimal_integer(cls, value):
        if isinstance(value, str) and value.strip().isdecimal():
            return int(value)
        return value

    @field_validator("citable_as_source", mode="before")
    @classmethod
    def boolean_literal(cls, value):
        if isinstance(value, str):
            return {"true": True, "false": False}.get(value.strip().lower(), value)
        return value

    @field_validator("chunk_id", "doc_id", "source_file", "block_type", "text")
    @classmethod
    def required(cls, value):
        if not value.strip():
            raise ValueError("blank required field")
        return value

    @field_validator("heading_path", "business_domains", mode="before")
    @classmethod
    def strings(cls, value, info):
        if value is None:
            return []
        if isinstance(value, str):
            parts = value.split(">") if info.field_name == "heading_path" else [value]
            return [p.strip() for p in parts if p.strip()]
        return value


def digest(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def validate_batch(chunks):
    by_id = {c.chunk_id: c for c in chunks}
    if not chunks or len(by_id) != len(chunks):
        raise ValueError("empty batch or duplicate chunk_id")
    checked = set()
    for chunk in chunks:
        chain = set()
        current = chunk
        while current.chunk_id not in checked:
            if current.chunk_id in chain:
                raise ValueError(f"cycle: {current.chunk_id}")
            chain.add(current.chunk_id)
            if not current.parent_id:
                break
            parent = by_id.get(current.parent_id)
            if not parent or parent.doc_id != current.doc_id or parent.version != current.version:
                raise ValueError(f"invalid parent: {current.chunk_id}")
            current = parent
        checked.update(chain)


def exclusion(chunk, rules):
    status = (chunk.status or "").strip()
    if status in rules.excluded_statuses:
        return "skipped_abolished"
    respect_flag = status == "现行" or not rules.ignore_derived_false_for_non_active
    if chunk.block_type.strip() in rules.non_citable_block_types or (
        respect_flag and chunk.citable_as_source is False
    ):
        return "skipped_non_citable"
    return None


def valid(chunk):
    return "现行" if (chunk.status or "").strip() == "现行" else "待确认"


def make_leaf(chunk, locator, rules):
    name = chunk.source_file.strip()
    headings = [h.strip() for h in chunk.heading_path if h.strip()]
    if headings and headings[0] in {name, Path(name).stem}:
        headings.pop(0)
    leaf = {key: [] if key in STRING_LIST_FIELDS else "" for key in LEAF_FIELDS}
    leaf.update(
        leaf_id="kb-safety-2026-" + digest([chunk.doc_id, chunk.chunk_id])[:12],
        doc_id=chunk.doc_id,
        doc_name=name,
        title_name=" / ".join(headings) or name,
        locator=locator,
        leaf_type=rules.block_type_to_leaf_type.get(chunk.block_type.strip(), "clause"),
        question_types=rules.default_question_types,
        text=chunk.text,
        level=(chunk.publish_level or "").strip() or rules.default_level,
        valid=valid(chunk),
        ontology_refs=[],
    )
    errors = validate_leaf_record(leaf)
    if errors:
        raise ValueError(errors)
    return leaf


def route(chunks: list[Chunk], rules: V4Rules, *, warnings=None):
    validate_batch(chunks)
    reasons = {c.chunk_id: exclusion(c, rules) for c in chunks}
    parents = {c.parent_id for c in chunks if not reasons[c.chunk_id]}
    reserved = {(c.doc_id, c.locator) for c in chunks}
    used = set()
    counts = defaultdict(int)
    leaves, mappings = [], []
    for chunk in chunks:
        reason = reasons[chunk.chunk_id]
        if not reason and chunk.chunk_id in parents:
            reason = "skipped_parent_only"
        leaf = {}
        if not reason:
            if not chunk.locator.strip() and chunk.block_type.strip() in rules.warn_missing_locator_block_types:
                logging.getLogger(__name__).warning(
                    "missing locator doc_id=%s chunk_id=%s source_file=%s block_type=%s heading_path=%s",
                    chunk.doc_id, chunk.chunk_id, chunk.source_file, chunk.block_type, chunk.heading_path,
                )
                if warnings is not None:
                    warnings.append(chunk.chunk_id)
            base = chunk.locator if chunk.locator.strip() else chunk.chunk_id
            key = (chunk.doc_id, base)
            locator = base
            if key in used:
                counts[key] = max(2, counts[key] + 1)
                locator = f"{base}#p{counts[key]}"
                while (chunk.doc_id, locator) in reserved or (chunk.doc_id, locator) in used:
                    counts[key] += 1
                    locator = f"{base}#p{counts[key]}"
            used.add((chunk.doc_id, locator))
            leaf = make_leaf(chunk, locator, rules)
            leaves.append(leaf)
        mappings.append(dict(
            chunk_id=chunk.chunk_id, leaf_id=leaf.get("leaf_id"), raw_locator=chunk.locator,
            leaf_locator=leaf.get("locator"), mapping_status=reason or "mapped", skip_reason=reason,
        ))
    return leaves, mappings
