# Central MCP Library + `/attach-mcp` — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a central MCP server library at `~/.agents/mcp/` and `/attach-mcp` / `/detach-mcp` slash commands that activate servers per project via directory junctions, then migrate the three existing project-local MCP servers (beem-dna, crmagent, dba) into the lib.

**Architecture:** Each MCP server is a self-contained uv project under `~/.agents/mcp/<name>/` with its own `pyproject.toml`, `.python-version`, `SERVER.md`, and Python package. Per project, `<project>/.claude/mcp/<name>` is a directory junction pointing at `~/.agents/mcp/<name>/`, and `<project>/.mcp.json` carries a manifest entry whose `--directory` argument is the relative junction path. `/attach-mcp` ranks servers against the project's requirements, creates the junction, prompts for required env vars, and merges the manifest entry. `/detach-mcp` reverses this. Standardize on `mcp.server.fastmcp` (bundled in the official `mcp` SDK), so no new framework dep.

**Tech Stack:** Python 3.13, `uv` for environments, `mcp[cli]` SDK (FastMCP via `mcp.server.fastmcp`), PowerShell `New-Item -ItemType Junction` for directory junctions, JSON for manifest.

**Spec:** `C:\Users\jjiao\.agents\mcp\docs\specs\2026-05-25-central-mcp-lib-design.md`

---

## Phase 0 — Prep each repo (added after pre-flight audit, 2026-05-25)

The branch + working-tree audit found that the three project repos are not in a clean state for migration. Resolve these first before any file moves run.

### Task 0.1: `git init` core-conversational-agent + baseline commit

`core-conversational-agent` is currently **not a git repo** at all. Migration commits in Phase 2.5 would fail. Initialize it and snapshot the current state before any migration changes.

- [ ] **Step 1: Initialize**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\core-conversational-agent
git init -q
git -c user.email=jjiao@beemcreditunion.ca -c user.name='Joseph Jiao' add -A
```

- [ ] **Step 2: Skim what's about to be committed**

```powershell
git status --short | Select-Object -First 30
```

Confirm: no obvious secrets (`.env`, `crm-profiles.ini`, etc.). If a sensitive file is staged that should be ignored, add it to `.gitignore` and `git reset` that file before committing.

- [ ] **Step 3: Commit baseline**

```powershell
git -c user.email=jjiao@beemcreditunion.ca -c user.name='Joseph Jiao' commit -q -m "chore: initial commit (baseline before central MCP lib migration)

Beem Concierge POC project state as of 2026-05-25, snapshotted before
moving the MCP server source into ~/.agents/mcp/beem-dna/.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
git log --oneline -1
```

Expected: one commit added.

### Task 0.2: Commit WIP in my-crm-agent before migration

`my-crm-agent` is on branch `mig-claude` with uncommitted changes to `.gitignore`, `.mcp.json`, `CLAUDE.md`, and several untracked files (`pyproject.toml`, `uv.lock`, `.python-version`, `.claude/commands/`). Migration touches `.gitignore`, `.mcp.json`, `CLAUDE.md` — so the WIP must land first or it'll get tangled into the migration commit.

- [ ] **Step 1: Snapshot the WIP as a single commit**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\my-crm-agent
git status --short
```

