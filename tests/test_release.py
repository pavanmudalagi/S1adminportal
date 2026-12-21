"""Agent Release Publisher: SentinelOne, Graph and Jira are all fakes here. No network, no real secrets."""
import base64
import hashlib
import json
import os

import pytest

from s1am.agent_release import config as rcfg
from s1am.agent_release import workflow as wf
from s1am.agent_release.graph import CHUNK, Graph
from s1am.agent_release.jira import Jira, adf_to_text
from s1am.agent_release.quickxor import QuickXorHash
from s1am.agent_release.s1_packages import HashMismatch, ReleaseError, download, find_packages
from s1am.agent_release.store import DuplicateRelease, Store

RULES = json.loads((rcfg.DEFAULT_RULES).read_text())
SETTINGS = {"console": "Staging",
            "graph": {"site": "contoso.sharepoint.com:/sites/IT", "drive": "Documents", "drive_id": "", "base_path": "SentinelOne/Agent releases"},
            "jira": {"base_url": "https://x.atlassian.net", "edr_project": "EDR", "lwt_project": "LWT", "issue_type": "Task",
                     "link_type": "Blocks", "service_desk_id": "7", "request_type_id": "42", "labels": []}}
BLOB = os.urandom(300_000)


def pkg(pid, os_type, version, name, data=BLOB, arch="64 bit", ext=None, scope="global", sha1=None):
    return {"id": pid, "osType": os_type, "version": version, "fileName": name, "fileSize": len(data), "scopeLevel": scope,
            "packageType": "Agent", "osArch": arch, "fileExtension": ext or os.path.splitext(name)[1], "minorVersion": "GA", "status": "ga",
            "sha1": sha1 if sha1 is not None else hashlib.sha1(data).hexdigest()}


class FakeS1:
    verify = True

    def __init__(self, packages):
        self.packages, self.calls = packages, []

    def _build_url(self, path):
        return "https://usea1-staging.sentinelone.net/web/api/v2.1/" + path

    def _headers(self):
        return {"Authorization": "ApiToken s1-SECRET-TOKEN"}

    def request(self, method, path, params=None):
        self.calls.append((method, path, params))
        return {"data": [p for p in self.packages if p["osType"] == params.get("osTypes")], "pagination": {"nextCursor": None}}


class Resp:
    def __init__(self, status=200, data=b"", headers=None, body=None):
        self.status_code, self._data, self.headers, self._body = status, data, headers or {}, body
        self.text = json.dumps(body) if body is not None else ""
        self.content = self.text.encode()

    def iter_content(self, n):
        for i in range(0, len(self._data), n):
            yield self._data[i:i + n]

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body

    def close(self):
        pass


class DownloadHTTP:
    """Serves package downloads by package id."""
    def __init__(self, files, first=None):
        self.files, self.first, self.calls = files, list(first or []), []

    def get(self, url, headers=None, stream=None, timeout=None, verify=None):
        self.calls.append((url, headers))
        if self.first:
            return self.first.pop(0)
        return Resp(200, self.files[url.rsplit("/", 1)[1]])


class FakeGraph:
    def __init__(self, existing=None):
        self.drive_id, self.uploads, self.folders, self.links, self.existing = None, [], [], [], existing or {}

    def resolve_drive(self, site, drive, drive_id):
        self.drive_id = "drv"

    def ensure_folder(self, path):
        self.folders.append(path)
        return {"id": "folder-" + path}

    def same_file(self, path, qx, size, sha256=None):
        e = self.existing.get(path)
        return e if e and e["qx"] == qx else None

    def upload(self, local, remote, progress=None):
        assert os.path.exists(local)
        self.uploads.append(remote)
        return {"id": "item-" + remote}

    def share_link(self, item_id):
        self.links.append(item_id)
        return "https://contoso.sharepoint.com/:f:/s/IT/" + item_id[-12:]


