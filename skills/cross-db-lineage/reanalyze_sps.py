#!/usr/bin/env python3
"""
Re-analyze all SPs with improved cross-db/dynamic SQL parsing.
Supports: 4-part (Server.DB.Schema.Table), 3-part (DB.Schema.Table),
2-part (Schema.Table), double-dot (DB..Table), OPENQUERY, dynamic SQL literals.
Filters aliases, keywords, data types from upstream/downstream.
Verifies tables exist in wiki or reference scripts.
Normalizes all refs to canonical 3-part (DB.Schema.Table):
  1-part → {DB}.dbo.{name};  2-part → {DB}.{Schema}.{Table};  3+/4-part left as-is.
"""

import re
import json
from pathlib import Path
from datetime import datetime

BASE = Path(__file__).resolve().parents[3]
REF_ROOT = BASE / 'reference' / 'DW Definations'
WIKI_ROOT = BASE / 'wiki'

KNOWN_DBS = ['DataLake', 'Datalake', 'Numero', 'DNA_Daily', 'Analytics', 'MDS',
             'ADMIN-DWPROD', 'ADMIN-DWREPORTS', 'ADMIN-SQLSERVER', 'ADMIN-SQL', 'Finance']
KNOWN_SERVERS = ['admin-dwprod', 'admin-dwreports', 'admin-sqlserver', 'admin-sql',
                 'ADMIN-DWPROD', 'ADMIN-DWREPORTS', 'ADMIN-SQLSERVER', 'ADMIN-SQL',
                 'AVISO_GF', 'COLLABRIAGF', 'GF_LODESTAR']
EXTERNAL_DBS = ['AVISO_GF', 'COLLABRIAGF', 'GF_LODESTAR', 'DNA_DAILY', 'Finance']

DATA_TYPES = {
    'INT', 'INTEGER', 'BIGINT', 'SMALLINT', 'TINYINT', 'BIT', 'DECIMAL', 'NUMERIC',
    'MONEY', 'SMALLMONEY', 'FLOAT', 'REAL', 'DATE', 'DATETIME', 'DATETIME2',
    'DATETIMEOFFSET', 'SMALLDATETIME', 'TIME', 'CHAR', 'VARCHAR', 'NCHAR', 'NVARCHAR',
    'TEXT', 'NTEXT', 'BINARY', 'VARBINARY', 'IMAGE', 'HIERARCHYID', 'UNIQUEIDENTIFIER',
    'SQL_VARIANT', 'XML', 'GEOGRAPHY', 'GEOMETRY', 'SYSNAME', 'TIMESTAMP', 'ROWVERSION',
    'TABLE', 'CURSOR', 'SERIAL', 'BIGSERIAL',
}

RESERVED = {
    'INFORMATION_SCHEMA', 'SYSTEM', 'SYS', 'SET', 'STATISTICS', 'SELECT', 'FROM',
    'WHERE', 'JOIN', 'INNER', 'LEFT', 'RIGHT', 'FULL', 'OUTER', 'CROSS', 'ON',
    'AND', 'OR', 'ORDER', 'GROUP', 'BY', 'HAVING', 'INSERT', 'INTO', 'UPDATE',
    'DELETE', 'MERGE', 'VALUES', 'NULL', 'NOT', 'IN', 'EXISTS', 'TOP', 'DISTINCT',
    'AS', 'DESC', 'ASC', 'IS', 'LIKE', 'BETWEEN', 'OPENQUERY', 'EXEC', 'EXECUTE',
    'CALL', 'BEGIN', 'COMMIT', 'ROLLBACK', 'TRY', 'CATCH', 'THROW', 'WAITFOR',
    'DELAY', 'TIME', 'PROCEDURE', 'RETURN', 'RAISERROR', 'PRINT', 'OUTPUT',
    'INSERTED', 'DELETED', 'OBJECT_NAME', 'OBJECT_ID', 'SCHEMA_NAME', 'DB_NAME',
    'ERROR_MESSAGE', 'GETDATE', 'DATEADD', 'DATEDIFF', 'CAST', 'CONVERT',
    'ISNULL', 'COALESCE', 'NULLIF', 'ROW_NUMBER', 'RANK', 'DENSE_RANK',
    'PARTITION', 'OVER', 'ERROR_NUMBER', 'TRUNCATE', 'TABLE', 'DROP', 'IF',
    'EXISTS', 'TYPE', 'COLUMN', 'PROPERTY', 'LEN', 'SUBSTRING', 'CHARINDEX',
    'PATINDEX', 'REPLACE', 'UPPER', 'LOWER', 'RTRIM', 'LTRIM', 'LEFT', 'RIGHT',
    'REVERSE', 'GETANSINULL', 'HOST_NAME', 'APP_NAME', 'ORIGINAL_LOGIN',
    'CURRENT_USER', 'SESSION_USER', 'SYSTEM_USER', 'USER_NAME', 'DATEPART',
    'DATENAME', 'YEAR', 'MONTH', 'DAY', 'GETUTCDATE', 'SYSDATETIME',
    'SYSUTCDATETIME', 'SYSDATETIMEOFFSET', 'NEWID', 'CURRENT_TIMESTAMP',
    'SCOPE_IDENTITY', 'IDENT_CURRENT', 'IDENTITY', 'ROWCOUNT', 'ERROR',
    'VALUE', 'VALUES', 'SP_EXECUTESQL', 'SP_HELPTEXT', 'SP_RENAME',
    'SP_MSFOREACHTABLE', 'SP_OAMETHOD', 'SP_OACREATE', 'SP_OADESTROY',
    'SP_OAGETERRORINFO', 'SP_MSGET_OLEDBINFO', 'SP_SERVER_DIAGNOSTICS',
    'PRIMARY', 'KEY', 'FOREIGN', 'REFERENCES', 'CASCADE', 'INDEX', 'UNIQUE',
    'CONSTRAINT', 'CHECK', 'DEFAULT', 'IDENTITY', 'WITH', 'NOCHECK', 'OPTION',
    'MAXRECURSION', 'RECOMPILE', 'FAST', 'ROWS',
    'DECLARE', 'CREATE', 'ALTER', 'VIEW', 'FUNCTION',
    'TRIGGER', 'EVENT', 'NOTIFICATION', 'SERVICE', 'CONTRACT', 'QUEUE',
    'ENABLE', 'DISABLE', 'CHANGE', 'TRACKING', 'CAPTURE', 'CDC',
    'OPENROWSET', 'BULK', 'FORMATFILE', 'CODEPAGE', 'DATAFILETYPE',
    'ERRORFILE', 'FIRSTROW', 'LASTROW', 'MAXERRORS', 'ROWS_PER_BATCH',
    'FIELDTERMINATOR', 'ROWTERMINATOR',
    'OUTPUT', 'INPUT', 'READONLY', 'READ_WRITE',
}

