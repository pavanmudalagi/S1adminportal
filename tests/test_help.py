"""Help: every page has help, /api/help covers only shown pages, and docs/USER_MANUAL.md is current."""
from s1am import features as ft
from s1am.components import app as appmod
from s1am.components import help as hp
from s1am.components.help_content import GENERAL, PAGES


def test_every_page_has_help_with_the_known_fields():
    for c in appmod.COMMANDS:
        assert c["id"] in PAGES, f"no help for page {c['id']} in help_content.py"
    for key, e in {**GENERAL, **PAGES}.items():
        assert set(e) <= set(hp.FIELDS), key
        assert e["title"] and e["summary"], key
        assert all(len(row) == 2 for row in e.get("elements", [])), key
    assert set(PAGES) - {c["id"] for c in appmod.COMMANDS} <= set(hp.EXTRA)


def test_api_help_follows_the_features(monkeypatch):
    client = appmod.app.test_client()
    monkeypatch.setenv("S1AM_FEATURES", "accounts")
    d = client.get("/api/help").get_json()
    assert set(d["pages"]) == set(ft.FEATURES["accounts"][1])
    assert any(g["id"] == "features" for g in d["general"]) and len(d["general"]) == len(GENERAL) + 1
    monkeypatch.setenv("S1AM_FEATURES", "agents")
    assert "agent-releases" not in client.get("/api/help").get_json()["pages"]
    monkeypatch.setenv("S1AM_FEATURES", "agents,agent-releases")
    d = client.get("/api/help").get_json()
    assert d["pages"]["agent-releases"]["on_page"] == "ga-versions" and d["pages"]["ga-versions"]["feature"] == "agents"
    assert client.post("/api/help").status_code == 405


def test_manual_is_up_to_date():
    current = hp.MANUAL.read_text(encoding="utf-8")
    assert current == hp.manual_markdown(appmod.COMMANDS), "run: PYTHONPATH=src python -m s1am.components.help"
    for e in PAGES.values():
        assert e["title"] in current


def test_examples_parse_with_the_real_cli():
    """Every CLI example runs from the repo (PYTHONPATH=src) and its flags are accepted by the CLI's own parser."""
    import re
    import shlex
    from s1am.cli import build_parser
    entries = {**GENERAL, **PAGES, "features": hp.features_section()}
    seen = 0
    for key, e in entries.items():
        for cmd in e.get("examples", []):
            if "python -m s1am" not in cmd:
                continue
            assert cmd.startswith("PYTHONPATH=src python -m s1am "), (key, cmd)
            argv = shlex.split(re.sub(r"<[^>]+>", "123", cmd.split("python -m s1am", 1)[1]))
            try:
                build_parser().parse_args(argv)
            except SystemExit:
                raise AssertionError(f"{key}: the CLI rejects {cmd}")
            seen += 1
    assert seen > 30
