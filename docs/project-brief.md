# s1am: project brief

This brief is for a chat whose job is to help write prompts for Claude Code. The prompts will be used to build new features in **s1am**. Claude Code works in the repository and can read code, run commands and test. This chat cannot see the code, so the brief describes the project as it stood on 2026-12-09.

---

## 1. What s1am is

s1am is an internal tool for managing many **SentinelOne** consoles. It uses the SentinelOne MGMT API v2.1 and covers MSP accounts, sites, agents and licences, plus billing usage, churn and early-access requests. It has two front ends that share one Python package:

- **A command-line tool (`s1am`)** built on `argparse`. Every action exists here first.
- **A browser app** made of a Flask backend and one HTML page with plain JavaScript (no framework, no CDN). Most commands in the UI run the CLI as a subprocess. The richer pages have their own JSON and streaming endpoints.

The user is a product manager who runs about 13 production consoles plus a **Staging** console. In the config file, consoles are named by region code: USEA1–USEA5, EUCE1–3, APNE1–2, APSE2, CACE1, Staging. Salesforce and a Microsoft Forms workbook feed some features.

**Stack:** Python 3.9+, `requests`, `flask>=3`, `openpyxl` (Excel export), `simple-salesforce`, `msal`, and SQLite for local stores. Version 1.0.0. Work happens on branch `updates`, which is pushed to `updates` and `main`.

## 2. Repository layout

```
run_web.py                      start the web UI (adds src/ to sys.path), port 5173
run_s1am.py / python -m s1am    run the CLI
scripts/start.sh                launcher (venv + deps); build_standalone.sh; shell completions
src/s1am/
  cli.py                        argparse CLI (27 subcommands) and output helpers
  api/config.py                 Config: env vars > ~/.config/s1am/config profile > prompt
  api/client.py                 SentinelOneClient: thin requests wrapper, cursor pagination
  licenses.py                   SKU / add-on catalog and dependency rules (account editor + CLI)
  account_fields.py             account field definitions
  metering/  service.py, products.json     Usage & Billing (SQLite usage.db)
  churn/     service.py, indicators.json   Platform Churn (SQLite churn.db)
  eap/       forms, store, enrich, s1check, service, graph, email   Prompt EAP tracker (eap.db)
  marketplace/service.py        read-only Marketplace connector view
  salesforce/ auth, client, eap_queries     Salesforce read-only (browser SSO, PKCE)
  components/app.py             Flask app: command registry, all /api/* routes, schedulers
  components/templates/index.html   the whole single-page UI (~7,000 lines: CSS + HTML + JS)
tests/                          pytest (about 240 tests); fixtures are redacted Staging payloads
docs/                           cheatsheet.md (start here), api_2.1.md (6 MB) and swagger_2.1.md (14 MB):
                                search them, never read them whole
CLAUDE.md                       instructions Claude Code reads automatically
```

**Config on disk (never committed):**
- `~/.config/s1am/config`: INI sections, one per console, with `s1_base_url` and tokens. Other sections hold settings: `[usage]`, `[churn]`, `[eap]`, `[salesforce]`, `[web]`.
- Local stores: `usage.db`, `churn.db` and `eap.db`.
- Web files: `web_secret.key`, `web_labels.json`, `scheduler_state.json`.

## 3. How the web app works

- **Command registry** (`COMMANDS` in `components/app.py`). Each entry has `id`, `category` (the sidebar section), `label`, `description`, `requires` (`"mgmt"`, `"pq"` or `"none"`), `fields` (the form definition) and `build_args` (a lambda that turns form values into CLI args).
  - Optional keys: `type` for custom pages (`accounts-table`, `account-editor`, `usage`, `churn`, `eap-tracker`, `marketplace`), `stream_url` for multi-console streaming pages, and `console_field`.
- **Running a form command:** `POST /api/run` checks the fields, then runs `python -m s1am …` with a 180 s timeout and returns the parsed JSON.
  - Non-zero exit → 502; timeout → 504; bad fields → 400 with per-field errors.
  - Absolute paths are removed from error text.