NON_TABLES = RESERVED | DATA_TYPES

SQLCMD_VARS = {'DataLake': 'DataLake', 'Numero': 'Numero', 'DNA_Daily': 'DNA_Daily',
               'Analytics': 'Analytics', 'MDS': 'MDS'}

IDENT = r'[\w\$\#\@\-]+'

# Load all known table/view names from wiki for verification
def load_known_objects():
    known = set()
    for db_dir in WIKI_ROOT.iterdir():
        if not db_dir.is_dir():
            continue
        for subtype in ['tables', 'views']:
            subdir = db_dir / subtype
            if subdir.exists():
                for f in subdir.glob('*.md'):
                    known.add(f.stem.upper())
        # Also scan reference procedures for table names mentioned in their script bodies
        ref_proc_dir = REF_ROOT / db_dir.name / 'procedures'
        if ref_proc_dir.exists():
            for f in ref_proc_dir.glob('*.sql'):
                try:
                    content = f.read_text(encoding='utf-8', errors='replace')
                    # Find CREATE TABLE statements
                    for m in re.finditer(
                        r'CREATE\s+TABLE\s+(?:\[?\w+\]?\.)?\[?(\w+)\]?',
                        content, re.IGNORECASE
                    ):
                        known.add(m.group(1).upper())
                except Exception:
                    pass
    return known

KNOWN_OBJECTS = load_known_objects()


def strip_comments_and_literals(text):
    t = re.sub(r'--.*', '', text)
    t = re.sub(r'/\*.*?\*/', '', t, flags=re.DOTALL)
    t = re.sub(r"[N]?'(?:[^']+|'')*'", ' ', t)
    return t


def clean(s):
    return s.strip().strip('[]').strip('"').strip("'")


def tokenize_name(name_str):
    result = []
    buf = ''
    in_bracket = False
    for ch in name_str:
        if ch == '[':
            in_bracket = True
            buf += ch
        elif ch == ']':
            in_bracket = False
            buf += ch
        elif ch == '.' and not in_bracket:
            result.append(clean(buf))
            buf = ''
        else:
            buf += ch
    if buf:
        result.append(clean(buf))
    return [c for c in result if c]


def resolve_parts(parts):
    if not parts:
        return None, False
    parts = [clean(p) for p in parts]
    n = len(parts)

    if n == 4:
        db, schema, table = norm_db(parts[1]), parts[2], parts[3]
        return '{}.{}.{}'.format(db, schema, table), True
    elif n >= 3:
        db_u = parts[0].upper()
        if any(d.upper() == db_u for d in KNOWN_DBS) or any(d.upper() == db_u for d in EXTERNAL_DBS):
            db = norm_db(parts[0])
            return '{}.{}.{}'.format(db, parts[1], parts[2]), True
        if parts[0].startswith('$('):
            var = parts[0][2:-1]
            if var in SQLCMD_VARS:
                return '{}.{}.{}'.format(SQLCMD_VARS[var], parts[1], parts[2]), True
        return '{}.{}'.format(parts[0], parts[1]), False
    elif n == 2:
        return '{}.{}'.format(parts[0], parts[1]), False
    elif n == 1:
        return parts[0], False
    return None, False


def is_real_table(tbl):
    if not tbl or len(tbl) < 2:
        return False
    name = tbl.split('.')[-1].upper()
    if name in NON_TABLES:
        return False
    if tbl.startswith('#') or tbl.startswith('@'):
        return False
    if name.lower().startswith('xp_'):
        return False
    parts = tbl.split('.')
    if len(parts) >= 2 and parts[0].upper() in ('SYS', 'INFORMATION_SCHEMA'):
        return False
    if len(parts) >= 3 and parts[1].upper() in ('SYS', 'INFORMATION_SCHEMA'):
        return False
    # Skip short alias-like names (1-3 chars) unless they're multi-part
    if len(parts) == 1 and len(name) <= 3:
        return False
    return True


