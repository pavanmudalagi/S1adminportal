"""In-app help and the user manual, from one source.

The text lives in help_content.py (GENERAL: the parts of the UI on every page; PAGES: one entry per page id from the
command registry, plus "agent-releases" for the card on Latest GA Versions). The web UI's (?) buttons show it through
/api/help (only the pages of features that are switched on); docs/USER_MANUAL.md is written from the same text:

    PYTHONPATH=src python -m s1am.components.help            # rewrite docs/USER_MANUAL.md
    PYTHONPATH=src python -m s1am.components.help --check    # exit 1 if the manual is out of date

tests/test_help.py fails when a page has no help or the manual is stale.
"""

import sys
from pathlib import Path

from s1am import features as ft

from .help_content import GENERAL, PAGES

FIELDS = ("title", "summary", "needs", "steps", "elements", "data", "cli", "examples", "tips")
MANUAL = Path(__file__).resolve().parents[3] / "docs" / "USER_MANUAL.md"
# Help entries that are not pages of their own, shown with the page they sit on.
EXTRA = {"agent-releases": "ga-versions"}


def _entry(key, e):
    out = {k: e.get(k, [] if k in ("steps", "elements", "examples", "tips") else "") for k in FIELDS}
    out["id"] = key
    return out


def feature_of(page_id):
    for name, (_t, pages, _d) in ft.FEATURES.items():
        if page_id in pages:
            return name
    return page_id if page_id in EXTRA else ""


def features_section(active=None):
    """The feature-flag section, built from s1am/features.py so it never drifts."""
    act = ft.active() if active is None else active
    rows = [[f"{n} ({t})", d + ("" if active is False else (" On." if n in act else " Off."))]
            for n, (t, _p, d) in ft.FEATURES.items()]
    return _entry("features", {
        "title": "Features: which pages are shown",
        "summary": "This copy of s1am shows only the Accounts pages unless more features are switched on. Features "
                   "are switched on or off only from the command line, on the computer that runs s1am; the web UI "
                   "can show the list but cannot change it.",
        "needs": "A terminal in the s1am folder (the same place you run ./scripts/start.sh), after s1am has been started once so its virtualenv exists.",
        "steps": [
            "Open a terminal in the s1am folder.",
            "Copy and run one of the Examples below: see what is on, enable or disable features, or reset to Accounts only. ./scripts/features.sh (Mac) and scripts\\features.bat (Windows) need nothing activated first.",
            "Refresh the browser. No restart is needed.",
            "To try features for one run only, without saving the choice, start s1am with --features (last examples).",
        ],
        "elements": rows,
        "data": "The choice is saved in ~/.config/s1am/features.json (readable by you only). Switching a feature off "
                "only hides its pages in the web UI. Nothing it stored on this computer is deleted, moved or changed, "
                "its CLI commands keep working, and switching it back on shows everything as it was. Each person's "
                "data stays on their own computer: features do not share or upload anything.",
        "cli": "./scripts/features.sh [list | enable NAME... | disable NAME... | reset]  (the same as PYTHONPATH=src python -m s1am features ...); "
               "python run_web.py --features NAMES (or ./scripts/start.sh --features NAMES); S1AM_FEATURES=NAMES",
        "examples": [
            "./scripts/features.sh",
            "./scripts/features.sh enable agents churn",
            "./scripts/features.sh enable all",
            "./scripts/features.sh disable churn",
            "./scripts/features.sh reset",
            "scripts\\features.bat enable all",
            "PYTHONPATH=src python -m s1am features enable all",
            "./scripts/start.sh --features agents,usage",
            "S1AM_FEATURES=all ./scripts/start.sh",
        ],
        "tips": ["accounts is always on.",
                 "agent-releases needs agents: switched on alone, it stays hidden until agents is on too.",
                 "--features and S1AM_FEATURES win over the saved choice for that run, and do not change it."],
    })


def for_ui():
    """What /api/help returns: general sections, the features section, and help for the pages that are shown."""
    act = ft.active()
    shown = ft.visible_pages(act)
    pages = {k: _entry(k, v) for k, v in PAGES.items()
             if k in shown or (k in EXTRA and EXTRA[k] in shown and k in act)}
    for k, e in pages.items():
        e["feature"] = feature_of(k)
        e["on_page"] = EXTRA.get(k, k)
    general = [_entry(k, v) for k, v in GENERAL.items()] + [features_section(act)]
    return {"general": general, "pages": pages, "extra": {k: v for k, v in EXTRA.items() if k in pages}}


