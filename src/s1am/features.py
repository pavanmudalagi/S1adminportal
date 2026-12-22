"""Feature flags: which pages the web UI shows.

Only the Accounts pages are shown unless more features are switched on, and they can be switched on or off only from
the command line (`python -m s1am features ...`, or `--features` when starting the web UI). The web UI can read the
list but has no way to change it.

The flags work at the UI level only. Switching a feature off hides its pages; it does not delete, move or change any
data that page has stored on this computer, and it does not stop the CLI commands. Switching it back on shows the
pages again with all their data.

Where the choice is kept, in priority order:
  1. S1AM_FEATURES   comma-separated feature names, for this run only (set by `run_web.py --features`).
  2. ~/.config/s1am/features.json   {"enabled": [...]}, written by `python -m s1am features enable|disable|reset`.
  3. Nothing set: Accounts only.
"""

import json
import os
import tempfile
from pathlib import Path

# name -> (title, page ids it shows, short description). Page ids are the ids in the web command registry.
FEATURES = {
    "accounts": ("Accounts", ["accounts", "accounts-filter", "edit-account", "list-console-modules", "lookup-accounts-bulk"],
                 "Accounts list and drawer, Settings Filter, Edit Account, Console SKUs & Modules, Bulk lookup. Always on."),
    "sites": ("Sites", ["list-sites", "sites-with-data-ingest"],
              "List Sites, Sites with Data Ingest & Retention."),
    "agents": ("Agents", ["list-agents", "agent-count", "agent-version-count", "export-agent-passphrases",
                          "latest-agent-versions", "ga-versions"],
               "List Agents, Agent Count by Platform / by Version, Export Agent Passphrases, Latest Agent Versions, "
               "Latest GA Versions."),
    "agent-releases": ("Agent releases", [],
                       "The Agent releases card and Publish buttons on Latest GA Versions (Staging → OneDrive → Jira). "
                       "Needs agents."),
    "prompt-security": ("Prompt Security", ["eap-tracker", "prompt-tenants"],
                        "EAP Request Tracker, Prompt Tenants Management."),
    "marketplace": ("Marketplace", ["marketplace"], "Marketplace Connectors."),
    "usage": ("Usage & Billing", ["usage", "prompt-security"], "Usage & Billing and its Prompt Security tab."),
    "churn": ("Churn", ["churn"], "Platform Churn."),
    "xdr": ("XDR / Data Lake", ["third-party-ingest"], "Third-Party Data Ingest Check."),
    "advanced": ("Advanced", ["raw"], "Raw API Call (any MGMT API endpoint)."),
}
ALWAYS_ON = ("accounts",)
REQUIRES = {"agent-releases": "agents"}
ENV = "S1AM_FEATURES"


def features_file() -> Path:
    return Path(os.environ.get("S1AM_FEATURES_FILE") or Path.home() / ".config" / "s1am" / "features.json")


def parse(names) -> list:
    """Feature names from a list or a comma/space separated string, checked. 'all' means every feature."""
    if isinstance(names, str):
        names = names.replace(",", " ").split()
    out = []
    for n in names:
        n = n.strip().lower()
        if not n:
            continue
        if n == "all":
            return list(FEATURES)
        if n not in FEATURES:
            raise ValueError(f"Unknown feature '{n}'. Known: {', '.join(FEATURES)}, all")
        if n not in out:
            out.append(n)
    return out


def _normalise(names) -> list:
    chosen = set(ALWAYS_ON) | set(names)
    # A sub-feature whose parent is off stays hidden, but is remembered.
    return [n for n in FEATURES if n in chosen]


def saved() -> list:
    """The features saved in features.json (Accounts only when there is no file or it cannot be read)."""
    try:
        data = json.loads(features_file().read_text(encoding="utf-8"))
        names = [n for n in data.get("enabled", []) if isinstance(n, str) and (n.lower() in FEATURES or n.lower() == "all")]
        return _normalise(parse(names))   # names from an older/newer version are skipped
    except (OSError, ValueError, AttributeError):
        return _normalise([])


def source() -> str:
    return "environment" if os.environ.get(ENV, "").strip() else "file" if features_file().exists() else "default"


def enabled() -> list:
    """The features on now: S1AM_FEATURES for this run if set, else features.json, else Accounts only."""
    env = os.environ.get(ENV, "").strip()
    if env:
        try:
            return _normalise(parse(env))
        except ValueError:
            return _normalise([])
    return saved()


def active(names=None) -> list:
    """Enabled features whose parent feature (if any) is enabled too."""
    names = enabled() if names is None else names
    return [n for n in names if REQUIRES.get(n) is None or REQUIRES[n] in names]


def visible_pages(names=None) -> set:
    pages = set()
    for n in active(names):
        pages.update(FEATURES[n][1])
    return pages


def save(names) -> list:
    """Write features.json (0600, atomic). Only the CLI calls this; the web UI has no route that does."""
    names = _normalise(names)
    path = features_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".features-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"enabled": names}, fh, indent=2)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return names


def enable(names) -> list:
    return save(saved() + parse(names))


def disable(names) -> list:
    names = parse(names)
    if any(n in ALWAYS_ON for n in names):
        raise ValueError("accounts is always on and cannot be disabled")
    return save([n for n in saved() if n not in names])


def reset() -> list:
    return save([])


def describe(names=None) -> str:
    """A plain-text table for the CLI."""
    on = enabled() if names is None else names
    act = active(on)
    lines = [f"{'Feature':<17}{'State':<10}Shows"]
    for n, (title, _pages, desc) in FEATURES.items():
        state = "on" if n in act else "on*" if n in on else "off"
        lines.append(f"{n:<17}{state:<10}{desc}")
    if any(n in on and n not in act for n in FEATURES):
        lines.append("\n* switched on, but hidden until the feature it needs is on too.")
    src = source()
    lines.append("")
    lines.append({"environment": f"From {ENV} (this run only); saved choice: {', '.join(saved())}.",
                  "file": f"Saved in {features_file()}.",
                  "default": "Nothing saved: Accounts only."}[src])
    return "\n".join(lines)
