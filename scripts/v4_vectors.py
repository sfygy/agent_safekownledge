"""Read the committed v4 leaf pool and audit actual embedding input."""

import json
import sys

from app.configs.v4_ingest import load_rules
from app.db_schema import OPENGAUSS_SCHEMA
from scripts.load_guards import kingbase_database_name


def read_v4_leaves(collection):
    from app.db_connection import connect_kingbase

    if OPENGAUSS_SCHEMA != "safeqa_v4" or collection != "clause_chunks_v4":
        raise SystemExit("safeqa_v4 and clause_chunks_v4 must be selected together")
    with connect_kingbase(dbname=kingbase_database_name()) as connection:
        return connection.execute(
            f"SELECT leaf_id, doc_name, title_name, locator, text FROM {OPENGAUSS_SCHEMA}.kb_leaf "
            "WHERE valid IN ('现行', '待确认') ORDER BY leaf_id"
        ).fetchall()


def audit_tokens(tokenizer, records, texts):
    rules = load_rules()
    for record, text in zip(records, texts, strict=True):
        count = len(tokenizer.encode(text, truncation=False, add_special_tokens=True))
        if count > rules.embed_token_warn_limit:
            report = {
                "warning": "truncation" if count > rules.embed_token_hard_limit else "near_limit",
                "leaf_id": record["leaf_id"],
                "locator": record["locator"],
                "tokens": count,
                "limit": rules.embed_token_hard_limit,
            }
            print(json.dumps(report, ensure_ascii=False), file=sys.stderr)


def verify_leaf_ids(client, collection):
    """Compare all IDs, including stale extras, without the Milvus query window limit."""
    from app.db_connection import connect_kingbase
    from app.keyword_modes.index_audit import table_exists

    with connect_kingbase(dbname=kingbase_database_name()) as db:
        def ids(table):
            rows = db.execute(f"SELECT leaf_id FROM {OPENGAUSS_SCHEMA}.{table}").fetchall()
            return {row["leaf_id"] for row in rows}

        expected = ids("kb_leaf")
        sources = {}
        for table in ("kb_leaf_zh_doc", "kb_leaf_bm25_stat"):
            if table_exists(db, f"{OPENGAUSS_SCHEMA}.{table}"):
                sources[table] = ids(table)
            else:
                print(f"skip absent table: {OPENGAUSS_SCHEMA}.{table}", file=sys.stderr)

    iterator = client.query_iterator(
        collection_name=collection, output_fields=["leaf_id"], consistency_level="Strong"
    )
    vectors = set()
    try:
        while batch := iterator.next():
            vectors.update(row["leaf_id"] for row in batch)
    finally:
        iterator.close()
    sources[collection] = vectors
    errors = []
    for name, actual in sources.items():
        if actual != expected:
            missing = expected - actual
            extra = actual - expected
            errors.append(
                f"{name} missing={len(missing)} {sorted(missing)[:5]} extra={len(extra)} {sorted(extra)[:5]}"
            )
    if errors:
        raise SystemExit(f"{OPENGAUSS_SCHEMA}.kb_leaf leaf_id mismatch: " + "; ".join(errors))
    return {name: len(values) for name, values in sources.items()}
