"""Connecting the release publisher to Jira and OneDrive from the web UI: check what was entered, then save it.

Checks against Jira are read-only. The OneDrive check is read-only too, unless "check write access" is asked for: then
it creates one empty folder under the base path and deletes it again. Secrets are taken from the request for the
check (or from what is saved, when the field is left empty), and are never returned or written anywhere but
~/.config/s1am/.env (config.save_secrets)."""
import base64
import re
import time
from urllib.parse import parse_qs, unquote, urlparse

from .graph import Graph
from .jira import Jira
from .s1_packages import ReleaseError

GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
SKIP_REQUIRED = {"summary", "project", "issuetype", "description", "reporter", "requestType"}


def _ok(name, detail=""):
    return {"name": name, "status": "ok", "detail": detail}


def _warn(name, detail):
    return {"name": name, "status": "warn", "detail": detail}


def _fail(name, detail):
    return {"name": name, "status": "fail", "detail": detail}


# ── validation ───────────────────────────────────────────────────────────────
def check_jira_input(v):
    base = (v.get("base_url") or "").strip().rstrip("/")
    u = urlparse(base)
    if u.scheme != "https" or not u.hostname or u.path not in ("", "/") or u.query:
        raise ValueError("Jira site: an https address such as https://n-able.atlassian.net")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", (v.get("email") or "").strip()):
        raise ValueError("Enter the email of the Jira account that creates the tickets.")
    for k in ("edr_project", "lwt_project"):
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,19}", (v.get(k) or "").strip()):
            raise ValueError(f"{k.replace('_', ' ').upper()}: a Jira project key such as EDR")
    for k in ("service_desk_id", "request_type_id"):
        if not re.fullmatch(r"\d{1,9}", str(v.get(k) or "").strip()):
            raise ValueError(f"{k.replace('_', ' ')}: a number")
    if not (v.get("link_type") or "").strip():
        raise ValueError("Link type: for example Blocks")
    return base


