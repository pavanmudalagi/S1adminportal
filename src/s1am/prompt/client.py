"""Upstream Prompt Security REST client. Adds the auth header and, inside a child tenant, x-ps-target-tenant
(never on the MSSP child-tenant endpoints, which always act on the MSSP org). Returns (status, body); any status of
400 and above raises PromptError(status, message) with the upstream message, the key scrubbed out of it."""
import json
import re
import ssl

import requests

MSSP_PATHS = ("/api/tenants/child-tenants",)      # and everything under it (…/licenses)
TIMEOUT = (5, 30)                                  # connect, read (seconds)
_TENANT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}")


class PromptError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = int(status), message

    def as_dict(self):
        return {"status": self.status, "message": self.message}


def is_mssp_path(path):
    p = "/" + path.lstrip("/")
    return any(p == m or p.startswith(m + "/") or p.startswith(m + "?") for m in MSSP_PATHS)


def check_tenant(tenant):
    """A child tenant id safe to put in a header, or '' for the key's own tenant."""
    tenant = (tenant or "").strip()
    if tenant and not _TENANT_RE.fullmatch(tenant):
        raise PromptError(400, "That tenant id is not valid.")
    return tenant


def _message(resp):
    try:
        body = resp.json()
    except ValueError:
        text = (resp.text or "").strip()
        return text[:500] or resp.reason or f"HTTP {resp.status_code}"
    if isinstance(body, dict):
        for k in ("message", "error", "detail", "title"):
            v = body.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()[:1000]
            if isinstance(v, dict) and isinstance(v.get("message"), str):
                return v["message"][:1000]
        if isinstance(body.get("errors"), list) and body["errors"]:
            return "; ".join(str(e.get("message") if isinstance(e, dict) else e) for e in body["errors"])[:1000]
    return json.dumps(body)[:500]


class PromptClient:
    def __init__(self, base_url, api_key, timeout=TIMEOUT, http=None):
        self.base_url = base_url.rstrip("/")
        self._key = api_key
        self.timeout = timeout
        self._http = http or requests.request

    def headers(self, path, tenant=None):
        h = {"Authorization": f"Api {self._key}", "Accept": "application/json"}
        tenant = check_tenant(tenant)
        if tenant and not is_mssp_path(path):
            h["x-ps-target-tenant"] = tenant
        return h

    def _scrub(self, text):
        return text.replace(self._key, "psk_****") if self._key and isinstance(text, str) else text

    def request(self, method, path, params=None, body=None, tenant=None):
        path = "/" + path.lstrip("/")
        headers = self.headers(path, tenant)
        if body is not None:
            headers["Content-Type"] = "application/json"
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        try:
            resp = self._http(method=method, url=self.base_url + path, headers=headers, params=params or None,
                              data=json.dumps(body) if body is not None else None, timeout=self.timeout)
        except requests.Timeout:
            raise PromptError(504, "Prompt Security did not answer in time. Try again.")
        except requests.exceptions.SSLError as exc:
            if "PROTOCOL_VERSION" in str(exc).upper() or "LibreSSL" in ssl.OPENSSL_VERSION:
                raise PromptError(502, f"Secure connection failed: the portal's Python uses {ssl.OPENSSL_VERSION}, which cannot "
                                       "use TLS 1.3, and Prompt Security requires it. Run the portal with Python 3.11 or newer "
                                       "(see README, Setup).")
            raise PromptError(502, "Secure connection to Prompt Security failed (certificate or TLS error). Check the console "
                                   "URL, and any proxy or TLS inspection on your network.")
        except requests.RequestException:
            raise PromptError(502, "Could not reach Prompt Security. Check the console URL and your network, then try again.")
        if resp.status_code >= 400:
            raise PromptError(resp.status_code, self._scrub(_message(resp)))
        if not resp.content:
            return resp.status_code, {}
        try:
            return resp.status_code, resp.json()
        except ValueError:
            return resp.status_code, {"message": self._scrub(resp.text[:1000])}