def next_token(s, pos):
    while pos < len(s) and s[pos] in ' \t\n\r':
        pos += 1
    if pos >= len(s):
        return None, pos
    if s[pos] == '[':
        end = s.find(']', pos)
        if end == -1:
            return None, pos
        return s[pos:end+1], end+1
    if s[pos] in ("'", '"'):
        quote = s[pos]
        p = pos + 1
        while p < len(s):
            if s[p] == quote:
                p += 1
                break
            p += 1
        return None, p
    m = re.match(IDENT, s[pos:])
    if m:
        return m.group(0), pos + m.end()
    return None, pos


def extract_table_from_pos(text, keyword_pos, keyword_len):
    pos = keyword_pos + keyword_len
    parts = []
    tok, pos = next_token(text, pos)
    if not tok:
        return None
    parts.append(tok)
    while pos < len(text):
        p = pos
        while p < len(text) and text[p] in ' \t\n\r':
            p += 1
        if p < len(text) and text[p] == '.':
            pos = p + 1
            tok, pos = next_token(text, pos)
            if tok:
                parts.append(tok)
            else:
                break
        else:
            break
    if not parts:
        return None
    return '.'.join(parts)


def extract_upstream(text):
    results = set()
    t = strip_comments_and_literals(text)

    # FROM / JOIN / INTO
    for m in re.finditer(r'(?<!\w)(?:FROM|JOIN|INTO)(?=\s+)', t, re.IGNORECASE):
        raw = extract_table_from_pos(t, m.start(), m.end() - m.start())
        if raw:
            parts = tokenize_name(raw)
            resolved, _ = resolve_parts(parts)
            if resolved and is_real_table(resolved):
                results.add(resolved)

    # UPDATE ... SET
    for m in re.finditer(r'(?<!\w)UPDATE\s+(?:TOP\s*\([^)]*\)\s*)?', t, re.IGNORECASE):
        raw = extract_table_from_pos(t, m.start(), m.end() - m.start())
        if raw:
            parts = tokenize_name(raw)
            resolved, _ = resolve_parts(parts)
            if resolved and is_real_table(resolved):
                results.add(resolved)

    # DELETE [FROM]
    for m in re.finditer(r'(?<!\w)DELETE\s+(?:FROM\s+)?', t, re.IGNORECASE):
        raw = extract_table_from_pos(t, m.start(), m.end() - m.start())
        if raw:
            parts = tokenize_name(raw)
            # Ensure the resolved name is not "FROM"
            if parts and parts[0].upper() == 'FROM':
                continue
            resolved, _ = resolve_parts(parts)
            if resolved and is_real_table(resolved):
                results.add(resolved)

    # MERGE
    for m in re.finditer(r'(?<!\w)MERGE\s+(?:TOP\s*\([^)]*\)\s*)?', t, re.IGNORECASE):
        raw = extract_table_from_pos(t, m.start(), m.end() - m.start())
        if raw:
            parts = tokenize_name(raw)
            resolved, _ = resolve_parts(parts)
            if resolved and is_real_table(resolved):
                results.add(resolved)

    # Double-dot: Database..Table
    for m in re.finditer(r'\[?(\w[\w$-]*)\]?\.\.\[?(\w[\w$-]*)\]?', t):
        db = clean(m.group(1))
        tbl = clean(m.group(2))
        if db.upper() not in ('INFORMATION_SCHEMA', 'SYS') and is_real_table(tbl):
            results.add('{}.dbo.{}'.format(db, tbl))

    # 3-part with known DB
    for m in re.finditer(
        r'(?<![.\w])(\[?(?:' + '|'.join(re.escape(d) for d in KNOWN_DBS + EXTERNAL_DBS) +
        r')\]?)\.\[?([\w$-]+)\]?\.\[?([\w$-]+)\]?(?![.\w])',
        t, re.IGNORECASE
    ):
        db = clean(m.group(1))
        schema = clean(m.group(2))
        tbl = clean(m.group(3))
        if is_real_table(tbl):
            results.add('{}.{}.{}'.format(db, schema, tbl))

    # 4-part with known server
    for m in re.finditer(
        r'\[?(?:' + '|'.join(re.escape(s) for s in KNOWN_SERVERS) +
        r')\]?\.\[?([\w$-]+)\]?\.\[?([\w$-]+)\]?\.\[?([\w$-]+)\]?',
        t, re.IGNORECASE
    ):
        db = clean(m.group(1))
        schema = clean(m.group(2))
        tbl = clean(m.group(3))
        if is_real_table(tbl):
            results.add('{}.{}.{}'.format(db, schema, tbl))

    # OPENQUERY
    for m in re.finditer(
        r'OPENQUERY\s*\(\s*\[?(\w+)\]?\s*,\s*\'([^\']+)\'\s*\)',
        text, re.IGNORECASE
    ):
        inner = m.group(2)
        for tname in re.findall(r'(?:FROM|JOIN)\s+(\w+(?:\.\w+)*)', inner, re.IGNORECASE):
            p = tname.split('.')
            if len(p) == 2 and is_real_table(p[1]):
                results.add('{}.dbo.{}'.format(p[0], p[1]))
            elif len(p) == 1 and is_real_table(p[0]):
                results.add(p[0])

    # Dynamic SQL: scan string literals for INSERT/SELECT/FROM/JOIN patterns
    for m in re.finditer(r"[N]?'([^']*(?:FROM|JOIN|INSERT|UPDATE|MERGE|DELETE|TRUNCATE)[^']*)'",
                         text, re.IGNORECASE):
        chunk = m.group(1)
        # Recurse with the same extraction on the string literal content
        t2 = strip_comments_and_literals(chunk)
        for kw in ['FROM', 'JOIN', 'INTO']:
            for kwm in re.finditer(r'(?<!\w)' + kw + r'(?=\s+)', t2, re.IGNORECASE):
                raw = extract_table_from_pos(t2, kwm.start(), kwm.end() - kwm.start())
                if raw:
                    parts = tokenize_name(raw)
                    resolved, _ = resolve_parts(parts)
                    if resolved and is_real_table(resolved):
                        results.add(resolved)
        # Also double-dot inside dynamic SQL
        for dd in re.finditer(r'\[?(\w[\w$-]*)\]?\.\.\[?(\w[\w$-]*)\]?', t2):
            db = clean(dd.group(1))
            tbl = clean(dd.group(2))
            if db.upper() not in ('INFORMATION_SCHEMA', 'SYS') and is_real_table(tbl):
                results.add('{}.dbo.{}'.format(db, tbl))
        # And 3-part inside dynamic SQL
        for tp in re.finditer(
            r'(?<![.\w])(\[?(?:' + '|'.join(re.escape(d) for d in KNOWN_DBS + EXTERNAL_DBS) +
            r')\]?)\.\[?([\w$-]+)\]?\.\[?([\w$-]+)\]?(?![.\w])',
            t2, re.IGNORECASE
        ):
            db = clean(tp.group(1))
            schema = clean(tp.group(2))
            tbl = clean(tp.group(3))
            if is_real_table(tbl):
                results.add('{}.{}.{}'.format(db, schema, tbl))

    return sorted(results)


