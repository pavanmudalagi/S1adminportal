# SentinelOne Account Manager (s1am)

A small Python CLI and client wrapper to automate SentinelOne account management tasks.

## Install on a new computer

You need the code and an internet connection. Everything else (Python, the virtualenv, the packages) is set up by the
start script on its first run. No Homebrew, no Xcode, no administrator rights on Windows.

**1. Get the code** into a folder of your choice, either way:
- **Download ZIP:** on the GitHub page, **Code › Download ZIP**, then unzip it.
- **git:** `git clone https://github.com/pavanmudalagi/S1adminportal.git`. On a Mac without git, macOS offers to
  install the Command Line Tools: click **Install** and run the command again. On Windows: `winget install Git.Git`.

**2. Start it.**

| | Mac | Windows |
|---|---|---|
| Double-click | `Start s1am.command` (first time from a ZIP: right-click › **Open**) | `Start s1am.bat` |
| Or in a terminal, in the folder | `./scripts/start.sh` | `scripts\start.bat` |
| Stop | `./scripts/stop.sh` (or Ctrl+C) | `scripts\stop.bat` (or Ctrl+C) |
| Which pages show | `./scripts/features.sh enable agents` | `scripts\features.bat enable agents` |

**What the first run does** (later runs start in seconds):
1. Finds Python 3.11 or newer built with OpenSSL. If there is none:
   - **Mac:** it offers to install the official **Python 3.12.10 from python.org**. Before installing, it checks the
     download against a pinned SHA-256 and the Python Software Foundation's Apple signature. macOS asks for your
     password once, as for any installer. (The Python 3.9 that comes with the Command Line Tools cannot be used: it
     cannot make the TLS 1.3 connections Prompt Security needs.)
   - **Windows:** it offers to install **Python 3.12 for your user only** with winget (Windows Package Manager), so
     no administrator rights are needed. Without winget it opens the python.org download page.
   - **Linux:** it tells you the package to install (e.g. `sudo apt install python3.12 python3.12-venv`).
2. Creates `.venv` in the folder. An old one built with an unusable Python is moved to `.venv-old-<date>` and
   rebuilt.
3. Installs the tested package versions from `requirements.lock` (falls back to `requirements.txt`).
4. Starts the web UI and opens http://127.0.0.1:5173. Add your console in the top bar (**+**). Only the Accounts
   pages show until more features are switched on (see Features below).

Behind a company proxy, set `HTTPS_PROXY` before starting if downloads fail.

## Manual setup (developers)

1. Create a virtual environment and install dependencies. Use Python 3.11 or newer built with OpenSSL
   (on macOS: `brew install python@3.12`). The Command Line Tools Python 3.9 uses LibreSSL 2.8, which cannot
   make TLS 1.3 connections, so Prompt Security calls fail with "Secure connection failed".

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # or requirements.lock for the exact tested versions
pip install -e .        # optional: puts `s1am` and `python -m s1am` on the venv from any directory
```

The web UI does not need the `pip install -e .` step: it runs the CLI with `src/` on `PYTHONPATH`.
Without it, run the CLI from the repo as `PYTHONPATH=src python -m s1am …`.

2. Export your SentinelOne API settings (see `.env.example`):

```bash
export S1_BASE_URL="https://your-tenant.sentinelone.net"
export S1_API_TOKEN="YOUR_API_TOKEN"
export S1_AUTH_PREFIX="APIToken"
```

If you do not set `S1_API_TOKEN`, the CLI will prompt for the token at runtime with hidden input.

## Usage

Run as a module:

```bash
python -m s1am list-accounts
```

Common commands:

```bash
python -m s1am list-accounts --limit 100
python -m s1am get-account <account_id>
python -m s1am account-policy <account_id> get
python -m s1am list-sites --param accountId=<account_id>
python -m s1am list-agents --param siteIds=<site_id>
```

Call any endpoint (use your tenant API docs to confirm paths and payloads):

```bash
python -m s1am raw GET sites --param limit=50
python -m s1am raw POST sites --payload '{"name":"Demo Site","accountId":"<account_id>"}'
```

## Features: what the web UI shows (sharing with the team)

A fresh copy of s1am shows **only the Accounts pages** (Accounts, Settings Filter, Edit Account, Console SKUs &
Modules, Bulk lookup). Every other area is a *feature* that must be switched on explicitly, and only from the command
line on the computer that runs s1am. The web UI can show which features are on (**?** › Features) but has no way to
change them.

```bash
./scripts/features.sh                        # what is on, and where the choice comes from
./scripts/features.sh enable agents churn    # switch features on (or: enable all)
./scripts/features.sh disable churn          # switch a feature off
./scripts/features.sh reset                  # back to Accounts only
./scripts/start.sh --features agents,usage   # for this run only; the saved choice is not changed
```

`./scripts/features.sh` uses the project's `.venv` (created by the first `./scripts/start.sh`), so nothing needs
activating first and it works from any folder. It is the same as `PYTHONPATH=src python -m s1am features …` with the
virtualenv active; plain `python -m s1am …` fails with "No module named s1am" unless you ran `pip install -e .`.

Refresh the browser after a change; no restart is needed.

| Feature | Pages it shows |
|---|---|
| `accounts` | Accounts (list, drawer, policy editor), Settings Filter, Edit Account, Console SKUs & Modules, Bulk lookup. Always on. |
| `sites` | List Sites, Sites with Data Ingest & Retention |
| `agents` | List Agents, Agent Count by Platform, Agent Count by Version, Export Agent Passphrases, Latest Agent Versions, Latest GA Versions |
| `agent-releases` | The Agent releases card and Publish buttons on Latest GA Versions. Needs `agents`. |
| `prompt-security` | EAP Request Tracker, Prompt Tenants Management |
| `marketplace` | Marketplace Connectors |
| `usage` | Usage & Billing, and its Prompt Security tab |
| `churn` | Platform Churn |
| `xdr` | Third-Party Data Ingest Check |
| `advanced` | Raw API Call |

How it behaves:
- **UI level only.** Switching a feature off hides its pages, sidebar entries, Home links, ⌘K results and saved
  workspace tabs. It does not delete, move or change anything the feature stored, its CLI commands keep working, and
  switching it back on brings the pages back with all their data.
- **Data stays on each computer.** Every feature keeps its data under `~/.config/s1am` on the computer that runs it.
  Nothing is shared between teammates or uploaded because a feature is on; each person's copy has its own data,
  consoles and tokens.
- **Where the choice lives:** `~/.config/s1am/features.json` (owner-only), written by `s1am features`. For one run,
  `--features NAMES` (or `S1AM_FEATURES=NAMES`) wins over the saved choice without changing it. An unknown or
  unreadable file means Accounts only.
- To add a page, give it a feature in `src/s1am/features.py`; `tests/test_features.py` fails otherwise.

## Help and the user manual

- **In the app:** click **?** in the top bar, or the **?** next to a page title, or press `?`. The panel has
  *This page* (what every button, field and column does, steps, and what the page stores), *Using s1am* (consoles and
  tokens, navigation, tables, preferences, data and privacy), *Features*, *All pages* and a search box. It covers only the
  pages your copy shows.
- **The full manual:** [docs/USER_MANUAL.md](docs/USER_MANUAL.md) covers every page of every feature. It is written from
  the same text as the in-app help (`src/s1am/components/help_content.py`); after editing that file run
  `PYTHONPATH=src python -m s1am.components.help` (`tests/test_help.py` fails while the manual is out of date).

## Web UI

```bash
./scripts/start.sh            # opens http://127.0.0.1:5173
python run_web.py --port 8080 --no-browser
python run_web.py --no-reload # turn live reload off
./scripts/start.sh --features all   # show every feature for this run (see Features above)
```

Stop it with `./scripts/stop.sh`. That stops the watcher, the server (and the usage and churn schedulers inside it) and
any command the UI is still running. It refuses while a usage or churn sync is running unless you add `--force`, and
`--port PORT` stops only the server on that port. Only processes started from this folder are touched.

**No restarts after changes.** Edits to `index.html` show on the next browser refresh. Edits to any
Python or JSON file under `src/s1am` make the server reload itself within about a second; the port
stays open throughout. A reload waits until nothing is running (no usage or churn sync, no open
request or stream such as a console check), printing what it is waiting for, and goes ahead after
15 minutes at most. The daily syncs remember the day they last ran in
`~/.config/s1am/scheduler_state.json`, so a reload never runs the day's sync twice. Turn reload off
with `--no-reload`, `S1AM_WEB_RELOAD=false` or `auto_reload = false` in a `[web]` section of
`~/.config/s1am/config`.

The browser UI follows the SentinelOne "Unity" console design language: dark theme by default, a light theme from
**⚙ My preferences** (instant apply, remembered per browser; `?theme=light` in the URL also works), a 46px top bar with the
console scope selector, and a narrow sidebar of categories. Picking a category shows its commands as a tab strip; the landing
page is a searchable directory of every command, with pages greyed out when their token is not configured.
Press **⌘K / Ctrl+K** to find a page by name. Every page has a deep link (`#list-accounts`, `#eap-tracker`, …).