class FakeJira:
    def __init__(self, existing=None, fail_on=None):
        self.existing, self.fail_on, self.made, self.links, self.comments, self.n = existing or {}, set(fail_on or []), [], [], [], 0

    def find_by_summary(self, project, summary):
        return [k for k, (p, s) in self.existing.items() if p == project and s == summary]

    def create_issue(self, project, issue_type, summary, description, labels=None, extra=None):
        self.created = getattr(self, "created", []) + [(project, issue_type, extra)]
        if project in self.fail_on:
            self.fail_on.discard(project)
            raise ReleaseError(f"Jira creating the {project} issue failed (HTTP 500)")
        self.n += 1
        key = f"{project}-{self.n}"
        self.existing[key] = (project, summary)
        self.made.append(key)
        return key

    def create_request(self, sd, rt, fields):
        if "ITSM" in self.fail_on:
            self.fail_on.discard("ITSM")
            raise ReleaseError("Jira creating the ITSM request failed (HTTP 400)")
        self.n += 1
        self.made.append(f"ITSM-{self.n}")
        self.last_request = fields
        return f"ITSM-{self.n}"

    def link_blocks(self, link_type, blocker, blocked):
        self.links.append((blocker, link_type, blocked))
        return "1"

    def comment(self, key, body):
        self.comments.append((key, adf_to_text(body)))


@pytest.fixture
def env(tmp_path):
    store = Store(tmp_path / "releases.db")
    files = {"p1": BLOB, "p2": BLOB[::-1], "p3": BLOB[:1000]}
    s1 = FakeS1([pkg("p1", "windows", "25.1.2.3", "SentinelOneInstaller_windows_64bit_v25_1_2_3.exe", BLOB),
                 pkg("p2", "windows", "25.1.2.3", "SentinelOneInstaller_windows_64bit_v25_1_2_3.msi", BLOB[::-1]),
                 pkg("p9", "windows", "25.1.2.3", "SentinelOneInstaller_windows_32bit_v25_1_2_3.exe", BLOB, arch="32 bit"),
                 pkg("p8", "windows", "25.1.2.3", "SentinelOne_custom.exe", BLOB, scope="site"),
                 pkg("p3", "linux", "25.1.0.4", "SentinelAgent_linux_x86_64_v25_1_0_4.deb", BLOB[:1000])])
    http = DownloadHTTP(files)
    graph, jira = FakeGraph(), FakeJira()
    deps = wf.Deps(s1, graph, jira, RULES, SETTINGS, str(tmp_path / "work"), http=http, sleep=lambda s: None)
    return store, deps


def publish(store, deps, os_type="windows", version="25.1.2.3"):
    rid, _ = wf.start(store, "Staging", os_type, version, "tester")
    return wf.prepare(store, rid, deps)


# ── the happy path ──────────────────────────────────────────────────────────
def test_windows_release_end_to_end(env):
    store, deps = env
    row = publish(store, deps)
    assert row["status"] == "drafted", row["error"]
    assert [f["file_name"] for f in row["files"]] == ["SentinelOneInstaller_windows_64bit_v25_1_2_3.exe", "SentinelOneInstaller_windows_64bit_v25_1_2_3.msi"]
    assert row["files"][0]["sha256"] == hashlib.sha256(BLOB).hexdigest() and all(f["uploaded"] and not f["local_path"] for f in row["files"])
    assert deps.graph.uploads == [f"SentinelOne/Agent releases/25.1.2.3/Windows/{f['file_name']}" for f in row["files"]]
    assert deps.graph.folders == ["SentinelOne/Agent releases/25.1.2.3/Windows"]
    assert not os.path.exists(os.path.join(deps.work_dir, str(row["id"])))                    # temp files are gone
    d = row["drafts"]
    assert d["summary"] == "Agent Windows - 25.1.2.3" and d["edr"]["project"] == "EDR" and d["lwt"]["project"] == "LWT"
    assert hashlib.sha256(BLOB).hexdigest() in d["edr"]["text"] and row["folder_link"] in d["edr"]["text"]
    assert d["itsm"]["destinations"] == RULES["os"]["windows"]["destinations"] and len(d["itsm"]["destinations"]) == 2
    assert deps.jira.made == []                                                                 # nothing in Jira before Approve
    row = wf.approve(store, row["id"], deps, "approver")
    assert row["status"] == "created" and (row["edr_key"], row["lwt_key"], row["itsm_key"]) == ("EDR-1", "LWT-2", "ITSM-3")
    assert deps.jira.links == [("LWT-2", "Blocks", "EDR-1"), ("ITSM-3", "Blocks", "EDR-1")]
    assert deps.jira.comments[0][0] == "EDR-1" and "LWT-2" in deps.jira.comments[0][1] and "ITSM-3" in deps.jira.comments[0][1]
    assert row["approved_by"] == "approver" and row["requested_by"] == "tester"
    acts = [a["action"] for a in store.audit_rows(row["id"])]
    assert {"publish", "drafted", "approved", "create_edr", "create_lwt", "create_itsm", "link", "comment", "created"} <= set(acts)


