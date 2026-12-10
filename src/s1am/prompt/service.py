"""Prompt Security operations, one function per upstream endpoint (docs/prompt-security-openapi.json), plus the bulk
add/remove engine. Inputs are checked here so a bad request never leaves the portal; upstream errors come back as
PromptError(status, message). Nothing here logs or returns the API key."""
import re
import threading
from concurrent.futures import ThreadPoolExecutor

from .client import PromptError, check_tenant

ROLES = ("Admin", "Editor", "Viewer")
SORT_BY = ("email", "roles")
SORT_DIR = ("Ascending", "Descending")
POLICY_TYPES = ("Homegrown Application", "Employees", "Developers", "Agentic AI")
DETECTORS = ("Sensitive Data", "Secrets", "Regex", "Topics Detector", "Harmful Content Moderator", "Natural Language Guardrails")
LICENSE_TYPES = ("EMPLOYEES", "DEVELOPERS", "HOMEGROWN_APPS", "RED_TEAMING", "AGENTIC_AI")
TENANT_PAGE_MAX = 50          # child-tenants and licenses: pageSize maximum 50
BULK_WORKERS = 5
BULK_MAX_TENANTS = 500
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

P_TENANTS = "/api/tenants/child-tenants"
P_LICENSES = "/api/tenants/child-tenants/licenses"
P_USERS = "/api/users/v1"
P_POLICY = "/api/tenants/policy"


def bad(message):
    return PromptError(400, message)


def _int(v, default, lo=1, hi=None, name="value"):
    if v in (None, ""):
        return default
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise bad(f"{name} must be a whole number.")
    if n < lo or (hi and n > hi):
        raise bad(f"{name} must be between {lo} and {hi}." if hi else f"{name} must be at least {lo}.")
    return n


def check_email(email):
    email = (email or "").strip()
    if not _EMAIL.fullmatch(email) or len(email) > 254:
        raise bad("Enter a valid email address.")
    return email


def check_role(role):
    if role not in ROLES:
        raise bad("Role must be Admin, Editor or Viewer.")
    return role


def check_name(name, what="Name"):
    name = (name or "").strip()
    if not name:
        raise bad(f"{what} is required.")
    if len(name) > 200:
        raise bad(f"{what} is too long.")
    return name


def _uid(uid):
    uid = (uid or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.:@\-]{1,128}", uid):
        raise bad("That id is not valid.")
    return uid


# ── MSSP (never sent with x-ps-target-tenant; the client drops it for these paths) ──

def list_tenants(c, page=1, size=10, search=""):
    params = {"pageNumber": _int(page, 1, name="pageNumber"), "pageSize": _int(size, 10, hi=TENANT_PAGE_MAX, name="pageSize")}
    if (search or "").strip():
        params["search"] = search.strip()[:255]
    return c.request("GET", P_TENANTS, params=params)


def licenses(c, tenant_ids="", page=1, size=TENANT_PAGE_MAX):
    ids = [t for t in (tenant_ids.split(",") if isinstance(tenant_ids, str) else tenant_ids or []) if t.strip()]
    for t in ids:
        check_tenant(t)
    params = {"pageNumber": _int(page, 1, name="pageNumber"), "pageSize": _int(size, TENANT_PAGE_MAX, hi=TENANT_PAGE_MAX, name="pageSize")}
    if ids:
        params["tenantIds"] = ",".join(t.strip() for t in ids)
    return c.request("GET", P_LICENSES, params=params)


# ── users (Admin key; inside a child tenant via x-ps-target-tenant) ──

def list_users(c, tenant="", page=1, size=25, sort_by="email", sort_dir="Ascending", search="", role=""):
    if sort_by not in SORT_BY:
        raise bad("sortBy must be email or roles.")
    if sort_dir not in SORT_DIR:
        raise bad("sortDirection must be Ascending or Descending.")
    params = {"pageNumber": _int(page, 1, name="pageNumber"), "pageSize": _int(size, 25, hi=500, name="pageSize"),
              "sortBy": sort_by, "sortDirection": sort_dir}
    if (search or "").strip():
        params["search"] = search.strip()[:255]
    if role:
        params["role"] = check_role(role)
    return c.request("GET", P_USERS, params=params, tenant=tenant)


