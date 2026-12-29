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