def test_download_uses_global_scope_and_no_site_id(env):
    store, deps = env
    publish(store, deps)
    urls = [u for u, _ in deps.http.calls]
    assert urls == ["https://usea1-staging.sentinelone.net/web/api/v2.1/update/agent/download/p1",
                    "https://usea1-staging.sentinelone.net/web/api/v2.1/update/agent/download/p2"]       # never p8 (site) or p9 (32-bit)


# ── the cases asked for ─────────────────────────────────────────────────────
def test_hash_mismatch_aborts_before_anything_is_uploaded(env, tmp_path):
    store, deps = env
    deps.s1.packages[0]["sha1"] = "0" * 40
    row = publish(store, deps)
    assert row["status"] == "failed" and row["failed_step"] == "download" and "SHA-1" in row["error"]
    assert deps.graph.uploads == [] and deps.jira.made == []
    assert not any(n.endswith(".exe") for _, _, fs in os.walk(tmp_path / "work") for n in fs)         # the bad file is deleted


def test_a_size_mismatch_and_a_missing_s1_hash_also_abort(tmp_path):
    s1 = FakeS1([])
    f = {"package_id": "p1", "file_name": "a.exe", "size": len(BLOB) + 1, "sha1_s1": hashlib.sha1(BLOB).hexdigest()}
    with pytest.raises(HashMismatch, match="size"):
        download(s1, f, str(tmp_path), http=DownloadHTTP({"p1": BLOB}))
    with pytest.raises(HashMismatch, match="no hash"):
        download(s1, {**f, "size": len(BLOB), "sha1_s1": ""}, str(tmp_path), http=DownloadHTTP({"p1": BLOB}))


def test_duplicate_release_is_refused(env):
    store, deps = env
    row = publish(store, deps)
    with pytest.raises(DuplicateRelease):
        wf.start(store, "Staging", "windows", "25.1.2.3", "someone else")
    with pytest.raises(DuplicateRelease):
        store.create("Other", "windows", "25.1.2.3", "x")                     # the database itself refuses (UNIQUE os, version)
    assert row["status"] == "drafted"


def test_existing_jira_tickets_block_creation(env):
    store, deps = env
    deps.jira.existing = {"EDR-77": ("EDR", "Agent Windows - 25.1.2.3")}
    row = publish(store, deps)
    assert row["status"] == "drafted" and row["duplicates"] == ["EDR-77"]
    with pytest.raises(ReleaseError, match="EDR-77"):
        wf.approve(store, row["id"], deps, "approver")
    assert deps.jira.made == []


