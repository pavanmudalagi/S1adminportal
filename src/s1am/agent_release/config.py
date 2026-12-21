"""Settings for the release publisher.

Secrets come only from environment variables (or a local, gitignored .env file read at start-up): they are never
written to the config file, the database, logs or tickets.
    GRAPH_TENANT_ID  GRAPH_CLIENT_ID  GRAPH_CLIENT_SECRET   Entra app (client credentials)
    JIRA_EMAIL  JIRA_API_TOKEN                              Jira Cloud user + API token

Everything else is in ~/.config/s1am/config:
    [release]  console = <Staging console profile>
    [graph]    site = contoso.sharepoint.com:/sites/IT   (or a site id)   drive = Documents   base_path = SentinelOne/Agent releases
               drive_id = (optional: skips the site/drive lookup)
    [jira]     base_url = https://<org>.atlassian.net   edr_project = EDR   lwt_project = LWT   issue_type = Task
               link_type = Blocks   service_desk_id = …   request_type_id = …   labels = (optional, comma separated)

The per-OS rules (which files, where they go, the JSM field mapping, the OneDrive path) are a JSON table in
~/.config/s1am/release_rules.json, created from default_rules.json the first time.
"""
import json
import os
import shutil
from pathlib import Path

from ..api.config import Config

CONFIG_DIR = Path.home() / ".config" / "s1am"
RULES_FILE = CONFIG_DIR / "release_rules.json"
DEFAULT_RULES = Path(__file__).with_name("default_rules.json")
SECRET_NAMES = ("GRAPH_TENANT_ID", "GRAPH_CLIENT_ID", "GRAPH_CLIENT_SECRET", "JIRA_EMAIL", "JIRA_API_TOKEN")
MASKED = ("GRAPH_CLIENT_SECRET", "JIRA_API_TOKEN")      # never sent back to the page; the others are ids and an email
USER_ENV = CONFIG_DIR / ".env"                            # where the setup screen saves; outside the repository, 0600
_ENV_LOADED = False
_PROCESS_ENV = set(os.environ)                            # set before any .env was read: these came from the shell
_FROM_FILE = {}                                           # name -> the .env file it was read from


def load_env_file(paths=None):
    """Read KEY=VALUE lines from .env files into os.environ, without overriding what is already set.
    Looks at the repository's .env and ~/.config/s1am/.env. Values are never printed."""
    global _ENV_LOADED
    if _ENV_LOADED and paths is None:
        return
    repo_env = Path(__file__).resolve().parents[3] / ".env"
    for p in paths or [repo_env, CONFIG_DIR / ".env"]:
        try:
            lines = Path(p).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key, val = key.strip().removeprefix("export ").strip(), val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            if key and key not in os.environ:
                os.environ[key] = val
                _FROM_FILE[key] = str(p)
    if paths is None:
        _ENV_LOADED = True


def secret(name):
    load_env_file()
    return os.environ.get(name, "").strip()


def section(name):
    return {k: (v or "").strip() for k, v in Config.section(name).items()}


def rules(path=None):
    """The per-OS rules table. The user's copy is created from the defaults the first time."""
    path = Path(path) if path else RULES_FILE
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(DEFAULT_RULES, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("os"), dict) or not data["os"]:
        raise ValueError(f"{path}: 'os' must list at least one OS")
    for key, r in data["os"].items():
        if not r.get("files") or not isinstance(r.get("destinations"), list):
            raise ValueError(f"{path}: os.{key} needs 'files' and 'destinations'")
    data.setdefault("path_template", "{base}/{version}/{os}")
    data.setdefault("jsm_fields", {"summary": "{summary}", "description": "{description_text}"})
    return data


