# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Is

**s1am** is a Python CLI and web application for automating SentinelOne account management via the SentinelOne MGMT API v2.1. It exposes both a `s1am` CLI and a browser-based single-page UI built on Flask.

## Commands

```bash
# Install dependencies
python3.12 -m venv .venv && source .venv/bin/activate   # 3.11+ with OpenSSL; the macOS CLT 3.9 (LibreSSL) cannot reach Prompt Security
pip install -r requirements.txt   # requirements.lock pins the exact tested versions

# Run CLI
python -m s1am list-accounts
python -m s1am --profile acme list-agents --all

# Run web UI (opens browser at http://127.0.0.1:5173)
python run_web.py                       # run_web.py auto-adds src/ to sys.path
./scripts/start.sh [--port 8080] [--no-browser]   # sets PYTHONPATH=src automatically
./scripts/stop.sh [--port 8080] [--force]          # stops watcher, server and UI commands; --force during a sync
# Windows: scripts\start.bat / stop.bat / features.bat (PowerShell start.ps1 / stop.ps1 do the work);
# double-click launchers at the root: "Start s1am.command" (macOS), "Start s1am.bat" (Windows).
# First run installs Python if missing: macOS python.org 3.12.10 pkg (pinned SHA-256 + PSF signature), Windows winget user scope.
./scripts/features.sh [enable|disable NAME… | reset]   # which pages the UI shows (Accounts only by default)
# The web server reloads itself on code changes and re-reads index.html on every change; no restart needed.

# Run tests
PYTHONPATH=src pytest tests/

# Run a single test
PYTHONPATH=src pytest tests/test_cli.py::TestFormatTable

# Build standalone binary (macOS/Linux/Windows)
./scripts/build_standalone.sh [--output-dir DIR]
```

## Configuration

The tool reads credentials from (in priority order): environment variables → `~/.config/s1am/config` profile file → interactive prompt at runtime.

Key environment variables (see `.env.example`):
- `S1_BASE_URL` — required, e.g. `https://your-tenant.sentinelone.net`
- `S1_API_TOKEN` — required (or prompted at runtime via `getpass`)
- `S1_AUTH_PREFIX` — default empty; set to `APIToken` if needed by your tenant
- `S1_API_PATH` — default `/web/api/v2.1`
- `S1_POWERQUERY_TOKEN` — not needed: PowerQuery (metering, data lake) uses the MGMT token. Still honoured if set, and the UI no longer asks for it

## Architecture

### Core Layers

**`src/s1am/api/config.py` → `src/s1am/api/client.py` → `src/s1am/cli.py`**

- **`Config`** (`src/s1am/api/config.py`) — loads env vars and profile files; profile files live at `~/.config/s1am/config`
- **`SentinelOneClient`** (`src/s1am/api/client.py`) — thin `requests` wrapper; builds URLs, sets auth headers, handles cursor-based pagination via `paginate()` (follows `nextCursor` or `next_cursor` fields), raises `SentinelOneError` on API errors
- **`cli.py`** (`src/s1am/cli.py`) — `argparse`-based CLI; output formatters (`_format_table`, `_format_csv`) and response extraction helpers (`_extract_rows`, `_flatten_pages`) live here

### Web UI (`src/s1am/components/app.py` + `templates/index.html`)

The web layer is a thin Flask wrapper that **invokes the CLI as a subprocess** rather than calling Python functions directly. This keeps the web and CLI layers independent.

Key design points:
- `POST /api/run` receives a command ID + form data, calls `build_args()` on the command registry entry to produce CLI arguments, then runs `subprocess.run(s1am ...)` with a 180-second timeout
- The **command registry** (21 commands) in `src/s1am/components/app.py` defines every command available in the UI: its form fields, which credentials it requires (`"mgmt"`, `"pq"`, or `"none"`), and a `build_args` lambda that maps form values to CLI flags
- Session credentials are stored in Flask's signed cookie session; profile switching persists to the session
- Profile display names are saved to `~/.config/s1am/web_labels.json`
- Flask secret key is generated once and stored at `~/.config/s1am/web_secret.key` (mode 0o600)

### Accounts page (5 tabs)

Accounts, Settings Filter, Edit Account, Console SKUs & Modules, Bulk lookup (Excel/CSV). List Accounts, Get Account, Account Policy, Lookup Account ID and Update Account are gone from the UI (their CLI commands stay): the Accounts row drawer shows the account (full JSON and the Advanced policy editor), and Edit Account is the single write path. Old `#list-accounts`-style links and saved tabs are mapped to the page that took them over (`_RETIRED` in index.html).