def test_upload_retries_on_429_honouring_retry_after(tmp_path):
    local = tmp_path / "big.bin"
    local.write_bytes(os.urandom(CHUNK + 5000))                 # two chunks
    waits, calls = [], []

    class HTTP:
        n = 0

        def request(self, method, url, headers=None, timeout=None, json=None, data=None):
            calls.append((method, url.split("?")[0][-30:], headers.get("Content-Range"), "Authorization" in headers))
            if url.endswith("createUploadSession"):
                return Resp(200, body={"uploadUrl": "https://up.example/session?sig=1"})
            HTTP.n += 1
            if HTTP.n == 1:
                return Resp(429, headers={"Retry-After": "7"})
            if headers["Content-Range"].startswith("bytes 0-"):
                return Resp(202, body={"nextExpectedRanges": [f"{CHUNK}-"]})
            return Resp(201, body={"id": "ITEM1", "size": CHUNK + 5000})

    g = Graph(lambda: "TOKEN", http=HTTP(), sleep=waits.append)
    g.drive_id = "drv"
    item = g.upload(str(local), "SentinelOne/25/Windows/big.bin")
    assert item["id"] == "ITEM1" and waits == [7.0]
    puts = [c for c in calls if c[0] == "PUT"]
    assert [p[2] for p in puts] == [f"bytes 0-{CHUNK - 1}/{CHUNK + 5000}"] * 2 + [f"bytes {CHUNK}-{CHUNK + 4999}/{CHUNK + 5000}"]
    assert not any(p[3] for p in puts)                           # the pre-authorised upload URL gets no token
    assert CHUNK % (320 * 1024) == 0 and CHUNK == 10 * 1024 * 1024


def test_partial_failure_then_resume_picks_up_where_it_stopped(env):
    store, deps = env
    row = publish(store, deps)
    deps.jira.fail_on = {"LWT"}
    row = wf.approve(store, row["id"], deps, "approver")
    assert row["status"] == "failed" and row["failed_step"] == "create_lwt" and row["edr_key"] == "EDR-1" and not row["lwt_key"]
    uploads_before = list(deps.graph.uploads)
    row = wf.retry(store, row["id"], deps, "approver")
    assert row["status"] == "created" and row["lwt_key"] and row["edr_key"] == "EDR-1"
    assert [k for k in deps.jira.made if k.startswith("EDR")] == ["EDR-1"]                  # EDR was not created again
    assert deps.graph.uploads == uploads_before and len(deps.http.calls) == 2              # nothing downloaded or uploaded again


def test_resume_after_an_upload_failure_does_not_download_again(env):
    store, deps = env
    real = deps.graph.upload
    state = {"n": 0}

    def flaky(local, remote, progress=None):
        state["n"] += 1
        if state["n"] == 2:
            raise ReleaseError("OneDrive upload failed (HTTP 503)")
        return real(local, remote, progress)
    deps.graph.upload = flaky
    row = publish(store, deps)
    assert row["status"] == "failed" and row["failed_step"] == "upload" and row["files"][0]["uploaded"] and not row["files"][1].get("uploaded")
    row = wf.retry(store, row["id"], deps, "tester")
    assert row["status"] == "drafted" and len(deps.http.calls) == 2                   # the verified local copy was reused
    assert deps.graph.uploads == [f["remote_path"] for f in row["files"]]


def test_a_lost_create_answer_is_found_on_resume_not_made_twice(env):
    store, deps = env
    row = publish(store, deps)
    real = deps.jira.create_issue

    def made_but_lost(project, *a, **k):
        key = real(project, *a, **k)
        if project == "EDR":
            raise ReleaseError("Could not reach Jira (POST /rest/api/3/issue)")
        return key
    deps.jira.create_issue = made_but_lost
    row = wf.approve(store, row["id"], deps, "approver")
    assert row["failed_step"] == "create_edr" and not row["edr_key"]
    deps.jira.create_issue = real
    row = wf.retry(store, row["id"], deps, "approver")
    assert row["status"] == "created" and row["edr_key"] == "EDR-1"
    assert [k for k in deps.jira.made if k.startswith("EDR")] == ["EDR-1"]


def test_linux_goes_to_the_sis_folder_only(env):
    store, deps = env
    row = publish(store, deps, "linux", "25.1.0.4")
    assert row["status"] == "drafted", row["error"]
    d = row["drafts"]
    sis, lwt = RULES["os"]["windows"]["destinations"]
    assert d["itsm"]["destinations"] == [sis] and "SentinelOne folder" in sis and "LWT folder" in lwt
    assert lwt not in d["edr"]["text"] and sis in d["edr"]["text"]
    assert lwt not in d["itsm"]["fields"]["description"] and d["summary"] == "Agent Linux - 25.1.0.4"
    assert deps.graph.folders == ["SentinelOne/Agent releases/25.1.0.4/Linux"]