def create_user(c, tenant, email, name, role, send_invite=False):
    """(status, user, outcome): outcome 'created' on 201, 'exists' on 200 (the user was already in the tenant; returned unchanged)."""
    body = {"email": check_email(email), "name": check_name(name), "roles": [check_role(role)], "sendInviteEmail": bool(send_invite)}
    status, data = c.request("POST", P_USERS, body=body, tenant=tenant)
    return status, data, ("created" if status == 201 else "exists")


def update_user(c, tenant, uid, name, email, role):
    body = {"name": check_name(name), "email": check_email(email), "role": check_role(role)}
    return c.request("PUT", f"{P_USERS}/{_uid(uid)}", body=body, tenant=tenant)


def delete_user(c, tenant, uid, email):
    """DELETE with the email in the JSON body; it must match the user in the path. Removes them from this tenant only."""
    return c.request("DELETE", f"{P_USERS}/{_uid(uid)}", body={"email": check_email(email)}, tenant=tenant)


def find_user(c, tenant, email, page_size=100, max_pages=20):
    """The user with exactly this email (case-insensitive) in the tenant, or None. search matches name or email, so
    the results are filtered to the exact address."""
    email = check_email(email).lower()
    for page in range(1, max_pages + 1):
        _, data = list_users(c, tenant, page=page, size=page_size, search=email)
        for u in (data.get("users") or []):
            if (u.get("email") or "").lower() == email:
                return u
        pg = data.get("pagination") or {}
        if not pg.get("nextPage"):
            return None
    return None


# ── policies (read: any role; write: Editor or Admin, Employees policies only) ──

def list_policies(c, tenant="", types=None, names=None):
    types = [t for t in (types or []) if t]
    for t in types:
        if t not in POLICY_TYPES:
            raise bad(f"Unknown policy type: {t}")
    names = [n for n in (names or []) if n]
    params = {}
    if types:
        params["type"] = types if len(types) > 1 else types[0]
    if names:
        params["name"] = names if len(names) > 1 else names[0]
    return c.request("GET", P_POLICY, params=params, tenant=tenant)


def check_policy(name, prompt_content):
    name = check_name(name, "Policy name")
    if prompt_content is None:
        prompt_content = {}
    if not isinstance(prompt_content, dict):
        raise bad("promptContent must be a JSON object.")
    unknown = [k for k in prompt_content if k not in DETECTORS]
    if unknown:
        raise bad(f"Unknown detector(s): {', '.join(unknown)}. Allowed: {', '.join(DETECTORS)}.")
    for k, v in prompt_content.items():
        if not isinstance(v, dict):
            raise bad(f"'{k}' must be a JSON object.")
    return {"name": name, "type": "Employees", "promptContent": prompt_content}


def create_policy(c, tenant, name, prompt_content):
    """Create, then look the policy up by name (the create response carries no id). Returns (status, message, policy|None)."""
    body = check_policy(name, prompt_content)
    status, data = c.request("POST", P_POLICY, body=body, tenant=tenant)
    policy = None
    try:
        _, found = list_policies(c, tenant, names=[body["name"]])
        policy = next((p for p in found.get("policies") or [] if p.get("name") == body["name"]), None)
    except PromptError:
        pass
    return status, (data or {}).get("message") or "Policy created.", policy


def update_policy(c, tenant, pid, name, prompt_content):
    """Replaces the whole policy: detectors left out are removed and unexposed settings reset to defaults."""
    return c.request("PUT", f"{P_POLICY}/{_uid(pid)}", body=check_policy(name, prompt_content), tenant=tenant)


def delete_policy(c, tenant, pid):
    return c.request("DELETE", f"{P_POLICY}/{_uid(pid)}", tenant=tenant)


