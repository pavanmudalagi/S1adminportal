"""Account Settings Filter: every account across one, several or all consoles that matches filters on
account settings, SKUs and add-ons. Read-only: only GET /accounts is called.

Where the data is (verified on all 13 consoles + Staging, 2026-12-09):
  * All five settings come back on every account in GET /accounts, in licenses.settings[] as
    {groupName, setting, settingGroupDisplayName, displayName}. No per-account call is needed. Accounts can lack a
    group (dv_retention comes with Endpoint Security - Complete only), which the filter calls "Not set".
  * SKUs are licenses.bundles[].name, add-ons licenses.modules[].name.
  * GET /accounts takes sku=a,b and module=a,b, both meaning "has ANY of" (Staging: complete,control → the union).
    They only narrow the download; ALL / ANY / NOT are then applied here exactly, so the result is right even if
    a console filters differently. Settings have no server-side filter.
"""
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .. import licenses
from ..api.exceptions import SentinelOneError

PAGE = 1000
MAX_WORKERS = 4                 # consoles fetched at the same time
NOT_SET = "__not_set__"         # a setting filter value: the account has no value for this group

# The settings this page filters on, in column order: (groupName, label, values known before any data is seen).
# Values seen on a console are added to the choices too, so a new value works without a code change.
SETTINGS = [
    ("remote_shell_availability", "Remote Shell", ["Enabled", "Disabled"]),
    ("marketplace_access_status", "Marketplace Access", ["Available"]),
    ("account_level_ranger", "Network Discovery Consolidation Level", ["Account", "Site"]),
    ("dv_retention", "Deep Visibility Data Retention", list(licenses.DV_RETENTION_OPTIONS)),
    ("malicious_data_retention", "Malicious Data Retention", ["365 Days"]),
]
SETTING_GROUPS = [g for g, _, _ in SETTINGS]
MODES = ("any", "all")
ACCOUNT_TYPES = ("Trial", "Paid")
STATES = ("active", "expired")    # GET /accounts returns these two; deleted accounts are not returned

# The console shows settings in a different order per account; the Accounts table always uses this one.
_SETTING_ORDER = ["Deep Visibility Data Retention", "Malicious Data Retention", "Network Discovery Consolidation Level",
                  "Marketplace Access", "Remote Shell"]


def account_row(a):
    """One account as the Accounts table needs it: SKUs with quantities, total surfaces (-1 = unlimited), module names,
    settings as ordered label/value pairs, and expiration None when the account never expires."""
    lic = a.get("licenses") or {}
    skus, total, unlimited = [], 0, False
    for b in lic.get("bundles") or []:
        n = b.get("totalSurfaces")
        if n is None:
            n = sum(int(sf.get("count") or 0) for sf in b.get("surfaces") or [])
        if n is not None and n < 0:
            unlimited = True
            n = None
        else:
            total += n or 0
        skus.append({"name": b.get("displayName") or b.get("name") or "", "qty": n})
    settings = [{"label": st.get("settingGroupDisplayName") or st.get("settingGroup") or "", "value": st.get("displayName") or st.get("setting") or ""}
                for st in lic.get("settings") or []]
    settings.sort(key=lambda st: (_SETTING_ORDER.index(st["label"]) if st["label"] in _SETTING_ORDER else len(_SETTING_ORDER), st["label"]))
    return {
        "id": a.get("id"), "name": a.get("name") or "", "state": a.get("state") or "", "accountType": a.get("accountType") or "",
        "usageType": a.get("usageType") or "", "billingMode": a.get("billingMode") or "", "activeAgents": a.get("activeAgents") or 0,
        "numberOfSites": a.get("numberOfSites"), "createdAt": a.get("createdAt"),
        "expiration": None if a.get("unlimitedExpiration") else a.get("expiration"),
        "salesforceId": a.get("salesforceId") or "", "externalId": a.get("externalId") or "",
        "skus": skus, "totalSurfaces": -1 if unlimited else total,
        "modules": [m.get("displayName") or m.get("name") or "" for m in lic.get("modules") or []],
        "settings": settings,
    }


