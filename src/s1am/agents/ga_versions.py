"""Latest GA agent version per OS on every configured console — read-only.

Source: ``GET update/agent/packages`` (Agent management › Packages in the console), cursor-paged with
``pagination.nextCursor``; ``limit`` is at most 100. Checked on Staging 2026-12-13: 226 packages in 3 pages,
osType windows | linux | linux_k8s | macos | windows_legacy, status ga | ea, scopeLevel global | account | site.

Rules:
* Only ``status == "ga"`` and ``scopeLevel == "global"`` count: account and site packages are custom uploads.
* SP releases carry status "ga", so they count as GA with no special case. ``minorVersion`` (GA, SP2, EA2) is shown only.
* Versions compare numerically segment by segment, never as strings: 26.3.1.10 beats 26.3.1.9.
* One figure per osType; windows_legacy is its own version line and its own row.
* The latest EA per OS is returned next to it as secondary information.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone

from ..api.exceptions import SentinelOneError

PACKAGES_PATH = "update/agent/packages"
PAGE_LIMIT = 100                 # the API's maximum
CONSOLE_TIMEOUT = 30             # seconds one console may take before it is reported as unreachable
CACHE_TTL = 30 * 60              # seconds the result is served from memory
MAX_WORKERS = 16
OS_ORDER = ["windows", "windows_legacy", "macos", "linux", "linux_k8s"]


def version_key(version):
    """Comparable tuple for a dotted version, or None if a segment is not a number.

    Trailing zero segments are dropped so 26.3.1 and 26.3.1.0 compare equal, while 26.3.1.1 still beats 26.3.1."""
    parts = str(version or "").strip().split(".")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return tuple(nums)


def compare_versions(a, b):
    """-1, 0 or 1 as version a is lower than, equal to or higher than b. A version that does not parse is lowest."""
    ka, kb = version_key(a), version_key(b)
    if ka is None or kb is None:
        return (ka is not None) - (kb is not None)
    return (ka > kb) - (ka < kb)


def latest_by_os(packages, status="ga"):
    """{osType: {"version", "minorVersion"}} for the highest global package of the given status per OS."""
    best = {}
    for pkg in packages or []:
        if not isinstance(pkg, dict):
            continue
        if pkg.get("status") != status or pkg.get("scopeLevel") != "global":
            continue
        os_type, version = pkg.get("osType") or "", pkg.get("version") or ""
        if not os_type or version_key(version) is None:
            continue
        cur = best.get(os_type)
        if cur is None or compare_versions(version, cur["version"]) > 0:
            best[os_type] = {"version": version, "minorVersion": pkg.get("minorVersion") or ""}
    return best


def fetch_packages(client):
    """Every package on one console, following nextCursor until it is empty."""
    params = {"limit": PAGE_LIMIT}
    items = []
    while True:
        data = client.request("GET", PACKAGES_PATH, params=params)
        page = data.get("data") if isinstance(data, dict) else data
        items.extend(page or [])
        cursor = (data.get("pagination") or {}).get("nextCursor") if isinstance(data, dict) else None
        if not cursor:
            return items
        params = {"limit": PAGE_LIMIT, "cursor": cursor}


def fetch_latest_ga(client):
    """{osType: {version, minorVersion}} for the latest GA on one console."""
    return latest_by_os(fetch_packages(client), "ga")


def _error_text(exc):
    code = getattr(exc, "status_code", None)
    if code == 401:
        return "Unauthorized: the API token is invalid or expired"
    if code == 403:
        return "Forbidden: the API token cannot read agent packages"
    if isinstance(exc, SentinelOneError):
        return str(exc.args[0] if exc.args else exc)[:300]   # the message only, not the response body
    return str(exc)[:300] or exc.__class__.__name__


def _one_console(client_for, code):
    client = client_for(code)
    client.timeout = min(client.timeout or CONSOLE_TIMEOUT, CONSOLE_TIMEOUT)   # a hung call ends its thread soon after
    packages = fetch_packages(client)
    return {"ga": latest_by_os(packages, "ga"), "ea": latest_by_os(packages, "ea"), "packages": len(packages)}


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def build_result(per_console, labels=None):
    """Response body from [(code, {"ga", "ea", "packages"} | None, error | None)], in that order."""
    labels = labels or {}
    overall, overall_minor, overall_ea = {}, {}, {}
    for _, res, _err in per_console:
        if not res:
            continue
        for os_type, rec in res["ga"].items():
            if os_type not in overall or compare_versions(rec["version"], overall[os_type]) > 0:
                overall[os_type], overall_minor[os_type] = rec["version"], rec["minorVersion"]
        for os_type, rec in res["ea"].items():
            if os_type not in overall_ea or compare_versions(rec["version"], overall_ea[os_type]["version"]) > 0:
                overall_ea[os_type] = rec
    consoles = []
    for code, res, err in per_console:
        row = {"name": labels.get(code) or code, "console": code, "ga": {}, "gaMinor": {}, "ea": {}, "behind": []}
        if res:
            row["ga"] = {o: r["version"] for o, r in res["ga"].items()}
            row["gaMinor"] = {o: r["minorVersion"] for o, r in res["ga"].items()}
            row["ea"] = res["ea"]
            row["packages"] = res["packages"]
            row["behind"] = [o for o in _ordered(row["ga"]) if compare_versions(row["ga"][o], overall[o]) < 0]
        else:
            row["error"] = err or "unreachable"
        consoles.append(row)
    return {
        "overall": overall,
        "overallMinor": overall_minor,
        "overallEa": overall_ea,
        "osTypes": _ordered(set(overall) | {o for c in consoles for o in c["ga"]}),
        "consoles": consoles,
        "fetchedAt": _now_iso(),
    }


def _ordered(os_types):
    return sorted(os_types, key=lambda o: (OS_ORDER.index(o) if o in OS_ORDER else len(OS_ORDER), o))


def scan(client_for, consoles, labels=None, timeout=CONSOLE_TIMEOUT):
    """Every console in parallel. A console that fails or takes longer than `timeout` seconds is marked with its error."""
    per = []
    if consoles:
        pool = ThreadPoolExecutor(max_workers=max(1, min(MAX_WORKERS, len(consoles))), thread_name_prefix="ga-versions")
        futures = {code: pool.submit(_one_console, client_for, code) for code in consoles}
        wait(futures.values(), timeout=timeout)   # one shared deadline: all consoles start together
        for code, fut in futures.items():
            if not fut.done():
                fut.cancel()
                per.append((code, None, f"No answer within {timeout:g} s"))
                continue
            try:
                per.append((code, fut.result(), None))
            except Exception as exc:
                per.append((code, None, _error_text(exc)))
        pool.shutdown(wait=False, cancel_futures=True)   # a hung console must not hold up the response
    return build_result(per, labels)


_cache = {"result": None, "at": 0.0, "key": None}
_cache_lock = threading.Lock()
_scan_lock = threading.Lock()


def cached_scan(client_for, consoles, labels=None, force=False, ttl=CACHE_TTL, **kw):
    """The last scan if it is younger than `ttl` and covered the same consoles, else a new one."""
    key = tuple(sorted(consoles))

    def hit():
        if _cache["result"] and _cache["key"] == key and time.time() - _cache["at"] < ttl:
            return dict(_cache["result"], fromCache=True, ageSeconds=int(time.time() - _cache["at"]))
        return None

    if not force:
        with _cache_lock:
            if (r := hit()):
                return r
    with _scan_lock:   # two tabs refreshing at once share one scan
        if not force:
            with _cache_lock:
                if (r := hit()):
                    return r
        result = scan(client_for, consoles, labels, **kw)
        with _cache_lock:
            _cache.update(result=result, at=time.time(), key=key)
    return dict(result, fromCache=False, ageSeconds=0)


def clear_cache():
    with _cache_lock:
        _cache.update(result=None, at=0.0, key=None)
