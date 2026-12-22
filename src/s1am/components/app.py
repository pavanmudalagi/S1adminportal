"""Flask web application providing a browser UI for s1am."""
import concurrent.futures
import datetime
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from flask import Flask, Response, jsonify, render_template, request, session, stream_with_context

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent  # repo root


def _persistent_secret_key() -> bytes:
    """Return a stable secret key, creating and saving it on first run."""
    if env_key := os.environ.get("S1AM_SECRET_KEY"):
        return env_key.encode() if isinstance(env_key, str) else env_key
    key_path = Path.home() / ".config" / "s1am" / "web_secret.key"
    if key_path.exists():
        return key_path.read_bytes()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = os.urandom(32)
    key_path.write_bytes(key)
    key_path.chmod(0o600)  # owner read/write only
    return key


app = Flask(__name__, template_folder="templates")
app.secret_key = _persistent_secret_key()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


@app.before_request
def _local_only():
    host = (request.host or "").rsplit(":", 1)[0].lower()
    if host not in _ALLOWED_HOSTS:
        return jsonify({"error": "Forbidden host"}), 403
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.headers.get("X-S1AM") != "1":
        return jsonify({"error": "Missing X-S1AM header"}), 403


@app.after_request
def _security_headers(resp):
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    return resp
# Re-read index.html when it changes, so page edits show on a browser refresh without a server restart.
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True

_log = logging.getLogger(__name__)


# Error text from a traceback or the CLI names files by absolute path (/Users/<name>/Codes/...). The page shows
# them relative: repo paths from the repo root, other home paths from ~.
_PATH_PREFIXES = sorted({str(BASE_DIR) + os.sep, str(Path.home())}, key=len, reverse=True)
_ERROR_KEYS = ("error", "stderr", "message", "detail", "salesforce_error")


def _scrub_paths(text):
    if not isinstance(text, str):
        return text
    for prefix in _PATH_PREFIXES:
        text = text.replace(prefix, "" if prefix.endswith(os.sep) else "~")
    return text


@app.after_request
def _scrub_error_paths(resp):
    """Shorten local paths in the error fields of JSON responses (not in data rows)."""
    if resp.mimetype != "application/json" or resp.direct_passthrough or resp.is_streamed:
        return resp
    raw = resp.get_data()
    if not any(p.encode() in raw for p in _PATH_PREFIXES):
        return resp
    try:
        body = resp.get_json(silent=True)
    except Exception:
        return resp
    if not isinstance(body, dict) or not any(isinstance(body.get(k), str) for k in _ERROR_KEYS):
        return resp
    changed = {k: _scrub_paths(body[k]) for k in _ERROR_KEYS if isinstance(body.get(k), str)}
    if any(changed[k] != body[k] for k in changed):
        resp.set_data(json.dumps({**body, **changed}))
    return resp

from s1am import __version__ as _VERSION
from s1am import account_fields, licenses


# ─── Field Helpers ────────────────────────────────────────────────────────────

def _out_fields(include_columns=True):
    f = [
        {"id": "format", "label": "Display As", "type": "select",
         "options": ["table", "json", "csv"], "default": "table"},
    ]
    if include_columns:
        f.append({"id": "columns", "label": "Columns (comma-separated)", "type": "text",
                  "placeholder": "e.g. id,name,createdAt", "optional": True})
    return f


def _list_fields(search_label="Search", search_ph="Filter by name"):
    return [
        {"id": "search", "label": search_label, "type": "text",
         "placeholder": search_ph, "optional": True},
        {"id": "limit", "label": "Limit", "type": "number",
         "placeholder": "Max items per page", "optional": True},
        {"id": "all_pages", "label": "Fetch all pages", "type": "checkbox"},
    ] + _out_fields()


# ─── CLI Arg Builders ─────────────────────────────────────────────────────────

def _out_args(f):
    # Always fetch JSON from the CLI; the browser handles table/csv rendering.
    # --columns is still forwarded because it filters the API response server-side.
    args = []
    if f.get("columns"):
        args += ["--columns", f["columns"]]
    return args


def _list_args(cmd_parts, f):
    args = list(cmd_parts)
    if f.get("search"):
        args += ["--search", f["search"]]
    if f.get("limit"):
        args += ["--limit", str(f["limit"])]
    if f.get("all_pages"):
        args += ["--all"]
    args += _out_args(f)
    return args


# ─── Command Definitions ──────────────────────────────────────────────────────

COMMANDS = [
    # Accounts
    {
        "id": "accounts",
        "category": "Accounts",
        "icon": "🏢",
        "label": "Accounts",
        "description": (
            "Browse the active console's accounts the way the console's Settings › Scopes › Accounts page does: "
            "filter by name, SKU, module, state and type, sort, choose columns, export, and open an account in the editor."
        ),
        "requires": "mgmt",
        "type": "accounts-table",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "accounts-filter",
        "category": "Accounts",
        "icon": "🔎",
        "label": "Settings Filter",
        "description": (
            "Find every account on one, several or all consoles by account settings (Remote Shell, Marketplace Access, "
            "consolidation level, retention), SKUs and add-ons. Read-only."
        ),
        "requires": "none",
        "type": "accounts-filter",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "edit-account",
        "category": "Accounts",
        "icon": "🖊️",
        "label": "Edit Account",
        "description": "Interactively edit an account's name, SKUs (with surface counts), add-on modules, and platform settings using a Salesforce tenant name.",
        "requires": "mgmt",
        "type": "account-editor",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "eap-tracker",
        "category": "Prompt Security",
        "icon": "🧭",
        "label": "EAP Request Tracker",
        "description": (
            "Prompt Security early-access requests from the Microsoft Forms workbook, enriched from "
            "Salesforce (account, country, contract tenant, agents) and cross-checked on the SentinelOne "
            "console (is Prompt enabled, tenant name, first users)."
        ),
        "requires": "none",
        "type": "eap-tracker",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "prompt-tenants",
        "category": "Prompt Security",
        "icon": "🛡️",
        "label": "Prompt Tenants Management",
        "description": (
            "Prompt Security child tenants of an MSSP: their users (list, add, change role, remove, bulk across tenants) "
            "and Employees policies. Calls go through the portal; the API key never reaches the browser."
        ),
        "requires": "none",
        "type": "prompt-tenants",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "marketplace",
        "category": "Marketplace",
        "icon": "🔌",
        "label": "Marketplace Connectors",
        "description": (
            "Singularity Marketplace connectors (data ingest, SIEM, identity, threat intel…) installed on every "
            "configured console: one row per account, drill down to site and instance, reverse view per connector. "
            "Read-only."
        ),
        "requires": "none",
        "type": "marketplace",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "usage",
        "category": "Usage & Billing",
        "icon": "📊",
        "label": "Usage & Billing",
        "description": (
            "Daily usage from the SDL metering datasource rolled up to a billable number per account and site "
            "(CNS, CWS, Data Ingest, Identity…). Peak / average / month-end / sum rules from products.json."
        ),
        "requires": "none",
        "type": "usage",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "prompt-security",
        "category": "Usage & Billing",
        "icon": "🛡️",
        "label": "Prompt Security",
        "description": (
            "Prompt Security tenants behind the Prompt meters: each account's Prompt console URL, tenant name and "
            "admins (read from the account on its console) next to its seat and usage counts for the month."
        ),
        "requires": "none",
        "type": "usage",
        "view": "prompt",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "churn",
        "category": "Churn",
        "icon": "📉",
        "label": "Platform Churn",
        "description": (
            "Churn trend across consoles from SentinelOne activity indicators: agents uninstalled and agents moved to "
            "another console (the target console is the competitor indicator). Stored for good, rolled up by month, "
            "quarter or year. LWT-2192."
        ),
        "requires": "none",
        "type": "churn",
        "fields": [],
        "build_args": lambda f: [],
    },
    {
        "id": "list-console-modules",
        "category": "Accounts",
        "icon": "📦",
        "label": "Console SKUs & Modules",
        "description": "List the licenses on each selected console, one line each, like the console's Available licenses page: license name, product family and quantity, with the number of accounts that have it.",
        "requires": "none",
        "console_field": "profiles",
        "fields": [
            {"id": "profiles", "type": "console-selector",
             "label": "Consoles to query"},
        ],
        "build_args": lambda f: [],
    },
    {
        "id": "lookup-accounts-bulk",
        "category": "Accounts",
        "icon": "📋",
        "label": "Bulk lookup (Excel/CSV)",
        "description": "Upload an Excel or CSV file with two columns — Console URL and Account Name — to resolve Account IDs across multiple consoles. Download the template below for the exact layout.",
        "requires": "none",
        "file_field": "excel_file",
        "fields": [
            {
                "id": "excel_file",
                "label": "Column A: Console URL · Column B: Account Name",
                "type": "file",
                "accept": ".xlsx,.xls,.csv",
            },
        ],
        "build_args": lambda f: [],
    },
    # Sites
    {
        "id": "list-sites",
        "category": "Sites",
        "icon": "🌐",
        "label": "List Sites",
        "description": "List all sites. Use Columns filter with accountId=<id> for a single account.",
        "requires": "mgmt",
        "fields": _list_fields("Search by Name"),
        "build_args": lambda f: _list_args(["list-sites"], f),
    },
    {
        "id": "sites-with-data-ingest",
        "category": "Sites",
        "icon": "📥",
        "label": "Sites with Data Ingest & Retention",
        "description": "List all sites that have a Data Ingest add-on enabled with any retention add-on selected. Shows Account ID, Account Name, Site Name, and Data Ingest selection.",
        "requires": "mgmt",
        "fields": [
            {"id": "account_id", "label": "Account ID", "type": "text",
             "placeholder": "Optional — leave blank for all accounts", "optional": True},
        ] + _out_fields(include_columns=False),
        "build_args": lambda f: (
            ["sites-with-data-ingest"]
            + (["--account-id", f["account_id"]] if f.get("account_id") else [])
        ),
    },
    # Agents
    {
        "id": "list-agents",
        "category": "Agents",
        "icon": "🖥️",
        "label": "List Agents",
        "description": "List agents/endpoints. Search filters by computer name.",
        "requires": "mgmt",
        "fields": _list_fields("Search by Computer Name", "Filter by hostname"),
        "build_args": lambda f: _list_args(["list-agents"], f),
    },
    {
        "id": "agent-count",
        "category": "Agents",
        "icon": "📊",
        "label": "Agent Count by Platform",
        "description": "Health check: total installed agents per console, broken down by OS (Windows, Windows Legacy, macOS, Linux) and by machine type (Desktop, Laptop, Server, Kubernetes, ECS, Storage), with a total row across the selected consoles.",
        "requires": "none",
        "console_field": "profiles",
        "stream_url": "/api/agent-count-stream",
        "totals": True,
        "fields": [
            {"id": "profiles", "type": "console-selector", "label": "Consoles to query"},
        ],
        "build_args": lambda f: [],
    },
    {
        "id": "agent-version-count",
        "category": "Agents",
        "icon": "🔢",
        "label": "Agent Count by Version",
        "description": "Installed agents per agent version and OS on each console, like the console's Version filter, with per-console columns and a total row. Slow on big consoles: one call per version found.",
        "requires": "none",
        "console_field": "profiles",
        "stream_url": "/api/agent-version-count-stream",
        "fields": [
            {"id": "profiles", "type": "console-selector", "label": "Consoles to query"},
        ],
        "build_args": lambda f: [],
    },
    {
        "id": "export-agent-passphrases",
        "category": "Agents",
        "icon": "🔑",
        "label": "Export Agent Passphrases",
        "description": "Fetch passphrases for all agents in an account (GET /agents/passphrases). Use 'Fetch all pages' to get every agent.",
        "requires": "mgmt",
        "fields": [
            {"id": "account_id", "label": "Account ID", "type": "text",
             "placeholder": "Required — account to export passphrases for"},
        ] + _out_fields(include_columns=False),
        "build_args": lambda f: (
            ["export-agent-passphrases", "--all", "--limit", "1000"]
            + (["--account-id", f["account_id"]] if f.get("account_id") else [])
        ),
    },
    {
        "id": "latest-agent-versions",
        "category": "Agents",
        "icon": "🔄",
        "label": "Latest Agent Versions",
        "description": "Show the latest GA 64-bit agent package version (Windows, Linux, macOS) per console.",
        "requires": "none",
        "console_field": "profiles",
        "stream_url": "/api/agent-versions-stream",
        "fields": [
            {"id": "profiles", "type": "console-selector", "label": "Consoles to query"},
        ],
        "build_args": lambda f: [],
    },
    {
        "id": "ga-versions",
        "category": "Agents",
        "icon": "🏷️",
        "label": "Latest GA Versions",
        "description": (
            "Latest GA agent version per OS (global packages only, SP releases included) on every configured console, "
            "with the consoles that are behind the newest. Read-only."
        ),
        "requires": "none",
        "type": "ga-versions",
        "fields": [],
        "build_args": lambda f: [],
    },
    # XDR / Data Lake
    {
        "id": "third-party-ingest",
        "category": "XDR / Data Lake",
        "icon": "🔎",
        "label": "Third-Party Data Ingest Check",
        "description": "Find all sites receiving non-SentinelOne data (dataSource.vendor != 'SentinelOne'). Runs the probe query across all selected consoles in parallel; drills into site-level counts for any console that has hits.",
        "requires": "none",
        "console_field": "profiles",
        "stream_url": "/api/third-party-ingest-stream",
        "fields": [
            {"id": "profiles", "type": "console-selector", "label": "Consoles to query"},
            {"id": "start_time", "label": "Time Range", "type": "text",
             "placeholder": "e.g. 36h, 7d, 31d", "default": "36h"},
        ],
        "build_args": lambda f: [],
    },
    # Advanced
    {
        "id": "raw",
        "category": "Advanced",
        "icon": "🔧",
        "label": "Raw API Call",
        "description": "Call any SentinelOne MGMT API endpoint directly.",
        "requires": "mgmt",
        "fields": [
            {"id": "method", "label": "HTTP Method", "type": "select",
             "options": ["GET", "POST", "PUT", "DELETE", "PATCH"], "default": "GET"},
            {"id": "path", "label": "API Path", "type": "text",
             "placeholder": "e.g. accounts  or  sites/123/policy"},
            {"id": "param", "label": "Query Params", "type": "text",
             "placeholder": "key=value,key2=value2", "optional": True},
            {"id": "payload", "label": "JSON Payload", "type": "textarea",
             "placeholder": '{"key": "value"}', "optional": True},
            {"id": "dry_run", "label": "Dry Run", "type": "checkbox"},
        ] + _out_fields(include_columns=False),
        "build_args": lambda f: (
            ["raw", f.get("method") or "GET", f["path"]]
            + [item for p in (f.get("param") or "").split(",")
               if p.strip() for item in ["--param", p.strip()]]
            + (["--payload", f["payload"]] if f.get("payload") else [])
            + (["--dry-run"] if f.get("dry_run") else [])
            + _out_args(f)
        ),
    },
]

_COMMAND_MAP = {c["id"]: c for c in COMMANDS}

# Serialisable subset (no build_args lambda) sent to the frontend
COMMANDS_JSON = [
    {k: v for k, v in cmd.items() if k != "build_args"}
    for cmd in COMMANDS
]


# ─── Credential Helpers ───────────────────────────────────────────────────────

_config_load_lock = threading.Lock()


def _load_config_silent(profile=None):
    """Load Config from file/env without blocking on interactive stdin prompt."""
    import io
    with _config_load_lock:
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("")  # isatty() → False, so _prompt_missing_values skips
        try:
            from s1am.api.config import Config
            return Config(profile=profile)
        except Exception:
            return None
        finally:
            sys.stdin = old_stdin


def _active_profile():
    """Return the active profile name stored in the session, or None."""
    return session.get("profile") or None


_SECRET_SESSION_KEYS = ("api_token", "pq_token", "base_url", "auth_prefix")


@app.before_request
def _no_secrets_in_the_cookie():
    """Tokens are never kept in the browser. Older versions put Credentials-dialog values in the (signed, not
    encrypted) session cookie; drop them so a cookie from before this change no longer carries a token."""
    if any(k in session for k in _SECRET_SESSION_KEYS):
        for k in _SECRET_SESSION_KEYS:
            session.pop(k, None)


def _resolved_creds():
    """
    Return (base_url, api_token, pq_token, auth_prefix) for the active console:
      environment variables  >  the active profile's section in ~/.config/s1am/config
    Tokens live only on this computer (the config file, owner-only) and are never sent to the browser.
    """
    cfg = _load_config_silent(profile=_active_profile())
    base_url    = os.environ.get("S1_BASE_URL", "")         or (cfg.base_url          if cfg else "")
    api_token   = os.environ.get("S1_API_TOKEN", "")        or (cfg.api_token         if cfg else "")
    pq_token    = os.environ.get("S1_POWERQUERY_TOKEN", "") or (cfg.powerquery_token  if cfg else "")
    auth_prefix = os.environ.get("S1_AUTH_PREFIX", "")      or (cfg.auth_prefix       if cfg else "")
    return base_url, api_token, pq_token, auth_prefix


def _session_env():
    """Build subprocess env: OS env overridden by resolved creds (session > env > config file)."""
    base_url, api_token, pq_token, auth_prefix = _resolved_creds()
    env = dict(os.environ)
    # The CLI runs as `python -m s1am`: give it the directory this package was imported from, so it works whether or
    # not s1am is pip-installed into the venv (run_web.py only puts src/ on its own sys.path, not the child's).
    pkg_root = str(Path(__file__).resolve().parent.parent.parent)
    env["PYTHONPATH"] = os.pathsep.join([pkg_root] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and p != pkg_root])
    if base_url:    env["S1_BASE_URL"]             = base_url
    if api_token:   env["S1_API_TOKEN"]             = api_token
    if pq_token:    env["S1_POWERQUERY_TOKEN"]      = pq_token
    if auth_prefix: env["S1_AUTH_PREFIX"]           = auth_prefix
    return env


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/version")
def get_version():
    return jsonify({"version": _VERSION})


@app.route("/api/commands")
def get_commands():
    """The pages the UI shows: only those of the features switched on from the command line (s1am.features).
    UI level only: hidden pages keep their data and their API routes; nothing here can change the flags."""
    from s1am import features as _ft
    pages = _ft.visible_pages()
    return jsonify([c for c in COMMANDS_JSON if c["id"] in pages])


@app.route("/api/help")
def get_help():
    """Help text for the (?) buttons: general sections plus the pages that are shown (see components/help.py)."""
    from . import help as _help
    return jsonify(_help.for_ui())


@app.route("/api/features")
def get_features():
    """Read-only: which features are on, for the page (sub-features such as the Agent releases card) and the help."""
    from s1am import features as _ft
    act = _ft.active()
    return jsonify({
        "enabled": act,
        "source": _ft.source(),
        "features": [{"name": n, "title": t, "description": d, "on": n in act} for n, (t, _p, d) in _ft.FEATURES.items()],
    })


def _any_profile_has_token() -> bool:
    """Return True if any saved profile config file contains an api_token."""
    try:
        from s1am.api.config import Config
        for profile_id in (Config.list_consoles() or []):
            cfg = _load_config_silent(profile=profile_id)
            if cfg and cfg.api_token:
                return True
    except Exception:
        pass
    return False


def _status_payload():
    """The one console/credential state the page gates on (/api/status and every console switch return it).

    console_state: "none" (no console picked and no URL), "no_credentials" (a console is picked but nothing is saved for
    it), "no_token" (a URL but no MGMT token) or "ok". Never contains a token."""
    base_url, api_token, pq_token, _ = _resolved_creds()
    profile = _active_profile()
    mgmt_ok = bool(base_url and api_token)
    pq_ok   = bool(base_url and (pq_token or api_token))   # PowerQuery calls use the MGMT token unless a PowerQuery token is saved
    state = "ok" if mgmt_ok else "no_token" if base_url else "no_credentials" if profile else "none"
    return {
        "mgmt_configured":   mgmt_ok,
        "pq_configured":     pq_ok,
        "base_url":          base_url,
        "active_profile":    profile,
        "console_state":     state,
        "has_session_creds": False,
        "has_saved_tokens":  mgmt_ok or pq_ok or _any_profile_has_token(),
    }