# ── bulk add / remove across tenants ─────────────────────────────────────────

def check_bulk(action, tenants, user):
    if action not in ("add", "remove"):
        raise bad("Action must be add or remove.")
    if not tenants:
        raise bad("Pick at least one tenant.")
    if len(tenants) > BULK_MAX_TENANTS:
        raise bad(f"At most {BULK_MAX_TENANTS} tenants in one run.")
    seen, clean = set(), []
    for t in tenants:
        tid = check_tenant((t or {}).get("id"))
        if not tid:
            raise bad("Every tenant needs an id.")
        if tid not in seen:
            seen.add(tid)
            clean.append({"id": tid, "name": str((t or {}).get("name") or tid)[:200]})
    user = user or {}
    u = {"email": check_email(user.get("email"))}
    if action == "add":
        u.update(name=check_name(user.get("name")), role=check_role(user.get("role")), send_invite=bool(user.get("send_invite")))
    return clean, u


def bulk(c, action, tenants, user, dry_run=True, workers=BULK_WORKERS, on_event=None, audit=None):
    """Run one action in every tenant, `workers` at a time. A failure in one tenant never stops the others.

    Dry run (read-only lookups): add → 'exists' | 'will_create'; remove → 'found' | 'absent'.
    Run: add → 'created' | 'exists'; remove → 'removed' | 'absent'; any error → 'failed' with the message.
    on_event(dict) gets {'tenant','name','state'[,'message','status']} as each tenant starts and finishes.
    audit(tenant, name, action, target, status, result, payload) is called for every write attempted."""
    tenants, u = check_bulk(action, tenants, user)
    lock = threading.Lock()
    results = []

    def emit(ev):
        if on_event:
            with lock:
                on_event(ev)

    def one(t):
        tid, name = t["id"], t["name"]
        emit({"tenant": tid, "name": name, "state": "running"})
        res = {"tenant": tid, "name": name, "email": u["email"]}
        try:
            if action == "add":
                if dry_run:
                    found = find_user(c, tid, u["email"])
                    res.update(state="exists" if found else "will_create", message=(f"Already there as {', '.join(found.get('roles') or [])}" if found else ""))
                else:
                    status, data, outcome = create_user(c, tid, u["email"], u["name"], u["role"], u["send_invite"])
                    res.update(state=outcome, status=status, message="" if outcome == "created" else "Already in this tenant; left unchanged")
                    if audit:
                        audit(tid, name, "user.create", u["email"], status, outcome, {"email": u["email"], "role": u["role"]})
            else:
                found = find_user(c, tid, u["email"])
                if not found:
                    res.update(state="absent", message="Not in this tenant")
                elif dry_run:
                    res.update(state="found", message=f"Found as {', '.join(found.get('roles') or [])}")
                else:
                    status, _ = delete_user(c, tid, found["id"], found.get("email") or u["email"])
                    res.update(state="removed", status=status, message="")
                    if audit:
                        audit(tid, name, "user.delete", u["email"], status, "removed", {"email": u["email"]})
        except PromptError as exc:
            res.update(state="failed", status=exc.status, message=exc.message)
            if audit and not dry_run:
                audit(tid, name, "user.create" if action == "add" else "user.delete", u["email"], exc.status, f"failed: {exc.message}", {"email": u["email"]})
        except Exception as exc:   # never let one tenant stop the run
            res.update(state="failed", status=0, message=f"Unexpected error: {exc.__class__.__name__}")
        emit(res)
        with lock:
            results.append(res)
        return res

    with ThreadPoolExecutor(max_workers=max(1, min(int(workers or BULK_WORKERS), BULK_WORKERS))) as pool:
        list(pool.map(one, tenants))
    order = {t["id"]: i for i, t in enumerate(tenants)}
    results.sort(key=lambda r: order[r["tenant"]])
    counts = {}
    for r in results:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    return {"action": action, "dry_run": dry_run, "email": u["email"], "results": results, "counts": counts}
