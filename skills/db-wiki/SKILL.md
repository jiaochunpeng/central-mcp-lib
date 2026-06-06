---
name: db-wiki
description: Build and maintain a persistent wiki of database metadata (tables, columns, views, stored procedures) sourced from SQL scripts and data dictionary PDFs, with two-layer design — per-database index markdown and detail pages in markdown or JSON
---

# DB Wiki — Database Metadata Knowledge Base

Build and maintain a structured, persistent wiki of database metadata. The wiki compounds knowledge over time — you ingest source files (SQL DDL scripts, data dictionary PDFs) and the LLM extracts, organizes, and cross-references the metadata into a searchable knowledge base.

## Architecture — Two-Layer Design

### Layer 1 — Database Index (Markdown)

One index file per database listing **all objects** with their descriptions. Serves as the entry point and table of contents.

```
wiki/
  DNA_daily/
    index.md
    log.md
  Analytics/
    index.md
    log.md
```

### Layer 2 — Detail Pages (Markdown or JSON)

Each object gets its own detail file organized by type:

```
wiki/
  DNA_daily/
    index.md
    tables/
      ACCOUNT.md        (or ACCOUNT.json)
      BASE_MEMBER.md
      ...
    views/
      VW_CYDER_LOC_OD_MEMBER.md
      ...
    stored-procedures/
      usp_CalculateRisk.md
      ...
```

Both formats are supported — use markdown for human readability, JSON for programmatic consumption. Prefer markdown with YAML frontmatter by default.

## Object Attributes

### Table

```yaml
---
type: table
name: ACCOUNT
schema: dbo
description: Core account table storing customer account details including balances, loan terms, and product classifications.
columns: 95
pk: []
fk:
  - column: BRANCHNBR
    references: BRANCH(BRANCHNBR)
indexes:
  - IX_ACCOUNT_BRANCHNBR
  - IX_ACCOUNT_PRODUCTSTATUS
pii_columns:        # populated by pii-detector skill
  - column: Email
    pii_type: email
    risk_level: Medium
    probability: 1.0
---
```

### Column

```yaml
---
type: column
name: ACCTNBR
table: ACCOUNT
schema: dbo
data_type: numeric
max_length: null
nullable: false
default_value: null
is_pii: false       # set to true by pii-detector skill
description: Unique account number identifying the account.
---
```

### View

View dependencies can be traced via the **lineage-analysis** skill (upstream: tables/views in FROM/JOIN; downstream: procedures that SELECT from the view).

```yaml
---
type: view
name: VW_CYDER_LOC_OD_MEMBER
schema: dbo
description: Consolidates member details with their Line of Credit and Overdraft product balances.
source_tables:
  - Analytics.Cyder.BASE_MEMBER
  - Numero.DW.LOC
upstream_dependencies:     # traced by lineage-analysis skill
  - Analytics.Cyder.BASE_MEMBER
  - Numero.DW.LOC
---
```

### Stored Procedure

Uses the **lineage-analysis** skill to trace three disjoint categories — no `dependencies` field needed:
- **Upstream** — tables/views read via FROM/JOIN (data inputs). Include global temp tables (`##GlobalTemp`) as they carry external state. Skip local temp tables (`#TempTable`) and CTEs/subquery aliases.
- **Downstream** — tables written to via INSERT/UPDATE/DELETE/MERGE (data outputs). Resolve aliases by matching `FROM real_table alias` to find the actual table name. Skip local temp tables (`#TempTable` — single `#`) but include global temp tables (`##GlobalTemp` — double `##`) as they represent external state. Skip short alias names (1-3 chars without a real table resolution).
- **Nested** — other stored procedures invoked via EXEC/CALL (neither input nor output, but a sibling call).

### Lineage Parsing Engine

The lineage parser supports the following SQL name formats when extracting upstream/downstream table references:

| Format | Example | Resolution |
|--------|---------|------------|
| **4-part** (Server) | `[admin-dwprod].[DNA_Daily].[dbo].[ACCOUNT]` | Strips server → `DNA_Daily.dbo.ACCOUNT` |
| **3-part** (Cross-DB) | `Numero.DW.Loan` or `[DNA_Daily].[dbo].[ACCOUNT]` | Preserved as `DB.Schema.Table` |
| **2-part** (Schema) | `CYDER.BASE_ACCOUNT` or `dbo.ACCOUNT` | Normalized to `DB.Schema.Table` (prepends default DB) |
| **1-part** (Simple) | `ACCOUNT` | Normalized to `DB.dbo.ACCOUNT` (prepends default DB + dbo) |
| **Double-dot** | `Finance..tbl_PRO_ALM` | Resolved to `Finance.dbo.tbl_PRO_ALM` |
| **OPENQUERY** | `OPENQUERY([DNA], 'SELECT ... FROM Schema.Table')` | Extracts tables from inner SQL |
| **Dynamic SQL** | `SET @sql = 'INSERT INTO ' + @tbl + ' SELECT ...'` | Scans string literals containing FROM/JOIN/INSERT/UPDATE |
| **sp_executesql** | `EXEC sp_executesql @SQL, N'...', @params` | Analyzes SQL statement strings |

