"""Web shell routes that every page relies on."""
import pytest


@pytest.fixture
def api(monkeypatch):
    import s1am.components.app as a
    from s1am.api.config import Config
    monkeypatch.setattr(Config, "list_profiles", classmethod(lambda cls: ["Staging", "EUCE1", "salesforce", "eap"]))
    monkeypatch.setattr(Config, "section", classmethod(lambda cls, name: {"Staging": {"s1_base_url": "https://usea1-nabl-staging.sentinelone.net/"},
                                                                          "EUCE1": {"s1_base_url": "https://euce1-x.sentinelone.net", "s1_api_token": "secret-not-returned"},
                                                                          "salesforce": {"login_url": "https://login.salesforce.com"},
                                                                          "eap": {"sender_name": "x"}}.get(name, {})))
    monkeypatch.setattr(a, "_load_labels", lambda: {"Staging": "Staging console"})
    return a.app.test_client()


def test_profiles_carry_console_url_but_never_tokens(api):
    r = api.get("/api/profiles")
    assert r.status_code == 200
    profiles = {p["id"]: p for p in r.json["profiles"]}
    assert profiles["Staging"] == {"id": "Staging", "name": "Staging console", "url": "https://usea1-nabl-staging.sentinelone.net"}
    assert profiles["EUCE1"]["url"] == "https://euce1-x.sentinelone.net" and "secret" not in r.data.decode()
    # [salesforce] and [eap] are settings sections, not consoles: never in the console pickers or "All Consoles"
    assert set(profiles) == {"Staging", "EUCE1"}


class _FakeAccountsClient:
    """GET /accounts with a cursor, two pages, the real response shape."""

    def __init__(self):
        self.calls = []

    def paginate(self, path, params=None, page_limit=None):
        pages, params = [], dict(params or {})
        while True:
            pages.append(self.request("GET", path, params=params))
            nxt = pages[-1]["pagination"]["nextCursor"]
            if not nxt:
                return pages
            params["cursor"] = nxt

    def request(self, method, path, params=None, payload=None):
        self.calls.append(dict(params or {}))
        assert path == "accounts" and params["limit"] == 1000
        page2 = params.get("cursor") == "c1"
        acc = lambda i, **kw: {"id": str(i), "name": kw.get("name", f"Acct {i}"), "state": kw.get("state", "active"), "accountType": "Paid",
                               "usageType": kw.get("usage", "customer"), "billingMode": "subscription", "activeAgents": i * 10, "numberOfSites": 1,
                               "createdAt": "2023-11-14T10:00:00.000000Z", "expiration": kw.get("exp"), "unlimitedExpiration": kw.get("exp") is None,
                               "salesforceId": "001X", "licenses": {
                                   "bundles": [{"displayName": "Endpoint Security - Complete", "name": "complete", "totalSurfaces": kw.get("surf", 2000), "surfaces": []},
                                               {"displayName": "CNS Pro", "name": "cns_pro", "totalSurfaces": 1}],
                                   "modules": [{"displayName": "Vulnerability Management", "name": "vm"}, {"displayName": "Remote Script Orchestration", "name": "rso"}] if kw.get("vm", True) else [],
                                   "settings": [{"settingGroupDisplayName": "Remote Shell", "displayName": "Enabled"},
                                                {"settingGroupDisplayName": "Deep Visibility Data Retention", "displayName": "14 Days"},
                                                {"settingGroupDisplayName": "Zzz Custom", "displayName": "x"},
                                                {"settingGroupDisplayName": "Malicious Data Retention", "displayName": "365 Days"}]}}
        data = [acc(3, usage="mssp", surf=-1, exp="2033-11-17T05:29:00Z")] if page2 else [acc(1, name="Re-Solved"), acc(2, vm=False, state="expired")]
        return {"data": data, "pagination": {"nextCursor": None if page2 else "c1", "totalItems": 3}}


@pytest.fixture
def acct_api(monkeypatch):
    import s1am.components.app as a
    fake = _FakeAccountsClient()
    monkeypatch.setattr(a, "_build_client_for_console", lambda code: fake)
    monkeypatch.setattr(a, "_load_labels", lambda: {"USEA1": "US East 1"})
    a._ACCT_CACHE.clear()
    from s1am.api.config import Config
    monkeypatch.setattr(Config, "section", classmethod(lambda cls, name: {"s1_base_url": "https://usea1-x.sentinelone.net"}))
    return a.app.test_client(), fake


