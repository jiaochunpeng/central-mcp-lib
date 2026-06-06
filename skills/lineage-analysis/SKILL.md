---
name: lineage-analysis
description: Systematic SQL lineage analysis tracing upstream inputs and downstream outputs for Views and Stored Procedures across a database environment
---

# SQL Lineage Analysis

A systematic methodology for tracing data lineage including dependencies and input/output for SQL Views and Stored Procedures across an entire environment or specific objects.

## 1. Scope Assessment & Object Discovery

Before starting the analysis, identify the target objects.

- **Single Object**: Analyze the specific object directly.
- **All Objects**: If no specific object is provided, retrieve a list of all Views and Stored Procedures from the system catalog (e.g., `information_schema` or `sys.objects`).
- **Performance Warning**: If the total count of objects exceeds **100**, the analysis may be time-consuming.
  - **Recommendation**: Group the analysis by **Schema** (e.g., `Sales`, `HR`, `Inventory`) to manage complexity and ensure accuracy.

## 2. Extract and Review Source Scripts

Obtain the source code for each target object.

- **System Functions**: Use `sp_helptext`, `sys.sql_modules`, or `GET_DDL()`.
- **Action**: Loop through the discovery list to extract scripts for batch processing.

## 3. Identify Upstream Dependencies (Inputs)

Analyze the `FROM`, `JOIN`, and `APPLY` clauses.

- **Permanent Tables & Views**: Primary upstream dependencies. Only capture real table/view names, not aliases or CTE names.
- **Global Temporary Tables**: (e.g., `##TempTable`) **Must be included** as they represent external state dependencies.
- **Local Temp Tables/CTEs**: **Ignore** (e.g., `#TempTable` or `WITH...`).
- **Recursive Dependencies**: If a script calls another View or Function, that object is an upstream dependency.
- **Aliases**: Do not capture alias names as tables. Match `FROM real_table alias` patterns — the alias is the name after the table, not the table itself.

## 4. Trace Downstream Impacts (Outputs & Side Effects)

Focus on data modification and procedural calls.

- **DML Operations**: `INSERT INTO`, `UPDATE`, `DELETE`, and `MERGE`. The target tables are categorized as **Outputs**.
- **Alias Resolution**: For `UPDATE tgt ... FROM real_table tgt`, resolve `tgt` to `real_table` by looking at the FROM clause alias mapping. Do not report short (1-3 char) names unless they resolve to a real table.
- **Temp Tables**: Skip reporting on local temp tables (`#temp`) as downstream outputs — they're intermediate processing steps.
- **Deduplication**: Merge duplicate table+operation entries.
- **Nested Executions**: `EXEC` or `CALL` statements. The invoked Stored Procedure is a downstream dependency.

## 5. Advanced Enhancements

- **Dynamic SQL**: Scan for `EXEC(@sql)`, `sp_executesql`, and string literals containing SQL keywords (FROM/JOIN/INSERT/UPDATE/MERGE/DELETE/TRUNCATE). Extract table references from within those literals.
- **Cross-Server Links**: Identify four-part names (`LinkedServer.DB.Schema.Table`). Strip the server part, resolve to `DB.Schema.Table`.
- **Cross-DB 3-Part Names**: Identify `DB.Schema.Table` patterns where DB is in the known database list (`DNA_Daily`, `Numero`, `DataLake`, `Analytics`, `Finance`, etc.).
- **Double-Dot 2-Part Names**: Identify `DB..Table` patterns. Resolve to `DB.dbo.Table` (assumes dbo schema).
- **OPENQUERY Parsing**: For `OPENQUERY([Server], 'SELECT ... FROM Schema.Table')`, extract table names from the inner Oracle SQL.
- **String Literal Scanning**: Scan N'...' and '...' string literals in the script body for embedded SQL containing table references. This catches dynamic SQL patterns like `SET @sql = 'INSERT INTO Target SELECT * FROM Source'`.
- **Alias Resolution**: Build an alias map from all `FROM real_table alias` and `JOIN real_table alias` patterns. For downstream `UPDATE tgt SET ... FROM real_table tgt`, resolve `tgt` to the real table. Short names (1-4 chars) are checked against this map before being reported as table names.
- **Conditional Lineage**: Note if dependencies only exist under specific `IF/ELSE` conditions.
- **Bracket Handling**: Strip `[...]` brackets from captured names. Clean up multi-part names to remove redundant segments.
- **Keyword/DataType Filtering**: Filter out SQL keywords (`FROM`, `WHERE`, `SET`, etc.), data types (`NVARCHAR`, `INT`, `DATE`, etc.), and system objects (`INFORMATION_SCHEMA`, `sys.*`) from table name results.
- **Table Name Verification**: Cross-reference extracted table names against known tables/views in the wiki and CREATE TABLE statements in reference scripts. Filter out unverifiable references.
- **3-Part Name Normalization**: All table/view refs in wiki pages are normalized to canonical `DB.Schema.Table` format. 1-part names (e.g. `ACCOUNT`) become `{DB}.dbo.{name}`; 2-part names (e.g. `Schema.Table`) become `{DB}.{Schema}.{Table}`; 3-part and 4-part names are left as-is.

## Output Format

### Lineage Summary Template (Multi-Object)

| Object Name | Category | Item Type | Dependency Name | Direction |
| :--- | :--- | :--- | :--- | :--- |
| `usp_CalculateRisk` | **Upstream** | View | `Ref_MarketData` | Input |
| `usp_CalculateRisk` | **Upstream** | Global Temp | `##SessionWeights` | Input |
| `usp_CalculateRisk` | **Downstream** | Table | `Fact_RiskScores` | Output (Update) |
| `vw_SalesSummary` | **Upstream** | Table | `Dim_Products` | Input |
| `vw_SalesSummary` | **Nested** | Stored Proc | `usp_LogAccess` | Dependency |

## Batch Processing Guidelines

1. **Count Objects**: Run `SELECT count(*) FROM sys.objects WHERE type IN ('P', 'V')`.
2. **Threshold Check**: If > 100, prompt: *"Total objects exceed 100. Analysis may be slow. Consider filtering by Schema."*
3. **Schema Grouping**: `SELECT name FROM sys.objects WHERE schema_id = SCHEMA_ID('YourSchema')`
