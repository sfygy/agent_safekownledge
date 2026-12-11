"""Kingbase connection for the layered keyword modes.

This copies the live connection settings without importing app.retrieval, so
loading a mode does not import the vector client or the string scorer.
"""

from __future__ import annotations

import os
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.config import DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS


def kingbase_password() -> str:
    configured = os.getenv("KINGBASE_PASSWORD", "").strip()
    if configured:
        return configured
    raise RuntimeError("未配置 KingbaseES 口令：请设置环境变量 KINGBASE_PASSWORD")


def _kingbase_credentials(*, readonly: bool = True) -> tuple[str, str]:
    if readonly:
        readonly_password = os.getenv("KINGBASE_READONLY_PASSWORD", "").strip()
        if readonly_password:
            readonly_user = os.getenv("KINGBASE_READONLY_USER", "kb_reader").strip() or "kb_reader"
            return readonly_user, readonly_password
    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if password:
        user = os.getenv("KINGBASE_USER", "system").strip() or "system"
        return user, password
    raise RuntimeError(
        "未配置 KingbaseES 口令：请设置环境变量 KINGBASE_PASSWORD（或只读查询口令 KINGBASE_READONLY_PASSWORD）"
    )


def _kingbase_options(statement_timeout_ms: int | None) -> str | None:
    existing = os.getenv("PGOPTIONS", "").strip()
    parts = [existing] if existing else []
    if statement_timeout_ms is not None and statement_timeout_ms > 0 and "statement_timeout" not in existing:
        parts.append(f"-c statement_timeout={int(statement_timeout_ms)}")
    combined = " ".join(parts).strip()
    return combined or None


def connect_kingbase(
    *,
    readonly: bool = True,
    statement_timeout_ms: int | None = None,
) -> psycopg.Connection:
    user, password = _kingbase_credentials(readonly=readonly)
    raw_timeout = os.getenv("KINGBASE_STATEMENT_TIMEOUT_MS", "").strip()
    default_timeout = max(0, int(raw_timeout)) if raw_timeout else DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS
    effective_timeout = default_timeout if statement_timeout_ms is None and readonly else statement_timeout_ms
    kwargs: dict[str, Any] = {
        "host": os.getenv("KINGBASE_HOST", "127.0.0.1"),
        "port": int(os.getenv("KINGBASE_PORT", "54321")),
        "user": user,
        "password": password,
        "dbname": os.getenv("KINGBASE_DB", "lng_kb"),
        "row_factory": dict_row,
        "connect_timeout": 10,
    }
    options = _kingbase_options(effective_timeout)
    if options is not None:
        kwargs["options"] = options
    return psycopg.connect(**kwargs)
