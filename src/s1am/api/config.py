import configparser
import os
import sys
from getpass import getpass
from pathlib import Path

_CONFIG_FILE = Path.home() / ".config" / "s1am" / "config"
# Consoles everyone using this copy of the repo can pick: name, display label, base URL and auth prefix only.
# Never tokens: each user saves their own token in their own ~/.config/s1am/config.
_SHARED_CONSOLES = Path(__file__).resolve().parent.parent / "shared_consoles.json"


def _shared_path():
    return Path(os.environ.get("S1AM_SHARED_CONSOLES") or _SHARED_CONSOLES)


def shared_consoles():
    """{name: {"label", "base_url", "auth_prefix"}} from shared_consoles.json ({} if missing or unreadable)."""
    import json
    try:
        data = json.loads(_shared_path().read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for c in (data.get("consoles") if isinstance(data, dict) else None) or []:
        if not isinstance(c, dict):
            continue
        name, url = str(c.get("name") or "").strip(), str(c.get("base_url") or "").strip().rstrip("/")
        if name and url.startswith("https://"):
            out[name] = {"label": str(c.get("label") or "").strip(), "base_url": url,
                         "auth_prefix": str(c.get("auth_prefix") or "").strip()}
    return out


def add_shared_console(name, base_url, auth_prefix="", label=""):
    """Add or update one console in shared_consoles.json (no token, ever). Returns False if the file can't be written."""
    import json
    path = _shared_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    rows = [c for c in (data.get("consoles") or []) if isinstance(c, dict)]
    row = next((c for c in rows if str(c.get("name") or "").lower() == name.lower()), None)
    if row is None:
        row = {"name": name}
        rows.append(row)
    row["base_url"] = base_url.rstrip("/")
    if auth_prefix:
        row["auth_prefix"] = auth_prefix
    if label:
        row["label"] = label
    data["consoles"] = rows
    data.setdefault("_comment", "Console names and URLs shared by everyone using this repo. No tokens here: each user "
                                "saves their own in ~/.config/s1am/config from the Credentials dialog.")
    try:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        return False
    return True


class Config:
    def __init__(self, profile=None):
        self.base_url          = os.getenv("S1_BASE_URL", "").rstrip("/")
        self.api_token         = os.getenv("S1_API_TOKEN", "")
        self.powerquery_token  = os.getenv("S1_POWERQUERY_TOKEN", "")
        self.auth_prefix       = os.getenv("S1_AUTH_PREFIX", "").strip()
        self.api_path          = os.getenv("S1_API_PATH", "/web/api/v2.1").strip()
        self.timeout           = int(os.getenv("S1_TIMEOUT", "30"))
        self.verify_ssl        = os.getenv("S1_VERIFY_SSL", "true").lower() not in {"0", "false", "no"}

        if profile:
            self._load_section(profile, required=True)
        else:
            self._load_section("default", required=False)

        self._prompt_missing_values()

    def _load_section(self, section, required):
        shared = shared_consoles().get(section)
        cfg_path = Path(str(_CONFIG_FILE))
        parser = configparser.ConfigParser()
        if cfg_path.exists():
            parser.read(str(cfg_path))
        if not parser.has_section(section):
            if shared:
                self._fill_shared(shared)
                return
            if required:
                raise ValueError(f"Profile '{section}' not found in config file"
                                 + ("." if cfg_path.exists() else " (file does not exist)."))
            return
        # File values fill in only what env vars left empty
        if not self.base_url         and parser.has_option(section, "s1_base_url"):
            self.base_url         = parser.get(section, "s1_base_url").rstrip("/")
        if not self.api_token        and parser.has_option(section, "s1_api_token"):
            self.api_token        = parser.get(section, "s1_api_token")
        if not self.powerquery_token and parser.has_option(section, "s1_powerquery_token"):
            self.powerquery_token = parser.get(section, "s1_powerquery_token")
        if not self.auth_prefix      and parser.has_option(section, "s1_auth_prefix"):
            self.auth_prefix      = parser.get(section, "s1_auth_prefix").strip()
        if shared:
            self._fill_shared(shared)

    def _fill_shared(self, shared):
        """A console from shared_consoles.json: its URL and prefix fill what the user's own profile left empty."""
        if not self.base_url:
            self.base_url = shared["base_url"]
        if not self.auth_prefix:
            self.auth_prefix = shared["auth_prefix"]

    @classmethod
    def section(cls, name):
        """One section of the config file as a plain dict ({} if absent). For non-console
        sections such as [salesforce], which are not console profiles."""
        cfg_path = Path(str(_CONFIG_FILE))
        if not cfg_path.exists():
            return {}
        parser = configparser.ConfigParser()
        parser.read(str(cfg_path))
        return dict(parser.items(name)) if parser.has_section(name) else {}

    @classmethod
    def list_profiles(cls):
        cfg_path = Path(str(_CONFIG_FILE))
        if not cfg_path.exists():
            return []
        parser = configparser.ConfigParser()
        parser.read(str(cfg_path))
        return list(parser.sections())

    @classmethod
    def list_consoles(cls):
        """Profiles that are SentinelOne consoles: sections with an s1_base_url. The other sections
        ([salesforce], [eap], [usage], [churn], [web] …) hold settings for other features."""
        return [p for p in (cls.list_profiles() or []) if str((cls.section(p) or {}).get("s1_base_url") or "").strip()]

    @classmethod
    def list_all_consoles(cls):
        """For the console dropdown: the shared consoles in their file order (whether or not this user has a token
        for them yet), then the user's own consoles that are not shared. A name the user's config uses for a
        settings section ([salesforce] …) is never a console."""
        own = cls.list_consoles()
        own_l = {p.lower(): p for p in own}
        sections = {p.lower() for p in (cls.list_profiles() or [])}
        out = [own_l.get(n.lower(), n) for n in shared_consoles() if n.lower() in own_l or n.lower() not in sections]
        return out + [p for p in own if p.lower() not in {n.lower() for n in out}]

    @classmethod
    def has_token(cls, name):
        return bool(str((cls.section(name) or {}).get("s1_api_token") or "").strip())

    @classmethod
    def save_profile(cls, name, base_url="", api_token="", pq_token="", auth_prefix=""):
        cfg_path = Path(str(_CONFIG_FILE))
        parser = configparser.ConfigParser()
        if cfg_path.exists():
            parser.read(str(cfg_path))
        if not parser.has_section(name):
            parser.add_section(name)
        if base_url:    parser.set(name, "s1_base_url",          base_url)
        if api_token:   parser.set(name, "s1_api_token",         api_token)
        if pq_token:    parser.set(name, "s1_powerquery_token",  pq_token)
        if auth_prefix: parser.set(name, "s1_auth_prefix",       auth_prefix)
        cfg_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = cfg_path.with_suffix(".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            parser.write(f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, cfg_path)

    def _prompt_missing_values(self):
        if not sys.stdin.isatty():
            return
        if not self.base_url:
            self.base_url = input("Enter SentinelOne base URL (e.g. https://tenant.sentinelone.net): ").strip().rstrip("/")
        if not self.api_token:
            self.api_token = getpass("Enter SentinelOne MGMT API token (input hidden): ").strip()

    def validate(self, require_mgmt=True, require_powerquery=False):
        missing = []
        if not self.base_url:
            missing.append("S1_BASE_URL")
        if require_mgmt and not self.api_token:
            missing.append("S1_API_TOKEN")
        if require_powerquery and not self.powerquery_token:
            missing.append("S1_POWERQUERY_TOKEN")
        if missing:
            raise ValueError(f"Missing required environment variables: {', '.join(missing)}")

    def as_display_dict(self):
        def mask(val):
            if not val:
                return "(not set)"
            return val[:4] + "****" if len(val) > 4 else "****"
        return {
            "S1_BASE_URL":         self.base_url or "(not set)",
            "S1_API_TOKEN":        mask(self.api_token),
            "S1_POWERQUERY_TOKEN": mask(self.powerquery_token) if self.powerquery_token else "(not set)",
            "S1_AUTH_PREFIX":      self.auth_prefix or "(not set)",
            "S1_API_PATH":         self.api_path,
            "S1_TIMEOUT":          str(self.timeout),
            "S1_VERIFY_SSL":       str(self.verify_ssl),
        }