@app.route("/api/status")
def get_status():
    return jsonify(_status_payload())


_LABELS_FILE = Path.home() / ".config" / "s1am" / "web_labels.json"


def _load_labels() -> dict:
    """Load display-name labels from ~/.config/s1am/web_labels.json."""
    try:
        return json.loads(_LABELS_FILE.read_text())
    except Exception:
        return {}


def _save_labels(labels: dict) -> None:
    _LABELS_FILE.parent.mkdir(parents=True, exist_ok=True)
    _LABELS_FILE.write_text(json.dumps(labels, indent=2, ensure_ascii=False))


@app.route("/api/profiles")
def get_profiles():
    """List all profiles from ~/.config/s1am/config, enriched with display names."""
    from s1am.api.config import Config, shared_consoles
    try:
        # The user's own consoles, then the shared ones from shared_consoles.json they have no token for yet.
        # Consoles only: [salesforce], [eap] … are not consoles.
        profile_ids = Config.list_all_consoles()
    except Exception:
        profile_ids = []
    labels, shared = _load_labels(), shared_consoles()

    def url_of(p):
        try:
            return (Config.section(p).get("s1_base_url") or (shared.get(p) or {}).get("base_url") or "").rstrip("/")
        except Exception:
            return ""
    # url = the console's base URL so the UI can turn every console name into a link; has_token says only
    # whether this user has saved a token for it (never the token).
    return jsonify({
        "profiles": [
            {"id": p, "name": labels.get(p) or (shared.get(p) or {}).get("label") or p, "url": url_of(p),
             "has_token": Config.has_token(p), "shared": p in shared}
            for p in profile_ids
        ]
    })


@app.route("/api/profile-labels", methods=["GET"])
def get_profile_labels():
    return jsonify(_load_labels())


@app.route("/api/profile-labels", methods=["POST"])
def save_profile_labels():
    data = request.get_json() or {}
    # Only accept str → str mappings
    labels = {str(k): str(v) for k, v in data.items() if isinstance(v, str)}
    _save_labels(labels)
    return jsonify({"success": True})


@app.route("/api/profile", methods=["POST"])
def set_profile():
    """Switch the active profile. POST {"profile": "acme"} or {"profile": ""} for default."""
    data = request.get_json() or {}
    profile = (data.get("profile") or "").strip()
    if profile:
        session["profile"] = profile
    else:
        session.pop("profile", None)
    # Clear any session credential overrides so the new profile's config is used cleanly
    for key in ("base_url", "api_token", "pq_token", "auth_prefix"):
        session.pop(key, None)
    # The same payload as /api/status: the page replaces its whole status with it (a partial one left base_url
    # empty, so the plain command forms said "Select a console" while the custom pages worked).
    return jsonify({"success": True, **_status_payload()})


_SETTINGS_SECTIONS ={"salesforce", "eap", "usage", "churn", "web", "marketplace", "default"}


def _console_input_error(name, base_url):
    """Why a new console's name or base URL is not acceptable, or None (the page checks the same rules)."""
    from urllib.parse import urlparse
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}", name):
        return "Console Name: letters, digits, '-', '_' or '.', up to 40 characters, no spaces."
    if name.lower() in _SETTINGS_SECTIONS:
        return f"'{name}' is a settings section of the config file, not a console name."
    u = urlparse(base_url)
    if u.scheme != "https" or not u.hostname or "." not in u.hostname or u.username or u.password:
        return "Base URL must be an https URL such as https://your-tenant.sentinelone.net"
    return None


@app.route("/api/console", methods=["POST"])
def add_console():
    """Create a new console/profile. POST {"name":"CACE1","base_url":"https://...","api_token":"...","auth_prefix":"APIToken"}"""
    data = request.get_json() or {}
    name       = (data.get("name")        or "").strip()
    base_url   = (data.get("base_url")    or "").strip().rstrip("/")
    api_token  = (data.get("api_token")   or "").strip()
    auth_prefix = (data.get("auth_prefix") or "").strip()

    if not name or not base_url:
        return jsonify({"success": False, "error": "Name and Base URL are required."}), 400
    err = _console_input_error(name, base_url)
    if err:
        return jsonify({"success": False, "error": err}), 400

    if any(c in api_token + auth_prefix for c in "\r\n"):
        return jsonify({"success": False, "error": "The token must be on one line."}), 400
    try:
        from s1am.api.config import Config, add_shared_console
        Config.save_profile(name, base_url=base_url, api_token=api_token, auth_prefix=auth_prefix)
        # Name, URL and prefix (never the token) go into the repo's shared_consoles.json, so everyone using
        # this copy of the repo sees the console and only has to add their own token.
        shared = bool(data.get("share", True)) and add_shared_console(name, base_url, auth_prefix)
        return jsonify({"success": True, "name": name, "shared": shared})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


# ── Account Editor API ─────────────────────────────────────────────────────

def _build_client_for_console(console_code):
    """Build SentinelOneClient for a named console profile."""
    from s1am.api.client import SentinelOneClient
    cfg = _load_config_silent(profile=console_code)
    if not cfg:
        raise RuntimeError(
            f"Console '{console_code}' not found. Add it via 'Add Console' using '{console_code}' as the name."
        )
    base_url  = cfg.base_url  or os.environ.get("S1_BASE_URL", "")
    api_token = cfg.api_token or os.environ.get("S1_API_TOKEN", "")
    if not base_url or not api_token:
        raise RuntimeError(f"Console '{console_code}' has no base URL or API token configured.")
    return SentinelOneClient(
        base_url=base_url,
        api_token=api_token,
        api_path=getattr(cfg, "api_path", None) or "/web/api/v2.1",
        timeout=getattr(cfg, "timeout", 120),
        verify=getattr(cfg, "verify_ssl", True),
        auth_prefix=cfg.auth_prefix or os.environ.get("S1_AUTH_PREFIX", ""),
    )


def _split_tenant(tenant):
    """Return (console_code, account_id) or raise ValueError."""
    parts = (tenant or "").strip().split("_", 2)
    if len(parts) != 3 or not parts[0].isdigit() or not parts[2].isdigit():
        raise ValueError("Invalid tenant. Expected format: 1000_CODE_<accountId>")
    return parts[1], parts[2]


def _editor_target(body):
    """Return (console_code, account_id) from {console, accountId} or {tenant}; raise ValueError."""
    if body.get("console") and body.get("accountId"):
        account_id = str(body["accountId"]).strip()
        if not account_id.isdigit():
            raise ValueError("Account ID must be numeric.")
        return body["console"], account_id
    return _split_tenant(body.get("tenant", ""))


_BROWSE_PAGE_SIZE = 50

# ── Accounts table (Settings › Scopes › Accounts look-alike) ────────────────
_ACCT_CACHE = {}          # console code → {"at": epoch seconds, "rows": [...]}
_ACCT_TTL = 120           # the page filters client-side; re-pulling 1,700 accounts on every keystroke would be silly
_ACCT_PAGE = 1000
# One account as the table needs it; shared with the Account Settings Filter.
from s1am.accounts.service import account_row as _account_row  # noqa: E402


def _fetch_all_accounts(client):
    """Every account of a console, read-only, largest page the API accepts."""
    from s1am.api.exceptions import SentinelOneError
    try:
        pages = client.paginate("accounts", {"limit": _ACCT_PAGE, "sortBy": "name", "sortOrder": "asc"})
    except SentinelOneError as exc:
        if getattr(exc, "status_code", None) != 400:
            raise
        pages = client.paginate("accounts", {"limit": 100, "sortBy": "name", "sortOrder": "asc"})
    return [a for p in pages for a in ((p or {}).get("data") or [])]


@app.route("/api/accounts/table")
def api_accounts_table():
    """All accounts of a console for the Accounts page. ?console=CODE (default: the active console), ?refresh=1 to bypass
    the two-minute cache. Read-only; the UI filters, sorts and pages on the client."""
    import time as _time
    console = request.args.get("console") or _active_profile()
    if not console:
        return jsonify({"error": "Select a console first."}), 400
    refresh = request.args.get("refresh") == "1"
    now = _time.time()
    hit = _ACCT_CACHE.get(console)
    cached = bool(hit) and not refresh and now - hit["at"] < _ACCT_TTL
    if cached:
        rows, at = hit["rows"], hit["at"]
    else:
        try:
            client = _build_client_for_console(console)
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 404
        try:
            rows = [_account_row(a) for a in _fetch_all_accounts(client)]
        except Exception as exc:
            return jsonify({"error": f"Could not read accounts from {console}: {str(exc)[:300]}"}), 502
        at = now
        _ACCT_CACHE[console] = {"at": at, "rows": rows}
    from s1am.api.config import Config
    try:
        url = (Config.section(console).get("s1_base_url") or "").rstrip("/")
    except Exception:
        url = ""
    return jsonify({"console": console, "console_url": url, "label": _load_labels().get(console) or console, "rows": rows, "total": len(rows),
                    "fetched_at": datetime.datetime.fromtimestamp(at).strftime("%Y-%m-%d %H:%M:%S"), "cached": cached})


# ── Account Settings Filter (read-only, many consoles) ──────────────────────
_AF_CACHE = {}            # (console, sku/module params) → (epoch, rows); see accounts.service.CACHE_TTL
_AF_CONSOLE_WAIT = 300    # seconds one console may take before the stream reports it as timed out


@app.route("/api/accounts-filter/options")
def api_accounts_filter_options():
    """Filter choices: the licenses.py catalog plus SKUs, add-ons and setting values seen in recent downloads."""
    from s1am.accounts import service as af
    seen = [r for _, rows in list(_AF_CACHE.values()) for r in rows]
    from s1am.api.config import Config
    return jsonify({**af.options(seen), "consoles": af.order_consoles(Config.list_consoles())})


