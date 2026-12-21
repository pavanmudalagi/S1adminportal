"""The release workflow for one (OS, version), as resumable steps.

  prepare():  resolve → download + verify → upload to OneDrive + share link → check Jira for duplicates → drafts
              (status queued → downloaded → verified → uploaded → drafted). Nothing is created in Jira here.
  approve():  EDR issue → LWT issue → link LWT blocks EDR → ITSM request → link ITSM blocks EDR → comment on EDR
              (status approved → created). Runs only after a person clicks Approve.

Every step stores its result before the next starts, so retry() continues from the failed step: a release whose
upload worked is never downloaded or uploaded again, and a ticket key that was stored is never created again.
If a create may have happened but its answer was lost, the resumed run finds the ticket by its exact summary and
uses it instead of making a second one."""
import logging
import os
import shutil

from . import config as cfgmod
from .jira import adf_to_text, bullets, doc, para, text
from .s1_packages import HashMismatch, ReleaseError, download, find_packages
from .store import DuplicateRelease, now

log = logging.getLogger("s1am.release")
PREPARE_STEPS = ("resolve", "download", "upload", "draft")
CREATE_STEPS = ("create_edr", "create_lwt", "link_lwt", "create_itsm", "link_itsm", "comment")


class Deps:
    """What the workflow talks to. The web app builds the real ones; tests pass fakes."""
    def __init__(self, s1, graph, jira, rules, settings, work_dir, progress=None, http=None, sleep=None):
        self.s1, self.graph, self.jira, self.rules, self.settings = s1, graph, jira, rules, settings
        self.work_dir, self.progress = work_dir, progress or (lambda **k: None)
        self.http, self.sleep = http, sleep


def _clean(msg):
    """Error text without any secret value in it (they should never be there; this makes sure)."""
    msg = str(msg)
    for name in cfgmod.SECRET_NAMES:
        v = os.environ.get(name, "")
        if v and len(v) >= 6:
            msg = msg.replace(v, "[redacted]")
    return msg[:1000]


def os_rule(rules, os_type):
    r = (rules.get("os") or {}).get(os_type)
    if not r:
        raise ReleaseError(f"The rules table has no entry for '{os_type}'. Add it to release_rules.json.")
    return r


def summary(rules, os_type, version):
    r = os_rule(rules, os_type)
    tpl = rules.get("summary_template") or "Agent {os_name} - {version}"
    return tpl.format(os=r["label"], os_name=r.get("title_name") or r["label"], version=version)


def _issue_conf(rules, project, default_type):
    """Issue type and extra fields for one project (rules["jira_issues"]); keys starting with _ are notes."""
    c = (rules.get("jira_issues") or {}).get(project) or {}
    return c.get("issue_type") or default_type, {k: v for k, v in (c.get("fields") or {}).items() if not k.startswith("_")}


def folder_path(rules, settings, os_type, version):
    return rules["path_template"].format(base=settings["graph"]["base_path"], version=version,
                                         os=os_rule(rules, os_type)["label"]).strip("/")


def start(store, console, os_type, version, actor):
    """A new release row. An existing failed release is resumed instead; any other existing one is a duplicate."""
    found = store.find(os_type, version)
    if found:
        if found["status"] == "failed":
            return found["id"], True
        raise DuplicateRelease(found)
    rid = store.create(console, os_type, version, actor)
    store.audit(actor, store.get(rid), "publish", "started")
    return rid, False


