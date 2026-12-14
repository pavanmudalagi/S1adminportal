"""--search and --columns on list-accounts, list-sites and list-agents."""
import json

import pytest

from s1am import cli
from s1am.components import app as web


class FakeClient:
    def __init__(self, response):
        self.response, self.calls = response, []

    def request(self, method, path, params=None, payload=None):
        self.calls.append(("request", method, path, dict(params or {})))
        return self.response

    def paginate(self, path, params=None):
        self.calls.append(("paginate", "GET", path, dict(params or {})))
        return [self.response, self.response]


def _run(monkeypatch, capsys, argv, response):
    fake = FakeClient(response)
    monkeypatch.setattr(cli, "build_client", lambda profile=None: fake)
    args = cli.build_parser().parse_args(argv)
    args.func(args)
    return fake.calls, json.loads(capsys.readouterr().out)


ACCOUNTS = {"data": [{"id": "1", "name": "Acme", "state": "active", "licenses": {"bundles": ["core"]}}],
            "pagination": {"totalItems": 1, "nextCursor": None}}
SITES = {"data": {"allSites": {"totalLicenses": 5}, "sites": [{"id": "9", "name": "HQ", "state": "active"}]},
         "pagination": {"totalItems": 1}}


@pytest.mark.parametrize("cmd, path, param", [
    ("list-accounts", "accounts", "name__contains"),
    ("list-sites", "sites", "name__contains"),
    ("list-agents", "agents", "computerName__contains"),
])
def test_search_sends_the_endpoints_contains_filter(monkeypatch, capsys, cmd, path, param):
    calls, _ = _run(monkeypatch, capsys, [cmd, "--search", "acme", "--limit", "5"], {"data": []})
    assert calls == [("request", "GET", path, {param: "acme", "limit": 5})]


def test_no_search_sends_no_filter(monkeypatch, capsys):
    calls, _ = _run(monkeypatch, capsys, ["list-accounts"], {"data": []})
    assert calls[0][3] == {}


def test_columns_keep_only_named_fields_in_order(monkeypatch, capsys):
    _, out = _run(monkeypatch, capsys, ["list-accounts", "--columns", "name, id,licenses.bundles,missing"], ACCOUNTS)
    assert out["data"] == [{"name": "Acme", "id": "1", "licenses.bundles": ["core"], "missing": None}]
    assert list(out["data"][0]) == ["name", "id", "licenses.bundles", "missing"]
    assert out["pagination"] == ACCOUNTS["pagination"]              # everything around the rows is unchanged


def test_columns_on_sites_filter_the_nested_sites_list(monkeypatch, capsys):
    _, out = _run(monkeypatch, capsys, ["list-sites", "--columns", "id,name"], SITES)
    assert out["data"]["sites"] == [{"id": "9", "name": "HQ"}]
    assert out["data"]["allSites"] == {"totalLicenses": 5}


def test_columns_apply_to_every_page_with_all(monkeypatch, capsys):
    calls, out = _run(monkeypatch, capsys, ["list-agents", "--all", "--columns", "id"], ACCOUNTS)
    assert calls[0][0] == "paginate"
    assert [p["data"] for p in out] == [[{"id": "1"}], [{"id": "1"}]]


def test_without_columns_the_response_is_untouched(monkeypatch, capsys):
    _, out = _run(monkeypatch, capsys, ["list-sites"], SITES)
    assert out == SITES


@pytest.mark.parametrize("cmd_id", ["list-sites", "list-agents"])   # list-accounts left the web UI; its CLI command stays
def test_the_web_forms_search_and_columns_parse(cmd_id):
    cmd = next(c for c in web.COMMANDS if c["id"] == cmd_id)
    argv = cmd["build_args"]({"search": "acme", "columns": "id,name", "limit": "10", "all_pages": True})
    args = cli.build_parser().parse_args(argv)
    assert (args.search, args.columns, args.limit, args.all) == ("acme", "id,name", 10, True)