def filter_row(a, console):
    """An account as the filter needs it: internal SKU and add-on names for matching, display names for showing,
    and each setting by groupName (None when the account has no value)."""
    lic = a.get("licenses") or {}
    bundles = [b for b in lic.get("bundles") or [] if b.get("name")]
    modules = [m for m in lic.get("modules") or [] if m.get("name")]
    by_group = {}
    for st in lic.get("settings") or []:
        g = st.get("groupName") or st.get("settingGroup")
        if g:
            by_group[g] = st.get("setting") or st.get("displayName")
    return {
        "console": console, "id": a.get("id"), "name": a.get("name") or "",
        "usageType": a.get("usageType") or "", "accountType": a.get("accountType") or "", "state": a.get("state") or "",
        "skuKeys": [b["name"].lower() for b in bundles],
        "skus": [b.get("displayName") or b["name"] for b in bundles],
        "addonKeys": [m["name"].lower() for m in modules],
        "addons": [m.get("displayName") or m["name"] for m in modules],
        "settings": {g: by_group.get(g) for g in SETTING_GROUPS},
    }


# ── Filters ─────────────────────────────────────────────────────────────────

def _csv(value):
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    return [str(x).strip() for x in items if str(x).strip()]


def _resolve(value, catalog):
    """Internal name for a catalog name or display name; anything else is used as given (lowercase)."""
    key = value.strip().lower()
    for item in catalog:
        if key == item["name"] or key == item["displayName"].lower():
            return item["name"]
    return key


def sku_catalog():
    return licenses.SKUS + licenses.PROMPT_BUNDLES + licenses.FILTER_ONLY_SKUS


def addon_catalog():
    return licenses.ADDONS + licenses.FILTER_ONLY_ADDONS


def normalize_filters(raw):
    """Check and normalise a filter dict. Returns (filters, errors).

    raw = {"settings": {groupName: [values] | "a,b"}, "skus": [...], "skus_mode": "any"|"all",
           "addons": [...], "addons_mode": "any"|"all", "without_addons": [...], "states": ["active"|"expired"],
           "account_types": ["Trial"|"Paid"]}
    A setting value may be "Not set" (or NOT_SET) for accounts without that setting.
    """
    raw = raw or {}
    errors = []
    settings = {}
    for group, values in (raw.get("settings") or {}).items():
        if group not in SETTING_GROUPS:
            errors.append(f"Unknown setting: {group}")
            continue
        vals = [NOT_SET if v.lower() in ("not set", NOT_SET) else v for v in _csv(values)]
        if vals:
            settings[group] = vals
    out = {"settings": settings,
           "skus": [_resolve(v, sku_catalog()) for v in _csv(raw.get("skus"))],
           "addons": [_resolve(v, addon_catalog()) for v in _csv(raw.get("addons"))],
           "without_addons": [_resolve(v, addon_catalog()) for v in _csv(raw.get("without_addons"))]}
    out["states"] = []
    for v in _csv(raw.get("states")):
        v = v.strip().lower()
        v = {"inactive": "expired"}.get(v, v)
        if v not in STATES:
            errors.append(f"Unknown state: {v} (use active or expired)")
        elif v not in out["states"]:
            out["states"].append(v)
    out["account_types"] = []
    for v in _csv(raw.get("account_types")):
        t = next((x for x in ACCOUNT_TYPES if x.lower() == v.strip().lower()), None)
        if t is None:
            errors.append(f"Unknown account type: {v.strip()} (use Trial or Paid)")
        elif t not in out["account_types"]:
            out["account_types"].append(t)
    for key in ("skus_mode", "addons_mode"):
        mode = (raw.get(key) or "any").strip().lower()
        if mode not in MODES:
            errors.append(f"{key} must be any or all")
        out[key] = mode
    clash = set(out["addons"]) & set(out["without_addons"])
    if clash:
        errors.append("An add-on cannot be both required and excluded: " + ", ".join(sorted(clash)))
    return out, errors


