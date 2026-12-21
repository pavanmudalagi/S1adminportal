"""Jira Cloud (REST v3) and Jira Service Management for the release publisher.

Basic auth with JIRA_EMAIL + JIRA_API_TOKEN. Descriptions and comments are Atlassian Document Format; a JSM request
takes plain text. Reads retry on 429/5xx (honouring Retry-After). A create is retried only on 429 (the request was
refused, so nothing was made); any other failure is reported, and the workflow's resume searches before creating
again, so a ticket is never made twice. Nothing here logs the token."""
import time

import requests

from .s1_packages import ReleaseError

TRIES = 5
MAX_WAIT = 60


# ── Atlassian Document Format ──
def text(t, link=None, bold=False):
    node = {"type": "text", "text": str(t)}
    marks = ([{"type": "link", "attrs": {"href": link}}] if link else []) + ([{"type": "strong"}] if bold else [])
    if marks:
        node["marks"] = marks
    return node


def para(*parts):
    return {"type": "paragraph", "content": [p if isinstance(p, dict) else text(p) for p in parts]}


def bullets(items):
    return {"type": "bulletList", "content": [{"type": "listItem", "content": [i if isinstance(i, dict) and i.get("type") == "paragraph" else para(*(i if isinstance(i, (list, tuple)) else [i]))]} for i in items]}


def doc(*blocks):
    return {"type": "doc", "version": 1, "content": list(blocks)}


def adf_to_text(node):
    """Plain text of an ADF document (for the preview and for JSM, which takes text)."""
    if isinstance(node, list):
        return "".join(adf_to_text(n) for n in node)
    t = node.get("type")
    if t == "text":
        link = next((m["attrs"]["href"] for m in node.get("marks") or [] if m.get("type") == "link"), None)
        return node["text"] + (f" ({link})" if link and link != node["text"] else "")
    inner = adf_to_text(node.get("content") or [])
    if t == "paragraph":
        return inner + "\n"
    if t == "listItem":
        return "- " + inner
    return inner


