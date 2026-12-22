"""API tokens are saved on this computer only (owner-only file), are write-only (never sent back to the browser,
never in the session cookie, never logged), and an old cookie that carried one is cleaned."""
import logging
import os
import stat

import pytest

from s1am.components import app as appmod

TOKEN = "eyJTEST-SECRET-TOKEN-0123456789abcdef"


@pytest.fixture
def env(monkeypatch, tmp_path):
    for k in ("S1_BASE_URL", "S1_API_TOKEN", "S1_POWERQUERY_TOKEN", "S1_AUTH_PREFIX"):
        monkeypatch.delenv(k, raising=False)
    cfg = tmp_path / "s1am" / "config"
    monkeypatch.setattr("s1am.api.config._CONFIG_FILE", cfg)
    from s1am.api.config import Config
    Config.save_profile("USEA1", base_url="https://usea1.sentinelone.net", auth_prefix="APIToken")
    client = appmod.app.test_client()
    with client.session_transaction() as s:
        s["profile"] = "USEA1"
    return client, cfg


def _cookie(client):
    c = client.get_cookie("session")
    return c.value if c else ""


def test_saving_a_token_writes_the_owner_only_profile_and_never_returns_it(env, caplog):
    client, cfg = env
    caplog.set_level(logging.DEBUG)
    r = client.post("/api/credentials", json={"base_url": "https://usea1.sentinelone.net", "api_token": TOKEN})
    assert r.status_code == 200 and r.json["token_saved"] is True and TOKEN not in r.get_data(as_text=True)
    assert TOKEN in cfg.read_text()
    if os.name == "posix":
        assert stat.S_IMODE(cfg.stat().st_mode) == 0o600
    import base64, zlib
    raw = _cookie(client)
    body = raw.split(".")[0].lstrip(".")
    try:
        decoded = zlib.decompress(base64.urlsafe_b64decode(body + "==")).decode() if raw.startswith(".") else base64.urlsafe_b64decode(body + "==").decode("latin-1")
    except Exception:
        decoded = raw
    assert TOKEN not in raw and TOKEN not in decoded
    for path in ("/api/credentials", "/api/status", "/api/profiles", "/api/features", "/api/releases/connections"):
        resp = client.get(path)
        assert TOKEN not in resp.get_data(as_text=True), path
    creds = client.get("/api/credentials").json
    assert creds["mgmt_set"] is True and creds["mgmt_source"] == "config file"
    assert TOKEN not in caplog.text


def test_blank_token_keeps_the_saved_one_and_no_console_is_refused(env):
    client, cfg = env
    client.post("/api/credentials", json={"api_token": TOKEN})
    client.post("/api/credentials", json={"base_url": "https://usea1.sentinelone.net", "api_token": ""})
    assert TOKEN in cfg.read_text()
    with client.session_transaction() as s:
        s.pop("profile", None)
    assert client.post("/api/credentials", json={"api_token": TOKEN}).status_code == 400
    assert client.post("/api/credentials", json={"api_token": "a\nb"}).status_code in (400,)


def test_an_old_cookie_with_a_token_is_cleaned(env):
    client, _ = env
    with client.session_transaction() as s:
        s["api_token"] = TOKEN
        s["pq_token"] = TOKEN
    client.get("/api/status")
    with client.session_transaction() as s:
        assert "api_token" not in s and "pq_token" not in s
    assert TOKEN not in _cookie(client)


def test_start_up_makes_secret_files_owner_only(tmp_path):
    if os.name != "posix":
        pytest.skip("POSIX permissions")
    base = tmp_path / "s1am"
    base.mkdir()
    os.chmod(base, 0o755)
    for name in ("config", ".env", "prompt_keys.json"):
        (base / name).write_text("x")
        os.chmod(base / name, 0o644)
    (base / "usage.db").write_text("x")
    os.chmod(base / "usage.db", 0o644)
    fixed = appmod.harden_local_files(base)
    assert stat.S_IMODE(base.stat().st_mode) == 0o700
    for name in ("config", ".env", "prompt_keys.json"):
        assert stat.S_IMODE((base / name).stat().st_mode) == 0o600
    assert stat.S_IMODE((base / "usage.db").stat().st_mode) == 0o644 and len(fixed) == 4
