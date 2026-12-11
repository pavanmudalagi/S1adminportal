"""Orchestration for the EAP tracker, shared by the Flask endpoints and the CLI: settings,
sync from the Forms workbook, Salesforce enrichment, console checks, Customer List seed.

Settings — an environment variable S1AM_EAP_<KEY> wins over the [eap] section of
~/.config/s1am/config, which wins over the default:

  form_path      path to the Forms workbook. Default: the Forms export with the highest
                 response count in downloads_dir ("N-able Endpoint SecuritySentinelOne Early
                 Access(1-53).xlsx" beats "(1-43)"), else the copy synced to OneDrive
  downloads_dir  where Forms exports land, default ~/Downloads
  db_path        SQLite file, default ~/.config/s1am/eap.db
  default_count  seat count for Prompt bundles, default -1 (unlimited)
  actioned_by    recorded on writes; default is the signed-in Salesforce user
  dry_run        "true" (default) — the enable path only shows the PUT body
  email_cc       always-copied addresses on the customer email, comma separated (default Joe Kern)
  email_cc_roles Salesforce Account Team roles copied by default, comma separated
                 (default: Technical Account Owner, Customer Success, Growth Strategist, the AEs, Channel Manager)
  sender_name    signature name on the customer email; default the signed-in Salesforce user's display name
  sender_email   signature email (no default; the Salesforce username is a login alias, not a mailbox)
"""
import datetime
import json
import re
import os
from pathlib import Path

from .. import account_fields
from ..api.config import Config
from . import email as email_mod
from . import enrich as enrich_mod
from . import forms, s1check
from .store import BACKUP_TABLES, DEFAULT_DB, Store

DEFAULTS = {
    "form_path": "",
    "db_path": str(DEFAULT_DB),
    "backups_dir": str(DEFAULT_DB.parent / "backups"),
    "downloads_dir": "~/Downloads",
    "default_count": "-1",
    "actioned_by": "",
    "dry_run": "true",
    "email_cc": ", ".join(email_mod.FIXED_CC),
    "email_cc_roles": ", ".join(email_mod.DEFAULT_CC_ROLES),
    "sender_name": "",
    "sender_email": "",
}
SYNCED_COPY = (Path.home() / "Library" / "CloudStorage" / "OneDrive-N-Able,Inc"
               / "N-able Endpoint Security_SentinelOne _Early Access.xlsx")
# Forms names its export "<form title>(1-<last response number>).xlsx"; the browser may add
# " (2)" when the same export is downloaded twice. Excel's "~$" lock files are skipped.
DOWNLOAD_PREFIX = "N-able Endpoint SecuritySentinelOne Early Access"
DOWNLOAD_RE = re.compile(r"^" + re.escape(DOWNLOAD_PREFIX) + r"\s*(?:\((\d+)-(\d+)\))?(?:\s*\(\d+\))?\.xlsx$", re.I)


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def setting(key):
    value = os.getenv("S1AM_EAP_" + key.upper())
    if value is None:
        value = Config.section("eap").get(key)
    if value is None:
        value = DEFAULTS.get(key, "")
    return value.strip() if isinstance(value, str) else value


def download_number(path):
    """The last response number in a Forms export name ("…(1-53).xlsx" → 53), 0 when unnumbered,
    None when the file is not a Forms export of this form."""
    name = Path(path).name
    if name.startswith("~$"):
        return None
    m = DOWNLOAD_RE.match(name)
    if not m:
        return None
    return int(m.group(2)) if m.group(2) else 0


def downloads_dir():
    return Path(os.path.expanduser(setting("downloads_dir") or "~/Downloads"))


def download_candidates():
    """Forms exports in downloads_dir, newest first: highest response number, then latest mtime."""
    folder = downloads_dir()
    if not folder.is_dir():
        return []
    found = []
    for p in folder.iterdir():
        n = download_number(p)
        if n is not None and p.is_file():
            found.append((n, p.stat().st_mtime, p))
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [p for _, _, p in found]


def form_path():
    """The workbook to read, or None if nothing is configured and nothing was found.

    Order: [eap] form_path, else the Forms export with the highest response number in
    downloads_dir, else the copy synced to OneDrive."""
    configured = setting("form_path")
    if configured:
        return Path(os.path.expanduser(configured))
    found = download_candidates()
    if found:
        return found[0]
    return SYNCED_COPY if SYNCED_COPY.exists() else None


def open_store():
    return Store(os.path.expanduser(setting("db_path")))


def actor():
    """Who is acting: [eap] actioned_by, else the cached Salesforce identity, else the OS user."""
    who = setting("actioned_by")
    if who:
        return who
    try:
        from ..salesforce import auth as sf_auth
        token = sf_auth.load_token() or {}
        if token.get("id"):
            return "sf:" + sf_auth._identity_from(token["id"])
    except Exception:
        pass
    return os.getenv("USER") or "unknown"


def profiles():
    """{profile code: base URL} for every console profile (sections with s1_base_url)."""
    out = {}
    for code in Config.list_profiles() or []:
        base = Config.section(code).get("s1_base_url")
        if base:
            out[code] = base
    return out


def host_codes():
    return s1check.host_codes(profiles())


def _restatus(st, rid):
    status, reason = enrich_mod.derive_status(st.get(rid))
    st.update(rid, {"status": status, "status_reason": reason})


BLOCKED = "blocked"


def set_blocked(st, rid, blocked, reason="", who=None):
    """Mark a request Blocked — something outside the tracker has to happen before provisioning
    can go on — or clear it. Blocked is a user-set status, so sync, Salesforce matching and the
    console check leave it and its reason alone. Clearing drops that protection and recomputes
    the automatic status. Returns the row."""
    row = st.get(rid)
    if row is None:
        raise KeyError(f"No request {rid}")
    who = who or actor()
    if blocked:
        reason = " ".join((reason or "").split())
        if not reason:
            raise ValueError("Say what has to happen before this request can go on")
        st.update(rid, {"status": BLOCKED, "status_reason": reason}, source="user")
        st.update(rid, {"blocked_at": _now(), "blocked_by": who})
        st.add_history(rid, "block", f"Blocked by {who}: {reason}")
    else:
        if row.get("status") != BLOCKED:
            raise ValueError("Request is not blocked")
        edited = [f for f in (row.get("edited_fields") or []) if f not in ("status", "status_reason")]
        st.update(rid, {"edited_fields": edited, "blocked_at": None, "blocked_by": None})
        _restatus(st, rid)
        st.add_history(rid, "block", f"Unblocked by {who} — was: {row.get('status_reason') or ''}")
    return st.get(rid)


# ── sync ────────────────────────────────────────────────────────────────────