### Choosing table columns

Every table in `index.html` gets a "Choose columns" button (`colPicker`, at the end of the page script, next to `colResize`). It finds tables as they are rendered, so new tables need no wiring. Choices are kept in localStorage (`s1amColsHidden`) per table and column label. The Accounts and Settings Filter tables keep their own pickers; mark a table `data-nocols` to opt out. Tables need a `<thead>` with at least 3 named columns.

### Feature flags and help

`src/s1am/features.py`: only `accounts` pages are shown unless more features are enabled from the CLI
(`./scripts/features.sh enable …` = `python -m s1am features enable …` → `~/.config/s1am/features.json`; `run_web.py --features` / `S1AM_FEATURES` for one
run). `/api/commands` returns only pages of active features; `/api/features` and `/api/help` are GET-only. UI level only:
hidden pages keep their routes and data. Every registry page must be listed under a feature (test_features).
`tests/conftest.py` sets `S1AM_FEATURES=all` for every test. Help text lives in `components/help_content.py`, served by
`/api/help` for the (?) panel, and `docs/USER_MANUAL.md` is generated from it (`python -m s1am.components.help`;
test_help checks it is current).

### Agent Release Publisher

`src/s1am/agent_release/` (not `release/`, which `.gitignore` treats as build output): `s1_packages.py` (Staging, Global
scope, download + hash check), `graph.py` (OneDrive upload sessions), `jira.py` (REST v3, JSM, links), `store.py`
(`releases.db`, UNIQUE os+version), `workflow.py` (resumable steps; Jira only after Approve). Routes `/api/releases*` in
`app.py` run the work in a background thread (`_release_jobs`, counted by `busy_jobs`). Secrets only from env / `.env`.
The Connect dialog (`/api/releases/connections*`, `agent_release/connections.py`) tests Jira read-only, tests OneDrive
read-only (optional write check: Graph makes and deletes one folder; synced-folder mode leaves `s1am write check.txt`) and saves secrets to `~/.config/s1am/.env` via
`config.save_secrets`; they are never returned to the page. `[graph] mode = local` uses `local_drive.LocalDrive` instead
of Graph: copies into a synced OneDrive folder (no Entra app), verifies SHA-256, tickets carry the base folder's link.

### Adding a New Command

1. Add the CLI subparser and handler in `src/s1am/cli.py`
2. Add a corresponding entry in the command registry in `src/s1am/components/app.py` (category, fields, `build_args` lambda)
3. Add unit tests for any new helper functions in `tests/test_cli.py`
4. Put the page under a feature in `src/s1am/features.py` and add its help entry in `components/help_content.py`, then regenerate `docs/USER_MANUAL.md`

### Web security rules

- The server answers only to loopback `Host` values and rejects POST/PUT/PATCH/DELETE without `X-S1AM: 1` (`_local_only` in `app.py`). The page's `fetch` wrapper adds the header; `tests/conftest.py` makes the Flask test client send it.
- Real SentinelOne writes from the UI (`/api/account-save`, `/api/account-create`, `/api/account-policy`) default to a dry run; a real write (any console) needs Dry run unticked and a confirm in the page. The Staging-only rule (`_is_staging_console`: the URL host must say staging) applies to Agent release publishing only. Real writes are audited in the EAP audit table (`_s1_write_audit`, payload hashed).
- Consoles are shared, tokens are not: `src/s1am/shared_consoles.json` (name, base_url, auth_prefix, label) fills the dropdown for everyone; `Config` uses it as the fallback for a console missing from the user's own config (`list_all_consoles`, `has_token`). `/api/console` adds to it unless `share` is false. Tests point `S1AM_SHARED_CONSOLES` at a temp file (conftest).
- Tokens are write-only: `/api/credentials` POST saves to the active profile (`Config.save_profile`, 0600) and nothing returns them; never put a token in `session` (a `before_request` purges old ones) or a log. `harden_local_files()` re-applies 0600/0700 at start. `tests/test_secrets.py` checks this.
- Links built from data go through `_safeUrl` (https only). Spreadsheet cells that may start with `=` get `data_type = "s"`; CSV text goes through `_csv_safe`.

### API Reference

All reference docs are in `docs/`:
- `docs/cheatsheet.md` — most-used endpoints (start here)
- `docs/api_2.1.md` — full SentinelOne MGMT API v2.1 docs (6.3 MB)
- `docs/swagger_2.1.md` — OpenAPI spec (13.9 MB)
- `docs/update-usage-metering.md` — metering/PowerQuery API docs

The large files should be searched, not read in full.
