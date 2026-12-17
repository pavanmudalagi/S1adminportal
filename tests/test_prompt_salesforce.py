"""Usage › Prompt Security: Salesforce tenant details and the billable Prompt quantity (read-only SOQL, stubbed here)."""
import pytest

from s1am.metering import service as m
from s1am.salesforce import client as sf
from s1am.salesforce import prompt_queries as pq


def tenant(name, tid, status="Trial", account="Acme Partner", cust="0391032"):
    return {"Id": tid, "Name": name, "TenantStatus__c": status, "Account__c": "001X", "Account__r.Name": account,
            "Account__r.Customer_ID__c": cust, "Product__r.Name": "EDR - Complete", "CurrentTermEndDate__c": "2027-03-31",
            "BP_Contract_Status__c": "ACTIVE", "AccountOwner__r.Name": "Owner One"}


def detail(tid, service, current=0, billable=False, **kw):
    return {"Tenant__c": tid, "ProductServiceName__c": service, "Billable__c": billable, "CurrentQty__c": current,
            "CurrentMonthMaxQty__c": kw.get("month_max"), "PriorMonthMaxQty__c": None, "PurchasedQty__c": kw.get("purchased", 0.0),
            "OverageQty__c": 0.0, "TrialQty__c": kw.get("trial", 0.0), "ServiceStartDate__c": "2026-11-01",
            "ServiceEndDate__c": None, "Last_Login__c": None, "CreatedDate": kw.get("created", "2026-12-02T10:00:00.000+0000")}


def test_build_matches_and_quantities():
    pairs = [("USEA1", "111"), ("EUCE2", "222"), ("Staging", "333"), ("USEA2", "444")]
    tenants = [tenant("1000_USEA1_111", "T1", "Contract"),
               tenant("1000_USEA5_222", "T2"),      # other console code: matched by the account id
               tenant("1000_USEA2_444", "T4")]      # no Prompt lines
    details = [detail("T1", "Prompt Security", 42.0, billable=True, month_max=50.0, purchased=40.0),
               detail("T1", "Prompt for Employees", 30.0), detail("T1", "Prompt for AI Code Assistants", 12.0),
               detail("T2", "Prompt Security", 0.0, billable=True), detail("T1", "Singularity Complete", 999.0)]
    out = pq.build(pairs, tenants, details)
    a = out[("USEA1", "111")]
    assert a["matched"] and a["matched_by"] == "name" and a["status"] == "Contract" and a["account"] == "Acme Partner"
    assert a["billable_qty"] == 42 and isinstance(a["billable_qty"], int)
    assert set(a["prompt"]) == {"billable", "employees", "developers"}
    assert a["prompt"]["billable"] == {"service": "Prompt Security", "billable": True, "current": 42, "month_max": 50,
                                       "prior_month_max": None, "purchased": 40, "overage": 0, "trial": 0,
                                       "start": "2026-11-01", "end": None, "last_login": None, "created": "2026-12-02"}
    assert out[("EUCE2", "222")]["matched_by"] == "account id" and out[("EUCE2", "222")]["billable_qty"] == 0
    assert out[("Staging", "333")] == {"matched": False, "tenant_name": "1000_Staging_333"}
    assert out[("USEA2", "444")]["prompt"] == {} and out[("USEA2", "444")]["billable_qty"] is None


def test_lookup_batches_and_searches_only_the_misses(monkeypatch):
    calls = []

    def query_in(template, values, size=200, use_cache=True):
        calls.append(("in", template.split(" FROM ")[1].split()[0], sorted(values)))
        if "FROM Tenant__c" in template:
            return [tenant("1000_USEA1_111", "T1")]
        return [detail("T1", "Prompt Security", 5.0, billable=True)]

    def run_soql(q, use_cache=True):
        calls.append(("like", q))
        return []

    monkeypatch.setattr(sf, "query_in", query_in)
    monkeypatch.setattr(sf, "run_soql", run_soql)
    out = pq.lookup([("USEA1", "111"), ("Staging", "333"), ("Staging", "x'; DROP")])
    assert calls[0] == ("in", "Tenant__c", ["1000_Staging_333", "1000_Staging_x'; DROP", "1000_USEA1_111"])
    likes = [c for c in calls if c[0] == "like"]
    assert len(likes) == 1 and "\\_333'" in likes[0][1] and "DROP" not in likes[0][1]   # non-numeric ids never reach a LIKE
    assert calls[-1][:2] == ("in", "TenantDetail__c") and calls[-1][2] == ["T1"]
    assert out[("USEA1", "111")]["billable_qty"] == 5 and not out[("Staging", "333")]["matched"]