def sync(st, path=None):
    """Read the workbook and upsert every response. Idempotent; never touches user edits."""
    path = Path(path) if path else form_path()
    if not path or not path.exists():
        raise FileNotFoundError("Forms workbook not found — set [eap] form_path in ~/.config/s1am/config")
    result = {"path": str(path), "new": [], "updated": [], "unchanged": 0, "rows": 0}
    for rec in forms.read_workbook(path):
        products = forms.normalize_products(rec.get("products_raw"))
        admin = forms.parse_super_admin(rec.get("super_admin_raw"), rec.get("contact_name"), rec.get("contact_email"))
        details = forms.parse_details(rec.get("details_raw"))
        rec.update(
            products=products, wants_prompt=int("Prompt Security" in products),
            super_admin_name=admin["name"], super_admin_email=admin["email"], super_admin_source=admin["source"],
            super_admin_needs_review=int(admin["needs_review"]), super_admin_note=admin["note"],
            details=details, no_s1_claimed=int(details["no_s1_claimed"]),
        )
        outcome = st.upsert_form_row(rec)
        # Defaults for the provisioning fields; skipped automatically once the user edits them.
        defaults = {"prompt_tenant_name": forms.suggest_tenant_name(rec.get("company"))}
        if admin["email"]:
            defaults["first_users"] = [{"name": admin["name"] or "", "email": admin["email"]}] + [
                {"name": a["promptUserName"], "email": a["promptUserEmail"]}
                for a in account_fields.PROMPT_STANDARD_ADMINS if a["promptUserEmail"].lower() != admin["email"].lower()]
        st.update(rec["id"], defaults)
        _restatus(st, rec["id"])
        result["rows"] += 1
        if outcome == "unchanged":
            result["unchanged"] += 1
        else:
            result[outcome].append(rec["id"])
            st.add_history(rec["id"], "sync", "Imported from the Forms workbook" if outcome == "new"
                           else "Form response changed in the workbook")
    # A form response may describe a customer that was already added by hand. Identical pairs are merged
    # here (the manual row's workflow moves onto the form row); differing pairs are left for the user.
    result["merged"], result["duplicates"] = [], []
    for d in pending_duplicates(st):
        if d["identical"]:
            merge_manual_into_form(st, d["manual_id"], d["form_id"], keep="form", who="sync")
            result["merged"].append({"manual_id": d["manual_id"], "form_id": d["form_id"], "company": d["company"]})
        else:
            result["duplicates"].append(d)
    # Any two rows sharing a contact email or Salesforce account (form vs form too) — flagged, never merged.
    result["possible_duplicates"] = possible_duplicates(st)
    result["enabled_filled"] = sorted(backfill_enabled(st))
    st.set_meta("last_sync", _now())
    st.set_meta("form_path", str(path))
    # Remembered so the UI can say "N new in the last sync" after a reload too.
    st.set_meta("last_sync_result", json.dumps({"at": _now(), "new": result["new"], "updated": result["updated"],
                                                "unchanged": result["unchanged"], "rows": result["rows"],
                                                "merged": result["merged"], "duplicates": len(result["duplicates"]),
                                                "possible_duplicates": len({tuple(g["ids"]) for g in result["possible_duplicates"]})}))
    return result


PRODUCT_CHOICES = ["Prompt Security", "Identity Security", "Hyperautomation", "Wayfinder MDR Essentials"]


def create_manual(st, data, who=None):
    """Add a request that did not come through the Forms workbook (email, call, partner ask).

    Same shape as a synced row so enrichment, console check, provisioning and export treat it alike;
    the id is allocated above MANUAL_ID_BASE and origin="manual" so a later sync never touches it."""
    company = (data.get("company") or "").strip()
    if not company:
        raise ValueError("Company is required")
    email = (data.get("contact_email") or "").strip()
    if email and not forms.EMAIL_RE.fullmatch(email):
        raise ValueError("Contact email does not look like an email address")
    admin_email = (data.get("super_admin_email") or "").strip() or email
    if admin_email and not forms.EMAIL_RE.fullmatch(admin_email):
        raise ValueError("Super admin email does not look like an email address")
    products = [p for p in (data.get("products") or ["Prompt Security"]) if p in PRODUCT_CHOICES]
    if not products:
        raise ValueError("Pick at least one product")
    details_raw = (data.get("details_raw") or "").strip()
    details = forms.parse_details(details_raw)
    who = who or actor()
    now = _now()
    rec = {
        "id": st.next_manual_id(), "start_time": now, "completion_time": now, "last_modified": now,
        "responder_email": who, "contact_name": (data.get("contact_name") or "").strip() or None, "company": company,
        "contact_email": email or None, "super_admin_raw": None,
        "super_admin_name": (data.get("super_admin_name") or "").strip() or (data.get("contact_name") or "").strip() or None,
        "super_admin_email": admin_email or None, "super_admin_source": "manual",
        "super_admin_needs_review": int(not admin_email), "super_admin_note": "entered by hand" if admin_email else "no super admin email given",
        "products_raw": "; ".join(products), "products": products, "wants_prompt": int("Prompt Security" in products),
        "details_raw": details_raw or None, "details": details, "no_s1_claimed": int(details["no_s1_claimed"]),
    }
    st.upsert_form_row(rec)
    rid = rec["id"]
    defaults = {"origin": "manual", "prompt_tenant_name": forms.suggest_tenant_name(company)}
    if admin_email:
        defaults["first_users"] = [{"name": rec["super_admin_name"] or "", "email": admin_email}] + [
            {"name": a["promptUserName"], "email": a["promptUserEmail"]}
            for a in account_fields.PROMPT_STANDARD_ADMINS if a["promptUserEmail"].lower() != admin_email.lower()]
    st.update(rid, defaults)
    user_fields = {}
    if (data.get("notes") or "").strip():
        user_fields["notes"] = data["notes"].strip()
    tenant = (data.get("sf_tenant") or "").strip().upper()
    if tenant:
        if not re.fullmatch(r"1000_[A-Z0-9]+_\d+", tenant):
            raise ValueError("Salesforce tenant must look like 1000_CODE_accountId")
        user_fields.update(sf_tenant=tenant, tenant_confirmed=1)
    console = (data.get("chosen_console") or "").strip()
    if console:
        if console not in profiles():
            raise ValueError(f"Unknown console code {console}")
        acct = (data.get("chosen_account_id") or "").strip()
        if not acct.isdigit():
            raise ValueError("Console account ID must be numeric")
        user_fields.update(chosen_console=console, chosen_account_id=acct)
    if user_fields:
        st.update(rid, user_fields, source="user")
        if tenant:
            st.update(rid, {"tenant_confirmed_at": now, "tenant_confirmed_by": who})
    _restatus(st, rid)
    st.add_history(rid, "manual", f"Added by hand by {who}" + (f" — tenant {tenant}" if tenant else "") + (f" — console {console}" if console else ""))
    return st.get(rid)


# ── duplicates between manual rows and form responses ───────────────────────

DUP_FIELDS = ["company", "contact_name", "contact_email", "super_admin_name", "super_admin_email", "products", "details"]
_DISMISSED_KEY = "eap_dup_dismissed"


def _norm(field, value):
    if field == "products":
        return sorted(value or [])
    if field == "details":
        d = value or {}
        return {k: sorted(x.lower() for x in (d.get(k) or [])) for k in ("hosts", "account_ids", "tenants")}
    text = (value or "").strip()
    return text.lower() if "email" in field else " ".join(text.split()).lower()