Every category you open stays in a **workspace tab** under the top bar, so Usage can keep loading while you look at
Accounts. Home is pinned first; a sidebar entry or a Home card opens a new tab, or focuses the tab that already has that
page (one tab per category; the sub-tabs inside a page pick the command and show as the tab's small sub-label). Each tab
keeps its filters, sort, drawers, scroll position, form values and last result, and a pulsing dot marks a tab that is
still loading. Close with the × on the tab, a middle-click, **⌥W** or the right-click menu (Close, Close others, Close
tabs to the right); **⌥1…9** jump to a tab and **⌥0** to Home. Open tabs are remembered per browser and restored on the
next visit (their data loads when first shown); the URL hash still names the active page. The console selector stays
global: the Accounts table and the account editor reload for the new console when their tab is next shown.
Wherever a console is named (console pickers, the EAP, Marketplace, Usage and Churn tables and drawers, the account
editor badge) the name links to that console's URL from its profile, shown in full on hover; the ↗ button next to the
console switcher opens the active console. `/api/profiles` carries the base URL for this, never a token.

**Local only, by design.** The server has no login and holds every console token, so it guards itself:
- It answers only to `127.0.0.1`, `localhost` or `[::1]`. Any other `Host` (your Mac's name, a LAN IP, a DNS-rebinding
  page) gets 403. `run_web.py --host` refuses anything but loopback unless `S1AM_ALLOW_REMOTE=1` is set.
- Every POST, PUT, PATCH or DELETE must carry `X-S1AM: 1`. The page adds it to every `fetch`, and browsers will not
  send it cross-site, so other web pages cannot drive the portal. A script calling the API directly must send it too:
  `curl -H 'X-S1AM: 1' -H 'Content-Type: application/json' -X POST …`. GET downloads need nothing.
- A Base URL typed into ⚙ Settings for another host never borrows the saved token; type that console's token too.
- Raw API Call accepts a full URL only on the console's own host.
- Spreadsheet exports keep text that looks like a formula (`=…`, `+…`, `@…`) as text; CSV exports prefix it with `'`.
- API tokens are saved on this computer only, in `~/.config/s1am/config` (owner-only, 0600; the folder 0700). Tokens are
  write-only: the Credentials and Add Console dialogs save them to the console's profile, and after that no screen, API
  response, download, browser cookie or log ever contains them. Each one leaves the computer only in the API calls to its
  own console. At every start s1am resets the token files (`config`, `.env`, `web_secret.key`, `prompt_keys.json`,
  `sf_tokens.json`) and the folder to owner-only if something loosened them. To change a token, paste a new one.
  The file itself is plain text readable by your own user account (and administrators); keep the folder private.
- Console names, Base URLs and auth prefixes are shared through the repo in `src/s1am/shared_consoles.json`; tokens
  never are. A new user picks a console from the dropdown (it says *(add your token)*) and pastes their own token in the
  Credentials dialog that opens; it is saved in their own `~/.config/s1am/config`. Add Console adds the name and URL
  (never the token) to the shared file when *Share* is ticked; commit it so the team sees the console. A URL in your own
  profile wins over the shared one.
After pulling this change, refresh any open portal tab: a page loaded before it does not send the header.

## Accounts page

**Accounts → Accounts** is the console's *Settings › Scopes › Accounts* page for the active console: every account is
read once (`GET /api/accounts/table`, read-only, cached two minutes, **Refresh** re-reads) and filtered, sorted and
paged in the browser. The filter bar has a field + *contains* search (name, ID, Salesforce ID, external ID; 300 ms
debounce) and multi-select chips for SKU, Module, State and Type (mssp / customer); **Add/remove filters** adds
Account type (Paid / Trial) and Billing Mode. Filters combine with AND; values inside one chip are alternatives; the
options come from the data with counts. Columns match the console (Account Name with ID, SKUs with quantities, Total
Surfaces or *Unlimited*, Modules, Singularity Platform Settings in a fixed order, Usage Type, Billing Mode, Active
Agents, Created At, Expiration Date or *N/A*) and can be sorted, resized, hidden from the column chooser or the
header's ⋮ menu; rows per page is 20/50/100 with centred pagination. Row checkboxes enable **Actions** (export
selected, copy IDs, open in the editor); **Export** writes the filtered rows as CSV; clicking a name opens a detail
drawer with **Edit in Account Editor**; **New Account** opens the creator. New accounts follow the same rule as account edits: a dry run by default (the form is checked, the name must be free, and the account that would be created is shown), a real create (Dry run unticked, then confirmed) on any console, and every real create is audited in `eap.db`. Filters, sort, page and page size live in
the URL (`#accounts?type=mssp&module=Vulnerability+Management&pp=50&page=2`); column, chip and width choices are
remembered per browser.

