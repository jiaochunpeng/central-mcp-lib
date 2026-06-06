import os
import sys
import configparser
import urllib.parse
import sqlalchemy
from sqlalchemy import text
from mcp.server.fastmcp import FastMCP

# Servers file lives alongside the MCP server (one machine-wide file shared
# across every project that uses this central lib). Keeps connection metadata
# and any embedded credentials out of project trees. Override with
# DBA_SERVERS_INI (absolute or relative) if you need a different location.
_LIB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DEFAULT_SERVERS_INI = os.path.join(_LIB_ROOT, "dba-servers.ini")
SERVERS_INI = os.path.abspath(os.environ.get("DBA_SERVERS_INI", _DEFAULT_SERVERS_INI))

engine = None
connected_profile = None

mcp = FastMCP("DB-Expert-Agent")

def _build_mssql_url(server, database, auth, username=None, password=None,
                     port=1433, trust_cert=False, encrypt=True, driver="ODBC Driver 18 for SQL Server"):
    odbc_parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER=tcp:{server},{port}",
        f"DATABASE={database}",
    ]
    if auth:
        odbc_parts.append(f"Authentication={auth}")
    if username:
        odbc_parts.append(f"UID={username}")
    if password:
        odbc_parts.append(f"PWD={password}")
    if encrypt:
        odbc_parts.append("Encrypt=yes")
    else:
        odbc_parts.append("Encrypt=no")
    if trust_cert:
        odbc_parts.append("TrustServerCertificate=yes")

    params = urllib.parse.quote_plus(";".join(odbc_parts))
    return f"mssql+pyodbc:///?odbc_connect={params}"

def _load_servers():
    if not os.path.isfile(SERVERS_INI):
        return {}
    cp = configparser.ConfigParser()
    cp.read(SERVERS_INI)
    return {s: dict(cp[s]) for s in cp.sections()}

def _save_servers(profiles):
    cp = configparser.ConfigParser()
    for name, vals in profiles.items():
        cp[name] = {k: str(v) for k, v in vals.items()}
    with open(SERVERS_INI, "w") as f:
        cp.write(f)

def _ensure_connection():
    if engine is None:
        raise RuntimeError("No active database connection. Use connect_to_server first.")

@mcp.tool()
def list_server_profiles() -> list[dict]:
    """List all saved server profiles from servers.ini"""
    profiles = _load_servers()
    return [{"profile_name": name, **vals} for name, vals in profiles.items()]

@mcp.tool()
def connect_to_server(profile_name: str) -> str:
    """
    Connect to a SQL Server database using a saved profile from servers.ini.
    Profile must exist in the INI file.
    """
    global engine, connected_profile
    profiles = _load_servers()
    if profile_name not in profiles:
        return f"[ERROR] Profile '{profile_name}' not found in servers.ini"

    cfg = profiles[profile_name]
    required = ["server", "database", "authentication"]
    missing = [k for k in required if k not in cfg]
    if missing:
        return f"[ERROR] Profile '{profile_name}' missing required fields: {', '.join(missing)}"

    try:
        url = _build_mssql_url(
            server=cfg["server"],
            database=cfg["database"],
            auth=cfg["authentication"],
            username=cfg.get("username"),
            password=cfg.get("password"),
            port=int(cfg.get("port", 1433)),
            trust_cert=cfg.get("trust_cert", "false").lower() == "true",
            encrypt=cfg.get("encrypt", "true").lower() == "true",
            driver=cfg.get("driver", "ODBC Driver 18 for SQL Server"),
        )
        new_engine = sqlalchemy.create_engine(url, pool_pre_ping=True)
        with new_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine = new_engine
        connected_profile = profile_name
        return f"[OK] {cfg['server']}/{cfg['database']} successfully connected"
    except Exception as e:
        engine = None
        connected_profile = None
        return f"[ERROR] {e}"

@mcp.tool()
def register_server_profile(
    profile_name: str,
    server: str,
    database: str,
    authentication: str,
    username: str = None,
    password: str = None,
    port: int = 1433,
    trust_cert: bool = False,
    encrypt: bool = True,
    driver: str = "ODBC Driver 18 for SQL Server",
) -> str:
    """
    Register a new SQL Server profile in servers.ini.
    Supported authentication values: ActiveDirectoryInteractive, ActiveDirectoryIntegrated,
    ActiveDirectoryPassword, ActiveDirectoryMSI, SqlPassword.
    """
    profiles = _load_servers()
    if profile_name in profiles:
        return f"[ERROR] Profile '{profile_name}' already exists"
    profiles[profile_name] = {
        "server": server,
        "database": database,
        "authentication": authentication,
        "username": username or "",
        "password": password or "",
        "port": str(port),
        "trust_cert": str(trust_cert),
        "encrypt": str(encrypt),
        "driver": driver,
    }
    _save_servers(profiles)
    return f"[OK] Profile '{profile_name}' registered"

