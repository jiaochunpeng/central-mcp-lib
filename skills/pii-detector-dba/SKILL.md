---
name: pii-detector-dba
description: Identify PII columns in a SQL Server database by calling the central `pii` MCP server's `classify_column` tool against table metadata and sample rows, then write results to data/pii-columns.md for use by mask_pii_table.
---

# PII Detection for SQL Server (via dba MCP server)

Detect PII columns in a target SQL Server database. Output to `data/pii-columns.md`.

Requires both the `dba` and `pii` MCP servers attached in the current project
(`/attach-mcp dba pii`).

## 1. Objective

For each user table, classify each column as PII or not by calling `pii.classify_column(name, samples)`. Write confirmed PII columns to `data/pii-columns.md`.

## 2. Workflow

1. **List tables.** Call `dba.query`:
   ```sql
   SELECT table_schema, table_name
   FROM INFORMATION_SCHEMA.TABLES
   WHERE table_type = 'BASE TABLE'
     AND table_schema NOT IN ('sys', 'INFORMATION_SCHEMA')
   ORDER BY table_schema, table_name
   ```
2. **For each table:**
   - Call `dba.query` to sample data:
     ```sql
     SELECT TOP 5 * FROM [<schema>].[<table>]
     ```
   - Pull the column list from the sample's first row keys (or via `INFORMATION_SCHEMA.COLUMNS`).
   - For each column:
     - `samples = [str(row[col]) for row in samples if row.get(col) is not None]`
     - Call `pii.classify_column(name=col, samples=samples)`.
     - If `verdict.is_pii`: append `- {schema}.{table}:{column}` to results.
3. **Write** results to `data/pii-columns.md` (sorted, deduplicated).

## 3. Output format

`data/pii-columns.md`:
```markdown
# PII Columns
- dbo.customers:email
- dbo.customers:phone
- dbo.customers:ssn
- sales.contacts:email_addr
```

Each line: `- {schema}.{table}:{column}`.

## 4. Guidance

- Skip system schemas (`sys`, `INFORMATION_SCHEMA`) and audit tables (`*_audit`, `*_log`, `*_history`).
- For empty tables (no rows), call `classify_column` with `samples=[]` — it will return `is_pii: False` and you should not flag the column.
- Use `INFORMATION_SCHEMA.COLUMNS` to filter to text-like types: `varchar`, `nvarchar`, `char`, `nchar`, `text`, `ntext`. Skip pure-numeric columns unless the name strongly suggests PII (e.g., `*ssn*`, `*credit_card*`).
- Output only the markdown file — no conversational summary.
- After detection, run `dba.mask_pii_table(source_table)` to create a masked copy of a table (new `<table>_masked` table; source is never modified).