def extract_downstream(text):
    downstream = []
    seen = set()
    t = strip_comments_and_literals(text)

    ops = [
        (r'INSERT\s+(?:INTO\s+)?', 'INSERT'),
        (r'SELECT\s+(?:\w+\s+)*?INTO\s+', 'INSERT'),
        (r'UPDATE\s+(?:TOP\s*\([^)]*\)\s+)?', 'UPDATE'),
        (r'DELETE\s+(?:FROM\s+)?', 'DELETE'),
        (r'MERGE\s+(?:TOP\s*\([^)]*\)\s+)?', 'MERGE'),
        (r'TRUNCATE\s+TABLE\s+', 'TRUNCATE'),
        (r'DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?', 'DROP'),
    ]

    # Build alias map: find all FROM/JOIN real_table alias patterns
    alias_map = {}
    for m in re.finditer(
        r'(?:FROM|JOIN)\s+'
        r'\[?([\w$-]+)\]?(?:\.\[?([\w$-]+)\]?)?(?:\.\[?([\w$-]+)\]?)?'
        r'(?:\s+AS\s+|\s+)(\w{1,4})\b',
        t, re.IGNORECASE
    ):
        parts = [clean(p) for p in [m.group(1), m.group(2) or '', m.group(3) or ''] if p]
        alias = clean(m.group(4))
        if len(parts) == 1 and is_real_table(parts[0]) and len(alias) <= 4:
            alias_map[alias.upper()] = parts[0]
        elif len(parts) == 2:
            alias_map[alias.upper()] = '{}.{}'.format(parts[0], parts[1])
        elif len(parts) == 3:
            alias_map[alias.upper()] = '{}.{}.{}'.format(parts[0], parts[1], parts[2])

    for pattern, op in ops:
        for m in re.finditer(pattern, t, re.IGNORECASE):
            raw = extract_table_from_pos(t, m.start(), m.end() - m.start())
            if raw:
                parts = tokenize_name(raw)
                # Check if single-part and short: might be an alias
                if len(parts) == 1:
                    p_upper = parts[0].upper()
                    if len(parts[0]) <= 4 and p_upper in alias_map:
                        resolved = alias_map[p_upper]
                    else:
                        resolved, _ = resolve_parts(parts)
                else:
                    resolved, _ = resolve_parts(parts)

                if resolved and is_real_table(resolved) and not resolved.startswith('#'):
                    key = resolved + '|' + op
                    if key not in seen:
                        seen.add(key)
                        downstream.append({'table': resolved, 'operation': op})

    return downstream


def extract_nested(text):
    nested = []
    seen = set()
    t = strip_comments_and_literals(text)

    for m in re.finditer(
        r'(?:EXEC(?:UTE)?\s+|CALL\s+)'
        r'(?:(?:\[?(\w[\w-]*)\]?\.)?\[?(\w[\w-]*)\]?\.)?'
        r'\[?(\w[\w-]*)\]?',
        t, re.IGNORECASE
    ):
        parts = [clean(p) for p in m.groups() if p and p.upper() not in NON_TABLES]
        if not parts:
            continue
        if parts[0].startswith('@'):
            continue
        proc = parts[-1]
        if proc.lower().startswith('xp_') or proc.lower() == 'sp_executesql':
            continue
        schema = parts[-2] if len(parts) >= 2 else 'dbo'
        fq = '{}.{}'.format(schema, proc)
        if fq not in seen and is_real_table(proc):
            seen.add(fq)
            nested.append(fq)
    return nested


