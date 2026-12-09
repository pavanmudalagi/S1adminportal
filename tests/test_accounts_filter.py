"""Account Settings Filter: settings / SKU / add-on filters across consoles (s1am.accounts.service)."""
import json
from pathlib import Path

import pytest

from s1am import cli
from s1am.accounts import service as af
from s1am.api.exceptions import SentinelOneError

ACCOUNTS = json.loads((Path(__file__).parent / "fixtures" / "accounts_filter.json").read_text())["accounts"]


class FakeClient:
    """GET /accounts with cursor paging (page_size per page) and the API's sku / module "has any of" filters."""

    def __init__(self, accounts=ACCOUNTS, page_size=2, fail=None, reject_filters=False):
        self.accounts, self.page_size, self.fail, self.reject_filters = accounts, page_size, fail, reject_filters
        self.calls = []

    def request(self, method, path, params=None, payload=None):
        assert method == "GET" and path == "accounts", "the filter must only ever read accounts"
        p = dict(params or {})
        self.calls.append(p)
        if self.fail:
            raise self.fail
        if self.reject_filters and ("sku" in p or "module" in p):
            raise SentinelOneError("HTTP 400 for GET https://x/accounts", status_code=400)
        rows = self.accounts
        if "sku" in p:
            want = set(p["sku"].split(","))
            rows = [a for a in rows if want & {b["name"] for b in a["licenses"]["bundles"]}]
        if "module" in p:
            want = set(p["module"].split(","))
            rows = [a for a in rows if want & {m["name"] for m in a["licenses"]["modules"]}]
        start = int(p.get("cursor") or 0)
        page = rows[start:start + self.page_size]
        nxt = start + self.page_size
        return {"data": page, "pagination": {"totalItems": len(rows), "nextCursor": str(nxt) if nxt < len(rows) else None}}

    def paginate(self, path, params=None, page_limit=None):
        from s1am.api.client import SentinelOneClient
        return SentinelOneClient.paginate(self, path, params, page_limit)


def names(raw, client=None):
    f, errors = af.normalize_filters(raw)
    assert errors == []
    res = af.filter_console(client or FakeClient(), "USEA1", f)
    assert res["error"] is None
    return sorted(r["name"].split()[0] for r in res["rows"])


# ── each filter alone ────────────────────────────────────────────────────────

@pytest.mark.parametrize("group, values, expected", [
    ("remote_shell_availability", ["Disabled"], ["Bravo"]),
    ("remote_shell_availability", ["enabled"], ["Acme", "Charlie", "Echo", "Foxtrot"]),     # case-insensitive
    ("marketplace_access_status", ["Available"], ["Acme", "Bravo", "Charlie", "Echo", "Foxtrot"]),
    ("account_level_ranger", ["Account"], ["Bravo"]),
    ("dv_retention", ["14 Days", "90 Days"], ["Acme", "Charlie", "Foxtrot"]),             # several values: any of them
    ("malicious_data_retention", ["365 Days"], ["Acme", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]),
])
def test_each_setting_filter_alone(group, values, expected):
    assert names({"settings": {group: values}}) == expected


def test_not_set_matches_accounts_without_the_setting():
    assert names({"settings": {"dv_retention": ["Not set"]}}) == ["Bravo", "Delta"]
    assert names({"settings": {"remote_shell_availability": "Not set,Disabled"}}) == ["Bravo", "Delta"]


def test_sku_any_and_all():
    assert names({"skus": ["complete", "core"]}) == ["Acme", "Charlie", "Delta", "Echo", "Foxtrot"]
    assert names({"skus": ["complete", "control"], "skus_mode": "all"}) == ["Acme"]
    assert names({"skus": ["Endpoint Security - Control"]}) == ["Acme", "Bravo"]           # display names resolve


def test_addons_all_any_and_not():
    assert names({"addons": ["purple_ai", "rso"]}) == ["Acme", "Bravo", "Charlie", "Echo"]
    assert names({"addons": ["purple_ai", "ranger"], "addons_mode": "all"}) == ["Acme"]
    assert names({"without_addons": ["purple_ai"]}) == ["Bravo", "Delta", "Echo", "Foxtrot"]
    assert names({"addons": ["Binary Vault - Benign Files"]}) == ["Delta"]                 # filter-only add-on