def test_store_and_summary_join(tmp_path):
    store = m.Store(tmp_path / "usage.db")
    store.replace_days("USEA1", "ai_security_employees_usage", ["2026-12-01"],
                       [{"date": "2026-12-01", "account_id": "111", "site_id": "", "value": 8, "state": "archived"}])
    products = [p for p in m.load_products()["products"] if m.is_prompt_product(p)]
    targets = m.prompt_accounts(store, "2026-12", products)
    assert targets == [("USEA1", "111")]
    seen = []

    def fake_lookup(pairs):
        seen.append(pairs)
        return pq.build(pairs, [tenant("1000_USEA1_111", "T1")], [detail("T1", "Prompt Security", 7.0, billable=True)])

    r = m.refresh_prompt_salesforce(store, targets, lookup=fake_lookup)
    assert r == {"accounts": 1, "matched": 1, "with_prompt": 1, "billable_qty": 7}
    s = m.prompt_summary(store, "2026-12", products, hide_zero=False)
    a = s["accounts"][0]
    assert a["sf"]["billable_qty"] == 7 and a["sf"]["checked_at"] and s["salesforce_checked"]
    assert m.refresh_prompt_salesforce(store, [], lookup=fake_lookup)["accounts"] == 0 and len(seen) == 1


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("S1AM_USAGE_DB_PATH", str(tmp_path / "usage.db"))
    import s1am.components.app as a
    from s1am.eap import service as eap_service
    a._usage_store = None
    monkeypatch.setattr(a, "_usage_consoles", lambda: ["USEA1"])
    monkeypatch.setattr(eap_service, "profiles", lambda: {})
    monkeypatch.setattr(m, "refresh_prompt_tenants", lambda store, targets, *a_, **k: {"checked": 0, "skipped": len(targets), "errors": 0})
    monkeypatch.setattr(eap_service, "profiles", lambda: {"USEA1": "https://usea1", "EUCE2": "https://euce2"})
    svc, store, _ = a._usage()
    store.replace_days("USEA1", "ai_security_employees_usage", ["2026-12-01"],
                       [{"date": "2026-12-01", "account_id": "111", "site_id": "", "value": 8, "state": "archived"}])
    yield a.app.test_client(), a
    a._usage_store = None