def test_destinations_come_from_the_rules_table_not_the_code(env):
    store, deps = env
    deps.rules = json.loads(json.dumps(RULES))
    deps.rules["os"]["linux"]["destinations"] = ["Somewhere new"]
    deps.rules["path_template"] = "{base}/{os}/{version}"
    row = publish(store, deps, "linux", "25.1.0.4")
    assert row["drafts"]["itsm"]["destinations"] == ["Somewhere new"] and deps.graph.folders == ["SentinelOne/Agent releases/Linux/25.1.0.4"]


def test_same_file_already_in_onedrive_is_not_uploaded_again(env):
    store, deps = env
    qx = QuickXorHash(); qx.update(BLOB[:1000])
    deps.graph.existing = {"SentinelOne/Agent releases/25.1.0.4/Linux/SentinelAgent_linux_x86_64_v25_1_0_4.deb": {"id": "old", "qx": qx.b64()}}
    row = publish(store, deps, "linux", "25.1.0.4")
    assert deps.graph.uploads == [] and row["files"][0]["upload_skipped"] and row["files"][0]["item_id"] == "old"


# ── pieces ──────────────────────────────────────────────────────────────────
def test_find_packages_explains_when_nothing_matches():
    s1 = FakeS1([pkg("p1", "linux", "1.2.3", "SentinelAgent.rpm")])
    with pytest.raises(ReleaseError, match="No Global"):
        find_packages(s1, "linux", "9.9.9", [{}])
    with pytest.raises(ReleaseError, match="no file matches"):
        find_packages(s1, "linux", "1.2.3", [{"fileExtension": ".deb"}])


def test_download_waits_on_429_from_sentinelone(tmp_path):
    waits = []
    http = DownloadHTTP({"p1": BLOB}, first=[Resp(429, headers={"Retry-After": "31"})])
    f = {"package_id": "p1", "file_name": "a.exe", "size": len(BLOB), "sha1_s1": hashlib.sha1(BLOB).hexdigest()}
    got = download(FakeS1([]), f, str(tmp_path), http=http, sleep=waits.append)
    assert waits == [31.0] and got["sha256"] == hashlib.sha256(BLOB).hexdigest()


def _reference_quickxor(data):
    """Microsoft's algorithm, byte by byte, as published (for checking the fast version)."""
    cells, length, shift = [0, 0, 0], 0, 0
    M = (1 << 64) - 1
    idx, off = shift // 64, shift % 64
    for i in range(min(len(data), 160)):
        last = idx == 2
        bits = 32 if last else 64
        if off <= bits - 8:
            for j in range(i, len(data), 160):
                cells[idx] = (cells[idx] ^ (data[j] << off)) & M
        else:
            x = 0
            for j in range(i, len(data), 160):
                x ^= data[j]
            cells[idx] = (cells[idx] ^ (x << off)) & M
            n = 0 if last else idx + 1
            cells[n] = (cells[n] ^ (x >> (bits - off))) & M
        off += 11
        while off >= bits:
            idx = 0 if last else idx + 1
            off -= bits
    length = len(data)
    out = bytearray(20)
    out[0:8], out[8:16], out[16:20] = cells[0].to_bytes(8, "little"), cells[1].to_bytes(8, "little"), cells[2].to_bytes(8, "little")[:4]
    for i, b in enumerate(length.to_bytes(8, "little")):
        out[12 + i] ^= b
    return base64.b64encode(bytes(out)).decode()


def test_quickxor_matches_the_reference_whatever_the_chunking():
    assert QuickXorHash().b64() == base64.b64encode(bytes(20)).decode()
    data = os.urandom(5000)
    want = _reference_quickxor(data)
    for sizes in ([5000], [1, 4999], [159, 161, 4680], [7] * 714 + [2]):
        q, at = QuickXorHash(), 0
        for s in sizes:
            q.update(data[at:at + s]); at += s
        assert q.b64() == want, sizes


