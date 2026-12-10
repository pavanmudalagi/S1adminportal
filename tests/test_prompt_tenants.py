"""Prompt Security tenant management: proxy headers, create 200 vs 201, DELETE with a body, bulk keeps going on
failure, keys never leave the backend, every write is audited."""
import json
import os
import stat

import pytest
import requests

from s1am.prompt import service as ps
from s1am.prompt.audit import AuditLog
from s1am.prompt.client import PromptClient, PromptError
from s1am.prompt.keys import KeyError_, KeyStore

KEY = "psk_live_SECRET_abcdef123456WXYZ"


class Resp:
    def __init__(self, status, body=None, text=None):
        self.status_code, self._body = status, body
        self.text = text if text is not None else (json.dumps(body) if body is not None else "")
        self.content = self.text.encode()
        self.reason = "x"

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


class Upstream:
    """Fake Prompt Security: records every call; `routes` maps (method, path) or a callable to responses."""
    def __init__(self, handler):
        self.calls, self.handler = [], handler

    def __call__(self, method, url, headers, params, data, timeout):
        path = url.split(".prompt.security", 1)[1]
        call = {"method": method, "path": path, "headers": dict(headers), "params": params or {},
                "body": json.loads(data) if data else None, "timeout": timeout}
        self.calls.append(call)
        out = self.handler(call)
        if isinstance(out, Exception):
            raise out
        return out


def client(handler):
    up = Upstream(handler)
    return PromptClient("https://uswest.prompt.security", KEY, http=up), up


# ── proxy header logic ──────────────────────────────────────────────────────

def test_target_header_is_omitted_on_the_mssp_endpoints_and_sent_otherwise():
    c, up = client(lambda call: Resp(200, {"tenants": [], "pagination": {"totalCount": 0}, "users": [], "licensesPerTenant": {}, "policies": []}))
    ps.list_tenants(c, 1, 10, "acme")
    ps.licenses(c, "t1,t2")
    c.request("GET", "/api/tenants/child-tenants", tenant="t-child")        # even if a tenant is passed by mistake
    ps.list_users(c, "t-child")
    ps.list_policies(c, "t-child", ["Employees"])
    ps.list_users(c, "")                                                    # "my own tenant": no header
    heads = [(x["path"], x["headers"].get("x-ps-target-tenant")) for x in up.calls]
    assert heads == [("/api/tenants/child-tenants", None), ("/api/tenants/child-tenants/licenses", None), ("/api/tenants/child-tenants", None),
                     ("/api/users/v1", "t-child"), ("/api/tenants/policy", "t-child"), ("/api/users/v1", None)]
    assert all(x["headers"]["Authorization"] == f"Api {KEY}" for x in up.calls)
    assert all(x["timeout"] == (5, 30) for x in up.calls)
    assert up.calls[0]["params"] == {"pageNumber": 1, "pageSize": 10, "search": "acme"} and up.calls[1]["params"]["tenantIds"] == "t1,t2"


def test_bad_tenant_ids_never_reach_a_header():
    c, up = client(lambda call: Resp(200, {}))
    for bad in ("t1\r\nX-Evil: 1", "a b", "x" * 200):
        with pytest.raises(PromptError) as e:
            ps.list_users(c, bad)
        assert e.value.status == 400
    assert up.calls == []


def test_page_size_follows_the_spec_maximum():
    c, _ = client(lambda call: Resp(200, {}))
    with pytest.raises(PromptError, match="between 1 and 50"):
        ps.list_tenants(c, 1, 100)


# ── create: 200 vs 201 ──────────────────────────────────────────────────────

def test_create_user_201_is_created_and_200_is_already_there():
    user = {"id": "u1", "email": "a@x.com", "name": "A", "roles": ["Editor"], "updatedTime": None}
    for code, outcome in ((201, "created"), (200, "exists")):
        c, up = client(lambda call, code=code: Resp(code, user))
        status, data, out = ps.create_user(c, "t1", "a@x.com", "A", "Editor", True)
        assert (status, out, data["id"]) == (code, outcome, "u1")
        assert up.calls[0]["body"] == {"email": "a@x.com", "name": "A", "roles": ["Editor"], "sendInviteEmail": True}   # exactly one role
        assert up.calls[0]["headers"]["x-ps-target-tenant"] == "t1"


