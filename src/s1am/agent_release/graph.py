"""Microsoft Graph (OneDrive / SharePoint document library) for the release publisher.

App-only sign-in (client credentials) with msal; the app should hold Sites.Selected with write access granted on
the one site (see README). Files go up through an upload session in chunks of 32 x 320 KiB = 10 MiB, read from disk
one at a time (the installer is never held in memory). 429 and 5xx answers are retried, honouring Retry-After.
Nothing here logs or returns the client secret or an access token."""
import os
import time
from urllib.parse import quote

import requests

from .s1_packages import ReleaseError

GRAPH = "https://graph.microsoft.com/v1.0"
CHUNK = 32 * 320 * 1024          # 10 MiB, a multiple of 320 KiB as Graph requires
TRIES = 6
MAX_WAIT = 120


def msal_token_provider(tenant_id, client_id, client_secret):
    """A function that returns a fresh app-only Graph token (msal caches it until it expires)."""
    import msal
    app = msal.ConfidentialClientApplication(client_id, authority=f"https://login.microsoftonline.com/{tenant_id}",
                                             client_credential=client_secret)

    def token():
        res = app.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])
        if "access_token" not in res:
            # error_description can name the tenant or app, never the secret
            raise ReleaseError(f"Microsoft sign-in failed: {res.get('error', 'unknown error')}. Check GRAPH_TENANT_ID, "
                               "GRAPH_CLIENT_ID and GRAPH_CLIENT_SECRET, and that the app has access to the site.")
        return res["access_token"]
    return token


def _wait(resp, attempt):
    try:
        return min(MAX_WAIT, max(1.0, float(resp.headers.get("Retry-After"))))
    except (TypeError, ValueError):
        return min(MAX_WAIT, 2 ** attempt)


class Graph:
    def __init__(self, token, http=requests, sleep=time.sleep):
        self._token, self.http, self.sleep = token, http, sleep
        self.drive_id = None

    def _req(self, method, url, auth=True, **kw):
        url = url if url.startswith("https://") else GRAPH + url
        for attempt in range(1, TRIES + 1):
            headers = dict(kw.pop("headers", None) or {})
            if auth:
                headers["Authorization"] = "Bearer " + self._token()
            try:
                resp = self.http.request(method, url, headers=headers, timeout=(10, 120), **kw)
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt == TRIES:
                    raise ReleaseError("Could not reach Microsoft Graph. Check the network or proxy.") from exc
                self.sleep(min(MAX_WAIT, 2 ** attempt))
                kw["headers"] = headers
                continue
            if (resp.status_code == 429 or resp.status_code >= 500) and attempt < TRIES:
                self.sleep(_wait(resp, attempt))
                kw["headers"] = headers
                continue
            return resp
        return resp

    @staticmethod
    def _fail(resp, what):
        try:
            err = resp.json().get("error", {})
            msg = f"{err.get('code', '')}: {err.get('message', '')}".strip(": ")
        except ValueError:
            msg = resp.text[:200]
        hint = " The app may not have been granted access to this site (Sites.Selected)." if resp.status_code in (401, 403) else ""
        return ReleaseError(f"OneDrive {what} failed (HTTP {resp.status_code}): {msg}.{hint}")

    # ── where ──
    def resolve_drive(self, site="", drive_name="Documents", drive_id=""):
        if drive_id:
            self.drive_id = drive_id
            return drive_id
        r = self._req("GET", f"/sites/{site}")         # "host:/sites/Name" or a site id
        if r.status_code != 200:
            raise self._fail(r, f"site lookup ({site})")
        site_id = r.json()["id"]
        r = self._req("GET", f"/sites/{site_id}/drives")
        if r.status_code != 200:
            raise self._fail(r, "drive list")
        for d in r.json().get("value") or []:
            if (d.get("name") or "").lower() == drive_name.lower():
                self.drive_id = d["id"]
                return self.drive_id
        raise ReleaseError(f"The site has no document library called '{drive_name}'.")

    @staticmethod
    def _p(path):
        return quote(path.strip("/"), safe="/")

    def item(self, path):
        """The item at path, or None."""
        r = self._req("GET", f"/drives/{self.drive_id}/root:/{self._p(path)}")
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise self._fail(r, f"lookup of {path}")
        return r.json()

    def ensure_folder(self, path):
        """Create every missing folder along path; returns the last folder's item."""
        parts, cur, folder = [p for p in path.strip("/").split("/") if p], "", None
        for part in parts:
            parent = cur
            cur = f"{cur}/{part}" if cur else part
            folder = self.item(cur)
            if folder:
                continue
            url = f"/drives/{self.drive_id}/root/children" if not parent else f"/drives/{self.drive_id}/root:/{self._p(parent)}:/children"
            r = self._req("POST", url, json={"name": part, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"})
            if r.status_code == 409:            # made by someone else meanwhile
                folder = self.item(cur)
            elif r.status_code in (200, 201):
                folder = r.json()
            else:
                raise self._fail(r, f"creating folder {cur}")
        return folder

    def same_file(self, path, quickxor, size, sha256=None):
        """The existing item if a file with this QuickXorHash and size is already at path, else None."""
        it = self.item(path)
        if not it or "file" not in it:
            return None
        have = ((it.get("file") or {}).get("hashes") or {}).get("quickXorHash")
        return it if have and have == quickxor and int(it.get("size") or -1) == int(size) else None

    def upload(self, local_path, remote_path, progress=None):
        """Upload in 10 MiB chunks through an upload session. Returns the drive item."""
        size = os.path.getsize(local_path)
        for session_try in range(2):          # a lost session (404) is started again once
            r = self._req("POST", f"/drives/{self.drive_id}/root:/{self._p(remote_path)}:/createUploadSession",
                          json={"item": {"@microsoft.graph.conflictBehavior": "replace"}})
            if r.status_code != 200:
                raise self._fail(r, f"starting the upload of {remote_path}")
            upload_url, start, lost = r.json()["uploadUrl"], 0, False
            with open(local_path, "rb") as fh:
                while start < size:
                    fh.seek(start)
                    chunk = fh.read(CHUNK)
                    end = start + len(chunk) - 1
                    # the upload URL is pre-authorised: no Authorization header (Graph asks for that)
                    resp = self._req("PUT", upload_url, auth=False, data=chunk,
                                     headers={"Content-Length": str(len(chunk)), "Content-Range": f"bytes {start}-{end}/{size}"})
                    if resp.status_code in (200, 201):
                        if progress:
                            progress(size, size)
                        return resp.json()
                    if resp.status_code == 202:
                        nxt = (resp.json().get("nextExpectedRanges") or [f"{end + 1}-"])[0]
                        start = int(nxt.split("-")[0])
                        if progress:
                            progress(start, size)
                        continue
                    if resp.status_code == 404 and session_try == 0:
                        lost = True
                        break
                    raise self._fail(resp, f"upload of {remote_path} (bytes {start}-{end})")
            if not lost:
                break
        raise ReleaseError(f"The upload of {remote_path} did not finish.")

    def share_link(self, item_id):
        """A view-only link for people in the organisation."""
        r = self._req("POST", f"/drives/{self.drive_id}/items/{item_id}/createLink", json={"type": "view", "scope": "organization"})
        if r.status_code not in (200, 201):
            raise self._fail(r, "creating the sharing link")
        return r.json()["link"]["webUrl"]

    def delete_item(self, item_id):
        r = self._req("DELETE", f"/drives/{self.drive_id}/items/{item_id}")
        if r.status_code not in (200, 204):
            raise self._fail(r, "deleting the test folder")
