"""KingbaseES connection: read-only account, statement timeout, and credentials.

Credentials are resolved strictly from environment variables. Read-only
queries prefer the dedicated ``kb_reader`` account; write/admin callers
require ``KINGBASE_PASSWORD``. No external container command is ever spawned.
"""

from __future__ import annotations

import os
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.config import DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS


class KingbaseConfigError(RuntimeError):
    """Raised when required KingbaseES connection credentials are not configured."""


def _kingbase_statement_timeout_ms() -> int:
    raw = os.getenv("KINGBASE_STATEMENT_TIMEOUT_MS", "").strip()
    if not raw:
        return DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS
    return max(0, int(raw))


def _kingbase_credentials(*, readonly: bool = True) -> tuple[str, str]:
    """Resolve KingbaseES credentials strictly from environment variables.

    Read-only queries prefer the dedicated ``kb_reader`` account when
    ``KINGBASE_READONLY_PASSWORD`` is configured and otherwise fall back to
    ``KINGBASE_USER`` / ``KINGBASE_PASSWORD``. Write/admin callers require
    ``KINGBASE_PASSWORD``. Never spawns external container commands.
    """

    if readonly:
        readonly_password = os.getenv("KINGBASE_READONLY_PASSWORD", "").strip()
        if readonly_password:
            readonly_user = os.getenv("KINGBASE_READONLY_USER", "kb_reader").strip() or "kb_reader"
            return readonly_user, readonly_password
        password = os.getenv("KINGBASE_PASSWORD", "").strip()
        if password:
            user = os.getenv("KINGBASE_USER", "system").strip() or "system"
            return user, password
        raise KingbaseConfigError(
            "未配置 KingbaseES 口令：请设置环境变量 KINGBASE_PASSWORD（或只读查询口令 KINGBASE_READONLY_PASSWORD）"
        )

    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if password:
        user = os.getenv("KINGBASE_USER", "system").strip() or "system"
        return user, password
    raise KingbaseConfigError("未配置 KingbaseES 写入口令：请设置环境变量 KINGBASE_PASSWORD")


def _kingbase_password() -> str:
    _, password = _kingbase_credentials(readonly=False)
    return password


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
    effective_timeout = (
        _kingbase_statement_timeout_ms()
        if statement_timeout_ms is None and readonly
        else statement_timeout_ms
    )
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
