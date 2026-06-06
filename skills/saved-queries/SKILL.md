---
name: saved-queries
description: Store, list, and reuse frequently used SQL queries. Use when user says "save this query", "store query", "run my saved query", or describes a query pattern matching a stored description.
---

# Saved Queries

Manage a persistent library of reusable SQL queries stored in `saved-queries.md`.

## Storage File

All queries are stored in: `.agents/skills/saved-queries/saved-queries.md`

## Operations

### 1. Save a Query

When the user says something like "save this query", "store this for later", or provides a SQL query with a description:

1. Read the existing `saved-queries.md` to check for duplicates (same description or same SQL).
2. Append the new entry to `saved-queries.md` in this format:

```markdown
### Q[N]: [Short Description]
**Description:** [Detailed description of what this query does]
**SQL:**
```sql
[The SQL query]
```
```

3. Confirm to the user that the query was saved with its Q[N] number.

### 2. List Saved Queries

When the user asks "list my queries", "show saved queries", etc.:

1. Read `saved-queries.md`.
2. Display a numbered summary of all saved queries (Q[N] + Description only).

### 3. Run a Saved Query

When the user's request describes a task whose description **fuzzily matches** a stored query's description:

1. Read `saved-queries.md`.
2. Find the best matching entry by comparing the user's request against each entry's **Description** field.
3. Before executing, present the match to the user: "I'll run saved query Q[N]: [Description]" and show the SQL.
4. Execute the SQL via `run_sql_command`.
5. Return the results.

### 4. Delete a Query

When the user says "delete query Q[N]" or "remove query":

1. Read `saved-queries.md`.
2. Remove the matching entry.
3. Renumber remaining queries (Q1, Q2, ...).
4. Confirm removal.

## Matching Logic

- When the user asks to run a query, compare their natural language request against each entry's **Description** field.
- Use semantic similarity: if the user says "find customers by name" and a saved query has description "Search customers by their last name", consider it a match.
- If multiple matches are found, ask the user which one to run.
- If no good match is found, tell the user no matching query is saved and offer to save the current one.