def _dup_keys(r):
    """Hashable identifiers a request can be recognised by."""
    d = r.get("details") or {}
    keys = set()
    if r.get("company"):
        keys.add(("company", forms.normalize_company(r["company"])))
    for f in ("contact_email", "super_admin_email"):
        if r.get(f):
            keys.add(("email", r[f].strip().lower()))
    for a in d.get("account_ids") or []:
        keys.add(("account", str(a)))
    for t in d.get("tenants") or []:
        keys.add(("tenant", t.upper()))
    if r.get("sf_tenant"):
        keys.add(("tenant", r["sf_tenant"].upper()))
        keys.add(("account", r["sf_tenant"].rsplit("_", 1)[-1]))
    if r.get("chosen_account_id"):
        keys.add(("account", str(r["chosen_account_id"])))
    return keys


def _dismissed(st):
    try:
        return set(json.loads(st.get_meta(_DISMISSED_KEY) or "[]"))
    except ValueError:
        return set()


def pending_duplicates(st):
    """Manual rows that look like a form response: same company, email, account ID or tenant.

    Each pair lists the fields that differ (form value vs manual value); identical=True when none do."""
    rows = st.list()
    manual = [r for r in rows if r.get("origin") == "manual"]
    if not manual:
        return []
    forms_rows = [r for r in rows if r.get("origin") != "manual"]
    dismissed = _dismissed(st)
    out = []
    for m in manual:
        mk = _dup_keys(m)
        for f in forms_rows:
            shared = mk & _dup_keys(f)
            if not shared or f"{m['id']}:{f['id']}" in dismissed:
                continue
            diffs = [{"field": fld, "form": f.get(fld), "manual": m.get(fld)} for fld in DUP_FIELDS
                     if _norm(fld, f.get(fld)) != _norm(fld, m.get(fld)) and (f.get(fld) or m.get(fld))]
            out.append({"manual_id": m["id"], "form_id": f["id"], "company": f.get("company") or m.get("company"),
                        "matched_on": sorted(f"{k}: {v}" for k, v in shared), "differences": diffs, "identical": not diffs})
    return out


def dismiss_duplicate(st, manual_id, form_id, who=None):
    keys = _dismissed(st); keys.add(f"{manual_id}:{form_id}")
    st.set_meta(_DISMISSED_KEY, json.dumps(sorted(keys)))
    st.add_history(manual_id, "duplicate", f"Marked as not a duplicate of #{form_id} by {who or actor()}")


def merge_manual_into_form(st, manual_id, form_id, keep="form", who=None):
    """Fold a manual row into the form response that describes the same customer.

    keep="form": the workbook's details stand; keep="manual": the hand-entered details overwrite the form's
    and are marked as user edits so later syncs leave them alone. Either way the manual row's workflow
    (notes, confirmed tenant, console target, provisioning edits, extra tenants, console check, history)
    moves to the form row, and the manual row is hidden as merged."""
    m, f = st.get(manual_id), st.get(form_id)
    if not m or not f:
        raise KeyError("Unknown request")
    if m.get("origin") != "manual" or f.get("origin") == "manual":
        raise ValueError("Merge goes from a manual row into a form response")
    if keep not in ("form", "manual"):
        raise ValueError("keep must be form or manual")
    who = who or actor()
    from .store import USER_FIELDS
    edited = set(m.get("edited_fields") or [])
    carry = {}
    for fld in USER_FIELDS:
        if fld in edited or (m.get(fld) not in (None, "", [], 0) and f.get(fld) in (None, "", [])):
            carry[fld] = m.get(fld)
    if m.get("notes") and f.get("notes") and m["notes"] != f["notes"]:
        carry["notes"] = f["notes"] + "\n" + m["notes"]
    if carry:
        st.update(form_id, carry, source="user")
    plain = {k: m.get(k) for k in ("tenant_confirmed_at", "tenant_confirmed_by", "sf_tenant_id") if m.get(k) and not f.get(k)}
    plain.update({k: m.get(k) for k in m if k.startswith("s1_") and m.get(k) not in (None, "", []) and f.get(k) in (None, "", [])})
    if plain:
        st.update(form_id, plain)
    if keep == "manual":
        st.update(form_id, {k: m.get(k) for k in DUP_FIELDS + ["details_raw", "products_raw", "wants_prompt", "no_s1_claimed"]}, source="user")
    st.repoint(manual_id, form_id)
    st.update(manual_id, {"merged_into": form_id, "status": "merged", "status_reason": f"merged into #{form_id}"})
    _restatus(st, form_id)
    st.add_history(form_id, "duplicate", f"Merged manual request #{manual_id} into this form response, kept {keep} details ({who})")
    return st.get(form_id)


def last_sync_result(st):
    raw = st.get_meta("last_sync_result")
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


# ── Salesforce ──────────────────────────────────────────────────────────────

def enrich_all(st, ids=None):
    from ..salesforce import eap_queries as q
    rows = [r for r in st.list() if not ids or r["id"] in set(ids)]
    now = _now()
    results = enrich_mod.enrich(rows, q, host_codes=host_codes(), sf_as_of=now)
    for rid, fields in results.items():
        st.update(rid, fields)
        _restatus(st, rid)
        # a line only when the match result differs from the last enrichment (re-runs used to add one every time)
        st.add_history(rid, "enrich", fields.get("match_note") or "no Salesforce match", only_if_changed=True)
    st.set_meta("sf_as_of", now)
    return {"enriched": len(results), "matched": sum(1 for f in results.values() if f.get("sf_account_id")),
            "as_of": now}


# ── SentinelOne console ─────────────────────────────────────────────────────

def check_all(st, client_for, ids=None, progress=None):
    """Cross-check each request on its console. `progress(row)` is called after every row."""
    rows = [r for r in st.list() if not ids or r["id"] in set(ids)]
    codes, hc = list(profiles()), host_codes()
    out = []
    for r in rows:
        fields = s1check.check_request(r, client_for, hc, all_codes=codes)
        st.update(r["id"], fields)
        _restatus(st, r["id"])
        if fields.get("s1_error"):
            message = f"Console check: {fields['s1_error']}"
        elif fields.get("s1_prompt_enabled"):
            message = (f"Prompt is enabled on {fields['s1_console']} account {fields['s1_account_name']} "
                       f"(tenant {fields.get('s1_prompt_tenant') or '?'})")
        else:
            message = f"No Prompt on {fields['s1_console']} account {fields['s1_account_name']}"
        st.add_history(r["id"], "s1-check", message, only_if_changed=True, subject=_is_primary_check)
        fill_enabled_from_checks(st, r["id"])
        for t in st.tenants(r["id"]):
            check_tenant(st, t["id"], client_for)
        row = st.get(r["id"])
        out.append(row)
        if progress:
            progress(row)
    st.set_meta("s1_as_of", _now())
    return out


# Console-check history: the request's own account writes one of these; an additional tenant writes "<name>: …".
PRIMARY_CHECK_PREFIXES = ("Prompt is enabled", "No Prompt on", "Console check:")
ENABLED_CHECK_PREFIX = "Prompt is enabled"