def test_state_active_or_expired():
    assert names({"states": ["active"]}) == ["Acme", "Bravo", "Charlie", "Delta", "Echo"]
    assert names({"states": "expired"}) == ["Foxtrot"]
    assert names({"states": ["Inactive"]}) == ["Foxtrot"]                                   # inactive = expired
    assert names({"states": ["active", "expired"]}) == ["Acme", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]
    assert names({"states": ["expired"], "skus": ["complete"]}) == ["Foxtrot"]
    assert names({"states": ["active"], "settings": {"dv_retention": ["90 Days"]}}) == ["Charlie"]
    _, errors = af.normalize_filters({"states": ["deleted"]})
    assert errors and "deleted" in errors[0]


def test_account_type_trial_or_paid():
    assert names({"account_types": ["Trial"]}) == ["Echo"]
    assert names({"account_types": "paid"}) == ["Acme", "Bravo", "Charlie", "Delta", "Foxtrot"]      # case-insensitive
    assert names({"account_types": ["Trial", "Paid"]}) == ["Acme", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]
    assert names({"account_types": ["Paid"], "states": ["expired"]}) == ["Foxtrot"]
    _, errors = af.normalize_filters({"account_types": ["free"]})
    assert errors and "free" in errors[0]


# ── AND combinations ─────────────────────────────────────────────────────────

def test_filters_combine_with_and():
    raw = {"settings": {"remote_shell_availability": ["Enabled"], "account_level_ranger": ["Site"]},
           "skus": ["complete"], "addons": ["purple_ai"], "without_addons": ["vigilance"]}
    assert names(raw) == ["Acme"]
    raw["without_addons"] = []
    assert names(raw) == ["Acme", "Charlie"]
    assert names({"settings": {"dv_retention": ["14 Days"]}, "addons": ["ranger", "rso"], "addons_mode": "all"}) == []


def test_bad_filters_are_reported():
    _, errors = af.normalize_filters({"settings": {"nope": ["x"]}, "addons_mode": "most",
                                      "addons": ["rso"], "without_addons": ["rso"]})
    assert len(errors) == 3


# ── fetching ─────────────────────────────────────────────────────────────────

def test_pages_are_followed_and_sku_module_narrow_the_download():
    client = FakeClient(page_size=2)
    assert names({}, client) == ["Acme", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]
    assert [c.get("cursor") for c in client.calls] == [None, "2", "4"]
    assert all(c["limit"] == 1000 for c in client.calls)
    client = FakeClient(page_size=2)
    assert names({"skus": ["complete", "control"], "skus_mode": "all", "addons": ["ranger"]}, client) == ["Acme"]
    assert client.calls[0]["sku"] == "complete,control" and client.calls[0]["module"] == "ranger"


def test_a_console_that_rejects_sku_module_is_filtered_locally():
    client = FakeClient(reject_filters=True)
    assert names({"addons": ["vigilance"]}, client) == ["Charlie"]
    assert "module" in client.calls[0] and "module" not in client.calls[-1]


# ── several consoles ─────────────────────────────────────────────────────────

def test_one_console_failing_does_not_stop_the_others():
    clients = {"USEA1": FakeClient(), "Staging": FakeClient(ACCOUNTS[:2]),
               "EUCE1": FakeClient(fail=SentinelOneError("HTTP 401 for GET https://euce1.example/web/api/v2.1/accounts", status_code=401))}

    def client_for(c):
        if c == "APNE1":
            raise ValueError("No API token configured")
        return clients[c]

    f, _ = af.normalize_filters({"settings": {"remote_shell_availability": ["Enabled"]}})
    seen = []
    res = af.run(["Staging", "USEA1", "EUCE1", "APNE1"], f, client_for, on_result=lambda r: seen.append(r["console"]))
    by = {c["console"]: c for c in res["consoles"]}
    assert [c["console"] for c in res["consoles"]] == ["USEA1", "EUCE1", "APNE1", "Staging"]   # Staging last
    assert by["USEA1"]["count"] == 4 and by["Staging"]["count"] == 1
    assert by["EUCE1"]["error"] == "HTTP 401" and by["APNE1"]["error"] == "No API token configured"
    assert res["total"] == 5 and {r["console"] for r in res["rows"]} == {"USEA1", "Staging"}
    assert sorted(seen) == sorted(by)


