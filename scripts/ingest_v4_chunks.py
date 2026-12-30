"""Replace the safeqa_v4 batch from JSONL or a JSON array in one transaction."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.configs.v4_ingest import load_rules
from app.db_connection import connect_kingbase
from app.db_schema import OPENGAUSS_SCHEMA
from scripts.load_guards import kingbase_database_name
from scripts.load_kb_leaves import reload_sql
from scripts.v4_chunks import Chunk, digest, route, valid
from scripts.v4_figures import figure_rows, read_figures, warn_dangling


def documents(chunks, rules):
    groups = defaultdict(list)
    for chunk in chunks:
        groups[chunk.doc_id].append(chunk)
    for doc_id, group in groups.items():
        ordered = sorted(group, key=lambda c: c.chunk_id)
        first = ordered[0]
        status = valid(first)
        if (first.status or "").strip() in rules.excluded_statuses:
            status = "废止"
        yield dict(
            doc_id=doc_id,
            doc_name=first.source_file.strip(),
            level=(first.publish_level or "").strip() or rules.default_level,
            valid=status,
            source_sha256=digest([c.model_dump() for c in ordered]),
            page_count=max((c.page_no for c in group if c.page_no and c.page_no > 0), default=0),
        )


def insert(cursor, table, rows):
    if not rows:
        return
    fields = list(rows[0])
    columns = ", ".join(fields)
    placeholders = ", ".join("%s::jsonb" if key in {"ontology_refs", "images"} else "%s" for key in fields)
    cursor.executemany(
        f"INSERT INTO {OPENGAUSS_SCHEMA}.{table} ({columns}) VALUES ({placeholders})",
        [tuple(row[key] for key in fields) for row in rows],
    )


def ingest(connection, chunks, figures=None):
    if OPENGAUSS_SCHEMA != "safeqa_v4":
        raise ValueError("OPENGAUSS_SCHEMA must be safeqa_v4")
    rules = load_rules()
    warnings = []
    leaves, mappings = route(chunks, rules, warnings=warnings)
    assets = figure_rows(chunks, figures or {})
    warn_dangling(chunks, assets)
    docs = list(documents(chunks, rules))
    batch = digest(sorted(doc["source_sha256"] for doc in docs))
    if assets:
        batch = digest([batch, assets])
    raw = [dict(c.model_dump(), batch_id=batch) for c in chunks]
    connection.execute(reload_sql(connection, include_raw=True))
    with connection.cursor() as cursor:
        insert(cursor, "kb_document", docs)
        insert(cursor, "kb_chunk_raw", raw)
        insert(cursor, "kb_leaf", [dict(row, ontology_refs=json.dumps(row["ontology_refs"])) for row in leaves])
        insert(cursor, "kb_chunk_leaf_map", mappings)
        insert(cursor, "kb_figure_assets", assets)
    return {
        "batch_id": batch,
        "missing_locator_warnings": len(warnings),
        "documents": len(docs),
        "chunks": len(raw),
        "figures": len(assets),
        "leaves": len(leaves),
        "mapping_status": Counter(row["mapping_status"] for row in mappings),
    }


def read_chunks(path):
    with path.open(encoding="utf-8-sig") as stream:
        first = next((line for line in stream if line.strip()), "")
        stream.seek(0)
        if first.lstrip().startswith("["):
            return [Chunk.model_validate(row) for row in json.load(stream)]
        return [Chunk.model_validate_json(line) for line in stream if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, required=True)
    parser.add_argument("--figures", type=Path)
    parser.add_argument("--figures-root", type=Path)
    args = parser.parse_args()
    if args.figures_root and not args.figures:
        parser.error("--figures-root requires --figures")
    chunks = read_chunks(args.jsonl)
    figures = read_figures(args.figures, args.figures_root) if args.figures else {}
    with connect_kingbase(readonly=False, dbname=kingbase_database_name()) as connection:
        result = ingest(connection, chunks, figures)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
