"""Connect Jira & OneDrive: the checks (with fake Jira/Graph), saving secrets and settings, and the routes."""
import json
import os
import stat
from urllib.parse import urlparse

import pytest

from s1am.agent_release import config as rcfg
from s1am.agent_release import connections as conn

G = "11111111-2222-3333-4444-555555555555"
RULES = json.loads(rcfg.DEFAULT_RULES.read_text())


class R:
    def __init__(self, status, body=None):
        self.status_code, self._b, self.headers = status, body, {}
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        return self._b if self._b is not None else {}


class FakeHTTP:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def request(self, method, url, **kw):
        path = urlparse(url).path + (("?" + urlparse(url).query) if urlparse(url).query else "")
        self.calls.append((method, path, kw.get("json")))
        for (m, prefix), resp in self.routes.items():
            if m == method and path.startswith(prefix):
                return resp(path, kw) if callable(resp) else resp
        return R(404, {"error": {"code": "itemNotFound", "message": "not found"}})


# ── Jira ────────────────────────────────────────────────────────────────────
JIRA_V = {"base_url": "https://n-able.atlassian.net", "email": "me@example.com", "edr_project": "EDR", "lwt_project": "LWT",
          "link_type": "Blocks", "service_desk_id": "1", "request_type_id": "161"}


def jira_routes(lwt_types=("Story", "Task"), extra_required=False, rt_required=None):
    def types(path, kw):
        return R(200, {"issueTypes": [{"name": n, "id": str(i)} for i, n in enumerate(lwt_types if "/LWT/" in path else ("Task",), 1)]})

    def fields(path, kw):
        f = [{"fieldId": "summary", "name": "Summary", "required": True}, {"fieldId": "customfield_18333", "name": "Work Classification", "required": True}]
        if extra_required and "/EDR/" in path:
            f.append({"fieldId": "customfield_99", "name": "Team", "required": True})
        return R(200, {"fields": f})
    return {("GET", "/rest/api/3/myself"): R(200, {"displayName": "Pat"}),
            ("GET", "/rest/api/3/issue/createmeta/EDR/issuetypes/"): fields, ("GET", "/rest/api/3/issue/createmeta/LWT/issuetypes/"): fields,
            ("GET", "/rest/api/3/issue/createmeta/"): types,
            ("GET", "/rest/api/3/issueLinkType"): R(200, {"issueLinkTypes": [{"name": "Blocks"}, {"name": "Relates"}]}),
            ("GET", "/rest/servicedeskapi/servicedesk/1/requesttype/161/field"): R(200, {"requestTypeFields": [
                {"fieldId": "summary", "name": "Summary", "required": True}] + (rt_required or [])}),
            ("GET", "/rest/servicedeskapi/servicedesk/1/requesttype/161"): R(200, {"name": "Application / System Request"})}


def test_jira_check_all_good_and_read_only():
    http = FakeHTTP(jira_routes())
    out = conn.jira_check(JIRA_V, "TOKEN", RULES, http=http)
    assert [(c["name"], c["status"]) for c in out] == [("Sign in", "ok"), ("Project EDR", "ok"), ("Project LWT", "ok"), ("Link type", "ok"), ("ITSM request type", "ok")]
    assert "Pat" in out[0]["detail"] and {m for m, _, _ in http.calls} == {"GET"}


def test_jira_check_reports_missing_type_required_fields_and_link_type():
    http = FakeHTTP(jira_routes(lwt_types=("Task",), extra_required=True,
                                rt_required=[{"fieldId": "customfield_77", "name": "Location", "required": True}]))
    out = {c["name"]: c for c in conn.jira_check({**JIRA_V, "link_type": "Nope"}, "TOKEN", RULES, http=http)}
    assert out["Project LWT"]["status"] == "fail" and "Story" in out["Project LWT"]["detail"]
    assert out["Project EDR"]["status"] == "warn" and "Team" in out["Project EDR"]["detail"] and "Work Classification" not in out["Project EDR"]["detail"]
    assert out["Link type"]["status"] == "fail" and out["ITSM request type"]["status"] == "warn" and "Location" in out["ITSM request type"]["detail"]