**Alias resolution**: For downstream operations (UPDATE/DELETE), the parser builds an alias map from all `FROM real_table alias` patterns. Short names (1-4 chars) are checked against this map. If an alias matches, the real table name is substituted.

**Verification**: Extracted table names are verified against the existing wiki's known tables/views and the reference scripts' CREATE TABLE statements. Unverifiable references are filtered out.

```yaml
---
type: stored_procedure
name: usp_CalculateRisk
schema: dbo
description: Calculates risk ratings for all active accounts based on balance, delinquency, and product type.
parameters:
  - name: @AsOfDate
    type: date
    direction: input
  - name: @RiskCategory
    type: varchar(50)
    direction: output
upstream_dependencies:
  - DNA_Daily.dbo.ACCOUNT
  - DNA_Daily.dbo.ACCTRISKRATINGHIST
downstream_outputs:
  - table: DNA_Daily.dbo.ACCTRISKRATINGHIST
    operation: INSERT/UPDATE
nested_calls:
  - dbo.usp_GetDelinquency
---
```

## Source Files

Two types of source files go into the `raw/` directory:

```
raw/
  DNA_daily/
    ddl_scripts.sql              -- DDL exports (CREATE TABLE, CREATE VIEW, CREATE PROCEDURE)
    data_dictionary.pdf           -- PDF data dictionary with table/column descriptions
  Analytics/
    schema_export.sql
    data_dictionary.pdf
```

- **SQL scripts** — DDL statements (`CREATE TABLE`, `CREATE VIEW`, `CREATE PROCEDURE`) generated from the database. These provide structure, types, constraints, indexes, and script bodies.
- **PDF data dictionaries** — Business descriptions for tables, columns, and objects. When a description is missing from the PDF, the LLM generates it by analyzing the script (e.g. inferring "stores customer account balances" from column names like `NOTEBAL`, `ACCTNBR`, `BRANCHNBR`).

## Prioritization Rule — Wiki First

When the user asks about **metadata** (table structure, columns, data types, descriptions), **lineage** (upstream/downstream dependencies, data flow), or **PII** (sensitive columns, risk levels):

1. **FIRST consult the wiki** — search the index, read relevant detail pages, synthesize the answer. Do NOT query the live database directly unless the wiki is missing information.
2. **If the wiki is incomplete or unsatisfactory** — inform the user what's missing and offer options:
   - Run a live query against the database
   - Run **pii-detector** on specific tables
   - Run **lineage-analysis** on specific objects
   - Ingest a new source file into the wiki
3. **Never silently fall back to the database** — always tell the user when you're going live vs. answering from the wiki.

## Operations

### Ingest — Process a new source

1. Place the source file in `raw/[DatabaseName]/`.
2. Tell the LLM: "ingest [filename] into [DatabaseName] wiki".
3. The LLM reads the file, extracts metadata, cross-references with existing wiki pages, updates the index, and creates/updates detail pages.
4. For PDFs: read the PDF, extract table/column descriptions, merge into existing wiki pages (adding missing descriptions, flagging contradictions).
5. For SQL scripts: parse DDL statements, extract table structures, view definitions, procedure signatures and dependencies.
6. **Run lineage-analysis** on each stored procedure (and view if scripts are available) to trace upstream inputs and downstream outputs. Embed the results into the procedure/view detail pages under `upstream_dependencies` and `downstream_outputs`.
7. **Run pii-detector** on each table to identify PII columns. Use `get_sample_with_header` or `run_sql_command` to fetch sample data, then apply column semantics and pattern matching. Update `pii_columns` in the table frontmatter and set `is_pii: true` on affected column detail pages.
8. Append an entry to `log.md`.

### Query — Ask about the database

Examples: "what columns does ACCOUNT have?", "show me views that depend on BASE_MEMBER", "which tables have PII?", "what does usp_CalculateRisk do?"

The LLM searches the wiki index, reads relevant detail pages, and synthesizes an answer with links back to the wiki.

### Lint — Health check