def test_accounts_table_normalises_and_caches(acct_api):
    api, fake = acct_api
    assert api.get("/api/accounts/table").status_code == 400           # no active console, none named
    r = api.get("/api/accounts/table?console=USEA1")
    assert r.status_code == 200
    d = r.json
    assert d["console"] == "USEA1" and d["label"] == "US East 1" and d["console_url"] == "https://usea1-x.sentinelone.net"
    assert d["total"] == 3 and len(fake.calls) == 2 and fake.calls[1]["cursor"] == "c1" and d["cached"] is False
    rows = {x["id"]: x for x in d["rows"]}
    one = rows["1"]
    assert one["name"] == "Re-Solved" and one["skus"] == [{"name": "Endpoint Security - Complete", "qty": 2000}, {"name": "CNS Pro", "qty": 1}]
    assert one["totalSurfaces"] == 2001 and one["expiration"] is None and one["modules"] == ["Vulnerability Management", "Remote Script Orchestration"]
    # settings in our fixed order, then the rest alphabetically
    assert [s["label"] for s in one["settings"]] == ["Deep Visibility Data Retention", "Malicious Data Retention", "Remote Shell", "Zzz Custom"]
    three = rows["3"]
    assert three["totalSurfaces"] == -1 and three["skus"][0]["qty"] is None and three["expiration"] == "2033-11-17T05:29:00Z" and three["usageType"] == "mssp"
    assert rows["2"]["modules"] == [] and rows["2"]["state"] == "expired"
    # second read is served from the cache; refresh=1 re-reads
    assert api.get("/api/accounts/table?console=USEA1").json["cached"] is True and len(fake.calls) == 2
    assert api.get("/api/accounts/table?console=USEA1&refresh=1").json["cached"] is False and len(fake.calls) == 4
    assert "secret" not in r.data.decode()


def test_run_failure_is_non_2xx_with_exit_code_and_no_local_paths(monkeypatch):
    import subprocess
    import s1am.components.app as a
    monkeypatch.setattr(a, "_active_profile", lambda: None)
    boom = f"Traceback:\n  File \"{a.BASE_DIR}/src/s1am/cli.py\", line 3\nError: broken"
    monkeypatch.setattr(a.subprocess, "run", lambda *x, **k: subprocess.CompletedProcess(x, 2, stdout="", stderr=boom))
    r = a.app.test_client().post("/api/run", json={"command": "list-accounts", "fields": {}})
    assert r.status_code == 502 and r.json["success"] is False and r.json["exit_code"] == 2
    assert str(a.BASE_DIR) not in r.json["error"] and 'File "src/s1am/cli.py"' in r.json["error"]
    # the child process always gets src/ on PYTHONPATH, so `python -m s1am` works without `pip install -e .`
    with a.app.test_request_context():
        assert a._session_env()["PYTHONPATH"].split(a.os.pathsep)[0] == str(a.BASE_DIR / "src")


def test_slow_summary_answers_503_then_retry_gets_the_result(monkeypatch):
    import threading
    import s1am.components.app as a
    monkeypatch.setattr(a, "SUMMARY_DEADLINE", 0.2)
    gate, calls = threading.Event(), []
    def slow():
        calls.append(1); gate.wait(5); return {"ok": True}
    payload, err = a._summary_with_deadline(("t", b"q"), slow, "test summary")
    assert payload is None and err[1] == 503 and err[0]["pending"] and "Retry" in err[0]["error"]
    gate.set()
    payload, err = a._summary_with_deadline(("t", b"q"), slow, "test summary")
    assert err is None and payload == {"ok": True} and len(calls) == 1      # the retry picked up the same computation
    payload, err = a._summary_with_deadline(("t", b"q"), lambda: 1 / 0, "test summary")
    assert payload is None and err[1] == 500 and "could not be built" in err[0]["error"]


def test_run_rejects_bad_limits_times_and_payloads_before_running(monkeypatch):
    import s1am.components.app as a
    ran = []
    monkeypatch.setattr(a.subprocess, "run", lambda *x, **k: ran.append(x))
    c = a.app.test_client()
    for fields, needle in [({"limit": "0"}, "whole number"), ({"limit": "-5"}, "whole number"), ({"limit": "1.5"}, "whole number")]:
        r = c.post("/api/run", json={"command": "list-accounts", "fields": fields})
        assert r.status_code == 400 and needle in r.json["error"]
    r = c.post("/api/run", json={"command": "raw", "fields": {"method": "POST", "path": "sites", "payload": "{bad"}})
    assert r.status_code == 400 and "invalid JSON" in r.json["error"]
    r = c.post("/api/run", json={"command": "raw", "fields": {"method": "GET", "path": "sites", "payload": "{}"}})
    assert r.status_code == 400 and "GET request sends no payload" in r.json["error"]
    assert a._field_errors({"fields": [{"id": "start_time", "label": "Start Time"}]}, {"start_time": "36h"}) == []
    assert a._field_errors({"fields": [{"id": "start_time", "label": "Start Time"}]}, {"start_time": "2026-12-01T09:00Z"}) == []
    assert a._field_errors({"fields": [{"id": "start_time", "label": "Start Time"}]}, {"start_time": "yesterday"})
    assert ran == []


def test_add_console_checks_name_and_https_url(monkeypatch):
    import s1am.components.app as a
    from s1am.api.config import Config
    saved = []
    monkeypatch.setattr(Config, "save_profile", classmethod(lambda cls, name, **kw: saved.append((name, kw))))
    c = a.app.test_client()
    assert c.post("/api/console", json={"name": "X1", "base_url": "http://x.sentinelone.net"}).status_code == 400
    assert c.post("/api/console", json={"name": "X1", "base_url": "not a url"}).status_code == 400
    assert c.post("/api/console", json={"name": "salesforce", "base_url": "https://x.sentinelone.net"}).status_code == 400
    assert c.post("/api/console", json={"name": "has space", "base_url": "https://x.sentinelone.net"}).status_code == 400
    assert saved == []
    assert c.post("/api/console", json={"name": "X1", "base_url": "https://x.sentinelone.net/"}).json["success"] is True
    assert saved[0][0] == "X1" and saved[0][1]["base_url"] == "https://x.sentinelone.net"