def test_jira_check_bad_token_stops_early():
    http = FakeHTTP({("GET", "/rest/api/3/myself"): R(401, {"errorMessages": ["Client must be authenticated"]})})
    out = conn.jira_check(JIRA_V, "BAD", RULES, http=http)
    assert len(out) == 1 and out[0]["status"] == "fail" and "JIRA_API_TOKEN" in out[0]["detail"]


@pytest.mark.parametrize("bad", [{"base_url": "http://x.atlassian.net"}, {"email": "nope"}, {"edr_project": "edr-1"}, {"service_desk_id": "one"}, {"link_type": ""}])
def test_jira_input_is_checked(bad):
    with pytest.raises(ValueError):
        conn.check_jira_input({**JIRA_V, **bad})


# ── OneDrive / SharePoint ───────────────────────────────────────────────────
def graph(routes):
    from s1am.agent_release.graph import Graph
    return Graph(lambda: "T", http=FakeHTTP(routes), sleep=lambda s: None)


def site_routes():
    return {("GET", "/v1.0/sites/contoso.sharepoint.com:/sites/IT"): R(200, {"id": "SITE1"}),
            ("GET", "/v1.0/sites/nabletechnologies-my.sharepoint.com:/personal/pat_example_com"): R(200, {"id": "SITE2"}),
            ("GET", "/v1.0/sites/SITE1/drives"): R(200, {"value": [{"id": "D-SHARED", "name": "Documents", "webUrl": "https://contoso.sharepoint.com/sites/IT/Shared%20Documents"},
                                                                    {"id": "D-OTHER", "name": "Other", "webUrl": "https://contoso.sharepoint.com/sites/IT/Other"}]}),
            ("GET", "/v1.0/sites/SITE2/drives"): R(200, {"value": [{"id": "D-ME", "name": "OneDrive", "webUrl": "https://nabletechnologies-my.sharepoint.com/personal/pat_example_com/Documents"}]})}


@pytest.mark.parametrize("url,drive,base", [
    ("https://contoso.sharepoint.com/sites/IT/Shared%20Documents/SentinelOne/Agent%20releases", "D-SHARED", "SentinelOne/Agent releases"),
    ("https://contoso.sharepoint.com/sites/IT/Shared%20Documents/Forms/AllItems.aspx?id=%2Fsites%2FIT%2FShared%20Documents%2FS1&viewid=x", "D-SHARED", "S1"),
    ("https://nabletechnologies-my.sharepoint.com/personal/pat_example_com/Documents/Releases", "D-ME", "Releases"),
])
def test_folder_addresses_resolve_to_library_and_folder(url, drive, base):
    got = conn.resolve_folder_url(graph(site_routes()), url)
    assert (got["drive_id"], got["base_path"]) == (drive, base)


def test_a_sharing_link_resolves_through_the_shares_api():
    seen = {}

    def share(path, kw):
        seen["path"] = path
        return R(200, {"name": "Agent releases", "parentReference": {"driveId": "D-ME", "path": "/drives/D-ME/root:/SentinelOne"}})
    got = conn.resolve_folder_url(graph({("GET", "/v1.0/shares/u!"): share}), "https://nabletechnologies-my.sharepoint.com/:f:/g/personal/pat/AbC?e=1")
    assert got == {"drive_id": "D-ME", "base_path": "SentinelOne/Agent releases", "site": "", "drive": ""} and seen["path"].startswith("/v1.0/shares/u!")


def test_other_hosts_are_refused():
    with pytest.raises(Exception, match="sharepoint"):
        conn.resolve_folder_url(graph({}), "https://evil.example.com/sites/IT/x")