# ── The manual ───────────────────────────────────────────────────────────────

def _md_section(e, level, feature=""):
    h = "#" * level
    out = [f"{h} {e['title']}", ""]
    if feature:
        out += [f"*Feature flag: `{feature}`" + (" (always on)*" if feature in ft.ALWAYS_ON else "*"), ""]
    if e["summary"]:
        out += [e["summary"], ""]
    if e["needs"]:
        out += [f"**Before you start:** {e['needs']}", ""]
    if e["steps"]:
        out += ["**Steps**", ""] + [f"{i}. {s}" for i, s in enumerate(e["steps"], 1)] + [""]
    if e["elements"]:
        out += ["**On the screen**", "", "| Element | What it does |", "|---|---|"]
        out += [f"| {_cell(a)} | {_cell(b)} |" for a, b in e["elements"]] + [""]
    if e["data"]:
        out += [f"**Data:** {e['data']}", ""]
    if e["cli"]:
        out += [f"**Command line:** `{e['cli']}`" if "`" not in e["cli"] else f"**Command line:** {e['cli']}", ""]
    if e["examples"]:
        out += ["**Examples** (run in the s1am folder; commands starting with `PYTHONPATH=src` need the virtualenv active, "
                "`source .venv/bin/activate`; replace `<...>` and `USEA1` with your own values):",
                "", "```bash"] + e["examples"] + ["```", ""]
    if e["tips"]:
        out += ["**Tips**", ""] + [f"- {t}" for t in e["tips"]] + [""]
    return out


def _cell(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def _anchor(title):
    import re
    return re.sub(r"[^a-z0-9 -]", "", title.lower()).strip().replace(" ", "-")


def manual_markdown(commands):
    """The whole manual: every page of every feature, whatever is switched on here (teammates enable different ones).
    `commands` is the web command registry (for page order and categories)."""
    order = [c["id"] for c in commands]
    general = [_entry(k, v) for k, v in GENERAL.items()]
    feats = features_section(active=False)
    lines = ["# s1am user manual", "",
             "<!-- Generated from src/s1am/components/help_content.py by `python -m s1am.components.help`. "
             "Edit that file, not this one. -->", "",
             "This manual covers every page of the s1am web UI. Your copy may show fewer pages: only the Accounts "
             "pages are on by default, and the others are switched on from the command line (see "
             f"[{feats['title']}](#{_anchor(feats['title'])})). The same text is in the app: click **?** in the top "
             "bar or next to a page title.", "",
             "## Contents", ""]
    toc = [e["title"] for e in general] + [feats["title"]]
    lines += [f"- [{t}](#{_anchor(t)})" for t in toc]
    for name, (title, pages, _d) in ft.FEATURES.items():
        ids = [p for p in order if p in pages] + [k for k in EXTRA if k == name]
        if ids:
            lines.append(f"- {title}: " + ", ".join(f"[{PAGES[p]['title']}](#{_anchor(PAGES[p]['title'])})" for p in ids if p in PAGES))
    lines.append("")
    for e in general:
        lines += _md_section(e, 2)
    lines += _md_section(feats, 2)
    for name, (title, pages, _d) in ft.FEATURES.items():
        ids = [p for p in order if p in pages] + [k for k in EXTRA if k == name]
        ids = [p for p in ids if p in PAGES]
        if not ids:
            continue
        lines += [f"## {title} pages", ""]
        for p in ids:
            lines += _md_section(_entry(p, PAGES[p]), 3, feature=name)
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    from .app import COMMANDS
    argv = sys.argv[1:] if argv is None else argv
    text = manual_markdown(COMMANDS)
    if "--check" in argv:
        current = MANUAL.read_text(encoding="utf-8") if MANUAL.exists() else ""
        if current != text:
            print(f"{MANUAL} is out of date: run PYTHONPATH=src python -m s1am.components.help", file=sys.stderr)
            return 1
        return 0
    MANUAL.write_text(text, encoding="utf-8")
    print(f"Wrote {MANUAL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