## Notes

- This project is aligned to the attached `swagger_2.1.json` (S1 MGMT API 2.1). Paths use `/web/api/v2.1/...`.
- Authentication is the `Authorization` header. By default the CLI prefixes your token with `APIToken`, but you can set `S1_AUTH_PREFIX` to empty if your token already includes a prefix.
- The CLI prints raw JSON responses for easy piping into `jq` or saving to a file.

## Salesforce Connection (EAP tracker)

The EAP request tracker enriches requests from Salesforce (read-only). Sign-in is browser
SSO — OAuth 2.0 authorization code + PKCE with Salesforce's public `PlatformCLI` client, so
no Connected App or password is needed:

```bash
pip install simple-salesforce          # or: pip install -e ".[eap]"
s1am sf-check --login                  # opens the browser once; prints org + user
s1am sf-check                          # later runs reuse the cached session
s1am sf-check --logout                 # delete the cached tokens
```

Tokens are cached at `~/.config/s1am/sf_tokens.json` (mode 0600). If the
product-health-dashboard has already signed in (`~/.product-health-dashboard/tokens.json`),
its session is imported on first use so one sign-in serves both apps.

Optional settings — environment variables win over a `[salesforce]` section in
`~/.config/s1am/config`:

| Env var | Config key | Default |
|---|---|---|
| `SF_CLIENT_ID` | `client_id` | `PlatformCLI` |
| `SF_REDIRECT_URI` | `redirect_uri` | `http://localhost:1717/OauthRedirect` |
| `SF_LOGIN_URL` | `login_url` | `https://login.salesforce.com` (set your My Domain host if SSO requires it) |
| `SF_CLIENT_SECRET` | `client_secret` | — (only for a Connected App that requires one) |
| `SF_PROMPT` | `prompt` | `login` (always ask which account; empty reuses the browser session) |
| `SF_TOKEN_FILE` | `token_file` | `~/.config/s1am/sf_tokens.json` |

Fallback if OAuth is blocked in your org: `SF_USERNAME`, `SF_PASSWORD`, `SF_SECURITY_TOKEN`
(and `SF_DOMAIN`, default `login`).

## Prompt EAP Request Tracker

The **Prompt Security › EAP Request Tracker** page of the web UI lists every Prompt Security early-access request
from the Microsoft Forms workbook, enriched from Salesforce and cross-checked on the
SentinelOne consoles (read-only):

1. **Import form responses** — reads the Forms export (`Id` is the key; re-syncing is idempotent and never
   overwrites fields you edited in the app).
2. **Match in Salesforce** — finds each request's Salesforce account and tenant, one batched query per rule: Joe's tenant link → `1000_` tenant on
   the form → S1 account ID → contact email → email domain → company name. Picks the
   `Contract` tenant, pulls country, Customer ID and Complete/Control agent counts.
3. **Check S1 consoles** — `GET /accounts/{id}` on the matching console: is a Prompt bundle
   present, and if so the tenant name and first users.

**Export to Excel…** opens a picker before the download: choose the sheets (Summary, the old *Customer List*
layout, the full Tracker) and the content groups to include. *All details* is everything, for the team; *Just enough
to share* keeps the request basics, console / Prompt status and agent counts and leaves out contact emails,
identifiers (Customer ID, 1000_ tenant, S1 account name and ID, Prompt tenant), Prompt admins, the Salesforce account
team and the internal workflow columns (match, reasons, notes, who enabled it). Any mix can be ticked; the Summary
sheet records what was left out, the file name gets "(selected content)" when anything is, and the last choice is
remembered in the browser. API: `GET /api/eap/export?groups=basics,console,agents&sheets=summary,list,tracker`
(`GET /api/eap/export/options` lists the groups; `level=full|share` are the presets).

**Backup / Restore.** *Backup* downloads the complete tracker as one JSON file — every request, additional tenant,
history line, audit line and setting from `eap.db`, plus the custom email template — and keeps a copy in
`~/.config/s1am/backups/` (`[eap] backups_dir`). *Restore…* takes such a file, shows what it holds next to what the
tracker holds now, and on confirmation replaces everything with it; a safety copy of the current tracker is written to
the backups folder first, so a restore can itself be undone. Row ids are kept, so history and tenants stay attached;
columns a backup has that this version does not know are skipped and reported. From the shell:
`s1am eap-backup [PATH]` and `s1am eap-restore PATH` (preview) / `s1am eap-restore PATH --yes` (apply).
API: `GET /api/eap/backup[?save=1]`, `POST /api/eap/restore[?apply=1]` with the file as multipart field `file`.

