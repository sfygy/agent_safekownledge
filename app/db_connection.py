"""openGauss connection: read-only account, statement timeout, and credentials.

Credentials are resolved strictly from environment variables. Read-only
queries prefer the dedicated ``kb_reader`` account; write/admin callers
require ``OPENGAUSS_PASSWORD``. No external container command is ever spawned.
"""

from __future__ import annotations

import os
from typing import Any

from app import db_driver as psycopg
from app.db_driver import dict_row

from app.config import KingbaseConfigError, _opengauss_statement_timeout_ms


def _required(key: str, default: str) -> str:
    value = os.getenv(key, default).strip()
    if not value:
        raise KingbaseConfigError(f"{key} 不能为空")
    return value


def _kingbase_credentials(*, readonly: bool = True) -> tuple[str, str]:
    if readonly:
        password = os.getenv("OPENGAUSS_READONLY_PASSWORD", "")
        if password.strip():
            return _required("OPENGAUSS_READONLY_USER", "kb_reader"), password
    password = os.getenv("OPENGAUSS_PASSWORD", "")
    if password.strip():
        return _required("OPENGAUSS_USER", "agents_user"), password
    hint = " 或 OPENGAUSS_READONLY_PASSWORD" if readonly else ""
    raise KingbaseConfigError(f"请设置 OPENGAUSS_PASSWORD{hint}")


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


def connection_parameters(*, readonly: bool, dbname: str | None = None) -> dict[str, Any]:
    user, password = _kingbase_credentials(readonly=readonly)
    database = _required("OPENGAUSS_DB", "agents") if dbname is None else dbname.strip()
    if not database:
        raise KingbaseConfigError("OPENGAUSS_DB 不能为空")
    port = _required("OPENGAUSS_PORT", "54329")
    port = port.lstrip("0") or "0"
    if not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
        raise KingbaseConfigError("OPENGAUSS_PORT 必须是 1..65535 的整数")
    return {
        "host": _required("OPENGAUSS_HOST", "127.0.0.1"),
        "port": int(port),
        "dbname": database,
        "user": user,
        "password": password,
    }


def db_credentials_configured() -> bool:
    try:
        connection_parameters(readonly=True)
        _opengauss_statement_timeout_ms()
    except KingbaseConfigError:
        return False
    return True


def opengauss_dsn() -> str:
    """Quote every libpq keyword value, including leading and trailing spaces."""
    fields = []
    for key, value in connection_parameters(readonly=False).items():
        escaped = str(value).replace("\\", "\\\\").replace("'", "\\'")
        fields.append(f"{key}='{escaped}'")
    return " ".join(fields)


def connect_kingbase(
    *,
    readonly: bool = True,
    statement_timeout_ms: int | None = None,
    dbname: str | None = None,
    autocommit: bool = False,
    row_factory: Any = dict_row,
) -> psycopg.Connection:
    kwargs = connection_parameters(readonly=readonly, dbname=dbname)
    kwargs["connect_timeout"] = 10
    if row_factory is not None:
        kwargs["row_factory"] = row_factory
    if autocommit:
        kwargs["autocommit"] = True
    if statement_timeout_ms is None and readonly:
        statement_timeout_ms = _opengauss_statement_timeout_ms()
    options = _kingbase_options(statement_timeout_ms)
    if options:
        kwargs["options"] = options
    return psycopg.connect(**kwargs)
