---
name: cross-db-lineage
description: Aggregate, visualize, and query cross-database data lineage by reading all db-wiki detail pages, building a DAG of upstream/downstream dependencies, and rendering an interactive graph
---

# Cross-Database Lineage

Aggregate lineage data **across all database wikis** into a unified directed acyclic graph (DAG). Trace how data flows from one database's tables through views and stored procedures into another database's tables.

## Prerequisites

This skill **depends on the `db-wiki` skill**. Before using cross-db-lineage:

1. Verify that wiki databases exist under `wiki/` with at least **2 databases** (otherwise there's nothing cross to trace).
2. Each database's views and stored procedures **must already have lineage data** populated (i.e., `upstream_dependencies`, `downstream_outputs`, `nested_calls` in their detail pages).
3. If they don't, run **lineage-analysis** first: `"run lineage analysis on all stored procedures in [DatabaseName]"`.

### Health Check

When asked to build/refresh lineage, first run:

```
wiki/
  [DatabaseName]/
    index.md          -- check it exists
    views/            -- verify at least some views have upstream_dependencies
    stored-procedures/-- verify at least some SPs have upstream_dependencies & downstream_outputs
```

If missing, tell the user:

> `[DatabaseName]` wiki is missing or incomplete. Please build the database wiki first using the **db-wiki** skill, then run lineage-analysis on its objects.

## Lineage Analysis Engine

The cross-db-lineage skill uses a Python-based SP parser (`reanalyze_sps.py`) that supports:

### SQL Name Formats

| Format | Example | Resolution |
|--------|---------|------------|
| **4-part** (Server) | `[admin-dwprod].[DNA_Daily].[dbo].[ACCOUNT]` | Strips server → `DNA_Daily.dbo.ACCOUNT` |
| **3-part** (Cross-DB) | `Numero.DW.Loan` or `[DNA_Daily].[dbo].[ACCOUNT]` | Preserved as `DB.Schema.Table` |
| **2-part** (Schema) | `CYDER.BASE_ACCOUNT` or `dbo.ACCOUNT` | Normalized to `DB.Schema.Table` (prepends default DB) |
| **1-part** (Simple) | `ACCOUNT` | Normalized to `DB.dbo.ACCOUNT` (prepends default DB + dbo) |
| **Double-dot** | `Finance..tbl_PRO_ALM` | Resolved to `Finance.dbo.tbl_PRO_ALM` |
| **OPENQUERY** | `OPENQUERY([DNA], 'SELECT ...')` | Extracts tables from inner SQL |
| **Dynamic SQL** | String literals with FROM/JOIN/INSERT | Scanned for embedded table refs |

### Parsing Process

1. **Strip comments and string literals** — replace `--`, `/* */`, and `'...'` with spaces
2. **Extract upstream** — FROM/JOIN/INTO/UPDATE/DELETE/MERGE keywords followed by table names (multi-part up to 4 parts)
3. **Extract downstream** — INSERT INTO/SELECT INTO/UPDATE/DELETE/MERGE/TRUNCATE TABLE/DROP TABLE targets
4. **Alias resolution** — build alias map from `FROM real alias` patterns; short names (≤4 chars) resolved against it
5. **Keyword filtering** — exclude data types, SQL keywords, system schemas from results
6. **Verification** — cross-reference extracted names against known wiki tables/views and CREATE TABLE statements in reference scripts. Unverifiable references are filtered out.
7. **3-Part Normalization** — all table/view references are normalized to `DB.Schema.Table` format. 1-part → `{DB}.dbo.{name}`; 2-part → `{DB}.{Schema}.{Table}`; 3+/4-part left as-is.

## Build Phase — Aggregate All Lineage Data

### Step 1 — Walk all wiki databases

List directories under `wiki/`. Each subdirectory = one database.

### Step 2 — Collect nodes

For each database, walk:

- `views/*.md` — read `upstream_dependencies` YAML frontmatter
- `stored-procedures/*.md` — read `upstream_dependencies`, `downstream_outputs`, `nested_calls`
- `tables/*.md` — collect table names as potential nodes (sources/sinks)

### Step 3 — Build the graph

Create a unified graph where:

- **Node** = `Database.Schema.ObjectName` (fully qualified)
- **Edge (A → B)** = "A is upstream of B" (data flows from A into B)

Rules:
- From `view.upstream_dependencies` → draw edge from each dependency → view
- From `sp.upstream_dependencies` → draw edge from each dependency → sp
- From `sp.downstream_outputs` → draw edge from sp → each output table
- From `sp.nested_calls` → draw edge from sp → called sp (labeled "calls")

### Step 4 — Detect cycles

Any cycle is a **red flag** (stale or incorrect wiki data). If found, list the cycle path and ask:

> ⚠️ Cycle detected: `A → B → C → A`. The wiki data may be stale. Do you want me to attempt to break the cycle by removing the weakest link, or refresh the affected object wikis first?

### Step 5 — Persist graph

The graph is persisted automatically by `reanalyze_sps.py` at the end of its run. It writes `lineage/graph.json`:

```json
{
  "generated": "2026-05-19T17:30:00",
  "databases": ["DNA_daily", "Analytics", "Staging"],
  "nodes": [
    {
      "id": "DNA_daily.dbo.ACCOUNT",
      "type": "table",
      "database": "DNA_daily",
      "schema": "dbo",
      "name": "ACCOUNT"
    }
  ],
  "edges": [
    {
      "source": "DNA_daily.dbo.ACCOUNT",
      "target": "DNA_daily.dbo.VW_CYDER_LOC_OD_MEMBER",
      "label": "upstream"
    },
    {
      "source": "DNA_daily.dbo.usp_CalculateRisk",
      "target": "DNA_daily.dbo.ACCTRISKRATINGHIST",
      "label": "output"
    }
  ]
}
```

## Visualization

Generate an **interactive HTML lineage graph** using Python + Pyvis (lightweight, no server needed).

### Setup (one-time)

```bash
pip install pyvis networkx
```

### Render script

Save as `.agents/skills/cross-db-lineage/render_lineage.py` and run:

```bash
python .agents/skills/cross-db-lineage/render_lineage.py
```

The script:
1. Reads `lineage/graph.json`
2. Builds a `networkx.DiGraph`
3. Renders with Pyvis into `lineage/lineage.html`
4. Automatically opens in browser

### Features of the HTML output

| Feature | Description |
|---------|-------------|
| **Drag & pan** | Move nodes freely |
| **Zoom** | Scroll to zoom in/out |
| **Node coloring** | Tables = blue, Views = green, Stored Procedures = orange |
| **Edge arrows** | Direction of data flow |
| **Hover tooltip** | Shows fully qualified name + type |
| **Physics** | Repulsion-based layout untangles complex graphs |
| **Search** | Filter by object name |
| **Export** | Save as PNG from the UI |

### Alternative: Static PNG (Graphviz)

```bash
pip install graphviz
```

Then render a static `lineage/lineage.png` suitable for embedding in documentation.

## Querying the Lineage

Once the graph is built, you can answer questions like:

| Question | Approach |
|----------|----------|
| "What tables feed into `VW_REPORT`?" | List all upstream ancestors (BFS/DFS upstream) |
| "What downstream objects are affected if I change `ACCOUNT`?" | List all downstream descendants |
| "How does data flow from `Staging` to `Reporting`?" | Path search across databases |
| "What are the root source tables?" | Nodes with zero incoming edges |
| "What are the final sink objects?" | Nodes with zero outgoing edges |
| "Show all cross-database dependencies" | Filter edges where `source.database ≠ target.database` |
| "Is there a path from `ACCOUNT` to `Fact_Revenue`?" | Shortest path between two nodes |
| "Which SPs write to `ACCTRISKRATINGHIST`?" | Reverse edge lookup |

## Refresh Workflow

When the user says something is wrong or outdated:

1. **Ask first**: "The lineage graph was last generated on `{date}`. Affected objects: `{list}`. Shall I re-run lineage-analysis on those objects and rebuild the graph?"
2. If yes:
   - Re-run **lineage-analysis** on stale views/SPs using `reanalyze_sps.py`:
     ```
     python .agents/skills/cross-db-lineage/reanalyze_sps.py
     ```
   - This script re-parses all SP SQL files, updates wiki pages, and rebuilds `lineage/graph.json`
   - Re-render visualization via `render_lineage.py`
3. If the user says db-wiki data itself is stale:
   - Recommend using **db-wiki** sync first, then come back to lineage

### Partial refresh

If only specific objects changed, you can update just those nodes without rescanning everything:

1. Read the affected object's wiki detail page
2. Update its node edges in `graph.json`
3. Re-run cycle detection
4. Re-render visualization

## Output Directory Structure

```
lineage/
  graph.json             -- Machine-readable graph (always up to date)
  lineage.html           -- Interactive Pyvis visualization
  lineage.png            -- Static Graphviz snapshot (optional)
```

## Safety & Edge Cases

| Case | Handling |
|------|----------|
| **Self-loop** (A → A) | Remove automatically, log warning |
| **Cycle** (A → B → C → A) | Report to user, ask how to proceed |
| **Dangling reference** (depends on unknown object) | Add as a ghost node (dashed outline) and flag |
| **Cross-database** (DNA_daily.dbo.X → Analytics.dbo.Y) | Highlight with different edge color |
| **Missing wiki** | Don't guess — tell user to build with db-wiki first |
| **Zero views/SPs with lineage** | Graph will be empty — tell user to run lineage-analysis first |
