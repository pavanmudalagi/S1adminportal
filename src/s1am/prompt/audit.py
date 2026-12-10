"""Audit trail for Prompt Security writes: who, which key, which tenant, what, and the result. Request bodies are
hashed, never stored. Its own SQLite file (~/.config/s1am/prompt.db or S1AM_PROMPT_DB_PATH), so an EAP backup
restore can never overwrite it."""
import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()


def db_path():
    return Path(os.environ.get("S1AM_PROMPT_DB_PATH") or (Path.home() / ".config" / "s1am" / "prompt.db"))


class AuditLog:
    def __init__(self, path=None):
        self.path = Path(path) if path else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, key_label TEXT, "
                      "tenant_id TEXT, tenant_name TEXT, action TEXT, target TEXT, status INTEGER, result TEXT, payload_hash TEXT)")

    def _conn(self):
        c = sqlite3.connect(str(self.path), timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def record(self, actor, key_label, tenant_id, tenant_name, action, target, status, result, payload=None):
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16] if payload is not None else ""
        with _LOCK, self._conn() as c:
            c.execute("INSERT INTO audit (ts, actor, key_label, tenant_id, tenant_name, action, target, status, result, payload_hash) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"), actor, key_label, tenant_id or "", tenant_name or "",
                       action, target, int(status or 0), (result or "")[:500], digest))

    def recent(self, limit=100):
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (int(limit),))]
