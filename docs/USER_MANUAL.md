# s1am user manual

<!-- Generated from src/s1am/components/help_content.py by `python -m s1am.components.help`. Edit that file, not this one. -->

This manual covers every page of the s1am web UI. Your copy may show fewer pages: only the Accounts pages are on by default, and the others are switched on from the command line (see [Features: which pages are shown](#features-which-pages-are-shown)). The same text is in the app: click **?** in the top bar or next to a page title.

## Contents

- [Getting started](#getting-started)
- [Consoles and credentials](#consoles-and-credentials)
- [Finding your way around](#finding-your-way-around)
- [Tables, results and downloads](#tables-results-and-downloads)
- [My preferences](#my-preferences)
- [Data, privacy and safety](#data-privacy-and-safety)
- [Features: which pages are shown](#features-which-pages-are-shown)
- Accounts: [Accounts](#accounts), [Settings Filter](#settings-filter), [Edit Account](#edit-account), [Console SKUs & Modules](#console-skus--modules), [Bulk lookup (Excel/CSV)](#bulk-lookup-excelcsv)
- Sites: [List Sites](#list-sites), [Sites with Data Ingest & Retention](#sites-with-data-ingest--retention)
- Agents: [List Agents](#list-agents), [Agent Count by Platform](#agent-count-by-platform), [Agent Count by Version](#agent-count-by-version), [Export Agent Passphrases](#export-agent-passphrases), [Latest Agent Versions](#latest-agent-versions), [Latest GA Versions](#latest-ga-versions)
- Agent releases: [Agent releases (on Latest GA Versions)](#agent-releases-on-latest-ga-versions)
- Prompt Security: [EAP Request Tracker](#eap-request-tracker), [Prompt Tenants Management](#prompt-tenants-management)
- Marketplace: [Marketplace Connectors](#marketplace-connectors)
- Usage & Billing: [Usage & Billing](#usage--billing), [Prompt Security (Usage & Billing tab)](#prompt-security-usage--billing-tab)
- Churn: [Platform Churn](#platform-churn)
- XDR / Data Lake: [Third-Party Data Ingest Check](#third-party-data-ingest-check)
- Advanced: [Raw API Call](#raw-api-call)

## Getting started

s1am runs on your own computer: a small web server plus a browser page at http://127.0.0.1:5173. You start it from a terminal in the project folder, add at least one SentinelOne console with its API token, and then pick pages from the sidebar or the Home page.

**Before you start:** A Mac or Windows PC with an internet connection, and a SentinelOne MGMT API token for each console you want to use. Python is installed by the start script if it is missing (Mac: the official python.org installer, after you agree and enter your password; Windows: winget, for your user only). No Homebrew, Xcode or administrator rights on Windows are needed.

**Steps**

1. Get the code: on GitHub, Code > Download ZIP and unzip it (or git clone the repository).
2. Start it: double-click Start s1am.command (Mac; from a ZIP the first time right-click > Open) or Start s1am.bat (Windows). In a terminal: ./scripts/start.sh (Mac) or scripts\start.bat (Windows).
3. The first run sets everything up: if no Python 3.11+ is found it offers to install one (answer Y), then it creates the .venv folder and installs the packages. This takes a few minutes once; later starts take seconds.
4. Your browser opens at http://127.0.0.1:5173. If it does not, open that address yourself. Use --port 8080 for another port and --no-browser to skip opening the browser.
5. If no token is saved yet, the Credentials dialog opens by itself. The Console picker already lists the team's consoles (from src/s1am/shared_consoles.json in the repo); the ones you have no token for say (add your token).
6. Choose your console in the dialog's Console list (or the Console picker in the top bar). Its Base URL fills in: paste your own MGMT API token and click Save. Repeat for each console you use. Your token is saved on your computer only; other people using the repo add their own.
7. A console that is not listed: click the + (Add console) button next to the Console picker, fill in Console Name (for example USEA1), Base URL (https://your-tenant.sentinelone.net) and your MGMT API Token, leave Auth Prefix as APIToken, and click Add Console.
8. Check the MGMT chip in the top bar: a lit dot means the active console has a token. Pages that need a token you do not have are greyed out on Home.
9. Pick a page from the sidebar or the Home page and click Run (or use the page's own buttons).
10. To stop the portal: Ctrl+C in its window, or ./scripts/stop.sh (Mac) / scripts\stop.bat (Windows) in the project folder. It refuses while a usage or churn sync is running unless you add --force.

**On the screen**

| Element | What it does |
|---|---|
| Start s1am.command / Start s1am.bat | Double-click launchers in the project folder for Mac and Windows. They run the start script below. |
| ./scripts/start.sh (Mac) / scripts\start.bat (Windows) | Starts the portal, setting it up on the first run (Python if missing, .venv, packages). Options: --port PORT, --no-browser, --no-reload, --features NAMES. |
| ./scripts/stop.sh (Mac) / scripts\stop.bat (Windows) | Stops the portal started from this folder: the reload watcher, the server (with the usage and churn schedulers inside it) and any command the page is still running. Options: --port PORT, --force. |
| http://127.0.0.1:5173 | The page address. Only 127.0.0.1, localhost and [::1] work; any other host name is refused. |
| Version badge (v...) | Next to the s1am name in the top bar; shows the version you are running. |
| s1am name / logo | Click it to go back to the Home page. |
| Features | Which pages appear is set from the command line only. Out of the box only the Accounts pages show. ./scripts/features.sh shows the choices; ./scripts/features.sh enable agents churn (or all) switches more on; disable and reset switch them off. ./scripts/start.sh --features agents,churn shows them for one run only. |
| Live reload | Changes to the code are picked up without a restart: refresh the browser for page changes; the server restarts itself for Python changes, waiting until nothing is running. |

**Data:** Starting the portal reads ~/.config/s1am/config (your consoles) and creates ~/.config/s1am/web_secret.key on the first run. It changes nothing in SentinelOne by itself. The feature choice is kept in ~/.config/s1am/features.json, written only by ./scripts/features.sh (python -m s1am features).

**Command line:** `python run_web.py [--port 8080] [--no-browser] [--no-reload] [--features NAMES]; ./scripts/features.sh list|enable|disable|reset [names]; python -m s1am --profile USEA1 list-accounts`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
./scripts/start.sh
./scripts/start.sh --port 8080 --no-browser
./scripts/stop.sh
./scripts/features.sh
scripts\start.bat
scripts\stop.bat
scripts\features.bat
```

**Tips**

- Hidden features keep their data: switching a feature off only hides its pages.
- After pulling a new version, refresh any open portal tab so the page matches the server.
- Every page has its own link (for example http://127.0.0.1:5173/#accounts), which you can bookmark.

## Consoles and credentials

Every SentinelOne command runs against the console chosen in the Console picker in the top bar. A console is a name and a base URL, shared with everyone using the repo through src/s1am/shared_consoles.json, plus your own token, saved on your computer only. Use the top bar to switch, add and rename consoles, and the Credentials dialog to set tokens for the active console.

**Before you start:** A MGMT API token for each SentinelOne console you want to use. That one token is all s1am needs: usage metering and data-lake (PowerQuery) queries use it too.

**Steps**

1. To use a listed console for the first time: pick it in the Console picker (it says (add your token)), paste your own token in the Credentials dialog that opens, and click Save.
2. To add a console: click + next to the Console picker, enter Console Name, Base URL, MGMT API Token and Auth Prefix, and click Add Console. With Share ticked (the default) the name, Base URL and prefix, never the token, are added to src/s1am/shared_consoles.json; commit that file so the rest of the team sees the console.
3. To switch: pick a console in the Console picker. Commands, the Accounts table and Edit Account then use that console. If the console has no token at all, the Credentials dialog opens.
4. To give a console a friendlier name: click the pencil (Rename consoles), type a name next to each profile ID and click Save Names. Leave a name blank to show the profile ID.
5. To open the console itself in SentinelOne: click the arrow button next to the picker.
6. To set or replace the active console's token: click Credentials in the top bar, paste the token and click Save. It is saved on this computer and cannot be shown again.

**On the screen**

| Element | What it does |
|---|---|
| Console picker | The active console. Hover to see its URL. Every single-console command runs against it. |
| Open console (arrow button) | Opens the active console's own web address in a new browser tab. Shown only when the console has a URL. |
| + (Add console) | Opens the Add Console dialog. |
| Add Console dialog | Console Name (letters, digits, - _ . only, no spaces, up to 40 characters; names such as salesforce, eap, usage, churn, web, marketplace and default are reserved), Base URL (must be https; a non-sentinelone.net address gets a warning), MGMT API Token (optional, can be added later), Auth Prefix (default APIToken). Share the name and Base URL (on by default): also adds the name, URL and prefix, never the token, to the repo's src/s1am/shared_consoles.json. Saves the console and your token to ~/.config/s1am/config. |
| (add your token) in the Console picker | A console from the shared list that you have no token for yet. Picking it opens the Credentials dialog to add yours. |
| Pencil (Rename consoles) | Opens Rename Consoles: a display name per profile ID. Saved in ~/.config/s1am/web_labels.json. The profile ID itself does not change. |
| MGMT chip | Dot lit when the active console has a MGMT API token; reads MGMT - no token otherwise. Accounts, Sites, Agents and Advanced commands use this token. |
| Credentials (key button) | Opens the Credentials dialog for the active console. Also reachable from Preferences > API credentials. |
| Credentials dialog: Console | Every listed console with its address and whether you have a token saved for it ((add your token) or ✓ token saved). Choosing one makes it the active console, in the top bar too, and fills in its Base URL. |
| Credentials dialog: Base URL | Required. The console address the tokens below belong to. |
| Credentials dialog: MGMT API Token | Write-only. Under the field it says whether a token is saved (Token saved on this computer, or set by the S1_API_TOKEN environment variable), never the token itself. Paste a new token to replace it; leave it blank to keep it. |
| Credentials dialog: Auth Prefix | Text put in front of the token in the Authorization header; APIToken by default. |
| Save / Cancel | Save writes the Base URL, token and Auth Prefix to the active console's profile in ~/.config/s1am/config and clears the token field. Cancel closes without changes. |
| Greyed page or disabled Run | Hover to see why: no console picked, no credentials saved for the console, or no MGMT token. |

**Data:** The team's console names, Base URLs and auth prefixes are in the repo, in src/s1am/shared_consoles.json; it never holds a token. Your own console settings and tokens are written to ~/.config/s1am/config (one section per console with s1_base_url, s1_api_token, s1_auth_prefix), owner-only. The Credentials dialog saves to the same profile. Tokens are write-only: once saved they are never sent to the browser, never kept in the browser cookie, never written to a log and never shown again, in any screen or download; the only place they are sent is the console itself, with each API call. On macOS and Linux the file is readable by your user account only (s1am resets it to that at every start); on Windows it sits in your user profile. Display names go to ~/.config/s1am/web_labels.json. Tokens are never sent back to the page. Where tokens are found, in order: environment variables (S1_BASE_URL, S1_API_TOKEN, S1_AUTH_PREFIX), then the console's section in the config file.

**Command line:** `python -m s1am --profile USEA1 <command> uses the console saved as [USEA1] in ~/.config/s1am/config; without --profile the CLI uses the S1_* environment variables and asks for the token if none is set.`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 list-accounts --limit 5
```

**Tips**

- A Base URL typed in Credentials for a different host never borrows the saved token: type that console's token too.
- Switching console clears whatever you typed in Credentials for the previous one.
- Pages that query several consoles at once (with an All Consoles box) use each console's saved token from the config file, not the active console.

## Finding your way around

Pages are grouped into categories in the sidebar. Home lists every page with a search box, the Find a page palette (Cmd+K or Ctrl+K) jumps to a page by name, and each category you open stays as a workspace tab under the top bar so it keeps loading while you look elsewhere.

**Before you start:** Nothing.

**Steps**

1. Click a category in the sidebar to open its first page, or click Home and pick a page from the directory.
2. Type in Search for pages... on Home to narrow the list by name, category or description.
3. Press Cmd+K (Ctrl+K on Windows), type part of a page name, use the arrow keys and press Enter.
4. Use the page tabs under the page title to switch between the pages of one category.
5. Switch between open categories with the workspace tabs, or press Option+1 to Option+9 (Alt on Windows); Option+0 goes to Home and Option+W closes the current tab.

**On the screen**

| Element | What it does |
|---|---|
| Sidebar toggle (three lines, top left) | Collapses the sidebar to icons or expands it again. The choice is remembered in this browser; without a choice it collapses on windows narrower than 900 px. |
| Find a page (Cmd+K) | Top of the sidebar. Opens the palette. |
| Find a page palette | Type to filter (up to 40 matches); Up/Down to move, Enter to open, Escape to close. |
| Home | The page directory: every page grouped by category. A greyed page needs a token the active console does not have; hover for which one. |
| Search for pages... | Filters the Home directory as you type. Shows No page matches. when nothing fits. |
| Sidebar categories | Accounts, Sites, Agents, Prompt Security, Marketplace, Usage & Billing, Churn, XDR / Data Lake, Advanced (only those switched on). Clicking one focuses its open tab or opens a new one. |
| Preferences (bottom of the sidebar) | Opens My preferences. |
| Page title and back arrow | The category name; the arrow goes back to Home. |
| Page tabs | One tab per page in the category. Hover a tab for its description. Arrow buttons scroll the tabs when they do not fit. |
| Workspace tabs | One tab per category you opened, under the top bar; Home is pinned first. The tab shows the current page as a small sub-label. A pulsing dot means it is still loading in the background. |
| + (New tab) | At the end of the workspace tabs; opens the Find a page palette. |
| Tab close (x) / middle-click / Option+W | Closes a workspace tab. |
| Tab right-click menu | Close, Close others, Close tabs to the right. |
| Option+0 ... Option+9 | Option+0 goes to Home; Option+1 to Option+9 jump to the first nine workspace tabs. |
| Escape | Closes the top dialog, drawer, menu or the palette. |

**Data:** Reads nothing outside this computer. Open tabs, the active tab and the sidebar width are remembered in this browser's local storage (s1amTabs, s1amNav). The address bar shows the active page as #page-id so you can bookmark or share the link with someone running their own portal.

**Tips**

- Each workspace tab keeps its filters, sort, drawers, scroll position, form values and last result, so you can leave a slow page loading and work elsewhere.
- Open tabs come back on your next visit; their data loads when you first show them.
- The console picker is shared by all tabs: the Accounts table and Edit Account reload for the new console when you next show them.
- Old links to retired pages (such as #list-accounts) open the page that replaced them.

## Tables, results and downloads

Every table can show or hide columns and resize them, and the choices are remembered. Simple command pages share one layout: a form with a Run button and a results card that shows the answer as a table, JSON or raw text, with Copy and Download.

**Before you start:** Depends on the page: hover a disabled Run button to see what is missing.

**Steps**

1. Fill in the form fields (fields marked * are required) and click Run, or press Cmd+Enter (Ctrl+Enter).
2. Wait for the result: the time taken shows next to the status badge.
3. Switch between the Table, Json and Raw tabs of the result.
4. Click Choose columns (the grid icon above a table) to hide or show columns; Show all brings them all back.
5. Drag the edge of a column header to resize it; double-click the edge to give it back its automatic width.
6. Click Copy to put the current view on the clipboard, or Download to save it as a file.

**On the screen**

| Element | What it does |
|---|---|
| Requires ... (top right of the form) | Whether the command needs the MGMT token, or why it cannot run now. |
| Search / Limit / Fetch all pages | On list commands: filter by name, the number of items per page, and follow every page of results instead of the first. |
| Display As | Which result view opens first: table, json or csv. |
| Columns (comma-separated) | Ask the API for only these fields, for example id,name,state; the table shows them in the order typed. |
| All Consoles / console list | On multi-console pages: tick All Consoles or single consoles. Results stream in console by console, each using its own saved token. |
| File drop | On upload pages: drop an .xlsx, .xls or .csv file or click to browse. |
| Run | Runs the command. Disabled while it runs or when a token or field is missing. A command stops after 180 seconds. |
| Status badge | Success, Error, or Dry Run when the command only previewed a change. |
| $ s1am ... line | The equivalent CLI command for what just ran. |
| Table / Json / Raw / Error tabs | Table shows rows with a row count (and a hint to use Columns when there are more than 8 columns); long cells are cut at 80 characters with the full text on hover. Json shows the full answer. Raw shows the command's text output. Error shows what went wrong. |
| Copy | Copies the current view: table as tab-separated text, JSON or raw text. |
| Download | Saves the current view as s1am-<page>.csv, .json or .txt. On Latest Agent Versions it becomes Export Excel. |
| Choose columns | Grid icon above any table with at least 3 named columns. Tick or untick columns, Show all to reset. It never hides the last visible column. Exports are not affected. |
| Column resize handle | Right edge of each header cell: drag to resize, double-click to reset. |
| Sorting | On the Accounts, Settings Filter, Usage, Churn and Latest Agent Versions tables, click a column header to sort; click again to reverse (an arrow shows the order). |
| Export buttons | Pages with their own tables have their own Export / Export CSV / Export Excel buttons; they export the rows currently shown. |

**Data:** Run calls the page's service (usually the active SentinelOne console) through the local server. Copy and Download stay on this computer. Column choices and widths are kept in this browser's local storage (s1amColsHidden, s1amColWidths); the Accounts and Settings Filter tables keep their own column settings.

**Command line:** `Every Run shows its CLI line; for example python -m s1am --profile USEA1 list-sites --all --columns id,name,state`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 list-sites --all --columns id,name,state
```

**Tips**

- A run that finishes while you are on another tab lands in the tab it was started from.
- Spreadsheet exports keep text that starts with = + or @ as plain text, so it is never run as a formula; CSV exports put a ' in front of it.
- If a list is cut short, tick Fetch all pages.

## My preferences

The My preferences dialog holds the display settings for this browser. Changes apply at once.

**Before you start:** Nothing.

**Steps**

1. Click the gear in the top bar, or Preferences at the bottom of the sidebar.
2. Choose Light theme or Dark theme.
3. Click Close (or press Escape).

**On the screen**

| Element | What it does |
|---|---|
| Theme: Light theme / Dark theme | Switches the colours at once. Dark is the default. Adding ?theme=light or ?theme=dark to the address does the same. |
| Landing page | Shows Command hub: the portal always opens on Home (or on the page in the link or your last open tab). It is not a setting you can change. |
| API credentials: Open... | Closes Preferences and opens the Credentials dialog for the active console. |
| Reset display settings | Goes back to the dark theme and forgets the width you gave the EAP tracker drawer. It does not reset column choices, column widths or open tabs. |
| Close / x | Closes the dialog. |

**Data:** Stored only in this browser's local storage (s1amTheme, eapDrawerWidth). Nothing is sent anywhere. Another browser or computer has its own preferences.

**Tips**

- To get all columns back on a table, use Show all in its Choose columns menu.

## Data, privacy and safety

s1am runs on your computer only and keeps its data in ~/.config/s1am. It talks only to the services the page you use needs, and it guards SentinelOne account changes with a dry run by default and a confirmation before any real write.

**Before you start:** Nothing.

**Steps**

1. Keep the ~/.config/s1am folder private: it holds your console tokens and other keys. s1am makes the token files readable by your user account only at every start (macOS/Linux), and never shows a saved token again.
2. Use the dry run first on pages that change things, and read the payload it shows.
3. Account edits are a dry run until you untick Dry run and confirm; check which console you are on first.

**On the screen**

| Element | What it does |
|---|---|
| ~/.config/s1am/config | Your consoles (base URL, MGMT token, auth prefix per console) and settings sections such as [salesforce], [eap], [usage], [churn], [web], [release], [graph], [jira]. Owner-only. |
| ~/.config/s1am/web_secret.key | Random key that signs the browser session cookie. Created on first start, owner-only. |
| ~/.config/s1am/web_labels.json | Console display names from Rename Consoles. |
| ~/.config/s1am/features.json | Which features (pages) are switched on; written by ./scripts/features.sh (python -m s1am features). |
| ~/.config/s1am/.env | Jira and Microsoft secrets saved from the Agent releases Connect dialog. Owner-only, never shown again. |
| ~/.config/s1am/usage.db, scheduler_state.json | Usage & Billing metering data, and the day the daily usage and churn syncs last ran. |
| ~/.config/s1am/churn.db | Platform Churn activity history. |
| ~/.config/s1am/eap.db, backups/, eap_email_template.html | Prompt EAP tracker data and audit lines (also the audit of real SentinelOne writes), its JSON backups, and a custom email template if you edited it. |
| ~/.config/s1am/sf_tokens.json, msgraph_token_cache.json | Salesforce and Microsoft sign-in tokens, so later syncs do not ask again. |
| ~/.config/s1am/prompt_keys.json, prompt.db | Prompt Security API keys (owner-only) and the Prompt Tenants audit. |
| ~/.config/s1am/releases.db, release_rules.json, release_work/ | Agent Release Publisher: releases and audit, per-OS rules, and downloaded packages. |
| Session cookie | Holds only which console is active, signed with web_secret.key. No token is ever put in it; a cookie from an older version that held one is cleaned on the next request. |
| Loopback only | The server answers only to 127.0.0.1, localhost or [::1]; any other host name gets 403. It will not start on another address unless S1AM_ALLOW_REMOTE=1 is set. |
| X-S1AM header guard | Every change request (POST, PUT, PATCH, DELETE) must carry the header X-S1AM: 1. The page adds it; other web sites cannot, so they cannot drive the portal. |
| Dry run by default | Edit Account saves, new accounts and account policy changes are a dry run by default: they check the change and show the payload but write nothing. Untick Dry run to write for real, on any console; the page asks you to confirm first, naming the console. Each real write is recorded in the audit table, with the payload hashed. (Agent releases are different: packages are taken from the Staging console only.) |
| Other writes | Raw API Call sends exactly what you type; tick its Dry Run box to only preview. Other pages that write (Prompt Tenants, EAP provisioning, Agent releases) have their own dry run or Approve step. |

**Data:** Nothing leaves this computer except calls to the services the page you use needs: your SentinelOne consoles (MGMT API and PowerQuery), and, on their pages only, Salesforce, Microsoft (Forms workbook, OneDrive), Prompt Security and Jira. Tokens are never sent back to the page or written to logs; the page only gets console URLs. Error messages show file paths relative to your home folder. Pages in the browser store only display choices in local storage.

**Command line:** `The CLI uses the same ~/.config/s1am files; python -m s1am raw METHOD PATH --dry-run previews a write.`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
ls -l ~/.config/s1am
PYTHONPATH=src python -m s1am --profile USEA1 raw GET accounts --param limit=1 --dry-run
```

**Tips**

- A script that calls the local API directly must send the X-S1AM: 1 header on every change request.
- Switching a feature off hides its pages but keeps all of its data in ~/.config/s1am.
- Raw API Call accepts a full URL only on the active console's own host.

## Features: which pages are shown

This copy of s1am shows only the Accounts pages unless more features are switched on. Features are switched on or off only from the command line, on the computer that runs s1am; the web UI can show the list but cannot change it.

**Before you start:** A terminal in the s1am folder (the same place you run ./scripts/start.sh), after s1am has been started once so its virtualenv exists.

**Steps**

1. Open a terminal in the s1am folder.
2. Copy and run one of the Examples below: see what is on, enable or disable features, or reset to Accounts only. ./scripts/features.sh (Mac) and scripts\features.bat (Windows) need nothing activated first.
3. Refresh the browser. No restart is needed.
4. To try features for one run only, without saving the choice, start s1am with --features (last examples).

**On the screen**

| Element | What it does |
|---|---|
| accounts (Accounts) | Accounts list and drawer, Settings Filter, Edit Account, Console SKUs & Modules, Bulk lookup. Always on. |
| sites (Sites) | List Sites, Sites with Data Ingest & Retention. |
| agents (Agents) | List Agents, Agent Count by Platform / by Version, Export Agent Passphrases, Latest Agent Versions, Latest GA Versions. |
| agent-releases (Agent releases) | The Agent releases card and Publish buttons on Latest GA Versions (Staging → OneDrive → Jira). Needs agents. |
| prompt-security (Prompt Security) | EAP Request Tracker, Prompt Tenants Management. |
| marketplace (Marketplace) | Marketplace Connectors. |
| usage (Usage & Billing) | Usage & Billing and its Prompt Security tab. |
| churn (Churn) | Platform Churn. |
| xdr (XDR / Data Lake) | Third-Party Data Ingest Check. |
| advanced (Advanced) | Raw API Call (any MGMT API endpoint). |

**Data:** The choice is saved in ~/.config/s1am/features.json (readable by you only). Switching a feature off only hides its pages in the web UI. Nothing it stored on this computer is deleted, moved or changed, its CLI commands keep working, and switching it back on shows everything as it was. Each person's data stays on their own computer: features do not share or upload anything.

**Command line:** `./scripts/features.sh [list | enable NAME... | disable NAME... | reset]  (the same as PYTHONPATH=src python -m s1am features ...); python run_web.py --features NAMES (or ./scripts/start.sh --features NAMES); S1AM_FEATURES=NAMES`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
./scripts/features.sh
./scripts/features.sh enable agents churn
./scripts/features.sh enable all
./scripts/features.sh disable churn
./scripts/features.sh reset
scripts\features.bat enable all
PYTHONPATH=src python -m s1am features enable all
./scripts/start.sh --features agents,usage
S1AM_FEATURES=all ./scripts/start.sh
```

**Tips**

- accounts is always on.
- agent-releases needs agents: switched on alone, it stays hidden until agents is on too.
- --features and S1AM_FEATURES win over the saved choice for that run, and do not change it.

## Accounts pages

### Accounts

*Feature flag: `accounts` (always on)*

Browse every account on the active console, laid out like the console's Settings > Scopes > Accounts page. Filter, sort, choose columns, export to CSV, and open any account in a side drawer to see its details, its full JSON record and its policy. This is also where you start a new account.

**Before you start:** A console picked in the console picker at the top, with its URL and MGMT API token saved in Credentials. New Account is greyed out until the active console has a MGMT token.

**Steps**

1. Pick the console in the console picker at the top. The page reads all of its accounts and shows them 20 per page.
2. Type in the search box to find accounts. Use the field list on its left to search by Account name, Account ID, Salesforce ID or External ID (the match is "contains").
3. Narrow the list with the SKU, Module, State and Type filters. Use Add/remove filters to show the Account type and Billing Mode filters too.
4. Click a column name to sort by it. Click it again to reverse the order.
5. Click any row (or the account name) to open the account drawer on the right.
6. In the drawer, open Full account record (JSON) to see the account exactly as the API returns it, or Advanced · Account policy to read and edit its policy.
7. Click ✎ Edit in Account Editor to change the account's name, SKUs, add-ons or settings.
8. To export, click Export for all filtered rows, or tick rows and use Actions > Export selected (CSV).
9. Click Refresh to read the accounts from the console again (the list is otherwise reused for up to 2 minutes).

**On the screen**

| Element | What it does |
|---|---|
| Refresh | Reads the accounts from the console again, skipping the 2-minute cache. Read-only. The line under the title shows the console, the account count and when the list was read, with "(cached, Refresh re-reads)" when it came from the cache. |
| Search field and box | The list on the left picks what to search: Account name, Account ID, Salesforce ID or External ID. The box keeps rows whose value contains the text you type (case ignored). |
| SKU / Module / State / Type filters | Multi-select lists built from the accounts on this console, each value with its count. Type is Customer or MSSP (the console's usage type). Several values in one filter mean "any of these"; different filters combine (all must match). |
| Add/remove filters | Chooses which filters appear in the bar: SKU, Module, State, Type, Account type (Paid, Trial) and Billing Mode. Removing a filter from the bar also clears its selection. |
| Clear filters | Clears the search text and every filter. Shown only when a filter is active. The Filters label shows how many are active. |
| Collapse filters (︿ / ﹀) | Folds the filter bar away to make room for the table, and opens it again. |
| Checkbox column | Selects rows. The box in the header selects every row on the current page. |
| Actions | Enabled once at least one row is ticked. Export selected (CSV), Copy account IDs (one per line to the clipboard), Open in Account Editor (only when exactly one row is ticked), Clear selection. |
| New Account | Opens the Create Account form for the active console (see Create Account below). |
| Rows per page | 20, 50, 100, 500 or All. Page buttons appear under the table. |
| Export | Downloads the filtered rows (all pages, not just the one shown) as a CSV file named accounts-<console>-filtered-<date>.csv. It has the visible columns plus Account ID. |
| Choose columns (grid icon) | Turns columns on or off. Shown by default: Account Name, SKUs, Total Surfaces, Modules, Singularity Platform Settings, Usage Type, Billing Mode, Active Agents, Created At, Expiration Date. Available too: State, Type, Sites, Account ID, Salesforce ID, External ID. Account Name cannot be hidden. |
| Column header menu (⋮) | Sort ascending, Sort descending, or Hide column. Drag the right edge of a header to change the column width. |
| Account Name column | Shows the name with the account ID in brackets. SKUs lists each SKU with its surface count (or Unlimited). Expiration Date shows N/A when the account does not expire. |
| Account drawer | Opens from a row. Shows Account ID, State, Type, Usage type, Billing mode, Active agents, Sites, Total surfaces, Created, Expiration, Salesforce ID and External ID, then the SKUs table (Bundle, Surfaces), the Modules list and the Singularity Platform Settings. ✕ closes it. |
| ✎ Edit in Account Editor | Opens this account in the Edit Account form (the same dialog as the Edit Account page). |
| Full account record (JSON) | Click to expand. Reads the account from the console when opened and shows the full record as the API returns it. Any key that looks like a credential (token, secret, password, passphrase, API key) shows as [hidden]. Copy JSON puts the text on the clipboard. Read-only. |
| Advanced · Account policy | Click to expand. Reads the account's policy and shows it as editable JSON. A badge under the box says Valid JSON or what is wrong; the JSON must be a non-empty object. |
| Policy: Dry run checkbox and button | Ticked (the default), the button reads Preview (dry run): it checks your edit and shows a Key / Before / After table of what would change, plus the Payload JSON. Nothing is written. Untick Dry run to write for real: the button then reads Save policy and asks you to confirm, naming the console, before it writes. |
| Create Account dialog | Opened by New Account. Same form as Edit Account, empty, with defaults Customer, Paid and Subscription: General (Account Type, Account Name, Custom Account Identifier (Optional), Expiration Date with Does not expire, License Type, Billing Mode), SKU's, Add-ons, Singularity Platform Settings, and Prompt Security fields when a Prompt SKU is ticked. It has the same Dry run box as Edit Account: ticked, the button reads Preview account (dry run) and shows what would be created; untick it and the button reads Create account, which asks you to confirm and creates the account on the active console. |

**Data:** Reads: all accounts of the active console (GET accounts, read-only), and when you open the drawer sections, the single account record and its policy. The account list is kept in the server's memory for 2 minutes per console; Refresh re-reads it. Writes to SentinelOne only in two places: (1) the Advanced · Account policy editor, which is a dry run by default and writes for real, on any console, only when you untick Dry run and confirm; each real policy write is recorded in the audit table in ~/.config/s1am/eap.db (time, who, console, account ID, action, a short hash of the payload, result; the payload itself is not stored). (2) Create Account follows the same rule as Edit Account: it is a dry run by default (it checks the form, checks the name is free on that console and shows the account that would be created); untick Dry run and confirm to create it for real, on any console. Each real create is recorded in the audit table in ~/.config/s1am/eap.db (action account.create, payload hashed). Stored on this computer: your column choices, visible filters and column widths in the browser (localStorage keys acctCols, acctChips, acctWidths). The page address keeps the console, search, filters, sort and page, so you can bookmark or share a filtered view.

**Command line:** `python -m s1am list-accounts --all ; python -m s1am get-account <account_id> ; python -m s1am account-policy <account_id> get ; python -m s1am account-policy <account_id> update --payload '<json>' ; python -m s1am create-account --payload '<json or @file>' [--dry-run]`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 list-accounts --all
PYTHONPATH=src python -m s1am --profile USEA1 list-accounts --search acme --columns id,name,state
PYTHONPATH=src python -m s1am --profile USEA1 get-account <account_id>
PYTHONPATH=src python -m s1am --profile USEA1 account-policy <account_id> get
PYTHONPATH=src python -m s1am --profile USEA1 create-account --payload '{"name": "Acme Test", "unlimitedExpiration": true}' --dry-run
```

**Tips**

- New Account creates on the active console: check the console in the top bar, then untick Dry run and confirm.
- The Prompt Security fields on Create Account (tenant name, first users) cannot be changed after the account is created. No welcome email is sent.
- The old List Accounts, Get Account and Account Policy pages now open this page. Lookup Account ID and Update Account open Edit Account.
- Filtering, sorting and paging happen in your browser, so they are instant once the list has loaded.
- The CLI has no Staging-only rule: account-policy update and create-account write for real unless you add --dry-run where offered.

### Settings Filter

*Feature flag: `accounts` (always on)*

Find every account on one, several or all consoles by account settings (Remote Shell, Marketplace Access, Network Discovery Consolidation Level, Deep Visibility Data Retention, Malicious Data Retention), state, account type, SKUs and add-ons. Use it for questions like "which accounts have Remote Shell enabled" or "which Complete accounts lack Purple AI". Read-only.

**Before you start:** Each console you want to search must be saved with its URL and MGMT API token. The active console in the top bar is not needed; each chosen console uses its own saved token.

**Steps**

1. Open Consoles and tick the consoles to search (the active console is ticked for you), or choose All consoles.
2. Optionally set Account filters: state (Active, Expired (inactive)) and account type (Trial, Paid).
3. Optionally pick values under Account settings. Pick Not set to find accounts that have no value for that setting.
4. Optionally pick SKUs and add-ons, and choose has ANY or has ALL for each. Use Does NOT have add-on to exclude accounts with an add-on.
5. Click Find accounts. Results appear console by console as each one finishes.
6. Click a console chip to show only that console's matches; click it again to show all.
7. Export the rows with Export CSV or Export Excel.

**On the screen**

| Element | What it does |
|---|---|
| Consoles | Multi-select of your saved consoles, with an All consoles choice. Staging is always searched last. |
| Account (Any state / Any account type) | State: Active or Expired (inactive). Account type: Trial or Paid. Leave empty to include all. |
| Account settings | One list per setting: Remote Shell, Marketplace Access, Network Discovery Consolidation Level, Deep Visibility Data Retention, Malicious Data Retention. Each offers the known values plus Not set. Values seen on the consoles are added to the lists after each search. |
| Licensing: Any SKU + has ANY / has ALL | Accounts that have any of, or all of, the chosen SKUs. |
| Licensing: Any add-on + has ANY / has ALL | Accounts that have any of, or all of, the chosen add-ons. |
| Does NOT have add-on | Leaves out accounts that have any of these add-ons. An add-on cannot be in both the required and the excluded list; Find accounts is disabled until you fix that. |
| Find accounts | Runs the search. Reads "Searching…" while it runs. Disabled until at least one console is chosen. |
| Clear filters / filter count | Clears every filter (the consoles stay chosen). The text next to it says how many filters are active, or "No filters: every account on the chosen consoles". |
| Console chips | One chip per console with its match count. Grey while the console is still being read; "failed" in red when it could not be read (hover for the error). Hover a finished chip to see how many accounts were read and how long it took. Click to show only that console. |
| Result count and badge | "N accounts on X of Y consoles", the number of failed consoles, and the total run time. |
| Table / JSON / Raw | Table shows the rows. JSON shows the filters, per-console counts and rows as JSON. Raw adds the matching CLI command as the first line. |
| Table columns | Console, Account name, Account ID, Type, State, SKUs, Add-ons, then one column per setting. Account type is available but hidden by default. A dash in a setting column means the account has no value for it. |
| Choose columns (grid icon) and header menu (⋮) | Turn columns on or off (Account name always stays). The header menu sorts ascending or descending or hides the column. Drag a header edge to resize. Click a header to sort. |
| Rows per page | 50, 100 or 500. |
| Export CSV | Downloads the shown rows (all pages, and only the chosen console when a chip is active) as CSV, with Account ID always included. |
| Export Excel | Downloads the same rows as .xlsx with two sheets: Accounts (the table) and Consoles (per-console counts, errors and the matching CLI command). Cells are always saved as text, never formulas. |

**Data:** Reads only: account lists from each chosen console (GET accounts). It never changes anything on SentinelOne or anywhere else. Up to 4 consoles are read at the same time; a console that has not answered after 5 minutes is reported as Timed out. The server keeps each console's download in memory for 2 minutes, so changing only the setting filters or ANY/ALL/NOT does not download again. Stored on this computer: column choices and widths in the browser (localStorage keys s1amAfCols, s1amAfWidths). Exports go to your browser's downloads folder.

**Command line:** `python -m s1am accounts-filter --consoles all|<console,console> [--remote-shell Enabled] [--marketplace-access Available] [--consolidation Account|Site] [--dv-retention '14 Days,30 Days'] [--malicious-retention '365 Days'] [--skus complete,control] [--skus-mode any|all] [--addons purple_ai] [--addons-mode any|all] [--without-addons <add-ons>] [--states active,expired] [--account-types Trial,Paid]`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am accounts-filter --consoles all --remote-shell Enabled
PYTHONPATH=src python -m s1am accounts-filter --consoles all --skus complete --without-addons purple_ai --states active
PYTHONPATH=src python -m s1am accounts-filter --consoles USEA1 --dv-retention '30 Days,90 Days' --account-types Paid
```

**Tips**

- Deep Visibility Data Retention comes only with Endpoint Security - Complete, so other accounts show it as Not set.
- Within one filter the values are alternatives; different filters must all match.
- One console failing does not stop the others. Hover its red chip to see why (for example a missing or expired token).
- The Raw view shows the same search as a CLI command you can copy.

### Edit Account

*Feature flag: `accounts` (always on)*

Find an account on the active console, or by Salesforce tenant on any console, and edit its name, type, expiration, SKUs with their surface counts, add-ons, Deep Visibility Data Retention and first-time Prompt Security details. Changes are previewed as a dry run first; untick Dry run and confirm to save for real, on any console. You can also create a new account here.

**Before you start:** A console picked in the console picker with its MGMT API token saved. A Salesforce tenant (1000_CODE_<id>) search works without an active console, as long as the console it names is saved.

**Steps**

1. Open the page. It lists the active console's accounts, 50 at a time; more load as you scroll.
2. To find one account, type an account name, an account ID or a Salesforce tenant such as 1000_USEA1_2498094131181849447, and click Search (or press Enter). Tick Exact match to find a name exactly (case ignored).
3. Click the account row or ✎ Edit. The Edit Account dialog opens and reads the account.
4. Change what you need: General fields, SKU's (counts or Unlimited), add or remove SKUs, Add-ons, Deep Visibility Data Retention.
5. Leave Dry run ticked and click Preview changes (dry run). Check the Field / Before / After table. Nothing is written.
6. To write the change: untick Dry run, click Save changes and confirm. The confirmation names the console.
7. To create a new account, click + New Account (see the Create Account note below).

**On the screen**

| Element | What it does |
|---|---|
| Search box | Accepts an account name (contains), an account ID (digits), or a Salesforce tenant (1000_CODE_<id>). A tenant searches the console it names, not the active one. |
| Search / Clear | Search runs the search; Clear empties the box and lists all accounts again. Search is disabled when no console with a MGMT token is active, unless the text is a tenant. |
| Exact match | Name searches only: lists accounts whose name is exactly the text (case ignored). IDs and tenants always match exactly. |
| Account list | Columns Account Name, Account ID, State, Type, SKUs and an ✎ Edit button. Clicking anywhere on a row opens the editor. The count at the top right shows the console and how many accounts are loaded. |
| Load 50 more / Load all | Load the next page, or every remaining page. Scrolling to the bottom also loads more. |
| + New Account | Opens the Create Account form for the active console. Disabled when the active console has no MGMT token. |
| Edit Account dialog header | Shows the console (as a link) and the account ID. ×, Cancel or a click outside closes it without saving. |
| General | Account Type (Customer or MSSP), Account Name (required, no < or >), Custom Account Identifier (Optional) (saved as the Salesforce ID), Expiration Date with Does not expire, License Type (Trial or Paid), Billing Mode (Subscription or Consumption). |
| SKU's (n) | One card per SKU with its surface (unit) and count, plus Unlimited where the SKU allows it. 🗑 removes the SKU; clicking the card header folds it. SKUs the form does not know are listed as "Also on this account, kept unchanged". |
| — select SKU to add — / + Add SKU | Adds a SKU from the catalog. SKUs that need another SKU first are greyed out with "(requires …)". Adding a SKU also adds its default settings and default add-ons (for example Complete adds Purple AI Foundations and Unprotected Endpoints Discovery). |
| Prompt Security SKUs | Checkbox per Prompt SKU, with a count and Unlimited. Unticking and ticking again in the same session restores the count. |
| Prompt Security (first time) | Shown when a Prompt SKU is ticked and the account has no Prompt tenant yet: Tenant Name (letters, numbers, - and _ only), First Users (name and email, + Add User, up to the limit shown) and Region (assigned automatically, shown for information). The N-able Prompt Security EAP Admin is always added. These fields cannot be edited after saving. |
| Prompt Security (existing) | When the account already has a tenant: Tenant Name, First User(s) and Region, read-only ("Set when the account was created and cannot be edited"). |
| Add-ons | Checkbox grid of add-ons. Hover an add-on to see what it requires. Dependency rules are checked when you click Save; a broken rule shows "Cannot save: …". |
| Singularity Platform Settings | Deep Visibility Data Retention is the only editable setting and needs Endpoint Security - Complete (defaulted to 14 Days when Complete is present). Other settings are shown read-only and sent back unchanged. |
| Dry run | Ticked by default, on every console. Untick it to write for real; the page asks you to confirm first. Create Account has the same box. |
| Preview changes (dry run) / Save changes | The save button. Disabled until something changed and the form is valid (hover to see why). With Dry run ticked it shows the preview; unticked it asks you to confirm, writes, closes the dialog and reloads the list. |
| Dry run preview | "Dry run — nothing was written. N changes." A Field / Before / After table, a folded Removed (n) list, and Payload JSON (before / after). Any edit hides the preview because it is out of date. |
| Create Account dialog | Same form, empty, defaults Customer, Paid, Subscription. Same Dry run box: Preview account (dry run) shows what would be created; with Dry run unticked, Create account asks you to confirm and creates it on the active console. |

**Data:** Reads: account lists and single accounts from SentinelOne (read-only). The dry-run preview also reads the account to show the Before values; nothing is written. Writes: (1) Save changes (Dry run unticked, then confirmed) sends the change to SentinelOne (PUT accounts/<id>) on whichever console the account is on, production included. Every real save, and every failed real save, adds one row to the audit table in ~/.config/s1am/eap.db: time, who (the [eap] actioned_by setting, else your Salesforce sign-in, else your computer user name), console, account ID, action account.update, a short SHA-256 hash of the payload (the payload itself is not stored) and the result. Dry runs are not audited. (2) Create Account follows the same rule as Edit Account: it is a dry run by default (it checks the form, checks the name is free on that console and shows the account that would be created); untick Dry run and confirm to create it for real, on any console. Each real create is recorded in the audit table in ~/.config/s1am/eap.db (action account.create, payload hashed). A real create sends POST accounts and refuses a name that already exists on that console. Nothing else is stored on this computer by this page.

**Command line:** `python -m s1am lookup-account-id <name or 1000_CODE_<id>> [--exact] ; python -m s1am update-account <1000_CODE_<id>> [--name ...] [--add-skus sku=count] [--remove-skus ...] [--add-modules ...] [--remove-modules ...] [--dv-retention ...] [--dry-run] ; python -m s1am create-account --payload '<json or @file>' [--dry-run]`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 lookup-account-id 'Acme'
PYTHONPATH=src python -m s1am --profile USEA1 update-account <account_id> --add-modules purple_ai --dry-run
PYTHONPATH=src python -m s1am --profile USEA1 update-account <account_id> --dv-retention '90 Days' --dry-run
```

**Tips**

- Real saves and creates work on every console, production included. Read the console name in the confirmation before you click OK.
- Prompt Security tenant name and first users cannot be changed later, and removing the Prompt SKU does not free the tenant name. No welcome email is sent; tell the first users yourself.
- SKUs, add-ons and settings that the form does not know are kept unchanged when you save.
- The CLI update-account and create-account commands write for real on any console unless you add --dry-run.
- The old Lookup Account ID and Update Account pages now open this page.

### Console SKUs & Modules

*Feature flag: `accounts` (always on)*

List the licenses in use on each selected console, one line per license, like the console's Available licenses page: license name, product family, total quantity, and how many accounts have it. Use it to see which SKUs and add-ons a console actually carries. Read-only.

**Before you start:** Each console you tick must be saved with its URL and MGMT API token. The active console does not matter.

**Steps**

1. Tick the consoles under Consoles to query, or tick All Consoles. The active console is ticked for you.
2. Click ▶ Run. Consoles are queried in parallel and rows appear as each console finishes.
3. Switch between Table and JSON to view the result.
4. Click Download to save the current view (Table as CSV, JSON as .json), or Copy to put it on the clipboard.

**On the screen**

| Element | What it does |
|---|---|
| Consoles to query | A checkbox per saved console, with All Consoles at the top and a count of consoles. Run is disabled until at least one is ticked. |
| ▶ Run | Starts the query. The text next to it shows progress ("2 / 5 consoles") and then the run time. |
| Console column | The console's display name. |
| License Name | The license (SKU) or module as the console names it. |
| Product Family | The product family the license belongs to. |
| License Quantity | The surface amounts added up over all accounts that have the license, worded like the console (for example "Unlimited Total Agents" or "40 Average GB/Day"). Modules show a dash. |
| Accounts | How many accounts on that console have this license or module. |
| Type | License (a SKU) or Module (an add-on). Licenses are listed first, then modules. |
| Error rows | A console that could not be read shows "Could not read this console" with the error in License Quantity. A console with no licenses shows "No licenses found". |
| Table / JSON tabs | Table shows the rows above; JSON shows the same rows as JSON. |
| Copy | Copies the current view to the clipboard (Table as tab-separated text). |
| Download | Saves the current view: Table as s1am-list-console-modules.csv, JSON as .json. |

**Data:** Reads only: every account on each ticked console (GET accounts, 1000 per page), then adds up their SKUs and add-ons. It never changes anything on SentinelOne. A console that does not answer within 180 seconds is reported as "No answer within 180 s". Nothing is stored on this computer except files you download.

**Command line:** `python -m s1am list-console-modules --profiles <console,console> ; python -m s1am list-console-modules --all`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am list-console-modules --all
PYTHONPATH=src python -m s1am list-console-modules --profiles USEA1
```

**Tips**

- Every account is read, not a sample, so large consoles take longer.
- Quantities are totals over all accounts, not the console's purchased amount.

### Bulk lookup (Excel/CSV)

*Feature flag: `accounts` (always on)*

Upload a spreadsheet of console URLs and account names and get back the account ID for each row, across many consoles in one go. Read-only.

**Before you start:** Every console named in the file must be saved in s1am with the same URL and a MGMT API token. Rows for consoles that are not saved come back as NO_PROFILE.

**Steps**

1. Download the template (Excel (.xlsx) or CSV) from the link under the upload box, or make your own file.
2. Put the console URL in column A (for example https://your-console.sentinelone.net) and the account name in column B, one account per row. A header row is optional.
3. Drop the file on the upload box, or click it to browse. The chosen file name appears in the box.
4. Click ▶ Run.
5. Read the Status column for each row, then Copy or Download the result.

**On the screen**

| Element | What it does |
|---|---|
| Upload box | Takes one .xlsx, .xls or .csv file, by drag and drop or click to browse. Only the first sheet of an Excel file is read. |
| Template links | Excel (.xlsx) and CSV templates with the header Console URL, Account Name and one example row to overwrite. |
| ▶ Run | Uploads the file and looks up every row. |
| console_name | The console name taken from the URL. |
| account_name | The name from your file. |
| account_id | The account ID found, or empty. |
| status | FOUND (an account with exactly this name, case ignored), NOT_FOUND (no exact match on that console), NO_PROFILE (the URL does not match any saved console), or ERROR: <message> (for example a bad or missing token). |
| Table / JSON / Raw tabs | Table shows the results; JSON and Raw show them as JSON. |
| Copy | Copies the current view to the clipboard. |
| Download | Saves the current view: Table as s1am-lookup-accounts-bulk.csv, JSON as .json, Raw as .txt. |

**Data:** Reads only: for each row it asks that row's console for accounts with that name (GET accounts). It never changes anything on SentinelOne. The uploaded file is read in memory and not saved. It reads your saved console list (~/.config/s1am/config) to match each URL to a console. Nothing is stored on this computer except files you download.

**Command line:** `python -m s1am lookup-accounts-bulk <file.csv>  (use - to read the CSV from standard input)`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am lookup-accounts-bulk ~/Downloads/accounts.csv
```

**Tips**

- The console URL must match the saved console URL exactly, apart from letter case and a trailing slash. A URL with an extra path, or http instead of https, gives NO_PROFILE.
- The name must match exactly (case ignored). For partial names, use the Accounts page or Edit Account search instead.
- Rows with an empty column A or B are skipped. A first row starting with Console URL, console_url, url or console is treated as a header and skipped.
- Rows are looked up one after another, so a long file takes a while.

## Sites pages

### List Sites

*Feature flag: `sites`*

Lists the sites on the console picked in the top bar, straight from the SentinelOne API (GET /sites). Use it to find a site, check its licenses, or export a site list.

**Before you start:** The active console must have a MGMT API token saved in Credentials. Until it does, the Run button is off and the card header says what is missing.

**Steps**

1. Pick the console in the top bar.
2. Optionally type part of a site name in Search by Name.
3. Tick Fetch all pages to get every site; without it you get only the first page.
4. Optionally list the fields you want in Columns (comma-separated), for example id,name,accountName,state.
5. Click Run (or press Ctrl/Cmd+Enter).
6. Read the rows in the Table tab, then use Copy or Download to take them elsewhere.

**On the screen**

| Element | What it does |
|---|---|
| Search by Name | Shows only sites whose name contains this text (the API's name__contains filter). Optional. |
| Limit | Max items per page. A whole number above 0. With Fetch all pages it sets the page size; without it, it caps the rows returned. |
| Fetch all pages | Follows the API's next-page cursor until every site is read. Without it only the first page comes back. |
| Display As | Which result tab opens first: table, json or csv. |
| Columns (comma-separated) | Keeps only these fields in each row, in the order typed. Dotted paths work, e.g. licenses.bundles. |
| Run | Sends the request. The card header shows 'Requires MGMT token', or why the button is off. |
| Result status | Shows Success or Error and the run time. |
| CLI line ($ s1am ...) | The same request as a CLI command, to copy into a terminal. |
| Table / Json / Raw tabs | The rows as a table (with a # column and a row count), the full API answer as JSON, or the CLI's raw output. |
| Copy | Copies the open tab: the table as tab-separated text, or the JSON. |
| Download | Saves the open tab: the table as s1am-list-sites.csv, or the JSON as a .json file. |
| Choose columns | Button on the results table to hide and show columns. The choice is remembered in this browser. |

**Data:** Reads sites from the active console (GET /sites). Writes nothing to SentinelOne. Nothing is stored on this computer apart from your column choices in the browser.

**Command line:** `python -m s1am list-sites [--search TEXT] [--limit N] [--all] [--columns id,name,...]`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 list-sites --all
PYTHONPATH=src python -m s1am --profile USEA1 list-sites --param accountIds=<account_id> --all
```

**Tips**

- To list the sites of one account, use the CLI with --param accountIds=<id>; the page has no account field.
- A run that takes longer than 180 seconds is stopped with 'Command timed out (180 s).'
- Tables with more than 8 columns show a hint to narrow them with the Columns field.

### Sites with Data Ingest & Retention

*Feature flag: `sites`*

Finds the sites on the active console that have a Data Ingest add-on and also a retention add-on. Use it to see who pays for data ingest plus retention, per site.

**Before you start:** The active console must have a MGMT API token saved in Credentials.

**Steps**

1. Pick the console in the top bar.
2. Optionally paste an Account ID to look at one account only; leave it blank for all accounts.
3. Click Run.
4. Read the table: one row per matching site.

**On the screen**

| Element | What it does |
|---|---|
| Account ID | Optional. Limits the search to one account. Blank means every account on the console. |
| Display As | Which result tab opens first: table, json or csv. |
| Run | Reads every site on the console (all pages) and keeps the matching ones. |
| accountId / accountName / siteName | Columns: the account and site that matched. |
| dataIngestSelection | Column: the Data Ingest add-on names found on that site, comma-separated. |
| Table / Json / Raw tabs | The matching sites as a table, the result as JSON (with a count), or the raw output. |
| Copy / Download | Copy the open tab, or save the table as s1am-sites-with-data-ingest.csv. |

**Data:** Reads every site's license modules from the active console (GET /sites, all pages). A site counts when one module name contains data ingest, sdl, xdr, unified data lake, ai siem or data lake, and another contains retention, ltdr, long-term or long term. Writes nothing to SentinelOne and stores nothing locally.

**Command line:** `python -m s1am sites-with-data-ingest [--account-id ID]`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 sites-with-data-ingest
```

**Tips**

- The match is on module names, so a renamed add-on could be missed or counted wrongly; check the Json tab or the console if a result looks odd.
- On a big console the full site walk can take a while; the run stops after 180 seconds.

## Agents pages

### List Agents

*Feature flag: `agents`*

Lists agents (endpoints) on the active console from the SentinelOne API (GET /agents). Use it to look up a machine by name or export agent details.

**Before you start:** The active console must have a MGMT API token saved in Credentials.

**Steps**

1. Pick the console in the top bar.
2. Type part of a computer name in Search by Computer Name, or leave it empty.
3. Set Columns to the fields you need, for example computerName,agentVersion,osName,siteName,lastActiveDate.
4. Tick Fetch all pages only if you really need every agent.
5. Click Run.

**On the screen**

| Element | What it does |
|---|---|
| Search by Computer Name | Shows only agents whose computer name contains this text (the API's computerName__contains filter). Placeholder: Filter by hostname. |
| Limit | Max items per page. A whole number above 0. |
| Fetch all pages | Reads every page of agents. Without it only the first page comes back. |
| Display As | Which result tab opens first: table, json or csv. |
| Columns (comma-separated) | Keeps only these fields per agent, in the order typed. Dotted paths work. |
| Run | Sends the request. |
| CLI line ($ s1am ...) | The same request as a CLI command. |
| Table / Json / Raw tabs | The agents as a table, the full API answer, or raw output. |
| Copy / Download | Copy the open tab, or save it (table as s1am-list-agents.csv). |
| Choose columns | Hide and show columns in the results table; remembered in this browser. |

**Data:** Reads agents from the active console (GET /agents). Writes nothing to SentinelOne and stores nothing locally.

**Command line:** `python -m s1am list-agents [--search TEXT] [--limit N] [--all] [--columns computerName,agentVersion,...]`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 list-agents --search LAPTOP --columns computerName,agentVersion,osName
```

**Tips**

- Agent records have many fields; without Columns the table is very wide.
- Fetch all pages on a console with many agents can run past the 180-second limit. For counts, use Agent Count by Platform or Agent Count by Version instead.

### Agent Count by Platform

*Feature flag: `agents`*

A health check across consoles: how many agents are installed on each console, split by OS and by machine type, with a total row. Use it for quick install-base numbers.

**Before you start:** Nothing on the active console. Each ticked console uses its own saved MGMT API token; a console without one shows an error in its Total cell.

**Steps**

1. Tick the consoles to query under Consoles to query, or tick All Consoles.
2. Click Run.
3. Rows stream in as each console answers; the counter next to Run shows how many are done.
4. When it finishes, read the bold total row at the bottom, then Download the table if needed.

**On the screen**

| Element | What it does |
|---|---|
| Consoles to query | A list of your saved consoles with a tick box each, and a count of how many there are. |
| All Consoles | Ticks or clears every console at once. |
| Run | Off until at least one console is ticked ('Tick at least one console to query'). |
| Streaming / Success badge | Streaming while consoles answer; Success with the run time when all are in. |
| console | Column: the console name (its display label). |
| Total | Column: all agents on the console. Shows ERROR: ... if the console could not be read. |
| Windows, Windows Legacy, macOS, Linux, Other OS | Columns: agents per OS. Other OS is what the total holds beyond the four, never negative. |
| Desktop, Laptop, Server, Kubernetes Node, Kubernetes Pod, ECS Task, Storage, Other Type | Columns: agents per machine type, like the console's Type filter. Other Type is the remainder. |
| Total (N consoles) row | Bold footer row that adds up each column across the consoles. |
| Table / Json tabs | The table, or the per-console results as JSON. |
| Copy / Download | Copy the open tab, or save the table as s1am-agent-count.csv. |

**Data:** Reads counts only (GET /agents/count with OS and machine-type filters, run in parallel); no agent records are paged through. Writes nothing to SentinelOne and stores nothing locally.

**Command line:** `python -m s1am agent-count --all-profiles   (or --profiles A,B; --account-id ID counts one account)`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am agent-count --all-profiles
PYTHONPATH=src python -m s1am agent-count --profiles USEA1
```

**Tips**

- Each console may take up to 180 seconds before it is reported as TIMEOUT.
- The page has no account filter; use the CLI's --account-id for one account.

### Agent Count by Version

*Feature flag: `agents`*

How many agents run each agent version, per OS, on each selected console, like the console's Version filter. Use it to see how far the install base is behind and which versions are still out there.

**Before you start:** Nothing on the active console. Each ticked console uses its own saved MGMT API token.

**Steps**

1. Tick the consoles to query, or tick All Consoles.
2. Click Run.
3. Wait: each console's row appears when that console is done; big consoles take a minute or two.
4. Read one row per version and OS, with a column per console and a Total column.

**On the screen**

| Element | What it does |
|---|---|
| Consoles to query | Tick boxes for each saved console. |
| All Consoles | Ticks or clears every console. |
| Run | Off until at least one console is ticked. |
| Version | Column: the agent version. Rows are sorted newest version first. |
| OS | Column: Windows, Windows Legacy, macOS or Linux. |
| One column per console | How many agents on that console run this version on this OS. |
| Total | Column: the sum across the selected consoles. |
| Other / Unknown OS row | Shown when a console has agents that no OS row covers. |
| Total (N consoles) row | Bold footer with each console's full agent count. An unreadable console shows its error here. |
| Table / Json tabs | The pivoted table, or the same rows as JSON. |
| Copy / Download | Copy the open tab, or save the table as s1am-agent-version-count.csv. |

**Data:** Reads only. There is no aggregation API, so for each OS it asks for one agent at a time while excluding every version already seen (GET /agents?limit=1), then counts each version with GET /agents/count. Writes nothing to SentinelOne and stores nothing locally.

**Command line:** `python -m s1am agent-version-count --all-profiles   (or --profiles A,B; --account-id ID)`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am agent-version-count --profiles USEA1
```

**Tips**

- Slow on big consoles: about one call per version found. The page waits up to 10 minutes per console.
- Run fewer consoles at once if you only need one or two.

### Export Agent Passphrases

*Feature flag: `agents`*

Gets the passphrase of every agent in one account (GET /agents/passphrases). Use it when support needs passphrases for SentinelCtl commands or an uninstall.

**Before you start:** The active console must have a MGMT API token saved in Credentials, and you need the Account ID.

**Steps**

1. Pick the console in the top bar.
2. Paste the Account ID (required).
3. Click Run. Every page is fetched, 1000 agents per page.
4. Download the table as CSV, and store it safely.

**On the screen**

| Element | What it does |
|---|---|
| Account ID | Required. The account whose agents' passphrases are exported. Run shows 'Required.' if it is empty. |
| Display As | Which result tab opens first: table, json or csv. |
| Run | Fetches all pages of passphrases for the account. |
| Table / Json / Raw tabs | One row per agent as a table, the result as JSON with a count, or raw output. |
| Copy | Copies the open tab to the clipboard. |
| Download | Saves the table as s1am-export-agent-passphrases.csv (or the JSON). |

**Data:** Reads passphrases from the active console. Writes nothing to SentinelOne. The app keeps nothing on disk, but a downloaded or copied file holds secrets: anyone with a passphrase can run protected agent commands on that machine.

**Command line:** `python -m s1am export-agent-passphrases --account-id ID --all --limit 1000`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 export-agent-passphrases --account-id <account_id> --all --limit 1000
```

**Tips**

- The page always fetches every page; there is no Fetch all pages box to tick, despite the description.
- Delete exported files when you are done and do not paste passphrases into tickets or chat.

### Latest Agent Versions

*Feature flag: `agents`*

Shows the newest GA 64-bit agent package version for Windows, Linux and macOS on each selected console. Use it to compare consoles quickly; Latest GA Versions gives the stricter, Global-only view.

**Before you start:** Nothing on the active console. Each ticked console uses its own saved MGMT API token.

**Steps**

1. Tick the consoles to query, or tick All Consoles.
2. Click Run. Each console's row shows Fetching until it answers.
3. Type in Search consoles... to filter rows; click a column header to sort.
4. Click Export Excel to save the table as agent-versions.xlsx.

**On the screen**

| Element | What it does |
|---|---|
| Consoles to query | Tick boxes for each saved console. |
| All Consoles | Ticks or clears every console. |
| Run | Off until at least one console is ticked. |
| Refreshing / Refreshed / Cached badge | Refreshing while consoles answer, Refreshed when done. Cached when the page opens with the last results kept in this browser, with the time they were saved. |
| Search consoles... | Filters the rows on any cell text; shows 'N of M consoles'. |
| Console, Windows, Linux, macOS | Columns: the newest version per OS. Click a header to sort; click again to reverse. |
| Not Available | No GA 64-bit package for that OS on the console. |
| Error | The console could not be read (all three OS cells show Error). |
| Copy | Copies the table as tab-separated text. |
| Export Excel | Takes the place of Download on this page: saves agent-versions.xlsx. |

**Data:** Reads agent packages (GET update/agent/packages with status ga and 64 bit). Writes nothing to SentinelOne. The last results are kept in this browser's local storage so the page shows them next time; nothing is written under ~/.config/s1am.

**Command line:** `python -m s1am latest-agent-versions --all-profiles   (or --profiles A,B; --status ga|ea|beta)`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am latest-agent-versions --all-profiles
PYTHONPATH=src python -m s1am latest-agent-versions --profiles USEA1 --status ea
```

**Tips**

- This page does not filter on package scope, so an account or site upload with a higher version can show here. Latest GA Versions counts Global packages only.
- The CLI command uses slightly different filters (Global scope, SentinelOne files only, no 64-bit filter), so its numbers can differ from this page.
- A console that does not answer within 180 seconds shows Error.

### Latest GA Versions

*Feature flag: `agents`*

The newest GA agent version per OS on every configured console (Agent management > Packages), with the consoles that are behind highlighted. Global packages only; SP releases count as GA. The Agent releases card at the bottom of this page publishes agents to OneDrive and Jira (see its own help).

**Before you start:** At least one console saved in Credentials, each with a MGMT API token. Nothing else; there is no console picker: every configured console is queried.

**Steps**

1. Open the page. It queries every console in parallel, or shows the results from the last 30 minutes.
2. Read the tiles: the newest GA per OS and how many consoles have it.
3. Look for highlighted cells in the table: those consoles are below the newest GA for that OS.
4. Click Refresh to skip the 30-minute cache and query every console again.

**On the screen**

| Element | What it does |
|---|---|
| Last fetched ... | When the results were read and how long ago; '· from cache' when they came from the 30-minute cache. |
| Refresh | Queries every console again, ignoring the cache. |
| OS tiles (Windows, Windows Legacy, macOS, Linux, Linux (Kubernetes)) | The newest global GA version for that OS on any console, its minor label (GA, SP1...), 'On N of M consoles', and 'EA ahead: ...' when an EA build is newer. |
| Console | Column: the console name. |
| One column per OS | The newest global GA on that console, with its minor label. Hover for 'Newest GA' or 'Behind: the newest GA on any console is ...', and any EA build ahead. A dash means no global GA package for that OS. |
| Highlighted cell (down arrow) | This console is lower than the newest GA for that OS. |
| Status | up to date, behind on N, or unreachable with the start of the error (hover the row for the full error). |
| Publish (Staging row only) | Shown on the Windows, macOS and Linux cells of the Staging console once Agent releases is set up. Starts a release of that version (see Agent releases). |
| Status line under the table | N consoles, how many are behind on at least one OS, and how many are unreachable. |
| Choose columns | Hide and show table columns; remembered in this browser. |

**Data:** Reads agent packages from every configured console (GET update/agent/packages, all pages). Only status ga and scope global count; account and site uploads are ignored. Versions compare number by number (26.3.1.10 is newer than 26.3.1.9). Writes nothing to SentinelOne. Results are held in the web server's memory for 30 minutes; nothing is written to disk by this table.

**Tips**

- A console that does not answer within 30 seconds is marked unreachable; the others still show.
- Windows Legacy and Linux (Kubernetes) are separate version lines with their own tile and column.
- The older Latest Agent Versions page uses different filters; trust this page for Global GA.

## Agent releases pages

### Agent releases (on Latest GA Versions)

*Feature flag: `agent-releases`*

Publishes one agent version for one OS: takes the package from the Global scope of the Staging console, downloads and verifies it, puts it in OneDrive, then (only after you approve) creates the EDR, LWT and ITSM tickets in Jira. Use it when a new agent build has to go out to the SIS folders.

**Before you start:** Set up once with Connect Jira & OneDrive: the Staging console profile (its address must say staging), a Jira user's email and API token with create and link rights in EDR and LWT and access to the service desk request type, and OneDrive: either a synced OneDrive folder on this Mac plus its sharing link, or a Microsoft Graph (Entra) app with Sites.Selected write access to the site. Until then the card says 'Not configured yet: ...' and Publish release is off.

**Steps**

1. Click Connect Jira & OneDrive and go through the four steps (only once).
2. In Agent releases pick the OS, then the version (the list shows Global packages on Staging), and click Publish release. Or click Publish in the Staging row of the table above.
3. Confirm. The release appears in the table and its panel shows progress: download, hash check, upload.
4. When the status is 'waiting for approval', read the Ticket preview: the EDR issue, the LWT issue, the ITSM request and the comment.
5. Click Approve and create in Jira, and confirm. The keys appear in the EDR, LWT and ITSM columns.
6. If a step fails, open the release and click Retry from <step>; finished steps are not repeated.

**On the screen**

| Element | What it does |
|---|---|
| OS | Windows, macOS or Linux (from the rules file). |
| Version | Global agent package versions on the Staging console for that OS, with their minor label; non-GA builds are marked (EA). |
| Connect Jira & OneDrive | Opens the four-step setup dialog (see below). |
| Publish release | Starts the chosen OS and version after a confirm. Off while settings are missing. |
| Not configured yet / Set up now | Lists missing settings by name and opens the setup dialog. Also warns when [release] console is not the Staging console. |
| Releases table | Started (UTC), OS, Version, Status, Files, OneDrive (folder link), EDR, LWT, ITSM (ticket links), Requested by, Approved by, Detail (where a failed release stopped). Click a row to open it. |
| Status | queued, downloaded, verified, uploaded, waiting for approval, approved, created or failed. A spinner shows while it is working. |
| Release panel | The OS and version with its status, a progress bar while running, and Close. |
| Files table (in the panel) | File, Size, SHA-256, Hash check ('SHA-1 matches SentinelOne') and OneDrive ('uploaded' or 'already there' link). |
| Ticket preview | Shows every ticket before anything is created: EDR issue (original) summary and text, LWT issue (same summary and description, linked so it blocks the original), ITSM request (service desk, request type, destinations and fields, also linked), and a comment on the original listing the LWT and ITSM keys. Extra fields set by the rules are shown too. |
| Approve and create in Jira | Creates the tickets after a confirm. Off when Jira already has tickets with the same summary (they are listed). |
| Retry from <step> | On a failed release: continues from the failed step. |
| Audit | Fold-out list in the panel: time, who, action and result for each step. |
| Connect dialog: step tabs | 1 · Staging console, 2 · Jira, 3 · OneDrive, 4 · Done. A tick marks steps that are complete. Close, Back and Save and continue at the bottom; Esc closes. |
| 1 · Staging console | Pick the Staging console profile. Consoles whose address does not say staging cannot be chosen. |
| 2 · Jira | Jira site, Email, API token (left empty keeps the saved one), Original ticket project (EDR), Dependency project (LWT), Link type (Blocks), Service desk ID (1), Request type ID (161). Test connection (read-only) checks the sign-in, both projects and their required fields, the link type and the request type, and creates nothing. |
| 3 · OneDrive: Synced OneDrive folder on this Mac | Base folder inside your OneDrive folder (suggested from the OneDrive folders found on this Mac) and the folder's Sharing link (Share > Copy link, people in your organisation, can view). Test (read-only) checks the folder is synced, writable and the link is a OneDrive/SharePoint link. Check write access writes one file, 's1am write check.txt', and leaves it there. |
| 3 · OneDrive: Microsoft Graph app (needs an Entra app) | Tenant (directory) ID, Application (client) ID, Client secret, Folder address (a OneDrive/SharePoint folder address or sharing link), Base folder, and optionally Site, Library and Drive ID. Test connection (read-only) fills in the drive details. Check write access creates one empty test folder and deletes it again. |
| Releases go to ... | Shows where files will land: <base folder>/<version>/<OS>/. |
| 4 · Done | Says Connected, or lists what is still missing. |

**Data:** Reads packages from the Staging console's Global scope (GET update/agent/packages) and downloads them (GET update/agent/download/<id>). Each file is checked against SentinelOne's SHA-1 and size while it downloads; a mismatch deletes it and stops. SHA-256 is worked out for the tickets. OneDrive (outside this computer): files go to <base folder>/<version>/<OS>/. Graph mode uploads them and makes view-only, organisation-wide links for the folder and each file; a file already there with the same hash is skipped. Synced-folder mode copies them into your OneDrive folder, checks the copy's SHA-256, and the OneDrive app uploads it; the tickets carry the base folder's link. Jira (outside this computer), only after Approve: an EDR issue, an LWT issue and an ITSM request (JSM), with the LWT and ITSM linked so they block the EDR issue, and a comment on the EDR issue. Titles look like 'Agent MacOS - 26.1.3.8805'. Before drafting and before creating, Jira is searched for the exact summary so tickets are not made twice. Stored on this computer: ~/.config/s1am/releases.db (one row per OS and version, which cannot be repeated, plus the audit of who published and approved and every key created); downloads in ~/.config/s1am/release_work/ (deleted after upload); the Jira API token and Graph client secret (and Jira email, Graph IDs) in ~/.config/s1am/.env, readable by you only, never shown again, logged or put in a ticket; the other settings in ~/.config/s1am/config sections [release] (console), [graph] (mode, site, drive, base_path, drive_id, or local_path and share_link) and [jira] (base_url, edr_project, lwt_project, issue_type, link_type, service_desk_id, request_type_id, labels); the per-OS rules in ~/.config/s1am/release_rules.json (files to take, upload destinations, title wording, JSM fields), created from the built-in defaults the first time.

**Tips**

- Nothing is created in Jira until you click Approve and create in Jira and confirm.
- The same OS and version can be released only once; publishing it again opens the existing release.
- SentinelOne allows 2 downloads a minute per token, so a busy token makes the download wait.
- In synced-folder mode keep the OneDrive app running until it shows the files as uploaded.
- A value set in this computer's environment (for example JIRA_API_TOKEN) is shown as such in the dialog and cannot be changed there.
- Windows takes the 64-bit .exe and .msi, macOS the .pkg, Linux the .deb and .rpm. Windows and macOS tickets list the SIS SentinelOne and LWT folders; Linux only the SentinelOne folder. Change this in release_rules.json.
- Requested by and Approved by come from [eap] actioned_by, else your Salesforce sign-in, else your computer user name.

## Prompt Security pages

### EAP Request Tracker

*Feature flag: `prompt-security`*

Tracks Prompt Security early-access (EAP) requests from start to finish. It imports the Microsoft Forms responses, matches each request to its Salesforce account and 1000_ tenant, and checks the SentinelOne console: is Prompt on, what is the tenant name, who are the first users. Use it to see which requests are ready, blocked or done, and to prepare provisioning and the customer email.

**Before you start:** The Forms export (.xlsx) in your Downloads folder, or a path set as form_path in the [eap] section of ~/.config/s1am/config. A Salesforce sign-in (the Sign in button in the summary line) for Match in Salesforce. Saved console profiles with API tokens for Check S1 consoles.

**Steps**

1. Download the latest responses from Microsoft Forms. The file goes to Downloads; the tracker picks the one with the highest response count.
2. Click Import form responses. A notice lists the new and changed requests. Click 'show only the new ones' to filter to them.
3. If you are not signed in to Salesforce, click Sign in in the summary line and finish the sign-in in your browser.
4. Click Match in Salesforce to fill in the account, 1000_ tenant, country, Customer ID and agent counts.
5. Click Check S1 consoles to read each matched account from its console (read-only).
6. Click a row to open its drawer. Check the Match, confirm or pick the tenant, and fix the Prompt tenant name and First users under Provisioning details. Click Save.
7. To provision, click Edit account in the drawer. The Account Editor opens with Prompt for Employees ticked and the tenant name and first users filled in.
8. Click Draft email to prepare the customer email, then open the draft in Outlook and send it from there.
9. Use Mark blocked with a reason when something must happen first. Use Unblock to go back to the automatic status.

**On the screen**

| Element | What it does |
|---|---|
| Add request | Opens the Add EAP request dialog for a request that did not come through the form (email, call, partner). Company is required. Tick 'Match in Salesforce right away (when signed in)' to match it at once. |
| Import form responses | Reads the latest Forms export and adds new or changed responses. It never overwrites fields you edited by hand. |
| Match in Salesforce | Looks each request up in Salesforce and pulls in its account, 1000_ tenant, country, Customer ID and agent counts. Needs a Salesforce sign-in. |
| Check S1 consoles | Reads each matched account from its SentinelOne console: Prompt bundle present, tenant name, admins. Read-only. Progress shows as 'Checking consoles... n/total'. |
| Backup | Downloads the whole tracker (every request, extra tenant, history and audit line, setting and the custom email template) as one JSON file. A copy is also kept in ~/.config/s1am/backups. |
| Restore... | Replaces the whole tracker with a backup file. You first see what the file holds next to what is there now. Replace the tracker writes a safety copy of the current data before it changes anything. |
| Export to Excel... | Opens a dialog to pick the content (Request basics, Console and Prompt status, Agent counts, Contact emails and more) and the sheets (Summary, Customer List, Tracker). Presets: All details (for the team) and Just enough to share (no identifiers, emails, admins, Salesforce team or notes). Click Download. |
| Summary line | Counts of requests, requests that asked for Prompt, enabled, and each status. Also shows the Excel file in use and when it was synced, the Salesforce sign-in state and when consoles were last checked. 'include n internal/test' adds internal rows to the counts. 'n possible duplicates' filters to them. |
| Filters | All SKUs requested, All statuses, All consoles, All countries, Match (Verified on console, Confirmed, High, Medium, Low, No match, New in last sync), Tenant (Confirmed, Auto-selected unconfirmed, Manual target, No tenant), Prompt (enabled, not enabled, not checked), Flags (Possible duplicate, Tenant name mismatch, Internal / test, Not internal). Each filter can take several values. |
| Search box | Searches company, contact, email, tenant, account and notes. |
| Status | New, Needs review, Blocked, Ready, Submitted, Provisioned, Failed, Not eligible, Closed. Set automatically, except Blocked, which you set by hand. |
| Table columns | #, Company (with the SKUs asked for and when), Contact / Super Admin, SF Account, Tenant (Contract), Console / S1 Account, Match, Status, Prompt (on the console, tenant name, admins), Agents, Notes (with Joe's status / Salesforce link). |
| Row drawer | Opens when you click a row. Drag its left edge to resize it. Buttons: Edit account, Check console, Draft email, Match in Salesforce, close. |
| Drawer: Flags | Possible duplicates (open the other rows or mark them as not duplicates; nothing is merged) and Internal / test: Automatic, Internal / test (left out of the counts) or Customer (counted). |
| Drawer: Form response / Salesforce | What the form said (contact, super admin, products, parsed console and account details, Joe's columns) and what Salesforce returned (account, Customer ID, country, Match, Selected tenant), with the candidate tenants to Confirm or pick. |
| Drawer: Tenants to provision | The primary tenant, plus any extra tenants. Add another tenant by 1000_CODE_accountId or by console and Account ID, then click + Add tenant. Each extra tenant has its own Prompt tenant name, First users, Save, Check console, Edit account and Remove. |
| Drawer: SentinelOne console | The account found on the console: target, account, SKUs, Prompt, Prompt tenant, Prompt admins, region, any error. Manual target (console and Account ID) with Use & check overrides the Salesforce tenant; clear both fields to go back to automatic. |
| Drawer: Provisioning details (editable) | Prompt tenant name, First users (Name <email>, one per line), Enabled Y/N, Date and By, First contacted, Customer email, Blocked (reason, Mark blocked / Unblock) and Notes. Save keeps them; fields you edited are kept on later imports. |
| Drawer: History | Every change, check, block and email draft for the request. |
| Customer email dialog | Opened with Draft email. To, CC (the contact's Salesforce account team and fixed addresses, plus 'More addresses'), Subject and Body, all editable. Open draft in Outlook, Open draft in mail app or Copy body. Nothing is sent from s1am: you paste the body and press Send in your mail client. 'Email template (HTML)' lets you change and Save template, or Use built-in. |
| Possible duplicates dialog | Shown when a form response looks like a request added by hand. For each pair: Keep form details, Keep hand-entered details or Not a duplicate. Notes, tenant, console target and history of the hand-entered row move onto the form response. |

**Data:** Reads the Forms export workbook from Downloads (or [eap] form_path), Salesforce (read-only queries, after your browser sign-in) and SentinelOne consoles (read-only GET of the account). The page itself changes nothing in SentinelOne or Salesforce. The only path to a SentinelOne change is Edit account, which opens the Account Editor: its saves are a dry run by default, and a real write needs Dry run unticked and a confirmation. Draft email only opens a draft in your mail client; nothing is sent. Stored on this computer: the tracker in ~/.config/s1am/eap.db; backups and safety copies in ~/.config/s1am/backups/; a custom email template in ~/.config/s1am/eap_email_template.html; Salesforce sign-in tokens in ~/.config/s1am/sf_tokens.json. Excel exports are downloads.

**Command line:** `python -m s1am eap-sync [--path FILE] (import form responses); python -m s1am eap-enrich [--ids 1,2] (match in Salesforce); python -m s1am eap-check [--ids 1,2] (check consoles, read-only); python -m s1am eap-export [FILE] (Excel, default in ~/Downloads); python -m s1am eap-backup [FILE]; python -m s1am eap-restore FILE [--yes] (preview unless --yes); python -m s1am eap-block ID --reason TEXT, or --clear to unblock; python -m s1am eap-seed FILE (one-time import of notes from the old Customer List workbook); python -m s1am sf-check [--login | --logout] (Salesforce sign-in).`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am eap-sync
PYTHONPATH=src python -m s1am eap-enrich
PYTHONPATH=src python -m s1am eap-check
PYTHONPATH=src python -m s1am eap-export
PYTHONPATH=src python -m s1am eap-backup
```

**Tips**

- There is no automatic import: click Import form responses (or run eap-sync) after each new Forms download.
- A Blocked request keeps its status through imports, Salesforce matching and console checks until you unblock it.
- Internal / test rows are left out of the headline counts unless you tick 'include n internal/test'.
- Restore replaces everything in the tracker. The Prompt Tenants audit is in a different file and is never touched by a restore.
- If the summary says the Salesforce library is missing, start the web UI with ./scripts/start.sh or the project's .venv Python.

### Prompt Tenants Management

*Feature flag: `prompt-security`*

Manages the Prompt Security customer tenants under your MSSP API key: their licenses, their users and their Employees policies. Use it to add, change or remove users in one tenant or across many tenants at once.

**Before you start:** A Prompt Security API key, added in the Settings tab. Create keys in Prompt Security under Platform Settings > API Keys. User management needs an Admin key; policy changes need an Editor or Admin key. No SentinelOne token is needed.

**Steps**

1. Open the Settings tab. Enter a Label, the API key and the Console URL (default https://uswest.prompt.security), then click Save key. Click Test connection to check it.
2. Open the Tenants tab to see the customer tenants and their licenses. Click Open on a tenant to work on it.
3. Or pick a tenant with the Tenant picker at the top. 'My own tenant (no target)' works on the key's own tenant.
4. In the Users tab, click Add user, or Edit / Remove on a user row.
5. To add or remove one user across many tenants, use Bulk actions: pick the tenants, pick the action and the user, click Preview (read-only), then Run.
6. In the Policies tab, view each policy's JSON, or click Create Employees policy.

**On the screen**

| Element | What it does |
|---|---|
| Key | The active API key: its label and last 4 characters. |
| Tenant picker | Chooses the tenant that Users and Policies work on. Search by name, display name or exact id. 'My own tenant (no target)' clears the target. |
| Target badge | Shows the x-ps-target-tenant value sent to Prompt Security, or 'no target (own tenant)'. |
| Tenants tab | Name, Display name, Tenant id (with a copy button), Licenses (used/quota per license; hover for expiry) and Open. Search box, Rows per page and a pager. |
| Export CSV | In the Tenants tab: This page, or All tenants (reads every page and their licenses). |
| Users tab | Tiles with the number of users, Admins, Editors, Viewers and whether SAML is configured. Table: Email, Name, Role, Updated, with Edit and Remove. Filters: search name or email, Any role, sort (Email A-Z / Z-A, Role A-Z / Z-A), Rows. |
| Add user | Dialog with Email, Name, Role (Viewer, Editor, Admin) and 'Send invite email'. If the user is already in the tenant, nothing is changed. |
| Edit / Remove (user) | Edit changes the name and role (the email cannot change). Remove takes the user out of this tenant only; they keep access to other tenants. |
| Bulk actions: 1 Tenants | Filter tenants, Select all, Select shown, Clear. Shows how many are selected. |
| Bulk actions: 2 Action | Add user or Remove user, with Email; for Add also Name, Role and Send invite email. |
| Bulk actions: 3 Preview | Preview (read-only) checks each chosen tenant and says what would happen. Nothing is changed. Any change to the selection or the user needs a new preview. |
| Bulk actions: 4 Run | Runs the change on each tenant, one result row per tenant (Tenant, Tenant id, Status, Detail). Removal needs you to type REMOVE first. Retry failed reruns only the failed tenants. Export results CSV saves the results. |
| Policies tab | Name, Type, Policy id, Detectors. Filter by type (Employees, Developers, Homegrown Application, Agentic AI) and Reload. View JSON shows the policy content. |
| Create Employees policy | Dialog with Name and promptContent (JSON; a starting template is filled in). A new policy does nothing until a Security Rule uses it; Security Rules are set in the Prompt Security console. |
| Edit / Delete (policy) | Only for Employees policies. Edit replaces the whole policy: detectors left out are removed and settings this API does not show are reset; you must tick the confirm box. Delete is refused by Prompt Security if it is the tenant's last Employees policy or a Security Rule uses it. |
| Settings: API keys | Label, Key (last 4 only), Console URL, a test result, and Use (make it active), Test connection, Replace and Delete. Delete removes the key from this computer only; it stays valid in Prompt Security until you revoke it there. |
| Settings: Recent changes (audit) | The last 50 changes made from this page: When (UTC), Who, Key, Tenant, Action, Target, Result. |

**Data:** Reads and changes data in Prompt Security through its REST API, using the active key. Add user, Edit, Remove, bulk Run, Create, Edit and Delete policy are real changes in Prompt Security as soon as you confirm them; there is no dry run except the bulk Preview. Nothing is sent to SentinelOne. The API key stays on this computer and never reaches the browser after you save it. Stored on this computer: keys in ~/.config/s1am/prompt_keys.json (readable by you only); every change in the audit table in ~/.config/s1am/prompt.db (who, which key, which tenant, what, result; request bodies are hashed, not stored).

**Tips**

- If a tab says there is no API key yet, add one in Settings first.
- Switching tenants clears the cached users and policies, so the next tab you open reloads from Prompt Security.
- If the key has no customer tenants it may be a plain tenant key: users and policies still work on your own tenant.
- The Tenants table reads licenses only for the rows on the current page.

## Marketplace pages

### Marketplace Connectors

*Feature flag: `marketplace`*

Shows which Singularity Marketplace connectors (data ingest, SIEM, identity, threat intel and others) are installed on every configured console, per account and site, and which have alerts. Use it to answer 'who uses connector X' or 'what does account Y have installed'.

**Before you start:** Saved console profiles with API tokens. The token's user needs the 'Singularity Marketplace - View' permission; a console without it shows an error banner.

**Steps**

1. Open the page. It scans every configured console at once; this can take a moment the first time.
2. Pick a view: Accounts, Connectors or All instances.
3. Narrow the list with the console, connector, status and retention filters, or the search box.
4. Click an account or connector row to expand it. Click an instance row for its details.
5. In the instance details, click Load invocation log or Show config (secrets masked) when you need them.
6. Click Export CSV to download the rows currently shown.

**On the screen**

| Element | What it does |
|---|---|
| Last synced | When the consoles were last read, and how old the cached result is. |
| Refresh | Skips the cache and queries every console again. |
| Export CSV | Downloads the current view with the current filters. |
| Tiles | Consoles scanned (and how many failed), Accounts with connectors, Connector instances, Instances with alerts, Distinct connectors. |
| Console error banners | One per console that could not be read, with the reason. A permission error tells you to grant 'Singularity Marketplace - View' to the API user. |
| Accounts view | One row per account: Console, Account, Account ID, Connectors, Enabled, With alerts, Retention (DV), Last installed, Sites, Connector names. Click a row to see its instances grouped by site, account level or console-wide. |
| Connectors view | One row per connector: Connector, Category, Instances, Enabled, With alerts, Consoles, Accounts, Sites. Click a row to see the accounts that use it; click an account name to jump to it in the Accounts view. |
| All instances view | One row per installed instance: Console, Account, Site, Connector, Instance, Status, Alert, Retention, Creator, Created, Last entity. |
| Instance details | Instance ID, Catalog ID, Scope, Account, Site, Desired / actual status, Alert, account and site Deep Visibility retention, Error log, Creator, Modifier, dates. |
| Load invocation log | Reads the instance's recent log entries from the console (up to 50). |
| Show config (secrets masked) | Reads the instance's configuration fields from the console. Secret values are masked by the server. |
| Filters | All consoles (several allowed), All connectors, Status (Enabled, Disabled, Has alert / error), Retention (Under 30 days, 14, 30, 90, 180 days or more, Not exposed by API). |
| Search box | Searches account, site, connector, instance and creator. |
| Column headers | Click a header to sort; click again to reverse. |

**Data:** Read-only. Reads installed Marketplace applications, the catalog, and account and site retention settings from every configured console. Nothing is installed, removed or switched on or off. Nothing is stored on disk: the scan is kept in memory for 5 minutes, then read again on the next visit (or at once with Refresh).

**Tips**

- The consoles scanned are all saved profiles, unless [marketplace] consoles in ~/.config/s1am/config (or S1AM_MP_CONSOLES) names a shorter list.
- Retention is the Deep Visibility retention: the site value when the API gives one, else the account's.
- An 'account level' instance is one the API reports with no site.

## Usage & Billing pages

### Usage & Billing

*Feature flag: `usage`*

Daily usage from the SentinelOne metering data, rolled up to one billable number per account for a month: CNS, workstations, servers, CWS, Data Ingest, Hyperautomation, Identity and the Prompt meters. Use it to check usage for billing and to export a month once it is final.

**Before you start:** Saved console profiles with API tokens that have 'Metering Reports - View'. The console's MGMT API token is used (no separate PowerQuery token is needed). Consoles without metering show in the health strip.

**Steps**

1. Pick the billing month.
2. If the month has no data or is out of date, click Sync month and wait; the page refreshes when the sync ends.
3. Check the health strip: each console shows whether it has data, and why not if it does not.
4. Use the product chips to show or hide products, and the rule menu in a column header to change how a product rolls up.
5. Click an account row to open its drawer with the daily trend per product and its sites.
6. Use Export for a CSV or Excel file. When every day of the month is final, use 'Finalize for billing'.

**On the screen**

| Element | What it does |
|---|---|
| Last sync | When the last sync ran and for which month, or 'Syncing <month>...' while one runs. |
| Sync month | Fetches the chosen month from every console (or only the consoles selected). Live days are fetched again; archived (final) days are kept. |
| Export | CSV - accounts; CSV - sites (reads every site from the consoles now and can take minutes); Excel - accounts (a sheet per product); Excel - sites; Finalize for billing - Excel, accounts (only when no day of the month is still live). |
| Health strip | One chip per console: data (reports found), not synced, no token, token lacks Metering Reports - View, metering not enabled, no reports yet, or error. Click a chip to filter to that console. |
| Month | The billing month. |
| All consoles | Limits the table to one or more consoles. |
| Product chips | Turn each product column on or off. Hover for the full name and how it is counted. |
| Search box | Searches account, account ID and Salesforce ID. |
| Show zero-usage accounts | Accounts whose every product is zero are hidden unless this is ticked. The count of hidden accounts is shown next to it. |
| Table | Console, Account, Account ID, Salesforce ID, State, then one column per product with its unit and rollup rule (peak day, average, month end or sum). Click a header to sort. A small 'p' marks a value that is still provisional. |
| State | final: every day is archived. provisional: some days are still live and can change. |
| Total row | Sums the rows shown; with a search, only the filtered rows. |
| Account drawer | Billable this month: one card per product with the value, the rule, the number of days, how many are live, and a daily chart (live days drawn dashed). Sites: the account's sites, read from the console when you open it, with a refresh link. Click a site for its own cards and '<- Back to account'. |

**Data:** Read-only against SentinelOne: it reads the metering datasource (PowerQuery) and, for the CWS columns, an inventory snapshot of assets taken at sync time. Nothing is changed in SentinelOne. Stored on this computer: daily account-level rows, names and console status in ~/.config/s1am/usage.db; the day of the last scheduled run in ~/.config/s1am/scheduler_state.json. Site rows are not stored; they are read from the console when you open an account (kept in memory for 10 minutes) or when you export at site level.

**Command line:** `python -m s1am usage-sync [--month YYYY-MM] [--consoles USEA1,EUCE1] [--force] (default: the previous and the current month, all consoles; --force fetches archived days again).`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am usage-sync
PYTHONPATH=src python -m s1am usage-sync --month 2026-11 --consoles USEA1
```

**Tips**

- While the web server runs, it syncs the previous and the current month once a day, at 14:00 local time by default (or at the first check after that if the server started later). SentinelOne publishes a day about 12:15 UTC the next day. Change the hour with daily_sync_hour or turn it off with daily_sync = false in the [usage] section of ~/.config/s1am/config.
- Data lags about two days. The last days of a month stay provisional until SentinelOne archives them.
- Only one sync runs at a time; Sync month is greyed out while one is running.
- The consoles synced are all saved profiles, unless [usage] consoles (or S1AM_USAGE_CONSOLES) names a shorter list.
- A summary that takes longer than 45 seconds answers 'still being computed'. Click Retry a minute later.

### Prompt Security (Usage & Billing tab)

*Feature flag: `usage`*

The Prompt Security view of Usage & Billing. It lists the accounts with Prompt meters for the month (seats and usage counts), with each account's Prompt console, tenant name and admins as read from its SentinelOne console, and its Salesforce tenant and billable Prompt quantity. Accounts that Salesforce lists with a Prompt Security line but no usage are shown too.

**Before you start:** The same console tokens as Usage & Billing (Metering Reports - View) and a synced month. A Salesforce sign-in for the Salesforce columns; without it the page shows a 'Sign in to Salesforce' button.

**Steps**

1. Pick the month. If there is no data, click Sync month.
2. The first time a month is opened, the tenant details are read on their own. To read them again, click Refresh tenant details.
3. If Salesforce asks, click Sign in to Salesforce and finish the sign-in in the browser.
4. Click an account row to see its Prompt tenant, its Salesforce details and the daily trend of each Prompt meter.
5. Click Export, then 'CSV - Prompt Security table' to download what is shown.

**On the screen**

| Element | What it does |
|---|---|
| Refresh tenant details | Reads every listed account again from its SentinelOne console (Prompt console URL, tenant name, admins) and from Salesforce (tenant and Prompt quantities). Read-only. |
| Sync month | Same as on Usage & Billing: fetches the month's metering data from every console. |
| Export | CSV - Prompt Security table: consoles, tenants, admins, Salesforce fields and the meters shown. Built in the browser from the rows on screen. |
| Health strip | One chip per console showing whether it has metering data. Click to filter. |
| Month / All consoles / Search / Show zero-usage accounts | As on Usage & Billing. The search also covers tenant names and admins. |
| Product chips | Only the Prompt meters: Prompt Emp (Employees seats), Prompt Dev (AI Code Assistants seats), Prompt Apps (Homegrown App calls), Prompt Agentic (Agentic AI events), Prompt RT (AI Red Teaming attacks). |
| Prompt Console | Link to the Prompt Security console that hosts the tenant. A dash means no Prompt console is known for that region or there is no tenant. |
| Tenant | The Prompt tenant name on the SentinelOne account. 'no account tenant' means the usage may belong to a site-level tenant. |
| Admins | The Prompt admins set on the account. |
| Salesforce tenant | The Salesforce tenant status (contract, trial, expired...) and account, or 'no Salesforce tenant'. |
| Prompt billable | The current Salesforce quantity on the Prompt Security (billable) line. 'blank in SF' means the line has no quantity; 'not in SF' means there is no Prompt line. Hover for month max, purchased and trial. |
| State | final, provisional, or 'no usage' for accounts listed only because Salesforce has a Prompt line. |
| Account drawer | Prompt Security tenant (console, tenant name, admins, Prompt SKUs, account type, when read), Salesforce (tenant, status, account, owner, EDR product, term end, and a table of Prompt quantities per service line) and Billable this month (cards with daily charts) plus Sites. |

**Data:** Read-only. Reads metering data and account details (GET of each account) from SentinelOne, and Prompt quantities from Salesforce with read-only queries. Nothing is changed in SentinelOne or Salesforce. Stored on this computer in ~/.config/s1am/usage.db (meters, tenant details and the Salesforce details); Salesforce sign-in tokens in ~/.config/s1am/sf_tokens.json.

**Command line:** `python -m s1am usage-sync [--month YYYY-MM] [--consoles ...] [--force] syncs the meters. Tenant and Salesforce details have no CLI command; use Refresh tenant details.`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am usage-sync
```

**Tips**

- The Prompt meters for a day land about 12:15 UTC the next day, so the daily sync runs at 14:00 local by default.
- Seat meters (Employees, AI Code Assistants) use the highest day of the month; usage meters (calls, events, attacks) are summed.
- Without force, Refresh tenant details keeps accounts read in the last 24 hours; the button always reads again.
- Salesforce has little Prompt billing data, so 'blank in SF' and 'not in SF' are common.

## Churn pages

### Platform Churn

*Feature flag: `churn`*

Shows churn across all consoles from the SentinelOne activity log: agents uninstalled and agents moved to another console. Where an agent moved to is the competitor indicator. Events are kept for good, so you can see trends by month, quarter or year, per account and per competitor, and build an executive report (LWT-2192).

**Before you start:** Saved console profiles with API tokens that have 'Activities - View'. A Salesforce sign-in is optional; when signed in, a sync also fills in Salesforce account names.

**Steps**

1. Click Sync now to pull new activity from every console. The first sync of a console reaches back 365 days.
2. Pick the range (Last 6 months to Last 10 years) and Monthly, Quarterly or Yearly.
3. Narrow it with the console, destination and indicator filters, or the search box.
4. Read the tiles and the Trend chart. Switch the chart between By indicator, By destination and By competitor.
5. Use the Accounts, Competitors and Devices tabs below the chart. Click a row to open the account drawer.
6. In Competitors, click Edit to rename a competitor or change its kind.
7. Click Generate report for a PowerPoint deck and an Excel file, or Export for CSV or Excel.

**On the screen**

| Element | What it does |
|---|---|
| Last sync | When activity was last pulled, or 'Syncing...'. |
| Sync now | Pulls new activity from every console (or the consoles selected). Incremental and read-only. |
| Generate report | Opens the Generate churn report dialog: Period (Last 3 to 24 months or a custom range), Group by (Month, Quarter, Year), Consoles, Moved to (Any destination, Competitor, Other SentinelOne console), Contents (Share: account names only, no IDs or console addresses; Full: account IDs, Salesforce names, console addresses), Files (PowerPoint, Excel). Generate and download builds it from the data held now. |
| Export | CSV - devices (latest record per device), CSV - accounts, CSV - trend per period, Excel - trend, accounts, destinations, devices. |
| Health strip | One chip per console with the date of its last event, or why it failed (not synced, token rejected, token lacks Activities - View, no activities API, timed out, no token). Click to filter. |
| Range | Last 6, 12 or 24 months, Last 3, 5 or 10 years, ending this month. |
| Monthly / Quarterly / Yearly | How the trend and the counts are grouped. A device counts once per period. |
| All consoles | Limits everything to one or more consoles. |
| Destination | Only devices moved to: Competitor, Other SentinelOne console, Unknown destination or Internal (N-able). |
| Indicator chips | Turn indicators on or off: Move cmd (move to another console commanded), Moved (move completed), Uninstall (agent uninstalled). Indicators switched off in indicators.json are listed as '+n off'. |
| Search box | Searches account, Salesforce, device and destination. |
| Tiles | devices churned, uninstalled, moved to another console, moved outside N-able, accounts affected, top competitor. |
| Trend chart | Devices churned per period, stacked By indicator, By destination (moves only, by where the agents went) or By competitor (moves only; a vendor's consoles grouped together). |
| Accounts tab | Console, Account, Salesforce, Devices (and events), one column per indicator, Destinations, Last event, Trend sparkline. |
| Competitors tab | Competitor, Kind, Consoles, Devices, Accounts, Last event. Click a row to see its destination consoles. Edit renames the competitor, sets its kind and a note for all its consoles. Edit console moves one console to another group or gives it its own label and kind; Follow group drops that. |
| Devices tab | When (UTC), Console, Account, Site, Device, Indicator, By, Destination. The latest record per device; the first 2000 are loaded, export for all. |
| Account drawer | Tiles (devices churned, events, sites affected), the Salesforce account, a chart per period, the sites affected and the devices with their latest record. |

**Data:** Read-only against SentinelOne: it reads the activity log (uninstall and move activities). Optional Salesforce lookups are read-only. Competitor and console labels you edit are stored locally and never sent anywhere. Stored on this computer: every event, plus labels and sync state, in ~/.config/s1am/churn.db; the day of the last scheduled run in ~/.config/s1am/scheduler_state.json. Reports and exports are downloads built from churn.db without contacting SentinelOne.

**Command line:** `python -m s1am churn-sync [--consoles USEA1,EUCE1] [--backfill-days 365]; python -m s1am churn-report [--months N | --from YYYY-MM --to YYYY-MM] [--granularity month|quarter|year] [--consoles all|USEA1,...] [--destination competitor,...] [--indicators uninstalled,move_completed] [--format pptx,xlsx] [--preset share|full] [--out FOLDER].`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am churn-sync
PYTHONPATH=src python -m s1am churn-report --months 12 --format xlsx --out ~/Downloads
PYTHONPATH=src python -m s1am churn-report --from 2026-01 --to 2026-11 --granularity quarter --destination competitor
```

**Tips**

- While the web server runs, it pulls new activity once a day at 05:00 local by default (or at the first check after that if the server started later), so events are captured before the console ages them out. Change the hour with daily_sync_hour, the first-sync reach with backfill_days, or turn it off with daily_sync = false in the [churn] section of ~/.config/s1am/config.
- Only one sync runs at a time. If Sync now says a sync is already running, the page updates when it finishes.
- Destination consoles are grouped by tenant slug, so usea1-ninjaone2 and euce1-ninjaone are both NinjaOne.
- Use the Share preset for reports that leave the team; the Full version has account IDs and console addresses.
- A report for a long period can take up to a minute; the browser gives up after 4 minutes.

## XDR / Data Lake pages

### Third-Party Data Ingest Check

*Feature flag: `xdr`*

Finds sites that receive non-SentinelOne data in the data lake (dataSource.vendor is not SentinelOne). Use it to see which customers send third-party logs, per site, across consoles.

**Before you start:** Each ticked console needs its MGMT API token saved in its profile; the PowerQuery searches use it. Consoles without a token are skipped without a message.

**Steps**

1. Tick the consoles to query, or tick All Consoles.
2. Set Time Range (default 36h), for example 7d or 31d.
3. Click Run. Each console first runs a quick probe; only consoles with hits run the site-level query.
4. Read the rows: one per site with third-party events, with the event count.

**On the screen**

| Element | What it does |
|---|---|
| Consoles to query | Tick boxes for each saved console. |
| All Consoles | Ticks or clears every console. |
| Time Range | How far back to look: a relative time such as 36h, 7d or 31d, or a date such as 2026-12-01. Default 36h. Wrong values are flagged under the field. |
| Run | Off until at least one console is ticked. |
| console | Column: the console the site is on. |
| account.id / account.name | Columns: the account. A console that failed shows ERROR here with the error text in account.name. |
| site.id / site.name | Columns: the site receiving third-party data. |
| SiteCount | Column: number of non-SentinelOne events for that site in the time range. Sorted highest first, up to 1000 sites per console. |
| Table / Json tabs | The rows as a table, or JSON. |
| Copy / Download | Copy the open tab, or save the table as s1am-third-party-ingest.csv. |

**Data:** Runs read-only PowerQuery searches (/sdl/api/powerQuery) on each console: a one-row probe, then a count grouped by account and site. Writes nothing to SentinelOne and stores nothing locally.

**Tips**

- '(no rows)' means none of the ticked consoles had third-party data, or they had no saved token. Check the console's token if you expected hits.
- Each console has 120 seconds to answer.
- Longer time ranges make the query slower.

## Advanced pages

### Raw API Call

*Feature flag: `advanced`*

Calls any SentinelOne MGMT API v2.1 endpoint on the active console, for anything the other pages do not cover. Meant for people who know the API.

**Before you start:** The active console must have a MGMT API token saved in Credentials.

**Steps**

1. Pick the console in the top bar.
2. Choose the HTTP Method.
3. Type the API Path relative to /web/api/v2.1, for example accounts or sites/123/policy.
4. Add Query Params as key=value pairs separated by commas, if any.
5. For POST, PUT or PATCH, paste a JSON Payload.
6. Tick Dry Run first to see exactly what would be sent, then untick it and Run for real.

**On the screen**

| Element | What it does |
|---|---|
| HTTP Method | GET, POST, PUT, DELETE or PATCH. Default GET. |
| API Path | Required. The endpoint path after /web/api/v2.1/, e.g. accounts or sites/123/policy. |
| Query Params | Optional. key=value,key2=value2. Each pair is sent as a query parameter. |
| JSON Payload | Optional. Must be a JSON object or array. Switched off for GET (a GET sends no payload). |
| Dry Run | Sends nothing: shows the method, full URL, params and payload that would be sent (no token), with a Dry Run badge. |
| Display As | Which result tab opens first: table, json or csv. |
| Run | Sends the request, or the dry run. |
| CLI line ($ s1am ...) | The same call as a CLI command. |
| Table / Json / Raw tabs | A table when the answer has a data list, the answer as JSON, and the raw output. |
| Copy / Download | Copy the open tab, or save it as s1am-raw.csv / .json / .txt. |

**Data:** Reads or writes whatever the call does, on the active console. There is no confirmation and no audit here: POST, PUT, PATCH and DELETE change the real console the moment you Run without Dry Run. Nothing is stored locally.

**Command line:** `python -m s1am raw METHOD PATH [--param key=value ...] [--payload '{...}'] [--dry-run]`

**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, `source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):

```bash
PYTHONPATH=src python -m s1am --profile USEA1 raw GET sites --param limit=5
PYTHONPATH=src python -m s1am --profile USEA1 raw PUT accounts/<account_id> --payload '{"data": {"name": "New name"}}' --dry-run
```

**Tips**

- Check the console in the top bar before any write.
- Use Dry Run to check the URL and payload before a write.
- API reference: docs/cheatsheet.md in the repository for the most used endpoints.
- The run stops after 180 seconds.
