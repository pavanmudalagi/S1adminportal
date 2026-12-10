"""Prompt Security API keys, kept the way the portal keeps its other secrets: a file readable only by the owner
(mode 0600, written atomically), next to ~/.config/s1am/config and web_secret.key. Keys are never returned to the
browser (only the last 4 characters), never logged, and never written anywhere else.

File: ~/.config/s1am/prompt_keys.json, or S1AM_PROMPT_KEYS_PATH.
  {"active": "<label>", "keys": {"<label>": {"key": "psk_…", "base_url": "https://uswest.prompt.security", "added": …, "updated": …}}}
"""
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_BASE_URL = "https://uswest.prompt.security"
_LOCK = threading.RLock()


class KeyError_(ValueError):
    """A key, label or base URL that cannot be saved. The message is safe to show (never contains the key)."""


def keys_path():
    return Path(os.environ.get("S1AM_PROMPT_KEYS_PATH") or (Path.home() / ".config" / "s1am" / "prompt_keys.json"))


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _any_host():
    # Tests and a local fake console only: lets the base URL be any https host, or http on 127.0.0.1/localhost.
    return os.environ.get("S1AM_PROMPT_ALLOW_ANY_HOST", "").lower() in ("1", "true", "yes")


def check_label(label):
    label = (label or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}", label):
        raise KeyError_("Label: 1 to 40 letters, digits, spaces, '-', '_' or '.'.")
    return label


def check_key(key):
    key = (key or "").strip()
    if not re.fullmatch(r"psk_[A-Za-z0-9_\-]{8,256}", key):
        raise KeyError_("The key should look like psk_… (create one in Prompt Security under Platform Settings > API Keys).")
    return key


def check_base_url(url):
    url = (url or DEFAULT_BASE_URL).strip().rstrip("/")
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.username or u.password or u.query or u.fragment or (u.path not in ("", "/")):
        raise KeyError_("Console URL: just the address, e.g. https://uswest.prompt.security")
    if _any_host():
        if u.scheme == "https" and "." in host or (u.scheme == "http" and host in ("127.0.0.1", "localhost")):
            return url
    elif u.scheme == "https" and host.endswith(".prompt.security"):
        return url
    raise KeyError_("Console URL must be an https address ending in .prompt.security, e.g. https://uswest.prompt.security")


def last4(key):
    return key[-4:] if key else ""


class KeyStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else keys_path()

    def _read(self):
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return {"active": "", "keys": {}}
        except ValueError:
            raise KeyError_(f"{self.path} is not valid JSON; fix or delete it.")
        data.setdefault("keys", {}); data.setdefault("active", "")
        return data

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
        os.chmod(self.path, 0o600)

    def public(self):
        """What the browser may see: label, last 4, console URL, which one is active. Never the key."""
        with _LOCK:
            d = self._read()
        return {"active": d["active"] if d["active"] in d["keys"] else "",
                "keys": [{"label": k, "last4": last4(v.get("key")), "base_url": v.get("base_url") or DEFAULT_BASE_URL,
                          "added": v.get("added"), "updated": v.get("updated")} for k, v in sorted(d["keys"].items(), key=lambda kv: kv[0].lower())]}

    def save(self, label, key=None, base_url=None, old_label=None):
        """Add a key, or replace an existing one's key / URL / label. key=None keeps the stored key."""
        label = check_label(label)
        base_url = check_base_url(base_url)
        with _LOCK:
            d = self._read()
            src = check_label(old_label) if old_label else label
            entry = dict(d["keys"].get(src) or {})
            if key:
                entry["key"] = check_key(key)
            if not entry.get("key"):
                raise KeyError_("Paste the API key.")
            if src != label and label in d["keys"]:
                raise KeyError_(f"A key called '{label}' already exists.")
            entry.update(base_url=base_url, updated=_now()); entry.setdefault("added", _now())
            d["keys"].pop(src, None)
            d["keys"][label] = entry
            if d["active"] in ("", src) or d["active"] not in d["keys"]:
                d["active"] = label
            self._write(d)
        return self.public()

    def delete(self, label):
        with _LOCK:
            d = self._read()
            if label not in d["keys"]:
                raise KeyError_(f"No key called '{label}'.")
            del d["keys"][label]
            if d["active"] == label:
                d["active"] = next(iter(sorted(d["keys"])), "")
            self._write(d)
        return self.public()

    def activate(self, label):
        with _LOCK:
            d = self._read()
            if label not in d["keys"]:
                raise KeyError_(f"No key called '{label}'.")
            d["active"] = label
            self._write(d)
        return self.public()

    def get(self, label=None):
        """(label, key, base_url) of the given or active key; None when there is none."""
        with _LOCK:
            d = self._read()
        label = label or d["active"]
        e = d["keys"].get(label)
        if not e or not e.get("key"):
            return None
        return label, e["key"], e.get("base_url") or DEFAULT_BASE_URL