Periodically ask: "lint the [DatabaseName] wiki". The LLM checks for:
- Objects in SQL scripts that don't have a detail page yet
- Descriptions that were AI-generated (flag with `[AI-generated]` prefix) vs. from source
- Missing cross-references (e.g. a table referenced by a view but not linked)
- Stale pages where the source script has changed but the wiki hasn't been updated
- Orphan detail pages with no index entry
- Tables missing `pii_columns` — flag for PII detection
- Stored procedures missing `upstream_dependencies`, `downstream_outputs`, or `nested_calls` — flag for lineage analysis

### Sync — Refresh from live database

If you have a live connection, you can sync metadata directly:

1. Connect to the database via `connect_to_server`.
2. Use `get_db_metadata()` and `run_sql_command` to extract live schema.
3. Compare live schema against the wiki and flag differences (missing columns, type changes, new tables).
4. **Run pii-detector** on all tables with data to update `pii_columns` and `is_pii` flags.
5. **Run lineage-analysis** on stored procedures and views to refresh dependency maps (especially useful if new objects were added).
6. Offer to update the wiki to match.

### Enrich — Add PII or lineage data to existing wiki

If the wiki was already built without PII or lineage data, run these on-demand:

- "run PII detection on all tables in [DatabaseName]" — invokes **pii-detector** for every table, updates `pii_columns` and `is_pii` fields.
- "run lineage analysis on all stored procedures in [DatabaseName]" — invokes **lineage-analysis** for every procedure, updates `upstream_dependencies`, `downstream_outputs`, and `nested_calls`.
- "run lineage analysis on [ProcedureName]" — single-object lineage trace.

## Index Format (`index.md`)

```markdown
# DNA_daily — Database Wiki

Generated: 2026-05-19 | Sources: 2 (1 DDL, 1 PDF) | Objects: 145

## Tables (89)

| Table | Schema | Columns | Description |
|-------|--------|---------|-------------|
| [ACCOUNT](tables/ACCOUNT.md) | dbo | 95 | Core account table storing customer account details |
| [BASE_MEMBER](tables/BASE_MEMBER.md) | Cyder | 10 | Member demographic and contact information |

## Views (9)

| View | Schema | Source Tables | Description |
|------|--------|---------------|-------------|
| [VW_CYDER_LOC_OD_MEMBER](views/VW_CYDER_LOC_OD_MEMBER.md) | dbo | BASE_MEMBER, ACCOUNT | Consolidates members with LOC/OD products |

## Stored Procedures (47)

| Procedure | Schema | Parameters | Description |
|-----------|--------|------------|-------------|
| [usp_CalculateRisk](stored-procedures/usp_CalculateRisk.md) | dbo | @AsOfDate | Calculates risk ratings for active accounts |
```

## Log Format (`log.md`)

```markdown
## [2026-05-19] ingest | DNA_daily DDL scripts
Added 89 tables, 9 views, 47 stored procedures. Descriptions marked [AI-generated] for all objects — data dictionary PDF pending.

## [2026-05-19] ingest | DNA_daily data dictionary PDF
Updated 45 table descriptions from PDF. 44 tables remain [AI-generated]. Flagged 3 discrepancies between PDF and DDL.
```

## AI-Description Rules

When a description is missing from the source (no PDF entry):

1. **Analyze the script body** — never use the first comment line as the description. Read the full SQL to understand the major logic.

2. **For tables**: infer business purpose from column names (e.g. `ACCTBAL` → "stores account balance history").

3. **For views**: analyze SELECT columns, FROM tables, JOINs, WHERE filters, GROUP BY aggregations, and CASE expressions. Build a description from:
   - Key business domain (member, account, loan, transaction, etc.)
   - Source tables (list up to 3)
   - Whether it aggregates
   - Number of classification rules (CASE expressions)
   - Key filter conditions

4. **For stored procedures**: first run **lineage-analysis** to understand upstream/downstream/nested flows. Then analyze the script body to determine:
   - Operation type (INSERT/UPDATE/DELETE/MERGE/TRUNCATE)
   - Business domain from referenced tables
   - Target output tables from downstream data
   - Key parameters

5. Prefix AI-generated descriptions with `[AI-generated]` so they can be distinguished from authoritative sources.

6. When a PDF is ingested later, replace `[AI-generated]` descriptions with PDF descriptions where available.

## Directory Structure Summary

```
wiki/
  [DatabaseName]/
    index.md                -- Layer 1: object index with descriptions
    log.md                  -- Append-only change log
    tables/
      [TableName].md        -- Layer 2: table detail
    views/
      [ViewName].md         -- Layer 2: view detail
    stored-procedures/
      [SPName].md           -- Layer 2: stored procedure detail
raw/
  [DatabaseName]/
    *.sql                   -- DDL export scripts
    *.pdf                   -- Data dictionary
```
