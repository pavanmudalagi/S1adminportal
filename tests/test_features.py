"""Feature flags: Accounts only by default, changed only from the command line, UI level only."""
import json
import os
import stat

import pytest

from s1am import features as ft
from s1am.cli import main as cli_main
from s1am.components import app as appmod


@pytest.fixture
def flags(monkeypatch, tmp_path):
    monkeypatch.delenv("S1AM_FEATURES", raising=False)
    path = tmp_path / "cfg" / "features.json"
    monkeypatch.setenv("S1AM_FEATURES_FILE", str(path))
    return path


def test_default_is_accounts_only(flags):
    assert ft.enabled() == ["accounts"] and ft.source() == "default"
    assert ft.visible_pages() == set(ft.FEATURES["accounts"][1])


def test_every_page_belongs_to_exactly_one_feature():
    ids = [c["id"] for c in appmod.COMMANDS]
    owned = [p for _t, pages, _d in ft.FEATURES.values() for p in pages]
    assert sorted(owned) == sorted(ids), "a new page needs a feature in s1am/features.py"


def test_enable_disable_reset_and_file_mode(flags):
    assert ft.enable(["churn", "agents"]) == ["accounts", "agents", "churn"]
    assert json.loads(flags.read_text())["enabled"] == ["accounts", "agents", "churn"]
    assert stat.S_IMODE(os.stat(flags).st_mode) == 0o600
    assert ft.disable("churn") == ["accounts", "agents"]
    with pytest.raises(ValueError):
        ft.disable(["accounts"])
    with pytest.raises(ValueError):
        ft.enable(["nope"])
    assert ft.enable("all") == list(ft.FEATURES)
    assert ft.reset() == ["accounts"]


def test_sub_feature_needs_its_parent(flags):
    ft.enable(["agent-releases"])
    assert "agent-releases" in ft.enabled() and "agent-releases" not in ft.active()
    ft.enable(["agents"])
    assert "agent-releases" in ft.active()


def test_environment_overrides_the_file_for_one_run(flags, monkeypatch):
    ft.enable(["churn"])
    monkeypatch.setenv("S1AM_FEATURES", "usage")
    assert ft.enabled() == ["accounts", "usage"] and ft.source() == "environment"
    assert ft.saved() == ["accounts", "churn"]
    monkeypatch.setenv("S1AM_FEATURES", "bogus")
    assert ft.enabled() == ["accounts"]


def test_unreadable_or_unknown_file_entries_fall_back_safely(flags):
    flags.parent.mkdir(parents=True)
    flags.write_text("{not json")
    assert ft.enabled() == ["accounts"]
    flags.write_text(json.dumps({"enabled": ["churn", "removed-in-a-later-version", 3]}))
    assert ft.enabled() == ["accounts", "churn"]


def test_cli(flags, capsys):
    cli_main(["features", "enable", "marketplace"])
    assert "marketplace      on" in capsys.readouterr().out
    cli_main(["features"])
    assert "Saved in" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli_main(["features", "disable", "accounts"])
    with pytest.raises(SystemExit):
        cli_main(["features", "enable"])
    cli_main(["features", "reset"])
    assert ft.enabled() == ["accounts"]


def test_web_shows_only_enabled_pages_and_cannot_change_flags(flags):
    client = appmod.app.test_client()
    ids = {c["id"] for c in client.get("/api/commands").get_json()}
    assert ids == set(ft.FEATURES["accounts"][1])
    f = client.get("/api/features").get_json()
    assert f["enabled"] == ["accounts"] and {x["name"] for x in f["features"]} == set(ft.FEATURES)
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/api/features", json={"enabled": ["all"]}).status_code == 405
    assert not flags.exists()
    ft.enable(["churn"])
    assert "churn" in {c["id"] for c in client.get("/api/commands").get_json()}


def test_hidden_pages_keep_their_data_routes(flags):
    """UI level only: a hidden page's API still answers, so its local data is untouched and comes back when shown."""
    rules = {r.rule for r in appmod.app.url_map.iter_rules()}
    assert "/api/churn/summary" in rules and "/api/usage/summary" in rules
