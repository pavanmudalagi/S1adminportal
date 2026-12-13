"""Latest GA agent versions: version comparison, GA selection, the parallel scan and GET /api/ga-versions."""
import threading

import pytest

from s1am.agents import ga_versions as gv
from s1am.api.exceptions import SentinelOneError


# ── version comparison ─────────────────────────────────────────────────────

@pytest.mark.parametrize("a, b, expected", [
    ("26.3.1.10", "26.3.1.9", 1),      # numeric, never string order
    ("26.3.1.9", "26.3.1.10", -1),
    ("26.3.1.10", "26.3.1.10", 0),
    ("26.3.1.10", "26.3.1", 1),        # 4 segments beat the shorter version they extend
    ("26.3.1", "26.3.1.10", -1),
    ("26.3.1", "26.3.1.0", 0),         # a trailing zero segment changes nothing
    ("26.3", "26.2.9.999", 1),         # a shorter version can still be the higher one
    ("25.1.4.400", "24.2.3.471", 1),
    ("10.0.0", "9.9.9.9", 1),
    ("26.3.1.10", "not.a.version", 1), # a version that does not parse is the lowest
    ("", "1", -1),
])
def test_compare_versions(a, b, expected):
    assert gv.compare_versions(a, b) == expected


def test_version_key_rejects_non_numeric():
    assert gv.version_key("26.3.1.10") == (26, 3, 1, 10)
    assert gv.version_key("26.3.1.0") == (26, 3, 1)
    assert gv.version_key("26.3.x") is None
    assert gv.version_key(None) is None


# ── latest GA selection ────────────────────────────────────────────────────

def pkg(os_type, version, status="ga", scope="global", minor="GA"):
    return {"osType": os_type, "version": version, "status": status, "scopeLevel": scope, "minorVersion": minor}


FIXTURE = [
    # windows: 26.3.1.10 must beat 26.3.1.9; a newer EA and a newer site upload must not count
    pkg("windows", "26.3.1.9"),
    pkg("windows", "26.3.1.10", minor="SP2"),           # SP release: status "ga", counts as GA
    pkg("windows", "26.4.0.100", status="ea", minor="EA2"),
    pkg("windows", "27.0.0.1", scope="site"),           # custom upload
    pkg("windows", "27.0.0.2", scope="account"),        # custom upload
    # windows_legacy is its own line
    pkg("windows_legacy", "22.1.4.10010"),
    pkg("windows_legacy", "21.7.7.40005"),
    # macos: only EA at global scope and an account GA → no GA figure
    pkg("macos", "26.1.0.100", status="ea", minor="EA1"),
    pkg("macos", "26.0.0.50", scope="account"),
    # linux: a 4-segment version against a shorter one
    pkg("linux", "25.2.1"),
    pkg("linux", "25.2.1.4"),
    pkg("linux", "garbage"),
    {"osType": "linux", "status": "ga", "scopeLevel": "global"},  # no version
    "not a dict",
]


def test_latest_ga_per_os():
    assert gv.latest_by_os(FIXTURE) == {
        "windows": {"version": "26.3.1.10", "minorVersion": "SP2"},
        "windows_legacy": {"version": "22.1.4.10010", "minorVersion": "GA"},
        "linux": {"version": "25.2.1.4", "minorVersion": "GA"},
    }


def test_latest_ea_is_separate():
    assert gv.latest_by_os(FIXTURE, "ea") == {
        "windows": {"version": "26.4.0.100", "minorVersion": "EA2"},
        "macos": {"version": "26.1.0.100", "minorVersion": "EA1"},
    }


# ── pagination ─────────────────────────────────────────────────────────────

class FakeClient:
    """Pages of packages keyed by cursor (None = first page)."""
    timeout = 120

    def __init__(self, pages=None, error=None, block=None):
        self.pages, self.error, self.block, self.calls = pages or {None: ([], None)}, error, block, []

    def request(self, method, path, params=None, payload=None):
        assert method == "GET" and path == "update/agent/packages"
        self.calls.append(dict(params or {}))
        if self.block:
            self.block.wait(5)
        if self.error:
            raise self.error
        data, nxt = self.pages[(params or {}).get("cursor")]
        return {"data": data, "pagination": {"nextCursor": nxt, "totalItems": 0}}


def test_fetch_follows_every_cursor():
    c = FakeClient({None: ([pkg("windows", "26.3.1.9")], "c1"),
                    "c1": ([pkg("windows", "26.3.1.10")], "c2"),
                    "c2": ([pkg("linux", "25.2.1.4")], None)})
    assert gv.fetch_latest_ga(c) == {"windows": {"version": "26.3.1.10", "minorVersion": "GA"},
                                     "linux": {"version": "25.2.1.4", "minorVersion": "GA"}}
    assert c.calls == [{"limit": 100}, {"limit": 100, "cursor": "c1"}, {"limit": 100, "cursor": "c2"}]