Read the output. Skim each untracked file briefly to confirm none contain obvious secrets. (`crm-profiles.ini` should already be `.gitignore`'d — confirm.)

- [ ] **Step 2: Stage everything and commit**

```powershell
git add -A
git -c user.email=jjiao@beemcreditunion.ca -c user.name='Joseph Jiao' commit -q -m "wip: snapshot before central MCP lib migration

In-progress work captured as-is. Subsequent commit migrates crmagent
MCP server to ~/.agents/mcp/crmagent/.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
git log --oneline -1
```

Expected: one commit added on `mig-claude`.

### Task 0.3: Commit WIP in my-dba-agent before migration

Same situation: `my-dba-agent` is on `master` with uncommitted changes to `.gitignore`, `.opencode/opencode.json`, `mcp/servers.ini`, plus untracked files. The migration deletes `mcp/servers.ini` and changes `.gitignore`, so the WIP must land first.

- [ ] **Step 1: Snapshot and commit**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\my-dba-agent
git status --short
```

Skim untracked files briefly for secrets. `servers.ini` may contain DB passwords — confirm it is **already** `.gitignore`'d. If it is currently tracked (the audit showed it modified, so it IS tracked) and contains passwords, **stop and ask the user** before committing it.

If `servers.ini` is currently tracked but contains secrets: the user needs to `git rm --cached mcp/servers.ini`, add it to `.gitignore`, and the migration's "move to `dba-servers.ini`" will then move a now-untracked file (cleaner outcome). Surface this to the user in the report and wait for guidance.

If `servers.ini` is safe to commit (no secrets) OR already gitignored:

```powershell
git add -A
git -c user.email=jjiao@beemcreditunion.ca -c user.name='Joseph Jiao' commit -q -m "wip: snapshot before central MCP lib migration

In-progress work captured as-is. Subsequent commit migrates dba MCP
server to ~/.agents/mcp/dba/ and renames mcp/servers.ini to
dba-servers.ini at the project root.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
git log --oneline -1
```

---

## Pre-flight decisions (resolve before starting)

These came out during the audit and need a decision before the migration tasks can execute as written. Each task that depends on them will reference back here.

### Decision A — crmagent hardcoded secrets

`my-crm-agent/.claude/mcp/crmagent.py` lines 18-21 hardcode tenant_id, client_id, client_secret, and crm_url for the `Production-UAT` Dynamics 365 environment. The CLAUDE.md confirms this is the documented fallback ("falls back to hardcoded credentials embedded in the script"). Moving the file as-is into `~/.agents/mcp/crmagent/` puts those secrets in a path read by every project that attaches the server.

**Options:**
- **A1 (recommended):** Strip the hardcoded fallback in the central copy. If no `CRM_*` env vars and no active profile exist, the server returns a clear error. Document the change in `SERVER.md`.
- **A2:** Keep the fallback but rotate the secrets before migration (separate task).
- **A3:** Keep as-is for now. Lib stays local-only; document risk in `SERVER.md`.

Plan below assumes **A1**. If user picks A2/A3, replace task 5.3 contents accordingly.

### Decision B — `crm-profiles.ini` and `servers.ini` location

Both scripts derive their config file path from `__file__`:

- `crmagent.py:25` → `<project>/crm-profiles.ini` (three `os.path.dirname` ups from `.claude/mcp/crmagent.py`).
- `db_agent.py:10` → `<script_dir>/servers.ini` (sibling to the script).

When the script moves into the central lib, the relative path resolves under `~/.agents/mcp/...`, not under the project. This is the wrong shape for both servers — DB credentials and CRM profiles must stay per-project.

**Resolution (both servers):** Read the config file path from an env var (`CRM_PROFILES_FILE`, `DBA_SERVERS_INI`). `/attach-mcp` writes the env var into `.mcp.json` with a sensible default (`<project>/crm-profiles.ini`, `<project>/dba-servers.ini`). Plan tasks reflect this.

### Decision C — `fastmcp` → `mcp.server.fastmcp` conversion (crmagent only)

`crmagent.py:14` imports `from fastmcp import FastMCP` (standalone fastmcp 3.x). Per spec we standardize on the bundled `mcp.server.fastmcp`. Decorator API is identical for what crmagent uses (`@mcp.tool()`, `mcp.run()`). Conversion is a single-line import change plus dropping `fastmcp` from `pyproject.toml` deps. No advanced fastmcp 3.x features are used in the file (no `mount`, no `proxy`, no OpenAPI bridge — confirmed by grep).

---

## File Structure

### New files (central library)

```
C:\Users\jjiao\.agents\mcp\
  beem-dna\
    SERVER.md
    pyproject.toml
    .python-version
    beem_dna\
      __init__.py
      server.py                 ← moved from core-conversational-agent/src/mcp_server.py
      adjudicator.py            ← moved
      dna_client.py             ← moved
      fiserv_dna_client.py      ← moved
      models.py                 ← moved
  crmagent\
    SERVER.md
    pyproject.toml
    .python-version
    crmagent\
      __init__.py
      server.py                 ← moved + converted (fastmcp → mcp.server.fastmcp, secrets removed, env-var config path)
  dba\
    SERVER.md
    pyproject.toml
    .python-version
    dba\
      __init__.py
      server.py                 ← moved + env-var config path
```

### New files (commands)

```
C:\Users\jjiao\.claude\commands\attach-mcp.md
C:\Users\jjiao\.claude\commands\detach-mcp.md
```

### Modified files (per project)

```
core-conversational-agent\.mcp.json                ← replace beem-dna entry with central form
core-conversational-agent\.claude\mcp\beem-dna     ← new junction → ~/.agents/mcp/beem-dna

my-crm-agent\.mcp.json                             ← replace crmagent entry with central form
my-crm-agent\.claude\mcp\crmagent                  ← new junction
my-crm-agent\CLAUDE.md                             ← update path reference in "Project structure" table

my-dba-agent\.mcp.json                             ← create (currently missing); add dba entry
my-dba-agent\.claude\mcp\dba                       ← new junction
my-dba-agent\dba-servers.ini                       ← moved from my-dba-agent\mcp\servers.ini (renamed)
```

### Deleted files (after smoke check passes in each project)

```
core-conversational-agent\src\mcp_server.py
core-conversational-agent\src\adjudicator.py
core-conversational-agent\src\dna_client.py
core-conversational-agent\src\fiserv_dna_client.py
core-conversational-agent\src\models.py

my-crm-agent\.claude\mcp\crmagent.py
(my-crm-agent\.claude\mcp\  directory if empty)

my-dba-agent\mcp\db_agent.py
my-dba-agent\mcp\servers.ini
my-dba-agent\mcp\__pycache__\
(my-dba-agent\mcp\ directory if empty)
```

---

## Phase 1 — Build lib scaffolding (beem-dna as the proof case)

### Task 1.1: Create `beem-dna` server skeleton

**Files:**
- Create: `C:\Users\jjiao\.agents\mcp\beem-dna\.python-version`
- Create: `C:\Users\jjiao\.agents\mcp\beem-dna\pyproject.toml`
- Create: `C:\Users\jjiao\.agents\mcp\beem-dna\beem_dna\__init__.py`

- [ ] **Step 1: Create the directory tree**

```powershell
New-Item -ItemType Directory -Force -Path C:\Users\jjiao\.agents\mcp\beem-dna\beem_dna | Out-Null
```

- [ ] **Step 2: Write `.python-version`**

File content (one line, no trailing newline issues — use UTF-8):

```
3.13
```

```powershell
Set-Content -Path C:\Users\jjiao\.agents\mcp\beem-dna\.python-version -Value "3.13" -NoNewline -Encoding utf8
```

- [ ] **Step 3: Write `pyproject.toml`**

File content:

```toml
[project]
name = "beem-dna-mcp"
version = "0.1.0"
description = "MCP server: mocked Fiserv DNA + Adjudicator-gated writes for Beem Concierge POC."
requires-python = ">=3.13"
dependencies = [
    "mcp>=1.2.0",
    "pydantic>=2.8.0",
    "httpx>=0.28.0",
]

[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["."]
include = ["beem_dna*"]
```

- [ ] **Step 4: Write `beem_dna/__init__.py`** (empty file is fine)

```powershell
New-Item -ItemType File -Force -Path C:\Users\jjiao\.agents\mcp\beem-dna\beem_dna\__init__.py | Out-Null
```

- [ ] **Step 5: Verify `uv` can read the project**

Run:
```powershell
uv --directory C:\Users\jjiao\.agents\mcp\beem-dna lock
```

Expected: writes `uv.lock` with no errors. Confirms `pyproject.toml` is valid.

---

### Task 1.2: Move + rename beem-dna source files

**Files:**
- Move: `C:\Users\jjiao\beem-ai-solutions\core-conversational-agent\src\mcp_server.py` → `C:\Users\jjiao\.agents\mcp\beem-dna\beem_dna\server.py`
- Move: `core-conversational-agent\src\adjudicator.py` → `beem-dna\beem_dna\adjudicator.py`
- Move: `core-conversational-agent\src\dna_client.py` → `beem-dna\beem_dna\dna_client.py`
- Move: `core-conversational-agent\src\fiserv_dna_client.py` → `beem-dna\beem_dna\fiserv_dna_client.py`
- Move: `core-conversational-agent\src\models.py` → `beem-dna\beem_dna\models.py`

**Important:** Use `Copy-Item` first (not `Move-Item`) so the originals stay in place until smoke check passes in Phase 2. Phase 2 deletes them.

- [ ] **Step 1: Copy the five files**

```powershell
$src = "C:\Users\jjiao\beem-ai-solutions\core-conversational-agent\src"
$dst = "C:\Users\jjiao\.agents\mcp\beem-dna\beem_dna"
Copy-Item "$src\mcp_server.py" "$dst\server.py"
Copy-Item "$src\adjudicator.py" "$dst\adjudicator.py"
Copy-Item "$src\dna_client.py" "$dst\dna_client.py"
Copy-Item "$src\fiserv_dna_client.py" "$dst\fiserv_dna_client.py"
Copy-Item "$src\models.py" "$dst\models.py"
```

- [ ] **Step 2: Update relative imports in `server.py`**

Imports in the original `mcp_server.py` use `from .adjudicator import ...`, `from .dna_client import ...`, etc. Those continue to work — the package is now `beem_dna` instead of `src`, but the relative imports don't reference the package name. **No edit needed if the imports are dot-relative.**

Open `C:\Users\jjiao\.agents\mcp\beem-dna\beem_dna\server.py` and confirm imports look like:

```python
from .adjudicator import adjudicate
from .dna_client import DNAClient, MockDNAClient
from .models import CreateCheckingAccountIntent, Rejection
```

If any import is absolute (e.g. `from src.adjudicator import ...`), rewrite to relative form.

- [ ] **Step 3: Verify imports across all five files**

```powershell
Select-String -Path C:\Users\jjiao\.agents\mcp\beem-dna\beem_dna\*.py -Pattern "from src\.|import src\."
```

Expected: no output. If any line matches, edit it to use `from .<module>` or `from beem_dna.<module>`.

- [ ] **Step 4: `uv sync` the central server**

```powershell
uv --directory C:\Users\jjiao\.agents\mcp\beem-dna sync
```

Expected: `.venv\` created under `~/.agents/mcp/beem-dna/`, deps installed, no errors.

- [ ] **Step 5: Smoke-test in isolation — does it import?**

```powershell
uv --directory C:\Users\jjiao\.agents\mcp\beem-dna run python -c "from beem_dna import server; print('ok', server.mcp.name)"
```

Expected output: `ok beem-dna`

- [ ] **Step 6: Smoke-test the stdio server starts**

```powershell
$env:POC_MEMBER_ID = "M12345"
$proc = Start-Process -FilePath "uv" -ArgumentList "--directory","C:\Users\jjiao\.agents\mcp\beem-dna","run","python","-m","beem_dna.server" -PassThru -NoNewWindow -RedirectStandardError "C:\Users\jjiao\AppData\Local\Temp\beem-dna-smoke.log"
Start-Sleep -Seconds 2
$proc | Stop-Process -Force
Get-Content C:\Users\jjiao\AppData\Local\Temp\beem-dna-smoke.log | Select-Object -First 5
Remove-Item Env:POC_MEMBER_ID
```

Expected: stderr log shows `starting beem-dna MCP server for member M12345 (dna_mode=mock)`. Process exits when killed. No tracebacks.

---

### Task 1.3: Write `SERVER.md` for beem-dna

**Files:**
- Create: `C:\Users\jjiao\.agents\mcp\beem-dna\SERVER.md`

- [ ] **Step 1: Write the file**

```markdown
---
name: beem-dna
description: Read access to Beem member profile/accounts/transactions plus Adjudicator-gated chequing intent writes against mocked Fiserv DNA. Use in conversational-banking POCs that need realistic member-side data without touching live DNA.
command: uv
args_template: ["--directory", "{server_dir}", "run", "python", "-m", "beem_dna.server"]
required_env:
  - POC_MEMBER_ID
optional_env:
  - BEEM_DNA_MODE
---

# beem-dna

POC MCP server for the Beem Concierge agent. Wraps a small subset of Fiserv DNA APIs around a mock data layer; all writes go through the Adjudicator (deterministic policy engine) and land in an in-memory store that resets on restart.

## Tools

- `get_member_profile` — name, address, contact, member-since, branch, language. No args.
- `list_accounts` — chequing / savings / TFSA / etc. with balances. No args.
- `get_transactions(account_id, days=30)` — transaction history. `days` max 90.
- `submit_intent(intent_type, account_nickname, justification, initial_deposit_cad?, source_account_id?)` — the only write path. Adjudicator validates ownership / balance / duplicates / limits.

## Env vars

- `POC_MEMBER_ID` (required) — which mock member is "signed in" (e.g. `M12345`).
- `BEEM_DNA_MODE` (optional) — `mock` (default) or `live`. `live` requires Fiserv API config (`FISERV_HOST_URL`, `FISERV_ORG_ID`, ...); see `beem_dna/fiserv_dna_client.py` for the full env contract.

## Notes

- All tool responses include an `_api_calls` field listing the underlying Fiserv API names the tool wraps.
- Mock data resets when the server restarts.
- Not multi-tenant; not auth'd; not for real members.
```

- [ ] **Step 2: Verify file is well-formed**

```powershell
Get-Content C:\Users\jjiao\.agents\mcp\beem-dna\SERVER.md | Select-Object -First 12
```

Expected: shows the YAML frontmatter cleanly with `name: beem-dna` on line 2.

---

### Task 1.4: Commit lib scaffolding for beem-dna

- [ ] **Step 1: Stage and commit**

```powershell
cd C:\Users\jjiao\.agents\mcp
git add beem-dna/
git commit -m "feat(beem-dna): add server to central MCP library

Moved from core-conversational-agent/src/. Pinned Python 3.13, uv-managed.
SERVER.md documents tools + env contract for /attach-mcp ranking.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

Expected: one commit added on `master`.

---

## Phase 2 — Wire `core-conversational-agent` to the central beem-dna

### Task 2.1: Create the junction

- [ ] **Step 1: Ensure `.claude/mcp/` exists**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\core-conversational-agent
New-Item -ItemType Directory -Force -Path .claude\mcp | Out-Null
```

- [ ] **Step 2: Create the directory junction**

```powershell
New-Item -ItemType Junction `
  -Path .claude\mcp\beem-dna `
  -Target C:\Users\jjiao\.agents\mcp\beem-dna | Out-Null
```

- [ ] **Step 3: Verify the junction resolves**

```powershell
Test-Path .claude\mcp\beem-dna\SERVER.md
```

Expected: `True`.

---

### Task 2.2: Update `core-conversational-agent\.mcp.json`

**Files:**
- Modify: `C:\Users\jjiao\beem-ai-solutions\core-conversational-agent\.mcp.json`

Current file content (verified):

```json
{
  "mcpServers": {
    "beem-dna": {
      "command": "uv",
      "args": ["run", "python", "-m", "src.mcp_server"],
      "env": {
        "POC_MEMBER_ID": "M12345"
      }
    }
  }
}
```

- [ ] **Step 1: Replace with central-lib form**

Write the file contents to:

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
        "POC_MEMBER_ID": "M12345"
      }
    }
  }
}
```

Note: keeping the literal `M12345` (not `${POC_MEMBER_ID}`) because the original used a literal. This is a POC member ID, not a secret. The `${VAR}` pattern applies when `/attach-mcp` writes new entries; existing literal values are preserved.

---

### Task 2.3: Smoke check in a fresh Claude Code session

This step is **manual** — it requires the user to launch a fresh Claude Code instance.

- [ ] **Step 1: Tell the user to open Claude Code in the project**

Print:

> Open a fresh Claude Code session in `C:\Users\jjiao\beem-ai-solutions\core-conversational-agent`. Confirm:
> 1. `beem-dna` shows in the MCP servers list with a green indicator.
> 2. `mcp__beem-dna__get_member_profile`, `mcp__beem-dna__list_accounts`, `mcp__beem-dna__get_transactions`, `mcp__beem-dna__submit_intent` appear in the tool list.
> 3. Calling `get_member_profile()` returns the M12345 profile (Jane Doe).
> Reply "smoke ok" when verified, or paste any error.

- [ ] **Step 2: Wait for confirmation**

Do not proceed until the user confirms. If the smoke check fails:
- Check the junction (`Test-Path core-conversational-agent\.claude\mcp\beem-dna\beem_dna\server.py` should be True).
- Check `uv --directory .claude/mcp/beem-dna run python -m beem_dna.server` runs from the project root in a regular PowerShell.
- Re-read stderr for tracebacks.

---

### Task 2.4: Delete old `src/*.py` MCP files from `core-conversational-agent`

**Only after smoke check passes.** This removes the originals.

- [ ] **Step 1: Confirm what will be deleted**

```powershell
$base = "C:\Users\jjiao\beem-ai-solutions\core-conversational-agent\src"
Get-ChildItem $base | Where-Object { $_.Name -in @("mcp_server.py","adjudicator.py","dna_client.py","fiserv_dna_client.py","models.py") } | Select-Object Name
```

Expected: lists exactly those five files.

- [ ] **Step 2: Delete**

```powershell
Remove-Item $base\mcp_server.py
Remove-Item $base\adjudicator.py
Remove-Item $base\dna_client.py
Remove-Item $base\fiserv_dna_client.py
Remove-Item $base\models.py
```

- [ ] **Step 3: Check `src/__init__.py`**

If `src/__init__.py` is now the only file in `src/` and is empty, leave it. If `src/` is fully empty, delete the directory. If other unrelated files remain, leave them alone.

```powershell
Get-ChildItem $base
```

If only `__init__.py` remains and it's 0 bytes, run:

```powershell
Remove-Item $base\__init__.py
Remove-Item $base
```

---

### Task 2.5: Commit `core-conversational-agent` changes

- [ ] **Step 1: Stage and commit**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\core-conversational-agent
git add .mcp.json .claude/mcp/beem-dna src/
git status
```

Note: junctions show up in git as regular directories (Git on Windows follows them). If `.claude/mcp/beem-dna` is being tracked as files-from-the-target, that's unexpected — stop and check `core-conversational-agent\.gitignore` adds `.claude/mcp/`.

- [ ] **Step 2: Confirm `.gitignore` excludes the junction directory**

Open `C:\Users\jjiao\beem-ai-solutions\core-conversational-agent\.gitignore`. If `.claude/mcp/` is not listed, add it:

```
.claude/mcp/
```

Rationale: the junction points outside the repo. Tracking it would either duplicate central-lib files in this repo's history or cause path-skew between machines.

- [ ] **Step 3: Commit**

```powershell
git add .mcp.json .gitignore
git rm src/mcp_server.py src/adjudicator.py src/dna_client.py src/fiserv_dna_client.py src/models.py
git commit -m "refactor(mcp): switch beem-dna to central library

Server source moved to ~/.agents/mcp/beem-dna/. This project now references
it via a directory junction (.claude/mcp/beem-dna, gitignored) and a
manifest entry in .mcp.json that runs uv --directory through the junction.

Tool names and tool contracts are unchanged; CLAUDE.md needs no update.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

Expected: clean commit; `git status` reports working tree clean.

---

## Phase 3 — Write `/attach-mcp` command

### Task 3.1: Create the command file

**Files:**
- Create: `C:\Users\jjiao\.claude\commands\attach-mcp.md`

- [ ] **Step 1: Write the command**

Write the following file content. This file is a slash-command instruction read by Claude Code when the user types `/attach-mcp ...`; it executes inside Claude.

````markdown
---
description: Activate one or more MCP servers from the central library (~/.agents/mcp/) in the current project — creates directory junctions and merges entries into .mcp.json.
argument-hint: [server-name | requirements-file-path | freeform-requirements-text]
---

# /attach-mcp

The user keeps a library of MCP servers at `C:\Users\jjiao\.agents\mcp\<name>/`. This command activates a chosen subset in `<cwd>` by:

1. Creating a directory junction `<cwd>\.claude\mcp\<name>` → `~\.agents\mcp\<name>\`.
2. Merging a `mcpServers.<name>` entry into `<cwd>\.mcp.json` whose `--directory` is the relative junction path.

## Input

`$ARGUMENTS` is one of:
- A single server name that exists at `~\.agents\mcp\<name>\` → attach that one directly, skipping ranking.
- A path to a requirements / design / plan file → read it, rank, present picker.
- Freeform text → use it as the requirements, rank, present picker.
- Empty → ask the user for one of the above.

## Steps

### 1. Resolve input

If `$ARGUMENTS` matches a folder under `~\.agents\mcp\<name>\` (case-insensitive), set the candidate list to that one server and jump to step 5.

Else if `$ARGUMENTS` looks like a path and the file exists, `Read` it for requirements text. Else treat `$ARGUMENTS` itself as requirements text.

### 2. Inventory the library

```powershell
Get-ChildItem C:\Users\jjiao\.agents\mcp -Directory | Where-Object { Test-Path "$($_.FullName)\SERVER.md" } | ForEach-Object { $_.Name }
```

For each name, `Read` `~\.agents\mcp\<name>\SERVER.md` and extract `name:` and `description:` from the YAML frontmatter.

Skip any server already attached: a server is "already attached" iff `<cwd>\.claude\mcp\<name>` exists AND resolves to `~\.agents\mcp\<name>` (use `(Get-Item ...).Target`).

### 3. Rank via subagent

Spawn a `general-purpose` Agent with:
- The full inventory (name + description, one line each).
- The requirements text.
- Instructions: "Return up to 10 servers ranked by relevance. For each, one-line reason citing a specific aspect of the requirements. Exclude servers that aren't clearly applicable. Output as a markdown list: `- <name> — <reason>`."

### 4. Present picker

Use `AskUserQuestion` with `multiSelect: true` and the ranked candidates. Each option's `description` carries the subagent's one-line reason.

### 5. Activate each pick

For each selected server `<name>`:

**a.** Create the junction (idempotent — skip if already correct):

```powershell
$proj = (Get-Location).Path
$junction = Join-Path $proj ".claude\mcp\$name"
$target = "C:\Users\jjiao\.agents\mcp\$name"
if (-not (Test-Path "$proj\.claude\mcp")) { New-Item -ItemType Directory -Path "$proj\.claude\mcp" | Out-Null }
if (-not (Test-Path $junction)) {
  New-Item -ItemType Junction -Path $junction -Target $target | Out-Null
}
```

**b.** Read `SERVER.md` frontmatter for the server. Parse `name`, `command`, `args_template`, `required_env`, `optional_env`.

**c.** Prompt for env vars with `AskUserQuestion`:
- For each `required_env` var, default option label is `${VAR_NAME}` (placeholder; the user's shell or .env provides the real value). Other option: `Enter literal value`.
- For each `optional_env` var, default option label is `Skip (omit from env block)`. Other option: `Set it`.
- Collect answers.

**d.** Read `<cwd>\.mcp.json` (or create `{ "mcpServers": {} }` if missing).

**e.** If `mcpServers.<name>` is already present in the JSON, print:
> `'<name>' is already in .mcp.json. To re-attach, run /detach-mcp <name> first, then re-run /attach-mcp <name>.`
> Skip this server and continue to the next.

**f.** Build the entry:
- `type`: `"stdio"`
- `command`: from `SERVER.md` `command`
- `args`: from `SERVER.md` `args_template` with `{server_dir}` replaced by `.claude/mcp/<name>` (use forward slashes — Claude Code's MCP launcher accepts both, but forward slashes work cross-platform).
- `env`: object built from the env answers. Omit blank optional vars.

**g.** Write `<cwd>\.mcp.json` back with 2-space indentation. Preserve all other `mcpServers.*` keys.

### 6. Report

Print:

> Attached this run: `<count>` (`<name1>`, `<name2>`, …)
> Already active: `<count>`
> **Reminder:** Restart Claude Code (or `/clear` and start fresh) for the new MCP server to launch.

## Notes

- Never modify files under `~\.agents\mcp\`. That's the library, owned outside this command.
- Refuse to attach if `(Get-Location).Path` starts with `C:\Users\jjiao\.agents\mcp` (don't attach inside the library itself).
- Tolerate broken `<cwd>\.claude\mcp\<name>` junctions (treat as "not attached" so re-attach works). A junction is broken if `(Get-Item $j).Target` doesn't resolve.
- For Windows path display in error messages, prefer `C:\Users\jjiao\...` style. For path values written into `.mcp.json`, prefer `.claude/mcp/<name>` (relative, forward slash).
````

- [ ] **Step 2: Sanity check the file is syntactically valid**

```powershell
Get-Content C:\Users\jjiao\.claude\commands\attach-mcp.md | Select-Object -First 5
```

Expected: frontmatter starts with `---` on line 1.

---

### Task 3.2: Manual dry-run trace of `/attach-mcp`

This is a desk-check — no execution, just walk through the steps for a known input to spot logic bugs.

- [ ] **Step 1: Trace for `$ARGUMENTS = "beem-dna"` in a project that already has it attached**

Expected behavior:
1. Step 1 — input matches a folder; candidate list = `["beem-dna"]`; jump to step 5.
2. Step 5 — junction already exists; skip junction creation. Read SERVER.md.
3. Step 5e — `mcpServers.beem-dna` is already in `.mcp.json`; print the "already in .mcp.json" message.
4. Step 6 — report: attached 0, already active 1.

If trace shows a bug (e.g., wrong order of "already attached" check), edit the command file before moving on.

- [ ] **Step 2: Trace for `$ARGUMENTS = ""` (empty)**

Expected: command asks the user for a server name / requirements path / freeform text. Confirms the empty-input branch is wired.

---

## Phase 4 — Write `/detach-mcp` command

### Task 4.1: Create the command file

**Files:**
- Create: `C:\Users\jjiao\.claude\commands\detach-mcp.md`

- [ ] **Step 1: Write the command**

````markdown
---
description: Deactivate an MCP server in the current project — removes the .claude/mcp/<name> junction and the .mcp.json entry. Leaves the central library at ~/.agents/mcp/ untouched.
argument-hint: <server-name> | all
---

# /detach-mcp

Removes a server's attach footprint from `<cwd>`. The central library copy is never touched.

## Input

`$ARGUMENTS`:
- A server name → detach that one.
- `all` → detach every server currently attached in this project.
- Empty → ask the user.

## Steps

### 1. Resolve targets

If `$ARGUMENTS` is `all`, set targets to every directory under `<cwd>\.claude\mcp\` that is a junction pointing into `~\.agents\mcp\`. Otherwise targets = the single name.

### 2. For each target `<name>`:

**a.** Remove the junction (if present):

```powershell
$junction = Join-Path (Get-Location) ".claude\mcp\$name"
if (Test-Path $junction) {
  # Confirm it's a junction, not a real directory
  $item = Get-Item $junction -Force
  if ($item.LinkType -eq 'Junction') {
    Remove-Item $junction -Force
  } else {
    Write-Output "Refusing to remove '$junction' — not a junction. Investigate manually."
  }
}
```

> ⚠️ The `LinkType -eq 'Junction'` guard is important. If the directory is somehow a real folder with real files, we don't want to delete content.

**b.** Remove the entry from `.mcp.json`:

Read `<cwd>\.mcp.json`. If `mcpServers.<name>` exists, delete the key. If `mcpServers` is now empty, leave the empty `{}` (don't remove the top-level key). Write back with 2-space indentation.

If `.mcp.json` doesn't exist, skip silently.

### 3. Cleanup empty `.claude\mcp\`

If `<cwd>\.claude\mcp\` is now empty, delete the empty directory.

### 4. Report

> Detached: `<count>` (`<name1>`, `<name2>`, …)
> **Reminder:** Restart Claude Code (or `/clear` and start fresh) for the server process to actually stop.
````

- [ ] **Step 2: Sanity check**

```powershell
Get-Content C:\Users\jjiao\.claude\commands\detach-mcp.md | Select-Object -First 5
```

Expected: starts with frontmatter.

---

### Task 4.2: Commit the two new commands

- [ ] **Step 1: Check if `~/.claude/commands/` is in a tracked repo**

```powershell
cd C:\Users\jjiao\.claude
if (Test-Path .git) { git status } else { Write-Output "~/.claude is not a git repo; commands saved on disk only" }
```

If it's a git repo: stage and commit `commands/attach-mcp.md` and `commands/detach-mcp.md` with message `feat(commands): add /attach-mcp and /detach-mcp for central MCP library`.

If not a repo: tell the user the commands are saved at `~/.claude/commands/` and remind them they may want to back this up. Do not initialize a repo for them.

---

## Phase 5 — Migrate `crmagent`

**Pre-flight reminder:** Confirm with the user that Decision A (strip hardcoded secrets) and Decision B (`CRM_PROFILES_FILE` env var) hold before starting. The tasks below assume **A1** + env-var resolution.

### Task 5.1: Create `crmagent` server skeleton

**Files:**
- Create: `C:\Users\jjiao\.agents\mcp\crmagent\.python-version`
- Create: `C:\Users\jjiao\.agents\mcp\crmagent\pyproject.toml`
- Create: `C:\Users\jjiao\.agents\mcp\crmagent\crmagent\__init__.py`

- [ ] **Step 1: Create directory tree**

```powershell
New-Item -ItemType Directory -Force -Path C:\Users\jjiao\.agents\mcp\crmagent\crmagent | Out-Null
```

- [ ] **Step 2: Write `.python-version`** (`3.13`)

```powershell
Set-Content -Path C:\Users\jjiao\.agents\mcp\crmagent\.python-version -Value "3.13" -NoNewline -Encoding utf8
```

- [ ] **Step 3: Write `pyproject.toml`**

```toml
[project]
name = "crmagent-mcp"
version = "0.1.0"
description = "MCP server for Dynamics 365 CRM (query, metadata, CRUD, PII masking, CRM-to-CRM copy)."
requires-python = ">=3.13"
dependencies = [
    "mcp>=1.2.0",
    "msal>=1.30",
    "faker>=30.0",
    "requests>=2.32",
]

[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["."]
include = ["crmagent*"]
```

Note: `fastmcp>=3.0` is **not** in deps. The conversion to `mcp.server.fastmcp` (Decision C) removes the need.

- [ ] **Step 4: `__init__.py`** (empty)

```powershell
New-Item -ItemType File -Force -Path C:\Users\jjiao\.agents\mcp\crmagent\crmagent\__init__.py | Out-Null
```

---

### Task 5.2: Move + convert `crmagent.py`

**Files:**
- Move: `C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\mcp\crmagent.py` → `C:\Users\jjiao\.agents\mcp\crmagent\crmagent\server.py`

- [ ] **Step 1: Copy the file**

```powershell
Copy-Item C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\mcp\crmagent.py `
          C:\Users\jjiao\.agents\mcp\crmagent\crmagent\server.py
```

- [ ] **Step 2: Convert the FastMCP import (Decision C)**

In `C:\Users\jjiao\.agents\mcp\crmagent\crmagent\server.py`, replace:

```python
from fastmcp import FastMCP
```

with:

```python
from mcp.server.fastmcp import FastMCP
```

- [ ] **Step 3: Strip hardcoded secrets (Decision A1)**

Replace lines 18-21 of the file:

```python
TENANT_ID = "<REDACTED-TENANT-ID>"
CLIENT_ID = "<REDACTED-CLIENT-ID>"
CLIENT_SECRET = "<REDACTED-CLIENT-SECRET>"
CRM_URL = "https://<org>.crm3.dynamics.com"
```

with:

```python
# Hardcoded credentials removed during central-lib migration (2026-05-25).
# Configure via crm-profiles.ini ($CRM_PROFILES_FILE) or env vars CRM_TENANT_ID,
# CRM_CLIENT_ID, CRM_CLIENT_SECRET, CRM_URL. See SERVER.md.
```

Then find `CrmConnection.from_hardcoded` (likely a `@classmethod`) and modify its body to raise a clear error:

```python
@classmethod
def from_hardcoded(cls) -> "CrmConnection":
    raise AuthError(
        "No active CRM profile and no CRM_* environment variables set. "
        "Either set CRM_ACTIVE_PROFILE to a name in your crm-profiles.ini, "
        "or set CRM_TENANT_ID, CRM_CLIENT_ID, CRM_CLIENT_SECRET, and CRM_URL."
    )
```

(If the method body references the constants directly, replacing the constants with a raise is the right shape. Re-read the method to confirm; if the structure is different, adapt.)

- [ ] **Step 4: Convert config file path to env var (Decision B)**

Find line 25:

```python
PROFILES_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "crm-profiles.ini")
```

Replace with:

```python
# Project-local profiles file; /attach-mcp writes CRM_PROFILES_FILE into .mcp.json.
# Default falls back to the project root, computed from the legacy junction path.
_DEFAULT_PROFILES = os.path.join(os.getcwd(), "crm-profiles.ini")
PROFILES_FILE = os.environ.get("CRM_PROFILES_FILE", _DEFAULT_PROFILES)
```

Rationale: when Claude Code launches the server, `cwd` is the project root. Falling back to `cwd/crm-profiles.ini` keeps existing my-crm-agent behavior (the file is at the project root today). Explicit env var overrides for projects that put it elsewhere.

- [ ] **Step 5: Verify the changes**

```powershell
Select-String -Path C:\Users\jjiao\.agents\mcp\crmagent\crmagent\server.py -Pattern "from fastmcp|TENANT_ID = ""|CLIENT_SECRET = """
```

Expected: no output (all three patterns are gone).

```powershell
Select-String -Path C:\Users\jjiao\.agents\mcp\crmagent\crmagent\server.py -Pattern "from mcp.server.fastmcp|CRM_PROFILES_FILE"
```

Expected: two matches showing the new code is in place.

- [ ] **Step 6: `uv sync` the new server**

```powershell
uv --directory C:\Users\jjiao\.agents\mcp\crmagent sync
```

Expected: deps install cleanly. No `fastmcp` package downloaded.

- [ ] **Step 7: Smoke-test it imports**

```powershell
uv --directory C:\Users\jjiao\.agents\mcp\crmagent run python -c "from crmagent import server; print('ok', server.mcp.name)"
```

Expected: `ok CRM-Agent`

- [ ] **Step 8: Smoke-test it starts on stdio**

```powershell
$proc = Start-Process -FilePath "uv" -ArgumentList "--directory","C:\Users\jjiao\.agents\mcp\crmagent","run","python","-m","crmagent.server" -PassThru -NoNewWindow -RedirectStandardError "C:\Users\jjiao\AppData\Local\Temp\crmagent-smoke.log"
Start-Sleep -Seconds 2
$proc | Stop-Process -Force
Get-Content C:\Users\jjiao\AppData\Local\Temp\crmagent-smoke.log
```

Expected: clean startup, no tracebacks. (The server doesn't log anything at startup unless errored, so empty log is also a pass.)

---

### Task 5.3: Write `SERVER.md` for crmagent

**Files:**
- Create: `C:\Users\jjiao\.agents\mcp\crmagent\SERVER.md`

- [ ] **Step 1: Write the file**

```markdown
---
name: crmagent
description: Dynamics 365 CRM tools — connection profiles, entity/metadata browsing, OData query, CRUD, PII detection/masking, CRM-to-CRM copy. Use in projects that need to query, modify, or copy data in a Dynamics 365 CRM tenant.
command: uv
args_template: ["--directory", "{server_dir}", "run", "python", "-m", "crmagent.server"]
required_env:
  - CRM_PROFILES_FILE
optional_env:
  - CRM_ACTIVE_PROFILE
  - CRM_TENANT_ID
  - CRM_CLIENT_ID
  - CRM_CLIENT_SECRET
  - CRM_URL
---

# crmagent

MCP server for Dynamics 365 CRM. Talks Web API via OData, supports multi-profile connections, and ships PII-masking + CRM-to-CRM copy tooling.

## Tools (17)

**Profiles:** `list_crm_profiles`, `register_crm_profile`, `remove_crm_profile`, `connect_crm_profile`, `get_active_profile`
**Metadata:** `list_entities`, `get_entity_metadata`, `get_custom_entities_metadata`
**CRUD/Query:** `query_records`, `create_record`, `update_record`
**Data:** `get_crm_notes`, `get_crm_emails`, `get_crm_phonecalls`, `get_crm_phonecalls_transcript`, `load_crm_phonecalls_transcript_from_csv`
**PII:** `mask_pii_entity`, `mask_pii_all`
**Copy:** `run_crm_copy`, `truncate_target`

## Config

The server reads connection profiles from an INI file. The path comes from the `CRM_PROFILES_FILE` env var (`/attach-mcp` writes this for you; default is `<project>/crm-profiles.ini`).

Active profile is selected by the `CRM_ACTIVE_PROFILE` env var or by calling `connect_crm_profile(<name>)` at session start. If no profile is active and no `CRM_*` fallback env vars are set, the server raises a clear AuthError on the first request.

**Hardcoded secrets removed in central-lib migration (2026-05-25).** The previous fallback to embedded Production-UAT credentials is gone. To restore the old behavior in a project, populate `CRM_TENANT_ID` / `CRM_CLIENT_ID` / `CRM_CLIENT_SECRET` / `CRM_URL` in `.mcp.json`'s env block (or via the shell / .env).

## Notes

- All CRM responses are OData JSON.
- Destructive tools (`update_record`, `mask_pii_entity`, `mask_pii_all`, `run_crm_copy`, `truncate_target`) should be gated by the caller — Claude Code's permission system should prompt before each.
```

---

### Task 5.4: Commit central-lib changes for crmagent

- [ ] **Step 1: Commit**

```powershell
cd C:\Users\jjiao\.agents\mcp
git add crmagent/
git commit -m "feat(crmagent): add server to central MCP library

Moved from my-crm-agent/.claude/mcp/crmagent.py. Three migration changes:
- fastmcp → mcp.server.fastmcp (standardize on bundled FastMCP)
- crm-profiles.ini path now reads from \$CRM_PROFILES_FILE, default cwd-relative
- removed hardcoded Production-UAT credentials; from_hardcoded() now errors

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

### Task 5.5: Attach crmagent in `my-crm-agent` (replace legacy entry)

- [ ] **Step 1: Remove legacy entry from `my-crm-agent\.mcp.json`**

Current:
```json
{
  "mcpServers": {
    "crmagent": {
      "type": "stdio",
      "command": "uv",
      "args": [
        "--directory",
        "C:\\Users\\jjiao\\beem-ai-solutions\\my-crm-agent",
        "run",
        "python",
        ".claude/mcp/crmagent.py"
      ],
      "env": {}
    }
  }
}
```

Rewrite to:

```json
{
  "mcpServers": {
    "crmagent": {
      "type": "stdio",
      "command": "uv",
      "args": [
        "--directory", ".claude/mcp/crmagent",
        "run", "python", "-m", "crmagent.server"
      ],
      "env": {
        "CRM_PROFILES_FILE": "${CRM_PROFILES_FILE}"
      }
    }
  }
}
```

Note: if the user wants to keep the existing `crm-profiles.ini` at the project root with no env-var override, the `env` block can use a literal: `"CRM_PROFILES_FILE": "crm-profiles.ini"`. Confirm with the user during execution.

- [ ] **Step 2: Create the junction**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\my-crm-agent
New-Item -ItemType Directory -Force -Path .claude\mcp | Out-Null
New-Item -ItemType Junction -Path .claude\mcp\crmagent -Target C:\Users\jjiao\.agents\mcp\crmagent | Out-Null
Test-Path .claude\mcp\crmagent\SERVER.md   # should be True
```

- [ ] **Step 3: Update `.gitignore`**

Ensure `my-crm-agent\.gitignore` contains `.claude/mcp/`. If not, add it.

- [ ] **Step 4: Update `my-crm-agent\CLAUDE.md`**

Find the "Project structure" table row:

```
| `.claude/mcp/crmagent.py` | MCP server — CRM operations via connection profiles |
```

Replace with:

```
| `.claude/mcp/crmagent` (junction) | MCP server — CRM operations via connection profiles. Lives in `~/.agents/mcp/crmagent/`. |
```

Find the "session rules" line: `5. **Use MCP tools** — Always use MCP tools defined in `.claude/mcp/crmagent.py`.`

Replace with: `5. **Use MCP tools** — Always use MCP tools registered under the `crmagent` MCP server. Never call `crm_request` directly.`

Find the "Profile management" section's last paragraph mentioning "hardcoded credentials embedded in the script (Production-UAT)" and update:

> If no profile is explicitly connected, `crmagent` raises a clear error pointing you at `crm-profiles.ini` or the `CRM_*` env-var fallbacks. The previous hardcoded Production-UAT fallback was removed during the central-lib migration (2026-05-25).

---

### Task 5.6: Smoke check `my-crm-agent`

This step is **manual** — user-driven.

- [ ] **Step 1: Tell the user**

> Open a fresh Claude Code session in `C:\Users\jjiao\beem-ai-solutions\my-crm-agent`. Confirm:
> 1. `crmagent` shows green in the MCP servers list.
> 2. `mcp__crmagent__list_crm_profiles` etc. appear in the tool list.
> 3. Call `list_crm_profiles()` — should read your existing `crm-profiles.ini` and return the saved profiles.
> 4. Call `connect_crm_profile("<your-profile>")` and then `get_active_profile()`. Should show the right CRM URL.
>
> Reply "smoke ok" when verified, or paste any error.

- [ ] **Step 2: Wait for confirmation.** Common failure modes:
- `CRM_PROFILES_FILE` resolves wrong: server reports "no profiles found" → check `.mcp.json` env block value, ensure file path is reachable from `cwd`.
- Import error in server.py: edit error visible in MCP server log; re-check Tasks 5.2 step 2-4.

---

### Task 5.7: Delete old `crmagent.py` from `my-crm-agent`

**Only after smoke check passes.**

- [ ] **Step 1: Delete**

```powershell
Remove-Item C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\mcp\crmagent.py
# If .claude\mcp\ now contains only the junction, leave it.
```

- [ ] **Step 2: Commit `my-crm-agent` changes**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\my-crm-agent
git add .mcp.json .gitignore CLAUDE.md
git rm .claude/mcp/crmagent.py
git commit -m "refactor(mcp): switch crmagent to central library

Server source moved to ~/.agents/mcp/crmagent/. Junctioned under
.claude/mcp/crmagent (gitignored). .mcp.json now references the
junction. CLAUDE.md updated to reflect new path and removed
hardcoded-credentials fallback.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Phase 6 — Migrate `dba`

`my-dba-agent` has **no `.mcp.json`** today (the server was orphaned). This is a fresh-attach migration, not a replace.

### Task 6.1: Create `dba` server skeleton

**Files:**
- Create: `C:\Users\jjiao\.agents\mcp\dba\.python-version`
- Create: `C:\Users\jjiao\.agents\mcp\dba\pyproject.toml`
- Create: `C:\Users\jjiao\.agents\mcp\dba\dba\__init__.py`

- [ ] **Step 1: Create directory tree**

```powershell
New-Item -ItemType Directory -Force -Path C:\Users\jjiao\.agents\mcp\dba\dba | Out-Null
```

- [ ] **Step 2: Write `.python-version`** (`3.13`)

```powershell
Set-Content -Path C:\Users\jjiao\.agents\mcp\dba\.python-version -Value "3.13" -NoNewline -Encoding utf8
```

- [ ] **Step 3: Write `pyproject.toml`**

```toml
[project]
name = "dba-mcp"
version = "0.1.0"
description = "MCP server for SQL Server / Azure SQL: profile-based connections, query, schema introspection."
requires-python = ">=3.13"
dependencies = [
    "mcp>=1.2.0",
    "sqlalchemy>=2.0",
    "pyodbc>=5.0",
]

[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["."]
include = ["dba*"]
```

Note: the user must have ODBC Driver 18 for SQL Server installed on the machine. This is a pre-existing requirement of the server, not something the migration introduces.

- [ ] **Step 4: `__init__.py`** (empty)

```powershell
New-Item -ItemType File -Force -Path C:\Users\jjiao\.agents\mcp\dba\dba\__init__.py | Out-Null
```

---

### Task 6.2: Move + convert `db_agent.py`

**Files:**
- Move: `my-dba-agent\mcp\db_agent.py` → `~\.agents\mcp\dba\dba\server.py`

- [ ] **Step 1: Copy**

```powershell
Copy-Item C:\Users\jjiao\beem-ai-solutions\my-dba-agent\mcp\db_agent.py `
          C:\Users\jjiao\.agents\mcp\dba\dba\server.py
```

- [ ] **Step 2: Convert config file path to env var (Decision B)**

In `~/.agents/mcp/dba/dba/server.py`, find:

```python
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SERVERS_INI = os.path.join(SCRIPT_DIR, "servers.ini")
```

Replace with:

```python
# Project-local servers file; /attach-mcp writes DBA_SERVERS_INI into .mcp.json.
# Default falls back to <cwd>/dba-servers.ini.
_DEFAULT_SERVERS_INI = os.path.join(os.getcwd(), "dba-servers.ini")
SERVERS_INI = os.environ.get("DBA_SERVERS_INI", _DEFAULT_SERVERS_INI)
```

Note: also rename the default filename from `servers.ini` to `dba-servers.ini` to be unambiguous — when this file sits at a project root next to other config, `dba-servers.ini` is much clearer.

- [ ] **Step 3: Verify**

```powershell
Select-String -Path C:\Users\jjiao\.agents\mcp\dba\dba\server.py -Pattern "DBA_SERVERS_INI|SCRIPT_DIR"
```

Expected: shows the new `DBA_SERVERS_INI` lookup, no remaining `SCRIPT_DIR`.

- [ ] **Step 4: `uv sync`**

```powershell
uv --directory C:\Users\jjiao\.agents\mcp\dba sync
```

Expected: deps install. `pyodbc` may take a moment on first install — that's expected.

- [ ] **Step 5: Smoke-test import**

```powershell
uv --directory C:\Users\jjiao\.agents\mcp\dba run python -c "from dba import server; print('ok', server.mcp.name)"
```

Expected: `ok DB-Expert-Agent`

- [ ] **Step 6: Smoke-test stdio start**

Same pattern as Task 1.2 step 6 — start, wait 2s, kill, check stderr is clean.

---

### Task 6.3: Move + rename `servers.ini` to project root

The `dba` server keeps DB connection strings (often with passwords) in the INI file. The file must stay per-project, not in the central lib.

- [ ] **Step 1: Move the existing INI to project root with the new name**

```powershell
Move-Item C:\Users\jjiao\beem-ai-solutions\my-dba-agent\mcp\servers.ini `
          C:\Users\jjiao\beem-ai-solutions\my-dba-agent\dba-servers.ini
```

- [ ] **Step 2: Ensure `dba-servers.ini` is gitignored**

Open `my-dba-agent\.gitignore`. Add `dba-servers.ini` if missing. This file holds secrets.

- [ ] **Step 3: Don't put a sample/template in the central lib for now**

Out of scope for this plan — if the user wants `~/.agents/mcp/dba/servers.ini.template`, that's a follow-up.

---

### Task 6.4: Write `SERVER.md` for dba

**Files:**
- Create: `C:\Users\jjiao\.agents\mcp\dba\SERVER.md`

- [ ] **Step 1: Write the file**

```markdown
---
name: dba
description: SQL Server / Azure SQL tools — profile-based connections, run queries, introspect schemas. Use in projects that need to talk to one or more SQL Server databases (analytics, lineage, data export).
command: uv
args_template: ["--directory", "{server_dir}", "run", "python", "-m", "dba.server"]
required_env:
  - DBA_SERVERS_INI
optional_env: []
---

# dba

MCP server for SQL Server / Azure SQL. Reads connection profiles from a project-local INI file (path from `$DBA_SERVERS_INI`, default `<project>/dba-servers.ini`).

## Tools

`list_server_profiles`, `connect_to_server`, plus query/introspection tools defined later in the source file. Open `dba/server.py` for the full list (this README lags the source).

## Config

`dba-servers.ini` sections look like:

```
[my-dev-sql]
server = sql-dev.example.com
database = my_db
authentication = ActiveDirectoryInteractive
port = 1433
encrypt = true
trust_cert = false
```

Required: `server`, `database`, `authentication`. Optional: `username`, `password`, `port`, `trust_cert`, `encrypt`, `driver`.

## Notes

- Requires ODBC Driver 18 for SQL Server on the host machine.
- Connection strings often contain passwords — keep `dba-servers.ini` out of git (.gitignore).
- One global `engine` per server process; `connect_to_server` swaps it. Concurrent connections across profiles aren't supported.
```

---

### Task 6.5: Commit central-lib changes for dba

```powershell
cd C:\Users\jjiao\.agents\mcp
git add dba/
git commit -m "feat(dba): add server to central MCP library

Moved from my-dba-agent/mcp/db_agent.py. Servers INI path now reads from
\$DBA_SERVERS_INI, default <cwd>/dba-servers.ini.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

### Task 6.6: Attach dba in `my-dba-agent`

- [ ] **Step 1: Create `.mcp.json`** (file doesn't exist today)

Write `C:\Users\jjiao\beem-ai-solutions\my-dba-agent\.mcp.json`:

```json
{
  "mcpServers": {
    "dba": {
      "type": "stdio",
      "command": "uv",
      "args": [
        "--directory", ".claude/mcp/dba",
        "run", "python", "-m", "dba.server"
      ],
      "env": {
        "DBA_SERVERS_INI": "dba-servers.ini"
      }
    }
  }
}
```

- [ ] **Step 2: Create junction**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\my-dba-agent
New-Item -ItemType Directory -Force -Path .claude\mcp | Out-Null
New-Item -ItemType Junction -Path .claude\mcp\dba -Target C:\Users\jjiao\.agents\mcp\dba | Out-Null
Test-Path .claude\mcp\dba\SERVER.md   # should be True
```

- [ ] **Step 3: Update `.gitignore`**

Ensure `my-dba-agent\.gitignore` contains both `.claude/mcp/` and `dba-servers.ini` (the latter holds secrets).

---

### Task 6.7: Smoke check `my-dba-agent`

- [ ] **Step 1: Manual smoke**

> Open a fresh Claude Code session in `C:\Users\jjiao\beem-ai-solutions\my-dba-agent`. Confirm:
> 1. `dba` shows green in the MCP servers list.
> 2. `mcp__dba__list_server_profiles` appears in the tool list.
> 3. Call `list_server_profiles()` — should return the profiles that were previously in `mcp/servers.ini` and are now in `dba-servers.ini`.
> 4. Try `connect_to_server("<one-of-your-profiles>")`. Expect either a connect success or a clear error (e.g., "ODBC Driver 18 not found" — a pre-existing environment requirement).
>
> Reply "smoke ok" when verified, or paste any error.

- [ ] **Step 2: Wait for confirmation.**

---

### Task 6.8: Delete old `my-dba-agent\mcp\` directory

**Only after smoke check passes.**

- [ ] **Step 1: Delete**

```powershell
Remove-Item -Recurse -Force C:\Users\jjiao\beem-ai-solutions\my-dba-agent\mcp
```

- [ ] **Step 2: Commit**

```powershell
cd C:\Users\jjiao\beem-ai-solutions\my-dba-agent
git add .mcp.json .gitignore dba-servers.ini   # if not already tracked; if gitignored, skip
# Note: dba-servers.ini may be gitignored per Task 6.3 step 2 — that's the intended state. Skip adding it.
git add .mcp.json .gitignore
git rm -r mcp/   # may fail if `mcp/` wasn't tracked; check git status first
git status
git commit -m "feat(mcp): add dba server via central library

Server source moved to ~/.agents/mcp/dba/ during central-lib migration.
Junction at .claude/mcp/dba (gitignored). Connection profiles moved to
dba-servers.ini at project root (also gitignored).

The previous my-dba-agent/mcp/ directory was orphaned (no .mcp.json
registration); this commit gives the server a real wiring.

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
```

---

## Phase 7 — Final verification

### Task 7.1: Cross-project smoke pass

For each of the three migrated projects, do one more end-to-end smoke check in a **freshly-launched** Claude Code session (different from the per-phase smoke). This catches any state leaked across sessions during migration.

- [ ] **Step 1: `core-conversational-agent`**

Open Claude Code at `core-conversational-agent`. Run:

> "List my accounts."

Expected: the Concierge POC's CLAUDE.md fires, the agent calls `list_accounts()`, returns Jane Doe's accounts (CHQ001, SAV001, TFSA001, or whatever the mock data has). Reply "ok" when verified.

- [ ] **Step 2: `my-crm-agent`**

Open Claude Code at `my-crm-agent`. The session-start flow asks which CRM environment to connect to. Pick a profile. Then ask:

> "List the available CRM entities."

Expected: `list_entities()` returns ~hundreds of entities including `account`, `contact`, `lead`. Reply "ok" when verified.

- [ ] **Step 3: `my-dba-agent`**

Open Claude Code at `my-dba-agent`. Run:

> "What server profiles do I have?"

Expected: `list_server_profiles()` returns the profiles from `dba-servers.ini`. Reply "ok" when verified.

---

### Task 7.2: Confirm projects without MCP servers still work

The three projects with no MCP migration (`beem-intel-wiki`, `dna-to-crm-inhouse`, `ssis-analyzer`) should be unaffected. Spot-check they still load Claude Code cleanly.

- [ ] **Step 1: Open each, confirm no errors**

For each of the three, open a Claude Code session, confirm:
- No errors about missing MCP servers.
- The project's CLAUDE.md (if any) loads as before.
- No new files appeared from the migration work.

Reply "ok" for each.

---

### Task 7.3: Inventory check

- [ ] **Step 1: Confirm the central lib has what we expect**

```powershell
Get-ChildItem C:\Users\jjiao\.agents\mcp -Directory | Where-Object { Test-Path "$($_.FullName)\SERVER.md" } | Select-Object Name
```

Expected: `beem-dna`, `crmagent`, `dba`, and `docs` (the docs folder has no SERVER.md so should NOT appear — if it does, something's wrong).

Actually, the filter excludes `docs` (no `SERVER.md`). Expected output: `beem-dna`, `crmagent`, `dba`.

- [ ] **Step 2: Confirm git state of central lib**

```powershell
cd C:\Users\jjiao\.agents\mcp
git log --oneline
git status
```

Expected `git log`: at least 4 commits (spec + one feat per server). Expected `git status`: clean (working tree clean).

- [ ] **Step 3: Confirm commands exist**

```powershell
Get-Item C:\Users\jjiao\.claude\commands\attach-mcp.md, C:\Users\jjiao\.claude\commands\detach-mcp.md | Select-Object Name, Length
```

Expected: both files present, non-zero length.

---

## Phase 8 — Out-of-scope follow-ups (do NOT do as part of this plan)

These are intentionally deferred. They're listed so they don't get smuggled into this migration.

- `/list-mcp` command (read-only inventory of central lib + attach state).
- `/refresh-mcp` command (re-create stale junctions, e.g., after restore).
- Per-server `tests/` folders using `mcp`'s in-memory client.
- Promoting `~/.agents/mcp/` to a git remote and sharing with teammates.
- Building any new MCP server (e.g., one for `dna-to-crm-inhouse`'s SQL Server source DBs — pick whichever existing server fits, or open a new spec for a new one).
- Migrating `core-conversational-agent` to use the standalone `fastmcp 3.x` for composition. Pending until a concrete use case shows up.

---

## Self-Review Notes (writer's pass)

**Spec coverage:**
- §3 framework decision → Phase 1.1 (deps), Phase 5.2 (crmagent conversion). ✓
- §4 library layout → Phase 1, 5, 6. ✓
- §5 SERVER.md schema → 1.3, 5.3, 6.4. ✓
- §6 per-project activation → 2.1-2.2, 5.5, 6.6. ✓
- §7 `/attach-mcp` → Phase 3. ✓
- §8 `/detach-mcp` → Phase 4. ✓
- §9 migration plan → Phases 1-2 (beem-dna), 5 (crmagent), 6 (dba). ✓
- §10 smoke check → Tasks 2.3, 5.6, 6.7, 7.1. ✓
- §13 safety / blast radius → Copy-before-delete pattern in each migration phase. ✓

**Placeholder scan:** no TBDs. The two "confirm from the file's source" notes in the spec were resolved by reading the files; specific decisions baked into Decisions A/B/C.

**Type / name consistency:**
- Server names: `beem-dna`, `crmagent`, `dba` — same across all phases.
- Module names: `beem_dna`, `crmagent`, `dba` — snake_case throughout.
- Junction paths: `.claude/mcp/<name>` — forward slash in `.mcp.json`, backslash in PowerShell. Consistent.
- Env vars: `POC_MEMBER_ID`, `CRM_PROFILES_FILE`, `DBA_SERVERS_INI` — SCREAMING_SNAKE_CASE throughout.

**Decision dependencies flagged at top:** A, B, C are called out in pre-flight. Tasks reference them by ID. ✓
