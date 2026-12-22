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
    assert profiles["Staging"] == {"id": "Staging", "name": "Staging console", "url": "https://usea1-nabl-staging.sentinelone.net",
                                   "has_token": False, "shared": False}
    assert profiles["EUCE1"]["url"] == "https://euce1-x.sentinelone.net" and profiles["EUCE1"]["has_token"] is True and "secret" not in r.data.decode()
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
    r = a.app.test_client().post("/api/run", json={"command": "list-sites", "fields": {}})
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
        r = c.post("/api/run", json={"command": "list-sites", "fields": fields})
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


# ── Accounts cleanup ──────────────────────────────────────────────────────────
def test_accounts_tabs_are_the_five_that_remain_in_order():
    import s1am.components.app as a
    assert [c["id"] for c in a.COMMANDS if c["category"] == "Accounts"] == [
        "accounts", "accounts-filter", "edit-account", "list-console-modules", "lookup-accounts-bulk"]
    labels = {c["id"]: c["label"] for c in a.COMMANDS}
    assert labels["accounts-filter"] == "Settings Filter" and labels["lookup-accounts-bulk"] == "Bulk lookup (Excel/CSV)"


def test_status_says_why_a_console_cannot_run(monkeypatch):
    import s1am.components.app as a
    c = a.app.test_client()
    monkeypatch.setattr(a, "_resolved_creds", lambda: ("", "", "", ""))
    monkeypatch.setattr(a, "_active_profile", lambda: None)
    assert c.get("/api/status").json["console_state"] == "none"
    monkeypatch.setattr(a, "_active_profile", lambda: "CACE1")
    assert c.get("/api/status").json["console_state"] == "no_credentials"
    monkeypatch.setattr(a, "_resolved_creds", lambda: ("https://x.example", "", "", ""))
    assert c.get("/api/status").json["console_state"] == "no_token"
    monkeypatch.setattr(a, "_resolved_creds", lambda: ("https://x.example", "SECRET-VALUE-123", "", ""))
    s = c.get("/api/status").json
    assert s["console_state"] == "ok" and s["base_url"] == "https://x.example" and "SECRET-VALUE-123" not in str(s)


def test_profile_switch_returns_the_same_status_as_status(monkeypatch):
    import s1am.components.app as a
    monkeypatch.setattr(a, "_resolved_creds", lambda: ("https://x.example", "tok", "", ""))
    r = a.app.test_client().post("/api/profile", json={"profile": ""})
    assert r.status_code == 200 and r.json["success"] is True and r.json["base_url"] == "https://x.example" and "console_state" in r.json


class _Rec:
    def __init__(self, current): self.current, self.calls = current, []
    def request(self, m, path, params=None, payload=None):
        self.calls.append((m, path)); return {"data": self.current}


def test_account_save_is_a_dry_run_by_default_with_before_and_after(monkeypatch):
    import s1am.components.app as a
    rec = _Rec({"name": "Old", "licenses": {"bundles": [], "modules": [{"name": "purple_ai"}], "settings": []}})
    monkeypatch.setattr(a, "_build_client_for_console", lambda c: rec)
    monkeypatch.setattr(a, "_editor_target", lambda b: ("CACE1", "1"))
    r = a.app.test_client().post("/api/account-save", json={"name": "New", "modules": []})
    assert r.status_code == 200 and r.json["dry_run"] is True
    assert r.json["payload"]["data"]["name"] == "New" and r.json["before"]["data"]["name"] == "Old"
    assert r.json["before"]["data"]["licenses"]["modules"] == [{"name": "purple_ai"}]
    assert [m for m, _ in rec.calls] == ["GET"]                 # nothing was written


def test_real_save_and_policy_write_work_on_any_console_and_are_audited(monkeypatch):
    """The Staging-only rule is for agent publishing only; account writes go to any console, audited."""
    import s1am.components.app as a
    rec, audits = _Rec({"name": "Old"}), []
    monkeypatch.setattr(a, "_build_client_for_console", lambda c: rec)
    monkeypatch.setattr(a, "_editor_target", lambda b: ("USEA1", "1"))
    monkeypatch.setattr(a, "_is_staging_console", lambda c: False)
    monkeypatch.setattr(a, "_s1_write_audit", lambda *args: audits.append(args))
    c = a.app.test_client()
    r = c.post("/api/account-save", json={"name": "N", "dry_run": False})
    assert r.status_code == 200 and "PUT" in [m for m, _ in rec.calls]
    r = c.post("/api/account-policy", json={"accountId": "1", "console": "USEA1", "policy": {"a": 1}, "dry_run": False})
    assert r.status_code == 200 and [x[2] for x in audits] == ["account.update", "account.policy.update"]


def test_policy_json_is_validated_and_dry_run_shows_the_change(monkeypatch):
    import s1am.components.app as a
    rec = _Rec({"mitigationMode": "detect", "other": 1})
    monkeypatch.setattr(a, "_build_client_for_console", lambda c: rec)
    c = a.app.test_client()
    body = {"console": "CACE1", "accountId": "1"}
    assert c.post("/api/account-policy", json={**body, "policy": "{bad"}).status_code == 400
    assert c.post("/api/account-policy", json={**body, "policy": "[1]"}).status_code == 400
    assert c.post("/api/account-policy", json={**body, "policy": {}}).status_code == 400
    r = c.post("/api/account-policy", json={**body, "policy": '{"mitigationMode": "protect"}'})
    assert r.status_code == 200 and r.json["dry_run"] and r.json["payload"] == {"data": {"mitigationMode": "protect"}}
    assert r.json["before"] == {"data": {"mitigationMode": "detect"}} and all(m == "GET" for m, _ in rec.calls)