def test_create_user_checks_input_before_calling():
    c, up = client(lambda call: Resp(201, {}))
    for args, msg in ((("bad", "A", "Admin"), "valid email"), (("a@x.com", "", "Admin"), "Name is required"), (("a@x.com", "A", "Owner"), "Admin, Editor or Viewer")):
        with pytest.raises(PromptError, match=msg):
            ps.create_user(c, "t1", *args)
    assert up.calls == []


# ── update / delete ─────────────────────────────────────────────────────────

def test_update_sends_a_single_role_and_delete_sends_the_email_in_the_body():
    c, up = client(lambda call: Resp(200, {"success": True} if call["method"] == "DELETE" else {"id": "u1"}))
    ps.update_user(c, "t1", "u1", "Ann", "a@x.com", "Viewer")
    ps.delete_user(c, "t1", "u1", "a@x.com")
    put, delete = up.calls
    assert (put["method"], put["path"], put["body"]) == ("PUT", "/api/users/v1/u1", {"name": "Ann", "email": "a@x.com", "role": "Viewer"})
    assert (delete["method"], delete["path"], delete["body"]) == ("DELETE", "/api/users/v1/u1", {"email": "a@x.com"})
    assert delete["headers"]["Content-Type"] == "application/json" and delete["headers"]["x-ps-target-tenant"] == "t1"


def test_upstream_errors_pass_through_as_status_and_message_with_the_key_scrubbed():
    c, _ = client(lambda call: Resp(409, {"error": "Conflict", "message": "Policy is used by a Security Rule"}))
    with pytest.raises(PromptError) as e:
        ps.delete_policy(c, "t1", "p1")
    assert e.value.as_dict() == {"status": 409, "message": "Policy is used by a Security Rule"}
    c, _ = client(lambda call: Resp(401, {"error": "Unauthorized", "message": f"bad key {KEY}"}))
    with pytest.raises(PromptError) as e:
        ps.list_users(c, "t1")
    assert e.value.status == 401 and KEY not in e.value.message and "psk_****" in e.value.message
    c, _ = client(lambda call: requests.Timeout())
    with pytest.raises(PromptError) as e:
        ps.list_users(c, "t1")
    assert e.value.status == 504
    c, _ = client(lambda call: requests.ConnectionError())
    with pytest.raises(PromptError) as e:
        ps.list_users(c, "t1")
    assert e.value.status == 502


def test_a_tls_failure_says_why_instead_of_could_not_reach():
    err = requests.exceptions.SSLError("[SSL: TLSV1_ALERT_PROTOCOL_VERSION] tlsv1 alert protocol version")
    c, _ = client(lambda call: err)
    with pytest.raises(PromptError) as e:
        ps.list_users(c, "t1")
    assert e.value.status == 502 and "TLS 1.3" in e.value.message and "Python 3.11" in e.value.message
    c, _ = client(lambda call: requests.exceptions.SSLError("certificate verify failed"))
    with pytest.raises(PromptError) as e:
        ps.list_users(c, "t1")
    import ssl
    assert "Secure connection" in e.value.message and ("TLS 1.3" in e.value.message) == ("LibreSSL" in ssl.OPENSSL_VERSION)


def test_find_user_matches_the_exact_email_only():
    users = [{"id": "u1", "email": "ann.smith@x.com", "roles": ["Admin"]}, {"id": "u2", "email": "Ann@X.com", "roles": ["Viewer"]}]
    c, up = client(lambda call: Resp(200, {"users": users, "pagination": {"nextPage": None}}))
    assert ps.find_user(c, "t1", "ann@x.com")["id"] == "u2"
    assert ps.find_user(c, "t1", "bob@x.com") is None


