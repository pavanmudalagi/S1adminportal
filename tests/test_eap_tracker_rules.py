"""Tracker data rules: possible duplicates, Enabled fields from console checks, internal rows, history only on change."""
from s1am.eap import service
from s1am.eap.store import Store


def _row(st, rid, **kw):
    st.upsert_form_row({"id": rid, "company": kw.pop("company", f"Co {rid}"), "wants_prompt": 1,
                        "products": ["Prompt Security"], "details": {}, "contact_email": kw.pop("contact_email", None)})
    if kw:
        st.update(rid, kw)


def _fake_check(monkeypatch, enabled):
    """check_all without a console: every row reads as Prompt enabled (or not) on USEA5."""
    monkeypatch.setattr(service, "profiles", lambda: {"USEA5": "https://usea5.sentinelone.net"})
    monkeypatch.setattr(service, "host_codes", lambda: {})
    monkeypatch.setattr(service.s1check, "check_request", lambda r, cf, hc, all_codes=None: {
        "s1_console": "USEA5", "s1_account_name": "Hudson", "s1_account_id": "9", "s1_prompt_enabled": int(enabled),
        "s1_prompt_tenant": "hudson", "s1_checked_at": "2026-12-07 10:00:00", "s1_error": None})


def test_two_form_rows_sharing_email_and_salesforce_account_are_flagged_not_merged(tmp_path):
    st = Store(tmp_path / "eap.db")
    _row(st, 15, company="Hudson Automotive Group", contact_email="dcopas@hudsonauto.com", sf_account_id="001X")
    _row(st, 85, company="Hudson Automotive Group", contact_email="DCopas@hudsonauto.com ", sf_account_id="001X")
    _row(st, 3, contact_email="other@x.com", sf_account_id="001Y")
    groups = service.possible_duplicates(st)
    assert {(g["on"], tuple(g["ids"])) for g in groups} == {("contact email", (15, 85)), ("Salesforce account", (15, 85))}
    assert service.pending_duplicates(st) == []                    # the old manual-vs-form rule never saw these
    assert {r["id"] for r in st.list()} == {3, 15, 85}             # nothing merged
    service.dismiss_possible_duplicate(st, groups[0]["signature"], who="t")
    assert len(service.possible_duplicates(st)) == 1
    _row(st, 90, contact_email="dcopas@hudsonauto.com")             # a new row joins: the dismissed group is back
    assert any(g["ids"] == [15, 85, 90] for g in service.possible_duplicates(st))


def test_enabled_fields_fill_from_the_first_check_that_saw_prompt(tmp_path, monkeypatch):
    st = Store(tmp_path / "eap.db")
    _row(st, 1, status="provisioned")
    _row(st, 2, status="provisioned")
    st.update(2, {"date_enabled": "2026-10-01"}, source="user")    # hand-kept: stays
    st.add_history(1, "s1-check", "No Prompt on USEA5 account Hudson")
    with st._conn() as c:                                          # an older "enabled" check than today's
        c.execute("INSERT INTO history (request_id, ts, kind, message) VALUES (1, '2026-11-12 12:16:27', 's1-check', 'Prompt is enabled on USEA5 account Hudson (tenant hudson)')")
    _fake_check(monkeypatch, True)
    service.check_all(st, client_for=None)
    one, two = st.get(1), st.get(2)
    assert one["enabled_yn"] == "Y" and one["date_enabled"] == "2026-11-12"
    assert two["enabled_yn"] == "Y" and two["date_enabled"] == "2026-10-01"
    st.update(1, {"enabled_yn": ""}, source="user")                # cleared by hand: never refilled
    service.check_all(st, client_for=None)
    assert st.get(1)["enabled_yn"] == ""


def test_not_enabled_on_console_fills_nothing(tmp_path, monkeypatch):
    st = Store(tmp_path / "eap.db")
    _row(st, 1)
    _fake_check(monkeypatch, False)
    service.check_all(st, client_for=None)
    assert not st.get(1).get("enabled_yn") and not st.get(1).get("date_enabled")


def test_repeated_checks_add_history_only_when_the_result_changes(tmp_path, monkeypatch):
    st = Store(tmp_path / "eap.db")
    _row(st, 1)
    _fake_check(monkeypatch, True)
    for _ in range(3):
        service.check_all(st, client_for=None)
    checks = [h for h in st.history(1) if h["kind"] == "s1-check"]
    assert len(checks) == 1
    _fake_check(monkeypatch, False)
    service.check_all(st, client_for=None)
    _fake_check(monkeypatch, True)
    service.check_all(st, client_for=None)
    assert [h["message"].split(" ")[0] for h in st.history(1) if h["kind"] == "s1-check"] == ["Prompt", "No", "Prompt"]
    # an additional tenant's line does not count as "the last check" of the request itself
    assert st.add_history(1, "s1-check", "1000_X_1: provisioned", only_if_changed=True, subject=lambda m: m.startswith("1000_X_1: "))
    assert not st.add_history(1, "s1-check", "Prompt is enabled on USEA5 account Hudson (tenant hudson)",
                              only_if_changed=True, subject=service._is_primary_check)


def test_internal_rows_are_left_out_of_the_counts_unless_asked(tmp_path):
    st = Store(tmp_path / "eap.db")
    _row(st, 1, company="N-able test", sf_account_name="**Internal N-able employee**", s1_prompt_enabled=1, status="blocked")
    _row(st, 2, s1_prompt_enabled=1, status="provisioned")
    assert service.internal_guess(st.get(1)) and not service.internal_guess(st.get(2))
    s = service.summary(st.list())
    assert (s["requests"], s["enabled"], s["internal_rows"]) == (1, 1, 1)
    assert service.summary(st.list(), include_internal=True)["enabled"] == 2
    st.update(1, {"internal": 0}, source="user")                   # the user says it is a real customer
    assert service.summary(st.list())["enabled"] == 2
    st.update(2, {"internal": 1}, source="user")
    assert service.summary(st.list())["requests"] == 1