def test_graph_check_read_only_and_the_write_check_cleans_up():
    exact = lambda p, kw: R(200, {"id": "F1", "folder": {}}) if p == "/v1.0/drives/D-SHARED/root:/SentinelOne" else R(404, {"error": {"code": "itemNotFound"}})
    routes = {**site_routes(), ("GET", "/v1.0/drives/D-SHARED/root:/SentinelOne"): exact}
    deleted = []
    routes[("POST", "/v1.0/drives/D-SHARED/root:/SentinelOne:/children")] = lambda p, kw: R(201, {"id": "TMP", "name": kw["json"]["name"]})
    routes[("DELETE", "/v1.0/drives/D-SHARED/items/TMP")] = lambda p, kw: deleted.append(p) or R(204)
    v = {"tenant_id": G, "client_id": G, "folder_url": "https://contoso.sharepoint.com/sites/IT/Shared%20Documents/SentinelOne", "base_path": ""}
    http = FakeHTTP(routes)
    out, res = conn.graph_check(v, "S", token_provider=lambda: "T", http=http, sleep=lambda s: None)
    assert [c["status"] for c in out] == ["ok", "ok", "ok"] and res["drive_id"] == "D-SHARED" and res["base_path"] == "SentinelOne"
    assert {m for m, _, _ in http.calls} == {"GET"}                                   # read-only
    http2 = FakeHTTP(routes)
    out, _ = conn.graph_check(v, "S", write=True, token_provider=lambda: "T", http=http2, sleep=lambda s: None)
    assert out[-1]["name"] == "Write access" and out[-1]["status"] == "ok" and deleted == ["/v1.0/drives/D-SHARED/items/TMP"]


def test_graph_check_explains_a_refused_site():
    routes = {("GET", "/v1.0/sites/contoso.sharepoint.com:/sites/IT"): R(403, {"error": {"code": "accessDenied", "message": "Access denied"}})}
    out, _ = conn.graph_check({"tenant_id": G, "client_id": G, "folder_url": "https://contoso.sharepoint.com/sites/IT/Shared%20Documents/x"}, "S",
                              token_provider=lambda: "T", http=FakeHTTP(routes), sleep=lambda s: None)
    assert out[-1]["status"] == "fail" and "Sites.Selected" in out[-1]["detail"]


def test_graph_sign_in_failure_is_a_check_not_a_crash():
    def bad():
        raise ValueError("authority not found")
    out, _ = conn.graph_check({"tenant_id": G, "client_id": G, "base_path": "x"}, "S", token_provider=bad)
    assert out == [{"name": "Sign in", "status": "fail", "detail": "Microsoft sign-in failed (ValueError). Check the tenant ID and the network."}]


@pytest.mark.parametrize("bad", [{"tenant_id": "x"}, {"client_id": "nope"}, {"base_path": "a/../b"}])
def test_graph_input_is_checked(bad):
    with pytest.raises(ValueError):
        conn.check_graph_input({"tenant_id": G, "client_id": G, "base_path": "ok", **bad})


# ── saving ──────────────────────────────────────────────────────────────────
@pytest.fixture
def home(tmp_path, monkeypatch):
    from s1am.api import config as apicfg
    monkeypatch.setattr(apicfg, "_CONFIG_FILE", tmp_path / "config")
    monkeypatch.setattr(rcfg, "USER_ENV", tmp_path / ".env")
    monkeypatch.setattr(rcfg, "_ENV_LOADED", True)
    monkeypatch.setattr(rcfg, "_FROM_FILE", {})
    for n in rcfg.SECRET_NAMES:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setattr(rcfg, "_PROCESS_ENV", set())
    return tmp_path


def test_secrets_are_saved_owner_only_used_at_once_and_removable(home):
    rcfg.save_secrets({"JIRA_API_TOKEN": "tok-SECRET-1", "JIRA_EMAIL": "me@example.com"})
    f = home / ".env"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600 and "JIRA_API_TOKEN=tok-SECRET-1" in f.read_text()
    assert os.environ["JIRA_API_TOKEN"] == "tok-SECRET-1" and rcfg.secret_status("JIRA_API_TOKEN") == {"set": True, "source": "file", "file": str(f)}
    rcfg.save_secrets({"JIRA_API_TOKEN": "tok-SECRET-2"})
    assert f.read_text().count("JIRA_API_TOKEN=") == 1 and "tok-SECRET-1" not in f.read_text() and "JIRA_EMAIL=me@example.com" in f.read_text()
    rcfg.save_secrets({"JIRA_API_TOKEN": ""})
    assert "JIRA_API_TOKEN" not in f.read_text() and "JIRA_API_TOKEN" not in os.environ