def _is_primary_check(message):
    return message.startswith(PRIMARY_CHECK_PREFIXES)


def fill_enabled_from_checks(st, rid):
    """Prompt verified on the console but Enabled (Y/N) / Date Enabled still empty: fill them in — Y, and the
    date of the oldest console check that saw Prompt enabled. Fields edited by hand are never touched (the store
    skips them for any non-user write), and a value already there stays. Returns the fields written."""
    r = st.get(rid)
    if not r or r.get("s1_prompt_enabled") != 1:
        return {}
    edited = set(r.get("edited_fields") or [])
    fields = {}
    if not (r.get("enabled_yn") or "").strip() and "enabled_yn" not in edited:
        fields["enabled_yn"] = "Y"
    if not (r.get("date_enabled") or "").strip() and "date_enabled" not in edited:
        first = st.first_history(rid, "s1-check", ENABLED_CHECK_PREFIX)
        fields["date_enabled"] = (first or r.get("s1_checked_at") or _now())[:10]
    if fields and st.update(rid, fields):
        st.add_history(rid, "auto", "Filled from the console checks: " + ", ".join(f"{k} = {v}" for k, v in fields.items()))
        return fields
    return {}


def backfill_enabled(st):
    """fill_enabled_from_checks for every row (local only: reads the stored check results and history)."""
    return {r["id"]: f for r in st.list() if (f := fill_enabled_from_checks(st, r["id"]))}


# ── possible duplicates: any two rows sharing a contact email or a Salesforce account ─────────────────────
# Wider than pending_duplicates() (manual vs form). Only flagged, never merged: the user decides per case.
_POSSIBLE_DISMISSED_KEY = "eap_possible_dup_dismissed"


def _possible_dismissed(st):
    try:
        return set(json.loads(st.get_meta(_POSSIBLE_DISMISSED_KEY) or "[]"))
    except ValueError:
        return set()


def possible_duplicates(st, rows=None):
    """[{on, value, ids, signature}] — one group per shared contact email / Salesforce account with 2+ live rows.
    A dismissed group comes back if another row joins it (the signature includes the ids)."""
    rows = st.list() if rows is None else rows
    groups = {}
    for r in rows:
        if r.get("merged_into"):
            continue
        email = (r.get("contact_email") or "").strip().lower()
        if email:
            groups.setdefault(("contact email", email), []).append(r["id"])
        sf = (r.get("sf_account_id") or "").strip()
        if sf:
            groups.setdefault(("Salesforce account", sf), []).append(r["id"])
    dismissed = _possible_dismissed(st)
    out = []
    for (on, value), ids in sorted(groups.items()):
        if len(ids) < 2:
            continue
        sig = f"{on}|{value}|{','.join(str(i) for i in sorted(ids))}"
        if sig not in dismissed:
            out.append({"on": on, "value": value, "ids": sorted(ids), "signature": sig})
    return out


def dismiss_possible_duplicate(st, signature, who=None):
    keys = _possible_dismissed(st)
    keys.add(signature)
    st.set_meta(_POSSIBLE_DISMISSED_KEY, json.dumps(sorted(keys)))
    ids = [int(x) for x in signature.rsplit("|", 1)[-1].split(",") if x.isdigit()]
    for rid in ids:
        others = ", ".join(f"#{i}" for i in ids if i != rid)
        st.add_history(rid, "duplicate", f"Marked as not a duplicate of {others} ({signature.split('|', 1)[0]}) by {who or actor()}")
    return ids


# ── internal / test rows ────────────────────────────────────────────────────
_INTERNAL_HINT = re.compile(r"internal\s+n-?able|n-?able\s+(employee|test|internal)|\bn-?able test\b", re.I)


def internal_guess(r):
    """True when the row looks internal: Salesforce calls the account an internal N-able one, or the company is a test."""
    return bool(_INTERNAL_HINT.search(r.get("sf_account_name") or "") or _INTERNAL_HINT.search(r.get("company") or ""))


def is_internal(r):
    """The user's choice when set (1/0), otherwise the guess."""
    return bool(r["internal"]) if r.get("internal") is not None else internal_guess(r)


# ── export ──────────────────────────────────────────────────────────────────

EXPORT_COLUMNS = [
    "#", "Contact Name", "Company (Form)", "Contact Email", "Super Admin", "SF Account Name", "Customer ID",
    "Country", "1000_ Tenant (Contract)", "Account name", "S1 Console/Account (from form)", "SKU Requested 1",
    "SKU Requested 2", "Wayfinder MDR Essential", "Hyperautomation", "First contacted", "Enabled (Y/N)",
    "Date Enabled", "Enabled By", "Notes", "Complete Agents", "Control Agents", "Total Agents (Complete + Control)",
]
TRACKER_COLUMNS = [
    ("#", "id"), ("Submitted", "completion_time"), ("Company", "company"), ("Contact", "contact_name"),
    ("Contact Email", "contact_email"), ("Super Admin", "super_admin_name"), ("Super Admin Email", "super_admin_email"),
    ("Requested", "products"), ("SF Account", "sf_account_name"), ("Customer ID", "customer_id"), ("Country", "country"),
    ("SF account team", "_team"),
    ("Tenant", "sf_tenant"), ("Tenant state", "_tenant_state"), ("Match", "_match"), ("Match note", "match_note"),
    ("Status", "status"), ("Status reason", "status_reason"), ("Console", "s1_console"), ("S1 Account", "s1_account_name"),
    ("S1 Account ID", "s1_account_id"), ("Prompt on console", "_prompt"), ("Prompt tenant", "s1_prompt_tenant"),
    ("Prompt admins", "_admins"), ("Prompt SKUs", "s1_prompt_bundles"), ("Checked", "s1_checked_at"),
    ("Complete agents", "complete_agents"), ("Control agents", "control_agents"), ("Total agents", "total_agents"),
    ("Enabled (Y/N)", "_enabled"), ("Date Enabled", "date_enabled"), ("Enabled By", "enabled_by"),
    ("First contacted", "first_contacted"), ("Notes", "notes"), ("Joe status", "joe_status"), ("Joe ref", "joe_ref"),
]


