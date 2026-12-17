"""Small psycopg3-style surface shared by application and maintenance scripts."""

import os
from typing import Any

from app import db_schema  # noqa: F401 - load database settings before driver selection

DRIVER = os.getenv("LNG_DB_DRIVER", "").strip().lower() or "auto"
if DRIVER not in ("auto", "psycopg", "psycopg2"):
    raise ValueError("LNG_DB_DRIVER must be auto, psycopg or psycopg2")

if DRIVER != "psycopg2":
    try:
        import psycopg as driver
        from psycopg import sql
        from psycopg.rows import dict_row
        from psycopg.types.json import Json
        DRIVER = "psycopg"
    except ImportError:
        if DRIVER == "psycopg":
            raise
        DRIVER = "psycopg2"

if DRIVER == "psycopg2":
    import psycopg2 as driver
    from psycopg2 import sql
    from psycopg2.extras import Json, RealDictCursor as dict_row

Error = driver.Error
IntegrityError = driver.IntegrityError
OperationalError = driver.OperationalError


class Connection:
    """Close on context exit for both drivers, including psycopg2 autocommit."""

    def __init__(self, raw: Any):
        self.raw = raw

    def __getattr__(self, name):
        return getattr(self.raw, name)

    @property
    def autocommit(self):
        return self.raw.autocommit

    @autocommit.setter
    def autocommit(self, value):
        self.raw.autocommit = value

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            if not self.raw.autocommit:
                if exc_type is None:
                    self.raw.commit()
                else:
                    self.raw.rollback()
        finally:
            self.raw.close()

    def execute(self, statement, params=None):
        cursor = self.raw.cursor()
        try:
            cursor.execute(statement, params)
        except Exception:
            cursor.close()
            raise
        return cursor

    def executemany(self, statement, rows):
        with self.raw.cursor() as cursor:
            cursor.executemany(statement, rows)


def connect(*args, **kwargs) -> Connection:
    if DRIVER == "psycopg2":
        autocommit = kwargs.pop("autocommit", False)
        if "row_factory" in kwargs:
            kwargs["cursor_factory"] = kwargs.pop("row_factory")
        raw = driver.connect(*args, **kwargs)
        try:
            raw.autocommit = autocommit
        except Exception:
            raw.close()
            raise
    else:
        raw = driver.connect(*args, **kwargs)
    return Connection(raw)


def sqlstate(exc):
    return getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