def test_options_take_the_catalog_and_add_what_consoles_show():
    rows = [af.filter_row(a, "X") for a in ACCOUNTS]
    rows[0]["skuKeys"].append("singularity_identity"); rows[0]["skus"].append("Singularity Identity")
    rows[0]["settings"]["marketplace_access_status"] = "Unavailable"
    o = af.options(rows)
    assert {"complete", "core", "ranger_ad", "prompt_employees", "singularity_identity"} <= {s["name"] for s in o["skus"]}
    assert {"purple_ai", "binary_vault_benign"} <= {a["name"] for a in o["addons"]}
    mp = next(s for s in o["settings"] if s["group"] == "marketplace_access_status")
    assert mp["values"] == ["Available", "Unavailable"]


def test_accounts_table_rows_are_unchanged_by_the_move():
    from s1am.components import app as web
    row = web._account_row(ACCOUNTS[0])
    assert row["skus"] == [{"name": "Endpoint Security - Complete", "qty": 100}, {"name": "Endpoint Security - Control", "qty": None}]
    assert row["totalSurfaces"] == -1 and [s["label"] for s in row["settings"]][:2] == ["Deep Visibility Data Retention", "Malicious Data Retention"]


# ── CLI ──────────────────────────────────────────────────────────────────────

def test_cli_prints_matching_accounts_for_every_console(monkeypatch, capsys):
    monkeypatch.setattr(cli, "build_client", lambda profile=None: FakeClient())
    args = cli.build_parser().parse_args(["accounts-filter", "--consoles", "USEA1,Staging", "--dv-retention", "14 Days,30 Days",
                                          "--addons", "ranger", "--without-addons", "rso"])
    args.func(args)
    out = json.loads(capsys.readouterr().out)
    assert out["total"] == 2 and [c["count"] for c in out["consoles"]] == [1, 1]
    assert out["rows"][0]["name"] == "Acme Example" and out["rows"][0]["settings"]["dv_retention"] == "14 Days"


def test_cli_rejects_bad_filters(monkeypatch):
    args = cli.build_parser().parse_args(["accounts-filter", "--consoles", "USEA1", "--addons", "rso", "--without-addons", "rso"])
    with pytest.raises(ValueError):
        args.func(args)


def test_client_retries_rate_limited_calls(monkeypatch):
    import s1am.api.client as client_mod

    class R:
        def __init__(self, status, headers=None):
            self.status_code, self.headers, self.ok, self.content = status, headers or {}, status < 400, b"{}"
        def json(self):
            return {}
    answers = [R(429, {"Retry-After": "1"}), R(429), R(200)]
    waits = []
    monkeypatch.setattr(client_mod.requests, "request", lambda **kw: answers.pop(0))
    monkeypatch.setattr(client_mod.time, "sleep", waits.append)
    assert client_mod.SentinelOneClient("https://x", "t").request("GET", "accounts") == {}
    assert waits == [1.0, 4]
    answers[:] = [R(429)] * 3
    with pytest.raises(SentinelOneError):
        client_mod.SentinelOneClient("https://x", "t").request("GET", "accounts")


# ── web routes ───────────────────────────────────────────────────────────────

@pytest.fixture
def web(monkeypatch):
    import s1am.components.app as a
    from s1am.api.config import Config
    monkeypatch.setattr(Config, "list_profiles", classmethod(lambda cls: ["Staging", "USEA1", "EUCE1", "salesforce"]))
    monkeypatch.setattr(Config, "section", classmethod(lambda cls, name: {} if name == "salesforce" else {"s1_base_url": f"https://{name.lower()}.example"}))
    monkeypatch.setattr(a, "_load_labels", lambda: {"USEA1": "US East 1"})
    clients = {"USEA1": FakeClient(), "Staging": FakeClient(ACCOUNTS[:3])}

    def build(console):
        if console == "EUCE1":
            raise RuntimeError("Console 'EUCE1' has no base URL or API token configured.")
        return clients[console]
    monkeypatch.setattr(a, "_build_client_for_console", build)
    monkeypatch.setattr(a, "_AF_CACHE", {})
    return a, a.app.test_client(), clients