# Export content. The export picker offers these groups; a preset is a set of them. "full" is everything (internal),
# "share" is just enough for someone outside the team — no identifiers (S1 account IDs, Customer IDs, 1000_ tenants,
# Prompt tenant names), no contact emails or admin lists, no Salesforce account team, no internal workflow columns.
# Every Customer List header and Tracker label belongs to exactly one group (checked by a test).
EXPORT_GROUPS = [
    {"key": "basics", "label": "Request basics", "always": True, "share": True,
     "desc": "Company, contact name, Salesforce account, country, what was requested, status, enabled and when",
     "list": ["#", "Contact Name", "Company (Form)", "SF Account Name", "Country", "SKU Requested 1", "SKU Requested 2",
              "Wayfinder MDR Essential", "Hyperautomation", "First contacted", "Enabled (Y/N)", "Date Enabled"],
     "tracker": ["#", "Submitted", "Company", "Contact", "Requested", "SF Account", "Country", "Status", "Enabled (Y/N)", "Date Enabled", "First contacted"]},
    {"key": "console", "label": "Console and Prompt status", "always": False, "share": True,
     "desc": "Which console, whether Prompt is enabled there, Prompt SKUs, when it was last checked",
     "list": [], "tracker": ["Console", "Prompt on console", "Prompt SKUs", "Checked"]},
    {"key": "agents", "label": "Agent counts", "always": False, "share": True,
     "desc": "Complete, Control and total agents from Salesforce",
     "list": ["Complete Agents", "Control Agents", "Total Agents (Complete + Control)"], "tracker": ["Complete agents", "Control agents", "Total agents"]},
    {"key": "emails", "label": "Contact emails", "always": False, "share": False,
     "desc": "Requester and super-admin email addresses from the form",
     "list": ["Contact Email", "Super Admin"], "tracker": ["Contact Email", "Super Admin", "Super Admin Email"]},
    {"key": "ids", "label": "Identifiers", "always": False, "share": False,
     "desc": "Customer ID, 1000_ tenant, S1 account name and ID, Prompt tenant name, console details typed on the form",
     "list": ["Customer ID", "1000_ Tenant (Contract)", "Account name", "S1 Console/Account (from form)"],
     "tracker": ["Customer ID", "Tenant", "S1 Account", "S1 Account ID", "Prompt tenant"]},
    {"key": "admins", "label": "Prompt admins", "always": False, "share": False,
     "desc": "Names and emails of the Prompt tenant admins read from the console",
     "list": [], "tracker": ["Prompt admins"]},
    {"key": "team", "label": "Salesforce account team", "always": False, "share": False,
     "desc": "Account team members (name, role, email) from Salesforce",
     "list": [], "tracker": ["SF account team"]},
    {"key": "workflow", "label": "Internal workflow", "always": False, "share": False,
     "desc": "Tenant state, match confidence and notes, status reasons, who enabled it, notes, Joe status",
     "list": ["Enabled By", "Notes"], "tracker": ["Tenant state", "Match", "Match note", "Status reason", "Enabled By", "Notes", "Joe status", "Joe ref"]},
]
EXPORT_SHEETS = [{"key": "summary", "label": "Summary", "desc": "Counts by status and console"},
                 {"key": "list", "label": "Customer List", "desc": "The old EAP - Customer List layout"},
                 {"key": "tracker", "label": "Tracker", "desc": "One line per request and additional tenant"}]
EXPORT_LEVELS = ("full", "share")


def export_groups_for(level):
    if level not in EXPORT_LEVELS:
        raise ValueError(f"unknown export level {level!r}")
    return [g["key"] for g in EXPORT_GROUPS if level == "full" or g["share"]]


def export_columns(groups=None, level=None):
    """(Customer List headers, Tracker (label, key) pairs) for the chosen content groups (or a preset level).
    The basics are always included; column order follows the master lists."""
    keys = set(groups if groups is not None else export_groups_for(level or "full"))
    known = {g["key"] for g in EXPORT_GROUPS}
    bad = sorted(keys - known)
    if bad:
        raise ValueError(f"unknown export group(s): {', '.join(bad)}")
    keys |= {g["key"] for g in EXPORT_GROUPS if g["always"]}
    list_ok = {c for g in EXPORT_GROUPS if g["key"] in keys for c in g["list"]}
    tr_ok = {c for g in EXPORT_GROUPS if g["key"] in keys for c in g["tracker"]}
    return [c for c in EXPORT_COLUMNS if c in list_ok], [(l, k) for l, k in TRACKER_COLUMNS if l in tr_ok]


def export_options():
    """What the export picker shows: groups, sheets and the two presets."""
    return {"groups": [{k: g[k] for k in ("key", "label", "desc", "always", "share")} for g in EXPORT_GROUPS],
            "sheets": EXPORT_SHEETS, "presets": {lvl: export_groups_for(lvl) for lvl in EXPORT_LEVELS}}


def _team_text(team):
    return "; ".join(f"{m.get('name') or m.get('email') or ''}{' (' + m['role'] + ')' if m.get('role') else ''} <{m.get('email') or ''}>"
                     if isinstance(m, dict) else str(m) for m in team or [])


def _enabled_yn(r):
    """Hand-kept Enabled (Y/N) wins; otherwise what the console says."""
    if r.get("enabled_yn"):
        return r["enabled_yn"]
    if r.get("s1_prompt_enabled") == 1:
        return "Y"
    if r.get("s1_prompt_enabled") == 0:
        return "N"
    return ""


def match_label(r):
    """What the Match column should say once a human or the console has settled the tenant.

    The Salesforce confidence (high/medium/low) describes the automatic guess. Once the tenant is
    confirmed, or Prompt is verified enabled on that very account, the guess no longer matters.
    """
    if r.get("status") == "provisioned" and r.get("s1_prompt_enabled") == 1:
        return "verified"
    if r.get("tenant_confirmed") or (r.get("chosen_console") and r.get("chosen_account_id")):
        return "confirmed"
    return r.get("match_confidence") or ""


def _tenant_state(r):
    if r.get("chosen_console") and r.get("chosen_account_id"):
        return "manual target"
    if r.get("tenant_confirmed"):
        return "confirmed by form" if str(r.get("tenant_confirmed_by") or "").startswith("form") else "confirmed"
    return "auto-selected" if r.get("sf_tenant") else ""


def export_rows(rows):
    """Rows in the "EAP - Customer List" Sheet1 layout (one list per row, EXPORT_COLUMNS order)."""
    out = []
    for r in rows:
        products = r.get("products") or []
        skus = [p for p in products if p in ("Prompt Security", "Identity Security")]
        d = r.get("details") or {}
        from_form = " ".join(x for x in [*(d.get("hosts") or []), *(d.get("account_ids") or []),
                                         *(d.get("tenants") or []), *(d.get("s1_names") or []), d.get("leftover") or ""] if x)
        out.append([
            r.get("id"), r.get("contact_name"), r.get("company"), r.get("contact_email"),
            " ".join(x for x in (r.get("super_admin_name"), r.get("super_admin_email")) if x),
            r.get("sf_account_name"), r.get("customer_id"), r.get("country"),
            " | ".join(x for x in [r.get("sf_tenant"), *(t.get("tenant_name") for t in r.get("extra_tenants") or [])] if x) or None,
            r.get("s1_account_name"), from_form, skus[0] if skus else None, skus[1] if len(skus) > 1 else None,
            "Wayfinder MDR Essential" if "Wayfinder MDR Essentials" in products else None,
            "Hyperautomation" if "Hyperautomation" in products else None,
            r.get("first_contacted"), _enabled_yn(r), r.get("date_enabled"), r.get("enabled_by"), r.get("notes"),
            r.get("complete_agents"), r.get("control_agents"), r.get("total_agents"),
        ])
    return out


