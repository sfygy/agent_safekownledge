"""DBA-managed databases shared by runtime and offline loader guards."""

import os

SITE_DATABASES = frozenset({"agents"})
BACKUP_DATABASE = "agents_a_backup"


def guard_knowledge_write() -> None:
    """Keep online ingest and reader provisioning off isolated databases."""
    database = os.getenv("OPENGAUSS_DB", "agents").strip().lower()
    if database in {BACKUP_DATABASE, "lng_kb"}:
        raise ValueError(f"Protected database: {database}")
