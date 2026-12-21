"""SQLite store for agent releases and their audit trail: ~/.config/s1am/releases.db (override: S1AM_RELEASES_DB).

One row per (os, version), enforced by a UNIQUE constraint, so the same release can never be published twice.
Every step writes its result before the next one starts, which is what makes a failed release resumable.
No secret is ever stored here."""
import datetime
import hashlib
import json
import os
import sqlite3
import threading
from pathlib import Path

DEFAULT_DB = Path.home() / ".config" / "s1am" / "releases.db"
STATUSES = ("queued", "downloaded", "verified", "uploaded", "drafted", "approved", "created", "failed")
JSON_FIELDS = ("files", "drafts", "duplicates", "progress")
_LOCK = threading.RLock()


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


SCHEMA = """
CREATE TABLE IF NOT EXISTS releases (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  console TEXT NOT NULL, os TEXT NOT NULL, version TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', failed_step TEXT, error TEXT,
  files TEXT, folder_path TEXT, folder_link TEXT,
  drafts TEXT, duplicates TEXT,
  edr_key TEXT, lwt_key TEXT, itsm_key TEXT, lwt_linked INTEGER DEFAULT 0, itsm_linked INTEGER DEFAULT 0, commented INTEGER DEFAULT 0,
  requested_by TEXT, approved_by TEXT,
  created_at TEXT, updated_at TEXT, verified_at TEXT, uploaded_at TEXT, drafted_at TEXT, approved_at TEXT, finished_at TEXT,
  attempts INTEGER DEFAULT 0, progress TEXT,
  UNIQUE (os, version)
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, release_id INTEGER, os TEXT, version TEXT,
  action TEXT, result TEXT, payload_hash TEXT
);
"""


class DuplicateRelease(Exception):
    def __init__(self, row):
        super().__init__(f"{row['os']} {row['version']} is already {row['status']} (release #{row['id']}).")
        self.row = row


class Store:
    def __init__(self, path=None):
        self.path = Path(path or os.environ.get("S1AM_RELEASES_DB") or DEFAULT_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def _conn(self):
        c = sqlite3.connect(str(self.path), timeout=30)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _row(r):
        if r is None:
            return None
        d = dict(r)
        for f in JSON_FIELDS:
            d[f] = json.loads(d[f]) if d.get(f) else ([] if f in ("files", "duplicates") else {})
        return d

    def get(self, rid):
        with _LOCK, self._conn() as c:
            return self._row(c.execute("SELECT * FROM releases WHERE id = ?", (rid,)).fetchone())

    def find(self, os_type, version):
        with _LOCK, self._conn() as c:
            return self._row(c.execute("SELECT * FROM releases WHERE os = ? AND version = ?", (os_type, version)).fetchone())

    def list(self, limit=200):
        with _LOCK, self._conn() as c:
            return [self._row(r) for r in c.execute("SELECT * FROM releases ORDER BY id DESC LIMIT ?", (limit,))]

    def create(self, console, os_type, version, actor):
        """A new release, or DuplicateRelease if (os, version) already exists."""
        with _LOCK, self._conn() as c:
            try:
                cur = c.execute("INSERT INTO releases (console, os, version, status, requested_by, created_at, updated_at) "
                                "VALUES (?, ?, ?, 'queued', ?, ?, ?)", (console, os_type, version, actor, now(), now()))
            except sqlite3.IntegrityError:
                raise DuplicateRelease(self._row(c.execute("SELECT * FROM releases WHERE os = ? AND version = ?",
                                                           (os_type, version)).fetchone()))
            return cur.lastrowid

    def update(self, rid, **fields):
        for f in JSON_FIELDS:
            if f in fields and not isinstance(fields[f], str):
                fields[f] = json.dumps(fields[f])
        fields["updated_at"] = now()
        cols = ", ".join(f"{k} = ?" for k in fields)
        with _LOCK, self._conn() as c:
            c.execute(f"UPDATE releases SET {cols} WHERE id = ?", (*fields.values(), rid))
        return self.get(rid)

    def audit(self, actor, row, action, result, payload=None):
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16] if payload is not None else ""
        with _LOCK, self._conn() as c:
            c.execute("INSERT INTO audit (ts, actor, release_id, os, version, action, result, payload_hash) VALUES (?,?,?,?,?,?,?,?)",
                      (now(), actor, row["id"], row["os"], row["version"], action, str(result)[:500], digest))

    def audit_rows(self, rid=None, limit=200):
        with _LOCK, self._conn() as c:
            q, args = ("SELECT * FROM audit WHERE release_id = ? ORDER BY id DESC LIMIT ?", (rid, limit)) if rid else ("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
            return [dict(r) for r in c.execute(q, args)]
