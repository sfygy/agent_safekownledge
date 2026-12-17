"""Production-target guards for Kingbase and Milvus loader scripts."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

from app.site_databases import BACKUP_DATABASE, SITE_DATABASES

PRODUCTION_OPENGAUSS_DB = "agents"
PROTECTED_DATABASES = {*SITE_DATABASES, "lng_kb"}
PRODUCTION_MILVUS_COLLECTION = "clause_chunks"


def formal_leaf_ids(records: Iterable[dict]) -> set[str]:
    documents = set()
    ids = set()
    count = 0
    for record in records:
        documents.add(record["doc_id"])
        ids.add(record["leaf_id"])
        count += 1
    if len(documents) != 10 or count != 903 or len(ids) != 903:
        raise SystemExit("正式库重装需要 10 份资料、903 条唯一叶子")
    return ids


def kingbase_database_name() -> str:
    name = os.getenv("OPENGAUSS_DB", PRODUCTION_OPENGAUSS_DB)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None:
        raise SystemExit("OPENGAUSS_DB 只能包含字母、数字和下划线")
    if name.lower() == BACKUP_DATABASE:
        raise SystemExit("agents_a_backup is read-only")
    return name


def milvus_collection_name() -> str:
    raw = os.getenv("MILVUS_COLLECTION", PRODUCTION_MILVUS_COLLECTION).strip()
    return raw or PRODUCTION_MILVUS_COLLECTION


def guard_kingbase_load(*, allow_baseline: bool) -> str:
    password = os.getenv("OPENGAUSS_PASSWORD", "").strip()
    if not password:
        raise SystemExit("必须设置 OPENGAUSS_PASSWORD；未设密码禁止导入")
    target_db = kingbase_database_name()
    is_production = target_db in PROTECTED_DATABASES
    if is_production and not allow_baseline:
        raise SystemExit(
            f"禁止指向生产库 {target_db}；评测请设 OPENGAUSS_DB=lng_kb_eval，或人工 --allow-baseline 重装"
        )
    if allow_baseline and is_production:
        if os.getenv("OPENGAUSS_DB", "").strip() != target_db:
            raise SystemExit(f"--allow-baseline 须在环境中显式设置 OPENGAUSS_DB={target_db}")
        print(f"即将 TRUNCATE/写入 Kingbase 目标库: {target_db}")
    return target_db


def guard_milvus_load(*, allow_baseline: bool) -> str:
    password = os.getenv("OPENGAUSS_PASSWORD", "").strip()
    if not password:
        raise SystemExit("必须设置 OPENGAUSS_PASSWORD；未设密码禁止导入")
    collection = milvus_collection_name()
    is_production = collection == PRODUCTION_MILVUS_COLLECTION
    if is_production and not allow_baseline:
        raise SystemExit(
            "禁止写生产 Collection clause_chunks；"
            "请设 MILVUS_COLLECTION=clause_chunks_eval，或人工 --allow-baseline"
        )
    if allow_baseline and is_production:
        if os.getenv("MILVUS_COLLECTION", "").strip() != PRODUCTION_MILVUS_COLLECTION:
            raise SystemExit("--allow-baseline 须在环境中显式设置 MILVUS_COLLECTION=clause_chunks")
        print(f"即将 drop/重建 Milvus Collection: {collection}")
    return collection