@app.route("/api/accounts-filter/stream", methods=["POST"])
def api_accounts_filter_stream():
    """Accounts matching the filters on each chosen console, streamed as each console finishes (SSE).

    Body: {"profiles": ["USEA1", …] | "__all__", "filters": {settings, skus, skus_mode, addons, addons_mode,
    without_addons}}. Events: {"__total__": n, "consoles": [...]}, then one {console, label, count, fetched, seconds,
    cached, error, rows} per console, then {"__done__": true, "total": n}. Only GET /accounts is ever called."""
    from s1am.accounts import service as af
    data = request.get_json(silent=True) or {}
    profiles = [p for p in _resolve_profiles(data.get("profiles", [])) if p]
    if not profiles:
        return jsonify({"success": False, "error": "No consoles selected."}), 400
    filters, errors = af.normalize_filters(data.get("filters"))
    if errors:
        return jsonify({"success": False, "error": "; ".join(errors)}), 400
    profiles = af.order_consoles(profiles)
    labels = _load_labels()
    result_q = queue.Queue()

    def work():
        try:
            af.run(profiles, filters, _build_client_for_console, on_result=result_q.put, cache=_AF_CACHE)
        except Exception as exc:   # run() itself never raises per console; this is a last resort
            _log.error("[accounts-filter] run failed: %s", exc)

    threading.Thread(target=work, daemon=True).start()

    def generate():
        yield f"data: {json.dumps({'__total__': len(profiles), 'consoles': profiles})}\n\n"
        total, pending = 0, set(profiles)
        while pending:
            try:
                res = result_q.get(timeout=_AF_CONSOLE_WAIT)
            except queue.Empty:
                for c in sorted(pending):
                    yield f"data: {json.dumps({'console': c, 'label': labels.get(c, c), 'count': 0, 'fetched': 0, 'rows': [], 'seconds': _AF_CONSOLE_WAIT, 'cached': False, 'error': 'Timed out'})}\n\n"
                break
            pending.discard(res["console"])
            total += res["count"]
            _log.info("[accounts-filter] console=%s matched=%s fetched=%s %.1fs%s", res["console"], res["count"],
                      res["fetched"], res["seconds"], f" error={res['error']}" if res["error"] else "")
            yield f"data: {json.dumps({**res, 'label': labels.get(res['console'], res['console'])})}\n\n"
        yield f"data: {json.dumps({'__done__': True, 'total': total})}\n\n"

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/api/accounts-filter/export.xlsx", methods=["POST"])
def api_accounts_filter_export():
    """The Account Settings Filter rows the page shows, as .xlsx. Body: {columns: [labels], rows: [[cells]],
    summary: [{console, count, fetched, seconds, error}], cli: "s1am accounts-filter …"}. Nothing is fetched here."""
    from s1am.accounts import service as af
    data = request.get_json(silent=True) or {}
    columns, rows = data.get("columns") or [], data.get("rows") or []
    if not isinstance(columns, list) or not isinstance(rows, list) or not columns:
        return jsonify({"success": False, "error": "Nothing to export."}), 400
    if len(rows) > 200000:
        return jsonify({"success": False, "error": "Too many rows for one workbook (max 200,000)."}), 400
    try:
        blob = af.to_xlsx(columns, [r if isinstance(r, list) else [] for r in rows], data.get("summary") or [], str(data.get("cli") or ""))
    except ImportError:
        return jsonify({"success": False, "error": "openpyxl is required for Excel export."}), 500
    name = f"account-settings-filter-{datetime.date.today().isoformat()}.xlsx"
    return Response(blob, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@app.route("/api/accounts-browse", methods=["POST"])
def api_accounts_browse():
    """List/search accounts for the Edit Account page.

    POST {"query"?: name | account ID | 1000_CODE_<id>, "cursor"?: str, "exact"?: bool}
    Uses the active console, except a Salesforce tenant routes to its own console.
    With "exact", a name search keeps only names equal to the query (case ignored); every page of the
    contains-search is read and the matches come back as one page, so total and rows agree.
    """
    body   = request.get_json() or {}
    query  = (body.get("query") or "").strip()
    exact  = bool(body.get("exact"))
    params = {"limit": _BROWSE_PAGE_SIZE, "sortBy": "name", "sortOrder": "asc"}
    console_code = _active_profile()

    try:
        console_code, account_id = _split_tenant(query)
        params["ids"] = account_id
    except ValueError:
        if query.isdigit():
            params["ids"] = query
        elif query:
            params["name__contains"] = query
    if not console_code:
        return jsonify({"error": "Select a console first, or search by Salesforce tenant (1000_CODE_<id>)."}), 400
    if body.get("cursor"):
        params["cursor"] = body["cursor"]

    try:
        client = _build_client_for_console(console_code)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 404
    exact_name = exact and "name__contains" in params
    try:
        if exact_name:
            params.pop("cursor", None)
            params["limit"] = 100
            data = [a for page in client.paginate("accounts", params=params) for a in (page.get("data") or [])
                    if (a.get("name") or "").strip().lower() == query.lower()]
            result = {"data": data, "pagination": {"nextCursor": None, "totalItems": len(data)}}
        else:
            result = client.request("GET", "accounts", params=params)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500

    rows = []
    for a in result.get("data") or []:
        lic = a.get("licenses") or {}
        rows.append({
            "id":           a.get("id"),
            "name":         a.get("name"),
            "state":        a.get("state"),
            "accountType":  a.get("accountType"),
            "expiration":   a.get("expiration"),
            "activeAgents": a.get("activeAgents"),
            "skus":         sorted(b.get("displayName") or b.get("name") or "" for b in lic.get("bundles") or []),
        })
    pagination = result.get("pagination") or {}
    return jsonify({
        "console":    console_code,
        "accounts":   rows,
        "nextCursor": pagination.get("nextCursor"),
        "total":      pagination.get("totalItems"),
    })


def _api_error_details(exc):
    """The API's own error texts ("title: detail"), verbatim, from a SentinelOneError payload."""
    payload = getattr(exc, "payload", None)
    errors = (payload or {}).get("errors") if isinstance(payload, dict) else None
    out = []
    for err in errors or []:
        if not isinstance(err, dict):
            continue
        detail, title = str(err.get("detail") or "").strip(), str(err.get("title") or "").strip()
        out.append(f"{title}: {detail}" if title and detail else (detail or title or json.dumps(err)))
    return out


def _explain_api_error(exc):
    """Extra guidance for API validation errors we recognise by their text, or None.

    Matched on the detail text only: SentinelOne's numeric codes (e.g. 4000010) are generic
    validation codes shared by unrelated errors, so they must not be used to classify.
    """
    for text in _api_error_details(exc):
        if "not available in the parent scope" in text:
            bundle = text.split(": ", 1)[-1].split(" ")[0]
            hint = ("For Prompt Security SKUs, ask your SentinelOne channel team to enable them on this "
                    "console." if licenses.is_prompt_bundle(bundle) else
                    "Ask SentinelOne to enable it on this console.")
            return f"{bundle} is not enabled on this console (global scope). {hint}"
    return None


def _account_api_error(exc):
    """JSON error for an account call, with distinct messages for 401 and 404."""
    status = getattr(exc, "status_code", None)
    if status == 401:
        return jsonify({"error": "Unauthorized (401): the API token for this console is missing, "
                                 "invalid or expired."}), 401
    if status == 404:
        return jsonify({"error": "Not found (404): the account no longer exists on this console."}), 404
    if status == 400:
        # Always show the API's own words; add guidance only when the text is recognised.
        details = _api_error_details(exc)
        message = "Rejected by the API (400): " + ("; ".join(details) if details else str(exc))
        explained = _explain_api_error(exc)
        if explained:
            message += f" — {explained}"
        _log.warning("[account-editor] API 400: %s", exc)
        return jsonify({"error": message, "detail": str(exc)}), 400
    return jsonify({"error": str(exc)}), 500


@app.route("/api/account-fetch", methods=["POST"])
def api_account_fetch():
    """Fetch account data for the edit UI. POST {console, accountId} or {tenant: "1000_CODE_<id>"}"""
    body = request.get_json() or {}
    try:
        console_code, account_id = _editor_target(body)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    try:
        client = _build_client_for_console(console_code)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 404
    try:
        # The single-account view returns usageType/billingMode; the list view has been seen
        # to omit them on some consoles. Fall back to the list only if the single view fails.
        try:
            result = client.request("GET", f"accounts/{account_id}")
            account = result.get("data") if isinstance(result, dict) else None
        except Exception:
            account = None
        if not isinstance(account, dict) or not account.get("id"):
            result = client.request("GET", "accounts", params={"ids": account_id, "limit": 10})
            accounts = result.get("data") or []
            if not accounts:
                return jsonify({"error": f"No account with ID {account_id} on console '{console_code}'"}), 404
            account = accounts[0]
        catalog = _editor_catalog()
        labels = _load_labels()
        cfg = _load_config_silent(profile=console_code)
        return jsonify({"account": account, "console": console_code,
                        "console_label": labels.get(console_code, console_code),
                        "s1_region": licenses.s1_region(cfg.base_url if cfg else ""),
                        "staging": _is_staging_console(console_code),
                        "catalog": catalog})
    except Exception as exc:
        return _account_api_error(exc)


def _editor_catalog():
    catalog = licenses.catalog()
    catalog["account"] = {
        "lockOnEdit": account_fields.LOCK_ON_EDIT,
        "usageTypes": account_fields.USAGE_TYPES,
        "billingModes": account_fields.BILLING_MODES,
        "accountTypes": account_fields.ACCOUNT_TYPES,
        "promptMaxUsers": account_fields.PROMPT_MAX_USERS,
        "promptStandardAdmins": account_fields.PROMPT_STANDARD_ADMINS,
    }
    return catalog


@app.route("/api/account-template", methods=["GET"])
def api_account_template():
    """Catalog and console context for the Create Account form. GET ?console=<profile>"""
    console_code = (request.args.get("console") or "").strip() or _active_profile()
    if not console_code:
        return jsonify({"error": "Select a console first."}), 400
    cfg = _load_config_silent(profile=console_code)
    if not cfg:
        return jsonify({"error": f"Console '{console_code}' not found."}), 404
    labels = _load_labels()
    return jsonify({
        "console": console_code,
        "console_label": labels.get(console_code, console_code),
        "s1_region": licenses.s1_region(cfg.base_url or ""),
        "catalog": _editor_catalog(),
    })


@app.route("/api/account-create", methods=["POST"])
def api_account_create():
    """Create an account. POST {console?, name, accountType?, usageType?, billingMode?, externalId?,
    expiration?|unlimitedExpiration, bundles?, modules?, settings?, promptFields?, dry_run? (default true)}

    Same rule as Edit Account: a dry run (the default) validates, checks the name is free and returns the POST
    payload; a real create works on any console and is audited."""
    body = request.get_json() or {}
    dry_run = body.get("dry_run", True) is not False
    console_code = (body.get("console") or "").strip() or _active_profile()
    if not console_code:
        return jsonify({"error": "Select a console first."}), 400
    try:
        client = _build_client_for_console(console_code)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 404

    cfg = _load_config_silent(profile=console_code)
    pd, errors = account_fields.build_create_payload(body, base_url=cfg.base_url if cfg else None)
    if errors:
        return jsonify({"error": "Not created: " + "; ".join(errors), "errors": errors}), 400
    try:
        # The docs recommend a name-availability check first; there is no such endpoint in the
        # v2.1 spec, so look the exact name up instead.
        existing = client.request("GET", "accounts", params={"name": pd["name"], "limit": 10})
        rows = (existing.get("data") or []) if isinstance(existing, dict) else []
        if any((a.get("name") or "").strip().lower() == pd["name"].lower() for a in rows):
            return jsonify({"error": f"An account named '{pd['name']}' already exists on this console."}), 409
        if dry_run:
            return jsonify({"success": True, "dry_run": True, "payload": {"data": pd}})
    except Exception as exc:
        return _account_api_error(exc)
    try:
        result = client.request("POST", "accounts", payload={"data": pd})
    except Exception as exc:
        _s1_write_audit(console_code, "", "account.create", {"data": pd}, f"failed: {exc}"[:300])
        return _account_api_error(exc)
    account = result.get("data") if isinstance(result, dict) else result
    new_id = (account or {}).get("id") if isinstance(account, dict) else ""
    _s1_write_audit(console_code, new_id or "", "account.create", {"data": pd}, "ok")
    _log.info("[account-create] console=%s id=%s name=%s", console_code, new_id or "?", pd["name"])
    return jsonify({"success": True, "account": account})


def _is_staging_console(console_code):
    """True only for the Staging console: its URL host must say staging (a profile name alone is not enough)."""
    cfg = _load_config_silent(profile=console_code) if console_code else None
    host = (cfg.base_url if cfg else "").split("//", 1)[-1].split("/", 1)[0].lower()
    return "staging" in host


def _s1_write_audit(console_code, account_id, action, payload, result):
    """One audit row per real SentinelOne write, in the EAP audit table (payload hashed, never stored).
    Dry runs write nothing. Never fails the request."""
    try:
        from s1am.eap import service as eap_service
        eap_service.open_store().audit(eap_service.actor(), console_code, account_id, action, False, payload, result)
    except Exception:
        _log.exception("SentinelOne write audit failed")
    _log.info("[%s] console=%s account=%s result=%s", action, console_code, account_id, str(result)[:120])


def _before_of(current, after):
    """The part of ``current`` that ``after`` would replace: same keys, nested one level for licenses."""
    out = {}
    for k, v in after.items():
        if k == "licenses" and isinstance(v, dict):
            lic = current.get("licenses") or {}
            out[k] = {lk: lic.get(lk) for lk in v}
        else:
            out[k] = current.get(k)
    return out


_SECRET_KEY_RE = re.compile(r"token|secret|password|passphrase|apikey|api_key", re.I)


def _scrub(obj):
    """Drop any key that looks like a credential, at any depth, before an API object reaches the browser."""
    if isinstance(obj, dict):
        return {k: ("[hidden]" if _SECRET_KEY_RE.search(str(k)) else _scrub(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return obj


@app.route("/api/account-raw")
def api_account_raw():
    """The account exactly as GET accounts/{id} returns it (read-only), credential-like keys hidden.
    GET ?console=<profile>&accountId=<id>"""
    try:
        console_code, account_id = _editor_target({"console": request.args.get("console") or _active_profile(),
                                                   "accountId": request.args.get("accountId") or ""})
        client = _build_client_for_console(console_code)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 404
    try:
        result = client.request("GET", f"accounts/{account_id}")
        return jsonify({"console": console_code, "account": _scrub((result or {}).get("data"))})
    except Exception as exc:
        return _account_api_error(exc)


@app.route("/api/account-policy", methods=["GET", "POST"])
def api_account_policy():
    """An account's policy. GET ?console&accountId reads it. POST {console, accountId, policy, dry_run?} updates it:
    ``policy`` is a JSON object (or its text), sent as {"data": policy}. Dry run (the default) validates and returns
    the payload plus the current policy; a real PUT is allowed on Staging only and is audited."""
    body = (request.get_json(silent=True) or {}) if request.method == "POST" else {}
    src = body if request.method == "POST" else request.args
    dry_run = body.get("dry_run", True) is not False
    try:
        console_code, account_id = _editor_target({"console": src.get("console") or _active_profile(),
                                                   "accountId": src.get("accountId") or ""})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    policy = None
    if request.method == "POST":
        policy = body.get("policy")
        if isinstance(policy, str):
            try:
                policy = json.loads(policy)
            except ValueError as e:
                return jsonify({"error": f"Not valid JSON: {e}"}), 400
        if isinstance(policy, dict) and set(policy) == {"data"} and isinstance(policy["data"], dict):
            policy = policy["data"]
        if not isinstance(policy, dict) or not policy:
            return jsonify({"error": "The policy must be a non-empty JSON object, e.g. {\"mitigationMode\": \"protect\"}."}), 400
    try:
        client = _build_client_for_console(console_code)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 404
    path = f"accounts/{account_id}/policy"
    try:
        if request.method == "GET" or dry_run:
            current = (client.request("GET", path) or {}).get("data") or {}
            if request.method == "GET":
                return jsonify({"console": console_code, "accountId": account_id, "policy": _scrub(current),
                                "staging": _is_staging_console(console_code)})
            return jsonify({"success": True, "dry_run": True, "payload": {"data": policy},
                            "before": {"data": {k: current.get(k) for k in policy}}})
        result = client.request("PUT", path, payload={"data": policy})
        _s1_write_audit(console_code, account_id, "account.policy.update", {"data": policy}, "ok")
        return jsonify({"success": True, "result": _scrub(result)})
    except Exception as exc:
        if request.method == "POST" and not dry_run:
            _s1_write_audit(console_code, account_id, "account.policy.update", {"data": policy}, f"failed: {exc}"[:300])
        return _account_api_error(exc)


@app.route("/api/account-save", methods=["POST"])
def api_account_save():
    """Save account edits. POST {console, accountId} or {tenant}, plus name?, bundles?, modules?, settings?,
    dry_run? (default true).

    A dry run validates, reads the account (GET) and returns the PUT payload with the current values of the same
    keys ("before"); nothing is written. A real save works on any console and is audited."""
    body = request.get_json() or {}
    dry_run = body.get("dry_run", True) is not False
    try:
        console_code, account_id = _editor_target(body)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    try:
        client = _build_client_for_console(console_code)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 404
    try:
        pd, field_errors = account_fields.build_put_data(body)
        if field_errors:
            return jsonify({"error": "Not saved: " + "; ".join(field_errors), "errors": field_errors}), 400
        lic = {}
        if "bundles"  in body: lic["bundles"]  = body["bundles"]
        if "modules"  in body: lic["modules"]  = body["modules"]
        if "settings" in body: lic["settings"] = body["settings"]
        if "bundles" in lic and "settings" in lic:
            lic["settings"] = licenses.add_default_settings(
                lic["bundles"], licenses.prune_settings(lic["bundles"], lic["settings"]))
        if "bundles" in lic and "modules" in lic:
            errors = licenses.validate_licenses(lic["bundles"], lic["modules"])
            if errors:
                return jsonify({"error": "Not saved: " + "; ".join(errors), "errors": errors}), 400
        if lic:
            pd["licenses"] = lic
        # First-time Prompt provisioning on an existing account: the editor sends promptFields
        # only when the account has no tenant yet. Whether they are *required* is the API's
        # call (it knows if a tenant exists), so required=False here.
        if body.get("promptFields"):
            pf, pf_errors = account_fields.build_prompt_fields(body["promptFields"], required=False)
            if pf_errors:
                return jsonify({"error": "Not saved: " + "; ".join(pf_errors), "errors": pf_errors}), 400
            pd["promptFields"] = pf
        payload = {"data": pd}
        if dry_run:
            # Read-only: the account as the console has it now, cut to the keys this save would send.
            current = client.request("GET", f"accounts/{account_id}")
            current = (current.get("data") if isinstance(current, dict) else None) or {}
            return jsonify({"success": True, "dry_run": True, "console": console_code, "accountId": account_id,
                            "payload": payload, "before": {"data": _before_of(current, pd)}})
        result = client.request("PUT", f"accounts/{account_id}", payload=payload)
        _s1_write_audit(console_code, account_id, "account.update", payload, "ok")
        return jsonify({"success": True, "result": result})
    except Exception as exc:
        if not dry_run:
            _s1_write_audit(console_code, account_id, "account.update", body, f"failed: {exc}"[:300])
        return _account_api_error(exc)


# ─── Prompt Security tenants (proxy to the Prompt Security REST API) ───────────
# Thin routes that map 1:1 to the upstream endpoints in docs/prompt-security-openapi.json. The browser names a
# child tenant with ?tenant=<id>; the backend turns it into x-ps-target-tenant (never on the MSSP endpoints).
# Upstream status codes pass through; errors are {status, message}. The key is never returned or logged.

def _pt_keys():
    from s1am.prompt.keys import KeyStore
    return KeyStore()


def _pt_client(label=None):
    from s1am.prompt.client import PromptClient, PromptError
    k = _pt_keys().get(label)
    if not k:
        raise PromptError(428, "No Prompt Security API key yet. Add one in the Settings tab.")
    return k[0], PromptClient(k[2], k[1])


def _pt_error(exc):
    from s1am.prompt.client import PromptError
    from s1am.prompt.keys import KeyError_
    if isinstance(exc, PromptError):
        return jsonify(exc.as_dict()), exc.status
    if isinstance(exc, KeyError_):
        return jsonify({"status": 400, "message": str(exc)}), 400
    _log.exception("prompt route failed")
    return jsonify({"status": 500, "message": "Something went wrong in the portal. Try again."}), 500


def _pt_actor():
    try:
        from s1am.eap import service as eap_service
        return eap_service.actor()
    except Exception:
        import getpass
        return getpass.getuser()


def _pt_audit(label, tenant, tenant_name, action, target, status, result, payload=None):
    """One audit row per write attempt (success or failure). Never fails the request."""
    try:
        from s1am.prompt.audit import AuditLog
        AuditLog().record(_pt_actor(), label, tenant, tenant_name, action, target, status, result, payload)
    except Exception:
        _log.exception("prompt audit write failed")
    _log.info("[prompt] %s %s tenant=%s status=%s result=%s", action, target, tenant or "(own)", status, result)


def _pt_tenant():
    from s1am.prompt.client import check_tenant
    return check_tenant(request.args.get("tenant")), (request.args.get("tenantName") or "")[:200]


@app.route("/api/prompt/keys", methods=["GET"])
def prompt_keys():
    try:
        return jsonify(_pt_keys().public())
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/keys", methods=["POST"])
def prompt_keys_save():
    """{label, key?, base_url?, old_label?}: add a key, or replace one's key, URL or label (key left blank = keep)."""
    body = request.get_json() or {}
    try:
        out = _pt_keys().save(body.get("label"), key=body.get("key") or None, base_url=body.get("base_url"), old_label=body.get("old_label") or None)
        _pt_audit(body.get("label"), "", "", "key.save", body.get("label") or "", 200, "saved" + (" (key replaced)" if body.get("key") else ""))
        return jsonify(out)
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/keys/<label>", methods=["DELETE"])
def prompt_keys_delete(label):
    try:
        out = _pt_keys().delete(label)
        _pt_audit(label, "", "", "key.delete", label, 200, "deleted")
        return jsonify(out)
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/keys/<label>/activate", methods=["POST"])
def prompt_keys_activate(label):
    try:
        return jsonify(_pt_keys().activate(label))
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/keys/<label>/test", methods=["POST"])
def prompt_keys_test(label):
    """GET child-tenants?pageSize=1 with this key: OK or the error, and whether it looks like an MSSP key."""
    from s1am.prompt import service as ps
    from s1am.prompt.client import PromptError
    try:
        _, c = _pt_client(label)
        status, data = ps.list_tenants(c, 1, 1)
        total = (data.get("pagination") or {}).get("totalCount", len(data.get("tenants") or []))
        kind = "mssp" if total else "tenant"
        msg = (f"Connected. This is an MSSP key: it manages {total} customer tenant{'s' if total != 1 else ''}." if total
               else "Connected. No customer tenants came back, so this looks like a plain tenant key (or an MSSP with no customers yet).")
        return jsonify({"ok": True, "status": status, "kind": kind, "tenants": total, "message": msg})
    except PromptError as exc:
        hint = " The key is invalid or revoked." if exc.status == 401 else ""
        return jsonify({"ok": False, "status": exc.status, "kind": "", "message": f"{exc.message}{hint}"})
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/child-tenants")
def prompt_child_tenants():
    from s1am.prompt import service as ps
    try:
        _, c = _pt_client()
        status, data = ps.list_tenants(c, request.args.get("pageNumber"), request.args.get("pageSize"), request.args.get("search", ""))
        return jsonify(data), status
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/child-tenants/licenses")
def prompt_child_tenant_licenses():
    from s1am.prompt import service as ps
    try:
        _, c = _pt_client()
        status, data = ps.licenses(c, request.args.get("tenantIds", ""), request.args.get("pageNumber"), request.args.get("pageSize"))
        return jsonify(data), status
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/users", methods=["GET"])
def prompt_users():
    from s1am.prompt import service as ps
    try:
        tenant, _ = _pt_tenant()
        _, c = _pt_client()
        a = request.args
        status, data = ps.list_users(c, tenant, a.get("pageNumber"), a.get("pageSize"), a.get("sortBy") or "email",
                                     a.get("sortDirection") or "Ascending", a.get("search", ""), a.get("role", ""))
        return jsonify(data), status
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/users", methods=["POST"])
def prompt_users_create():
    """201 = created, 200 = already in the tenant (returned unchanged). Both pass through as they came."""
    from s1am.prompt import service as ps
    from s1am.prompt.client import PromptError
    body = request.get_json() or {}
    label, tenant, tname = None, "", ""
    try:
        tenant, tname = _pt_tenant()
        label, c = _pt_client()
        status, data, outcome = ps.create_user(c, tenant, body.get("email"), body.get("name"), body.get("role"), body.get("sendInviteEmail"))
        _pt_audit(label, tenant, tname, "user.create", body.get("email"), status, outcome, {"email": body.get("email"), "role": body.get("role")})
        return jsonify(data), status
    except PromptError as exc:
        if label:
            _pt_audit(label, tenant, tname, "user.create", body.get("email"), exc.status, f"failed: {exc.message}", {"email": body.get("email")})
        return _pt_error(exc)
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/users/<uid>", methods=["PUT", "DELETE"])
def prompt_user(uid):
    from s1am.prompt import service as ps
    from s1am.prompt.client import PromptError
    body = request.get_json(silent=True) or {}
    action = "user.update" if request.method == "PUT" else "user.delete"
    label, tenant, tname = None, "", ""
    try:
        tenant, tname = _pt_tenant()
        label, c = _pt_client()
        if request.method == "PUT":
            status, data = ps.update_user(c, tenant, uid, body.get("name"), body.get("email"), body.get("role"))
            result = f"role {body.get('role')}"
        else:
            status, data = ps.delete_user(c, tenant, uid, body.get("email"))
            result = "removed"
        _pt_audit(label, tenant, tname, action, body.get("email") or uid, status, result, {"id": uid, "email": body.get("email"), "role": body.get("role")})
        return jsonify(data), status
    except PromptError as exc:
        if label:
            _pt_audit(label, tenant, tname, action, body.get("email") or uid, exc.status, f"failed: {exc.message}", {"id": uid})
        return _pt_error(exc)
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/policies", methods=["GET"])
def prompt_policies():
    from s1am.prompt import service as ps
    try:
        tenant, _ = _pt_tenant()
        _, c = _pt_client()
        status, data = ps.list_policies(c, tenant, request.args.getlist("type"), request.args.getlist("name"))
        return jsonify(data), status
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/policies", methods=["POST"])
def prompt_policies_create():
    """Create an Employees policy, then look it up by name for its id (the create response has none)."""
    from s1am.prompt import service as ps
    from s1am.prompt.client import PromptError
    body = request.get_json() or {}
    label, tenant, tname = None, "", ""
    try:
        tenant, tname = _pt_tenant()
        label, c = _pt_client()
        status, message, policy = ps.create_policy(c, tenant, body.get("name"), body.get("promptContent"))
        _pt_audit(label, tenant, tname, "policy.create", body.get("name"), status, f"created id={(policy or {}).get('id') or '?'}", body.get("promptContent"))
        return jsonify({"message": message, "policy": policy}), status
    except PromptError as exc:
        if label:
            _pt_audit(label, tenant, tname, "policy.create", body.get("name"), exc.status, f"failed: {exc.message}")
        return _pt_error(exc)
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/policies/<pid>", methods=["PUT", "DELETE"])
def prompt_policy(pid):
    """PUT replaces the whole policy (the page asks for confirmation); DELETE passes 409 through with its message."""
    from s1am.prompt import service as ps
    from s1am.prompt.client import PromptError
    body = request.get_json(silent=True) or {}
    action = "policy.update" if request.method == "PUT" else "policy.delete"
    label, tenant, tname = None, "", ""
    try:
        tenant, tname = _pt_tenant()
        label, c = _pt_client()
        if request.method == "PUT":
            if not body.get("confirmReplace"):
                raise PromptError(400, "Updating replaces the whole policy. Confirm the replacement to continue.")
            status, data = ps.update_policy(c, tenant, pid, body.get("name"), body.get("promptContent"))
        else:
            status, data = ps.delete_policy(c, tenant, pid)
        target = body.get("name") or request.args.get("policyName") or pid
        _pt_audit(label, tenant, tname, action, f"{target} ({pid})" if target != pid else pid, status, "ok", body.get("promptContent") if request.method == "PUT" else {"id": pid})
        return jsonify(data), status
    except PromptError as exc:
        if label and "Confirm the replacement" not in exc.message:   # a refused confirmation sent nothing upstream
            target = body.get("name") or request.args.get("policyName") or pid
            _pt_audit(label, tenant, tname, action, f"{target} ({pid})" if target != pid else pid, exc.status, f"failed: {exc.message}")
        return _pt_error(exc)
    except Exception as exc:
        return _pt_error(exc)


@app.route("/api/prompt/bulk", methods=["POST"])
def prompt_bulk():
    """Bulk add or remove one user across tenants, streamed (SSE): one 'running' and one result event per tenant,
    then {"__done__", counts}. dry_run=true only reads. A real removal needs confirm == "REMOVE"."""
    from s1am.prompt import service as ps
    from s1am.prompt.client import PromptError
    body = request.get_json() or {}
    dry = bool(body.get("dry_run", True))
    try:
        label, c = _pt_client()
        tenants, _ = ps.check_bulk(body.get("action"), body.get("tenants") or [], body.get("user") or {})
        if body.get("action") == "remove" and not dry and body.get("confirm") != "REMOVE":
            raise PromptError(400, 'Type REMOVE to confirm the removal.')
    except Exception as exc:
        return _pt_error(exc)
    q = queue.Queue()

    def audit(tid, tname, action, target, status, result, payload):
        _pt_audit(label, tid, tname, f"bulk.{action}", target, status, result, payload)

    def work():
        try:
            out = ps.bulk(c, body["action"], tenants, body.get("user"), dry_run=dry, on_event=q.put, audit=None if dry else audit)
            q.put({"__done__": True, "counts": out["counts"], "dry_run": dry})
        except Exception as exc:
            q.put({"__done__": True, "error": str(exc)[:300]})

    threading.Thread(target=work, daemon=True).start()

    def generate():
        yield f"data: {json.dumps({'__total__': len(tenants), 'dry_run': dry})}\n\n"
        while True:
            try:
                ev = q.get(timeout=600)
            except queue.Empty:
                yield f"data: {json.dumps({'__done__': True, 'error': 'No progress for 10 minutes'})}\n\n"
                return
            yield f"data: {json.dumps(ev)}\n\n"
            if ev.get("__done__"):
                return

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/api/prompt/audit")
def prompt_audit():
    try:
        from s1am.prompt.audit import AuditLog
        return jsonify({"entries": AuditLog().recent(min(int(request.args.get("limit") or 50), 500))})
    except Exception as exc:
        return _pt_error(exc)


# ─── Prompt EAP tracker ───────────────────────────────────────────────────────

def _eap():
    from s1am.eap import service
    return service, service.open_store()


@app.route("/api/eap/requests")
def eap_requests():
    """All tracked requests plus sync/enrichment metadata for the table."""
    from s1am.salesforce import auth as sf_auth
    svc, st = _eap()
    path = svc.form_path()
    meta = {
        "last_sync": st.get_meta("last_sync"), "sf_as_of": st.get_meta("sf_as_of"), "s1_as_of": st.get_meta("s1_as_of"),
        "last_sync_result": svc.last_sync_result(st),
        "form_path": str(path or ""), "form_exists": bool(path and path.exists()),
        "sf": {**sf_auth.status().as_dict(), "library": _sf_library()}, "labels": _load_labels(), "consoles": sorted(svc.profiles()),
        "duplicates": svc.pending_duplicates(st),
    }
    rows = st.list()
    meta["possible_duplicates"] = _eap_flag_rows(svc, st, rows, rows)
    return jsonify({"rows": rows, "meta": meta})


def _eap_flag_rows(svc, st, rows, all_rows=None):
    """Add the flags the table and drawer show (nothing here is stored): possible duplicates (rows sharing a contact
    email or Salesforce account), internal/test, and a Prompt tenant name that differs from the console's."""
    possible = svc.possible_duplicates(st, all_rows)
    dup_of = {}
    for g in possible:
        for rid in g["ids"]:
            for other in g["ids"]:
                if other != rid:
                    dup_of.setdefault(rid, {}).setdefault(other, []).append({"on": g["on"], "signature": g["signature"]})
    for r in rows:
        r["possible_duplicates"] = [{"id": o, "on": [m["on"] for m in ms], "signatures": [m["signature"] for m in ms]}
                                    for o, ms in sorted((dup_of.get(r["id"]) or {}).items())]
        r["internal_effective"] = svc.is_internal(r)
        r["internal_guess"] = svc.internal_guess(r)
        a, b = (r.get("prompt_tenant_name") or "").strip(), (r.get("s1_prompt_tenant") or "").strip()
        r["tenant_name_mismatch"] = bool(a and b and a.lower() != b.lower())
    return possible


@app.route("/api/eap/possible-duplicates/dismiss", methods=["POST"])
def eap_possible_duplicate_dismiss():
    """'Not a duplicate' for one group of rows sharing a contact email / Salesforce account. Nothing is merged."""
    svc, st = _eap()
    sig = ((request.get_json() or {}).get("signature") or "").strip()
    if not any(g["signature"] == sig for g in svc.possible_duplicates(st)):
        return jsonify({"error": "No such possible-duplicate group (already dismissed, or the rows changed)"}), 404
    return jsonify({"dismissed": svc.dismiss_possible_duplicate(st, sig)})


@app.route("/api/eap/requests", methods=["POST"])
def eap_request_create():
    """Add a request by hand (no Forms response). Optionally runs the Salesforce match for it right away."""
    svc, st = _eap()
    body = request.get_json() or {}
    try:
        row = svc.create_manual(st, body)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    enrich_error = None
    if body.get("enrich"):
        try:
            from s1am.salesforce import client as sf_client
            if sf_client.is_connected():
                svc.enrich_all(st, ids=[row["id"]])
                row = st.get(row["id"])
            else:
                enrich_error = "Salesforce not signed in — use Match in Salesforce later"
        except Exception as exc:
            enrich_error = str(exc).split(". Response content")[0][:300]
    return jsonify({"row": row, "enrich_error": enrich_error}), 201


@app.route("/api/eap/request/<int:rid>/tenant-names", methods=["POST"])
def eap_tenant_names(rid):
    """Read the SentinelOne account name/state of every Salesforce candidate tenant from its console
    (GET only). ?force=1 re-reads candidates that were already looked up."""
    svc, st = _eap()
    try:
        row = svc.resolve_candidate_names(st, rid, _build_client_for_console, force=request.args.get("force") == "1")
    except KeyError as exc:
        return jsonify({"error": str(exc).strip("'")}), 404
    return jsonify({"row": row})


@app.route("/api/eap/request/<int:rid>/email")
def eap_email_draft(rid):
    """Draft of the customer email for this request: To/CC (defaults ticked), subject, body. Nothing is sent."""
    svc, st = _eap()
    try:
        return jsonify(svc.email_draft(st, rid, refresh=request.args.get("refresh", "1") != "0"))
    except KeyError as exc:
        return jsonify({"error": str(exc).strip("'")}), 404


@app.route("/api/eap/request/<int:rid>/email", methods=["POST"])
def eap_email_record(rid):
    """The user opened the draft in a mail client: record who, when, to whom (audit) — the app never sends."""
    svc, st = _eap()
    body = request.get_json() or {}
    try:
        row = svc.record_email(st, rid, [a.strip() for a in body.get("to") or [] if a.strip()],
                               [a.strip() for a in body.get("cc") or [] if a.strip()],
                               (body.get("subject") or "").strip(), body.get("via") or "mail client")
    except KeyError as exc:
        return jsonify({"error": str(exc).strip("'")}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"row": row, "history": st.history(rid)})


@app.route("/api/eap/email-template", methods=["GET", "PUT"])
def eap_email_template():
    """The email template (Subject line, blank line, body with {placeholders}). PUT saves a custom copy
    to ~/.config/s1am/eap_email_template.txt; an empty PUT restores the built-in one."""
    from s1am.eap import email as email_mod
    if request.method == "PUT":
        try:
            tpl = email_mod.save_template((request.get_json() or {}).get("text") or "")
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
    else:
        tpl = email_mod.load_template()
    tpl["placeholders"] = email_mod.PLACEHOLDERS
    tpl["unknown"] = email_mod.unknown_placeholders(tpl["text"])
    return jsonify(tpl)


@app.route("/api/eap/duplicates")
def eap_duplicates():
    svc, st = _eap()
    return jsonify({"duplicates": svc.pending_duplicates(st)})


@app.route("/api/eap/duplicates/resolve", methods=["POST"])
def eap_duplicates_resolve():
    """action: form (keep the workbook details), manual (keep the hand-entered details), ignore (not a duplicate)."""
    svc, st = _eap()
    body = request.get_json() or {}
    try:
        manual_id, form_id, action = int(body.get("manual_id")), int(body.get("form_id")), body.get("action")
    except (TypeError, ValueError):
        return jsonify({"error": "manual_id and form_id are required"}), 400
    try:
        if action == "ignore":
            svc.dismiss_duplicate(st, manual_id, form_id)
            row = st.get(manual_id)
        elif action in ("form", "manual"):
            row = svc.merge_manual_into_form(st, manual_id, form_id, keep=action)
        else:
            return jsonify({"error": "action must be form, manual or ignore"}), 400
    except KeyError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"row": row, "duplicates": svc.pending_duplicates(st)})


@app.route("/api/eap/request/<int:rid>", methods=["GET"])
def eap_request(rid):
    svc, st = _eap()
    row = st.get(rid)
    if not row:
        return jsonify({"error": f"No request {rid}"}), 404
    _eap_flag_rows(svc, st, [row])
    return jsonify({"row": row, "history": st.history(rid)})


@app.route("/api/eap/request/<int:rid>", methods=["PATCH"])
def eap_request_edit(rid):
    """User edits: only the editable fields; they become protected from sync/enrich."""
    from s1am.eap.store import USER_FIELDS
    from s1am.eap import enrich as eap_enrich
    svc, st = _eap()
    body = request.get_json() or {}
    fields = {k: v for k, v in body.items() if k in USER_FIELDS}
    if not fields:
        return jsonify({"error": "No editable fields in request"}), 400
    if st.get(rid) is None:
        return jsonify({"error": f"No request {rid}"}), 404
    st.update(rid, fields, source="user")
    # Picking a tenant by hand confirms it, resolves the "multiple/no contract tenant" review and
    # carries that tenant's agent counts; the console check then targets it (sf-tenant source).
    if "sf_tenant" in fields:
        row = st.get(rid)
        cand = next((c for c in row.get("sf_tenants") or [] if c.get("name") == fields["sf_tenant"]), None)
        st.update(rid, {"match_flag": None, "sf_tenant_id": (cand or {}).get("id"),
                        "complete_agents": (cand or {}).get("complete_agents"),
                        "control_agents": (cand or {}).get("control_agents"),
                        "total_agents": (cand or {}).get("total_agents")})
        fields.setdefault("tenant_confirmed", 1)
    if "tenant_confirmed" in fields:
        if fields["tenant_confirmed"]:
            row = st.get(rid)
            # Confirming the auto-selected tenant also pins it, so re-enrichment cannot swap it.
            st.update(rid, {"tenant_confirmed": 1, "sf_tenant": row.get("sf_tenant")}, source="user")
            st.update(rid, {"tenant_confirmed_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "tenant_confirmed_by": svc.actor()})
            st.add_history(rid, "confirm", f"Tenant {row.get('sf_tenant')} confirmed by {svc.actor()}")
        else:
            row = st.get(rid)
            edited = [f for f in (row.get("edited_fields") or []) if f not in ("sf_tenant", "tenant_confirmed")]
            st.update(rid, {"tenant_confirmed": 0, "tenant_confirmed_at": None, "tenant_confirmed_by": None,
                            "edited_fields": edited})
            st.add_history(rid, "confirm", "Tenant confirmation withdrawn")
    if "chosen_console" in fields or "chosen_account_id" in fields or "sf_tenant" in fields:
        st.update(rid, {"s1_error": None, "s1_account_name": None, "s1_prompt_enabled": None})  # stale until re-checked
    if "status" not in fields:
        status, reason = eap_enrich.derive_status(st.get(rid))
        st.update(rid, {"status": status, "status_reason": reason})
    st.add_history(rid, "edit", "Edited: " + ", ".join(sorted(fields)))
    return jsonify({"row": st.get(rid)})


@app.route("/api/eap/request/<int:rid>/block", methods=["POST"])
def eap_request_block(rid):
    """Mark a request Blocked (body: blocked, reason) or clear it; the status then survives sync/enrich/check."""
    svc, st = _eap()
    body = request.get_json() or {}
    try:
        row = svc.set_blocked(st, rid, bool(body.get("blocked", True)), body.get("reason") or "")
    except KeyError as exc:
        return jsonify({"error": str(exc).strip("'")}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"row": row})


@app.route("/api/eap/sync", methods=["POST"])
def eap_sync():
    svc, st = _eap()
    body = request.get_json() or {}
    try:
        return jsonify(svc.sync(st, path=body.get("path") or None))
    except (FileNotFoundError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400


def _sf_library():
    from s1am.salesforce.client import library_available
    return library_available()


@app.route("/api/eap/enrich", methods=["POST"])
def eap_enrich_route():
    from s1am.salesforce.client import SalesforceConfigError, SalesforceNotInstalled
    svc, st = _eap()
    body = request.get_json() or {}
    try:
        return jsonify(svc.enrich_all(st, ids=body.get("ids")))
    except SalesforceNotInstalled as exc:
        return jsonify({"error": str(exc), "needs_install": True}), 503
    except SalesforceConfigError as exc:
        return jsonify({"error": str(exc), "needs_login": True}), 401
    except Exception as exc:
        _log.warning("[eap] enrich failed: %s", exc)
        return jsonify({"error": str(exc).split(". Response content")[0][:400]}), 400


@app.route("/api/eap/check-stream", methods=["POST"])
def eap_check_stream():
    """Cross-check requests on their consoles, one row per SSE event."""
    svc, st = _eap()
    body = request.get_json() or {}
    ids = body.get("ids")
    result_q = queue.Queue()

    def worker():
        try:
            svc.check_all(st, _build_client_for_console, ids=ids, progress=result_q.put)
        except Exception as exc:  # surfaced as a row-less error event
            result_q.put({"__error__": str(exc)})
        result_q.put({"__done__": True})

    threading.Thread(target=worker, daemon=True).start()
    total = len(ids) if ids else len(st.list())

    def generate():
        yield f"data: {json.dumps({'__total__': total})}\n\n"
        while True:
            try:
                item = result_q.get(timeout=300)
            except queue.Empty:
                item = {"__done__": True, "__timeout__": True}
            yield f"data: {json.dumps(item, default=str)}\n\n"
            if item.get("__done__"):
                break

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/api/eap/request/<int:rid>/tenants", methods=["POST"])
def eap_add_tenant(rid):
    """Attach another tenant to a request: {tenant_name} or {console, account_id}. Checks it right away."""
    svc, st = _eap()
    body = request.get_json() or {}
    try:
        svc.add_tenant(st, rid, tenant_name=body.get("tenant_name"), console=body.get("console"),
                       account_id=body.get("account_id"), client_for=_build_client_for_console)
    except KeyError as exc:
        return jsonify({"error": str(exc).strip("'")}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"row": st.get(rid)})


@app.route("/api/eap/tenants/<int:tid>", methods=["PATCH"])
def eap_edit_tenant(tid):
    from s1am.eap.store import TENANT_USER_FIELDS
    svc, st = _eap()
    t = st.get_tenant(tid)
    if not t:
        return jsonify({"error": f"No tenant row {tid}"}), 404
    fields = {k: v for k, v in (request.get_json() or {}).items() if k in TENANT_USER_FIELDS}
    if not fields:
        return jsonify({"error": "No editable fields in request"}), 400
    st.update_tenant(tid, fields)
    if "status" not in fields:
        status, reason = svc.tenant_status(st.get_tenant(tid))
        st.update_tenant(tid, {"status": status, "status_reason": reason})
    st.add_history(t["request_id"], "edit", f"{t['tenant_name']}: edited " + ", ".join(sorted(fields)))
    return jsonify({"row": st.get(t["request_id"])})


@app.route("/api/eap/tenants/<int:tid>", methods=["DELETE"])
def eap_delete_tenant(tid):
    svc, st = _eap()
    try:
        t = svc.remove_tenant(st, tid)
    except KeyError as exc:
        return jsonify({"error": str(exc).strip("'")}), 404
    return jsonify({"row": st.get(t["request_id"])})


@app.route("/api/eap/tenants/<int:tid>/check", methods=["POST"])
def eap_check_tenant(tid):
    svc, st = _eap()
    try:
        t = svc.check_tenant(st, tid, _build_client_for_console)
    except KeyError as exc:
        return jsonify({"error": str(exc).strip("'")}), 404
    return jsonify({"row": st.get(t["request_id"])})


@app.route("/api/eap/export")
def eap_export():
    """Download the tracker as a fresh .xlsx with the chosen content: ``groups=basics,console,…`` and
    ``sheets=summary,list,tracker`` (see /api/eap/export/options), or a preset ``level=full|share``."""
    import tempfile
    from flask import send_file
    svc, st = _eap()
    level = request.args.get("level", "full")
    groups = [g for g in (request.args.get("groups") or "").split(",") if g] or None
    sheets = [x for x in (request.args.get("sheets") or "").split(",") if x] or None
    if level not in svc.EXPORT_LEVELS:
        return jsonify({"error": f"level must be one of {', '.join(svc.EXPORT_LEVELS)}"}), 400
    try:
        svc.export_columns(groups, level)
        name = svc.export_default_path(level, groups).name
        tmp = Path(tempfile.mkdtemp(prefix="s1am-eap-")) / name
        svc.export_workbook(st, tmp, level, groups, sheets)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return send_file(str(tmp), as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/api/eap/backup")
def eap_backup():
    """Download the complete tracker (every table plus the custom email template) as one JSON file that
    POST /api/eap/restore brings back exactly. ``save=1`` also keeps a copy in the backups folder."""
    svc, st = _eap()
    data = svc.backup_data(st)
    if request.args.get("save") == "1":
        svc.write_backup(st)
    name = svc.backup_default_path().name
    return Response(json.dumps(data, ensure_ascii=False, indent=1), mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.route("/api/eap/restore", methods=["POST"])
def eap_restore():
    """Preview (default) or apply (``apply=1``) a restore from an uploaded backup file (multipart field ``file``) or a
    JSON body. Applying replaces everything; a safety copy of the current tracker is written first."""
    svc, st = _eap()
    try:
        if "file" in request.files:
            data = json.loads(request.files["file"].read().decode("utf-8"))
        else:
            data = request.get_json(silent=True)
        if data is None:
            return jsonify({"error": "upload a backup file (field 'file') or post its JSON"}), 400
        return jsonify(svc.restore_backup(st, data, apply=request.args.get("apply") == "1"))
    except (ValueError, UnicodeDecodeError) as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/eap/export/options")
def eap_export_options():
    """Content groups, sheets and presets for the export picker."""
    svc, _ = _eap()
    return jsonify(svc.export_options())


@app.route("/api/eap/summary")
def eap_summary():
    svc, st = _eap()
    return jsonify(svc.summary(st.list(), include_internal=request.args.get("internal") == "1"))


@app.route("/api/eap/seed", methods=["POST"])
def eap_seed():
    svc, st = _eap()
    body = request.get_json() or {}
    path = os.path.realpath(os.path.expanduser(body.get("path") or ""))
    if not path.lower().endswith(".xlsx") or not path.startswith(str(Path.home()) + os.sep):
        return jsonify({"error": "Give the path to an .xlsx file in your home folder"}), 400
    if not os.path.exists(path):
        return jsonify({"error": "Give the path to 'EAP - Customer List.xlsx'"}), 400
    try:
        return jsonify(svc.seed_customer_list(st, path))
    except (ValueError, KeyError) as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/eap/sf-login", methods=["POST"])
def eap_sf_login():
    """Run the browser SSO flow (blocks until the redirect or timeout)."""
    from s1am.salesforce import auth as sf_auth
    from s1am.salesforce import client as sf
    status = sf_auth.login_interactive(timeout=240)
    sf.reset_client()
    return jsonify(status.as_dict()), (200 if status.connected else 400)


@app.route("/api/credentials", methods=["GET"])
def get_credentials():
    """What the Credentials dialog shows: whether a token is saved and where. Never the token itself."""
    base_url, api_token, _pq, auth_prefix = _resolved_creds()
    profile = _active_profile()
    cfg = _load_config_silent(profile=profile)
    src = "env" if os.environ.get("S1_API_TOKEN") else "config file" if (cfg and cfg.api_token) else "none"
    from s1am.api.config import _CONFIG_FILE
    return jsonify({
        "base_url":       base_url,
        "auth_prefix":    auth_prefix or "APIToken",
        "active_profile": profile,
        "mgmt_source":    src,
        "mgmt_set":       bool(api_token),
        "saved_in":       str(_CONFIG_FILE),
    })


@app.route("/api/credentials", methods=["POST"])
def save_credentials():
    """Save the active console's Base URL, MGMT token and auth prefix to its profile in ~/.config/s1am/config
    (owner-only). A blank token keeps the saved one. The token is write-only: nothing ever sends it back."""
    data = request.get_json() or {}
    profile = _active_profile()
    if not profile:
        return jsonify({"success": False, "error": "Pick a console in the top bar first, or add one with +."}), 400
    base_url = str(data.get("base_url") or "").strip().rstrip("/")
    token = str(data.get("api_token") or "").strip()
    prefix = str(data.get("auth_prefix") or "").strip()
    if base_url:
        err = _console_input_error(profile, base_url)
        if err:
            return jsonify({"success": False, "error": err}), 400
    if any(c in token + prefix for c in "\r\n"):
        return jsonify({"success": False, "error": "The token must be on one line."}), 400
    from s1am.api.config import Config
    Config.save_profile(profile, base_url=base_url, api_token=token, auth_prefix=prefix)
    _log.info("[credentials] console=%s saved%s", profile, " (new token)" if token else "")
    return jsonify({"success": True, "token_saved": bool(token)})


_TIME_RE = re.compile(r"^(\d+\s*[smhdw]|\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?|\d{10,13})$", re.I)


def _field_errors(cmd_def, fields):
    """The page's form checks, again on the server: limits, time ranges, JSON payloads (same rules as index.html)."""
    out = []
    for f in cmd_def.get("fields") or []:
        v = str(fields.get(f["id"]) or "").strip()
        if not v:
            continue
        if (f["id"] == "limit" or f.get("type") == "number") and not re.fullmatch(r"[1-9]\d*", v):
            out.append(f"{f['label']}: a whole number above 0.")
        elif re.search(r"(^|_)(start_time|end_time|time_range)$", f["id"]) and not _TIME_RE.match(v):
            out.append(f"{f['label']}: use a relative time such as 36h or 31d, or a date such as 2026-12-01.")
        elif f.get("type") == "textarea" and "payload" in f["id"]:
            try:
                if not isinstance(json.loads(v), (dict, list)):
                    out.append(f"{f['label']}: must be a JSON object or array.")
            except ValueError as exc:
                out.append(f"{f['label']}: invalid JSON ({exc}).")
    if cmd_def.get("id") == "raw" and (fields.get("method") or "GET").upper() == "GET" and str(fields.get("payload") or "").strip():
        out.append("JSON Payload: a GET request sends no payload. Clear it or pick POST, PUT or PATCH.")
    return out


@app.route("/api/run", methods=["POST"])
def run_command():
    data = request.get_json() or {}
    command_id = data.get("command")
    fields = data.get("fields") or {}

    cmd_def = _COMMAND_MAP.get(command_id)
    if not cmd_def:
        return jsonify({"success": False, "error": f"Unknown command: {command_id}"}), 400

    bad = _field_errors(cmd_def, fields)
    if bad:
        return jsonify({"success": False, "error": "\n".join(bad), "fields": bad}), 400

    try:
        cli_args = cmd_def["build_args"](fields)
    except (KeyError, TypeError) as exc:
        return jsonify({"success": False, "error": f"Missing required field: {exc}"}), 400

    env = _session_env()

    # Global flags: profile first, then quiet
    global_flags = []
    profile = _active_profile()
    if profile:
        global_flags += ["--profile", profile]
    global_flags += ["--quiet"]

    full_cmd = [sys.executable, "-m", "s1am"] + global_flags + cli_args

    # Human-readable CLI equivalent shown in the UI
    cli_display = "s1am " + " ".join(global_flags) + " " + " ".join(
        (f'"{a}"' if " " in a else a) for a in cli_args
    )

    # Some commands (e.g. lookup-accounts-bulk) read their payload from stdin.
    stdin_field = cmd_def.get("stdin_field")
    stdin_data = fields.get(stdin_field) if stdin_field else None

    try:
        proc = subprocess.run(
            full_cmd,
            capture_output=True,
            text=True,
            input=stdin_data,
            env=env,
            timeout=180,
            cwd=str(BASE_DIR),
        )
    except subprocess.TimeoutExpired:
        return jsonify({"success": False, "exit_code": None, "error": "Command timed out (180 s).", "cli": cli_display}), 504
    except Exception as exc:
        return jsonify({"success": False, "exit_code": None, "error": str(exc), "cli": cli_display}), 500

    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()

    if proc.returncode != 0:
        return jsonify({
            "success": False,
            "exit_code": proc.returncode,
            "error": stderr or stdout or f"Command failed (exit code {proc.returncode}) with no output.",
            "cli": cli_display,
        }), 502

    parsed = None
    if stdout:
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            pass

    return jsonify({
        "success":        True,
        "exit_code":      0,
        "data":           parsed,
        "raw":            stdout,
        "stderr":         stderr,
        "cli":            cli_display,
        "preferred_view": fields.get("format", "table"),  # user's display choice
    })


def _resolve_profiles(profiles_req):
    """Expand '__all__' to every saved profile; return list of profile name strings."""
    if profiles_req == "__all__" or profiles_req == ["__all__"]:
        from s1am.api.config import Config
        return Config.list_consoles() or [None]
    return profiles_req or []


def _process_one_console(profile, labels):
    """Query one console (every account) and return its result row. Never raises."""
    from s1am.cli import console_modules_row
    from s1am.api.client import SentinelOneClient

    display = labels.get(profile, profile) if profile else "default"
    try:
        cfg = _load_config_silent(profile=profile)
        if not cfg or not cfg.api_token:
            raise ValueError("No API token configured for this profile")
        client = SentinelOneClient(
            base_url=cfg.base_url,
            api_token=cfg.api_token,
            api_path=cfg.api_path,
            timeout=cfg.timeout,
            verify=cfg.verify_ssl,
            auth_prefix=cfg.auth_prefix,
        )
    except Exception as exc:
        client = exc
    # Bundles and modules differ from account to account, so every account is read, not a sample.
    row = console_modules_row(client, display)
    _log.info("[console-modules] console=%s accounts=%s error=%s", display, row["accounts"], row["error"] or "-")
    return row


@app.route("/api/console-modules", methods=["POST"])
def console_modules():
    data = request.get_json() or {}
    profiles = _resolve_profiles(data.get("profiles", []))
    if not profiles:
        return jsonify({"success": False, "error": "No consoles selected."}), 400

    labels = _load_labels()
    results = [_process_one_console(p, labels) for p in profiles]

    return jsonify({
        "success": True,
        "data": results,
        "raw": json.dumps(results, indent=2, sort_keys=True),
        "preferred_view": "table",
        "cli": f"s1am list-console-modules --profiles {','.join(p for p in profiles if p)}",
    })


@app.route("/api/console-modules-stream", methods=["POST"])
def console_modules_stream():
    """Stream results via SSE, querying all consoles in parallel via threads."""
    data = request.get_json() or {}
    profiles = _resolve_profiles(data.get("profiles", []))
    if not profiles:
        return jsonify({"success": False, "error": "No consoles selected."}), 400

    labels = _load_labels()
    result_q = queue.Queue()

    def worker(profile):
        result_q.put(_process_one_console(profile, labels))

    threads = [threading.Thread(target=worker, args=(p,), daemon=True) for p in profiles]
    for t in threads:
        t.start()

    def generate():
        total = len(profiles)
        yield f"data: {json.dumps({'__total__': total})}\n\n"
        for _ in range(total):
            try:
                row = result_q.get(timeout=180)
            except queue.Empty:
                row = {"console": "?", "accounts": None, "bundles": "—", "modules": "—", "settings": "—",
                       "error": "No answer within 180 s"}
            yield f"data: {json.dumps(row)}\n\n"
        yield 'data: {"__done__": true}\n\n'

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _process_one_agent_count(profile, labels):
    """Count agents per platform on one console via GET /agents/count. Never raises."""
    from s1am.cli import _agent_counts_by_platform
    from s1am.api.client import SentinelOneClient

    display = labels.get(profile, profile) if profile else "default"
    t0 = time.monotonic()
    try:
        cfg = _load_config_silent(profile=profile)
        if not cfg or not cfg.api_token:
            raise ValueError("No API token configured for this profile")
        client = SentinelOneClient(
            base_url=cfg.base_url,
            api_token=cfg.api_token,
            api_path=cfg.api_path,
            timeout=cfg.timeout,
            verify=cfg.verify_ssl,
            auth_prefix=cfg.auth_prefix,
        )
        row = {"console": display}
        row.update(_agent_counts_by_platform(client))
        _log.info("[agent-count] console=%s total=%s elapsed=%.2fs",
                  display, row["Total"], time.monotonic() - t0)
        return row
    except Exception as exc:
        _log.error("[agent-count] console=%s error=%s", display, exc)
        return {"console": display, "Total": f"ERROR: {exc}"}


def _process_one_agent_version_count(profile, labels):
    """Count agents per agent version on one console (see cli._agent_version_counts). Never raises."""
    from s1am.cli import _agent_version_counts
    from s1am.api.client import SentinelOneClient

    display = labels.get(profile, profile) if profile else "default"
    t0 = time.monotonic()
    try:
        cfg = _load_config_silent(profile=profile)
        if not cfg or not cfg.api_token:
            raise ValueError("No API token configured for this profile")
        client = SentinelOneClient(
            base_url=cfg.base_url,
            api_token=cfg.api_token,
            api_path=cfg.api_path,
            timeout=cfg.timeout,
            verify=cfg.verify_ssl,
            auth_prefix=cfg.auth_prefix,
        )
        row = {"console": display}
        row.update(_agent_version_counts(client))
        _log.info("[agent-version-count] console=%s total=%s versions=%d elapsed=%.2fs",
                  display, row["Total"], len(row["versions"]), time.monotonic() - t0)
        return row
    except Exception as exc:
        _log.error("[agent-version-count] console=%s error=%s", display, exc)
        return {"console": display, "Total": f"ERROR: {exc}"}


@app.route("/api/agent-version-count-stream", methods=["POST"])
def agent_version_count_stream():
    """Stream per-console agent counts by version via SSE. Discovery walks one agent per
    version, so a big console takes a minute or two: the per-console wait is 600 s."""
    data = request.get_json() or {}
    profiles = _resolve_profiles(data.get("profiles", []))
    if not profiles:
        return jsonify({"success": False, "error": "No consoles selected."}), 400

    labels = _load_labels()
    result_q = queue.Queue()

    def worker(profile):
        result_q.put(_process_one_agent_version_count(profile, labels))

    threads = [threading.Thread(target=worker, args=(p,), daemon=True) for p in profiles]
    for t in threads:
        t.start()

    def generate():
        total = len(profiles)
        yield f"data: {json.dumps({'__total__': total})}\n\n"
        for _ in range(total):
            try:
                row = result_q.get(timeout=600)
            except queue.Empty:
                row = {"console": "?", "Total": "TIMEOUT"}
            yield f"data: {json.dumps(row)}\n\n"
        yield 'data: {"__done__": true}\n\n'

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/agent-count-stream", methods=["POST"])
def agent_count_stream():
    """Stream per-console agent counts by platform via SSE."""
    data = request.get_json() or {}
    profiles = _resolve_profiles(data.get("profiles", []))
    if not profiles:
        return jsonify({"success": False, "error": "No consoles selected."}), 400

    labels = _load_labels()
    result_q = queue.Queue()

    def worker(profile):
        result_q.put(_process_one_agent_count(profile, labels))

    threads = [threading.Thread(target=worker, args=(p,), daemon=True) for p in profiles]
    for t in threads:
        t.start()

    def generate():
        total = len(profiles)
        yield f"data: {json.dumps({'__total__': total})}\n\n"
        for _ in range(total):
            try:
                row = result_q.get(timeout=180)
            except queue.Empty:
                row = {"console": "?", "Total": "TIMEOUT"}
            yield f"data: {json.dumps(row)}\n\n"
        yield 'data: {"__done__": true}\n\n'

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _process_one_agent_version(profile, labels):
    """
    Query one console for the latest 64-bit GA agent package version per OS.

    Endpoint : GET /web/api/v2.1/update/agent/packages
    Filters  : packageTypes=Agent, platformTypes=windows,linux,macos,
               status=ga, osArches=64 bit
    Picks the highest semantic version per OS.  Never raises.
    """
    display  = labels.get(profile, profile) if profile else "default"
    endpoint = "update/agent/packages"
    t0 = time.monotonic()

    row = {
        "console": display,
        "Windows": "Not Available",
        "Linux":   "Not Available",
        "macOS":   "Not Available",
    }

    params = {
        "packageTypes": "Agent",
        "status":        "ga",
        "osArches":      "64 bit",
        "limit":         1000,
    }

    _log.info(
        "[agent-versions] console=%s endpoint=%s packageTypes=%s status=%s osArches=%s",
        display, endpoint,
        params["packageTypes"],
        params["status"], params["osArches"],
    )

    try:
        cfg = _load_config_silent(profile=profile)
        if not cfg or not cfg.api_token:
            raise ValueError("No API token configured for this profile")

        from s1am.api.client import SentinelOneClient

        client = SentinelOneClient(
            base_url=cfg.base_url,
            api_token=cfg.api_token,
            api_path=cfg.api_path,
            timeout=cfg.timeout,
            verify=cfg.verify_ssl,
            auth_prefix=cfg.auth_prefix,
        )

        def _pver(v):
            """Parse a dotted version string into a comparable tuple of ints."""
            parts = []
            for x in str(v or "0").split("."):
                try:
                    parts.append(int(x))
                except (ValueError, TypeError):
                    parts.append(0)
            return tuple(parts) if parts else (0,)

        pages    = client.paginate(endpoint, params=params)
        packages = [
            item
            for page in pages
            for item in ((page.get("data") or []) if isinstance(page, dict) else [])
        ]

        _log.info("[agent-versions] console=%s packages_returned=%d", display, len(packages))

        # Pick the highest semantic version per OS
        latest = {}
        for pkg in packages:
            if not isinstance(pkg, dict):
                continue
            os_type = (pkg.get("osType") or pkg.get("platformType") or "").lower()
            version  = pkg.get("version") or ""
            if os_type in ("windows", "linux", "macos") and version:
                if os_type not in latest or _pver(version) > _pver(latest[os_type]):
                    latest[os_type] = version

        row["Windows"] = latest.get("windows") or "Not Available"
        row["Linux"]   = latest.get("linux")   or "Not Available"
        row["macOS"]   = latest.get("macos")   or "Not Available"

        _log.info(
            "[agent-versions] console=%s windows=%s linux=%s macos=%s elapsed=%.2fs",
            display, row["Windows"], row["Linux"], row["macOS"],
            time.monotonic() - t0,
        )

    except Exception as exc:
        _log.error("[agent-versions] console=%s error=%s", display, exc)
        row["Windows"] = "Error"
        row["Linux"]   = "Error"
        row["macOS"]   = "Error"

    return row


def _powerquery_request(cfg, query, start_time="36h"):
    """POST a PowerQuery to /sdl/api/powerQuery and return the parsed JSON response."""
    import requests as _requests
    url = f"{cfg.base_url.rstrip('/')}/sdl/api/powerQuery"
    headers = {
        "Authorization": f"Bearer {cfg.powerquery_token or cfg.api_token}",   # the MGMT token works for PowerQuery
        "Content-Type": "application/json",
    }
    resp = _requests.post(
        url,
        json={"query": query, "startTime": start_time},
        headers=headers,
        timeout=60,
        verify=cfg.verify_ssl,
    )
    resp.raise_for_status()
    return resp.json()


def _pq_rows_to_dicts(pq_response):
    """Convert columnar PowerQuery response {columns, values} to list of dicts."""
    cols = [
        (c["name"] if isinstance(c, dict) else str(c))
        for c in (pq_response.get("columns") or [])
    ]
    return [
        {cols[i]: v for i, v in enumerate(row) if i < len(cols)}
        for row in (pq_response.get("values") or [])
    ]


_PROBE_QUERY = (
    'dataSource.vendor != "SentinelOne" AND NOT isempty(dataSource.vendor)\n'
    '| limit 1'
)

_DETAIL_QUERY = (
    'dataSource.vendor != "SentinelOne" AND NOT isempty(dataSource.vendor)\n'
    '| group SiteCount = count() by account.id, account.name, site.id, site.name\n'
    '| sort -SiteCount\n'
    '| limit 1000'
)


def _probe_third_party_ingest(profile, labels, start_time):
    """
    Run the third-party ingest probe on one console.
    Returns a list of site-level rows (empty list if no third-party data or no token).
    Never raises.
    """
    display = labels.get(profile, profile) if profile else "default"
    try:
        cfg = _load_config_silent(profile=profile)
        if not cfg or not (cfg.powerquery_token or cfg.api_token):
            _log.info("[third-party-ingest] console=%s skipped — no API token", display)
            return []

        _log.info("[third-party-ingest] console=%s probing start_time=%s", display, start_time)
        probe = _powerquery_request(cfg, _PROBE_QUERY, start_time)
        if not (probe.get("values") or []):
            _log.info("[third-party-ingest] console=%s no third-party data found", display)
            return []

        _log.info("[third-party-ingest] console=%s third-party data found — running detail query", display)
        detail = _powerquery_request(cfg, _DETAIL_QUERY, start_time)
        rows = _pq_rows_to_dicts(detail)
        for row in rows:
            row["console"] = display
        _log.info("[third-party-ingest] console=%s site_rows=%d", display, len(rows))
        return rows
    except Exception as exc:
        _log.error("[third-party-ingest] console=%s error=%s", display, exc)
        return [{"console": display, "account.id": "ERROR", "account.name": str(exc),
                 "site.id": "—", "site.name": "—", "SiteCount": 0}]


@app.route("/api/third-party-ingest-stream", methods=["POST"])
def third_party_ingest_stream():
    """Stream third-party data ingest results (one SSE message per console) via SSE."""
    data = request.get_json() or {}
    profiles = _resolve_profiles(data.get("profiles", []))
    start_time = (data.get("start_time") or "36h").strip()

    if not profiles:
        return jsonify({"success": False, "error": "No consoles selected."}), 400

    labels = _load_labels()
    result_q = queue.Queue()

    def worker(profile):
        result_q.put(_probe_third_party_ingest(profile, labels, start_time))

    threads = [threading.Thread(target=worker, args=(p,), daemon=True) for p in profiles]
    for t in threads:
        t.start()

    def generate():
        total = len(profiles)
        yield f"data: {json.dumps({'__total__': total})}\n\n"
        for _ in range(total):
            try:
                rows = result_q.get(timeout=120)
            except queue.Empty:
                rows = []
            yield f"data: {json.dumps(rows)}\n\n"
        yield 'data: {"__done__": true}\n\n'

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/agent-versions-stream", methods=["POST"])
def agent_versions_stream():
    """Stream agent version rows (one per console) via SSE."""
    data = request.get_json() or {}
    profiles = _resolve_profiles(data.get("profiles", []))
    if not profiles:
        return jsonify({"success": False, "error": "No consoles selected."}), 400

    labels = _load_labels()
    result_q = queue.Queue()

    def worker(profile):
        result_q.put(_process_one_agent_version(profile, labels))

    threads = [threading.Thread(target=worker, args=(p,), daemon=True) for p in profiles]
    for t in threads:
        t.start()

    def generate():
        total = len(profiles)
        console_names = [labels.get(p, p) if p else "default" for p in profiles]
        yield f"data: {json.dumps({'__total__': total, '__consoles__': console_names})}\n\n"
        for _ in range(total):
            try:
                row = result_q.get(timeout=180)
            except queue.Empty:
                row = {
                    "console": "?",
                    "Windows": "Error",
                    "Linux":   "Error",
                    "macOS":   "Error",
                }
            yield f"data: {json.dumps(row)}\n\n"
        yield 'data: {"__done__": true}\n\n'

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/agent-versions-export", methods=["POST"])
def agent_versions_export():
    """Return an XLSX file built from the provided agent-version row data."""
    import io
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return jsonify({"success": False, "error": "openpyxl is required for Excel export."}), 500

    data = request.get_json() or {}
    rows = data.get("rows") or []

    COLUMNS = [
        ("console", "Console"),
        ("Windows", "Windows"),
        ("Linux",   "Linux"),
        ("macOS",   "macOS"),
    ]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Agent Versions"

    hdr_fill = PatternFill("solid", fgColor="1e2538")
    hdr_font = Font(bold=True, color="e2e8f0")

    for col_idx, (_, label) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=1, column=col_idx, value=label)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.alignment = Alignment(horizontal="left")

    for row_idx, row in enumerate(rows, 2):
        for col_idx, (key, _) in enumerate(COLUMNS, 1):
            c = ws.cell(row=row_idx, column=col_idx, value=row.get(key, ""))
            if isinstance(c.value, str) and c.value.startswith("="):
                c.data_type = "s"

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 60)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    return Response(
        buf.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=agent-versions.xlsx"},
    )


@app.route("/api/ga-versions")
def ga_versions():
    """Latest GA agent version per OS on every configured console, in parallel (30 s per console).
    Served from memory for 30 minutes; ?refresh=true queries the consoles again. Read-only."""
    from s1am.agents import ga_versions as gv
    from s1am.api.config import Config
    force = (request.args.get("refresh") or "").lower() in ("1", "true", "yes")
    consoles = Config.list_consoles()
    if not consoles:
        return jsonify({"error": "No consoles configured. Add one in Settings first."}), 400
    result = gv.cached_scan(_build_client_for_console, consoles, labels=_load_labels(), force=force)
    bad = [c["console"] for c in result["consoles"] if c.get("error")]
    _log.info("[ga-versions] consoles=%d unreachable=%s cache=%s", len(consoles), ",".join(bad) or "-", result["fromCache"])
    return jsonify(result)



# ─── Agent Release Publisher (Staging, Global scope → verify → OneDrive → Jira/JSM) ───────────────
# Long work (download + upload, and the Jira creates) runs in a background thread; the page polls
# /api/releases/<id> for progress. Nothing is created in Jira until POST .../approve. Secrets come only from
# environment variables / .env (release/config.py) and never appear in answers, logs or the database.
_release_jobs = {}
_release_lock = threading.Lock()


def _release_store():
    from s1am.agent_release.store import Store
    return Store()


def _release_deps(rid):
    from s1am.agent_release import config as rcfg, workflow as wf
    from s1am.agent_release.graph import Graph, msal_token_provider
    from s1am.agent_release.jira import Jira
    st = rcfg.settings()
    if st["missing"]:
        raise ValueError("Not configured yet: " + ", ".join(st["missing"]) + ". See README › Agent Release Publisher.")
    if not _is_staging_console(st["console"]):
        raise ValueError(f"[release] console = {st['console']} is not the Staging console. Packages are taken from Staging only.")

    def progress(**kw):
        with _release_lock:
            _release_jobs.setdefault(rid, {}).update(kw)
    if st["graph"]["mode"] == "local":       # a OneDrive folder synced on this computer; no Entra app needed
        from s1am.agent_release.local_drive import LocalDrive
        graph = LocalDrive(st["graph"]["local_path"], st["graph"]["share_link"])
    else:
        graph = Graph(msal_token_provider(rcfg.secret("GRAPH_TENANT_ID"), rcfg.secret("GRAPH_CLIENT_ID"), rcfg.secret("GRAPH_CLIENT_SECRET")))
    jira = Jira(st["jira"]["base_url"], rcfg.secret("JIRA_EMAIL"), rcfg.secret("JIRA_API_TOKEN"))
    work = str(Path.home() / ".config" / "s1am" / "release_work")
    return wf.Deps(_build_client_for_console(st["console"]), graph, jira, rcfg.rules(), st, work, progress=progress)


def _release_run(rid, fn, label):
    """Run one workflow call in the background; its progress is kept in _release_jobs[rid]."""
    with _release_lock:
        if (_release_jobs.get(rid) or {}).get("running"):
            raise ValueError("This release is already running.")
        _release_jobs[rid] = {"running": True, "phase": label, "started": time.time()}

    def work():
        try:
            fn()
        except Exception as exc:
            _log.exception("[release] %s failed", rid)
            from s1am.agent_release.workflow import _clean
            with _release_lock:
                _release_jobs[rid]["error"] = _clean(exc)
        finally:
            with _release_lock:
                _release_jobs[rid]["running"] = False
    threading.Thread(target=work, daemon=True).start()


def _release_view(row):
    """A release for the page: no local paths."""
    if not row:
        return None
    row = dict(row)
    row["files"] = [{k: v for k, v in f.items() if k != "local_path"} for f in row.get("files") or []]
    with _release_lock:
        row["job"] = dict(_release_jobs.get(row["id"]) or {})
    return row


def _release_error(exc, status=400):
    from s1am.agent_release.workflow import _clean
    return jsonify({"success": False, "error": _clean(exc)}), status


@app.route("/api/releases")
def releases_list():
    from s1am.agent_release import config as rcfg
    try:
        st, rules = rcfg.settings(), rcfg.rules()
    except Exception as exc:
        return _release_error(exc, 500)
    return jsonify({"success": True, "releases": [_release_view(r) for r in _release_store().list()],
                    "config": {"missing": st["missing"], "console": st["console"], "staging": bool(st["console"]) and _is_staging_console(st["console"]),
                               "jira_base": st["jira"]["base_url"], "rules_file": str(rcfg.RULES_FILE),
                               "os": {k: v["label"] for k, v in rules["os"].items()},
                               "destinations": {k: v["destinations"] for k, v in rules["os"].items()}}})


@app.route("/api/releases/versions")
def releases_versions():
    """Global agent package versions for one OS on the Staging console (read-only)."""
    from s1am.agent_release import config as rcfg
    from s1am.agent_release.s1_packages import list_versions
    os_type = (request.args.get("os") or "").strip()
    st = rcfg.settings()
    if not st["console"] or not _is_staging_console(st["console"]):
        return _release_error("Set [release] console to the Staging console profile first.")
    if os_type not in rcfg.rules()["os"]:
        return _release_error("Unknown OS.")
    try:
        vs = list_versions(_build_client_for_console(st["console"]), os_type)
    except Exception as exc:
        return _release_error(exc, 502)
    return jsonify({"success": True, "versions": [{"version": v, "minor": m, "status": s} for v, m, s in vs]})


@app.route("/api/releases/publish", methods=["POST"])
def releases_publish():
    """Start (or resume a failed) release for {os, version}: download, verify, upload, draft. Runs in the background."""
    from s1am.eap import service as eap_service
    from s1am.agent_release import config as rcfg, workflow as wf
    from s1am.agent_release.store import DuplicateRelease
    body = request.get_json(silent=True) or {}
    os_type, version = (body.get("os") or "").strip(), (body.get("version") or "").strip()
    if os_type not in rcfg.rules()["os"] or not re.fullmatch(r"\d+(\.\d+){1,4}", version):
        return _release_error("Pick an OS and a version such as 25.1.2.3.")
    store = _release_store()
    try:
        deps_probe = rcfg.settings()
        rid, resumed = wf.start(store, deps_probe["console"], os_type, version, eap_service.actor())
        deps = _release_deps(rid)
    except DuplicateRelease as exc:
        return jsonify({"success": False, "error": str(exc), "release": _release_view(exc.row)}), 409
    except Exception as exc:
        return _release_error(exc)
    try:
        _release_run(rid, lambda: wf.prepare(store, rid, deps), "Starting")
    except ValueError as exc:
        return _release_error(exc, 409)
    _log.info("[release] publish %s %s id=%s resumed=%s", os_type, version, rid, resumed)
    return jsonify({"success": True, "id": rid, "resumed": resumed})


@app.route("/api/releases/<int:rid>")
def releases_get(rid):
    store = _release_store()
    row = store.get(rid)
    if not row:
        return _release_error("No such release.", 404)
    return jsonify({"success": True, "release": _release_view(row), "audit": store.audit_rows(rid, 50)})


@app.route("/api/releases/<int:rid>/approve", methods=["POST"])
def releases_approve(rid):
    """Create the EDR issue, the LWT issue, the ITSM request, the links and the comment. Only for a drafted release."""
    from s1am.eap import service as eap_service
    from s1am.agent_release import workflow as wf
    store = _release_store()
    row = store.get(rid)
    if not row:
        return _release_error("No such release.", 404)
    if row["status"] != "drafted":
        return _release_error(f"Only a drafted release can be approved (this one is {row['status']}).", 409)
    if row.get("duplicates"):
        return _release_error("Jira already has tickets for this release: " + ", ".join(row["duplicates"]) + ". Nothing will be created.", 409)
    try:
        deps = _release_deps(rid)
        actor = eap_service.actor()
        _release_run(rid, lambda: wf.approve(store, rid, deps, actor), "Creating the Jira tickets")
    except Exception as exc:
        return _release_error(exc, 409 if isinstance(exc, ValueError) else 400)
    return jsonify({"success": True, "id": rid})


@app.route("/api/releases/<int:rid>/retry", methods=["POST"])
def releases_retry(rid):
    """Continue a failed release from the step that failed."""
    from s1am.eap import service as eap_service
    from s1am.agent_release import workflow as wf
    store = _release_store()
    row = store.get(rid)
    if not row:
        return _release_error("No such release.", 404)
    if row["status"] != "failed":
        return _release_error(f"Only a failed release can be retried (this one is {row['status']}).", 409)
    try:
        deps = _release_deps(rid)
        actor = eap_service.actor()
        _release_run(rid, lambda: wf.retry(store, rid, deps, actor), f"Retrying from {row.get('failed_step') or 'the start'}")
    except Exception as exc:
        return _release_error(exc, 409 if isinstance(exc, ValueError) else 400)
    return jsonify({"success": True, "id": rid})


# ── Connecting Jira and OneDrive from the UI (Agent releases › Connect) ───────────────────────────────
# Secrets are accepted on save/test only and are never sent back: the page sees "set" and where it is kept.
def _rl_conn_state():
    from s1am.agent_release import config as rcfg
    st = rcfg.settings()
    status = {n: rcfg.secret_status(n) for n in rcfg.SECRET_NAMES}
    shown = {n: (os.environ.get(n, "") if n not in rcfg.MASKED else "") for n in rcfg.SECRET_NAMES}
    consoles = []
    from s1am.api.config import Config as _Cfg
    for c in _Cfg.list_consoles():
        consoles.append({"code": c, "label": _load_labels().get(c, c), "staging": _is_staging_console(c)})
    return {"console": {"value": st["console"], "options": consoles},
            "jira": {**st["jira"], "email": shown["JIRA_EMAIL"], "token": status["JIRA_API_TOKEN"], "email_status": status["JIRA_EMAIL"]},
            "graph": {**st["graph"], "tenant_id": shown["GRAPH_TENANT_ID"], "client_id": shown["GRAPH_CLIENT_ID"],
                      "secret": status["GRAPH_CLIENT_SECRET"], "tenant_status": status["GRAPH_TENANT_ID"], "client_status": status["GRAPH_CLIENT_ID"]},
            "missing": st["missing"], "env_file": str(rcfg.USER_ENV),
            "onedrive_roots": [str(p) for p in __import__("s1am.agent_release.local_drive", fromlist=["onedrive_roots"]).onedrive_roots()]}


@app.route("/api/releases/connections")
def rl_connections():
    try:
        return jsonify({"success": True, **_rl_conn_state()})
    except Exception as exc:
        return _release_error(exc, 500)


@app.route("/api/releases/connections/console", methods=["POST"])
def rl_conn_console():
    from s1am.agent_release import config as rcfg
    code = ((request.get_json(silent=True) or {}).get("console") or "").strip()
    if not code or not _is_staging_console(code):
        return _release_error("Pick the Staging console (its address must say staging).")
    rcfg.save_section("release", {"console": code})
    _log.info("[release] connection: console set to %s", code)
    return jsonify({"success": True, **_rl_conn_state()})


def _rl_jira_values(body):
    from s1am.agent_release import config as rcfg
    keys = ("base_url", "email", "edr_project", "lwt_project", "link_type", "service_desk_id", "request_type_id")
    v = {k: str(body.get(k) or "").strip() for k in keys}
    v["edr_project"], v["lwt_project"] = v["edr_project"].upper(), v["lwt_project"].upper()
    token = (body.get("token") or "").strip() or rcfg.secret("JIRA_API_TOKEN")
    return v, token


@app.route("/api/releases/connections/jira/test", methods=["POST"])
def rl_conn_jira_test():
    """Read-only checks with what was typed (an empty token field means: use the saved one)."""
    from s1am.agent_release import config as rcfg, connections as conn
    v, token = _rl_jira_values(request.get_json(silent=True) or {})
    if not token:
        return _release_error("Paste the Jira API token.")
    try:
        checks = conn.jira_check(v, token, rcfg.rules())
    except Exception as exc:
        return _release_error(exc)
    return jsonify({"success": True, "checks": checks})


@app.route("/api/releases/connections/jira", methods=["POST"])
def rl_conn_jira_save():
    from s1am.agent_release import config as rcfg, connections as conn
    body = request.get_json(silent=True) or {}
    v, _ = _rl_jira_values(body)
    try:
        base = conn.check_jira_input(v)
        secrets = {"JIRA_EMAIL": v["email"]}
        if (body.get("token") or "").strip():
            secrets["JIRA_API_TOKEN"] = body["token"].strip()
        if rcfg.secret_status("JIRA_EMAIL")["source"] == "environment":
            secrets.pop("JIRA_EMAIL")
        rcfg.save_secrets(secrets)
        rcfg.save_section("jira", {"base_url": base, "edr_project": v["edr_project"], "lwt_project": v["lwt_project"],
                                   "link_type": v["link_type"], "service_desk_id": v["service_desk_id"], "request_type_id": v["request_type_id"]})
    except Exception as exc:
        return _release_error(exc)
    _log.info("[release] connection: Jira settings saved (token %s)", "replaced" if "JIRA_API_TOKEN" in secrets else "kept")
    return jsonify({"success": True, **_rl_conn_state()})


def _rl_graph_values(body):
    from s1am.agent_release import config as rcfg
    keys = ("tenant_id", "client_id", "folder_url", "site", "drive", "drive_id", "base_path")
    v = {k: str(body.get(k) or "").strip() for k in keys}
    secret = (body.get("secret") or "").strip() or rcfg.secret("GRAPH_CLIENT_SECRET")
    return v, secret


@app.route("/api/releases/connections/graph/test", methods=["POST"])
def rl_conn_graph_test():
    """Read-only, unless write=true: then one empty test folder is created under the base folder and deleted."""
    from s1am.agent_release import connections as conn
    body = request.get_json(silent=True) or {}
    v, secret = _rl_graph_values(body)
    if not secret:
        return _release_error("Paste the client secret.")
    try:
        checks, resolved = conn.graph_check(v, secret, write=bool(body.get("write")))
    except Exception as exc:
        return _release_error(exc)
    if body.get("write"):
        _log.info("[release] connection: OneDrive write check run")
    return jsonify({"success": True, "checks": checks, "resolved": resolved})


@app.route("/api/releases/connections/graph", methods=["POST"])
def rl_conn_graph_save():
    """Save the Entra app ids/secret and where releases go. A pasted folder address is saved as what the last test
    resolved it to (drive_id + base_path), so the next publish needs no lookup."""
    from s1am.agent_release import config as rcfg, connections as conn
    body = request.get_json(silent=True) or {}
    v, _ = _rl_graph_values(body)
    try:
        conn.check_graph_input(v)
        if not (v["drive_id"] or v["site"]):
            raise ValueError("Test the connection first, or fill in the site.")
        if not v["base_path"]:
            raise ValueError("Choose the folder the releases go in.")
        secrets = {"GRAPH_TENANT_ID": v["tenant_id"], "GRAPH_CLIENT_ID": v["client_id"]}
        secrets = {k: x for k, x in secrets.items() if rcfg.secret_status(k)["source"] != "environment"}
        if (body.get("secret") or "").strip():
            secrets["GRAPH_CLIENT_SECRET"] = body["secret"].strip()
        rcfg.save_secrets(secrets)
        rcfg.save_section("graph", {"mode": "graph", "site": v["site"], "drive": v["drive"] or "Documents", "drive_id": v["drive_id"], "base_path": v["base_path"]})
    except Exception as exc:
        return _release_error(exc)
    _log.info("[release] connection: OneDrive settings saved (secret %s)", "replaced" if "GRAPH_CLIENT_SECRET" in secrets else "kept")
    return jsonify({"success": True, **_rl_conn_state()})


@app.route("/api/releases/connections/local/test", methods=["POST"])
def rl_conn_local_test():
    """Checks for a synced OneDrive folder. Only write=true writes: one small file, removed again."""
    from s1am.agent_release import connections as conn
    body = request.get_json(silent=True) or {}
    try:
        checks = conn.local_check({"local_path": body.get("local_path"), "share_link": body.get("share_link")}, write=bool(body.get("write")))
    except Exception as exc:
        return _release_error(exc)
    return jsonify({"success": True, "checks": checks})


@app.route("/api/releases/connections/local", methods=["POST"])
def rl_conn_local_save():
    from pathlib import Path as _P
    from s1am.agent_release import config as rcfg, connections as conn
    body = request.get_json(silent=True) or {}
    try:
        checks = conn.local_check({"local_path": body.get("local_path"), "share_link": body.get("share_link")})
        bad = [c for c in checks if c["status"] == "fail"]
        if bad:
            raise ValueError(f"{bad[0]['name']}: {bad[0]['detail']}")
        path = str(_P(body["local_path"].strip()).expanduser())
        rcfg.save_section("graph", {"mode": "local", "local_path": path, "share_link": body["share_link"].strip()})
    except Exception as exc:
        return _release_error(exc)
    _log.info("[release] connection: OneDrive set to a synced folder")
    return jsonify({"success": True, **_rl_conn_state()})

@app.route("/api/bulk-lookup-template")
def bulk_lookup_template():
    """A blank Bulk lookup sheet: Console URL and Account Name, plus one example row to overwrite."""
    import io
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return jsonify({"success": False, "error": "openpyxl is required for the Excel template."}), 500
    fmt = (request.args.get("format") or "xlsx").lower()
    header = ["Console URL", "Account Name"]
    example = ["https://your-console.sentinelone.net", "Example Account Name"]
    if fmt == "csv":
        return Response("\ufeff" + ",".join(header) + "\r\n" + ",".join(example) + "\r\n",
                        mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=bulk-lookup-template.csv"})
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Bulk lookup"
    for i, label in enumerate(header, 1):
        c = ws.cell(row=1, column=i, value=label)
        c.font = Font(bold=True, color="e2e8f0")
        c.fill = PatternFill("solid", fgColor="1e2538")
        c.alignment = Alignment(horizontal="left")
    for i, v in enumerate(example, 1):
        ws.cell(row=2, column=i, value=v)
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 36
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=bulk-lookup-template.xlsx"})


@app.route("/api/bulk-lookup-file", methods=["POST"])
def bulk_lookup_file():
    uploaded = request.files.get("excel_file")
    if not uploaded or not uploaded.filename:
        return jsonify({"success": False, "error": "No file uploaded."}), 400

    fname = uploaded.filename.lower()
    try:
        if fname.endswith(".csv"):
            import csv
            import io as _io
            text = uploaded.read().decode("utf-8-sig")
            rows = list(csv.reader(_io.StringIO(text)))
        elif fname.endswith((".xlsx", ".xls")):
            import openpyxl
            wb = openpyxl.load_workbook(uploaded, read_only=True, data_only=True)
            ws = wb.active
            rows = [
                [str(cell.value).strip() if cell.value is not None else "" for cell in row]
                for row in ws.iter_rows()
            ]
            wb.close()
        else:
            return jsonify({
                "success": False,
                "error": "Unsupported file type. Please upload a .xlsx, .xls, or .csv file.",
            }), 400
    except Exception as exc:
        return jsonify({"success": False, "error": f"Failed to parse file: {exc}"}), 400

    # Skip header row
    if rows and rows[0] and rows[0][0].strip().lower() in (
        "console url", "console_url", "url", "console", "column a"
    ):
        rows = rows[1:]

    pairs = [
        (r[0].strip(), r[1].strip())
        for r in rows
        if len(r) >= 2 and r[0].strip() and r[1].strip()
    ]
    if not pairs:
        return jsonify({
            "success": False,
            "error": "No valid rows found. Expected two columns: Console URL, Account Name.",
        }), 400

    from s1am.cli import _console_name, _find_profile_for_url
    from s1am.api.client import SentinelOneClient
    from s1am.api.exceptions import SentinelOneError

    results = []
    for console_url, account_name in pairs:
        console_name = _console_name(console_url)
        profile = _find_profile_for_url(console_url)

        if profile is None:
            results.append({
                "console_name": console_name,
                "account_name": account_name,
                "account_id": None,
                "status": "NO_PROFILE",
            })
            continue

        try:
            cfg = _load_config_silent(profile=profile)
            if not cfg or not cfg.api_token:
                raise ValueError("No API token configured for this profile")
            client = SentinelOneClient(
                base_url=cfg.base_url,
                api_token=cfg.api_token,
                api_path=cfg.api_path,
                timeout=cfg.timeout,
                verify=cfg.verify_ssl,
                auth_prefix=cfg.auth_prefix,
            )
            pages = client.paginate("accounts", params={"name": account_name, "limit": 100})
            accounts = [item for page in pages for item in (page.get("data") or [])]
            match = next(
                (a for a in accounts if a.get("name", "").lower() == account_name.lower()),
                None,
            )
            results.append({
                "console_name": console_name,
                "account_name": account_name,
                "account_id": match["id"] if match else None,
                "status": "FOUND" if match else "NOT_FOUND",
            })
        except (SentinelOneError, ValueError) as exc:
            results.append({
                "console_name": console_name,
                "account_name": account_name,
                "account_id": None,
                "status": f"ERROR: {exc}",
            })

    return jsonify({
        "success": True,
        "data": results,
        "raw": json.dumps(results, indent=2, sort_keys=True),
        "preferred_view": "table",
        "cli": f"# Parsed {len(pairs)} row(s) from {uploaded.filename}",
    })


# ─── Entry Point ──────────────────────────────────────────────────────────────

# ── Live reload ──────────────────────────────────────────────────────────────
# The server watches its own Python files and restarts itself when one changes (Werkzeug's reloader:
# a small watcher process keeps the port and re-spawns the server process). index.html never needs a
# restart (TEMPLATES_AUTO_RELOAD). A reload waits until nothing is running — no request in flight
# (streams included: console checks, multi-console commands) and no usage or churn sync — so a code
# edit never cuts a job in half.

_inflight = {"n": 0}
_inflight_lock = threading.Lock()
RELOAD_MAX_WAIT = 15 * 60   # seconds; a stuck connection must not block reloading for good


class _InflightMiddleware:
    """Counts requests until their response body is closed (so a long SSE stream counts as in flight)."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        with _inflight_lock:
            _inflight["n"] += 1
        try:
            body = self.wsgi_app(environ, start_response)
        except BaseException:
            self._done()
            raise
        return _ClosingIter(body, self._done)

    @staticmethod
    def _done():
        with _inflight_lock:
            _inflight["n"] -= 1


class _ClosingIter:
    def __init__(self, body, on_close):
        self.body, self.on_close, self.closed = body, on_close, False

    def __iter__(self):
        return iter(self.body)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if hasattr(self.body, "close"):
                self.body.close()
        finally:
            self.on_close()


app.wsgi_app = _InflightMiddleware(app.wsgi_app)


def busy_jobs():
    """What a reload would interrupt right now (empty list = safe to reload)."""
    jobs = []
    if _usage_sync_state.get("running"):
        jobs.append("usage sync")
    if _churn_sync_state.get("running"):
        jobs.append("churn sync")
    rel = [k for k, j in _release_jobs.items() if j.get("running")]
    if rel:
        jobs.append(f"agent release publish ({len(rel)})")
    n = _inflight["n"]
    if n:
        jobs.append(f"{n} request{'s' if n != 1 else ''} in flight")
    return jobs


def _install_reload_guard(poll=1.0, max_wait=RELOAD_MAX_WAIT):
    """Make Werkzeug's reloader wait for running work before it restarts the server process."""
    from werkzeug import _reloader

    original = _reloader.ReloaderLoop.trigger_reload
    if getattr(original, "_s1am_guard", False):
        return

    def trigger_reload(self, filename):
        start = last_note = time.time()
        jobs = busy_jobs()
        if jobs:
            print(f"  * Change in {filename} — reloading once this finishes: {', '.join(jobs)}", flush=True)
        while jobs and time.time() - start < max_wait:
            time.sleep(poll)
            jobs = busy_jobs()
            if jobs and time.time() - last_note >= 30:
                print(f"  * Still waiting to reload: {', '.join(jobs)}", flush=True)
                last_note = time.time()
        if jobs:
            print(f"  * Reloading after {max_wait // 60} min although still busy: {', '.join(jobs)}", flush=True)
        original(self, filename)

    trigger_reload._s1am_guard = True
    _reloader.ReloaderLoop.trigger_reload = trigger_reload


def reload_enabled(flag=None):
    """--no-reload wins, then S1AM_WEB_RELOAD, then [web] auto_reload in the config file; default on."""
    if flag is not None:
        return bool(flag)
    env = os.environ.get("S1AM_WEB_RELOAD")
    if env is None:
        from s1am.api.config import Config
        env = Config.section("web").get("auto_reload", "true")
    return str(env).strip().lower() not in ("0", "false", "no", "off")


def is_server_process(reload):
    """True in the process that serves requests: always without reload; only the re-spawned child with it."""
    return not reload or os.environ.get("WERKZEUG_RUN_MAIN") == "true"


# Files under ~/.config/s1am that hold tokens or keys. On macOS/Linux they are made owner-only (0600, folder 0700)
# at every start, in case an older version, a copy or a restore left them readable by others. On Windows the
# folder sits in your user profile, which only your account (and administrators) can open.
_SECRET_FILES = ("config", ".env", "web_secret.key", "prompt_keys.json", "sf_tokens.json")


def harden_local_files(base=None):
    if os.name != "posix":
        return []
    base = Path(base or Path.home() / ".config" / "s1am")
    fixed = []
    try:
        if base.is_dir() and (base.stat().st_mode & 0o077):
            os.chmod(base, 0o700); fixed.append(str(base))
        for name in _SECRET_FILES:
            f = base / name
            if f.is_file() and (f.stat().st_mode & 0o077):
                os.chmod(f, 0o600); fixed.append(str(f))
    except OSError:
        _log.exception("could not tighten permissions under %s", base)
    for f in fixed:
        _log.info("[secrets] made %s readable by this user only", f)
    return fixed


def run(host="127.0.0.1", port=5173, debug=False, open_browser=True, reload=None):
    reload = reload_enabled(reload)
    harden_local_files()
    first_start = os.environ.get("WERKZEUG_RUN_MAIN") is None   # the watcher, or the only process without reload

    if open_browser and first_start:
        import webbrowser

        def _open():
            time.sleep(1.2)
            webbrowser.open(f"http://{host}:{port}")

        threading.Thread(target=_open, daemon=True).start()

    if is_server_process(reload):
        # Schedulers belong in the serving process only; the watcher just restarts it.
        try:
            start_usage_scheduler()
        except Exception as exc:  # never block the UI on the scheduler
            _log.warning("usage scheduler not started: %s", exc)
        try:
            start_churn_scheduler()
        except Exception as exc:
            _log.warning("churn scheduler not started: %s", exc)
        if reload:
            _install_reload_guard()

    pkg = Path(__file__).resolve().parents[1]          # src/s1am
    app.run(host=host, port=port, debug=debug, use_reloader=reload, reloader_type="stat",
            exclude_patterns=_reload_excludes(pkg), extra_files=[str(f) for f in pkg.rglob("*.json")])


def _reload_excludes(pkg):
    """Only s1am's own files trigger a reload: skip the interpreter's and the virtualenv's packages."""
    out = []
    for prefix in {sys.prefix, sys.base_prefix}:
        if not str(pkg).startswith(str(Path(prefix).resolve())):
            out.append(os.path.join(prefix, "*"))
    return out


# ── Marketplace connectors (read-only) ───────────────────────────────────────

def _mp():
    from s1am.marketplace import service
    return service


def _mp_consoles():
    """Consoles to scan: every profile with a base URL, unless S1AM_MP_CONSOLES / [marketplace] consoles narrows it."""
    from s1am.api.config import Config
    from s1am.eap import service as eap_service
    known = sorted(eap_service.profiles())
    wanted = os.environ.get("S1AM_MP_CONSOLES") or Config.section("marketplace").get("consoles") or ""
    picked = [c.strip() for c in wanted.split(",") if c.strip()]
    return [c for c in picked if c in known] or known


def _mp_scan(force=False):
    svc = _mp()
    return svc, svc.cached_scan(_build_client_for_console, _mp_consoles(), force=force)


@app.route("/api/marketplace/summary")
def marketplace_summary():
    """Every console scanned (parallel), accounts + connectors views, totals. ?refresh=1 bypasses the cache."""
    force = request.args.get("refresh") in ("1", "true", "yes")
    svc, result = _mp_scan(force)
    instances = svc.instances_of(result)
    return jsonify({
        "fetched_at": result["fetched_at"], "from_cache": result.get("from_cache", False), "age": result.get("age", 0),
        "ttl": svc.DEFAULT_TTL, "labels": _load_labels(),
        "retention_source": svc.RETENTION_SOURCE,
        "consoles": [{k: v for k, v in c.items() if k != "instances"} | {"instances": len(c["instances"]),
                      "accounts": len({i["account_id"] for i in c["instances"]})} for c in result["consoles"]],
        "totals": svc.totals(result),
        "accounts": svc.account_rows(instances),
        "connectors": svc.connector_rows(instances),
        "instances": instances,
    })


@app.route("/api/marketplace/accounts/<console>/<account_id>")
def marketplace_account(console, account_id):
    svc, result = _mp_scan()
    detail = svc.account_detail(result, console, account_id)
    if not detail["instances"]:
        return jsonify({"error": f"No Marketplace connectors for account {account_id} on {console}"}), 404
    return jsonify(detail)


def _mp_instance_call(console, fn):
    from s1am.api.exceptions import SentinelOneError
    try:
        client = _build_client_for_console(console)
        return jsonify(fn(client))
    except SentinelOneError as exc:
        kind, msg = _mp()._classify(exc)
        return jsonify({"error": msg, "error_kind": kind}), 502
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/marketplace/instances/<console>/<instance_id>/log")
def marketplace_instance_log(console, instance_id):
    """Invocation log for one instance — loaded on demand, never for the whole list."""
    svc = _mp()
    limit = min(int(request.args.get("limit", 50) or 50), 200)
    return _mp_instance_call(console, lambda c: {"entries": svc.instance_log(c, instance_id, limit)})


@app.route("/api/marketplace/instances/<console>/<instance_id>/config")
def marketplace_instance_config(console, instance_id):
    """Config fields for one instance with secrets masked server-side."""
    svc = _mp()
    return _mp_instance_call(console, lambda c: svc.instance_config(c, instance_id))


@app.route("/api/marketplace/export.csv")
def marketplace_export():
    """CSV of the accounts, instances or connectors view, filtered like the page (same query params)."""
    svc, result = _mp_scan()
    view = request.args.get("view", "accounts")
    inst = svc.instances_of(result)
    q = (request.args.get("q") or "").lower().strip()
    consoles = [c for c in (request.args.get("console") or "").split(",") if c]   # one, several (comma-separated) or none = all
    connector = request.args.get("connector") or ""
    status = request.args.get("status") or ""
    retention = request.args.get("retention") or ""

    def keep(i):
        if consoles and i["console"] not in consoles: return False
        if connector and i["app_name"] != connector: return False
        if retention and not svc.retention_matches(svc.effective_retention(i), retention): return False
        if status == "enabled" and i["desired_status"] != "active": return False
        if status == "disabled" and i["desired_status"] == "active": return False
        if status == "alert" and not (i["has_alert"] or i["status"] == "activationfailed"): return False
        if q and q not in " ".join(str(v or "") for v in i.values()).lower(): return False
        return True
    inst = [i for i in inst if keep(i)]
    if view == "instances":
        cols = [("Console", "console"), ("Account", "account"), ("Account ID", "account_id"), ("Scope", "scope_level"), ("Site", "site"),
                ("Site ID", "site_id"), ("Connector", "app_name"), ("Category", "category"), ("Instance", "instance_name"),
                ("Instance ID", "instance_id"), ("Desired", "desired_status"), ("Status", "status"), ("Alert", "has_alert"),
                ("Alert message", "alert_message"), ("Creator", "creator"), ("Created", "created_at"),
                ("Last entity created", "last_entity_created_at"), ("App last installed", "app_last_installed_at"),
                ("Account retention (DV)", "account_retention.display"), ("Site retention (DV)", "site_retention.display"),
                ("Site retention inherited", "site_retention.inherited"), ("Ingest retention add-ons (days)", "account_retention.ingest_days")]
        rows = inst
    elif view == "connectors":
        cols = [("Connector", "app_name"), ("Category", "category"), ("Instances", "instances"), ("Enabled", "enabled"),
                ("With alerts", "alerts"), ("Consoles", "consoles"), ("Accounts", "account_count"), ("Sites", "site_count"),
                ("Account list", "_accounts"), ("Site list", "_sites")]
        rows = svc.connector_rows(inst)
        for r in rows:
            r["_accounts"] = [f"{a['console']}:{a['account']}" for a in r["accounts"]]
            r["_sites"] = [f"{s['console']}:{s['account']}/{s['site']}" for s in r["sites"]]
    else:
        cols = [("Console", "console"), ("Account", "account"), ("Account ID", "account_id"), ("Connectors installed", "instances"),
                ("Enabled", "enabled"), ("With alerts/errors", "alerts"), ("Site-level", "site_level"), ("Account-level", "account_level"),
                ("Last installed", "last_installed_at"), ("Last entity created", "last_entity_created_at"),
                ("Retention (DV)", "retention_display"), ("Retention days", "retention_days"), ("Ingest retention add-ons (days)", "ingest_retention_days"),
                ("Retention source", "retention.source"), ("Sites", "sites"), ("Connector names", "connectors")]
        rows = svc.account_rows(inst)
    body = svc.to_csv(rows, cols)
    name = f"marketplace-{view}-{datetime.datetime.now().strftime('%Y%m%d-%H%M')}.csv"
    return Response(body, mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={name}"})


# ── Usage & billing (SDL metering datasource, read-only) ─────────────────────

_usage_store = None
_usage_lock = threading.Lock()
_usage_sync_state = {"running": False, "started": None, "finished": None, "month": None, "result": None}


def _usage():
    """(service, store, products config) — the store is opened once per process."""
    global _usage_store
    from s1am.metering import service as svc
    with _usage_lock:
        if _usage_store is None:
            from s1am.api.config import Config
            db = os.environ.get("S1AM_USAGE_DB_PATH") or Config.section("usage").get("db_path") or None
            _usage_store = svc.Store(db)
    return svc, _usage_store, svc.load_products()


def _usage_consoles():
    """Consoles to meter: every profile with a base URL, unless S1AM_USAGE_CONSOLES / [usage] consoles narrows it."""
    from s1am.api.config import Config
    from s1am.eap import service as eap_service
    known = sorted(eap_service.profiles())
    wanted = os.environ.get("S1AM_USAGE_CONSOLES") or Config.section("usage").get("consoles") or ""
    picked = [c.strip() for c in wanted.split(",") if c.strip()]
    return [c for c in picked if c in known] or known


def _usage_args():
    """Common query params: month, consoles, products (keys), rules (key=rule,…)."""
    svc, store, cfg = _usage()
    month = request.args.get("month") or datetime.date.today().strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("month must be YYYY-MM")
    consoles = [c for c in (request.args.get("consoles") or "").split(",") if c] or None
    keys = [k for k in (request.args.get("products") or "").split(",") if k]
    products = [p for p in cfg["products"] if not keys or p["key"] in keys]
    rules = {}
    for part in (request.args.get("rules") or "").split(","):
        if "=" in part:
            k, r = part.split("=", 1)
            if r in svc.ROLLUPS:
                rules[k] = r
    return svc, store, cfg, month, consoles, products, rules


def _usage_run_sync(month, consoles=None, force=False):
    svc, store, cfg = _usage()
    consoles = consoles or _usage_consoles()
    _usage_sync_state.update(running=True, started=svc._now(), month=month, result=None)
    try:
        result = svc.sync_all(store, consoles, month, cfg["products"], force=force, mgmt_client_for=_build_client_for_console)
        _usage_sync_state["result"] = {"consoles": [{k: v for k, v in c.items()} for c in result["consoles"]]}
        return result
    finally:
        _usage_sync_state.update(running=False, finished=svc._now())


def _usage_daily_job():
    svc, store, cfg = _usage()
    for month in svc.months_to_sync():
        _usage_run_sync(month)


def start_usage_scheduler():
    """Daily background sync (default 14:00 local, after S1 publishes the previous day at ~12:15 UTC) of the current and
    previous month. Disable with [usage] daily_sync = false; move it with [usage] daily_sync_hour."""
    from s1am.api.config import Config
    sect = Config.section("usage")
    if str(sect.get("daily_sync", "true")).lower() in ("0", "false", "no", "off"):
        return None
    from s1am.metering import service as svc
    t = svc.DailySync(_usage_daily_job, hour=int(sect.get("daily_sync_hour", svc.DEFAULT_SYNC_HOUR) or svc.DEFAULT_SYNC_HOUR))
    t.start()
    return t


SUMMARY_DEADLINE = 45          # seconds a summary request waits before answering "still working, retry"
_summary_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="summary")
_summary_jobs = {}             # key -> (future, started): a computation outlives its request so a Retry picks it up
_summary_jobs_lock = threading.Lock()


def _summary_with_deadline(key, fn, what):
    """Run ``fn`` (no request context) in a worker; answer within SUMMARY_DEADLINE either way.
    Returns (payload, None) or (None, (json_body, status))."""
    with _summary_jobs_lock:
        for k, (f, t) in list(_summary_jobs.items()):        # forget results nobody came back for
            if f.done() and time.time() - t > 600:
                _summary_jobs.pop(k, None)
        job = _summary_jobs.get(key)
        if job is None or (job[0].done() and job[0].exception() is not None):
            job = (_summary_pool.submit(fn), time.time())
            _summary_jobs[key] = job
    fut, started = job
    try:
        result = fut.result(timeout=SUMMARY_DEADLINE)
    except concurrent.futures.TimeoutError:
        waited = int(time.time() - started)
        return None, ({"error": f"The {what} is still being computed from the local store ({waited} s so far). "
                                "It keeps running on the server: Retry in a minute to pick up the result.",
                       "pending": True, "retry": True}, 503)
    except Exception as exc:
        with _summary_jobs_lock:
            _summary_jobs.pop(key, None)
        _log.exception("%s failed", what)
        return None, ({"error": f"The {what} could not be built: {exc}", "retry": True}, 500)
    with _summary_jobs_lock:
        _summary_jobs.pop(key, None)
    return result, None


@app.route("/api/usage/summary")
def usage_summary():
    """Account-level billable totals across consoles for a month, plus the console health strip."""
    try:
        svc, store, cfg, month, consoles, products, rules = _usage_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    hide_zero = request.args.get("zero") != "1"
    s, err = _summary_with_deadline(("usage", request.query_string),
                                    lambda: svc.summary(store, month, products, consoles, rules, cfg["bytes_base"], hide_zero),
                                    "usage summary")
    if err:
        return jsonify(err[0]), err[1]
    fields = ("key", "report", "label", "short", "unit", "rollup", "alt_rollups", "breakdown", "note", "source", "group", "subtract")
    return jsonify({**s, "view": "usage", "products": [{k: p[k] for k in fields} for p in products],
                    "all_products": [{k: p[k] for k in fields} for p in cfg["products"]],   # the toggle row needs every product, not just the selected ones
                    **_usage_meta(svc, store, cfg)})


def _usage_meta(svc, store, cfg):
    all_consoles = _usage_consoles()
    return {"health": svc.health(store, all_consoles, cfg["products"]), "consoles": all_consoles, "labels": _load_labels(),
            "last_sync": store.get_meta("last_sync"), "last_sync_month": store.get_meta("last_sync_month"),
            "sync": _usage_sync_state, "bytes_base": cfg["bytes_base"]}


@app.route("/api/usage/prompt")
def usage_prompt():
    """Prompt Security view: the Prompt meters per account joined with the account's Prompt tenant details
    (console URL, tenant name, admins) as last read from its console."""
    try:
        svc, store, cfg, month, consoles, products, rules = _usage_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    hide_zero = request.args.get("zero") != "1"
    s = svc.prompt_summary(store, month, products, consoles, rules, cfg["bytes_base"], hide_zero)
    fields = ("key", "report", "label", "short", "unit", "rollup", "alt_rollups", "breakdown", "note")
    prompt_products = [p for p in cfg["products"] if svc.is_prompt_product(p)]
    shown = [p for p in products if svc.is_prompt_product(p)]
    return jsonify({**s, "view": "prompt", "products": [{k: p[k] for k in fields} for p in shown],
                    "all_products": [{k: p[k] for k in fields} for p in prompt_products],
                    "tenants_checked": store.get_meta("prompt_tenants_checked"), **_usage_meta(svc, store, cfg)})


@app.route("/api/usage/prompt/refresh", methods=["POST"])
def usage_prompt_refresh():
    """Re-read the Prompt tenant details (GET /accounts/{id}, read-only) of every account with Prompt usage in the
    month. {month, consoles?, force?}: without force, rows read in the last 24 h are kept."""
    svc, store, cfg = _usage()
    body = request.get_json() or {}
    month = body.get("month") or datetime.date.today().strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        return jsonify({"error": "month must be YYYY-MM"}), 400
    consoles = [c for c in (body.get("consoles") or []) if c] or None
    from s1am.eap import service as eap_service
    targets = svc.prompt_accounts(store, month, cfg["products"], consoles)
    profiles = eap_service.profiles()
    # Salesforce's own list of Prompt Security accounts joins the ones with usage: most have no Prompt usage yet.
    sf_extra, sf_err = _prompt_salesforce_accounts(consoles, profiles)
    every = sorted(set(targets) | set(sf_extra))
    result = svc.refresh_prompt_tenants(store, every, _build_client_for_console, profiles, force=bool(body.get("force")))
    store.set_meta("prompt_tenants_checked", svc._now())
    sf_result = sf_err or _prompt_salesforce_refresh(svc, store, every)
    if not sf_err:
        sf_result["salesforce_only"] = len(set(sf_extra) - set(targets))
    return jsonify({**result, "accounts": len(every), "salesforce": sf_result})


def _sf_error(exc):
    from s1am.salesforce import client as sf
    _log.warning("[prompt-salesforce] %s", exc)
    return {"error": f"Salesforce: {str(exc)[:200]}", "signin": sf._looks_like_auth_error(exc)}


def _prompt_salesforce_accounts(consoles, profiles):
    """([(console, account_id)] with a Prompt Security line in Salesforce, error | None). Only configured consoles."""
    from s1am.salesforce import client as sf
    from s1am.salesforce import prompt_queries as pq
    try:
        if not sf.is_connected():
            return [], {"error": "Not signed in to Salesforce.", "signin": True}
        known = {c.lower(): c for c in profiles}
        pairs = [(known[c.lower()], a) for c, a in pq.service_accounts() if c.lower() in known]
        return [p for p in pairs if not consoles or p[0] in consoles], None
    except Exception as exc:
        return [], _sf_error(exc)


def _prompt_salesforce_refresh(svc, store, targets):
    """Salesforce tenant + Prompt quantities for the targets (read-only SOQL). Never raises: a failure is returned."""
    try:
        return svc.refresh_prompt_salesforce(store, targets)
    except Exception as exc:
        return _sf_error(exc)


@app.route("/api/usage/accounts/<console>/<account_id>")
def usage_account(console, account_id):
    """The account's monthly cards from the stored account-level rows — no call to the console."""
    try:
        svc, store, cfg, month, _, products, rules = _usage_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    d = svc.account_detail(store, month, products, console, account_id, rules, cfg["bytes_base"])
    if not d["products"]:
        return jsonify({"error": f"No usage for account {account_id} on {console} in {month}"}), 404
    return jsonify(d)


# Site rows read on demand, kept briefly so going from an account to one of its sites and back costs no second read.
_usage_site_cache = {}
USAGE_SITE_TTL = 600


def _usage_site_rows(svc, store, console, month, account_id, fresh=False):
    """(rows, fetched_at) for one account's sites this month, read from the console when not cached."""
    if console not in _usage_consoles():
        raise KeyError(console)
    key = (console, month, str(account_id))
    hit = _usage_site_cache.get(key)
    if hit and not fresh and time.time() - hit[0] < USAGE_SITE_TTL:
        return hit[1], hit[2]
    # every product, not just the visible ones: the cache serves any product filter
    rows = svc.live_site_rows(svc.client_for_profile(console), store, console, month, svc.load_products()["products"], account_id)
    at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    _usage_site_cache[key] = (time.time(), rows, at)
    for k in [k for k, v in _usage_site_cache.items() if time.time() - v[0] >= USAGE_SITE_TTL]:
        _usage_site_cache.pop(k, None)
    return rows, at


@app.route("/api/usage/accounts/<console>/<account_id>/sites")
def usage_account_sites(console, account_id):
    """Per-site usage of one account, read from the console's metering datasource only when the user opens the account."""
    try:
        svc, store, cfg, month, _, products, rules = _usage_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    try:
        rows, at = _usage_site_rows(svc, store, console, month, account_id, fresh=request.args.get("fresh") == "1")
    except KeyError:
        return jsonify({"error": f"Unknown console {console}"}), 404
    except svc.MeteringError as exc:
        return jsonify({"error": str(exc), "kind": exc.kind}), 502
    names = store.names(console)
    return jsonify({"console": console, "account_id": account_id, "month": month, "fetched_at": at,
                    "sites": svc.account_sites(rows, names, products, console, rules, cfg["bytes_base"])})


@app.route("/api/usage/sites/<console>/<site_id>")
def usage_site(console, site_id):
    """One site's cards, from its account's site rows (read on demand, normally already cached by the account view)."""
    try:
        svc, store, cfg, month, _, products, rules = _usage_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    account_id = request.args.get("account") or ""
    if not account_id:
        return jsonify({"error": "account is required"}), 400
    try:
        rows, _ = _usage_site_rows(svc, store, console, month, account_id)
    except KeyError:
        return jsonify({"error": f"Unknown console {console}"}), 404
    except svc.MeteringError as exc:
        return jsonify({"error": str(exc), "kind": exc.kind}), 502
    d = svc.site_detail(store, month, products, console, site_id, rules, cfg["bytes_base"], rows=rows)
    if not d["products"]:
        return jsonify({"error": f"No usage for site {site_id} on {console} in {month}"}), 404
    d["account_id"] = d.get("account_id") or account_id
    return jsonify(d)


@app.route("/api/usage/export")
def usage_export():
    """CSV or XLSX at account or site level. Finalising is only offered when every row is archived (checked here too)."""
    try:
        svc, store, cfg, month, consoles, products, rules = _usage_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    level = request.args.get("level", "account")
    fmt = request.args.get("format", "csv")
    if level not in ("account", "site") or fmt not in ("csv", "xlsx"):
        return jsonify({"error": "level must be account|site and format csv|xlsx"}), 400
    site_rows = None
    if level == "site":
        # The store holds account-level rows; a site-level export reads every site of the chosen consoles now.
        site_rows = []
        for code in consoles or _usage_consoles():
            try:
                site_rows += svc.console_site_rows(svc.client_for_profile(code), store, code, month, products)
            except svc.MeteringError as exc:
                if exc.kind in ("permission", "unsupported", "config"):
                    continue   # a console without metering has no sites to export
                return jsonify({"error": f"{code}: {exc}"}), 502
    rows, used_rules = svc.export_rows(store, month, products, level, consoles, rules, cfg["bytes_base"], request.args.get("zero") != "1", site_rows=site_rows)
    if request.args.get("final") == "1" and any(r["state"] != "final" for r in rows):
        return jsonify({"error": "This month still has live (provisional) days — it cannot be exported as final yet"}), 409
    name = f"s1-usage-{month}-{level}.{fmt}"
    if fmt == "csv":
        return Response(svc.to_csv(rows, products, level, month, used_rules), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={name}"})
    return Response(svc.to_xlsx(rows, products, level, month, used_rules, cfg["bytes_base"]),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@app.route("/api/usage/sync", methods=["POST"])
def usage_sync():
    """Fetch a month from every console (parallel across consoles). Runs in the background; poll /summary for state."""
    body = request.get_json() or {}
    month = body.get("month") or datetime.date.today().strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        return jsonify({"error": "month must be YYYY-MM"}), 400
    consoles = [c for c in (body.get("consoles") or []) if c in _usage_consoles()] or None
    if _usage_sync_state["running"]:
        return jsonify({"error": "A sync is already running", "sync": _usage_sync_state}), 409
    if body.get("wait"):
        return jsonify(_usage_run_sync(month, consoles, force=bool(body.get("force"))))
    threading.Thread(target=_usage_run_sync, args=(month, consoles, bool(body.get("force"))), daemon=True).start()
    return jsonify({"started": True, "month": month})


@app.route("/api/usage/sync-status")
def usage_sync_status():
    return jsonify(_usage_sync_state)


# ── Platform churn (LWT-2192) ──────────────────────────────────────────────
_churn_store = None
_churn_lock = threading.Lock()
_churn_sync_state = {"running": False, "started": None, "finished": None, "result": None}


def _churn():
    """(service, store, indicator config) — the store is opened once per process."""
    global _churn_store
    from s1am.churn import service as svc
    with _churn_lock:
        if _churn_store is None:
            from s1am.api.config import Config
            db = os.environ.get("S1AM_CHURN_DB_PATH") or Config.section("churn").get("db_path") or None
            _churn_store = svc.Store(db)
    return svc, _churn_store, svc.load_indicators()


def _churn_consoles():
    """Consoles to scan: every profile with a base URL unless S1AM_CHURN_CONSOLES / [churn] consoles narrows it."""
    from s1am.api.config import Config
    from s1am.eap import service as eap_service
    known = sorted(eap_service.profiles())
    wanted = os.environ.get("S1AM_CHURN_CONSOLES") or Config.section("churn").get("consoles") or ""
    picked = [c.strip() for c in wanted.split(",") if c.strip()]
    return [c for c in picked if c in known] or known


def _churn_args():
    svc, store, cfg = _churn()
    months = int(request.args.get("months") or 12)
    start_d, end_d = svc.default_range(max(1, min(months, 120)))
    start = request.args.get("start") or start_d
    end = request.args.get("end") or end_d
    for v in (start, end):
        if not re.fullmatch(r"\d{4}-\d{2}", v):
            raise ValueError("start/end must be YYYY-MM")
    if start > end:
        raise ValueError("start must not be after end")
    gran = request.args.get("granularity") or "month"
    if gran not in svc.GRANULARITIES:
        raise ValueError("granularity must be month, quarter or year")
    consoles = [c for c in (request.args.get("consoles") or "").split(",") if c] or None
    indicators = [k for k in (request.args.get("indicators") or "").split(",") if k] or None
    dest_kind = [k for k in (request.args.get("destination") or "").split(",") if k] or None
    return svc, store, cfg, start, end, gran, consoles, indicators, dest_kind


def _churn_run_sync(consoles=None):
    svc, store, cfg = _churn()
    consoles = consoles or _churn_consoles()
    _churn_sync_state.update(running=True, started=svc._now(), result=None)
    try:
        from s1am.api.config import Config
        backfill = int(Config.section("churn").get("backfill_days", 365) or 365)
        result = svc.sync_all(store, consoles, cfg, backfill_days=backfill)
        try:  # Salesforce names are optional: only when a session is cached, and never fatal
            from s1am.salesforce import client as sf_client
            from s1am.salesforce import eap_queries
            if sf_client.is_connected():
                result["salesforce_names"] = svc.enrich_salesforce(store, eap_queries.accounts_by_id)
        except Exception as exc:
            result["salesforce_error"] = str(exc)[:200]
        _churn_sync_state["result"] = result
        return result
    finally:
        _churn_sync_state.update(running=False, finished=svc._now())


def start_churn_scheduler():
    """Daily incremental pull (default 05:00 local) so the activity log is captured before the console ages it out."""
    from s1am.api.config import Config
    sect = Config.section("churn")
    if str(sect.get("daily_sync", "true")).lower() in ("0", "false", "no", "off"):
        return None
    from s1am.metering.service import DailySync
    t = DailySync(lambda: _churn_run_sync(), hour=int(sect.get("daily_sync_hour", 5) or 5), name="churn-daily-sync")
    t.start()
    return t


@app.route("/api/churn/summary")
def churn_summary():
    """Trend per period, per-account rows, destinations and console health for a month range."""
    try:
        svc, store, cfg, start, end, gran, consoles, indicators, dest_kind = _churn_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    all_consoles = _churn_consoles()
    s, err = _summary_with_deadline(("churn", request.query_string),
                                    lambda: svc.summary(store, start, end, gran, consoles, indicators, dest_kind, cfg),
                                    "churn summary")
    if err:
        return jsonify(err[0]), err[1]
    return jsonify({**s, "health": svc.health(store, all_consoles), "consoles": all_consoles, "labels": _load_labels(),
                    "all_indicators": [{k: i[k] for k in ("type", "key", "label", "short", "kind", "enabled", "note")} for i in cfg["indicators"]],
                    "last_sync": store.get_meta("last_sync"), "sync": _churn_sync_state})


@app.route("/api/churn/accounts/<console>/<account_id>")
def churn_account(console, account_id):
    try:
        svc, store, cfg, start, end, gran, _, _, _ = _churn_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    d = svc.account_detail(store, console, account_id, start, end, gran, cfg)
    if not d["events"]:
        return jsonify({"error": f"No churn events for account {account_id} on {console} between {start} and {end}"}), 404
    return jsonify(d)


@app.route("/api/churn/devices")
def churn_devices():
    """Most recent record per device for the range and filters (the ticket's deduplicated device list), newest first."""
    try:
        svc, store, cfg, start, end, gran, consoles, indicators, dest_kind = _churn_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    rows = svc.device_rows(store, start, end, consoles, indicators, dest_kind, cfg)
    q = (request.args.get("q") or "").strip().lower()
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in ("account_name", "computer_name", "username", "destination_host", "destination_label", "site_name", "sf_account", "salesforce_id", "console")).lower()]
    limit = max(1, min(int(request.args.get("limit") or 500), 5000))
    return jsonify({"total": len(rows), "rows": rows[:limit]})


@app.route("/api/churn/destinations/<host>", methods=["PATCH"])
def churn_destination(host):
    """Edit one destination console: label / kind make it override its competitor group, `vendor` moves it to another
    group, `reset: true` drops its override so it follows the group again. Labels only, no S1 call."""
    svc, store, cfg = _churn()
    body = request.get_json() or {}
    try:
        if body.get("reset"):
            d = store.reset_destination(host)
        else:
            d = store.set_destination(host, label=body.get("label"), kind=body.get("kind"), note=body.get("note"), vendor=body.get("vendor"), cfg=cfg)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not d:
        return jsonify({"error": f"Unknown destination {host}"}), 404
    return jsonify(d)


@app.route("/api/churn/competitors/<key>", methods=["PATCH"])
def churn_competitor(key):
    """Rename a competitor (a group of destination consoles) or change its kind; its consoles follow unless edited by hand."""
    svc, store, _ = _churn()
    body = request.get_json() or {}
    try:
        g = store.set_group(key, label=body.get("label"), kind=body.get("kind"), note=body.get("note"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not g:
        return jsonify({"error": f"Unknown competitor {key}"}), 404
    return jsonify(g)


@app.route("/api/churn/export")
def churn_export():
    """CSV (devices, accounts or trend) or one XLSX workbook with all four sheets."""
    try:
        svc, store, cfg, start, end, gran, consoles, indicators, dest_kind = _churn_args()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    fmt = request.args.get("format", "csv")
    view = request.args.get("view", "devices")
    if fmt not in ("csv", "xlsx") or view not in ("devices", "accounts", "trend"):
        return jsonify({"error": "format must be csv|xlsx and view devices|accounts|trend"}), 400
    s = svc.summary(store, start, end, gran, consoles, indicators, dest_kind, cfg)
    devices = svc.device_rows(store, start, end, consoles, indicators, dest_kind, cfg)
    name = f"s1-churn-{start}-{end}-{view if fmt == 'csv' else 'all'}.{fmt}"
    if fmt == "xlsx":
        return Response(svc.to_xlsx(s, devices), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={name}"})
    keys = [i["key"] for i in s["indicators"]]
    note = f"SentinelOne platform churn {start}..{end} per {gran} — devices counted once per period; device view keeps the latest record per device"
    if view == "devices":
        text = svc.to_csv(devices, svc.DEVICE_COLUMNS, note)
    elif view == "trend":
        text = svc.to_csv(svc.flatten_trend(s["trend"], keys), svc.trend_columns(keys), note)
    else:
        cols = [("Console", "console"), ("Account ID", "account_id"), ("Account", "account"), ("Salesforce ID", "salesforce_id"), ("Salesforce account", "sf_account"),
                ("Devices", "devices"), ("Events", "events"), *[(k, k) for k in keys], ("Destinations", "destinations_text"), ("First event", "first_event"), ("Last event", "last_event")]
        rows = [{**a, **a["by_indicator"], "destinations_text": "; ".join(f"{d['label']} ({d['devices']})" for d in a["destinations"])} for a in s["accounts"]]
        text = svc.to_csv(rows, cols, note)
    return Response(text, mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={name}"})


@app.route("/api/churn/report")
def churn_report():
    """The executive report as a download: .pptx, .xlsx, or a .zip of both. Uses the page's filters plus preset and format.
    Reads churn.db read-only; never contacts SentinelOne."""
    from urllib.parse import quote
    from s1am.churn import report as rp
    try:
        svc, store, cfg, start, end, gran, consoles, indicators, dest_kind = _churn_args()
        preset = request.args.get("preset") or "share"
        formats = [f for f in rp.csv_list(request.args.get("format") or "pptx,xlsx")]
        if not formats or any(f not in rp.FORMATS for f in formats):
            raise rp.ReportError("Choose at least one format: pptx, xlsx.")
        data = rp.build(store.path, start, end, gran, consoles or [], dest_kind or [], indicators or [], preset, cfg=cfg)
    except rp.ReportError as exc:
        return jsonify({"error": str(exc), "empty": exc.empty}), (404 if exc.empty else 400)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    files, errors = rp.generate(data, formats)
    _log.info("churn report %s..%s preset=%s formats=%s ok=%s errors=%s", start, end, preset, ",".join(formats), ",".join(files), ",".join(errors) or "-")
    if not files:
        return jsonify({"error": " ".join(errors.values()) or "Nothing was generated."}), 500
    headers = {"X-Report-Warnings": quote(" ".join(errors.values())) if errors else ""}
    if len(files) == 1:
        name, blob = next(iter(files.values()))
        mime = ("application/vnd.openxmlformats-officedocument.presentationml.presentation" if name.endswith(".pptx")
                else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        headers["Content-Disposition"] = f'attachment; filename="{name}"'
        return Response(blob, mimetype=mime, headers=headers)
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, blob in files.values():
            z.writestr(name, blob)
    headers["Content-Disposition"] = f'attachment; filename="{rp.file_stem(data)}.zip"'
    return Response(buf.getvalue(), mimetype="application/zip", headers=headers)


@app.route("/api/churn/sync", methods=["POST"])
def churn_sync():
    """Incremental pull from every console (parallel). Runs in the background unless wait=true."""
    body = request.get_json() or {}
    consoles = [c for c in (body.get("consoles") or []) if c in _churn_consoles()] or None
    if _churn_sync_state["running"]:
        return jsonify({"error": f"A sync started at {_churn_sync_state.get('started') or '?'} is still running (the web server pulls every console when it starts); the page updates when it finishes",
                        "sync": _churn_sync_state}), 409
    if body.get("wait"):
        return jsonify(_churn_run_sync(consoles))
    threading.Thread(target=_churn_run_sync, args=(consoles,), daemon=True).start()
    return jsonify({"started": True})


@app.route("/api/churn/sync-status")
def churn_sync_status():
    return jsonify(_churn_sync_state)
