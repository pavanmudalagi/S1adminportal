"""Console SKUs & Modules (list-console-modules) and the client's retry of reads that time out."""
import json

import pytest
import requests

import s1am.api.client as client_mod
from s1am import cli
from s1am.api.exceptions import SentinelOneError


class R:
    status_code, headers, ok, content = 200, {}, True, b"{}"

    def json(self):
        return {}


def _client(monkeypatch, answers):
    calls, waits = [], []

    def fake(**kw):
        calls.append(kw["method"])
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(client_mod.requests, "request", fake)
    monkeypatch.setattr(client_mod.time, "sleep", waits.append)
    return client_mod.SentinelOneClient("https://x.example", "secret-token"), calls, waits


def test_a_read_that_times_out_is_tried_again(monkeypatch):
    c, calls, waits = _client(monkeypatch, [requests.ReadTimeout("read timed out"), requests.ConnectionError("reset"), R()])
    assert c.request("GET", "accounts") == {}
    assert len(calls) == 3 and waits == [2, 4]


def test_a_read_that_keeps_timing_out_gives_a_short_message(monkeypatch):
    c, calls, _ = _client(monkeypatch, [requests.ReadTimeout("HTTPSConnectionPool(host='x.example'): Read timed out")] * 3)
    with pytest.raises(SentinelOneError) as e:
        c.request("GET", "accounts")
    assert str(e.value) == "The console did not answer within 30 s (tried 3 times)"
    assert "x.example" not in str(e.value) and "secret-token" not in str(e.value)
    assert len(calls) == 3


def test_a_write_is_never_sent_twice(monkeypatch):
    c, calls, _ = _client(monkeypatch, [requests.ReadTimeout("read timed out"), R()])
    with pytest.raises(SentinelOneError):
        c.request("PUT", "accounts/1", payload={"data": {}})
    assert calls == ["PUT"]


class FakeClient:
    def __init__(self, n, fail=None):
        self.n, self.fail, self.limits = n, fail, []

    def paginate(self, path, params=None, page_limit=None):
        self.limits.append(params["limit"])
        if self.fail:
            raise self.fail
        acct = {"licenses": {"bundles": [{"displayName": "Complete"}], "modules": [{"displayName": "Purple AI"}],
                             "settings": [{"groupName": "dv_retention", "settingGroupDisplayName": "DV Retention"}]}}
        return [{"data": [acct] * self.n}]


def test_every_console_is_listed_in_order_and_a_failure_is_its_own_column(monkeypatch, capsys):
    clients = {"USEA1": FakeClient(3), "APNE2": FakeClient(0, SentinelOneError("The console did not answer within 30 s")),
               "EUCE1": FakeClient(1), "BAD": ValueError("No API token for BAD")}

    def build(profile=None):
        c = clients[profile]
        if isinstance(c, Exception):
            raise c
        return c
    monkeypatch.setattr(cli, "build_client", build)
    args = cli.build_parser().parse_args(["list-console-modules", "--profiles", "USEA1,APNE2,EUCE1,BAD"])
    args.func(args)
    out = json.loads(capsys.readouterr().out)
    assert [r["console"] for r in out] == ["USEA1", "APNE2", "EUCE1", "BAD"]
    assert out[0]["accounts"] == 3 and out[0]["error"] == "" and "Complete" in out[0]["bundles"]
    assert out[1]["accounts"] is None and out[1]["error"] == "The console did not answer within 30 s" and out[1]["bundles"] == "—"
    assert out[3]["error"] == "No API token for BAD"
    assert clients["USEA1"].limits == [1000]