# ── scan across consoles ───────────────────────────────────────────────────

def test_scan_overall_behind_and_failures():
    release = threading.Event()
    clients = {
        "A": FakeClient({None: ([pkg("windows", "26.3.1.10"), pkg("linux", "25.2.1.4"), pkg("windows", "26.4.0.1", status="ea")], None)}),
        "B": FakeClient({None: ([pkg("windows", "26.3.1.9"), pkg("linux", "25.2.1.4"), pkg("macos", "26.0.0.5")], None)}),
        "C": FakeClient(error=SentinelOneError("HTTP 401", status_code=401, payload={"errors": ["secret detail"]})),
        "D": FakeClient(block=release),
    }

    def client_for(code):
        if code == "E":
            raise RuntimeError("Console 'E' has no base URL or API token configured.")
        return clients[code]

    try:
        r = gv.scan(client_for, ["A", "B", "C", "D", "E"], labels={"A": "Alpha"}, timeout=0.5)
    finally:
        release.set()
    assert r["overall"] == {"windows": "26.3.1.10", "linux": "25.2.1.4", "macos": "26.0.0.5"}
    assert r["osTypes"] == ["windows", "macos", "linux"]
    by = {c["console"]: c for c in r["consoles"]}
    assert [c["console"] for c in r["consoles"]] == ["A", "B", "C", "D", "E"]
    assert by["A"]["name"] == "Alpha" and by["A"]["behind"] == [] and by["A"]["ga"] == {"windows": "26.3.1.10", "linux": "25.2.1.4"}
    assert by["A"]["ea"]["windows"]["version"] == "26.4.0.1"
    assert by["B"]["behind"] == ["windows"]          # a missing OS (macOS on A) is not "behind"
    assert by["C"]["error"].startswith("Unauthorized") and "secret" not in by["C"]["error"]
    assert "30" not in by["D"]["error"] and "within" in by["D"]["error"]
    assert "no base URL" in by["E"]["error"]
    assert r["fetchedAt"].endswith("Z")
    assert clients["A"].timeout <= gv.CONSOLE_TIMEOUT


def test_cache_serves_until_refresh():
    gv.clear_cache()
    calls = []

    def client_for(code):
        calls.append(code)
        return FakeClient({None: ([pkg("windows", "26.3.1.10")], None)})

    first = gv.cached_scan(client_for, ["A"])
    second = gv.cached_scan(client_for, ["A"])
    assert first["fromCache"] is False and second["fromCache"] is True and calls == ["A"]
    gv.cached_scan(client_for, ["A"], force=True)
    assert calls == ["A", "A"]
    gv.cached_scan(client_for, ["A", "B"])           # another set of consoles is not served from the cache
    assert calls[2:] == ["A", "B"] or calls[2:] == ["B", "A"]
    gv.clear_cache()


# ── route ──────────────────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch):
    import s1am.components.app as a
    from s1am.api.config import Config
    gv.clear_cache()
    clients = {"USEA1": FakeClient({None: ([pkg("windows", "26.3.1.10")], None)}),
               "EUCE1": FakeClient({None: ([pkg("windows", "26.3.1.9")], None)})}
    monkeypatch.setattr(a, "_build_client_for_console", lambda code: clients[code])
    monkeypatch.setattr(Config, "list_consoles", classmethod(lambda cls: ["USEA1", "EUCE1"]))
    monkeypatch.setattr(a, "_load_labels", lambda: {})
    yield a.app.test_client(), clients
    gv.clear_cache()


def test_route_shape_cache_and_refresh(api):
    client, fakes = api
    r = client.get("/api/ga-versions")
    assert r.status_code == 200
    d = r.get_json()
    assert d["overall"] == {"windows": "26.3.1.10"}
    assert [(c["name"], c["ga"], c["behind"]) for c in d["consoles"]] == [
        ("USEA1", {"windows": "26.3.1.10"}, []), ("EUCE1", {"windows": "26.3.1.9"}, ["windows"])]
    assert d["fromCache"] is False and "fetchedAt" in d
    assert client.get("/api/ga-versions").get_json()["fromCache"] is True
    assert len(fakes["USEA1"].calls) == 1
    assert client.get("/api/ga-versions?refresh=true").get_json()["fromCache"] is False
    assert len(fakes["USEA1"].calls) == 2


def test_route_lists_page(api):
    client, _ = api
    cmds = client.get("/api/commands").get_json()
    entry = next(c for c in cmds if c["id"] == "ga-versions")
    assert entry["type"] == "ga-versions" and entry["category"] == "Agents"