Click a row for the full detail (candidates, raw form text, console data, history) and the
editable provisioning fields (tenant name, first users, notes, enabled Y/N …). The Salesforce
candidate tenants table also shows each tenant's SentinelOne account name and state, read from
its console (GET only) the first time the drawer opens and kept on the candidate.

**Blocked** — when something outside the tracker has to happen first (customer paperwork, a
console account that does not exist yet, a question out to the partner …), mark the request
*Blocked* in the provisioning details and say what is needed. It shows as a red *Blocked* badge
with that reason in the table, in the status filter and in the summary counts, and sync,
Salesforce matching and console checks leave the status alone until you *Unblock* it, which
returns the row to the automatic status. Who blocked it and when is kept on the row and in its
history. CLI: `s1am eap-block ID --reason "…"` / `s1am eap-block ID --clear`;
API: `POST /api/eap/request/ID/block` with `{"blocked": true, "reason": "…"}` or `{"blocked": false}`.

**Draft email** (drawer header, or the *Customer email* row in the provisioning details) prepares the
note to the customer once Prompt is enabled. To = the form contact; CC = Joe Kern (`email_cc`),
the super admin when different, and the Salesforce **Account Team** members whose role is in
`email_cc_roles` (default: Technical Account Owner, Customer Success = "Partner Success", Growth
Strategist, the AEs, Channel Manager). Every other active team member (PSEs…) is listed unticked.
The subject and body come from an HTML template (`Subject:` line, blank line, HTML body with bold text,
links and lists, plus `{placeholders}` such as `{company}`, `{contact_name}`, `{sf_tenant}`, `{console_url}`,
`{prompt_tenant_name}`, `{first_users}`, `{sender_name}`, `{sender_email}`; values are HTML-escaped). The
built-in one ends at "Thank you," because the mail client appends your own signature. The built-in file is
`src/s1am/eap/email_template.html`; a custom copy can be edited in the modal (saved to
`~/.config/s1am/eap_email_template.html`). The modal shows the formatted body, editable in place.

Neither the Outlook compose link nor `mailto:` can carry a formatted body, so **Open draft in Outlook**
(Outlook on the web) and **Open draft in mail app** (`mailto:`) open an unsent draft with To, CC and subject
filled in and put the formatted body on the clipboard; the modal then asks you to paste it (⌘V) into the
draft, check it and press Send there. s1am never sends. Opening a draft is written to the request's history
(who, when, To, CC, subject).

```bash
s1am eap-sync [--path FILE]          # import / refresh from the workbook
s1am eap-enrich [--ids 1,2]          # Salesforce enrichment (needs sf-check sign-in)
s1am eap-check  [--ids 1,2]          # console cross-check
s1am eap-seed "EAP - Customer List.xlsx"   # one-time: carry over Notes / Enabled / Date / By
```

Settings — `S1AM_EAP_<KEY>` env vars win over an `[eap]` section in `~/.config/s1am/config`:

| Key | Default |
|---|---|
| `form_path` | the Forms export with the highest response number in `downloads_dir` (`N-able Endpoint SecuritySentinelOne Early Access(1-53).xlsx` beats `(1-43)`; Excel `~$` lock files and browser ` (1)` copies are handled), else the copy synced to `~/Library/CloudStorage/OneDrive-N-Able,Inc/` |
| `downloads_dir` | `~/Downloads` |
| `db_path` | `~/.config/s1am/eap.db` |
| `default_count` | `-1` (unlimited) for Prompt bundles |
| `actioned_by` | the signed-in Salesforce user |
| `dry_run` | `true` |
| `email_cc` | `Joe.Kern@n-able.com` — always copied on the customer email |
| `email_cc_roles` | Account Team roles copied by default (see above) |
| `sender_name` | signature on the customer email; default the signed-in Salesforce user's display name |
| `sender_email` | signature email on the customer email; no default (set it once, e.g. `sender_email = you@n-able.com`) |

Graph mode (pulling the workbook straight from the sharing link) is implemented in
`s1am.eap.graph` but needs an Entra app registration that Conditional Access allows; the
default public client is blocked in this tenant.

## Marketplace Connectors Tracker

A read-only page that lists every account with Singularity Marketplace connectors (data ingest, SIEM, identity, threat
intel…) across all configured consoles, with a drilldown console → account → site → connector and a reverse view per
connector. Open it from **Marketplace → Marketplace Connectors** or `#marketplace`.

- Consoles are scanned in parallel; calls inside one console are sequential with a small delay and back off on HTTP 429
  (the Marketplace API allows 5 requests/s per token). A console whose token is invalid or lacks the *Singularity
  Marketplace · View* permission shows an error banner and row while the others still load.
- Results are cached in memory for 5 minutes; **Refresh** bypasses the cache. Tokens never leave the server.
- Filters: view (Accounts / Connectors / All instances), console, connector, status (enabled, disabled, has alert) and
  free text. The URL hash carries the state, so `#marketplace?console=USEA1&account=<id>` links straight to an account.
- **Export CSV** downloads the rows currently shown (same filters, applied server-side).
- Clicking an instance shows its fields plus two on-demand loads: the invocation log and the config with secrets masked.
- Set `S1AM_MP_CONSOLES=Staging,USEA1` (or `consoles = …` under `[marketplace]` in `~/.config/s1am/config`) to limit the
  scan to some consoles.

**Retention.** The "Retention (DV)" column is the Deep Visibility data retention configured on the scope. Source:
`GET /accounts` and `GET /sites` → `licenses.settings[]`, the entry whose `groupName` is `dv_retention` ("14 Days",
"30 Days", "90 Days"…). Accounts and sites each carry their own value; the API has no inherit flag, so a site value equal
to its account's is labelled *inherited* and a different one *overrides account*. Sites without a `dv_retention` entry
(seen on Staging) show "not exposed by API" with the account value for context. Data Ingest retention is only visible as
licensed add-on modules `xdr_30d_retention` … `xdr_365d_retention`, shown as "ingest add-ons: up to N d". The
per-instance Marketplace config, the account/site policy and the Swagger have no other retention field. Filter with the
Retention select (under 30 days, exact values, not exposed); the CSV carries value, days, add-ons and source.