def extract_params(sql_text):
    params = []
    m = re.search(r'CREATE\s+PROCEDURE.*?\n(.*?)(?:AS|BEGIN)', sql_text, re.IGNORECASE | re.DOTALL)
    if m:
        ps = m.group(1)
        for p in re.finditer(r'@(\w+)\s+(\w+(?:\([^)]+\))?)', ps, re.IGNORECASE):
            params.append({'name': '@' + p.group(1), 'type': p.group(2)})
    return params


def verify_tables(refs, context_name, db_name):
    """Verify that table references actually exist. Return filtered list."""
    verified = []
    for r in refs:
        tbl_name = r.split('.')[-1].upper()
        parts = r.split('.')
        n = len(parts)

        # Normalize the DB part if it's a 3+ part name
        if n >= 3:
            canonical_db = norm_db(parts[0])
            if canonical_db != parts[0]:
                r = '{}.{}'.format(canonical_db, '.'.join(parts[1:]))

        tbl_name = r.split('.')[-1].upper()
        parts = r.split('.')
        n = len(parts)

        # Check if it's a known object in any wiki
        if tbl_name in KNOWN_OBJECTS:
            verified.append(r)
        elif n >= 3:
            db_part = parts[0].upper()
            wiki_db_names = [d.upper() for d in WIKI_DB_NAMES]
            if db_part in wiki_db_names or any(d.upper() == db_part for d in KNOWN_DBS + EXTERNAL_DBS):
                # Trust cross-db references with known DB prefix
                # But only if the table name looks reasonable (not temp/alias)
                if is_real_table(parts[-1]) and len(parts[-1]) >= 3:
                    verified.append(r)
        elif n == 2:
            if tbl_name in KNOWN_OBJECTS and len(parts[0]) > 2:
                verified.append(r)
        else:
            if tbl_name in KNOWN_OBJECTS and len(tbl_name) > 3:
                verified.append(r)
    return verified


def gen_sp_wiki(name, sql_text, params, upstream, downstream, nested):
    pl = '\n'.join(
        '  - name: {}\n    type: {}'.format(p['name'], p['type']) for p in params
    ) if params else '  # None'
    ul = '\n'.join('  - ' + u for u in upstream) if upstream else '  # None'
    dl_list = []
    for d in downstream:
        dl_list.append('  - table: {}\n    operation: {}'.format(d['table'], d['operation']))
    dl = '\n'.join(dl_list) if downstream else '  # None'
    nl = '\n'.join('  - ' + n for n in nested) if nested else '  # None'

    desc_parts = []
    if downstream:
        ops = list(set(d['operation'] for d in downstream))
        ops_str = '/'.join(ops)
        tbls = ', '.join(d['table'] for d in downstream[:3])
        desc_parts.append(ops_str + ' ' + tbls)
    if upstream:
        desc_parts.append('reads from {} tables'.format(len(upstream)))
    if not desc_parts:
        desc_parts.append('data processing')
    desc = '[AI-generated] Stored procedure that ' + '; '.join(desc_parts) + '.'

    return '\n'.join([
        '---', 'type: stored_procedure', 'name: ' + name, 'schema: dbo',
        'description: ' + desc, 'parameters:', pl, 'upstream_dependencies:', ul,
        'downstream_outputs:', dl, 'nested_calls:', nl, '---', '',
        '## Definition', '', '```sql', sql_text[:5000], '```',
    ])


def get_sp_name(fstem, sql_text=None):
    """Extract clean SP name. First try from CREATE PROCEDURE, fallback to filename stripping."""
    # Try to extract actual proc name from SQL
    if sql_text:
        # Find the name in CREATE PROCEDURE [schema].[name] or CREATE PROCEDURE [schema].name
        m = re.search(
            r'CREATE\s+PROCEDURE\s+(?:\[?\w+\]?\.)?\[?(\w[\w-]*)\]?',
            sql_text, re.IGNORECASE
        )
        if m:
            return m.group(1)

    name = fstem
    # Fallback: strip filename prefixes preserving usp_ etc.
    for prefix in ['dbo_z_USP_', 'dbo_z_usp_', 'dbo_']:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    for prefix in ['Model_', 'Control_', 'Datamart_']:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return name


