"""Offline DDL contracts and an opt-in, rollback-only local openGauss check."""

import os
import re
from pathlib import Path

import pytest

from app import db_driver, db_schema

SQL = Path(__file__).resolve().parents[1] / "sql"
RAW = "kb_chunk_raw"
MAP = "kb_chunk_leaf_map"
MIGRATION = "migrations/003_v4_chunk_sidecar.sql"


def read_sql(name):
    return (SQL / name).read_text(encoding="utf-8")


def table_body(ddl, table):
    match = re.search(rf"CREATE TABLE IF NOT EXISTS kb\.{table} \((.*?)\n\);", ddl, re.S)
    assert match, table
    return [line.strip().rstrip(",") for line in match[1].strip().splitlines()]


@pytest.mark.parametrize("schema", ["safeqa_v4", "another_schema", "safeqa"])
def test_render_and_bootstrap_parity(monkeypatch, schema):
    monkeypatch.setattr(db_schema, "OPENGAUSS_SCHEMA", schema)
    migration = read_sql(MIGRATION)
    template = read_sql("kb_leaf.sql")
    reader = read_sql("kb_readonly.sql")
    for sql in (migration, template, reader):
        rendered = db_schema.render_kb_ddl(sql)
        assert not re.search(r"\bkb\.", rendered)
        if schema != "safeqa":
            assert "safeqa." not in rendered
        assert rendered == re.sub(r"\bkb\b", schema, sql)
    site = read_sql("opengauss_safeqa.sql").replace("safeqa.", "kb.")
    ddl, grant = migration.split("GRANT ")
    assert ddl.strip() in template
    assert migration.strip() in site.split("COMMIT;")[0]
    assert " ".join(grant.split()) == (
        "SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLE "
        "kb.kb_chunk_raw, kb.kb_chunk_leaf_map TO agents_user;"
    )
    for table in (RAW, MAP):
        assert [line for line in reader.splitlines() if f"kb.{table} " in line] == [
            f"REVOKE ALL ON TABLE kb.{table} FROM kb_reader;",
            f"GRANT SELECT ON TABLE kb.{table} TO kb_reader;",
        ]


def test_columns_and_indexes():
    migration = read_sql(MIGRATION)
    assert table_body(migration, RAW) == [
        "chunk_id varchar(128) PRIMARY KEY",
        "doc_id varchar(128) NOT NULL",
        "parent_id varchar(128)",
        "block_type varchar(64) NOT NULL",
        "text text NOT NULL",
        "heading_path text[] NOT NULL DEFAULT ARRAY[]::text[]",
        "locator text NOT NULL DEFAULT ''",
        "page_no integer",
        "source_file text NOT NULL",
        "category varchar(64)",
        "ledger_row integer",
        "sub_category varchar(64)",
        "doc_no text",
        "version varchar(64)",
        "publish_level varchar(64)",
        "issue_date text",
        "effective_date text",
        "status varchar(32)",
        "citable_as_source boolean",
        "department text",
        "original_format varchar(32)",
        "security_level varchar(32)",
        "business_domains text[] NOT NULL DEFAULT ARRAY[]::text[]",
        "notes text",
        "rule_version varchar(32)",
        "batch_id varchar(64)",
        "loaded_at timestamp NOT NULL DEFAULT now()",
    ]
    assert table_body(migration, MAP) == [
        "chunk_id varchar(128) PRIMARY KEY REFERENCES kb.kb_chunk_raw (chunk_id) ON DELETE CASCADE",
        "leaf_id varchar(64) REFERENCES kb.kb_leaf (leaf_id) ON DELETE SET NULL",
        "raw_locator text NOT NULL DEFAULT ''",
        "leaf_locator text",
        "mapping_status varchar(32) NOT NULL CHECK (length(trim(mapping_status)) > 0)",
        "skip_reason text",
        "mapped_at timestamp NOT NULL DEFAULT now()",
    ]
    assert re.findall(r"CREATE INDEX IF NOT EXISTS (.*);", migration) == [
        "idx_kb_chunk_raw_doc_id ON kb.kb_chunk_raw (doc_id)",
        "idx_kb_chunk_raw_parent_id ON kb.kb_chunk_raw (parent_id)",
        "idx_kb_chunk_raw_doc_locator ON kb.kb_chunk_raw (doc_id, locator)",
        "idx_kb_chunk_raw_status_citable ON kb.kb_chunk_raw (status, citable_as_source)",
        "idx_kb_chunk_leaf_map_leaf_id ON kb.kb_chunk_leaf_map (leaf_id) WHERE leaf_id IS NOT NULL",
        "idx_kb_chunk_leaf_map_status ON kb.kb_chunk_leaf_map (mapping_status)",
    ]
    assert not re.search(r"\b(UNIQUE|ALTER|DROP|TRUNCATE TABLE)\b", migration, re.I)


def test_legacy_tables():
    site = read_sql("opengauss_safeqa.sql").replace("safeqa.", "kb.")
    templates = read_sql("kb_leaf.sql") + read_sql("keyword_modes.sql")
    for table in ("kb_document", "kb_ingest_batch", "kb_leaf", "kb_leaf_zh_doc",
                  "kb_leaf_bm25_stat", "kb_leaf_bm25_posting"):
        expected = table_body(templates, table)
        if table == "kb_leaf":
            assert len(expected) == 24
            assert expected[-1] == "CONSTRAINT uq_kb_leaf_doc_id_locator UNIQUE (doc_id, locator)"
            # The site permits NULL obligations for compatibility with A mode.
            expected[expected.index("obligation varchar(16) NOT NULL")] = "obligation varchar(16)"
        assert table_body(site, table) == expected