What the API gives us (observed on the Staging console): each installed app's `scopes[]` holds one instance with
`scopeLevel` (`account`, `site` or `global`), `scopeId`, `site`/`siteId`, the actual `status` next to `desiredStatus`,
`errorLog`, `retryUntil`, creator/modifier and timestamps. The list accepts `accountIds` and `siteIds` filters;
`groupIds` is ignored. The instance `log` endpoint ignores `limit`, so the server truncates it.

## Agent counts

Two health-check pages under **Agents** query every selected console in parallel and stream the rows in as they arrive;
both end with a bold **Total** row across the consoles. Neither pages through agent records: everything comes from
`GET /agents/count` with filters.

- **Agent Count by Platform** (`s1am agent-count --all-profiles`): per console the total, the OS split (Windows,
  Windows Legacy, macOS, Linux, Other OS) and the console's *Type* filter split (Desktop, Laptop, Server, Kubernetes
  Node, Kubernetes Pod, ECS Task, Storage, Other Type). The two *Other* columns are the remainder of the total that no
  known value covers, never negative.
- **Agent Count by Version** (`s1am agent-version-count --all-profiles`): one row per agent version and OS, a column per
  console, a Total column, an *Other / Unknown OS* row when the total is not fully covered, and the total footer. The
  API has no aggregation endpoint, so each OS is walked one agent at a time (`GET /agents?limit=1&osTypes=…`
  excluding every version already seen with `agentVersionsNin`) and each version found is counted once. Expect a
  minute or two on a console with many versions; the browser waits up to ten minutes per console.

## Usage & Billing (SDL metering)

Daily usage from the SDL PowerQuery `metering` datasource, rolled up to one billable number per account and site per
month. Open **Usage & Billing** in the UI or `#usage?month=2026-10`.

**Token permission.** Each console's token needs **Metering Reports – View** (Admin and C-Level roles have it). The MGMT
API token works as the `Bearer` token for `/sdl/api/powerQuery`; set `s1_powerquery_token` in a profile to use a separate
one. A console whose token lacks the permission shows "token lacks Metering Reports – View" in the health strip and the
other consoles still load. Consoles without metering show "not enabled"; products a console does not report are skipped.

**Product config.** `src/s1am/metering/products.json` lists the billable reports: `report` (metering `report_name`),
`label`/`short`/`unit`, `rollup` (`peak` | `average` | `month_end` | `sum`), `alt_rollups` offered in the UI, and an
optional `breakdown` column (`endpoint_bundle`, `cloud_provider`, `source_name`…). `bytes_base` (1000 or 1024) drives
GB/TB display. To add a report (for example `ltdr_queries`, `enrolled_mobile_devices` or
`hyper_automate_workflow_actions_ran`) append an entry and restart; discovery (`from "reports"`) decides per console
whether it is fetched.

**Data flow.** `Sync month` (or `s1am usage-sync [--month YYYY-MM] [--consoles A,B] [--force]` from cron) fans out across
consoles, runs one aggregated query per product (`group value=sum(value) by date, account, site, state`, or `max(value)`
for daily seat snapshots) and stores daily
rows in `~/.config/s1am/usage.db`. Archived days are never re-fetched; live days are. A daily background sync of the
previous and current month runs while the web server is up (`[usage] daily_sync = false` disables it, `daily_sync_hour`
sets the hour). Scope the consoles with `S1AM_USAGE_CONSOLES=Staging` or `[usage] consoles`.

**CWS vs EPP (what the endpoint columns count).** The metering endpoint reports (`workstation_endpoints`,
`server_endpoints`, `container_hosts`) count every installed agent by its site's bundle (`endpoint_bundle` = Control /
Complete), whatever protects it — a Kubernetes node protected by CWS still shows up as a "Complete" server agent, and the
`container_hosts` report counts any agent with containerized workloads, CWS or not. Only the asset inventory knows which
agents CWS protects: `GET /xdr/assets` returns `activeCoverage` (`EPP`, `CWS`, `IDR`…) per asset, with `category`
(Server / Workstation / Container…) and `subCategory` (Virtual Machine, Container Host…). So the Usage & Billing columns are:

| Column | Source | Counts |
|---|---|---|
| Wks | metering `workstation_endpoints` | workstation agents by bundle (all EPP) |
| Srv | metering `server_endpoints` **minus** the day's CWS snapshot of the same site | EPP server agents by bundle |
| CWS Srv | inventory snapshot (`activeCoverage` CWS, category Server, not Container Host) | CWS-protected VMs / servers |
| CWS CH | inventory snapshot (`activeCoverage` CWS, sub-category Container Host) | CWS-protected Kubernetes / Docker hosts |
| CWS SL | metering `serverless_containers` | Fargate pods / tasks |

A product with `"source": "inventory"` in `products.json` is filled by a daily **inventory snapshot** instead of a metering
query: every sync of the current month reads the CWS-covered assets of each console once (one read per `coverage` value,
about 2,500 assets in 10 s on the largest console, decommissioned agents dropped) and stores one row per account, site
and sub-category for today, marked final. A product with `"subtract": [reports]` has the same-day, same-site counts of
those reports taken off its rows (off the largest bundle row, never below zero). Days before the first snapshot are shown
as metered, so the split starts the day the feature went live; the table footer says so. The metering `container_hosts`
report is no longer a column (it was mostly EPP Docker hosts).

**Rollups.** Agent and user counts default to the peak daily value (average and month-end selectable per column), CNS to
the average, Data Ingest and the Prompt usage counts to the sum (average per day, peak day and month end selectable). Rows with
any `live` day carry a *provisional* badge; the "Finalize for
billing" export is only enabled when every row is final. On the drill-down charts the live tail (today, and yesterday
until S1 publishes it) is drawn dashed.

**Prompt (AI Security) meters.** Prompt usage flows through the same metering datasource and is reported against the
S1 Account or Site that owns the Prompt tenant (`account_scope_id` / `site_scope_id`; the tenant id is not in the data,
and a standalone Prompt tenant not linked to an S1 scope reports nothing). Five reports are configured:

