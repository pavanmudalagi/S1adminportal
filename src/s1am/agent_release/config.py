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
_ENV_LOADED = False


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
        "graph": {"site": graph.get("site", ""), "drive": graph.get("drive", "Documents") or "Documents",
                  "drive_id": graph.get("drive_id", ""), "base_path": graph.get("base_path", "").strip("/")},
        "jira": {"base_url": jira.get("base_url", "").rstrip("/"), "edr_project": jira.get("edr_project", "EDR") or "EDR",
                 "lwt_project": jira.get("lwt_project", "LWT") or "LWT", "issue_type": jira.get("issue_type", "Task") or "Task",
                 "link_type": jira.get("link_type", "Blocks") or "Blocks", "service_desk_id": jira.get("service_desk_id", ""),
                 "request_type_id": jira.get("request_type_id", ""),
                 "labels": [x.strip() for x in jira.get("labels", "").split(",") if x.strip()]},
    }
    missing = []
    if not out["console"]:
        missing.append("[release] console")
    if not (out["graph"]["site"] or out["graph"]["drive_id"]):
        missing.append("[graph] site")
    if not out["graph"]["base_path"]:
        missing.append("[graph] base_path")
    for k in ("base_url", "service_desk_id", "request_type_id"):
        if not out["jira"][k]:
            missing.append(f"[jira] {k}")
    missing += [n for n in SECRET_NAMES if not secret(n)]
    out["missing"] = missing
    return out
