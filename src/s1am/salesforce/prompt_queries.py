"""Salesforce tenant details and Prompt Security quantities for the accounts on the Usage › Prompt Security page.

Read-only, batched: one Tenant__c query by name for every account, a suffix query only for the ones not found, then one
TenantDetail__c query for the Prompt service lines. Nothing is queried per row.

Facts checked against the N-Able org on 2026-12-13:
* Every SentinelOne account has an EDR tenant named ``1000_<console code>_<S1 account id>`` (98 of the 113 accounts
  with Prompt usage in 2026-12; the 15 others are Staging test accounts with no tenant).
* There is no Prompt product or Prompt tenant: Prompt lives as TenantDetail__c rows on the account's EDR tenant, three
  service lines per tenant. Only "Prompt Security" is billable (Billable__c true, ServiceType "Billable", UOM User);
  "Prompt for Employees" and "Prompt for AI Code Assistants" are informational.
* Tenant__c.BillableCurrentQty__c is the EDR tenant's billable quantity (agents), not Prompt's.
"""
from . import client as sf

TENANT_FIELDS = ("Id, Name, TenantStatus__c, Account__c, Account__r.Name, Account__r.Customer_ID__c, Product__r.Name, "
                 "CurrentTermEndDate__c, BP_Contract_Status__c, AccountOwner__r.Name")
DETAIL_FIELDS = ("Tenant__c, ProductServiceName__c, Billable__c, CurrentQty__c, CurrentMonthMaxQty__c, PriorMonthMaxQty__c, "
                 "PurchasedQty__c, OverageQty__c, TrialQty__c, ServiceStartDate__c, ServiceEndDate__c, Last_Login__c, CreatedDate")
# ProductServiceName__c → key, in display order. "billable" is the one Salesforce bills.
PROMPT_SERVICES = {"Prompt Security": "billable", "Prompt for Employees": "employees", "Prompt for AI Code Assistants": "developers"}
QTY_FIELDS = {"current": "CurrentQty__c", "month_max": "CurrentMonthMaxQty__c", "prior_month_max": "PriorMonthMaxQty__c",
              "purchased": "PurchasedQty__c", "overage": "OverageQty__c", "trial": "TrialQty__c"}


def tenant_name(console, account_id):
    return f"1000_{console}_{account_id}"


def _account_id_of(name):
    parts = str(name or "").split("_")
    return parts[-1] if len(parts) >= 3 and parts[0] == "1000" else None


def _num(v):
    if v is None:
        return None
    f = float(v)
    return int(f) if f.is_integer() else f


def build(pairs, tenants, details):
    """{(console, account_id): record} from the query results. ``tenants`` are Tenant__c rows, ``details`` TenantDetail__c
    rows of the Prompt service lines. An exact name match wins over a suffix match (same account id, other console code)."""
    by_name = {t["Name"]: t for t in tenants}
    by_aid = {}
    for t in tenants:
        by_aid.setdefault(_account_id_of(t["Name"]), []).append(t)
    services = {}
    for d in details:
        key = PROMPT_SERVICES.get(d.get("ProductServiceName__c"))
        if key:
            services.setdefault(d["Tenant__c"], {})[key] = {
                "service": d["ProductServiceName__c"], "billable": bool(d.get("Billable__c")),
                **{k: _num(d.get(f)) for k, f in QTY_FIELDS.items()},
                "start": d.get("ServiceStartDate__c"), "end": d.get("ServiceEndDate__c"), "last_login": d.get("Last_Login__c"),
                "created": (d.get("CreatedDate") or "")[:10] or None,
            }
    out = {}
    for console, account_id in pairs:
        t = by_name.get(tenant_name(console, account_id))
        how = "name"
        if t is None and len(by_aid.get(str(account_id), [])) == 1:
            t, how = by_aid[str(account_id)][0], "account id"
        if t is None:
            out[(console, account_id)] = {"matched": False, "tenant_name": tenant_name(console, account_id)}
            continue
        prompt = services.get(t["Id"], {})
        out[(console, account_id)] = {
            "matched": True, "matched_by": how,
            "tenant_id": t["Id"], "tenant_name": t["Name"], "status": t.get("TenantStatus__c"),
            "account_id": t.get("Account__c"), "account": t.get("Account__r.Name"), "customer_id": t.get("Account__r.Customer_ID__c"),
            "product": t.get("Product__r.Name"), "term_end": t.get("CurrentTermEndDate__c"),
            "contract_status": t.get("BP_Contract_Status__c"), "owner": t.get("AccountOwner__r.Name"),
            "prompt": prompt,
            # The billable figure: Salesforce's current quantity on the billable Prompt Security line (None = no line).
            "billable_qty": prompt["billable"]["current"] if "billable" in prompt else None,
        }
    return out


def service_accounts():
    """(console code, S1 account id) of every tenant with a Prompt Security line — Salesforce's own list of Prompt
    accounts (59 on 2026-12-13, the "Prompt Security Tenant Tracker" report), most of them with no Prompt usage yet."""
    rows = sf.run_soql("SELECT Tenant__r.Name FROM TenantDetail__c WHERE ProductServiceName__c = 'Prompt Security' "
                       "AND IsDeleted = false", use_cache=False)
    out = set()
    for r in rows:
        parts = str(r.get("Tenant__r.Name") or "").split("_")
        if len(parts) >= 3 and parts[0] == "1000" and parts[-1].isdigit():
            out.add((parts[1], parts[-1]))
    return sorted(out)


def lookup(pairs):
    """Salesforce details for [(console, account_id)] — see ``build``. Raises if Salesforce cannot be reached."""
    pairs = [(c, str(a)) for c, a in pairs]
    names = [tenant_name(c, a) for c, a in pairs]
    tenants = sf.query_in(f"SELECT {TENANT_FIELDS} FROM Tenant__c WHERE Name IN ({{values}})", names, use_cache=False)
    found = {_account_id_of(t["Name"]) for t in tenants}
    missing = sorted({a for _, a in pairs if a not in found and a.isdigit()})   # ids are numeric: nothing to escape
    for part in sf.chunked(missing, 40):
        where = " OR ".join(f"Name LIKE '1000\\_%\\_{a}'" for a in part)
        tenants += sf.run_soql(f"SELECT {TENANT_FIELDS} FROM Tenant__c WHERE {where}", use_cache=False)
    ids = [t["Id"] for t in tenants]
    details = sf.query_in(f"SELECT {DETAIL_FIELDS} FROM TenantDetail__c WHERE Tenant__c IN ({{values}}) AND IsDeleted = false "
                          f"AND ProductServiceName__c IN ({sf.soql_in_list(PROMPT_SERVICES)})", ids, use_cache=False) if ids else []
    return build(pairs, tenants, details)