@pytest.mark.skipif(os.getenv("LNG_V4_SANDBOX") != "1", reason="requires local safeqa_v4")
def test_local_sandbox():
    with db_driver.connect(host="127.0.0.1", port=54329, dbname="agents",
                           user="agents_user", password=os.environ["OPENGAUSS_PASSWORD"]) as db:
        try:
            db.execute("SET LOCAL search_path TO safeqa_v4, pg_catalog")
            assert db.execute("SELECT current_schema(), current_user").fetchone() == (
                "safeqa_v4", "agents_user"
            )
            indexes = db.execute(
                "SELECT indexname FROM pg_indexes WHERE schemaname='safeqa_v4' "
                "AND tablename IN ('kb_chunk_raw','kb_chunk_leaf_map','kb_figure_assets')"
            ).fetchall()
            links = read_sql("migrations/004_v4_table_figure_links.sql")
            assert {row[0] for row in indexes if row[0].startswith("idx_")} == set(
                re.findall(r"CREATE INDEX IF NOT EXISTS (\w+)", read_sql(MIGRATION) + links)
            )
            for table in (RAW, MAP, "kb_figure_assets"):
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                    assert db.execute("SELECT has_table_privilege(%s, %s)",
                                      ("safeqa_v4." + table, privilege)).fetchone()[0]
            db.execute("INSERT INTO kb_document VALUES ('d','doc','L','active',repeat('a',64),1)")
            db.execute("""
                INSERT INTO kb_leaf
                SELECT id,'d','doc','title',loc,'clause','{}',id,'{}','must',
                       NULL,NULL,NULL,NULL,'{}','{}','{}','{}','{}','{}','L','active','[]'
                FROM (VALUES ('l1','A#p1'), ('l2','A#p2')) AS parts(id,loc)
            """)
            db.execute("""
                INSERT INTO kb_chunk_raw (chunk_id,doc_id,block_type,text,source_file,locator)
                VALUES ('ext#1','d','clause',' one ','doc','A')
            """)
            db.execute("""
                INSERT INTO kb_chunk_raw
                    (chunk_id,doc_id,block_type,text,source_file,locator,parent_id,citable_as_source,issue_date)
                VALUES ('ext#2','d','clause','two','doc','A','parent',true,'2024-05'),
                       ('parent','d','section','title','doc',DEFAULT,NULL,false,NULL)
            """)
            db.execute("""
                INSERT INTO kb_chunk_leaf_map (chunk_id,leaf_id,raw_locator,leaf_locator,mapping_status)
                VALUES ('ext#1','l1','A','A#p1','mapped'), ('ext#2','l2','A','A#p2','mapped'),
                       ('parent',NULL,DEFAULT,NULL,'skipped_parent_only')
            """)
            assert db.execute("""
                SELECT r.chunk_id,r.text,r.citable_as_source,r.security_level,r.issue_date,
                       r.heading_path,r.business_domains,r.locator,m.raw_locator,l.leaf_id,l.locator
                FROM kb_chunk_raw r JOIN kb_chunk_leaf_map m USING (chunk_id)
                LEFT JOIN kb_leaf l ON l.leaf_id=m.leaf_id AND l.locator=m.leaf_locator
                WHERE r.doc_id = 'd' ORDER BY r.chunk_id
            """).fetchall() == [
                ("ext#1", " one ", None, None, None, [], [], "A", "A", "l1", "A#p1"),
                ("ext#2", "two", True, None, "2024-05", [], [], "A", "A", "l2", "A#p2"),
                ("parent", "title", False, None, None, [], [], "", "", None, None),
            ]
            assert db.execute("""
                SELECT leaf_id, leaf_locator, mapping_status FROM kb_chunk_leaf_map
                WHERE chunk_id='parent'
            """).fetchone() == (None, None, "skipped_parent_only")
            assert db.execute("""
                SELECT related_table_ids, related_figure_ids FROM kb_chunk_raw WHERE chunk_id='parent'
            """).fetchone() == ([], [])
            for assignment, state in [
                ("leaf_id='missing'", "23503"), ("chunk_id='missing'", "23503"),
                ("mapping_status='  '", "23514"),
            ]:
                db.execute("SAVEPOINT invalid_map")
                with pytest.raises(db_driver.Error) as error:
                    db.execute(f"UPDATE kb_chunk_leaf_map SET {assignment} WHERE chunk_id='parent'")
                db.execute("ROLLBACK TO SAVEPOINT invalid_map")
                assert db_driver.sqlstate(error.value) == state
            db.execute("DELETE FROM kb_leaf WHERE leaf_id='l1'")
            assert db.execute("SELECT leaf_id FROM kb_chunk_leaf_map WHERE chunk_id='ext#1'").fetchone() == (None,)
            db.execute("DELETE FROM kb_chunk_raw WHERE chunk_id='ext#2'")
            assert not db.execute("SELECT 1 FROM kb_chunk_leaf_map WHERE chunk_id='ext#2'").fetchone()
        finally:
            db.rollback()