def test_policy_create_requeries_by_name_for_the_id():
    def h(call):
        if call["method"] == "POST":
            return Resp(200, {"message": "Policy created"})
        return Resp(200, {"policies": [{"id": "p9", "name": "Block secrets", "policyType": "Employees", "promptContent": {}}]})
    c, up = client(h)
    status, msg, pol = ps.create_policy(c, "t1", "Block secrets", {"Secrets": {"action": "redact_all", "data_types": []}})
    assert (status, msg, pol["id"]) == (200, "Policy created", "p9")
    assert up.calls[0]["body"]["type"] == "Employees" and up.calls[1]["params"] == {"name": "Block secrets"}
    with pytest.raises(PromptError, match="Unknown detector"):
        ps.create_policy(c, "t1", "x", {"Made Up": {}})


# ── bulk ────────────────────────────────────────────────────────────────────

TENANTS = [{"id": f"t{i}", "name": f"Tenant {i}"} for i in range(1, 8)]


def test_bulk_add_keeps_going_when_a_tenant_fails():
    def h(call):
        t = call["headers"].get("x-ps-target-tenant")
        if t == "t3":
            return Resp(401, {"message": "MSSP does not manage this tenant"})
        if t == "t5":
            return requests.ConnectionError()
        return Resp(200 if t == "t2" else 201, {"id": "u", "email": "a@x.com", "roles": ["Viewer"]})
    c, up = client(h)
    events, audits = [], []
    out = ps.bulk(c, "add", TENANTS, {"email": "a@x.com", "name": "A", "role": "Viewer"}, dry_run=False,
                  on_event=events.append, audit=lambda *a: audits.append(a))
    states = {r["tenant"]: r["state"] for r in out["results"]}
    assert states == {"t1": "created", "t2": "exists", "t3": "failed", "t4": "created", "t5": "failed", "t6": "created", "t7": "created"}
    assert out["counts"] == {"created": 4, "exists": 1, "failed": 2}
    assert next(r for r in out["results"] if r["tenant"] == "t3")["message"] == "MSSP does not manage this tenant"
    assert [r["tenant"] for r in out["results"]] == [t["id"] for t in TENANTS]          # results in the order picked
    assert sum(e["state"] == "running" for e in events) == 7 and len(audits) == 7        # every write attempt audited
    assert len(up.calls) == 7


def test_bulk_remove_looks_up_first_and_dry_run_only_reads():
    present = {"t1": {"id": "u1", "email": "A@x.com", "roles": ["Editor"]}, "t2": None, "t3": {"id": "u3", "email": "a@x.com", "roles": ["Admin"]}}

    def h(call):
        t = call["headers"]["x-ps-target-tenant"]
        if call["method"] == "GET":
            u = present[t]
            return Resp(200, {"users": [u] if u else [], "pagination": {"nextPage": None}})
        if t == "t3":
            return Resp(403, {"message": "Forbidden"})
        return Resp(200, {"success": True})
    c, up = client(h)
    three = TENANTS[:3]
    dry = ps.bulk(c, "remove", three, {"email": "a@x.com"}, dry_run=True)
    assert [r["state"] for r in dry["results"]] == ["found", "absent", "found"] and all(x["method"] == "GET" for x in up.calls)
    up.calls.clear()
    real = ps.bulk(c, "remove", three, {"email": "a@x.com"}, dry_run=False, audit=lambda *a: None)
    assert [r["state"] for r in real["results"]] == ["removed", "absent", "failed"]
    deletes = [x for x in up.calls if x["method"] == "DELETE"]
    assert {(x["path"], x["body"]["email"]) for x in deletes} == {("/api/users/v1/u1", "A@x.com"), ("/api/users/v1/u3", "a@x.com")}


def test_bulk_add_dry_run_shows_where_the_user_already_exists():
    c, _ = client(lambda call: Resp(200, {"users": [{"id": "u", "email": "a@x.com", "roles": ["Viewer"]}] if call["headers"]["x-ps-target-tenant"] == "t2" else [],
                                          "pagination": {"nextPage": None}}))
    out = ps.bulk(c, "add", TENANTS[:3], {"email": "a@x.com", "name": "A", "role": "Admin"}, dry_run=True)
    assert [r["state"] for r in out["results"]] == ["will_create", "exists", "will_create"]