def matches(row, f):
    """True when the row passes every filter (filters combine with AND)."""
    if f.get("states") and (row.get("state") or "").lower() not in f["states"]:
        return False
    if f.get("account_types") and (row.get("accountType") or "").lower() not in {t.lower() for t in f["account_types"]}:
        return False
    for group, allowed in f["settings"].items():
        value = row["settings"].get(group)
        if value is None:
            if NOT_SET not in allowed:
                return False
        elif value.lower() not in {a.lower() for a in allowed if a != NOT_SET}:
            return False
    for keys, wanted, mode in ((row["skuKeys"], f["skus"], f["skus_mode"]), (row["addonKeys"], f["addons"], f["addons_mode"])):
        if wanted:
            have = set(keys)
            if mode == "all" and not set(wanted) <= have:
                return False
            if mode == "any" and not have & set(wanted):
                return False
    if f["without_addons"] and set(row["addonKeys"]) & set(f["without_addons"]):
        return False
    return True


def server_params(f):
    """Query params for GET /accounts: the largest page, plus sku / module ("has any of") to narrow the download."""
    params = {"limit": PAGE}
    if f["skus"]:
        params["sku"] = ",".join(f["skus"])
    if f["addons"]:
        params["module"] = ",".join(f["addons"])
    return params


# ── Fetching ────────────────────────────────────────────────────────────────

def fetch_accounts(client, params):
    """Every account matching params, following the cursor. A 400 drops the sku/module narrowing first (the filter
    is applied here anyway), then retries with a smaller page, as the Accounts table does."""
    tries = [dict(params)]
    if "sku" in params or "module" in params:
        tries.append({k: v for k, v in params.items() if k not in ("sku", "module")})
    tries.append({**tries[-1], "limit": 100})
    for i, p in enumerate(tries):
        try:
            pages = client.paginate("accounts", p)
            return [a for pg in pages for a in ((pg or {}).get("data") or [])], p
        except SentinelOneError as exc:
            if getattr(exc, "status_code", None) != 400 or i == len(tries) - 1:
                raise


CACHE_TTL = 120   # seconds the web page reuses a console's download for the same sku/module narrowing


def filter_console(client, console, f, cache=None):
    """One console: {console, count, fetched, rows, seconds, cached, error}. Never raises.

    cache (a dict, optional) keeps each console's converted rows per sku/module narrowing for CACHE_TTL seconds, so
    changing only the setting filters, or ALL/ANY/NOT, re-filters without downloading again."""
    t0 = time.monotonic()
    try:
        params = server_params(f)
        key = (console, tuple(sorted(params.items())))
        hit = cache.get(key) if cache is not None else None
        if hit and time.time() - hit[0] < CACHE_TTL:
            all_rows, cached = hit[1], True
        else:
            accounts, _ = fetch_accounts(client, params)
            all_rows, cached = [filter_row(a, console) for a in accounts], False
            if cache is not None:
                cache[key] = (time.time(), all_rows)
        rows = [r for r in all_rows if matches(r, f)]
        return {"console": console, "count": len(rows), "fetched": len(all_rows), "rows": rows,
                "seconds": round(time.monotonic() - t0, 1), "cached": cached, "error": None}
    except Exception as exc:   # one console failing must not stop the others
        return {"console": console, "count": 0, "fetched": 0, "rows": [], "seconds": round(time.monotonic() - t0, 1),
                "cached": False, "error": _short_error(exc)}


def _short_error(exc):
    status = getattr(exc, "status_code", None)
    text = str(exc).split(" for ")[0] if status else str(exc)   # "HTTP 401 for GET https://…" → "HTTP 401"
    return text[:300] or exc.__class__.__name__


def order_consoles(names):
    """Keep the given order, with Staging last."""
    return sorted(names, key=lambda n: (str(n).lower() == "staging",))


