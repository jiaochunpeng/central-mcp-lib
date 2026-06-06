"""Integration test for mask_pii_table using SQLAlchemy + in-memory SQLite.

The tool uses dialect-agnostic SQLAlchemy reflection (Inspector + Table), so the
same code path that runs against SQL Server in production is exercised here
against SQLite — no live database required.
"""
from pathlib import Path

import pytest
import sqlalchemy

pytestmark = pytest.mark.integration


@pytest.fixture
def fixtures_dir() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def sqlite_engine(monkeypatch):
    """Patch dba.server.engine to a shared in-memory SQLite, seed source data."""
    from dba import server

    # A single shared in-memory DB for the connection lifetime.
    eng = sqlalchemy.create_engine(
        "sqlite://",
        future=True,
        poolclass=sqlalchemy.pool.StaticPool,
        connect_args={"check_same_thread": False},
    )
    with eng.begin() as conn:
        conn.execute(sqlalchemy.text(
            "CREATE TABLE test_customers ("
            " id INTEGER PRIMARY KEY,"
            " name TEXT NOT NULL,"
            " email TEXT,"
            " phone TEXT)"
        ))
        conn.execute(sqlalchemy.text(
            "INSERT INTO test_customers (id, name, email, phone) VALUES "
            "(1, 'Alice', 'alice@example.com', '4155551111'),"
            "(2, 'Bob', 'bob@example.com', '4155552222'),"
            "(3, 'Carol', 'carol@example.com', '4155553333')"
        ))
    monkeypatch.setattr(server, "engine", eng)
    monkeypatch.setattr(server, "_ensure_connection", lambda: None)
    return eng


def test_mask_creates_new_table_with_pii_masked(sqlite_engine, fixtures_dir, monkeypatch):
    from dba.server import mask_pii_table

    monkeypatch.chdir(fixtures_dir.parent)  # cwd holds fixtures/pii-columns.md
    result = mask_pii_table(
        source_table="dbo.test_customers",
        pii_file="fixtures/pii-columns.md",
    )

    assert result.get("error") is None, result
    assert result["rows_copied"] == 3
    assert set(result["columns_masked"]) == {"email", "phone"}

    with sqlite_engine.connect() as conn:
        rows = conn.execute(sqlalchemy.text(
            "SELECT id, name, email, phone FROM test_customers_masked ORDER BY id"
        )).all()
    assert len(rows) == 3
    # id preserved
    assert rows[0][0] == 1
    # name is not a PII column -> untouched
    assert rows[0][1] == "Alice"
    # email + phone masked (differ from source)
    assert rows[0][2] != "alice@example.com"
    assert rows[0][3] != "4155551111"
    # but still populated (not dropped)
    assert rows[0][2]
    assert rows[0][3]


def test_mask_errors_when_target_exists_and_if_exists_error(sqlite_engine, fixtures_dir, monkeypatch):
    from dba.server import mask_pii_table

    monkeypatch.chdir(fixtures_dir.parent)
    mask_pii_table(source_table="dbo.test_customers", pii_file="fixtures/pii-columns.md")
    result = mask_pii_table(source_table="dbo.test_customers", pii_file="fixtures/pii-columns.md")
    assert result.get("error") and "exists" in result["error"].lower()


def test_mask_skip_when_target_exists(sqlite_engine, fixtures_dir, monkeypatch):
    from dba.server import mask_pii_table

    monkeypatch.chdir(fixtures_dir.parent)
    mask_pii_table(source_table="dbo.test_customers", pii_file="fixtures/pii-columns.md")
    result = mask_pii_table(
        source_table="dbo.test_customers", pii_file="fixtures/pii-columns.md", if_exists="skip"
    )
    assert result.get("skipped") is True


def test_mask_errors_when_source_missing(sqlite_engine, fixtures_dir, monkeypatch):
    from dba.server import mask_pii_table

    monkeypatch.chdir(fixtures_dir.parent)
    result = mask_pii_table(source_table="dbo.does_not_exist", pii_file="fixtures/pii-columns.md")
    assert result.get("error") and "not found" in result["error"].lower()


def test_mask_errors_when_pii_file_missing(sqlite_engine, fixtures_dir, monkeypatch):
    from dba.server import mask_pii_table

    monkeypatch.chdir(fixtures_dir.parent)
    result = mask_pii_table(source_table="dbo.test_customers", pii_file="fixtures/nope.md")
    assert result.get("error") and "pii" in result["error"].lower()