def summary(rows, include_internal=False):
    """Headline numbers for sharing: how many asked, how many are enabled, and where the rest stand.
    Internal/test rows (is_internal) are left out unless include_internal."""
    internal = sum(1 for r in rows if is_internal(r))
    if not include_internal:
        rows = [r for r in rows if not is_internal(r)]
    asked = [r for r in rows if r.get("wants_prompt")]
    enabled = [r for r in asked if _enabled_yn(r) == "Y"]
    by_status, by_console = {}, {}
    for r in asked:
        by_status[r.get("status") or "new"] = by_status.get(r.get("status") or "new", 0) + 1
    for r in enabled:
        by_console[r.get("s1_console") or "?"] = by_console.get(r.get("s1_console") or "?", 0) + 1
    extra = [t for r in asked for t in r.get("extra_tenants") or []]
    for t in extra:
        if t.get("s1_prompt_enabled"):
            by_console[t.get("console") or "?"] = by_console.get(t.get("console") or "?", 0) + 1
    return {"requests": len(rows), "asked_for_prompt": len(asked), "enabled": len(enabled),
            "pending": len(asked) - len(enabled) - by_status.get("not_eligible", 0),
            "not_eligible": by_status.get("not_eligible", 0), "by_status": by_status, "enabled_by_console": by_console,
            "tenants": len(asked) + len(extra),
            "tenants_enabled": len(enabled) + sum(1 for t in extra if t.get("s1_prompt_enabled")),
            "internal_rows": internal, "internal_included": bool(include_internal)}