def test_jira_link_direction_is_checked_and_fixed():
    calls = []
    state = {"links": []}

    class HTTP:
        def request(self, method, url, auth=None, timeout=None, headers=None, json=None):
            calls.append((method, url.split(".net")[1], json))
            if method == "POST" and url.endswith("/issueLink"):
                # pretend Jira stores it the other way round the first time
                wrong = len([c for c in calls if c[0] == "POST"]) == 1
                state["links"] = [{"id": "L1", "type": {"name": "Blocks"}, ("outwardIssue" if wrong else "inwardIssue"): {"key": "LWT-2"}}]
                return Resp(201, body={})
            if method == "DELETE":
                state["links"] = []
                return Resp(204, body={})
            return Resp(200, body={"fields": {"issuelinks": state["links"]}})

    j = Jira("https://x.atlassian.net", "me@example.com", "TOKEN", http=HTTP(), sleep=lambda s: None)
    assert j.link_blocks("Blocks", "LWT-2", "EDR-1") == "L1"
    posts = [c[2] for c in calls if c[0] == "POST"]
    assert posts[0] == {"type": {"name": "Blocks"}, "inwardIssue": {"key": "LWT-2"}, "outwardIssue": {"key": "EDR-1"}}
    assert posts[1] == {"type": {"name": "Blocks"}, "inwardIssue": {"key": "EDR-1"}, "outwardIssue": {"key": "LWT-2"}}
    assert any(c[0] == "DELETE" for c in calls)


def test_jira_search_quotes_the_summary_and_keeps_exact_matches_only():
    seen = {}

    class HTTP:
        def request(self, method, url, auth=None, timeout=None, headers=None, json=None):
            seen.update(json or {})
            return Resp(200, body={"issues": [{"key": "EDR-1", "fields": {"summary": "SentinelOne macOS Agent 25.1 - agent upload"}},
                                              {"key": "EDR-2", "fields": {"summary": "SentinelOne macOS Agent 25.1 - agent upload (old)"}}]})
    j = Jira("https://x.atlassian.net", "me@example.com", "TOKEN", http=HTTP())
    assert j.find_by_summary("EDR", "SentinelOne macOS Agent 25.1 - agent upload") == ["EDR-1"]
    assert seen["jql"].startswith('project = "EDR" AND summary ~ "\\"SentinelOne macOS Agent')


# ── secrets ────────────────────────────────────────────────────────────────
def test_env_file_is_read_without_overriding_and_secrets_never_reach_the_database(tmp_path, monkeypatch):
    envf = tmp_path / ".env"
    envf.write_text("# comment\nJIRA_API_TOKEN='jira-SECRET-123456'\nexport GRAPH_CLIENT_ID=abc\nS1_BASE_URL=keep\n")
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
    monkeypatch.delenv("GRAPH_CLIENT_ID", raising=False)
    monkeypatch.setenv("S1_BASE_URL", "already-set")
    rcfg.load_env_file([envf])
    assert os.environ["JIRA_API_TOKEN"] == "jira-SECRET-123456" and os.environ["GRAPH_CLIENT_ID"] == "abc" and os.environ["S1_BASE_URL"] == "already-set"
    store = Store(tmp_path / "r.db")
    s1 = FakeS1([pkg("p1", "linux", "1.0", "SentinelAgent.deb")])
    graph = FakeGraph()
    graph.ensure_folder = lambda p: (_ for _ in ()).throw(ReleaseError("boom jira-SECRET-123456"))
    deps = wf.Deps(s1, graph, FakeJira(), RULES, SETTINGS, str(tmp_path / "w"), http=DownloadHTTP({"p1": BLOB}))
    rid, _ = wf.start(store, "Staging", "linux", "1.0", "t")
    row = wf.prepare(store, rid, deps)
    assert "[redacted]" in row["error"] and b"jira-SECRET-123456" not in (tmp_path / "r.db").read_bytes()
    assert b"s1-SECRET-TOKEN" not in (tmp_path / "r.db").read_bytes()


def test_example_env_lists_the_new_names_with_empty_values():
    text = (rcfg.Path(__file__).resolve().parent.parent / ".env.example").read_text()
    for name in rcfg.SECRET_NAMES:
        assert f"{name}=\n" in text, name