def test_a_secret_from_the_shell_cannot_be_overwritten(home, monkeypatch):
    monkeypatch.setenv("GRAPH_CLIENT_SECRET", "from-shell")
    monkeypatch.setattr(rcfg, "_PROCESS_ENV", {"GRAPH_CLIENT_SECRET"})
    assert rcfg.secret_status("GRAPH_CLIENT_SECRET")["source"] == "environment"
    with pytest.raises(ValueError, match="environment"):
        rcfg.save_secrets({"GRAPH_CLIENT_SECRET": "x"})


def test_line_breaks_and_unknown_names_are_refused(home):
    with pytest.raises(ValueError):
        rcfg.save_secrets({"JIRA_API_TOKEN": "a\nS1_API_TOKEN=evil"})
    with pytest.raises(ValueError):
        rcfg.save_secrets({"S1_API_TOKEN": "x"})


def test_config_sections_keep_everything_else(home):
    (home / "config").write_text("[USEA1]\ns1_base_url = https://usea1.sentinelone.net\ns1_api_token = keep-me\n")
    rcfg.save_section("jira", {"base_url": "https://n-able.atlassian.net", "service_desk_id": "1"})
    rcfg.save_section("jira", {"service_desk_id": ""})
    text = (home / "config").read_text()
    assert "keep-me" in text and "base_url = https://n-able.atlassian.net" in text and "service_desk_id" not in text
    assert stat.S_IMODE(os.stat(home / "config").st_mode) == 0o600


# ── routes ──────────────────────────────────────────────────────────────────
@pytest.fixture
def web(home, monkeypatch):
    import s1am.components.app as a
    monkeypatch.setattr(a, "_is_staging_console", lambda c: c == "Staging")
    (home / "config").write_text("[Staging]\ns1_base_url = https://usea1-staging.sentinelone.net\n[USEA1]\ns1_base_url = https://usea1.sentinelone.net\n")
    return a.app.test_client(), a


def test_routes_never_send_a_secret_back(web):
    c, a = web
    rcfg.save_secrets({"JIRA_API_TOKEN": "tok-SECRET-XYZ", "GRAPH_CLIENT_SECRET": "graph-SECRET-XYZ", "GRAPH_TENANT_ID": G, "GRAPH_CLIENT_ID": G, "JIRA_EMAIL": "me@example.com"})
    r = c.get("/api/releases/connections")
    text = r.get_data(as_text=True)
    assert r.status_code == 200 and "tok-SECRET-XYZ" not in text and "graph-SECRET-XYZ" not in text
    d = r.json
    assert d["jira"]["token"]["set"] and d["graph"]["secret"]["set"] and d["graph"]["tenant_id"] == G and d["jira"]["email"] == "me@example.com"
    assert {o["code"]: o["staging"] for o in d["console"]["options"]} == {"Staging": True, "USEA1": False}


def test_route_console_accepts_only_staging(web):
    c, _ = web
    assert c.post("/api/releases/connections/console", json={"console": "USEA1"}).status_code == 400
    r = c.post("/api/releases/connections/console", json={"console": "Staging"})
    assert r.status_code == 200 and r.json["console"]["value"] == "Staging"


def test_route_jira_save_keeps_the_token_when_left_empty(web):
    c, _ = web
    body = {**JIRA_V, "token": "tok-SECRET-1"}
    assert c.post("/api/releases/connections/jira", json=body).status_code == 200
    r = c.post("/api/releases/connections/jira", json={**JIRA_V, "token": "", "service_desk_id": "2"})
    assert r.status_code == 200 and os.environ["JIRA_API_TOKEN"] == "tok-SECRET-1" and r.json["jira"]["service_desk_id"] == "2"
    assert "tok-SECRET-1" not in r.get_data(as_text=True)