class Jira:
    def __init__(self, base_url, email, token, http=requests, sleep=time.sleep):
        if not (base_url and email and token):
            raise ReleaseError("Jira is not configured: set [jira] base_url, and JIRA_EMAIL and JIRA_API_TOKEN.")
        self.base, self.auth, self.http, self.sleep = base_url.rstrip("/"), (email, token), http, sleep

    def _req(self, method, path, retry_server=True, **kw):
        for attempt in range(1, TRIES + 1):
            try:
                r = self.http.request(method, self.base + path, auth=self.auth, timeout=(10, 60),
                                      headers={"Accept": "application/json", "Content-Type": "application/json"}, **kw)
            except (requests.Timeout, requests.ConnectionError) as exc:
                if method == "GET" and attempt < TRIES:
                    self.sleep(2 ** attempt); continue
                raise ReleaseError(f"Could not reach Jira ({method} {path.split('?')[0]}). Nothing is retried automatically; "
                                   "use Retry, which checks Jira before creating anything.") from exc
            retryable = r.status_code == 429 or (retry_server and r.status_code >= 500)
            if retryable and attempt < TRIES:
                try:
                    wait = float(r.headers.get("Retry-After"))
                except (TypeError, ValueError):
                    wait = 2 ** attempt
                self.sleep(min(MAX_WAIT, max(1.0, wait)))
                continue
            return r
        return r

    @staticmethod
    def _fail(r, what):
        try:
            j = r.json()
            msg = "; ".join(j.get("errorMessages") or []) or "; ".join(f"{k}: {v}" for k, v in (j.get("errors") or {}).items()) or str(j)[:200]
        except ValueError:
            msg = r.text[:200]
        hint = " Check JIRA_EMAIL / JIRA_API_TOKEN and that this user can create issues there." if r.status_code in (401, 403) else ""
        return ReleaseError(f"Jira {what} failed (HTTP {r.status_code}): {msg}.{hint}")

    def search(self, jql, fields=("summary", "status")):
        r = self._req("POST", "/rest/api/3/search/jql", json={"jql": jql, "fields": list(fields), "maxResults": 20})
        if r.status_code != 200:
            raise self._fail(r, "search")
        return r.json().get("issues") or []

    def find_by_summary(self, project, summary):
        """Issues in project whose summary is exactly this text."""
        esc = summary.replace("\\", "\\\\").replace('"', '\\"')
        hits = self.search(f'project = "{project}" AND summary ~ "\\"{esc}\\"" ORDER BY created ASC')
        return [i["key"] for i in hits if ((i.get("fields") or {}).get("summary") or "").strip() == summary.strip()]

    def create_issue(self, project, issue_type, summary, description, labels=None, extra=None):
        """extra: more fields from the rules table, e.g. a required Work Classification or the parent epic."""
        fields = {**(extra or {}), "project": {"key": project}, "issuetype": {"name": issue_type}, "summary": summary, "description": description}
        if labels:
            fields["labels"] = labels
        r = self._req("POST", "/rest/api/3/issue", retry_server=False, json={"fields": fields})
        if r.status_code not in (200, 201):
            raise self._fail(r, f"creating the {project} issue")
        return r.json()["key"]

    def create_request(self, service_desk_id, request_type_id, field_values):
        r = self._req("POST", "/rest/servicedeskapi/request", retry_server=False,
                      json={"serviceDeskId": str(service_desk_id), "requestTypeId": str(request_type_id), "requestFieldValues": field_values})
        if r.status_code not in (200, 201):
            raise self._fail(r, "creating the ITSM request")
        return r.json()["issueKey"]

    def link_blocks(self, link_type, blocker, blocked):
        """Make `blocker` <link_type> `blocked` (e.g. LWT-1 blocks EDR-1), then read it back; if Jira stored it the other
        way round, swap it. Returns the link id."""
        def make(inward, outward):
            r = self._req("POST", "/rest/api/3/issueLink", retry_server=False,
                          json={"type": {"name": link_type}, "inwardIssue": {"key": inward}, "outwardIssue": {"key": outward}})
            if r.status_code not in (200, 201):
                raise self._fail(r, f"linking {blocker} to {blocked}")
        link = self._link_on(blocked, blocker, link_type)       # already linked (a resumed run)?
        if not link:
            make(blocker, blocked)
            link = self._link_on(blocked, blocker, link_type)
        if link and link["side"] == "outward":       # stored as "blocked blocks blocker": the wrong way round
            r = self._req("DELETE", f"/rest/api/3/issueLink/{link['id']}")
            if r.status_code not in (200, 204):
                raise self._fail(r, "fixing the link direction")
            make(blocked, blocker)
            link = self._link_on(blocked, blocker, link_type)
        if not link:
            raise ReleaseError(f"Jira accepted the link {blocker} → {blocked} but it does not show on {blocked}.")
        return link["id"]

    def _link_on(self, key, other, link_type):
        """The link between key and other as seen from key: side 'inward' means key <inward text> other (is blocked by)."""
        r = self._req("GET", f"/rest/api/3/issue/{key}?fields=issuelinks")
        if r.status_code != 200:
            raise self._fail(r, f"reading the links of {key}")
        for l in (r.json().get("fields") or {}).get("issuelinks") or []:
            if (l.get("type") or {}).get("name", "").lower() != link_type.lower():
                continue
            if (l.get("inwardIssue") or {}).get("key") == other:
                return {"id": l["id"], "side": "inward"}
            if (l.get("outwardIssue") or {}).get("key") == other:
                return {"id": l["id"], "side": "outward"}
        return None

    def comment(self, key, body):
        r = self._req("POST", f"/rest/api/3/issue/{key}/comment", retry_server=False, json={"body": body})
        if r.status_code not in (200, 201):
            raise self._fail(r, f"commenting on {key}")
        return r.json().get("id")