def test_route_reads_salesforce_when_signed_in(api, monkeypatch):
    client, a = api
    monkeypatch.setattr(sf, "is_connected", lambda: True)
    # Salesforce lists one account with usage, one new account with none yet, and one on a console s1am does not know
    monkeypatch.setattr(pq, "service_accounts", lambda: [("USEA1", "111"), ("EUCE2", "222"), ("APNE9", "999")])
    seen = []

    def lookup(pairs):
        seen.append(sorted(pairs))
        return pq.build(pairs, [tenant("1000_USEA1_111", "T1"), tenant("1000_EUCE2_222", "T2", account="New Partner")],
                        [detail("T1", "Prompt Security", 3.0, billable=True), detail("T2", "Prompt Security", None, billable=True)])

    monkeypatch.setattr(pq, "lookup", lookup)
    r = client.post("/api/usage/prompt/refresh", json={"month": "2026-12"}).json
    assert seen == [[("EUCE2", "222"), ("USEA1", "111")]] and r["accounts"] == 2 and r["skipped"] == 2
    assert r["salesforce"] == {"accounts": 2, "matched": 2, "with_prompt": 2, "billable_qty": 3, "salesforce_only": 1}
    d = client.get("/api/usage/prompt?month=2026-12").json
    by = {x["account_id"]: x for x in d["accounts"]}
    assert by["111"]["sf"]["billable_qty"] == 3 and by["111"]["state"] != "no_usage"
    # an account with only a Salesforce Prompt line, and no Prompt tenant on its console, does not have Prompt enabled: not listed
    assert "222" not in by and d["salesforce_only"] == 0
    assert "222" not in {x["account_id"] for x in client.get("/api/usage/prompt?month=2026-12&zero=1").json["accounts"]}
    # once its console has a Prompt tenant it is listed (zero-usage accounts shown), and only then
    _, store, _ = a._usage()
    real = store.prompt_tenants
    monkeypatch.setattr(store, "prompt_tenants", lambda c=None: {**real(c), ("EUCE2", "222"): {"tenant": "T2", "users": [{"name": "Ann", "email": "ann@x.com"}], "account_name": "New Partner", "error": ""}})
    assert "222" not in {x["account_id"] for x in client.get("/api/usage/prompt?month=2026-12").json["accounts"]}
    monkeypatch.setattr(store, "prompt_tenants", lambda c=None: {**real(c), ("EUCE2", "222"): {"tenant": "T2", "users": [], "account_name": "New Partner", "error": ""}})
    assert "222" not in {x["account_id"] for x in client.get("/api/usage/prompt?month=2026-12&zero=1").json["accounts"]}     # a tenant but no admin: not enabled
    monkeypatch.setattr(store, "prompt_tenants", lambda c=None: {**real(c), ("EUCE2", "222"): {"tenant": "T2", "users": [{"name": "Ann", "email": "ann@x.com"}], "account_name": "New Partner", "error": ""}})
    d = client.get("/api/usage/prompt?month=2026-12&zero=1").json
    by = {x["account_id"]: x for x in d["accounts"]}
    assert by["222"]["state"] == "no_usage" and by["222"]["products"] == {} and by["222"]["account"] == "New Partner" and d["salesforce_only"] == 1
    # a month that ended before the Salesforce line was created does not list it
    assert "222" not in {x["account_id"] for x in client.get("/api/usage/prompt?month=2026-11&zero=1").json["accounts"]}
    # filtering on one console keeps the other console's Salesforce accounts out
    assert {x["account_id"] for x in client.get("/api/usage/prompt?month=2026-12&consoles=USEA1").json["accounts"]} == {"111"}


def test_route_reports_salesforce_failure_without_breaking(api, monkeypatch):
    client, a = api
    monkeypatch.setattr(sf, "is_connected", lambda: True)
    monkeypatch.setattr(pq, "service_accounts", lambda: [])

    def boom(pairs):
        raise RuntimeError("INVALID_SESSION_ID: Session expired or invalid")

    monkeypatch.setattr(pq, "lookup", boom)
    r = client.post("/api/usage/prompt/refresh", json={"month": "2026-12"})
    assert r.status_code == 200 and r.json["skipped"] == 1
    assert r.json["salesforce"]["error"].startswith("Salesforce: INVALID_SESSION_ID") and r.json["salesforce"]["signin"] is True
    assert client.get("/api/usage/prompt?month=2026-12").json["accounts"][0]["sf"] is None


def test_service_accounts_parses_tenant_names(monkeypatch):
    monkeypatch.setattr(sf, "run_soql", lambda q, use_cache=True: [
        {"Tenant__r.Name": "1000_USEA5_2625603264297700419"}, {"Tenant__r.Name": "1000_EUCE2_2625618971479437818"},
        {"Tenant__r.Name": "1000_USEA5_2625603264297700419"}, {"Tenant__r.Name": "weird-name"}, {"Tenant__r.Name": None}])
    assert pq.service_accounts() == [("EUCE2", "2625618971479437818"), ("USEA5", "2625603264297700419")]