def test_route_jira_test_uses_the_saved_token_and_needs_one(web, monkeypatch):
    c, _ = web
    assert c.post("/api/releases/connections/jira/test", json={**JIRA_V, "token": ""}).status_code == 400
    rcfg.save_secrets({"JIRA_API_TOKEN": "tok-saved"})
    seen = {}
    monkeypatch.setattr(conn, "jira_check", lambda v, token, rules, http=None: seen.setdefault("t", token) and [{"name": "Sign in", "status": "ok", "detail": ""}])
    r = c.post("/api/releases/connections/jira/test", json={**JIRA_V, "token": ""})
    assert r.status_code == 200 and seen["t"] == "tok-saved"


def test_route_graph_save_needs_a_location_and_saves_the_resolved_drive(web):
    c, _ = web
    v = {"tenant_id": G, "client_id": G, "secret": "graph-SECRET", "base_path": "SentinelOne/Agent releases", "site": "", "drive_id": ""}
    assert c.post("/api/releases/connections/graph", json=v).status_code == 400
    r = c.post("/api/releases/connections/graph", json={**v, "drive_id": "D-ME"})
    assert r.status_code == 200 and r.json["graph"]["drive_id"] == "D-ME" and r.json["graph"]["secret"]["set"]
    assert not [m for m in r.json["missing"] if "graph" in m.lower()]
    assert "graph-SECRET" not in (rcfg.CONFIG_DIR / "config").read_text() if (rcfg.CONFIG_DIR / "config").exists() else True


# ── a synced OneDrive folder (no Entra app) ─────────────────────────────────
import hashlib

from s1am.agent_release import local_drive as ld


@pytest.fixture
def onedrive(tmp_path, monkeypatch):
    root = tmp_path / "Library" / "CloudStorage" / "OneDrive-N-Able,Inc"
    root.mkdir(parents=True)
    (tmp_path / "Library" / "CloudStorage" / "OneDrive-OneDriveCloudTemp").mkdir()
    monkeypatch.setattr(ld, "HOME", tmp_path)
    return root


def test_onedrive_folders_are_found_and_cloudtemp_is_not(onedrive):
    assert ld.onedrive_roots() == [onedrive] and ld.inside_onedrive(onedrive / "a" / "b")


def test_local_copy_is_verified_atomic_and_skips_the_same_file(onedrive, tmp_path):
    src = tmp_path / "Sentinel.pkg"
    src.write_bytes(os.urandom(9_000_000))
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    d = ld.LocalDrive(onedrive / "SentinelOne" / "Agent releases", "https://x.sharepoint.com/:f:/g/abc")
    (onedrive / "SentinelOne").mkdir()
    folder = d.ensure_folder("Agent releases/26.1.3.8805/MacOS")
    assert d.share_link(folder["id"]) == "https://x.sharepoint.com/:f:/g/abc"
    item = d.upload(str(src), "Agent releases/26.1.3.8805/MacOS/Sentinel.pkg", sha256=sha)
    dest = onedrive / "SentinelOne" / "Agent releases" / "26.1.3.8805" / "MacOS" / "Sentinel.pkg"
    assert item["id"] == str(dest.resolve()) and dest.read_bytes() == src.read_bytes() and d.share_link(item["id"]) == ""
    assert not list(dest.parent.glob(".*s1am-partial"))
    assert d.same_file("Agent releases/26.1.3.8805/MacOS/Sentinel.pkg", None, src.stat().st_size, sha256=sha)
    assert d.same_file("Agent releases/26.1.3.8805/MacOS/Sentinel.pkg", None, src.stat().st_size, sha256="0" * 64) is None