# ── prepare: S1 → disk → OneDrive → drafts ──────────────────────────────────
def prepare(store, rid, deps):
    row = store.get(rid)
    step = "resolve"
    try:
        store.update(rid, attempts=(row["attempts"] or 0) + 1, error=None, failed_step=None)
        rule = os_rule(deps.rules, row["os"])
        files = row["files"]
        if not files:
            deps.progress(phase="Finding the package on the Staging console")
            files = find_packages(deps.s1, row["os"], row["version"], rule["files"])
            store.update(rid, files=files)

        step = "download"
        work = os.path.join(deps.work_dir, str(rid))
        for f in files:
            if f.get("uploaded"):
                continue
            if f.get("verified") and f.get("local_path") and os.path.exists(f["local_path"]):
                continue
            deps.progress(phase="Downloading from SentinelOne", file=f["file_name"], done=0, total=f.get("size") or 0)
            kw = {k: v for k, v in (("http", deps.http), ("sleep", deps.sleep)) if v}
            got = download(deps.s1, f, work, progress=lambda d, t, n=f["file_name"]: deps.progress(phase="Downloading from SentinelOne", file=n, done=d, total=t), **kw)
            f.update(got, verified=True)
            store.update(rid, files=files, status="downloaded")
        store.update(rid, files=files, status="verified", verified_at=row.get("verified_at") or now())

        step = "upload"
        g, folder = deps.graph, folder_path(deps.rules, deps.settings, row["os"], row["version"])
        if g.drive_id is None:
            gs = deps.settings["graph"]
            g.resolve_drive(gs["site"], gs["drive"], gs["drive_id"])
        folder_item = g.ensure_folder(folder)
        for f in files:
            if f.get("uploaded"):
                continue
            remote = f"{folder}/{f['file_name']}"
            item = g.same_file(remote, f["quickxor"], f["size"], sha256=f["sha256"])
            f["upload_skipped"] = bool(item)
            if not item:
                deps.progress(phase="Uploading to OneDrive", file=f["file_name"], done=0, total=f["size"])
                kw = {"sha256": f["sha256"]} if getattr(g, "is_local", False) else {}
                item = g.upload(f["local_path"], remote, progress=lambda d, t, n=f["file_name"]: deps.progress(phase="Uploading to OneDrive", file=n, done=d, total=t), **kw)
            f.update(remote_path=remote, item_id=item["id"], link=g.share_link(item["id"]), uploaded=True,
                     synced_folder=bool(getattr(g, "is_local", False)))
            _remove(f.get("local_path"))
            f["local_path"] = None
            store.update(rid, files=files)
        folder_link = row.get("folder_link") or g.share_link(folder_item["id"])
        store.update(rid, files=files, folder_path=folder, folder_link=folder_link, status="uploaded", uploaded_at=now())
        shutil.rmtree(work, ignore_errors=True)

        step = "draft"
        deps.progress(phase="Checking Jira for existing tickets")
        row = store.get(rid)
        js = deps.settings["jira"]
        summ = summary(deps.rules, row["os"], row["version"])
        dups = [k for p in (js["edr_project"], js["lwt_project"]) for k in deps.jira.find_by_summary(p, summ)]
        drafts = build_drafts(row, deps.rules, deps.settings)
        store.update(rid, drafts=drafts, duplicates=dups, status="drafted", drafted_at=now())
        store.audit(row["requested_by"], row, "drafted", f"files={len(files)} duplicates={','.join(dups) or '-'}")
        deps.progress(phase="Ready for approval")
        return store.get(rid)
    except Exception as exc:
        msg = _clean(exc if isinstance(exc, ReleaseError) else f"{exc.__class__.__name__}: {exc}")
        if not isinstance(exc, ReleaseError):
            log.exception("release %s failed at %s", rid, step)
        store.update(rid, status="failed", failed_step=step, error=msg)
        store.audit(row["requested_by"], row, f"failed:{step}", msg)
        if isinstance(exc, HashMismatch):
            # nothing of a bad file is kept: start the files again on the next try
            store.update(rid, files=[])
        return store.get(rid)


def _remove(path):
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


# ── drafts ─────────────────────────────────────────────────────────────────
def build_drafts(row, rules, settings):
    rule, js = os_rule(rules, row["os"]), settings["jira"]
    summ = summary(rules, row["os"], row["version"])
    files = row["files"]
    dest = rule["destinations"]
    file_items = [[text(f["file_name"], bold=True), f" ({f['size']:,} bytes) SHA-256: {f['sha256']}"] for f in files]
    link_items = [[text(f["file_name"], link=f["link"])] if f.get("link") else [f"{f['file_name']}"] for f in files]
    synced = any(f.get("synced_folder") for f in files)
    desc = doc(
        para(text("Version: ", bold=True), row["version"]),
        para(text("OS: ", bold=True), rule["label"]),
        para(text("Files", bold=True)), bullets(file_items),
        para(text("OneDrive folder: ", bold=True), text(row["folder_path"] or "", link=row.get("folder_link"))),
        bullets(link_items),
        para(text("Upload destinations", bold=True)), bullets(dest),
        *([para("The files are in the OneDrive folder above (copied into the synced folder; OneDrive uploads them).")] if synced else []),
        para(f"Source: SentinelOne Staging console ({row['console']}), Global scope. Each file's hash was checked against SentinelOne's SHA-1."),
    )
    request_text = (f"Please upload the SentinelOne {rule['label']} agent {row['version']} to: " + "; ".join(dest) + ".\n\n" + adf_to_text(desc))
    values = {"summary": summ, "description_text": request_text, "version": row["version"], "os": rule["label"],
              "os_name": rule.get("title_name") or rule["label"],
              "destinations": "; ".join(dest), "folder_link": row.get("folder_link") or ""}
    fields = {k: v.format(**values) if isinstance(v, str) else v for k, v in rules.get("jsm_fields", {}).items() if not k.startswith("_")}
    edr_type, edr_fields = _issue_conf(rules, js["edr_project"], js["issue_type"])
    lwt_type, lwt_fields = _issue_conf(rules, js["lwt_project"], js["issue_type"])
    return {
        "summary": summ,
        "edr": {"project": js["edr_project"], "issue_type": edr_type, "fields": edr_fields, "summary": summ, "description": desc, "text": adf_to_text(desc)},
        "lwt": {"project": js["lwt_project"], "issue_type": lwt_type, "fields": lwt_fields, "summary": summ, "description": desc, "text": adf_to_text(desc)},
        "itsm": {"service_desk_id": js["service_desk_id"], "request_type_id": js["request_type_id"], "fields": fields, "destinations": dest},
        "link_type": js["link_type"], "labels": js["labels"],
    }