| Product | Report | Daily value | Per day | Per month |
|---|---|---|---|---|
| Prompt – Employees | `ai_security_employees_usage` | distinct active employees with the extension | `max` | peak |
| Prompt – AI Code Assistants | `ai_security_developers_usage` | distinct developers with the agent | `max` | peak |
| Prompt – Homegrown Apps | `ai_security_homegrown_app_calls` | API calls | `sum` | sum |
| Prompt – Agentic AI | `ai_security_agentic_ai_usage` | agentic events | `sum` | sum |
| Prompt – AI Red Teaming | `ai_security_red_teaming_usage` | executed attacks | `sum` | sum |

Seat counts are daily active counts and are never added across days (the `daily: "max"` product option makes the query
`group value=max(value) by date, …`); usage counts are summed. Day X is published on day X+1 about 15 minutes after
12:00 UTC, so the background sync now defaults to 14:00 local (`[usage] daily_sync_hour`). Seats are counted only for
employees and developers who have the extension or agent installed. The token needs **Metering Reports – View**; SDL
API keys do not work for metering.

**Prompt Security tab.** The second sub-tab of Usage & Billing (`#prompt-security?month=2026-11`) lists only the Prompt
meters and adds, per account, the **Prompt console** the tenant is hosted in, the **tenant name** and the **admins** (name
and email). Those three come from `GET /accounts/{id}` on the account's console (`promptFields`, read-only, one call per
account on a thread pool) and are cached in the `prompt_tenants` table of `usage.db`. The tab fills them by itself the
first time a month is opened; *Refresh tenant details* re-reads every listed account. The hosting console is derived from
the console's region: US MSSP partner accounts land in `uswest.prompt.security`, Canada and US customer accounts in
`useast`, EU in `eunorth`, Sydney in `apsoutheast`; the Tokyo consoles (apne1) have no entry in SentinelOne's Prompt region
table, so their rows show "—". An account whose usage comes from a site-level tenant shows "no account tenant". Rows can
be searched by tenant or admin, sorted by the new columns, and exported as CSV from the Export menu; the account drawer
shows the tenant block above the daily trend.

API facts observed on Staging: always send `endTime` (with only `startTime` the window is wrong); `endTime: "now"` is
rejected, use dates; results are capped at 1000 rows unless the query sets `| limit`; `xdr_ingested_bytes` and
`cns_workloads` carry scope ids but no names (joined from the `tenants` table); identity reports leave
`account_scope_id` empty and scope by `tenant_scope_id` / `tenant_scope_level`; data lags about two days.

Note: the older **Metering** category commands in the UI call a `metering` CLI subcommand that does not exist in this
repo; use Usage & Billing instead.

## Platform Churn (LWT-2192)

**Churn → Platform Churn** shows the churn trend across every console with an indicator of where the agents went.
It reads churn indicators from each console's activity log (`GET /activities?activityTypes=…`), stores every event
for good in `~/.config/s1am/churn.db`, and rolls them up per month, quarter or year, so the trend outlives the
console's own activity retention. Everything is read-only against SentinelOne.

Indicators live in `src/s1am/churn/indicators.json`. On by default: **97** "move to another console commanded"
(carries the target console URL), **99** "moved to another console", **51** "agent uninstalled". Available but off:
50 uninstall command, 54 user decommission, 47 auto-decommission. Disabled types are still stored, so turning one on
needs no backfill.

**Competitor indicator.** SentinelOne cannot see what replaces an uninstalled agent, so the only observable
destination is the target console of a move. Its host is classified as *internal* (one of our console profiles or a
`*-nabl*.sentinelone.net` host), *other SentinelOne console*, or *unknown*. Uninstalls show churn with no destination.

**Competitors are groups of consoles.** Like N-able, a vendor usually runs several SentinelOne consoles
(`usea1-ninjaone2`, `euce1-ninjaone`, `apse1-ninjaone`; `usea1-pax8`, `usea1-pax8-03`, `apne1-pax8`; `cw01`,
`cw04mdr`, `cw04edr`), so hosts are grouped by their tenant slug with the region prefix, trailing numbers and role
suffixes (`-mssp`, `-mdr`, `-nfr`, …) removed. Numbered consoles (`euce1-109`, `usea1-001-mssp`) are SentinelOne's
own shared consoles and form one "SentinelOne direct" group; `swprd*` and `nabl*` fold into N-able. Known vendors
and extra slugs live under `vendors` in `indicators.json`. The **Competitors** tab lists one row per group with
its consoles underneath: editing the group renames every console in it, "Edit console" gives one host its own
label or moves it to another group (a new key creates a group), and "Follow group" drops that override. Labels
edited before grouping existed become the group's label. The trend chart has a **By competitor** stack, account
rows show one chip per competitor, and the Excel export gains a Competitors sheet. Edits survive re-syncs.

Counting rules: a device counts once per period and once per indicator (the device key is the agent ID); the
Devices tab and the device export keep only the most recent record per device, as the ticket asks. Accounts carry the
console's `salesforceId`; Salesforce names are filled in when a Salesforce session is cached (venv interpreter).

Sync is incremental (`createdAt__gt` from the last stored event minus six hours, keyed on the activity id), parallel
across consoles, 1000 rows per page with a quarter-second pause and back-off on 429. A daily pull runs at 05:00 while
the web server is up (`[churn] daily_sync = false` disables it, `daily_sync_hour` moves it); `s1am churn-sync` does
the same for cron. The first sync of a console reaches back `[churn] backfill_days` (default 365); `[churn] consoles`
or `S1AM_CHURN_CONSOLES` narrows the console list.

Exports: CSV of devices (latest record each, with accountId / groupId / siteId / agentId / uuid / console URL /
account name / description / user), accounts, or the trend per period; or one Excel workbook with Trend, Accounts,
Competitors, Destinations and Devices sheets. Deep links: `#churn?months=24&granularity=quarter&destination=competitor&account=CODE:ID`.

## Prompt Tenants Management

Sidebar **Prompt Security → Prompt Tenants Management**. Works with Prompt Security's REST API
(`docs/prompt-security-openapi.json`): list an MSSP's customer tenants and their licenses, manage each tenant's
users (list, add, change role, remove), add or remove one user across many tenants at once, and manage Employees
policies. Tabs: Tenants · Users · Bulk actions · Policies · Settings.