def test_web_stream_reads_every_account_and_reports_errors_in_their_own_column(monkeypatch):
    import types
    import s1am.api.client as cm
    import s1am.components.app as a
    made = {}

    def cfg(profile=None):
        return None if profile == "NOTOKEN" else types.SimpleNamespace(
            base_url=f"https://{profile.lower()}.example", api_token="secret-token", api_path="/web/api/v2.1",
            timeout=30, verify_ssl=True, auth_prefix="")

    class C(FakeClient):
        def __init__(self, base_url, **kw):
            super().__init__(1500)
            made[base_url] = self
    monkeypatch.setattr(a, "_load_config_silent", cfg)
    monkeypatch.setattr(a, "_load_labels", lambda: {})
    monkeypatch.setattr(cm, "SentinelOneClient", C)
    resp = a.app.test_client().post("/api/console-modules-stream", json={"profiles": ["USEA1", "NOTOKEN"]})
    events = [json.loads(line[6:]) for line in resp.get_data(as_text=True).splitlines() if line.startswith("data: ")]
    rows = {e["console"]: e for e in events if "console" in e}
    assert rows["USEA1"]["accounts"] == 1500 and rows["USEA1"]["error"] == ""
    assert made["https://usea1.example"].limits == [1000]
    assert rows["NOTOKEN"]["accounts"] is None and "No API token" in rows["NOTOKEN"]["error"]
    assert "secret-token" not in resp.get_data(as_text=True)


def test_licenses_are_listed_one_per_line_with_family_and_quantity_like_the_console():
    from s1am.licenses import license_rows
    unl = lambda name, surf: {"name": name, "displayName": surf[0], "surfaces": [{"name": surf[1], "count": -1}]}
    accounts = [
        {"licenses": {"bundles": [unl("complete", ("Endpoint Security - Complete", "Total Agents")), unl("prompt_employees", ("Prompt for Employees", "Total Employees")),
                                  {"name": "singularity_data_lake", "displayName": "Data Ingest", "surfaces": [{"name": "Average GB/Day", "count": 10}, {"name": "Long-Range Query Credits", "count": 0}]}],
                      "modules": [{"name": "cloud_funnel", "displayName": "Cloud Funnel"}]}},
        {"licenses": {"bundles": [{"name": "complete", "displayName": "Endpoint Security - Complete", "surfaces": [{"name": "Total Agents", "count": 500}]},
                                  {"name": "singularity_data_lake", "displayName": "Data Ingest", "surfaces": [{"name": "Average GB/Day", "count": 30}, {"name": "Long-Range Query Credits", "count": 0}]}],
                      "modules": []}},
        {"licenses": None},
    ]
    rows = {r["license"]: r for r in license_rows(accounts)}
    assert rows["Endpoint Security - Complete"] == {"license": "Endpoint Security - Complete", "family": "Endpoint Security", "type": "License", "accounts": 2, "quantity": "Unlimited Total Agents"}
    assert rows["Prompt for Employees"]["family"] == "AI Security" and rows["Prompt for Employees"]["quantity"] == "Unlimited Total Employees"
    assert rows["Data Ingest"]["family"] == "AI SIEM" and rows["Data Ingest"]["quantity"] == "40 Average GB/Day, 0 Long-Range Query Credits"
    assert rows["Cloud Funnel"]["type"] == "Module" and rows["Cloud Funnel"]["quantity"] == "—" and rows["Cloud Funnel"]["accounts"] == 1
    assert [r["type"] for r in license_rows(accounts)] == ["License"] * 3 + ["Module"]          # licenses first, then modules


def test_every_sku_and_prompt_bundle_has_a_known_family():
    from s1am import licenses
    for s in licenses.SKUS + licenses.PROMPT_BUNDLES:
        assert licenses.product_family(s["name"], s["displayName"]) != "Other", s["name"]
    assert licenses.product_family("", "Something New") == "Other"


def test_the_console_row_carries_the_license_lines(monkeypatch):
    class C:
        def paginate(self, path, params=None, page_limit=None):
            return [{"data": [{"licenses": {"bundles": [{"name": "control", "displayName": "Endpoint Security - Control", "surfaces": [{"name": "Total Agents", "count": -1}]}], "modules": []}}]}]
    row = cli.console_modules_row(C(), "USEA1")
    assert row["licenses"][0]["family"] == "Endpoint Security" and row["bundles"] == "Endpoint Security - Control"       # the old columns stay for the CLI
    assert cli.console_modules_row(RuntimeError("no token"), "X")["licenses"] == []
