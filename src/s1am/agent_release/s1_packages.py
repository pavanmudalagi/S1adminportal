"""SentinelOne side: find the agent package(s) for one OS and version in Global scope, and download them.

Packages come from GET update/agent/packages (Global scope only: account and site packages are custom uploads).
The download is GET update/agent/download/{package_id}, which needs no site id for a Global package. SentinelOne
allows 2 downloads per minute per API token, so a 429 waits as long as it is told to.
While the file streams to disk, SHA-256, SHA-1 and QuickXorHash are computed in one pass; SentinelOne's own hash
(sha1) must match or the file is deleted and the release stops."""
import hashlib
import os
import time

import requests

from .quickxor import QuickXorHash

PACKAGES_PATH = "update/agent/packages"
AGENT_TYPES = {"Agent", "AgentAndRanger"}
READ_CHUNK = 1024 * 1024
DOWNLOAD_TRIES = 4
MAX_WAIT = 75                 # seconds; the API allows 2 downloads a minute


class ReleaseError(Exception):
    """A problem the user can act on; the message is safe to show (no tokens, no URLs with secrets)."""


class HashMismatch(ReleaseError):
    pass


def list_versions(client, os_type):
    """[(version, minorVersion, status)] of Global agent packages for one OS, newest first."""
    from ..agents.ga_versions import version_key
    seen = {}
    for p in _global_packages(client, os_type):
        seen.setdefault(p.get("version"), (p.get("version"), p.get("minorVersion") or "", p.get("status") or ""))
    return sorted(seen.values(), key=lambda v: version_key(v[0]) or (), reverse=True)


def _global_packages(client, os_type):
    params = {"osTypes": os_type, "limit": 100, "sortBy": "version", "sortOrder": "desc"}
    while True:
        data = client.request("GET", PACKAGES_PATH, params=params) or {}
        for p in data.get("data") or []:
            if (p.get("scopeLevel") == "global" and p.get("osType") == os_type and p.get("packageType") in AGENT_TYPES
                    and "sentinel" in (p.get("fileName") or "").lower()):
                yield p
        cursor = (data.get("pagination") or {}).get("nextCursor")
        if not cursor:
            return
        params = {**params, "cursor": cursor}


def _matches(pkg, spec):
    for key, want in spec.items():
        have = pkg.get(key)
        if isinstance(want, str) and isinstance(have, str):
            if have.lower() != want.lower():
                return False
        elif have != want:
            return False
    return True


def find_packages(client, os_type, version, file_specs):
    """The packages to publish: Global, this OS and exact version, matching any of the configured file specs."""
    pkgs = [p for p in _global_packages(client, os_type) if p.get("version") == version]
    if not pkgs:
        raise ReleaseError(f"No Global {os_type} agent package with version {version} on the Staging console.")
    chosen, seen = [], set()
    for spec in file_specs:
        for p in pkgs:
            if _matches(p, spec) and p["id"] not in seen:
                seen.add(p["id"]); chosen.append(p)
    if not chosen:
        names = ", ".join(sorted(p.get("fileName") or "?" for p in pkgs))
        raise ReleaseError(f"Version {version} exists for {os_type}, but no file matches the rules table ({names}).")
    return [{"package_id": p["id"], "file_name": p.get("fileName"), "size": p.get("fileSize"), "sha1_s1": (p.get("sha1") or "").lower(),
             "os_arch": p.get("osArch") or "", "extension": p.get("fileExtension") or "", "minor": p.get("minorVersion") or "",
             "status_s1": p.get("status") or ""} for p in chosen]


def download(client, file, dest_dir, progress=None, http=requests, sleep=time.sleep):
    """Stream one package to dest_dir and verify it. Returns the hashes and the local path.
    Raises HashMismatch (and deletes the file) if SentinelOne's sha1 or size does not match."""
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, os.path.basename(file["file_name"]))
    url = client._build_url(f"update/agent/download/{file['package_id']}")
    headers = {**client._headers(), "Accept": "application/octet-stream"}
    for attempt in range(1, DOWNLOAD_TRIES + 1):
        try:
            resp = http.get(url, headers=headers, stream=True, timeout=(10, 120), verify=client.verify)
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt == DOWNLOAD_TRIES:
                raise ReleaseError(f"Could not download {file['file_name']} from SentinelOne: the connection failed.") from exc
            sleep(min(MAX_WAIT, 2 ** attempt))
            continue
        if resp.status_code == 429 and attempt < DOWNLOAD_TRIES:
            try:
                wait = float(resp.headers.get("Retry-After", 31))
            except (TypeError, ValueError):
                wait = 31.0
            resp.close()
            sleep(min(MAX_WAIT, max(1.0, wait)))
            continue
        if resp.status_code >= 500 and attempt < DOWNLOAD_TRIES:
            resp.close()
            sleep(min(MAX_WAIT, 2 ** attempt))
            continue
        break
    if resp.status_code != 200:
        resp.close()
        raise ReleaseError(f"SentinelOne answered HTTP {resp.status_code} for the download of {file['file_name']}.")
    sha256, sha1, qx, done = hashlib.sha256(), hashlib.sha1(), QuickXorHash(), 0
    total = file.get("size") or int(resp.headers.get("Content-Length") or 0)
    try:
        with open(path, "wb") as fh:
            for chunk in resp.iter_content(READ_CHUNK):
                if not chunk:
                    continue
                fh.write(chunk); sha256.update(chunk); sha1.update(chunk); qx.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    finally:
        resp.close()
    got = {"sha256": sha256.hexdigest(), "sha1": sha1.hexdigest(), "quickxor": qx.b64(), "size": done, "local_path": path}
    problems = []
    if file.get("sha1_s1") and got["sha1"] != file["sha1_s1"]:
        problems.append(f"SHA-1 is {got['sha1']}, SentinelOne says {file['sha1_s1']}")
    if file.get("size") and done != int(file["size"]):
        problems.append(f"size is {done} bytes, SentinelOne says {file['size']}")
    if not file.get("sha1_s1"):
        problems.append("SentinelOne returned no hash for this package, so it cannot be verified")
    if problems:
        try:
            os.remove(path)
        except OSError:
            pass
        raise HashMismatch(f"{file['file_name']}: " + "; ".join(problems) + ". The file was deleted and nothing was uploaded.")
    return got