# ── the web routes ──────────────────────────────────────────────────────────
@pytest.fixture
def web(env, tmp_path, monkeypatch):
    import time as _t
    import s1am.components.app as a
    store, deps = env
    monkeypatch.setattr(a, "_release_store", lambda: store)
    monkeypatch.setattr(a, "_release_deps", lambda rid: deps)
    monkeypatch.setattr(a, "_is_staging_console", lambda c: c == "Staging")
    monkeypatch.setattr(rcfg, "settings", lambda: {**SETTINGS, "missing": []})
    monkeypatch.setattr(rcfg, "rules", lambda path=None: RULES)
    from s1am.eap import service as eap_service
    monkeypatch.setattr(eap_service, "actor", lambda: "pat")
    a._release_jobs.clear()
    client = a.app.test_client()

    def wait(rid, until):
        for _ in range(200):
            r = client.get(f"/api/releases/{rid}").json["release"]
            if r["status"] in until and not r["job"].get("running"):
                return r
            _t.sleep(0.02)
        raise AssertionError(f"release {rid} never reached {until}")
    return client, a, store, deps, wait


def test_routes_publish_preview_approve(web):
    client, a, store, deps, wait = web
    r = client.post("/api/releases/publish", json={"os": "windows", "version": "25.1.2.3"})
    assert r.status_code == 200, r.json
    rel = wait(r.json["id"], ("drafted",))
    assert all("local_path" not in f for f in rel["files"]) and rel["requested_by"] == "pat" and deps.jira.made == []
    r = client.post(f"/api/releases/{rel['id']}/approve")
    assert r.status_code == 200
    rel = wait(rel["id"], ("created",))
    assert rel["edr_key"] and rel["lwt_key"] and rel["itsm_key"] and rel["approved_by"] == "pat"
    listed = client.get("/api/releases").json
    assert listed["releases"][0]["id"] == rel["id"] and listed["config"]["os"]["linux"] == "Linux"
    again = client.post("/api/releases/publish", json={"os": "windows", "version": "25.1.2.3"})
    assert again.status_code == 409 and "already created" in again.json["error"]
    assert client.post(f"/api/releases/{rel['id']}/approve").status_code == 409            # cannot approve twice


def test_routes_refuse_bad_input_and_say_what_is_missing(web, monkeypatch):
    client, a, store, deps, wait = web
    assert client.post("/api/releases/publish", json={"os": "beos", "version": "1.2"}).status_code == 400
    assert client.post("/api/releases/publish", json={"os": "linux", "version": "1.2; drop"}).status_code == 400
    import s1am.components.app as appmod
    monkeypatch.setattr(appmod, "_release_deps", lambda rid: (_ for _ in ()).throw(ValueError("Not configured yet: GRAPH_CLIENT_SECRET, [jira] service_desk_id.")))
    r = client.post("/api/releases/publish", json={"os": "linux", "version": "25.1.0.4"})
    assert r.status_code == 400 and "GRAPH_CLIENT_SECRET" in r.json["error"]


def test_real_deps_refuse_a_console_that_is_not_staging(monkeypatch):
    import s1am.components.app as a
    monkeypatch.setattr(rcfg, "settings", lambda: {**SETTINGS, "console": "USEA1", "missing": []})
    monkeypatch.setattr(a, "_is_staging_console", lambda c: False)
    with pytest.raises(ValueError, match="not the Staging console"):
        a._release_deps(1)


def test_a_running_publish_holds_off_the_auto_reload(web):
    client, a, *_ = web
    a._release_jobs[99] = {"running": True}
    assert any("agent release" in j for j in a.busy_jobs())
    a._release_jobs[99]["running"] = False
    assert not any("agent release" in j for j in a.busy_jobs())