def export_workbook(st, path, level="full", groups=None, sheets=None):
    """Write a new .xlsx with the chosen sheets (Summary, Customer List in the old layout, Tracker) and the chosen
    content groups — ``groups`` wins over the ``level`` preset ("full" = everything, "share" = just enough to pass on)."""
    import openpyxl
    from openpyxl.styles import Font
    groups = list(groups) if groups is not None else export_groups_for(level)
    list_cols, tracker_cols = export_columns(groups)
    sheet_keys = [sh["key"] for sh in EXPORT_SHEETS]
    sheets = list(sheets) if sheets else sheet_keys
    bad = sorted(set(sheets) - set(sheet_keys))
    if bad:
        raise ValueError(f"unknown sheet(s): {', '.join(bad)}")
    left_out = [g["label"] for g in EXPORT_GROUPS if g["key"] not in groups and not g["always"]]
    rows = st.list()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    s = summary(rows)
    ws.append(["Prompt Security EAP — status", _now()])
    ws.append([])
    for label, value in (("Form responses", s["requests"]), ("Asked for Prompt Security", s["asked_for_prompt"]),
                         ("Prompt enabled", s["enabled"]), ("Still pending", s["pending"]),
                         ("Tenants to provision (incl. additional)", s["tenants"]),
                         ("Tenants with Prompt enabled", s["tenants_enabled"]),
                         ("Not eligible / no SentinelOne", s["not_eligible"])):
        ws.append([label, value])
    ws.append([])
    ws.append(["Status (Prompt requests)", "Count"])
    for k, v in sorted(s["by_status"].items()):
        ws.append([k, v])
    ws.append([])
    ws.append(["Enabled by console", "Count"])
    for k, v in sorted(s["enabled_by_console"].items()):
        ws.append([k, v])
    ws.append([])
    ws.append(["Data as of", f"workbook synced {st.get_meta('last_sync') or '—'}; Salesforce {st.get_meta('sf_as_of') or '—'}; "
                             f"consoles {st.get_meta('s1_as_of') or '—'}"])
    ws.append(["Export content", ("All details" if not left_out else "Left out: " + ", ".join(left_out))])
    if s["internal_rows"]:
        ws.append(["Counts above", f"leave out {s['internal_rows']} internal/test row{'s' if s['internal_rows'] != 1 else ''}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 60

    cl = wb.create_sheet("Customer List")
    cl.append(list_cols)
    keep = [i for i, c in enumerate(EXPORT_COLUMNS) if c in list_cols]
    for row in export_rows(rows):
        cl.append([row[i] for i in keep])

    tr = wb.create_sheet("Tracker")
    tr.append([label for label, _ in tracker_cols])

    def tracker_line(r, tenant_state):
        line = []
        for _, key in tracker_cols:
            if key == "_team":
                value = _team_text(r.get("sf_team"))
            elif key == "_tenant_state":
                value = tenant_state
            elif key == "_match":
                value = match_label(r)
            elif key == "_prompt":
                value = {1: "Enabled", 0: "Not enabled"}.get(r.get("s1_prompt_enabled"), "not checked")
            elif key == "_admins":
                value = "; ".join(f"{u.get('name') or ''} <{u.get('email') or ''}>" for u in r.get("s1_prompt_users") or [])
            elif key == "_enabled":
                value = _enabled_yn(r)
            else:
                value = r.get(key)
            if isinstance(value, list):
                value = "; ".join(str(v) for v in value)
            line.append(value)
        return line

    for r in rows:
        tr.append(tracker_line(r, _tenant_state(r)))
        for t in r.get("extra_tenants") or []:
            # One line per additional tenant: the request's columns, with the tenant's own console data.
            merged = dict(r, sf_tenant=t.get("tenant_name"), s1_console=t.get("console"), s1_account_id=t.get("account_id"),
                          status=t.get("status"), status_reason=t.get("status_reason"), enabled_yn=None, notes=None,
                          **{k: t.get(k) for k in ("s1_account_name", "s1_prompt_enabled", "s1_prompt_tenant",
                                                   "s1_prompt_users", "s1_prompt_bundles", "s1_checked_at")})
            tr.append(tracker_line(merged, "additional tenant"))
    for sheet in (cl, tr):
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
    for sheet in (ws, cl, tr):
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    cell.data_type = "s"     # text, even when it looks like a formula
    for key, sheet in (("summary", ws), ("list", cl), ("tracker", tr)):
        if key not in sheets:
            wb.remove(sheet)

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    return {"path": str(path), **s}


# ── backup / restore ────────────────────────────────────────────────────────

BACKUP_FORMAT = "s1am-eap-backup"
BACKUP_VERSION = 1


def backup_data(st):
    """The complete tracker as one JSON-able document: every table row (requests, additional tenants, history, audit
    trail, meta) plus the custom email template. Restoring it brings the tracker back exactly."""
    tpl = email_mod.load_template()
    return {"format": BACKUP_FORMAT, "version": BACKUP_VERSION, "created_at": _now(), "db_path": str(st.path),
            "counts": st.counts(), "tables": st.dump_tables(),
            "files": {"email_template": tpl["text"] if tpl["custom"] else None}}


def backup_default_path(tag=""):
    return Path(os.path.expanduser(setting("backups_dir"))) / f"eap-backup {datetime.datetime.now():%Y-%m-%d %H%M%S}{tag}.json"


def write_backup(st, path=None, tag=""):
    """Write the backup document to ``path`` (default: the backups folder). Returns {path, counts, created_at}."""
    data = backup_data(st)
    path = Path(path or backup_default_path(tag))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"path": str(path), "counts": data["counts"], "created_at": data["created_at"], "bytes": path.stat().st_size}


def check_backup(data):
    """Raise ValueError unless ``data`` is a backup document this version can restore."""
    if not isinstance(data, dict) or data.get("format") != BACKUP_FORMAT:
        raise ValueError("not an s1am EAP backup file")
    if int(data.get("version") or 0) > BACKUP_VERSION:
        raise ValueError(f"backup version {data.get('version')} is newer than this app understands ({BACKUP_VERSION})")
    tables = data.get("tables")
    if not isinstance(tables, dict) or not isinstance(tables.get("requests"), list):
        raise ValueError("backup has no requests table")
    for t, rows in tables.items():
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError(f"table {t!r} is not a list of rows")


def restore_backup(st, data, apply=False):
    """Preview (default) or apply a restore. Applying first writes a safety copy of the current tracker to the backups
    folder, then replaces every table and the custom email template with what the file holds."""
    check_backup(data)
    tables = data["tables"]
    files = data.get("files") or {}
    preview = {"created_at": data.get("created_at"), "db_path": data.get("db_path"),
               "file": {t: len(tables.get(t) or []) for t in BACKUP_TABLES},
               "current": st.counts(), "email_template": "custom" if files.get("email_template") else "built-in",
               "applied": False}
    if not apply:
        return preview
    safety = write_backup(st, tag=" (before restore)")
    result = st.load_tables(tables)
    if "email_template" in files:
        email_mod.save_template(files.get("email_template") or "")
    st.add_history(0, "restore", f"Tracker restored from backup made {data.get('created_at')}", {"safety_copy": safety["path"]})
    return {**preview, "applied": True, "restored": result["counts"], "skipped_columns": result["skipped_columns"],
            "safety_copy": safety["path"]}


def export_default_path(level="full", groups=None):
    tag = "" if (groups is None and level == "full") or (groups is not None and set(groups) >= set(export_groups_for("full"))) else " (selected content)"
    return Path.home() / "Downloads" / f"EAP - Customer List {datetime.datetime.now():%Y-%m-%d %H%M}{tag}.xlsx"


# ── additional tenants ──────────────────────────────────────────────────────

def tenant_status(t):
    """Status of one additional tenant row → (status, reason). Added by hand, so it counts as confirmed."""
    if t.get("s1_error"):
        return "needs_review", f"console check: {t['s1_error']}"
    if t.get("s1_prompt_enabled"):
        return "provisioned", f"Prompt already on {t.get('console')} account {t.get('account_id')}"
    if not t.get("s1_account_name"):
        return "new", "awaiting console check"
    if not t.get("prompt_tenant_name"):
        return "needs_review", "prompt tenant name missing"
    return "ready", f"{t.get('console')} account {t.get('s1_account_name')} confirmed, no Prompt yet"


def add_tenant(st, rid, tenant_name=None, console=None, account_id=None, client_for=None):
    """Attach another tenant (a 1000_ name, or console + account ID) to a request and check it."""
    row = st.get(rid)
    if row is None:
        raise KeyError(f"No request {rid}")
    tenant_name = (tenant_name or "").strip() or None
    if tenant_name:
        code, aid = enrich_mod.tenant_code(tenant_name), enrich_mod.tenant_account_id(tenant_name)
        if not (code and aid):
            raise ValueError("Tenant must look like 1000_<CODE>_<account id>")
        console, account_id = code, aid
    account_id = str(account_id or "").strip()
    console = (console or "").strip()
    if not (console and account_id.isdigit()):
        raise ValueError("Give a 1000_ tenant, or a console and a numeric account ID")
    if console not in profiles():
        raise ValueError(f"Console '{console}' is not a saved profile")
    primary = (enrich_mod.tenant_code(row.get("sf_tenant")), enrich_mod.tenant_account_id(row.get("sf_tenant")))
    taken = {primary, (row.get("chosen_console"), str(row.get("chosen_account_id") or "")),
             *((t["console"], str(t["account_id"])) for t in row.get("extra_tenants") or [])}
    if (console, account_id) in taken:
        raise ValueError(f"{console} account {account_id} is already on this request")
    cand = next((c for c in row.get("sf_tenants") or [] if c.get("name") == tenant_name), {})
    fields = {
        "tenant_name": tenant_name or f"{console} account {account_id}", "tenant_id": cand.get("id"),
        "console": console, "account_id": account_id, "source": "user",
        "confirmed_at": _now(), "confirmed_by": actor(),
        # Prompt tenant names are unique: suffix the console so two tenants of one customer don't collide.
        "prompt_tenant_name": f"{forms.suggest_tenant_name(row.get('company'))}_{console.lower()}"[:64],
        "first_users": row.get("first_users") or [],
        "status": "new", "status_reason": "awaiting console check",
    }
    tid = st.add_tenant(rid, fields)
    st.add_history(rid, "tenant", f"Added tenant {fields['tenant_name']} ({console} account {account_id})")
    if client_for:
        check_tenant(st, tid, client_for)
    return st.get_tenant(tid)


def check_tenant(st, tid, client_for):
    t = st.get_tenant(tid)
    if t is None:
        raise KeyError(f"No tenant row {tid}")
    fields = s1check.check_target(t["console"], t["account_id"], client_for)
    for key in ("s1_target_source", "s1_console", "s1_account_id"):   # fixed on the tenant row
        fields.pop(key, None)
    st.update_tenant(tid, fields)
    status, reason = tenant_status(st.get_tenant(tid))
    st.update_tenant(tid, {"status": status, "status_reason": reason})
    prefix = f"{t['tenant_name']}: "
    st.add_history(t["request_id"], "s1-check", prefix + reason, only_if_changed=True, subject=lambda m: m.startswith(prefix))
    return st.get_tenant(tid)


def resolve_candidate_names(st, rid, client_for, force=False):
    """Fill each Salesforce candidate tenant (sf_tenants) with the SentinelOne account name and
    state read from its console (read-only GET). Candidates already looked up are skipped
    unless force. Stored on the candidate as s1_account_name / s1_state, or s1_lookup with the
    reason it could not be read. Returns the updated row."""
    row = st.get(rid)
    if row is None:
        raise KeyError(f"No request {rid}")
    cands = list(row.get("sf_tenants") or [])
    codes = profiles()
    clients, changed = {}, False
    for c in cands:
        if not force and (c.get("s1_account_name") or c.get("s1_lookup")):
            continue
        changed = True
        c.pop("s1_account_name", None); c.pop("s1_state", None); c.pop("s1_lookup", None)
        code, aid = s1check.tenant_code(c.get("name")), s1check.tenant_account_id(c.get("name"))
        if not code or not aid:
            c["s1_lookup"] = "not a 1000_ tenant"
            continue
        if code not in codes:
            c["s1_lookup"] = f"no profile for console {code}"
            continue
        try:
            if code not in clients:
                clients[code] = client_for(code)
            account = s1check._get_account(clients[code], aid)
        except Exception as exc:
            c["s1_lookup"] = str(exc).split(". Response content")[0][:200]
            continue
        if not account:
            c["s1_lookup"] = f"account {aid} not found on {code}"
            continue
        c["s1_account_name"], c["s1_state"] = account.get("name"), account.get("state")
    if changed:
        st.update(rid, {"sf_tenants": cands})
    return st.get(rid)


def remove_tenant(st, tid):
    t = st.get_tenant(tid)
    if t is None:
        raise KeyError(f"No tenant row {tid}")
    st.delete_tenant(tid)
    st.add_history(t["request_id"], "tenant", f"Removed tenant {t['tenant_name']}")
    return t


# ── one-time seed from "EAP - Customer List.xlsx" ───────────────────────────

SEED_COLUMNS = {
    "Notes": "notes", "First contacted": "first_contacted", "Enabled (Y/N)": "enabled_yn",
    "Date Enabled": "date_enabled", "Enabled By": "enabled_by",
}


def seed_customer_list(st, path, sheet="Sheet1"):
    """Carry over the hand-kept columns (as user edits) from the old tracking sheet; "#" = form Id."""
    import openpyxl
    ws = openpyxl.load_workbook(str(path), data_only=True)[sheet]
    rows = [r for r in ws.iter_rows(values_only=True) if any(c is not None for c in r)]
    headers = [forms.normalize_header(h) for h in rows[0]]
    if "#" not in headers:
        raise ValueError(f"No '#' column on {sheet} of {path}")
    idx = {field: headers.index(col) for col, field in SEED_COLUMNS.items() if col in headers}
    result = {"seeded": [], "missing": [], "empty": 0}
    for r in rows[1:]:
        try:
            rid = int(float(r[headers.index("#")]))
        except (TypeError, ValueError):
            continue
        fields = {}
        for field, i in idx.items():
            value = r[i] if i < len(r) else None
            if value is None:
                continue
            fields[field] = value.strftime("%Y-%m-%d") if isinstance(value, datetime.datetime) else str(value).strip()
        if not fields:
            result["empty"] += 1
            continue
        if st.get(rid) is None:
            result["missing"].append(rid)
            continue
        st.update(rid, fields, source="user")
        st.add_history(rid, "seed", f"Imported from EAP - Customer List: {', '.join(sorted(fields))}")
        result["seeded"].append(rid)
    return result


# ── customer email once Prompt is enabled ───────────────────────────────────

def _csv_setting(key):
    return [v.strip() for v in (setting(key) or "").split(",") if v.strip()]


def _sf_me(st):
    """{"display_name", "username"} of the signed-in Salesforce user, cached in meta after the first call."""
    cached = st.get_meta("sf_me")
    if cached:
        try:
            return json.loads(cached)
        except ValueError:
            pass
    try:
        from ..salesforce import client as sf
        if sf.is_connected():
            me = sf.whoami() or {}
            if me.get("display_name") or me.get("username"):
                st.set_meta("sf_me", json.dumps({"display_name": me.get("display_name"), "username": me.get("username")}))
                return me
    except Exception:
        pass
    return {}


def sender_name(st):
    """Signature name: [eap] sender_name, else the Salesforce display name."""
    return setting("sender_name") or _sf_me(st).get("display_name") or ""


def sender_email(st):
    """Signature email: [eap] sender_email only. The Salesforce username is a login alias
    (…@msp.n-able.com), not a mailbox, so it is deliberately not used as a fallback."""
    return setting("sender_email")


def refresh_team(st, rid):
    """Pull the Salesforce Account Team for the request's account into sf_team. Returns the team."""
    from ..salesforce import client as sf
    from ..salesforce import eap_queries as q
    row = st.get(rid)
    if not row or not row.get("sf_account_id") or not sf.is_connected():
        return (row or {}).get("sf_team") or []
    team = email_mod.team_from_salesforce(q.account_team([row["sf_account_id"]]))
    st.update(rid, {"sf_team": team, "sf_team_at": _now()})
    return team


def email_draft(st, rid, refresh=True):
    """Everything the UI needs to show the draft: recipients (with defaults ticked), subject,
    body, the template source and warnings. Reads Salesforce when signed in; never sends."""
    row = st.get(rid)
    if row is None:
        raise KeyError(f"No request {rid}")
    team_error = None
    if refresh:
        try:
            refresh_team(st, rid)
        except Exception as exc:  # stale team is better than no draft
            team_error = str(exc).split(". Response content")[0][:300]
        row = st.get(rid)
    team = row.get("sf_team") or []
    target = s1check.resolve_target(row, host_codes())
    if target.get("error"):
        target = {}
    base = profiles().get(target.get("console") or "") if target else None
    if base:
        target["host"] = base.split("://", 1)[-1].rstrip("/")
    tpl = email_mod.load_template()
    subject_t, body_t = email_mod.split_template(tpl["text"])
    ctx = email_mod.context(row, target, sender=sender_name(st), sender_email=sender_email(st),
                            today=datetime.date.today().isoformat())
    rec = email_mod.recipients(row, team, fixed_cc=_csv_setting("email_cc"), cc_roles=_csv_setting("email_cc_roles"))
    warnings = list(rec["missing"])
    if team_error:
        warnings.append(f"Salesforce account team could not be refreshed: {team_error}")
    if (row.get("enabled_yn") or "").strip().upper() not in ("Y", "YES") and not row.get("s1_prompt_enabled"):
        warnings.append("Prompt is not marked as enabled for this request yet")
    if "{sender_email}" in body_t and not ctx["sender_email"]:
        warnings.append("Signature email is empty — set sender_email in the [eap] section of ~/.config/s1am/config")
    if "{sender_name}" in body_t and not ctx["sender_name"]:
        warnings.append("Signature name is empty — sign in to Salesforce or set sender_name in the [eap] section")
    return {
        "id": rid, "company": row.get("company") or row.get("sf_account_name") or "", "to": rec["to"], "cc": rec["cc"],
        "subject": email_mod.render(subject_t, ctx), "body_html": (body_html := email_mod.render(body_t, ctx, escape=True)),
        "body": email_mod.html_to_text(body_html),
        "template": {"path": tpl["path"], "custom": tpl["custom"], "unknown": email_mod.unknown_placeholders(tpl["text"])},
        "team_as_of": row.get("sf_team_at"), "warnings": warnings,
        "email_drafted_at": row.get("email_drafted_at"), "email_drafted_by": row.get("email_drafted_by"),
    }


def record_email(st, rid, to, cc, subject, via, who=None):
    """Audit that a draft was opened (nothing is sent by the app). Returns the updated row."""
    if st.get(rid) is None:
        raise KeyError(f"No request {rid}")
    bad = [a for a in [*to, *cc] if not email_mod.valid_email(a)]
    if bad:
        raise ValueError("Not an email address: " + ", ".join(bad))
    if not to:
        raise ValueError("The email needs at least one To address")
    who = who or sender_name(st) or actor()
    now = _now()
    st.update(rid, {"email_drafted_at": now, "email_drafted_by": who})
    st.add_history(rid, "email", f"Customer email draft opened in {via} by {who} (not sent by s1am) — to {', '.join(to)}"
                   + (f"; cc {', '.join(cc)}" if cc else "") + f" — “{subject}”",
                   data={"to": to, "cc": cc, "subject": subject, "via": via})
    return st.get(rid)