def settings():
    """Everything the workflow needs except secrets, plus which settings are missing (names only)."""
    rel, graph, jira = section("release"), section("graph"), section("jira")
    out = {
        "console": rel.get("console", ""),
        "graph": {"mode": (graph.get("mode", "") or "graph").lower(), "site": graph.get("site", ""), "drive": graph.get("drive", "Documents") or "Documents",
                  "drive_id": graph.get("drive_id", ""), "base_path": graph.get("base_path", "").strip("/"),
                  "local_path": graph.get("local_path", ""), "share_link": graph.get("share_link", "")},
        "jira": {"base_url": jira.get("base_url", "").rstrip("/"), "edr_project": jira.get("edr_project", "EDR") or "EDR",
                 "lwt_project": jira.get("lwt_project", "LWT") or "LWT", "issue_type": jira.get("issue_type", "Task") or "Task",
                 "link_type": jira.get("link_type", "Blocks") or "Blocks", "service_desk_id": jira.get("service_desk_id", ""),
                 "request_type_id": jira.get("request_type_id", ""),
                 "labels": [x.strip() for x in jira.get("labels", "").split(",") if x.strip()]},
    }
    missing = []
    if not out["console"]:
        missing.append("[release] console")
    local = out["graph"]["mode"] == "local"
    if local:
        # a synced OneDrive folder: no Entra app; the base folder is the last part of local_path
        out["graph"]["base_path"] = Path(out["graph"]["local_path"]).name if out["graph"]["local_path"] else ""
        if not out["graph"]["local_path"]:
            missing.append("[graph] local_path")
        if not out["graph"]["share_link"]:
            missing.append("[graph] share_link")
    else:
        if not (out["graph"]["site"] or out["graph"]["drive_id"]):
            missing.append("[graph] site")
        if not out["graph"]["base_path"]:
            missing.append("[graph] base_path")
    for k in ("base_url", "service_desk_id", "request_type_id"):
        if not out["jira"][k]:
            missing.append(f"[jira] {k}")
    missing += [n for n in SECRET_NAMES if not secret(n) and not (local and n.startswith("GRAPH_"))]
    out["missing"] = missing
    return out


def secret_status(name):
    """Where a secret comes from, without its value: {"set", "source"}; source is environment, file or none."""
    load_env_file()
    if not os.environ.get(name, "").strip():
        return {"set": False, "source": "none"}
    if name in _PROCESS_ENV and name not in _FROM_FILE:
        return {"set": True, "source": "environment"}
    return {"set": True, "source": "file", "file": _FROM_FILE.get(name, str(USER_ENV))}


def save_secrets(values, path=None):
    """Write secrets to ~/.config/s1am/.env (owner-only, atomic) and use them at once. An empty value removes it.
    A variable set in the shell environment cannot be changed here (the shell value would win again)."""
    load_env_file()
    path = Path(path) if path else USER_ENV
    for name in values:
        if name not in SECRET_NAMES:
            raise ValueError(f"Unknown setting {name}.")
        if name in _PROCESS_ENV and name not in _FROM_FILE:
            raise ValueError(f"{name} is set in this computer's environment, so it cannot be changed here. Change or unset it there.")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    keep = [l for l in lines if l.split("=", 1)[0].strip().removeprefix("export ").strip() not in values]
    for name, val in values.items():
        val = (val or "").strip()
        if "\n" in val or "\r" in val:
            raise ValueError(f"{name} cannot contain a line break.")
        if val:
            keep.append(f"{name}={val}")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("# Agent Release Publisher secrets, written by the s1am setup screen. Owner-only; never commit.\n")
        fh.write("\n".join(l for l in keep if not l.startswith("# Agent Release Publisher secrets")) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    for name, val in values.items():
        val = (val or "").strip()
        if val:
            os.environ[name] = val
            _FROM_FILE[name] = str(path)
        else:
            os.environ.pop(name, None)
            _FROM_FILE.pop(name, None)


def save_section(name, values):
    """Set keys in one section of ~/.config/s1am/config, keeping everything else (owner-only, atomic)."""
    import configparser
    from ..api import config as apicfg
    cfg_path = Path(str(apicfg._CONFIG_FILE))
    parser = configparser.ConfigParser()
    if cfg_path.exists():
        parser.read(str(cfg_path))
    if not parser.has_section(name):
        parser.add_section(name)
    for k, v in values.items():
        v = "" if v is None else str(v).strip()
        if "\n" in v:
            raise ValueError(f"{name}.{k} cannot contain a line break.")
        if v:
            parser.set(name, k, v)
        elif parser.has_option(name, k):
            parser.remove_option(name, k)
    cfg_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = cfg_path.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        parser.write(f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, cfg_path)