def _events(resp):
    return [json.loads(line[6:]) for line in resp.get_data(as_text=True).splitlines() if line.startswith("data: ")]


def test_stream_reports_each_console_and_errors_without_stopping(web):
    a, api, clients = web
    r = api.post("/api/accounts-filter/stream", json={"profiles": "__all__", "filters": {"addons": ["purple_ai"]}})
    assert r.status_code == 200 and r.mimetype == "text/event-stream"
    ev = _events(r)
    assert ev[0] == {"__total__": 3, "consoles": ["USEA1", "EUCE1", "Staging"]}
    by = {e["console"]: e for e in ev[1:-1]}
    assert by["USEA1"]["count"] == 2 and by["USEA1"]["label"] == "US East 1"
    assert by["Staging"]["count"] == 2 and {x["name"] for x in by["Staging"]["rows"]} == {"Acme Example", "Charlie Example"}
    assert "no base URL or API token" in by["EUCE1"]["error"]
    assert ev[-1] == {"__done__": True, "total": 4}
    assert "secret" not in r.get_data(as_text=True)


def test_stream_reuses_the_download_when_only_local_filters_change(web):
    a, api, clients = web
    first = _events(api.post("/api/accounts-filter/stream", json={"profiles": ["USEA1"], "filters": {"addons": ["ranger"]}}))
    assert first[1]["cached"] is False
    calls = len(clients["USEA1"].calls)
    ev = _events(api.post("/api/accounts-filter/stream", json={"profiles": ["USEA1"],
                 "filters": {"addons": ["ranger"], "settings": {"dv_retention": ["30 Days"]}}}))
    assert len(clients["USEA1"].calls) == calls and ev[1]["cached"] is True and ev[1]["count"] == 1


def test_stream_rejects_bad_input(web):
    a, api, _ = web
    assert api.post("/api/accounts-filter/stream", json={"profiles": [], "filters": {}}).status_code == 400
    r = api.post("/api/accounts-filter/stream", json={"profiles": ["USEA1"], "filters": {"addons_mode": "most"}})
    assert r.status_code == 400 and "addons_mode" in r.get_json()["error"]


def test_options_route_lists_consoles_staging_last_and_the_catalog(web):
    a, api, _ = web
    o = api.get("/api/accounts-filter/options").get_json()
    assert o["consoles"] == ["USEA1", "EUCE1", "Staging"]
    assert {"complete", "core"} <= {s["name"] for s in o["skus"]} and len(o["settings"]) == 5


def test_excel_export_keeps_names_as_text_and_lists_the_consoles(web):
    import io
    import openpyxl
    a, api, _ = web
    r = api.post("/api/accounts-filter/export.xlsx", json={
        "columns": ["Console", "Account name", "Active agents"],
        "rows": [["USEA1", '=HYPERLINK("x")', 5], ["Staging", "Bravo", 0]],
        "summary": [{"console": "USEA1", "count": 1, "fetched": 9, "seconds": 1.2, "error": None},
                    {"console": "EUCE1", "count": 0, "fetched": 0, "seconds": 0, "error": "HTTP 401"}],
        "cli": "s1am accounts-filter --consoles USEA1,EUCE1 --addons vigilance"})
    assert r.status_code == 200 and r.mimetype.endswith("spreadsheetml.sheet")
    wb = openpyxl.load_workbook(io.BytesIO(r.data))
    ws, cs = wb["Accounts"], wb["Consoles"]
    assert [c.value for c in ws[1]] == ["Console", "Account name", "Active agents"]
    assert ws["B2"].value == '=HYPERLINK("x")' and ws["B2"].data_type == "s" and ws["C2"].value == 5
    assert ws.freeze_panes == "A2"
    assert [c.value for c in cs[3]] == ["EUCE1", 0, 0, 0, "HTTP 401"]
    assert any(c.value and c.value.startswith("s1am accounts-filter") for c in cs["A"])
    assert api.post("/api/accounts-filter/export.xlsx", json={"columns": [], "rows": []}).status_code == 400