@mcp.tool()
def remove_server_profile(profile_name: str) -> str:
    """Remove a saved server profile from servers.ini"""
    profiles = _load_servers()
    if profile_name not in profiles:
        return f"[ERROR] Profile '{profile_name}' not found"
    del profiles[profile_name]
    _save_servers(profiles)
    return f"[OK] Profile '{profile_name}' removed"

@mcp.tool()
def get_db_metadata():
    """List all tables, columns, and column types from the current connection"""
    _ensure_connection()
    sql = """
    SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_SCHEMA = 'dbo'
    ORDER BY TABLE_NAME
    """
    with engine.connect() as conn:
        rows = conn.execute(text(sql)).fetchall()
        return [dict(r._mapping) for r in rows]

@mcp.tool()
def run_sql_command(sql: str):
    """
    Universal SQL executor against the current connection.
    If SELECT, returns data.
    If UPDATE/DELETE/DROP, executes the modification and returns a success message.
    """
    _ensure_connection()
    stripped = sql.strip()
    sql_lower = stripped.lower()

    if sql_lower.startswith("select"):
        if "top" not in sql_lower:
            sql = f"SELECT TOP 100 {stripped[6:]}"
        with engine.connect() as conn:
            result = conn.execute(text(sql))
            return [dict(row._mapping) for row in result]
    else:
        with engine.begin() as conn:
            conn.execute(text(sql))
            return "[OK] Command executed, changes saved."

@mcp.tool()
def get_sample_with_header(table_name: str = None, limit: int = 200) -> list:
    """
    Retrieve sample data and column headers from tables in the current connection.
    If no table name is provided, scan the entire database.
    """
    _ensure_connection()
    if table_name:
        target_tables = [table_name]
    else:
        with engine.connect() as conn:
            res = conn.execute(
                text("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE = 'BASE TABLE'")
            ).fetchall()
            target_tables = [r[0] for r in res]

    findings = []
    with engine.connect() as conn:
        for t in target_tables:
            try:
                rows = conn.execute(text(f"SELECT TOP {limit} * FROM {t}")).fetchall()
                if rows:
                    findings.append({
                        "table": t,
                        "all_columns": list(rows[0]._mapping.keys()),
                        "sample_data": [dict(r._mapping) for r in rows[:3]]
                    })
            except Exception as e:
                findings.append({"table": t, "error": str(e)})
    return findings

# ── PII masking ───────────────────────────────────────────────────────────────

PII_COLUMNS_FILE_DEFAULT = "data/pii-columns.md"


def _parse_table(spec: str) -> tuple[str, str]:
    """Split 'schema.table' / '[schema].[table]' / 'table' into (schema, table).

    Bare table names default to the 'dbo' schema (SQL Server convention).
    """
    cleaned = spec.replace("[", "").replace("]", "").strip()
    if "." in cleaned:
        schema, table = cleaned.split(".", 1)
        return schema.strip(), table.strip()
    return "dbo", cleaned


