"""Console names and Base URLs are shared through the repo (shared_consoles.json); API tokens are not.
A new user picks a shared console from the dropdown and saves their own token on their own computer."""
import json

import pytest

from s1am.components import app as appmod

TOKEN = "eyJSHARED-TEST-TOKEN-0123456789"


@pytest.fixture
def env(monkeypatch, tmp_path):
    for k in ("S1_BASE_URL", "S1_API_TOKEN", "S1_POWERQUERY_TOKEN", "S1_AUTH_PREFIX"):
        monkeypatch.delenv(k, raising=False)
    cfg = tmp_path / "home" / "config"
    monkeypatch.setattr("s1am.api.config._CONFIG_FILE", cfg)
    shared = tmp_path / "shared_consoles.json"
    shared.write_text(json.dumps({"consoles": [
        {"name": "USEA1", "label": "US East 1", "base_url": "https://usea1.sentinelone.net/", "auth_prefix": "APIToken"},
        {"name": "bad", "base_url": "http://not-https.example"},
    ]}))
    return appmod.app.test_client(), cfg, shared


def test_a_new_user_sees_shared_consoles_without_a_token(env):
    client, cfg, _ = env
    assert not cfg.exists()
    rows = client.get("/api/profiles").json["profiles"]
    assert rows == [{"id": "USEA1", "name": "US East 1", "url": "https://usea1.sentinelone.net",
                     "has_token": False, "shared": True}]   # the http:// entry is ignored


def test_picking_a_shared_console_and_saving_a_token_stays_local(env):
    client, cfg, shared = env
    client.post("/api/profile", json={"profile": "USEA1"})
    creds = client.get("/api/credentials").json
    assert creds["base_url"] == "https://usea1.sentinelone.net" and creds["auth_prefix"] == "APIToken"
    assert creds["mgmt_set"] is False
    r = client.post("/api/credentials", json={"base_url": creds["base_url"], "api_token": TOKEN, "auth_prefix": "APIToken"})
    assert r.status_code == 200
    assert TOKEN in cfg.read_text() and TOKEN not in shared.read_text()
    rows = client.get("/api/profiles").json["profiles"]
    assert [(p["id"], p["has_token"]) for p in rows] == [("USEA1", True)]
    assert client.get("/api/status").json["mgmt_configured"] is True


def test_adding_a_console_shares_name_and_url_but_never_the_token(env):
    client, cfg, shared = env
    r = client.post("/api/console", json={"name": "EUCE1", "base_url": "https://euce1.sentinelone.net",
                                          "api_token": TOKEN, "auth_prefix": "APIToken"})
    assert r.json["success"] and r.json["shared"] is True
    text = shared.read_text()
    assert "EUCE1" in text and "https://euce1.sentinelone.net" in text and TOKEN not in text
    assert TOKEN in cfg.read_text()
    r = client.post("/api/console", json={"name": "APNE1", "base_url": "https://apne1.sentinelone.net", "share": False})
    assert r.json["shared"] is False and "APNE1" not in shared.read_text()


def test_the_users_own_profile_wins_over_the_shared_url(env):
    client, cfg, _ = env
    from s1am.api.config import Config
    Config.save_profile("USEA1", base_url="https://my-own.sentinelone.net", api_token=TOKEN)
    assert Config("USEA1").base_url == "https://my-own.sentinelone.net"
    assert Config("USEA1").auth_prefix == "APIToken"          # still filled from the shared list
    assert Config.list_all_consoles() == ["USEA1"]


def test_cli_profile_works_for_a_shared_console(env):
    from s1am.api.config import Config
    c = Config("USEA1")
    assert c.base_url == "https://usea1.sentinelone.net" and c.api_token == ""
    with pytest.raises(ValueError):
        Config("NOPE")