**How calls flow.** The browser only talks to the portal (`/api/prompt/*`). The portal adds
`Authorization: Api <psk_key>` and, when a customer tenant is picked in the header, `x-ps-target-tenant: <id>`.
That header is never sent on the two MSSP endpoints (`/api/tenants/child-tenants` and `…/licenses`). Upstream
status codes pass through unchanged; errors come back as `{status, message}`. Each upstream call has a 5 s connect
and 30 s read timeout. Bulk jobs run at most 5 tenants at a time, and one tenant failing never stops the others.

**Setup.** Open the Settings tab and add a key: a label, the `psk_…` key (Prompt Security → Platform Settings →
API Keys) and the console URL (default `https://uswest.prompt.security`; it must be an `https://…prompt.security`
address). "Test connection" calls `GET /api/tenants/child-tenants?pageSize=1` and says whether the key is an MSSP
key (customer tenants come back) or a plain tenant key. User management needs an **Admin** key; policy changes need
**Editor** or **Admin**; reading tenants, licenses and policies works with any role.

| What | Where | Notes |
|---|---|---|
| API keys | `~/.config/s1am/prompt_keys.json` | Mode 0600, written atomically, like the portal's other secrets (no encryption at rest, the same as `~/.config/s1am/config`). Override with `S1AM_PROMPT_KEYS_PATH`. Only the last 4 characters are ever sent to the browser; keys are never logged. |
| Audit trail | `~/.config/s1am/prompt.db` (table `audit`) | One row per create, update or delete (including bulk, and key changes): when, who (`[eap] actioned_by`, else the Salesforce identity, else the OS user), key label, tenant, action, target, HTTP status, result. Request bodies are hashed, never stored. Override with `S1AM_PROMPT_DB_PATH`. The last 50 rows show in Settings. |
| Test-only host override | `S1AM_PROMPT_ALLOW_ANY_HOST=1` | Lets the console URL be any https host, or http on localhost, for a local fake server. Never set it in normal use. |