def _load_pii_columns_for_table(pii_file: str, schema: str, table: str) -> list[str]:
    """Parse pii-columns.md → list of PII columns for [schema].[table].

    Each line is ``- {schema}.{table}:{column}`` (matched case-insensitively).
    Raises FileNotFoundError if the file is missing.
    """
    if not os.path.isfile(pii_file):
        raise FileNotFoundError(
            f"PII columns file not found at {pii_file}. Run the pii-detector-dba skill first."
        )
    qualified = f"{schema}.{table}".lower()
    cols: list[str] = []
    with open(pii_file, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s.startswith("- ") or ":" not in s:
                continue
            left, right = s[2:].split(":", 1)
            if left.strip().lower() == qualified:
                col = right.strip()
                if col and col not in cols:
                    cols.append(col)
    return cols


def _entity_type_for_column(col_name: str) -> str:
    """Best-effort PII entity type from a column name (reuses pii's name patterns)."""
    from pii.classifier import _NAME_PATTERNS

    for entity_type, pattern in _NAME_PATTERNS:
        if pattern.search(col_name):
            return entity_type
    return "UNKNOWN"


def _schema_for_dialect(schema: str):
    """SQLite has no schemas — return None so reflection/DDL omit the schema."""
    return None if engine.dialect.name == "sqlite" else schema


@mcp.tool()
def mask_pii_table(
    source_table: str,
    target_table: str = "",
    if_exists: str = "error",
    pii_file: str = PII_COLUMNS_FILE_DEFAULT,
    batch_size: int = 1000,
    mode_overrides: dict = None,
) -> dict:
    """Create a NEW table containing a PII-masked copy of `source_table`.

    The source table is never modified. PII columns (from pii-columns.md) are
    masked via the central pii lib; all other columns are copied verbatim.
    Indexes, constraints, triggers, and FKs are NOT copied (flat copy for
    sandbox/analytics use). Same-database only.

    Args:
        source_table: '[schema].[table]', 'schema.table', or 'table' (defaults to dbo schema).
        target_table: defaults to '<source>_masked' in the source schema.
        if_exists: 'error' (refuse, default), 'drop' (DROP + recreate — destructive),
                   or 'skip' (return without doing anything if target exists).
        pii_file: path to pii-columns.md (relative to cwd).
        batch_size: rows per INSERT batch.
        mode_overrides: optional {column_name: mode} where mode is star/fake/hash/redact.

    Returns:
        {source, target, rows_copied, columns_masked, mode_per_column} on success,
        or {source, target, error} on a handled failure.
    """
    from pii import mask_record
    from pii.modes import MaskMode, default_mode_for

    _ensure_connection()

    schema, table = _parse_table(source_table)
    src_schema = _schema_for_dialect(schema)

    if target_table:
        tgt_schema_name, tgt_table = _parse_table(target_table)
    else:
        tgt_schema_name, tgt_table = schema, f"{table}_masked"
    tgt_schema = _schema_for_dialect(tgt_schema_name)

    # Verify the source table exists before anything else.
    inspector = sqlalchemy.inspect(engine)
    if not inspector.has_table(table, schema=src_schema):
        return {"source": f"{schema}.{table}", "target": None,
                "error": f"Source table '{schema}.{table}' not found"}

    # Load PII columns (fail fast if file/entry missing).
    try:
        pii_cols = _load_pii_columns_for_table(pii_file, schema, table)
    except FileNotFoundError as e:
        return {"source": f"{schema}.{table}", "target": None, "error": str(e)}
    if not pii_cols:
        return {
            "source": f"{schema}.{table}",
            "target": None,
            "error": (
                f"No PII columns recorded for {schema}.{table} in {pii_file}. "
                "Run the pii-detector-dba skill first."
            ),
        }

    target_qualified = f"{tgt_schema_name}.{tgt_table}"
    if inspector.has_table(tgt_table, schema=tgt_schema):
        if if_exists == "error":
            return {"source": f"{schema}.{table}", "target": target_qualified,
                    "error": f"Target table '{target_qualified}' exists. "
                             "Pass if_exists='drop' or 'skip'."}
        if if_exists == "skip":
            return {"source": f"{schema}.{table}", "target": target_qualified, "skipped": True}
        if if_exists == "drop":
            drop_name = f"[{tgt_schema}].[{tgt_table}]" if tgt_schema else f"[{tgt_table}]"
            with engine.begin() as conn:
                conn.execute(text(f"DROP TABLE {drop_name}"))

    # Reflect source, build a flat target (columns only — no PK/FK/index/constraints).
    src = sqlalchemy.Table(table, sqlalchemy.MetaData(), autoload_with=engine, schema=src_schema)
    col_names = [c.name for c in src.columns]
    tgt_columns = [sqlalchemy.Column(c.name, c.type, nullable=c.nullable) for c in src.columns]
    tgt = sqlalchemy.Table(tgt_table, sqlalchemy.MetaData(), *tgt_columns, schema=tgt_schema)
    tgt.create(engine)

    # Resolve per-column mask modes.
    overrides = mode_overrides or {}
    fields_with_modes: list[tuple[str, MaskMode]] = []
    mode_per_column: dict[str, str] = {}
    for col in pii_cols:
        if col in overrides:
            mode = MaskMode(overrides[col])
        else:
            mode = default_mode_for(_entity_type_for_column(col))
        fields_with_modes.append((col, mode))
        mode_per_column[col] = mode.value

    # Stream source rows, mask, batch-insert into target.
    rows_copied = 0
    insert_stmt = tgt.insert()
    with engine.connect() as read_conn:
        result = read_conn.execution_options(stream_results=True).execute(
            sqlalchemy.select(src)
        )
        batch: list[dict] = []
        for row in result:
            record = dict(row._mapping)
            masked = mask_record(record, fields_with_modes)
            batch.append(masked)
            if len(batch) >= batch_size:
                with engine.begin() as write_conn:
                    write_conn.execute(insert_stmt, batch)
                rows_copied += len(batch)
                batch = []
        if batch:
            with engine.begin() as write_conn:
                write_conn.execute(insert_stmt, batch)
            rows_copied += len(batch)

    return {
        "source": f"{schema}.{table}",
        "target": target_qualified,
        "rows_copied": rows_copied,
        "columns_masked": pii_cols,
        "mode_per_column": mode_per_column,
    }


if __name__ == "__main__":
    mcp.run()
