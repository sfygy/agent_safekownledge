"""Batch sidecar reads for verified hits and final answer evidence."""

import logging
from functools import lru_cache
from time import monotonic

from app.configs.v4_ingest import load_rules
from app.db_schema import OPENGAUSS_SCHEMA, has_v4_links

_presence = {}


def has_sidecar(connection):
    cached = _presence.get(OPENGAUSS_SCHEMA)
    if cached and cached[0] > monotonic():
        return cached[1]
    row = connection.execute(
        """SELECT count(*) = 2 AS available FROM pg_class c
           JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = %s AND c.relkind = 'r'
             AND c.relname IN ('kb_chunk_raw', 'kb_chunk_leaf_map')""",
        (OPENGAUSS_SCHEMA,),
    ).fetchone()
    available = row["available"]
    _presence[OPENGAUSS_SCHEMA] = (monotonic() + 60, available)
    return available


def metadata(connection, ids, *, links=False):
    columns = ", r.related_table_ids, r.related_figure_ids" if links else ""
    rows = connection.execute(
        f"""SELECT m.leaf_id, m.raw_locator, r.heading_path, r.page_no, r.security_level,
                   r.doc_id, r.chunk_id, r.parent_id, r.text{columns}
            FROM {OPENGAUSS_SCHEMA}.kb_chunk_leaf_map m
            JOIN {OPENGAUSS_SCHEMA}.kb_chunk_raw r ON r.chunk_id = m.chunk_id
            WHERE m.mapping_status = 'mapped' AND m.leaf_id = ANY(%s)""",
        (ids,),
    ).fetchall()
    return {row["leaf_id"]: row for row in rows}


def enrich(connection, hits):
    if not hits or not has_sidecar(connection):
        return
    mapped = metadata(connection, [hit["leaf_id"] for hit in hits])
    for hit in hits:
        row = mapped.get(hit["leaf_id"])
        if not row:
            continue
        if row["doc_id"] != hit["doc_id"] or row["text"] != hit["text"]:
            raise ValueError("stale v4 leaf mapping")
        hit.update(has_v4_map=True, locator=row["raw_locator"], raw_locator=row["raw_locator"],
                   heading_path=row["heading_path"], page_no=row["page_no"])


@lru_cache(maxsize=1)
def _policy():
    return load_rules()


def parent_texts(connection, roots, rules):
    remaining = rules.parent_total_char_budget
    seen = {(row["doc_id"], row["chunk_id"]) for row in roots}
    texts = []
    for _ in range(rules.parent_max_depth):
        keys = list(dict.fromkeys(
            (row["doc_id"], row["parent_id"]) for row in roots if row["parent_id"]
        ))
        keys = [key for key in keys if key not in seen]
        if not keys or not remaining:
            break
        rows = connection.execute(
            f"""SELECT r.doc_id, r.chunk_id, r.parent_id, r.text
                FROM {OPENGAUSS_SCHEMA}.kb_chunk_raw r
                JOIN {OPENGAUSS_SCHEMA}.kb_chunk_leaf_map m ON m.chunk_id = r.chunk_id
                WHERE r.chunk_id = ANY(%s) AND m.mapping_status = 'skipped_parent_only'""",
            ([key[1] for key in keys],),
        ).fetchall()
        found = {(r["doc_id"], r["chunk_id"]): r for r in rows}
        roots = []
        for key in keys:
            if key not in found or not remaining:
                continue
            parent = found[key]
            seen.add(key)
            roots.append(parent)
            text = parent["text"][:remaining]
            remaining -= len(text)
            texts.append(text)
    return texts


def related_tables(connection, roots, rules, *, use_prompt=True):
    seen = {(r["doc_id"], r["chunk_id"]) for r in roots}
    keys = []
    for root in roots:
        for target in root["related_table_ids"]:
            key = (root["doc_id"], target)
            if key not in seen:
                keys.append(key)
                seen.add(key)
    remaining = rules.max_table_prompt_chars
    if not keys or not rules.table_max_count:
        return []
    rows = connection.execute(
        f"""SELECT r.doc_id, r.chunk_id, r.locator, r.page_no, r.text
            FROM {OPENGAUSS_SCHEMA}.kb_chunk_raw r
            JOIN {OPENGAUSS_SCHEMA}.kb_chunk_leaf_map m ON m.chunk_id = r.chunk_id
            WHERE r.chunk_id = ANY(%s) AND trim(r.block_type) = 'table_block'
              AND m.mapping_status IN ('mapped','skipped_parent_only')""",
        ([key[1] for key in keys],),
    ).fetchall()
    found = {(row["doc_id"], row["chunk_id"]): row for row in rows}
    tables = []
    for key in keys:
        row = found.get(key)
        if not row:
            continue
        size = len(row["text"])
        included = use_prompt and size <= remaining
        if included:
            remaining -= size
        elif use_prompt:
            logging.getLogger(__name__).warning(
                "table_prompt_budget_exceeded chunk_id=%s chars=%d remaining=%d", key[1], size, remaining
            )
        tables.append(dict(row, prompt_included=included))
        if len(tables) == rules.table_max_count:
            break
    return tables


def related_figures(connection, roots):
    keys = {(row["doc_id"], target) for row in roots for target in row["related_figure_ids"]}
    if not keys:
        return []
    rows = connection.execute(
        f"""SELECT f.doc_id, f.chunk_id, f.figure_number, f.title, f.part, f.parts, f.images
            FROM {OPENGAUSS_SCHEMA}.kb_figure_assets f
            JOIN {OPENGAUSS_SCHEMA}.kb_chunk_raw r ON r.chunk_id = f.chunk_id AND r.doc_id = f.doc_id
            WHERE f.chunk_id = ANY(%s) AND trim(r.block_type) = 'image_index'
            ORDER BY f.figure_number, f.part, f.chunk_id""",
        ([key[1] for key in keys],),
    ).fetchall()
    return [row for row in rows if (row["doc_id"], row["chunk_id"]) in keys]


def selected_context(citations, output=None, *, use_prompt=True):
    from app.retrieval import connect_kingbase

    chosen = {item["leaf_id"]: item["quote"] for item in citations if item.get("has_v4_map")}
    if not chosen:
        return []
    with connect_kingbase() as connection:
        links = output is not None and has_v4_links(connection)
        mapped = metadata(connection, list(chosen), links=links)
        roots = [mapped[key] for key, quote in chosen.items()
                 if key in mapped and mapped[key]["text"] == quote]
        if links:
            tables = related_tables(connection, roots, _policy(), use_prompt=use_prompt)
            figures = related_figures(connection, roots)
            output.update(related_tables=tables, related_figures=figures)
        return parent_texts(connection, roots, _policy()) if use_prompt else []
