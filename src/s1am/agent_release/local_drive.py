"""OneDrive without an Entra app: copy releases into the OneDrive folder that the OneDrive app syncs on this computer.

Same interface as graph.Graph, so the workflow does not care which one it has. Paths are relative to the parent of
the configured base folder (so they read "Agent releases/26.1.3.8805/MacOS/..."), and can never leave it.
A copy is written to a temporary name, flushed, checked against the verified SHA-256 and only then renamed, so a
half-copied installer never appears in the synced folder. The OneDrive app then uploads it in its own time.
There is no API for sharing links here: tickets carry the base folder's sharing link, which the user creates once
(Share › Copy link). Subfolders inherit the base folder's sharing."""
import hashlib
import os
from pathlib import Path

from .s1_packages import ReleaseError

COPY_CHUNK = 4 * 1024 * 1024
HOME = Path.home()


def onedrive_roots():
    """The OneDrive folders this computer syncs (macOS CloudStorage, and the older ~/OneDrive… locations)."""
    found = []
    for base, pattern in ((HOME / "Library" / "CloudStorage", "OneDrive*"), (HOME, "OneDrive*")):
        try:
            for p in sorted(base.glob(pattern)):
                if p.is_dir() and "CloudTemp" not in p.name and p.resolve() not in [f.resolve() for f in found]:
                    found.append(p)
        except OSError:
            pass
    return found


def inside_onedrive(path):
    p = Path(path).expanduser().resolve()
    return any(p == r.resolve() or r.resolve() in p.parents for r in onedrive_roots())


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(COPY_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


class LocalDrive:
    """Writes under base_folder's parent. drive_id is set so the workflow skips the Graph library lookup."""
    is_local = True

    def __init__(self, base_folder, share_link=""):
        self.base = Path(base_folder).expanduser()
        self.root = self.base.parent
        self.share = share_link
        self.drive_id = "local"             # missing folders along the path are created on the first publish

    def resolve_drive(self, *a, **k):
        return self.drive_id

    def _abs(self, rel):
        p = (self.root / rel.strip("/")).resolve()
        if p != self.root.resolve() and self.root.resolve() not in p.parents:
            raise ReleaseError("That path leaves the OneDrive folder.")
        return p

    def item(self, rel):
        p = self._abs(rel)
        if not p.exists():
            return None
        return {"id": str(p), "name": p.name, "size": p.stat().st_size, **({"folder": {}} if p.is_dir() else {"file": {}})}

    def ensure_folder(self, rel):
        p = self._abs(rel)
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ReleaseError(f"Could not create {p}: {exc.strerror}.") from exc
        return {"id": str(p), "name": p.name, "folder": {}}

    def same_file(self, rel, quickxor=None, size=None, sha256=None):
        """The existing file if it is already there with the same size and SHA-256."""
        p = self._abs(rel)
        if not p.is_file() or (size is not None and p.stat().st_size != int(size)):
            return None
        return {"id": str(p), "name": p.name} if sha256 and _sha256(p) == sha256 else None

    def upload(self, local_path, rel, progress=None, sha256=None):
        dest = self._abs(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name("." + dest.name + ".s1am-partial")
        size, done, h = os.path.getsize(local_path), 0, hashlib.sha256()
        try:
            with open(local_path, "rb") as src, open(tmp, "wb") as out:
                for chunk in iter(lambda: src.read(COPY_CHUNK), b""):
                    out.write(chunk); h.update(chunk); done += len(chunk)
                    if progress:
                        progress(done, size)
                out.flush(); os.fsync(out.fileno())
            if sha256 and _sha256(tmp) != sha256:
                raise ReleaseError(f"The copy of {dest.name} in the OneDrive folder does not match the verified file. Nothing was kept.")
            os.replace(tmp, dest)
        except OSError as exc:
            raise ReleaseError(f"Could not copy into the OneDrive folder ({exc.strerror}). Is there enough space, and is OneDrive running?") from exc
        finally:
            if tmp.exists():
                tmp.unlink()
        return {"id": str(dest), "name": dest.name}

    def share_link(self, item_id):
        """The base folder's sharing link for folders; files have none of their own here."""
        return self.share if Path(item_id).is_dir() else ""

    def delete_item(self, item_id):
        p = Path(item_id)
        if p.is_dir():
            p.rmdir()
        elif p.exists():
            p.unlink()