def test_bulk_never_runs_more_than_five_at_once():
    import threading
    import time
    live, peak, lock = [0], [0], threading.Lock()

    def h(call):
        with lock:
            live[0] += 1; peak[0] = max(peak[0], live[0])
        time.sleep(0.03)
        with lock:
            live[0] -= 1
        return Resp(201, {"id": "u"})
    c, _ = client(h)
    ps.bulk(c, "add", [{"id": f"t{i}"} for i in range(20)], {"email": "a@x.com", "name": "A", "role": "Viewer"}, dry_run=False, workers=50)
    assert peak[0] <= 5


# ── keys ────────────────────────────────────────────────────────────────────

def test_key_store_keeps_the_key_private(tmp_path):
    ks = KeyStore(tmp_path / "k.json")
    pub = ks.save("MSSP US", key=KEY)
    assert pub["keys"] == [{"label": "MSSP US", "last4": "WXYZ", "base_url": "https://uswest.prompt.security", "added": pub["keys"][0]["added"], "updated": pub["keys"][0]["updated"]}]
    assert KEY not in json.dumps(pub) and pub["active"] == "MSSP US"
    assert stat.S_IMODE(os.stat(tmp_path / "k.json").st_mode) == 0o600
    ks.save("MSSP EU", key="psk_other_key_000000001234", base_url="https://eunorth.prompt.security")
    ks.save("MSSP US", base_url="https://useast.prompt.security")        # key left blank: kept
    assert ks.get("MSSP US") == ("MSSP US", KEY, "https://useast.prompt.security")
    ks.save("US main", old_label="MSSP US")                               # rename keeps the key
    assert ks.get("US main")[1] == KEY and ks.get()[0] == "US main"
    ks.delete("US main")
    assert ks.get()[0] == "MSSP EU"
    for kw, msg in (({"label": "x", "key": "nope"}, "psk_"), ({"label": "x", "key": KEY, "base_url": "https://evil.example.com"}, "prompt.security"),
                    ({"label": "x", "key": KEY, "base_url": "http://uswest.prompt.security"}, "https"), ({"label": "", "key": KEY}, "Label")):
        with pytest.raises(KeyError_, match=msg):
            ks.save(**kw)


# ── web routes ──────────────────────────────────────────────────────────────

@pytest.fixture
def web(tmp_path, monkeypatch):
    import s1am.components.app as a
    import s1am.prompt.client as pc
    monkeypatch.setenv("S1AM_PROMPT_KEYS_PATH", str(tmp_path / "keys.json"))
    monkeypatch.setenv("S1AM_PROMPT_DB_PATH", str(tmp_path / "prompt.db"))
    monkeypatch.setattr(a, "_pt_actor", lambda: "tester")
    up = Upstream(lambda call: Resp(200, {}))
    monkeypatch.setattr(pc.requests, "request", up)
    return a.app.test_client(), up


def test_routes_never_return_the_key_and_need_one(web):
    c, up = web
    r = c.get("/api/prompt/users?tenant=t1")
    assert r.status_code == 428 and r.get_json()["status"] == 428 and "Settings" in r.get_json()["message"]
    r = c.post("/api/prompt/keys", json={"label": "MSSP", "key": KEY})
    assert r.status_code == 200 and KEY not in r.get_data(as_text=True) and r.get_json()["keys"][0]["last4"] == "WXYZ"
    assert KEY not in c.get("/api/prompt/keys").get_data(as_text=True)
    up.handler = lambda call: Resp(200, {"tenants": [{"id": "t1", "name": "a"}], "pagination": {"totalCount": 3}})
    t = c.post("/api/prompt/keys/MSSP/test").get_json()
    assert t["ok"] and t["kind"] == "mssp" and up.calls[-1]["params"] == {"pageNumber": 1, "pageSize": 1}
    up.handler = lambda call: Resp(401, {"message": "Invalid API key"})
    t = c.post("/api/prompt/keys/MSSP/test").get_json()
    assert not t["ok"] and t["status"] == 401 and "invalid or revoked" in t["message"]