# ── approve: create the tickets ─────────────────────────────────────────────
def approve(store, rid, deps, actor):
    row = store.get(rid)
    resuming = row["status"] == "failed" and row.get("failed_step") in CREATE_STEPS
    if row["status"] not in ("drafted", "approved") and not resuming:
        raise ReleaseError(f"This release is '{row['status']}'; only a drafted release can be approved.")
    mine = {row.get("edr_key"), row.get("lwt_key"), row.get("itsm_key")} - {None, ""}
    js, d = deps.settings["jira"], row["drafts"]
    if not resuming and not mine:
        dups = [k for p in (js["edr_project"], js["lwt_project"]) for k in deps.jira.find_by_summary(p, d["summary"])]
        if dups:
            store.update(rid, duplicates=dups)
            raise ReleaseError(f"Tickets for this release already exist in Jira: {', '.join(dups)}. Nothing was created.")
    store.update(rid, status="approved", approved_by=row.get("approved_by") or actor, approved_at=row.get("approved_at") or now(),
                 error=None, failed_step=None)
    store.audit(actor, row, "approved", "")
    step = "create_edr"
    try:
        def issue(key_field, part, step_name):
            nonlocal row
            if row.get(key_field):
                return row[key_field]
            key = None
            if resuming:      # a create that may have gone through before the failure: use it, do not make another
                found = deps.jira.find_by_summary(d[part]["project"], d[part]["summary"])
                key = found[-1] if found else None
            key = key or deps.jira.create_issue(d[part]["project"], d[part]["issue_type"], d[part]["summary"], d[part]["description"],
                                                d.get("labels"), d[part].get("fields"))
            row = store.update(rid, **{key_field: key})
            store.audit(actor, row, step_name, key, d[part])
            return key

        edr = issue("edr_key", "edr", "create_edr")
        step = "create_lwt"
        lwt = issue("lwt_key", "lwt", "create_lwt")
        step = "link_lwt"
        if not row.get("lwt_linked"):
            deps.jira.link_blocks(d["link_type"], lwt, edr)
            row = store.update(rid, lwt_linked=1)
            store.audit(actor, row, "link", f"{lwt} {d['link_type']} {edr}")
        step = "create_itsm"
        if not row.get("itsm_key"):
            it = d["itsm"]
            key = deps.jira.create_request(it["service_desk_id"], it["request_type_id"], it["fields"])
            row = store.update(rid, itsm_key=key)
            store.audit(actor, row, "create_itsm", key, it["fields"])
        step = "link_itsm"
        if not row.get("itsm_linked"):
            deps.jira.link_blocks(d["link_type"], row["itsm_key"], edr)
            row = store.update(rid, itsm_linked=1)
            store.audit(actor, row, "link", f"{row['itsm_key']} {d['link_type']} {edr}")
        step = "comment"
        if not row.get("commented"):
            deps.jira.comment(edr, doc(para("Dependency tickets for this release:"),
                                       bullets([[text("LWT: ", bold=True), row["lwt_key"]], [text("ITSM request: ", bold=True), row["itsm_key"]]])))
            row = store.update(rid, commented=1)
            store.audit(actor, row, "comment", edr)
        row = store.update(rid, status="created", finished_at=now())
        store.audit(actor, row, "created", f"EDR {row['edr_key']}, LWT {row['lwt_key']}, ITSM {row['itsm_key']}")
        return row
    except Exception as exc:
        msg = _clean(exc if isinstance(exc, ReleaseError) else f"{exc.__class__.__name__}: {exc}")
        if not isinstance(exc, ReleaseError):
            log.exception("release %s failed at %s", rid, step)
        row = store.update(rid, status="failed", failed_step=step, error=msg)
        store.audit(actor, row, f"failed:{step}", msg)
        return row


def retry(store, rid, deps, actor):
    """Continue a failed release from the step that failed."""
    row = store.get(rid)
    if row["status"] != "failed":
        raise ReleaseError(f"Only a failed release can be retried (this one is '{row['status']}').")
    if row.get("failed_step") in CREATE_STEPS:
        return approve(store, rid, deps, actor)
    return prepare(store, rid, deps)