**Behaviour worth knowing**
- Creating a user returns 201 when they were added and 200 when they were already in the tenant (left unchanged); the page says which.
- Removing a user removes them from that tenant only; they keep their other tenants. The portal sends the email in the DELETE body, as the API requires.
- Bulk remove first looks the user up in every tenant (Found / Not present), needs the preview, then a typed `REMOVE`. Results can be retried (failed rows only) and exported to CSV.
- Updating a policy **replaces the whole policy**: detectors left out are removed and settings the API doesn't show are reset. The page asks for confirmation. A policy has no effect until a Security Rule uses it (set in the Prompt Security console). Deleting the last Employees policy, or one a Security Rule uses, returns 409 with Prompt Security's message.
- Child-tenant pages are at most 50 rows (the API's maximum).

## Agent Release Publisher

Agents › Latest GA Versions has an **Agent releases** card (and a **Publish** button on each OS cell of the Staging
row). For one OS and version it:

1. finds the package(s) in **Global scope on the Staging console** (`GET update/agent/packages`; account and site
   packages are ignored) and downloads each with `GET update/agent/download/{package_id}` (no site id; SentinelOne
   allows 2 downloads a minute per token, so a 429 waits);
2. checks each file against SentinelOne's SHA-1 and size while it streams to disk, and computes SHA-256 for the
   tickets. A mismatch deletes the file and stops;
3. uploads to OneDrive / SharePoint in 10 MiB chunks (an upload session; 429 and 5xx are retried with Retry-After),
   creating `<base_path>/<version>/<OS>/` as needed, and skips a file that is already there with the same
   QuickXorHash. It then makes view-only, organisation-wide links for the folder and each file;
4. drafts the tickets and shows them, including every extra field the rules set. **Nothing is created in Jira until you click Approve**;
5. on Approve: the original issue in **EDR**, the dependency issue in **LWT** (same title, e.g. `Agent MacOS - 26.1.3.8805`, and description), the
   **ITSM** request (JSM), both linked so they **block** the original, and a comment on the original listing the
   LWT and ITSM keys.

Each release is one row in `~/.config/s1am/releases.db` with `UNIQUE (os, version)`, so the same release cannot
make tickets twice; EDR and LWT are also searched for the exact summary before anything is created. Every step is
stored before the next starts: **Retry** on a failed release continues from the failed step (a finished upload is
not repeated; a ticket key that was stored is not created again; a create whose answer was lost is found by its
summary instead of being made twice). Downloads go to `~/.config/s1am/release_work/` and are deleted after the
upload. The audit table in the same database records who clicked Publish and Approve and every key created.

### Connect Jira & OneDrive (setup screen)

The easiest way to set everything up: **Agents › Latest GA Versions › Agent releases › Connect Jira & OneDrive**. Four
steps: pick the Staging console; enter the Jira site, email, API token, projects, link type, service desk and request
type, then **Test connection** (read-only: sign-in, both projects and their required fields, the link type, the request
type and its required fields); enter the Entra tenant ID, client ID and secret and paste the OneDrive/SharePoint folder
address (or a sharing link to it), then **Test connection** (read-only: sign-in, library, base folder). **Check write
access** creates one empty test folder there and deletes it again. Each step is saved as you go.

The token and the client secret are written only to `~/.config/s1am/.env` (owner-only, outside the repository), are
never sent back to the page (it shows "saved"), never logged and never stored in the database. A value already set in
this computer's environment is shown as such and cannot be changed from the screen. Everything else goes to the
sections below in `~/.config/s1am/config`.

### Settings

Secrets, only as environment variables or in a local `.env` (repository root or `~/.config/s1am/.env`; `.env` is
gitignored and never committed). They are never logged, stored in the database, or written into tickets:

| Variable | What |
|---|---|
| `GRAPH_TENANT_ID` | Entra tenant (directory) ID |
| `GRAPH_CLIENT_ID` | Application (client) ID of the app registration |
| `GRAPH_CLIENT_SECRET` | A client secret of that app |
| `JIRA_EMAIL` | The Atlassian account the tickets are created as |
| `JIRA_API_TOKEN` | An API token of that account |

Everything else goes in `~/.config/s1am/config`:

```ini
[release]
console = Staging                  ; the Staging console profile (its URL must say "staging")

[graph]
site = contoso.sharepoint.com:/sites/IT   ; or a site id
drive = Documents                  ; the document library
base_path = SentinelOne/Agent releases
; drive_id = b!...                 ; optional: skips the site and library lookup

[jira]
base_url = https://n-able.atlassian.net
edr_project = EDR
lwt_project = LWT
issue_type = Task                  ; fallback; the rules table sets EDR = Task, LWT = Story
link_type = Blocks                 ; exists on the site: "blocks" / "is blocked by"
service_desk_id = 1                ; portal 1, as used for the last upload request (IOSYSOPS-16228)
request_type_id = 161              ; the request type that request used (confirmed 2026-12-21)
; labels = agent-release           ; optional, comma separated
```

Found in Jira on 2026-12-21 (read-only) and put in the default rules table:

- EDR and LWT both **require Work Classification** (`customfield_18333`) to create a Task or Story; the rules set it
  to **Release Prep** (`23255`), as on the past LWT agent tickets.
- Past LWT agent tickets ("Agent MacOS - 26.1.3.8805", LWT-2514) are **Stories** under epic **LWT-2151** (LWT EDR
  Features). The rules create the LWT ticket the same way.
- The upload request IOSYSOPS-16228 ("Upload latest agent to SiS folder - MacOS 26.1.2.8763") came from portal 1,
  request type 161, with **BaTS - Application / System** (`customfield_16098`) = **SentinelOne** (`44890`). The JSM
  mapping sends the same, with the same summary wording.
- Ticket titles follow the past LWT wording, `Agent MacOS - 26.1.3.8805` (confirmed 2026-12-21): `summary_template`
  and each OS's `title_name` in the rules table.
- The SIS folders named in those tickets: `https://sis.n-able.com/SentinelOne/` and `https://sis.n-able.com/SentinelOne/LWT/`.

The per-OS rules are a table you can change without touching code: `~/.config/s1am/release_rules.json` (created from
`src/s1am/agent_release/default_rules.json` the first time). For each OS: its label, which files to take (matched on
package fields such as `osArch` and `fileExtension`) and the upload destinations listed in the tickets. Windows and
macOS: the SIS folder under SentinelOne and the LWT folder; Linux: the SIS folder only. `path_template` sets the
OneDrive layout (default `{base}/{version}/{os}`) and `jsm_fields` maps the JSM request fields (placeholders:
`{summary}`, `{description_text}`, `{version}`, `{os}`, `{destinations}`, `{folder_link}`).

### OneDrive without an app registration (synced folder)

If you cannot create an Entra app registration, choose **Synced OneDrive folder on this Mac** in the OneDrive step.
The publisher then copies each verified installer into a folder inside the OneDrive folder that the OneDrive app syncs
(for example `~/Library/CloudStorage/OneDrive-N-Able,Inc/SentinelOne/Agent releases/<version>/<OS>/`), checks the
copy's SHA-256, and the OneDrive app uploads it. No tenant ID, client ID or secret is needed.

1. In Finder (or OneDrive on the web), create the base folder, e.g. `SentinelOne/Agent releases`.
2. Share it once: **Share › Copy link**, people in your organisation, **can view**. Paste that link in the setup screen.
3. **Test** checks the folder is inside a synced OneDrive folder, that you can write there, and that the link is a
   OneDrive/SharePoint link. **Check write access** writes one small file, `s1am write check.txt`, and leaves it so you can see it reach OneDrive on the web (delete it any time; the next check overwrites it).

The tickets carry that folder link (the version and OS subfolders inherit its sharing) instead of a link per file.
The files reach OneDrive when the OneDrive app has synced them, so keep it running until it shows them as uploaded.
Settings: `[graph] mode = local`, `local_path`, `share_link`.

### Entra app (Microsoft Graph)

1. Entra admin center › App registrations › New registration (single tenant, no redirect URI).
2. API permissions › Add › Microsoft Graph › **Application** › `Sites.Selected` › Grant admin consent. This alone
   gives access to no site.
3. Grant the app write access to the one site (an admin does this once, with Graph Explorer or PowerShell):
   `POST https://graph.microsoft.com/v1.0/sites/{site-id}/permissions` with
   `{"roles": ["write"], "grantedToIdentities": [{"application": {"id": "<client id>", "displayName": "s1am release publisher"}}]}`.
4. Certificates & secrets › New client secret. Put the tenant id, client id and secret in `.env`.
   Conditional Access for workload identities can still block the app: if sign-in fails, ask IT to check it.

### Jira token

Sign in as the account that should create the tickets, open https://id.atlassian.com/manage-profile/security/api-tokens,
create a token and put it and the account's email in `.env`. The account needs Create issues and Link issues in EDR
and LWT, and must be able to raise the request type in the service desk. `service_desk_id` and `request_type_id` are
in the JSM portal URL, or from `GET /rest/servicedeskapi/servicedesk` and `.../servicedesk/{id}/requesttype`.

### Run it locally

Fill in `.env` and the config sections above, start the web UI (`./scripts/start.sh`), open Agents › Latest GA
Versions, pick an OS and version in **Agent releases** (or click **Publish** in the Staging row) and follow the
progress. Review the preview, then **Approve**. The card says which settings are missing until everything is set.
Tests: `PYTHONPATH=src pytest tests/test_release.py` (SentinelOne, Graph and Jira are all mocked).

## Build A Standalone App (shareable)

Build a standalone binary with PyInstaller:

```bash
./scripts/build_standalone.sh
```

This generates a share-ready folder at `release/` with:
- `s1am` (standalone executable)
- `README.md`
- `.env.example` (placeholders only)
- `QUICKSTART.txt`

The binary carries `src/s1am/shared_consoles.json` (console names and Base URLs, never tokens), so
`s1am --profile USEA1 …` knows the console's URL; each user adds their own token (`S1_API_TOKEN` or their
`~/.config/s1am/config`). Rebuild after the shared list changes.

Security guidance for sharing:
- Never include a real `.env` file when sharing.
- Do not hardcode tokens in scripts.
- Token can be entered at runtime (hidden prompt) so it is not saved to files.