def test_routes_pass_status_through_send_headers_and_audit_writes(web):
    c, up = web
    c.post("/api/prompt/keys", json={"label": "MSSP", "key": KEY})
    up.handler = lambda call: Resp(200, {"tenants": [], "pagination": {}})
    c.get("/api/prompt/child-tenants?pageSize=10&search=acme&tenant=t1")
    assert "x-ps-target-tenant" not in up.calls[-1]["headers"]
    up.handler = lambda call: Resp(201, {"id": "u1", "email": "a@x.com", "name": "A", "roles": ["Admin"], "updatedTime": None})
    r = c.post("/api/prompt/users?tenant=t1&tenantName=Acme", json={"email": "a@x.com", "name": "A", "role": "Admin", "sendInviteEmail": False})
    assert r.status_code == 201 and up.calls[-1]["headers"]["x-ps-target-tenant"] == "t1"
    up.handler = lambda call: Resp(200, {"id": "u1", "email": "a@x.com"})
    assert c.post("/api/prompt/users?tenant=t1", json={"email": "a@x.com", "name": "A", "role": "Admin"}).status_code == 200
    up.handler = lambda call: Resp(403, {"error": "Forbidden", "message": "Insufficient role"})
    r = c.open("/api/prompt/users/u1?tenant=t1&tenantName=Acme", method="DELETE", json={"email": "a@x.com"})
    assert r.status_code == 403 and r.get_json() == {"status": 403, "message": "Insufficient role"} and up.calls[-1]["body"] == {"email": "a@x.com"}
    up.handler = lambda call: Resp(200, {"message": "ok"})
    r = c.put("/api/prompt/policies/p1?tenant=t1", json={"name": "P", "promptContent": {}})
    assert r.status_code == 400 and "replaces the whole policy" in r.get_json()["message"]
    n = len(up.calls)
    assert c.put("/api/prompt/policies/p1?tenant=t1", json={"name": "P", "promptContent": {}, "confirmReplace": True}).status_code == 200 and len(up.calls) == n + 1
    log = AuditLog().recent()
    acts = [(e["action"], e["tenant_id"], e["status"], e["result"]) for e in reversed(log)]
    assert ("user.create", "t1", 201, "created") in acts and ("user.create", "t1", 200, "exists") in acts
    assert ("user.delete", "t1", 403, "failed: Insufficient role") in acts and ("policy.update", "t1", 200, "ok") in acts
    assert all(e["actor"] == "tester" for e in log) and next(e for e in log if e["action"] == "user.delete")["tenant_name"] == "Acme"
    assert KEY not in json.dumps(log)


def test_bulk_route_streams_and_removal_needs_typed_confirmation(web):
    c, up = web
    c.post("/api/prompt/keys", json={"label": "MSSP", "key": KEY})
    body = {"action": "remove", "tenants": [{"id": "t1"}, {"id": "t2"}], "user": {"email": "a@x.com"}, "dry_run": False}
    r = c.post("/api/prompt/bulk", json=body)
    assert r.status_code == 400 and "REMOVE" in r.get_json()["message"] and up.calls == []
    up.handler = lambda call: Resp(200, {"users": [{"id": "u", "email": "a@x.com", "roles": ["Viewer"]}], "pagination": {}}) if call["method"] == "GET" else (
        Resp(500, {"message": "boom"}) if call["headers"]["x-ps-target-tenant"] == "t1" else Resp(200, {"success": True}))
    r = c.post("/api/prompt/bulk", json={**body, "confirm": "REMOVE"})
    events = [json.loads(l[6:]) for l in r.get_data(as_text=True).splitlines() if l.startswith("data: ")]
    final = {e["tenant"]: e["state"] for e in events if e.get("state") not in (None, "running")}
    assert final == {"t1": "failed", "t2": "removed"} and events[-1]["__done__"] and events[-1]["counts"] == {"failed": 1, "removed": 1}
    assert {e["action"] for e in AuditLog().recent()} >= {"bulk.user.delete"}