def build_graph_from_wikis():
    """Read all wiki SP/view pages and build a unified graph."""
    nodes = {}
    edges = []
    node_id_set = set()

    db_dirs = sorted([d for d in WIKI_ROOT.iterdir() if d.is_dir()])

    for db_dir in db_dirs:
        db_name = db_dir.name

        # Collect tables
        tables_dir = db_dir / 'tables'
        if tables_dir.exists():
            for f in tables_dir.glob('*.md'):
                obj_name = f.stem
                node_id = '{}.{}'.format(db_name, obj_name)
                if node_id not in node_id_set:
                    node_id_set.add(node_id)
                    nodes[node_id] = {
                        'id': node_id, 'type': 'table',
                        'database': db_name, 'schema': 'dbo', 'name': obj_name
                    }

        # Collect views
        views_dir = db_dir / 'views'
        if views_dir.exists():
            for f in views_dir.glob('*.md'):
                obj_name = f.stem
                node_id = '{}.{}'.format(db_name, obj_name)
                if node_id not in node_id_set:
                    node_id_set.add(node_id)
                    nodes[node_id] = {
                        'id': node_id, 'type': 'view',
                        'database': db_name, 'schema': 'dbo', 'name': obj_name
                    }

        # Collect stored procedures and their edges
        sp_dir = db_dir / 'stored-procedures'
        if sp_dir.exists():
            for f in sp_dir.glob('*.md'):
                content = f.read_text(encoding='utf-8', errors='replace')
                # Parse YAML frontmatter
                m = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
                if not m:
                    continue
                yaml_block = m.group(1)
                sp_name = f.stem
                sp_node_id = '{}.{}'.format(db_name, sp_name)

                # Ensure SP node exists
                if sp_node_id not in node_id_set:
                    node_id_set.add(sp_node_id)
                    nodes[sp_node_id] = {
                        'id': sp_node_id, 'type': 'stored_procedure',
                        'database': db_name, 'schema': 'dbo', 'name': sp_name
                    }

                # Parse upstream_dependencies
                up_m = re.search(r'upstream_dependencies:\n(.*?)(?=\n\w)', yaml_block, re.DOTALL)
                if up_m:
                    for line in up_m.group(1).split('\n'):
                        line = line.strip()
                        if line.startswith('- '):
                            dep = line[2:].strip()
                            if dep and dep != '# None':
                                dep_node = resolve_dep_node(dep, db_name)
                                if dep_node:
                                    if dep_node not in node_id_set:
                                        node_id_set.add(dep_node)
                                        dep_type = 'table'
                                        dep_name = dep_node.split('.')[-1]
                                        dep_db = dep_node.split('.')[0]
                                        nodes[dep_node] = {
                                            'id': dep_node, 'type': dep_type,
                                            'database': dep_db, 'schema': 'dbo', 'name': dep_name
                                        }
                                    edges.append({
                                        'source': dep_node,
                                        'target': sp_node_id,
                                        'label': 'upstream',
                                        'via': sp_name,
                                        'operation': 'read'
                                    })

                # Parse downstream_outputs
                down_m = re.search(r'downstream_outputs:\n(.*?)(?=\n\w)', yaml_block, re.DOTALL)
                if down_m:
                    current_table = None
                    current_op = None
                    for line in down_m.group(1).split('\n'):
                        stripped = line.strip()
                        if stripped.startswith('- table: '):
                            current_table = stripped[9:].strip()
                        elif stripped.startswith('operation: '):
                            current_op = stripped[11:].strip()
                            if current_table and current_table != '# None':
                                tgt_node = resolve_dep_node(current_table, db_name)
                                if tgt_node:
                                    if tgt_node not in node_id_set:
                                        node_id_set.add(tgt_node)
                                        tgt_type = 'table'
                                        tgt_name = tgt_node.split('.')[-1]
                                        tgt_db = tgt_node.split('.')[0]
                                        nodes[tgt_node] = {
                                            'id': tgt_node, 'type': tgt_type,
                                            'database': tgt_db, 'schema': 'dbo', 'name': tgt_name
                                        }
                                    edges.append({
                                        'source': sp_node_id,
                                        'target': tgt_node,
                                        'label': 'output',
                                        'via': sp_name,
                                        'operation': current_op
                                    })

                # Parse nested_calls
                nest_m = re.search(r'nested_calls:\n(.*?)(?=\n\w)', yaml_block, re.DOTALL)
                if nest_m:
                    for line in nest_m.group(1).split('\n'):
                        line = line.strip()
                        if line.startswith('- '):
                            nest_dep = line[2:].strip()
                            if nest_dep and nest_dep != '# None':
                                nest_node = resolve_dep_node(nest_dep, db_name)
                                if nest_node:
                                    if nest_node not in node_id_set:
                                        node_id_set.add(nest_node)
                                        nodes[nest_node] = {
                                            'id': nest_node, 'type': 'stored_procedure',
                                            'database': nest_node.split('.')[0],
                                            'schema': 'dbo', 'name': nest_node.split('.')[-1]
                                        }
                                    edges.append({
                                        'source': sp_node_id,
                                        'target': nest_node,
                                        'label': 'calls',
                                        'via': sp_name,
                                        'operation': 'call'
                                    })

    # Filter: only keep nodes from wikis that exist (remove external DB artifacts)
    valid_dbs = set(d.name for d in db_dirs)
    filtered_nodes = {nid: n for nid, n in nodes.items() if n['database'] in valid_dbs}
    filtered_edges = [e for e in edges if e['source'] in filtered_nodes and e['target'] in filtered_nodes]

    # Rebuild node_id_set from filtered nodes
    filtered_node_ids = set(filtered_nodes.keys())

    graph = {
        'generated': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'databases': sorted(valid_dbs),
        'nodes': list(filtered_nodes.values()),
        'edges': filtered_edges,
    }
    return graph


# Canonical DB name mapping (case-insensitive)
WIKI_DB_NAMES = [d.name for d in WIKI_ROOT.iterdir() if d.is_dir()]
DB_CANONICAL = {}
for name in WIKI_DB_NAMES:
    DB_CANONICAL[name.upper()] = name
# Also add known DBs
for name in KNOWN_DBS:
    DB_CANONICAL[name.upper()] = name
# Override wiki names take priority
for name in WIKI_DB_NAMES:
    DB_CANONICAL[name.upper()] = name