def test_jira_project_settings_from_the_rules_reach_jira(env):
    """Work Classification is required in EDR and LWT; LWT agent tickets are Stories under LWT-2151 (as done by hand);
    the JSM request carries the SentinelOne application option and the precedent wording."""
    store, deps = env
    row = publish(store, deps)
    d = row["drafts"]
    assert (d["edr"]["issue_type"], d["lwt"]["issue_type"]) == ("Task", "Story")
    assert d["edr"]["fields"] == {"customfield_18333": {"id": "23255"}}
    assert d["lwt"]["fields"] == {"customfield_18333": {"id": "23255"}, "parent": {"key": "LWT-2151"}}
    assert d["itsm"]["fields"]["summary"] == "Upload latest agent to SiS folder - Windows 25.1.2.3"
    assert d["itsm"]["fields"]["customfield_16098"] == {"id": "44890"} and not any(k.startswith("_") for k in d["itsm"]["fields"])
    wf.approve(store, row["id"], deps, "approver")
    assert deps.jira.created == [("EDR", "Task", {"customfield_18333": {"id": "23255"}}),
                                 ("LWT", "Story", {"customfield_18333": {"id": "23255"}, "parent": {"key": "LWT-2151"}})]
    assert deps.jira.last_request["customfield_16098"] == {"id": "44890"}


def test_real_jira_create_sends_the_extra_fields():
    sent = {}

    class HTTP:
        def request(self, method, url, auth=None, timeout=None, headers=None, json=None):
            sent.update(json)
            return Resp(201, body={"key": "EDR-9"})
    j = Jira("https://x.atlassian.net", "me@example.com", "TOKEN", http=HTTP())
    assert j.create_issue("EDR", "Task", "S", {"type": "doc"}, None, {"customfield_18333": {"id": "23255"}, "project": {"key": "EVIL"}}) == "EDR-9"
    f = sent["fields"]
    assert f["customfield_18333"] == {"id": "23255"} and f["project"] == {"key": "EDR"} and f["issuetype"] == {"name": "Task"}   # the rules cannot change the project


def test_summary_wording_is_configurable(env):
    store, deps = env
    deps.rules = json.loads(json.dumps(RULES)); deps.rules["summary_template"] = "Agent {os} - {version}"
    row = publish(store, deps, "linux", "25.1.0.4")
    assert row["drafts"]["summary"] == "Agent Linux - 25.1.0.4"


def test_titles_use_the_past_lwt_wording_with_macos_spelt_as_before(env):
    store, deps = env
    deps.s1.packages.append(pkg("p7", "macos", "26.1.3.8805", "Sentinel-Release_macos_v26_1_3_8805.pkg", BLOB[:1000]))
    deps.http.files["p7"] = BLOB[:1000]
    row = publish(store, deps, "macos", "26.1.3.8805")
    assert row["status"] == "drafted", row["error"]
    assert row["drafts"]["summary"] == "Agent MacOS - 26.1.3.8805"                       # as LWT-2514
    assert row["drafts"]["itsm"]["fields"]["summary"] == "Upload latest agent to SiS folder - MacOS 26.1.3.8805"   # as IOSYSOPS-16228
    assert row["drafts"]["itsm"]["service_desk_id"] == SETTINGS["jira"]["service_desk_id"]


def test_end_to_end_into_a_synced_onedrive_folder(env, tmp_path):
    from s1am.agent_release.local_drive import LocalDrive
    store, deps = env
    base = tmp_path / "OneDrive" / "Agent releases"
    base.parent.mkdir()
    deps.graph = LocalDrive(base, "https://x.sharepoint.com/:f:/g/abc")
    deps.settings = {**SETTINGS, "graph": {**SETTINGS["graph"], "base_path": "Agent releases"}}
    row = publish(store, deps, "linux", "25.1.0.4")
    assert row["status"] == "drafted", row["error"]
    f = base / "25.1.0.4" / "Linux" / "SentinelAgent_linux_x86_64_v25_1_0_4.deb"
    assert f.read_bytes() == BLOB[:1000] and row["folder_link"] == "https://x.sharepoint.com/:f:/g/abc"
    assert "synced folder" in row["drafts"]["edr"]["text"] and "https://x.sharepoint.com/:f:/g/abc" in row["drafts"]["edr"]["text"]
    store.update(row["id"], status="failed", failed_step="upload")
    row = wf.retry(store, row["id"], deps, "t")                       # a second pass finds the same file and does not copy it again
    assert row["status"] == "drafted"