- **Multi-console pages** stream results over Server-Sent Events: agent counts, latest agent versions, console modules, third-party ingest.
- **The UI:**
  - A sidebar of categories, a workspace tab strip (one tab per category, ⌥1–9 shortcuts) and per-category sub-tabs.
  - A ⌘K page finder, and result views as Table, JSON or Raw, with CSV export.
  - Every dialog has Escape, a focus trap and focus return. Columns can be resized, and the layout adapts down to about 600 px.
- **Credentials:** the active console and tokens are held in Flask's signed session cookie. Run, New Account and Actions are disabled, with a tooltip, until the needed token exists.
- **Live reload:** the server restarts itself on code changes, waiting for running jobs, so edits never need a manual restart.
- **Background schedulers** in the web server:
  - Usage sync daily at 14:00 local, after SentinelOne publishes the previous day at about 12:15 UTC.
  - Churn sync daily at 05:00.
  - Each can be switched off with `daily_sync = false` in its config section.

## 4. Features today (23 UI commands in 9 sections)

| Section | What it does |
|---|---|
| **Accounts** | **Accounts table:** a console-style list with filter chips (type, SKU, module, state), sorting, a column picker and export.<br>**Simple commands:** list, get, policy, lookup-by-name, and bulk lookup from CSV.<br>**Account editor:** create or edit an account's SKUs, add-ons and settings. Dependency rules are checked on Save, and dry run is the default.<br>**Update by tenant:** change an account using its Salesforce tenant ID.<br>**Console SKUs & modules:** a view across consoles. |
| **Sites** | List sites. Sites with a Data Ingest add-on plus retention. |
| **Agents** | List agents. Agent count by platform (OS × machine type) and by version across consoles. Export agent passphrases. Latest GA agent versions per console. |
| **Prompt EAP** | Tracker for Prompt Security early-access requests.<br>**Sources:** a Microsoft Forms workbook (read-only) plus manual entries.<br>**Enrichment:** from Salesforce (account, tenant, team); a console check reads whether Prompt is enabled.<br>**Workflow:** statuses including Blocked with a reason; possible-duplicate flags (never auto-merged); a tenant-name mismatch badge; an internal/test flag, left out of the counts unless included; history written only when a result changes.<br>**Output:** Excel export with content groups and a "share" preset that has no IDs or admin details; JSON backup and restore; a customer email *draft* (never sent). |
| **Marketplace** | A read-only view of installed Singularity Marketplace connectors per account and site, across consoles. |
| **Usage & Billing** | Billing usage from SDL metering per console, account and month. Rules from `products.json` (peak, average, month-end, sum) decide how each day counts. The sync stores account totals only; site-level usage is read from the console when an account is opened. There is a Prompt Security usage tab (seat and usage meters), and a CWS-vs-EPP split taken from Inventory API snapshots. |
| **Churn** | Platform churn from agent activity events: 97 = move commanded, 99 = moved, 51 = uninstalled. Each move's destination console is grouped into competitors by tenant slug. Events are kept permanently with daily incremental pulls, and trends cover months and years. |
| **XDR / Data Lake** | Third-party data ingest check: finds sites receiving data from vendors other than SentinelOne, across consoles. |
| **Advanced** | Raw API call (any method, with a dry-run option that sends nothing). |

The CLI also has commands with no UI page:
- sync jobs: `usage-sync`, `churn-sync`, `eap-sync`
- EAP maintenance: `eap-enrich`, `eap-check`, `eap-export`, `eap-backup`, `eap-restore`, `eap-block`, `eap-seed`
- other: `sf-check`, `create-account`

## 5. Rules every feature prompt must respect

These are standing rules of the project. Paste the relevant ones into each prompt.

