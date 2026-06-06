# Central MCP Library + `/attach-mcp` — Design

**Status:** Approved (brainstorming, 2026-05-25)
**Owner:** Joseph Jiao
**Scope:** All projects under `C:\Users\jjiao\beem-ai-solutions\`

## 1. Goal

Mirror the existing skills pattern (`~/.agents/skills/` + `/skill-pick` + per-project junctions) for MCP servers. One canonical copy of each server lives in `~/.agents/mcp/<name>/`; projects activate servers they need by junctioning into `<project>/.claude/mcp/<name>` and writing a manifest entry into `<project>/.mcp.json`.

Outcome: an MCP server's code is edited in exactly one place. Every project that has attached it picks the change up immediately (next session restart). Server deps are isolated per-server via per-server `pyproject.toml`. Project-specific values (member IDs, CRM instance, DB connection strings) stay in `<project>/.mcp.json` as `${VAR}` placeholders, resolved from the user's shell / `.env`.

## 2. Non-goals

- Authoring brand-new MCP servers. The lib starts with the three that exist today.
- Remote / HTTP MCP transports. All servers are stdio, launched locally by Claude Code.
- OAuth / bearer auth on MCP servers. None of the current servers need it.
- Distribution to teammates. `~/.agents/mcp/` is local-only for now; promoting it to a git repo is a follow-up if/when needed.
- Rewriting business logic in any of the three servers being moved. Migration is a relocation + module rename, nothing else.

## 3. Framework decision

Stay on **`mcp.server.fastmcp`** — the FastMCP API bundled inside the official `mcp` SDK. This is what `core-conversational-agent/src/mcp_server.py` already uses (`from mcp.server.fastmcp import FastMCP`).

Why not the standalone `fastmcp` 2.x/3.x package:
- Composition (`mcp.mount`), OAuth, proxying, OpenAPI bridge, in-memory test client are real wins, but none of the six projects need them today.
- One dependency (`mcp`) is simpler than two (`mcp` + `fastmcp`).
- Upgrade path is roughly find-and-replace on the import line plus a small set of decorator signature deltas. Defer until a concrete need surfaces.

Why not the low-level `mcp.server.Server`:
- Pure boilerplate for the typical "expose N tools" server. Decorator DX is strictly better here.

## 4. Library layout

```
~/.agents/mcp/                                ← central library root
  beem-dna/
    SERVER.md                                 ← name, description, required_env, optional_env, args_template
    pyproject.toml                            ← uv-managed; pins mcp + this server's deps
    .python-version                           ← 3.13
    beem_dna/                                 ← Python package (snake_case per PEP 8)
      __init__.py
      server.py                               ← FastMCP entrypoint; `python -m beem_dna.server`
      adjudicator.py
      dna_client.py
      fiserv_dna_client.py
      models.py
  crmagent/
    SERVER.md
    pyproject.toml
    .python-version
    crmagent/
      __init__.py
      server.py
  dba/
    SERVER.md
    pyproject.toml
    .python-version
    dba/
      __init__.py
      server.py
      servers.ini                             ← reference config, no secrets
  docs/
    specs/2026-05-25-central-mcp-lib-design.md   ← this file
```

Rationale:
- **Flat server list** (no `mcp/<category>/<server>` nesting). Categorization belongs in `SERVER.md` description, not the path. Servers are the unit of attach/detach.
- **Per-server `pyproject.toml`** isolates dep graphs. `beem-dna` needs `httpx`; `dba` needs `pyodbc`; no shared lockfile war.
- **Per-server `.python-version`** pins each server independently. Default 3.13 (per global Python standards).
- **Package name** uses snake_case (PEP 8 for Python identifiers); folder + `name:` field use kebab-case (per global naming convention).

## 5. `SERVER.md` schema

```markdown
---
name: beem-dna
description: Read access to Beem member profile/accounts/transactions + Adjudicator-gated chequing intent writes against mocked Fiserv DNA.
command: uv
args_template: ["--directory", "{server_dir}", "run", "python", "-m", "beem_dna.server"]
required_env:
  - POC_MEMBER_ID
optional_env:
  - BEEM_DNA_MODE
---

# beem-dna