def test_raw_account_hides_credential_like_keys(monkeypatch):
    import s1am.components.app as a
    monkeypatch.setattr(a, "_build_client_for_console", lambda c: _Rec({"id": "1", "name": "A", "apiToken": "SECRET", "x": {"passphrase": "P"}}))
    r = a.app.test_client().get("/api/account-raw?console=CACE1&accountId=1")
    assert r.status_code == 200 and "SECRET" not in r.get_data(as_text=True) and "P\"" not in str(r.json["account"]["x"])


def test_browse_exact_match_keeps_only_equal_names(monkeypatch):
    import s1am.components.app as a
    class C:
        def paginate(self, path, params=None):
            assert params["name__contains"] == "acme"
            return [{"data": [{"id": "1", "name": "Acme"}, {"id": "2", "name": "Acme Corp"}]}]
    monkeypatch.setattr(a, "_build_client_for_console", lambda c: C())
    monkeypatch.setattr(a, "_active_profile", lambda: "CACE1")
    r = a.app.test_client().post("/api/accounts-browse", json={"query": "acme", "exact": True})
    assert [x["id"] for x in r.json["accounts"]] == ["1"] and r.json["total"] == 1 and r.json["nextCursor"] is None


def test_bulk_lookup_template_has_the_two_columns():
    import io, openpyxl
    import s1am.components.app as a
    r = a.app.test_client().get("/api/bulk-lookup-template")
    ws = openpyxl.load_workbook(io.BytesIO(r.data)).active
    assert [c.value for c in ws[1]] == ["Console URL", "Account Name"]
    assert a.app.test_client().get("/api/bulk-lookup-template?format=csv").get_data(as_text=True).startswith("﻿Console URL,Account Name")


def test_every_table_gets_a_column_picker_in_the_page_script():
    """The generic "Choose columns" button (colPicker) is in the page, remembers choices per table and column label,
    and leaves the two tables that have their own pickers alone."""
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "src" / "s1am" / "components" / "templates" / "index.html").read_text(encoding="utf-8")
    assert "const colPicker = (() => {" in html and 's1amColsHidden' in html and ".colsel-bar" in html
    assert 'SKIP = ".acct-table' in html and "colspan" in html.split("const colPicker")[1].split("</script>")[0]


class _CreateRec(_Rec):
    def request(self, m, path, params=None, payload=None):
        self.calls.append((m, path))
        return {"data": []} if m == "GET" else {"data": {"id": "999", "name": payload["data"]["name"]}}


def _create_env(monkeypatch, staging):
    import s1am.components.app as a
    rec, audits = _CreateRec(None), []
    monkeypatch.setattr(a, "_build_client_for_console", lambda c: rec)
    monkeypatch.setattr(a, "_is_staging_console", lambda c: staging)
    monkeypatch.setattr(a, "_s1_write_audit", lambda *args: audits.append(args))
    return a.app.test_client(), rec, audits


def test_account_create_is_a_dry_run_by_default(monkeypatch):
    c, rec, audits = _create_env(monkeypatch, staging=True)
    r = c.post("/api/account-create", json={"console": "STG", "name": "Acme", "unlimitedExpiration": True})
    assert r.status_code == 200 and r.json["dry_run"] is True and r.json["payload"]["data"]["name"] == "Acme"
    assert [m for m, _ in rec.calls] == ["GET"] and audits == []    # name checked, nothing written


def test_real_account_create_works_on_any_console_and_is_audited(monkeypatch):
    c, rec, audits = _create_env(monkeypatch, staging=False)
    r = c.post("/api/account-create", json={"console": "USEA1", "name": "Acme", "unlimitedExpiration": True, "dry_run": False})
    assert r.status_code == 200 and r.json["account"]["id"] == "999"
    assert [m for m, _ in rec.calls] == ["GET", "POST"]
    assert len(audits) == 1 and audits[0][:3] == ("USEA1", "999", "account.create") and audits[0][4] == "ok"


def test_powerquery_calls_use_the_mgmt_token_when_no_powerquery_token_is_saved(monkeypatch):
    import types
    import s1am.components.app as a
    sent = {}

    class R:
        def raise_for_status(self): pass
        def json(self): return {"values": []}

    import requests
    monkeypatch.setattr(requests, "post", lambda url, json, headers, timeout, verify: sent.update(headers) or R())
    cfg = types.SimpleNamespace(base_url="https://x.sentinelone.net", powerquery_token="", api_token="MGMT", verify_ssl=True)
    monkeypatch.setattr(a, "_load_config_silent", lambda profile=None: cfg)
    assert a._probe_third_party_ingest("USEA1", {}, "1h") == [] and sent["Authorization"] == "Bearer MGMT"
    monkeypatch.setattr(a, "_resolved_creds", lambda: ("https://x.sentinelone.net", "MGMT", "", ""))
    assert a.app.test_client().get("/api/status").json["pq_configured"] is True
