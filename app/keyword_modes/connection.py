"""Kingbase connection for the layered keyword modes.

This copies the live connection settings without importing app.retrieval, so
loading a mode does not import the vector client or the string scorer.
"""

from __future__ import annotations

import os
import subprocess

import psycopg
from psycopg.rows import dict_row


def kingbase_password() -> str:
    configured = os.getenv("KINGBASE_PASSWORD", "")
    if configured:
        return configured
    completed = subprocess.run(
        ["docker", "exec", "kingbase", "bash", "-lc", 'printf %s "$DB_PASSWORD"'],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout


def connect_kingbase() -> psycopg.Connection:
    return psycopg.connect(
        host=os.getenv("KINGBASE_HOST", "127.0.0.1"),
        port=int(os.getenv("KINGBASE_PORT", "54321")),
        user=os.getenv("KINGBASE_USER", "system"),
        password=kingbase_password(),
        dbname=os.getenv("KINGBASE_DB", "lng_kb"),
        row_factory=dict_row,
        connect_timeout=10,
    )