<longer human-readable description: tools exposed, when to use, examples>
```

- `name` — kebab-case, matches the folder name and the key used inside `.mcp.json`.
- `description` — one sentence, used by `/attach-mcp`'s relevance-ranker subagent to decide whether to suggest this server.
- `command` + `args_template` — `{server_dir}` is the placeholder `/attach-mcp` substitutes with `.claude/mcp/<name>` (the per-project junction path).
- `required_env` — `/attach-mcp` prompts the user for each, defaulting to a `${VAR}` placeholder.
- `optional_env` — also prompted, but the user may leave blank (the entry is then omitted from the `env` block).

## 6. Per-project activation

```
<project>/.claude/mcp/<name>     ← directory junction → ~/.agents/mcp/<name>
<project>/.mcp.json              ← manifest, hand-managed key-by-key by /attach-mcp
```

`.mcp.json` entry shape:

```json
{
  "mcpServers": {
    "beem-dna": {
      "type": "stdio",
      "command": "uv",
      "args": [
        "--directory", ".claude/mcp/beem-dna",
        "run", "python", "-m", "beem_dna.server"
      ],
      "env": {
        "POC_MEMBER_ID": "${POC_MEMBER_ID}",
        "BEEM_DNA_MODE": "${BEEM_DNA_MODE}"
      }
    }
  }
}
```

**The junction is load-bearing.** The relative `--directory .claude/mcp/<name>` path resolves through it. If the junction is missing or broken, Claude Code's MCP launcher fails fast at session start with a clear error — preferred over silent absolute-path skew when the lib moves.

**Junctions, not symlinks.** Junctions don't require admin or Developer Mode on Windows. Same choice as `/skill-pick`.

**`.mcp.json` is project-owned.** `/attach-mcp` does a key-by-key merge: it reads the existing JSON, splices in the new `mcpServers.<name>` entry, writes back. Other entries are untouched. If `mcpServers.<name>` is already present, `/attach-mcp` refuses and tells the user to run `/detach-mcp <name>` first (no `--force` flag; an explicit detach step keeps the operation auditable).

**Env value resolution.** Claude Code expands `${VAR}` references in `.mcp.json` `env` blocks against the user's environment before launching the subprocess (documented behavior in the Claude Code MCP integration). Secrets therefore live in the user's environment / `.env`, not in `.mcp.json`. For literal values that aren't secret, the user can type them directly during `/attach-mcp`.

> **Verify-before-build:** before implementing `/attach-mcp`, run a one-line test to confirm `${VAR}` expansion still works in the installed Claude Code version (start a server whose `env: { "FOO": "${FOO}" }` echoes `FOO` to stderr, set `FOO=hello` in the shell, confirm `hello` appears in the server log). If expansion is gone or broken, the fallback is to have `/attach-mcp` prompt for literal values and write them straight into `.mcp.json` — and add `.mcp.json` to `.gitignore` for projects holding secrets.

## 7. `/attach-mcp` command

File: `~/.claude/commands/attach-mcp.md`

Frontmatter:
```yaml
description: Activate one or more MCP servers from the central library (~/.agents/mcp/) in the current project — creates directory junctions and merges entries into .mcp.json.
argument-hint: [server-name | requirements-file-path | freeform-requirements-text]
```

Steps:

1. **Resolve input.** If `$ARGUMENTS` matches a folder name in `~/.agents/mcp/`, attach that one directly and skip ranking. If it looks like a path and the file exists, read it. Otherwise treat as freeform text. If empty, ask the user.

2. **Inventory.** Enumerate `~/.agents/mcp/*/SERVER.md`. Extract `name` + `description` from frontmatter. Skip entries already attached (junction exists under `<cwd>/.claude/mcp/`).

3. **Rank via subagent** (skip if step 1 resolved a specific server). Spawn a `general-purpose` Agent with the inventory + requirements + instruction to return up to 10 servers ranked by relevance, one-line reason each. Keeps ranking out of main context.

4. **Picker.** `AskUserQuestion` with `multiSelect: true` on the ranked candidates. Each option's description carries the subagent's one-line reason.

5. **For each selected server:**
   - `New-Item -ItemType Junction -Path .claude\mcp\<name> -Target ~\.agents\mcp\<name>` (create `.claude\mcp` if missing).
   - Parse `SERVER.md` frontmatter for `required_env` + `optional_env`.
   - `AskUserQuestion` prompts for each env var. Default option for required: `${VAR_NAME}` placeholder. Default option for optional: blank (omit from `env` block).
   - Read existing `<project>/.mcp.json` (or create `{ "mcpServers": {} }` if missing).
   - If `mcpServers.<name>` already exists, refuse with a message pointing the user to `/detach-mcp <name>` first (see §6).
   - Build the entry from `SERVER.md`'s `command` + `args_template` (substituting `{server_dir}` → `.claude/mcp/<name>`) and the env answers.
   - Write back with 2-space JSON indentation.

6. **Report.** Print: attached this run, already-active count, reminder to `/clear` or restart Claude Code for the new server to actually launch.

Notes baked into the command file:
- Never modify files under `~/.agents/mcp/`. That's the library.
- Refuse to attach if `<cwd>` is `~/.agents/mcp/` itself (would self-reference).
- Tolerate broken `<cwd>/.claude/mcp/<name>` junctions (treat as "not attached" so re-attach works).

## 8. `/detach-mcp` command (symmetric)

File: `~/.claude/commands/detach-mcp.md`

`$ARGUMENTS` = server name (or "all" to detach every server attached in this project).

Steps:
1. If junction `<cwd>/.claude/mcp/<name>` exists → `Remove-Item .claude\mcp\<name>` (removes the junction only — the library is untouched).
2. If `<project>/.mcp.json` has `mcpServers.<name>` → remove the key, write back.
3. Report what was removed; remind the user to restart Claude Code so the host stops the running server.

## 9. Migration plan (existing → central)

### 9.1 `beem-dna` (from `core-conversational-agent`)

Move:

```
core-conversational-agent/src/mcp_server.py        →  ~/.agents/mcp/beem-dna/beem_dna/server.py
core-conversational-agent/src/adjudicator.py       →  ~/.agents/mcp/beem-dna/beem_dna/adjudicator.py
core-conversational-agent/src/dna_client.py        →  ~/.agents/mcp/beem-dna/beem_dna/dna_client.py
core-conversational-agent/src/fiserv_dna_client.py →  ~/.agents/mcp/beem-dna/beem_dna/fiserv_dna_client.py
core-conversational-agent/src/models.py            →  ~/.agents/mcp/beem-dna/beem_dna/models.py
```

Module path change: `src.mcp_server` → `beem_dna.server`. Update relative imports inside the moved files.

Create:
- `~/.agents/mcp/beem-dna/SERVER.md`
- `~/.agents/mcp/beem-dna/pyproject.toml` (deps: `mcp`, `httpx`, `pydantic` — match what's actually imported)
- `~/.agents/mcp/beem-dna/.python-version` (3.13)

Update `core-conversational-agent/.mcp.json`: replace the existing `beem-dna` entry (currently `uv run python -m src.mcp_server`) with the central-lib form. Easiest path: `/detach-mcp beem-dna` (the legacy entry doesn't have a junction, so this just removes the manifest key) → `/attach-mcp beem-dna`.

Update `core-conversational-agent/CLAUDE.md` if it mentions the old module path. Tool names (`mcp__beem-dna__*`) are stable — those don't change.

### 9.2 `crmagent` (from `my-crm-agent`)

Move:
```
my-crm-agent/.claude/mcp/crmagent.py  →  ~/.agents/mcp/crmagent/crmagent/server.py
```

Read the file first to understand its structure; convert from script to module form if it's currently a top-level script.

Create `SERVER.md`, `pyproject.toml`, `.python-version` for the server. Required env: likely `CRM_INSTANCE`, `BEARER_TOKEN` or similar — confirm from the file's source.

Update `my-crm-agent/.mcp.json`: remove the current `crmagent` entry, re-attach via `/attach-mcp crmagent`.

### 9.3 `dba` (from `my-dba-agent`)

Move:
```
my-dba-agent/mcp/db_agent.py    →  ~/.agents/mcp/dba/dba/server.py
my-dba-agent/mcp/servers.ini    →  ~/.agents/mcp/dba/dba/servers.ini   (reference / template)
```

Currently **orphaned** — `my-dba-agent` has no `.mcp.json`. So this server has never been running through Claude Code's auto-launch. Migration is a from-scratch attach: `/attach-mcp dba` inside `my-dba-agent` once the lib copy exists. Connection-string env vars come from the user's environment.

Read `db_agent.py` and `servers.ini` first to confirm the env-var contract before writing `SERVER.md`.

### 9.4 Projects with no MCP server yet

`beem-intel-wiki`, `dna-to-crm-inhouse`, `ssis-analyzer` — no migration. They attach servers as needed via `/attach-mcp` (e.g. `dna-to-crm-inhouse` will likely want `crmagent` + something for source DBs).

## 10. Smoke check (per project, post-migration)

1. From a **fresh** Claude Code session inside the project:
   - Confirm the expected MCP server names appear in the host's server list and turn green.
   - List tools — confirm the expected `mcp__<server>__<tool>` names are present.
2. Run one read-only call per server to confirm tools still work:
   - `beem-dna`: `get_member_profile()` returns the M12345 profile.
   - `crmagent`: a simple `query-records` (whatever the lightest call is — confirm from the file).
   - `dba`: a `SHOW TABLES` / `SELECT 1`-equivalent on a configured connection.
3. Spot-check that env-var resolution worked: launch the server with a deliberately wrong `${VAR}`, confirm it fails fast and loudly rather than silently using a stale default.

## 11. Open follow-ups (out of scope for this spec)

- A `/list-mcp` command (read-only inventory of central lib + per-project attach state).
- A `/refresh-mcp` command (re-create junctions if they go stale, e.g. after backup restore).
- Promoting `~/.agents/mcp/` to a real repo if/when teammates need it.
- A `verify-mcp` server-side test harness for each server (per-server `tests/` folder using `mcp`'s in-memory client).

## 12. Naming compliance

All in-scope names follow the global kebab-case rule:
- Folder + `name:` field: `beem-dna`, `crmagent`, `dba`.
- Python package names: snake_case (`beem_dna`) per PEP 8 (out of scope of the kebab-case rule).
- Slash commands: `attach-mcp`, `detach-mcp`.

## 13. Safety / blast radius

- All work is local. No remote system touched.
- Migration is a file move + rename + a `.mcp.json` rewrite. No data destruction. Existing files in the source projects are deleted **only after** the new central copy has been smoke-tested in that project.
- Git tracks every move per project; `~/.agents/mcp/` is local-only initially, so its git state is the user's choice.
- `/attach-mcp` never writes outside `<cwd>/.claude/mcp/` and `<cwd>/.mcp.json`.
- `/detach-mcp` removes the junction (which is just a reparse point on Windows, deleting it doesn't follow into the target). Tested by the equivalent `/skill-pick` pattern already.