def run(consoles, filters, client_for, workers=MAX_WORKERS, on_result=None, cache=None):
    """Filter accounts on every console, at most `workers` at a time. client_for(console) → client (may raise; that
    console then reports the error). on_result(result) is called as each console finishes. Returns the full result."""
    consoles = order_consoles(consoles)

    def one(console):
        try:
            client = client_for(console)
        except Exception as exc:
            return {"console": console, "count": 0, "fetched": 0, "rows": [], "seconds": 0, "cached": False,
                    "error": _short_error(exc)}
        return filter_console(client, console, filters, cache=cache)

    done = {}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(consoles) or 1))) as pool:
        futures = {pool.submit(one, c): c for c in consoles}
        for fut in as_completed(futures):
            res = fut.result()
            done[res["console"]] = res
            if on_result:
                on_result(res)
    results = [done[c] for c in consoles]
    return {
        "filters": filters,
        "consoles": [{k: r[k] for k in ("console", "count", "fetched", "seconds", "cached", "error")} for r in results],
        "total": sum(r["count"] for r in results),
        "rows": [row for r in results for row in r["rows"]],
    }


def options(observed_rows=()):
    """Choices for the filter form: the catalog, plus any SKU, add-on or setting value seen in observed_rows."""
    skus = {s["name"]: s["displayName"] for s in sku_catalog()}
    addons = {a["name"]: a["displayName"] for a in addon_catalog()}
    values = {g: list(known) for g, _, known in SETTINGS}
    for r in observed_rows:
        for k, d in zip(r.get("skuKeys") or [], r.get("skus") or []):
            skus.setdefault(k, d)
        for k, d in zip(r.get("addonKeys") or [], r.get("addons") or []):
            addons.setdefault(k, d)
        for g, v in (r.get("settings") or {}).items():
            if v and g in values and v not in values[g]:
                values[g].append(v)
    return {
        "skus": [{"name": k, "displayName": v} for k, v in skus.items()],
        "addons": [{"name": k, "displayName": v} for k, v in addons.items()],
        "settings": [{"group": g, "label": label, "values": values[g], "multi": g == "dv_retention"} for g, label, _ in SETTINGS],
        "states": [{"value": "active", "label": "Active"}, {"value": "expired", "label": "Expired (inactive)"}],
        "accountTypes": [{"value": t, "label": t} for t in ACCOUNT_TYPES],
        "notSet": NOT_SET,
    }


# ── Excel export ────────────────────────────────────────────────────────────

def to_xlsx(columns, rows, summary=None, cli_line=""):
    """An .xlsx (bytes) of the shown rows: sheet "Accounts" (the table as shown) and sheet "Consoles" (per-console
    counts and errors, plus the equivalent CLI command). Every cell is written as text or a number, never a formula,
    so an account name starting with "=" stays a name."""
    import io
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    hdr_fill, hdr_font = PatternFill("solid", fgColor="1e2538"), Font(bold=True, color="e2e8f0")

    def sheet(ws, header, body):
        for c, label in enumerate(header, 1):
            cell = ws.cell(row=1, column=c, value=str(label))
            cell.font, cell.fill, cell.alignment = hdr_font, hdr_fill, Alignment(horizontal="left")
        for r, values in enumerate(body, 2):
            for c, v in enumerate(values, 1):
                cell = ws.cell(row=r, column=c)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    cell.value = v
                else:
                    cell.value = "" if v is None else str(v)
                    cell.data_type = "s"     # text, even when it looks like a formula
        ws.freeze_panes = "A2"
        if body:
            ws.auto_filter.ref = ws.dimensions
        for col in ws.columns:
            width = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(width + 4, 60)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Accounts"
    sheet(ws, columns, rows)
    cs = wb.create_sheet("Consoles")
    sheet(cs, ["Console", "Matching accounts", "Accounts read", "Seconds", "Error"],
          [[s.get("console"), s.get("count"), s.get("fetched"), s.get("seconds"), s.get("error") or ("still running" if s.get("pending") else "")]
           for s in summary or []])
    if cli_line:
        r = cs.max_row + 2
        cs.cell(row=r, column=1, value="Same search on the CLI").font = Font(bold=True)
        cell = cs.cell(row=r + 1, column=1, value=str(cli_line))
        cell.data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