def test_a_bad_copy_is_not_kept(onedrive, tmp_path):
    src = tmp_path / "a.pkg"
    src.write_bytes(b"x" * 1000)
    d = ld.LocalDrive(onedrive / "Agent releases")
    with pytest.raises(Exception, match="does not match"):
        d.upload(str(src), "Agent releases/1/MacOS/a.pkg", sha256="0" * 64)
    assert not (onedrive / "Agent releases" / "1" / "MacOS" / "a.pkg").exists()
    assert not list((onedrive / "Agent releases" / "1" / "MacOS").glob(".*"))


def test_local_paths_cannot_leave_the_folder(onedrive):
    d = ld.LocalDrive(onedrive / "Agent releases")
    with pytest.raises(Exception, match="leaves"):
        d.ensure_folder("../../../etc")


def test_local_check_reports_and_only_writes_when_asked(onedrive, tmp_path):
    base = onedrive / "SentinelOne" / "Agent releases"
    (onedrive / "SentinelOne").mkdir()
    v = {"local_path": str(base), "share_link": "https://nabletechnologies-my.sharepoint.com/:f:/g/personal/x/AbC"}
    out = {c["name"]: c["status"] for c in conn.local_check(v)}
    assert out == {"Folder": "warn", "OneDrive": "ok", "Write access": "ok", "Sharing link": "ok"} and not base.exists()
    out = {c["name"]: c["status"] for c in conn.local_check(v, write=True)}
    assert out["Test file"] == "ok" and [f.name for f in base.iterdir()] == [conn.WRITE_CHECK_NAME]
    assert conn.local_check(v, write=True)[-1]["status"] == "ok" and len(list(base.iterdir())) == 1
    outside = tmp_path / "Desktop"; outside.mkdir()
    out = {c["name"]: c for c in conn.local_check({**v, "local_path": str(outside), "share_link": "https://evil.example.com/x"})}
    assert out["OneDrive"]["status"] == "warn" and out["Sharing link"]["status"] == "fail"
    with pytest.raises(ValueError):
        conn.local_check({**v, "local_path": "relative/path"})


def test_settings_in_local_mode_need_no_entra_app(home, onedrive):
    rcfg.save_section("graph", {"mode": "local", "local_path": str(onedrive / "Agent releases"), "share_link": "https://x.sharepoint.com/:f:/g/a"})
    st = rcfg.settings()
    assert st["graph"]["base_path"] == "Agent releases" and not any(m.startswith(("GRAPH_", "[graph]")) for m in st["missing"])


def test_route_local_save_and_publisher_uses_it(web, onedrive, monkeypatch):
    c, a = web
    v = {"local_path": str(onedrive / "Agent releases"), "share_link": "https://x.sharepoint.com/:f:/g/a"}
    assert c.post("/api/releases/connections/local", json={**v, "share_link": ""}).status_code == 400
    r = c.post("/api/releases/connections/local", json=v)
    assert r.status_code == 200 and r.json["graph"]["mode"] == "local" and r.json["onedrive_roots"] == [str(onedrive)]
    rcfg.save_section("release", {"console": "Staging"})
    rcfg.save_secrets({"JIRA_EMAIL": "me@example.com", "JIRA_API_TOKEN": "t"})
    rcfg.save_section("jira", {"base_url": "https://n-able.atlassian.net", "service_desk_id": "1", "request_type_id": "161"})
    monkeypatch.setattr(a, "_build_client_for_console", lambda code: object())
    deps = a._release_deps(1)
    assert isinstance(deps.graph, ld.LocalDrive) and deps.settings["graph"]["base_path"] == "Agent releases"



def test_local_check_accepts_a_path_whose_parents_do_not_exist_yet(onedrive):
    v = {"local_path": str(onedrive / "SentinelOne" / "Agent releases"), "share_link": "https://x.sharepoint.com/:f:/g/a"}
    out = {c["name"]: c for c in conn.local_check(v)}
    assert out["Folder"]["status"] == "warn" and "SentinelOne/Agent releases" in out["Folder"]["detail"] and out["Write access"]["status"] == "ok"
    out = {c["name"]: c["status"] for c in conn.local_check(v, write=True)}
    assert out["Test file"] == "ok" and (onedrive / "SentinelOne" / "Agent releases").is_dir()
