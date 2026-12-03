"""Production-target guards for Kingbase and Milvus loader scripts."""

from __future__ import annotations

import os
import re
import sys

PRODUCTION_KINGBASE_DB = "lng_kb"
PRODUCTION_MILVUS_COLLECTION = "clause_chunks"


def kingbase_database_name() -> str:
    name = os.getenv("KINGBASE_DB", PRODUCTION_KINGBASE_DB)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None:
        raise SystemExit("KINGBASE_DB 只能包含字母、数字和下划线")
    return name


def milvus_collection_name() -> str:
    raw = os.getenv("MILVUS_COLLECTION", PRODUCTION_MILVUS_COLLECTION).strip()
    return raw or PRODUCTION_MILVUS_COLLECTION


def guard_kingbase_load(*, allow_baseline: bool) -> str:
    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if not password:
        raise SystemExit("必须设置 KINGBASE_PASSWORD；未设密码禁止导入")
    target_db = kingbase_database_name()
    is_production = target_db == PRODUCTION_KINGBASE_DB
    if is_production and not allow_baseline:
        raise SystemExit(
            "禁止指向生产库 lng_kb；评测请设 KINGBASE_DB=lng_kb_eval，或人工 --allow-baseline 重装"
        )
    if allow_baseline and is_production:
        if os.getenv("KINGBASE_DB", "").strip() != PRODUCTION_KINGBASE_DB:
            raise SystemExit("--allow-baseline 须在环境中显式设置 KINGBASE_DB=lng_kb")
        print(f"即将 TRUNCATE/写入 Kingbase 目标库: {target_db}")
    return target_db


def guard_milvus_load(*, allow_baseline: bool) -> str:
    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if not password:
        raise SystemExit("必须设置 KINGBASE_PASSWORD；未设密码禁止导入")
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