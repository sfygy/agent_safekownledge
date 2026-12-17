"""Process environment readers used by ``app.config``.

Priority (company container / local alike):
1. Process environment variables already set by K8s/CI/shell win.
2. ``_load_dotenv`` only fills keys that are missing from the process
   environment; it never overwrites a present value (including an explicit
   empty string from a Secret/ConfigMap).
3. Typed readers then apply code defaults when the final value is unset or blank.

So: K8s env > ``.env`` file > hard-coded defaults in ``load_settings``.
"""

from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv(path: Path, *, keys: set[str] | None = None) -> None:
    """Fill missing KEY=VALUE entries from a file; never clobber process env."""

    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] in ("'", '"') and value[-1] == value[0]:
            value = value[1:-1]
        if keys is None or key in keys:
            # setdefault: process/K8s env (even "") beats .env
            os.environ.setdefault(key, value)


def _text_env(name: str) -> str:
    return os.getenv(name, "").strip()


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return int(raw)


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return float(raw)


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} 必须是布尔值")
