"""Create a fresh local PG database from a safeqa data-only dump."""

import argparse
import subprocess
from pathlib import Path


def execute(database: str, sql: bytes) -> None:
    subprocess.run(
        ["docker", "exec", "-i", "-u", "omm", "lng-opengauss", "bash", "-lc",
         f"gsql -v ON_ERROR_STOP=1 -d {database}"],
        input=sql,
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", type=Path)
    parser.add_argument("target", choices=["agents", "lng088_verify_pg"])
    args = parser.parse_args()
    target = args.target
    sql_dir = Path(__file__).resolve().parents[3] / "sql"
    ddl = (sql_dir / "opengauss_safeqa.sql").read_bytes()
    grant = b"GRANT CONNECT ON DATABASE agents TO agents_user;"
    if ddl.count(grant) != 1:
        raise ValueError("Unexpected CONNECT grant in schema file")
    ddl = ddl.replace(grant, f"GRANT CONNECT ON DATABASE {target} TO agents_user;".encode())
    data = args.dump.read_bytes().replace(b"SET session_replication_role = replica;", b"")
    migration = (sql_dir / "migrate_a2a_sessions.sql").read_bytes()
    reader = (sql_dir / "kb_readonly.sql").read_bytes()
    reader = reader.replace(b"lng_kb", target.encode()).replace(b"SCHEMA kb ", b"SCHEMA safeqa ")
    reader = reader.replace(b"kb.", b"safeqa.")

    # CREATE fails on existing databases. Never reuse a partially imported target.
    execute("postgres", f"CREATE DATABASE {target} DBCOMPATIBILITY='PG';".encode())
    execute(target, ddl)
    execute(target, data)
    execute(target, migration)
    execute(target, b"UPDATE safeqa.a2a_tasks SET session_id='' WHERE session_id IS NULL;")
    execute(target, reader)


if __name__ == "__main__":
    main()