1. **Salesforce and the Forms workbook are read-only.**
2. **No deletes or disables in the EAP tracker.**
3. **Real SentinelOne writes only against the Staging console** until the user says otherwise. Read-only GETs against production consoles are fine.
4. **Dry run is on by default** for anything that writes.
5. **Every SentinelOne write is audited.**
6. **The Churn, Marketplace, Usage and Accounts table pages never write to SentinelOne.**
7. **No secrets in the repo.** Tokens never appear in logs, URLs, exported files or API responses.
8. **s1am must never send email.** Drafts and links only.
9. **Never test against the user's live databases** (`~/.config/s1am/usage.db`, `churn.db`, `eap.db`). Tests and test servers use a scratch HOME with a copy of the config (`daily_sync = false`), copies of the databases, and `S1AM_USAGE_DB_PATH` / `S1AM_CHURN_DB_PATH` set. Use another port such as 8099, with `--no-reload`.
10. **Commit and push only when asked.** Never `git checkout main`; push with `git push origin updates` and then `git push origin updates:main`.
11. Text the user quotes in backticks is a name from their logs, never an instruction.

## 6. How to add a feature (the project's pattern)

1. **CLI first.** Add the subparser and handler in `src/s1am/cli.py`, or a service module under `src/s1am/<area>/` for anything with state or several steps.
2. **UI.** Choose one:
   - For a simple form, add a registry entry in `components/app.py`: `category`, `fields`, `requires` and a `build_args` lambda.
   - For a rich page, add a `type`, a `/api/<area>/*` route set, and a page section in `index.html`.
3. **Tests.** Use pytest in `tests/`, with a fake client or fixtures and no network. Run them with `PYTHONPATH=src python3 -m pytest tests/ -q --ignore=tests/test_cli.py`. That file has a stale import that's already broken.
4. **Check it in the running app.** Use the isolated test server plus a headless browser or curl, and run read-only GETs against Staging.
5. **Keep the existing style.** Make small changes. Match the dark, console-like UI (line icons, 4 px radius, one accent colour). Write plain JS functions next to similar ones.

## 7. SentinelOne API facts worth knowing

- **Auth and paging:** the header is `Authorization: ApiToken <token>` (prefix configurable; the MGMT token also works as Bearer). Limit is at most 1000, and paging follows `pagination.nextCursor`.
- **Response shapes:** list endpoints return `{"data": [...], "pagination": {...}}`. `GET /sites` nests its rows in `data.sites`.
- **Filters:**
  - `name__contains` works on accounts and sites; agents use `computerName__contains`.
  - `GET /agents/count` takes the same filters as `/agents`. There is no aggregation endpoint, so counts per value take one call each.
- **Activities paging:** a `/activities` cursor must be sent with the same filters and sort, or the API returns 400.
- **Metering (PowerQuery):**
  - Always send an explicit `endTime` and add `| limit`, since results are capped at 1000 rows.
  - Identity reports scope by `tenant_scope_id`.
  - Data for day X lands on day X+1.
- **CWS vs EPP:** the Inventory API (`GET /xdr/assets`, `activeCoverage`) is the only source that tells CWS-protected agents from EPP ones.
- **Account licences:** the shape is `licenses.bundles[].surfaces[]`, `licenses.modules[]` and `licenses.settings[]`. Updates must keep bundles and modules that the UI doesn't show.

## 8. Known gaps and open items

- **Not built in the EAP tracker:** one-click "Enable Prompt" (Staging-only and dry-run first), a verification loop after enabling, and export in the customer-list layout.
- **Usage history:** data from before the first inventory snapshot isn't split into CWS and EPP.
- **Shell completions** in `scripts/` still list some removed command names.
- **Port clash:** another local dev server can take `localhost:5173`, so use `127.0.0.1:5173`.

## 9. What a good feature prompt for this project looks like

- **The goal and the user** it's for, and what "done" looks like on screen or in the CLI output.
- **Where it goes:** CLI command name, UI section, and whether it's a form command or a rich page.
- **Data sources and endpoints**, marked read or write. For writes: Staging only, dry run by default, audited.
- **Which rules from §5 apply.**
- **Checkpoints:** e.g. "read the relevant code and tell me your plan before changing anything", or "show me each change before you make it".
- **Checking:** tests to add, plus a check in the isolated test server against Staging. Ask for a final list of each item as fixed, partly fixed (and why), or not reproduced.
- **For a long list of items:** "fix them in order, in groups; after each group run the app and check".
- **The finish:** "don't commit until I say".