def check_graph_input(v):
    for k, what in (("tenant_id", "Tenant (directory) ID"), ("client_id", "Application (client) ID")):
        val = (v.get(k) or "").strip()
        if not (GUID.fullmatch(val) or (k == "tenant_id" and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", val))):
            raise ValueError(f"{what}: a GUID such as 00000000-0000-0000-0000-000000000000")
    bp = (v.get("base_path") or "").strip().strip("/")
    if ".." in bp.split("/") or "\\" in bp:
        raise ValueError("Base folder: a folder path such as SentinelOne/Agent releases")


# ── Jira ─────────────────────────────────────────────────────────────────────
def jira_check(v, token, rules, http=None):
    """Read-only checks: who the token is, the two projects, issue types and required fields, the link type, and the
    JSM request type with its required fields. Returns a list of {name, status, detail}."""
    base = check_jira_input(v)
    kw = {"http": http} if http else {}
    j = Jira(base, v["email"].strip(), token, **kw)
    out = []
    r = j._req("GET", "/rest/api/3/myself")
    if r.status_code != 200:
        return [_fail("Sign in", j._fail(r, "sign-in").args[0])]
    me = r.json()
    out.append(_ok("Sign in", f"Signed in as {me.get('displayName') or me.get('emailAddress') or 'the token user'}."))
    issues = rules.get("jira_issues") or {}
    for pkey in (v["edr_project"].strip(), v["lwt_project"].strip()):
        conf = issues.get(pkey) or {}
        want_type = conf.get("issue_type") or (v.get("issue_type") or "Task")
        r = j._req("GET", f"/rest/api/3/issue/createmeta/{pkey}/issuetypes?maxResults=100")
        if r.status_code != 200:
            out.append(_fail(f"Project {pkey}", j._fail(r, f"reading project {pkey}").args[0])); continue
        types = {t["name"]: t["id"] for t in (r.json().get("issueTypes") or r.json().get("values") or [])}
        if want_type not in types:
            out.append(_fail(f"Project {pkey}", f"This user cannot create a {want_type} in {pkey}. Types available: {', '.join(sorted(types)) or 'none'}."))
            continue
        r = j._req("GET", f"/rest/api/3/issue/createmeta/{pkey}/issuetypes/{types[want_type]}?maxResults=200")
        fields = (r.json().get("fields") or r.json().get("values") or []) if r.status_code == 200 else []
        set_by_rules = set((conf.get("fields") or {}).keys())
        missing = [f.get("name") or f.get("fieldId") for f in fields
                   if f.get("required") and not f.get("hasDefaultValue") and (f.get("fieldId") or f.get("key")) not in SKIP_REQUIRED | set_by_rules]
        if missing:
            out.append(_warn(f"Project {pkey}", f"{want_type} can be created, but these required fields are not set by the rules table: {', '.join(missing)}."))
        else:
            out.append(_ok(f"Project {pkey}", f"{want_type} can be created; every required field is covered."))
    r = j._req("GET", "/rest/api/3/issueLinkType")
    names = [t.get("name") for t in (r.json().get("issueLinkTypes") or [])] if r.status_code == 200 else []
    lt = v["link_type"].strip()
    out.append(_ok("Link type", f"{lt} exists.") if lt in names else _fail("Link type", f"No link type called {lt}. Some that exist: {', '.join(names[:8])}."))
    sd, rt = str(v["service_desk_id"]).strip(), str(v["request_type_id"]).strip()
    r = j._req("GET", f"/rest/servicedeskapi/servicedesk/{sd}/requesttype/{rt}")
    if r.status_code != 200:
        out.append(_fail("ITSM request type", j._fail(r, f"reading request type {rt} on service desk {sd}").args[0]))
    else:
        name = r.json().get("name") or rt
        r = j._req("GET", f"/rest/servicedeskapi/servicedesk/{sd}/requesttype/{rt}/field")
        req = [f for f in (r.json().get("requestTypeFields") or []) if f.get("required")] if r.status_code == 200 else []
        mapped = {k for k in (rules.get("jsm_fields") or {}) if not k.startswith("_")}
        gap = [f.get("name") or f.get("fieldId") for f in req if f.get("fieldId") not in mapped]
        out.append(_warn("ITSM request type", f"{name}: required fields not filled by the rules table: {', '.join(gap)}.") if gap
                   else _ok("ITSM request type", f"{name} (service desk {sd}); every required field is covered."))
    return out


# ── OneDrive / SharePoint ───────────────────────────────────────────────────
def _share_id(url):
    return "u!" + base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")


def resolve_folder_url(g, url):
    """{drive_id, base_path, site, drive} from a pasted folder address or sharing link."""
    u = urlparse(url.strip())
    if u.scheme != "https" or not (u.hostname or "").endswith(".sharepoint.com"):
        raise ReleaseError("Paste a OneDrive or SharePoint folder address (https://….sharepoint.com/…).")
    if re.match(r"^/:[a-z]:/", u.path):                         # a sharing link
        r = g._req("GET", f"/shares/{_share_id(url.strip())}/driveItem")
        if r.status_code != 200:
            raise g._fail(r, "opening the sharing link")
        it = r.json()
        parent = (it.get("parentReference") or {})
        ppath = unquote(parent.get("path", "")).split("root:", 1)[-1].strip("/")
        return {"drive_id": parent.get("driveId"), "base_path": f"{ppath}/{it.get('name')}".strip("/"), "site": "", "drive": ""}
    path = unquote(parse_qs(u.query).get("id", [u.path])[0])     # "Forms/AllItems.aspx?id=/sites/X/Shared Documents/A"
    m = re.match(r"^(/(?:sites|teams|personal)/[^/]+)(/.*)?$", path)
    if not m:
        raise ReleaseError("The address must contain /sites/…, /teams/… or /personal/….")
    site = f"{u.hostname}:{m.group(1)}"
    r = g._req("GET", f"/sites/{site}")
    if r.status_code != 200:
        raise g._fail(r, f"opening the site {m.group(1)}")
    r = g._req("GET", f"/sites/{r.json()['id']}/drives")
    if r.status_code != 200:
        raise g._fail(r, "listing the document libraries")
    for d in r.json().get("value") or []:
        lib = unquote(urlparse(d.get("webUrl", "")).path).rstrip("/")
        if lib and (path == lib or path.startswith(lib + "/")):
            return {"drive_id": d["id"], "base_path": path[len(lib):].strip("/"), "site": site, "drive": d.get("name", "")}
    raise ReleaseError("That address is not inside one of the site's document libraries.")


def graph_check(v, secret, write=False, token_provider=None, http=None, sleep=None):
    """Sign in, find the library and the base folder, and (only if write=True) create and delete a test folder.
    Returns (checks, resolved) where resolved holds drive_id/site/drive/base_path to save."""
    check_graph_input(v)
    if token_provider is None:
        from .graph import msal_token_provider
        token_provider = msal_token_provider(v["tenant_id"].strip(), v["client_id"].strip(), secret)
    kw = {k: x for k, x in (("http", http), ("sleep", sleep)) if x}
    g = Graph(token_provider, **kw)
    out, resolved = [], {"site": (v.get("site") or "").strip(), "drive": (v.get("drive") or "Documents").strip(),
                         "drive_id": (v.get("drive_id") or "").strip(), "base_path": (v.get("base_path") or "").strip().strip("/")}
    try:
        token_provider()
        out.append(_ok("Sign in", "The app signed in to Microsoft."))
    except ReleaseError as exc:
        return [_fail("Sign in", str(exc))], resolved
    except Exception as exc:      # msal: an unknown tenant, a malformed authority, no network
        return [_fail("Sign in", f"Microsoft sign-in failed ({exc.__class__.__name__}). Check the tenant ID and the network.")], resolved
    try:
        if (v.get("folder_url") or "").strip():
            got = resolve_folder_url(g, v["folder_url"])
            resolved.update({k: x for k, x in got.items() if x})
            if got["base_path"]:
                resolved["base_path"] = got["base_path"]
            g.drive_id = resolved["drive_id"]
        else:
            if not (resolved["site"] or resolved["drive_id"]):
                return out + [_fail("Library", "Paste the folder address, or fill in the site.")], resolved
            g.resolve_drive(resolved["site"], resolved["drive"], resolved["drive_id"])
            resolved["drive_id"] = g.drive_id
        out.append(_ok("Library", f"Found the document library{(' ' + resolved['drive']) if resolved['drive'] else ''}."))
        if not resolved["base_path"]:
            return out + [_fail("Base folder", "Choose the folder the releases go in.")], resolved
        it = g.item(resolved["base_path"])
        out.append(_ok("Base folder", f"{resolved['base_path']} exists.") if it and "folder" in it
                   else _warn("Base folder", f"{resolved['base_path']} does not exist yet; it is created on the first publish."))
        if write:
            name = f"{resolved['base_path']}/s1am-write-check-{int(time.time())}"
            folder = g.ensure_folder(name)
            g.delete_item(folder["id"])
            out.append(_ok("Write access", "Created and deleted a test folder: the app can upload here."))
    except ReleaseError as exc:
        out.append(_fail("OneDrive", str(exc)))
    return out, resolved


# ── a synced OneDrive folder on this computer (no Entra app) ────────────────
WRITE_CHECK_NAME = "s1am write check.txt"


def local_check(v, write=False):
    """Checks for the synced-folder mode. Only write=True writes anything: one visible text file, left in place
    (overwritten by the next check) so the user can see it reach OneDrive on the web."""
    import os as _os
    from pathlib import Path
    from .local_drive import inside_onedrive, onedrive_roots
    raw = (v.get("local_path") or "").strip()
    if not raw:
        raise ValueError("Choose the folder inside your OneDrive folder that the releases go in.")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        raise ValueError("Give the full path of the folder, for example ~/Library/CloudStorage/OneDrive-…/SentinelOne/Agent releases")
    out = []
    existing = p
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    if p.is_dir():
        out.append(_ok("Folder", f"{p} exists."))
    elif existing.is_dir() and existing != Path(existing.anchor):
        new = p.relative_to(existing)
        out.append(_warn("Folder", f"{new} does not exist yet in {existing}; it is created on the first publish."))
    else:
        return [_fail("Folder", f"Nothing of {p} exists. Is OneDrive running and signed in?")]
    out.append(_ok("OneDrive", "The folder is inside a OneDrive folder this computer syncs.") if inside_onedrive(p)
               else _warn("OneDrive", "This folder is not inside a OneDrive folder this computer syncs, so the files would not reach OneDrive. "
                          "OneDrive folders here: " + (", ".join(str(r) for r in onedrive_roots()) or "none found")))
    target = p if p.is_dir() else existing
    out.append(_ok("Write access", "This user can write there.") if _os.access(target, _os.W_OK) else _fail("Write access", f"Cannot write to {target}."))
    link = (v.get("share_link") or "").strip()
    host = (urlparse(link).hostname or "").lower()
    if not link:
        out.append(_fail("Sharing link", "Paste the folder's sharing link (in OneDrive: Share › Copy link, people in your organisation, can view)."))
    elif urlparse(link).scheme != "https" or not (host.endswith(".sharepoint.com") or host == "1drv.ms"):
        out.append(_fail("Sharing link", "The link should be a OneDrive or SharePoint address (https://….sharepoint.com/…)."))
    else:
        out.append(_ok("Sharing link", "The tickets will carry this link to the folder."))
    if write and not any(c["status"] == "fail" for c in out):
        try:
            p.mkdir(parents=True, exist_ok=True)
            probe = p / WRITE_CHECK_NAME
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            probe.write_text(f"s1am write check, {stamp}.\nSafe to delete. The next write check overwrites it.\n", encoding="utf-8")
            if probe.read_text(encoding="utf-8").find(stamp) < 0:
                raise OSError(0, "the file read back differently")
            out.append(_ok("Test file", f"Wrote {WRITE_CHECK_NAME} ({stamp}) in {p}. It should appear in OneDrive on the web "
                           "within a minute; delete it whenever you like."))
        except OSError as exc:
            out.append(_fail("Test file", f"Could not write a file there: {exc.strerror}."))
    return out