def norm_db(db_name):
    """Normalize a database name to its canonical form."""
    u = db_name.upper()
    if u in DB_CANONICAL:
        return DB_CANONICAL[u]
    return db_name


def normalize_ref(ref, default_db):
    """Normalize table/view ref to canonical 3-part format: DB.Schema.Table.
    1-part  → default_db.dbo.name
    2-part  → default_db.schema.name
    3-part  → leave as-is (already normalized)
    4-part  → leave as-is
    """
    parts = ref.split('.')
    n = len(parts)
    if n == 1:
        return '{}.dbo.{}'.format(default_db, parts[0])
    elif n == 2:
        return '{}.{}.{}'.format(default_db, parts[0], parts[1])
    return ref


def resolve_dep_node(dep, default_db):
    """Resolve a dependency reference to a node ID with DB name normalization."""
    parts = dep.split('.')
    if len(parts) == 3:
        db = norm_db(parts[0])
        return '{}.{}.{}'.format(db, parts[1], parts[2])
    elif len(parts) == 2:
        return '{}.{}.{}'.format(default_db, parts[0], parts[1])
    elif len(parts) == 1:
        return '{}.dbo.{}'.format(default_db, parts[0])
    return dep


def main():
    print('=== Re-analyzing all stored procedures ===')
    print('Known objects: {}'.format(len(KNOWN_OBJECTS)))

    db_map = {
        'DNA_Daily': REF_ROOT / 'DNA_Daily' / 'procedures',
        'Numero': REF_ROOT / 'Numero' / 'procedures',
        'Datalake': REF_ROOT / 'Datalake' / 'procedures',
        'Analytics': REF_ROOT / 'Analytics' / 'procedures',
    }

    total_written = 0
    total_up = 0
    total_down = 0
    total_nest = 0

    for db_name, proc_dir in db_map.items():
        if not proc_dir.exists():
            print('\nSKIP {}: no dir'.format(db_name))
            continue
        sp_files = sorted(proc_dir.glob('*.sql'))
        if not sp_files:
            continue

        print('\n=== {} ({} files) ==='.format(db_name, len(sp_files)))
        written = 0
        no_wiki = 0
        for f in sp_files:
            try:
                sql = f.read_text(encoding='utf-8', errors='replace')
                name = get_sp_name(f.stem, sql)

                params = extract_params(sql)
                upstream_raw = extract_upstream(sql)
                downstream_raw = extract_downstream(sql)
                nested = extract_nested(sql)

                # Verify tables exist
                upstream = verify_tables(upstream_raw, name, db_name)
                # Normalize all refs to 3-part: DB.Schema.Table
                upstream = [normalize_ref(u, db_name) for u in upstream]
                downstream = []
                for d in downstream_raw:
                    verified = verify_tables([d['table']], name, db_name)
                    if verified:
                        d['table'] = normalize_ref(verified[0], db_name)
                        downstream.append(d)

                # Find wiki page
                wiki_sp_dir = WIKI_ROOT / db_name / 'stored-procedures'
                wiki_file = wiki_sp_dir / (name + '.md')
                if not wiki_file.exists():
                    matches = [c for c in wiki_sp_dir.glob('*.md')
                               if c.stem.upper().replace('_', '') == name.upper().replace('_', '')]
                    if matches:
                        wiki_file = matches[0]
                    else:
                        no_wiki += 1
                        continue

                page = gen_sp_wiki(name, sql, params, upstream, downstream, nested)
                wiki_file.write_text(page, encoding='utf-8')
                written += 1
                total_written += 1
                if upstream:
                    total_up += 1
                if downstream:
                    total_down += 1
                if nested:
                    total_nest += 1
                print('  {}: {} up, {} down, {} nested'.format(
                    name, len(upstream), len(downstream), len(nested)))
                # Show verification stats
                if len(upstream_raw) != len(upstream):
                    print('    filtered {} upstream refs'.format(len(upstream_raw) - len(upstream)))
            except Exception as e:
                print('  ERR {}: {}'.format(f.name, e))

        print('  {} written, {} no wiki page'.format(written, no_wiki))

    print('\n=== SUMMARY ===')
    print('Wiki pages updated: {}'.format(total_written))
    print('  With upstream: {}'.format(total_up))
    print('  With downstream: {}'.format(total_down))
    print('  With nested calls: {}'.format(total_nest))

    # Second pass: normalize all remaining wiki pages (ones not regenerated)
    print('\n=== Normalizing all existing wiki pages ===')
    normalized_count = 0
    unchanged_count = 0
    for db_dir in WIKI_ROOT.iterdir():
        if not db_dir.is_dir():
            continue
        sp_dir = db_dir / 'stored-procedures'
        if not sp_dir.exists():
            continue
        for f in sorted(sp_dir.glob('*.md')):
            content = f.read_text(encoding='utf-8', errors='replace')
            m = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
            if not m:
                continue
            yaml_block = m.group(1)
            db_name = db_dir.name
            changed = False

            def normalize_line(ref_line):
                ref = ref_line[2:].strip()
                if ref == '# None':
                    return ref_line
                normalized = normalize_ref(ref, db_name)
                if normalized != ref:
                    return '- ' + normalized
                return ref_line

            # Normalize upstream_dependencies
            up_m = re.search(r'upstream_dependencies:\n(.*?)(?=\n\w)', yaml_block, re.DOTALL)
            if up_m:
                section = up_m.group(1)
                new_lines = []
                for line in section.split('\n'):
                    s = line.strip()
                    if s.startswith('- '):
                        nl = normalize_line(s)
                        if nl != s:
                            changed = True
                        new_lines.append('  ' + nl if line.startswith('  ') else nl)
                    else:
                        new_lines.append(line)
                new_section = '\n'.join(new_lines)
                if new_section != section:
                    old_block = 'upstream_dependencies:\n' + section
                    new_block = 'upstream_dependencies:\n' + new_section
                    yaml_block = yaml_block.replace(old_block, new_block)

            # Normalize downstream_outputs
            down_m = re.search(r'downstream_outputs:\n(.*?)(?=\n\w)', yaml_block, re.DOTALL)
            if down_m:
                section = down_m.group(1)
                new_lines = []
                current_table = None
                for line in section.split('\n'):
                    s = line.strip()
                    if s.startswith('- table: '):
                        current_table = s[9:].strip()
                        if current_table != '# None':
                            normalized = normalize_ref(current_table, db_name)
                            if normalized != current_table:
                                changed = True
                                new_lines.append('  - table: ' + normalized)
                                current_table = normalized
                                continue
                    new_lines.append(line)
                new_section = '\n'.join(new_lines)
                if new_section != section:
                    old_block = 'downstream_outputs:\n' + section
                    new_block = 'downstream_outputs:\n' + new_section
                    yaml_block = yaml_block.replace(old_block, new_block)

            if changed:
                new_content = content.replace(m.group(0), yaml_block)
                f.write_text(new_content, encoding='utf-8')
                normalized_count += 1
                print('  {}: normalized'.format(f.stem))
            else:
                unchanged_count += 1

    print('Normalized: {}, already clean: {}'.format(normalized_count, unchanged_count))

    # Third pass: normalize view source_tables to 3-part
    print('\n=== Normalizing view source_tables ===')
    view_normalized = 0
    view_unchanged = 0
    for db_dir in WIKI_ROOT.iterdir():
        if not db_dir.is_dir():
            continue
        view_dir = db_dir / 'views'
        if not view_dir.exists():
            continue
        for f in sorted(view_dir.glob('*.md')):
            content = f.read_text(encoding='utf-8', errors='replace')
            db_name = db_dir.name
            changed = False

            # Try with --- frontmatter delimiters first, then without
            yaml_block = None
            m = re.search(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
            if m:
                yaml_block = m.group(1)
            else:
                # No --- delimiters; try to find source_tables in the raw content
                m2 = re.search(r'^(type:\s*\w+.*?)(?=\n##|\n---)', content, re.DOTALL)
                if m2:
                    yaml_block = m2.group(1)

            if not yaml_block:
                continue

            # Inline JSON array format: source_tables: ["a.b.c", "d.e.f"]
            json_m = re.search(r'(source_tables:\s*)\[(.*?)\]', yaml_block, re.DOTALL)
            if json_m:
                inner = json_m.group(2)
                refs = re.findall(r'"([^"]+)"', inner)
                new_inner = inner
                for ref in refs:
                    normalized = normalize_ref(ref, db_name)
                    if normalized != ref:
                        changed = True
                        new_inner = new_inner.replace('"' + ref + '"', '"' + normalized + '"', 1)
                if changed:
                    old = json_m.group(0)
                    new_str = json_m.group(1) + '[' + new_inner + ']'
                    yaml_block = yaml_block.replace(old, new_str)

            # YAML list format: source_tables:\n  - a.b.c\n  - d.e.f
            list_m = re.search(r'source_tables:\n(.*?)(?=\n\w|\n##|\Z)', yaml_block, re.DOTALL)
            if list_m and not json_m:
                section = list_m.group(1)
                new_lines = []
                for line in section.split('\n'):
                    s = line.strip()
                    if s.startswith('- '):
                        ref = s[2:].strip()
                        if ref:
                            normalized = normalize_ref(ref, db_name)
                            if normalized != ref:
                                changed = True
                                new_lines.append(line.replace(ref, normalized, 1))
                                continue
                    new_lines.append(line)
                new_section = '\n'.join(new_lines)
                if new_section != section:
                    old_block = 'source_tables:\n' + section
                    new_block = 'source_tables:\n' + new_section
                    yaml_block = yaml_block.replace(old_block, new_block)

            if changed:
                if m:
                    new_content = content[:m.start(1)] + yaml_block + content[m.end(1):]
                elif m2:
                    new_content = content[:m2.start(1)] + yaml_block + content[m2.end(1):]
                f.write_text(new_content, encoding='utf-8')
                view_normalized += 1
                print('  {}: normalized'.format(f.stem))
            else:
                view_unchanged += 1

    print('Views normalized: {}, already clean: {}'.format(view_normalized, view_unchanged))

    # Build graph
    print('\n=== Building graph.json ===')
    graph = build_graph_from_wikis()
    graph_file = BASE / 'lineage' / 'graph.json'
    graph_file.parent.mkdir(parents=True, exist_ok=True)
    with open(graph_file, 'w', encoding='utf-8') as gf:
        json.dump(graph, gf, indent=2)
    print('Graph: {} nodes, {} edges'.format(len(graph['nodes']), len(graph['edges'])))
    print('Databases: {}'.format(graph['databases']))
    print('[OK] graph.json written to {}'.format(graph_file))


if __name__ == '__main__':
    main()
