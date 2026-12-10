"""Executive churn report: the data layer must agree with the Platform Churn page (svc.summary) for the same filters."""
import hashlib
import json

import pytest

from s1am.churn import report as rp
from s1am.churn import service as svc

CFG = svc.load_indicators()
H_NINJA1, H_NINJA2 = "usea1-ninjaone2.sentinelone.net", "euce1-ninjaone.sentinelone.net"
H_OURS, H_NUMBERED = "usea1-nabl2.sentinelone.net", "euce1-109.sentinelone.net"
_id = iter(range(1, 10_000))


def ev(console, ind, when, dev, acct, name, host=""):
    kind = {"move_commanded": "migration", "move_completed": "migration", "uninstalled": "uninstall"}[ind]
    return {"console": console, "id": str(next(_id)), "activity_type": 99, "indicator": ind, "kind": kind, "created_at": when + " 10:00:00",
            "account_id": acct, "account_name": name, "site_id": "S1", "site_name": "Secret Site", "group_id": "", "group_name": "",
            "agent_id": dev, "device_key": dev, "device_uuid": "uuid-" + dev, "computer_name": "PC-" + dev, "os_type": "windows", "machine_type": "laptop",
            "username": "alice", "destination_url": f"https://{host}" if host else "", "destination_host": host, "primary_description": "", "fetched_at": when}


@pytest.fixture
def db(tmp_path):
    """Current window 2026-04..06 (hand-worked below), previous window 2026-01..03, history starting 2025-11."""
    s = svc.Store(tmp_path / "churn.db")
    s.add_events([
        # April: dev1 commanded and moved to NinjaOne (one device), dev2 uninstalled, dev3 moved inside N-able
        ev("USEA1", "move_commanded", "2026-04-02", "dev1", "A1", "Acme Corp", H_NINJA1),
        ev("USEA1", "move_completed", "2026-04-03", "dev1", "A1", "Acme Corp", H_NINJA1),
        ev("USEA1", "uninstalled", "2026-04-10", "dev2", "A1", "Acme Corp"),
        ev("EUCE1", "move_completed", "2026-04-12", "dev3", "Z9", "Zeta Ltd", H_OURS),
        # May: dev4 to a numbered console, dev5 to NinjaOne
        ev("USEA1", "move_completed", "2026-05-05", "dev4", "B2", "Beta GmbH", H_NUMBERED),
        ev("USEA1", "move_completed", "2026-05-06", "dev5", "B2", "Beta GmbH", H_NINJA2),
        # June: dev1 again (uninstalled: counts again in June, once in the range), dev6
        ev("USEA1", "uninstalled", "2026-06-07", "dev1", "A1", "Acme Corp"),
        ev("USEA1", "uninstalled", "2026-06-08", "dev6", "B2", "Beta GmbH"),
        # previous window
        ev("USEA1", "uninstalled", "2026-02-09", "dev7", "A1", "Acme Corp"),
        ev("USEA1", "move_completed", "2026-03-09", "dev8", "A1", "Acme Corp", H_NINJA1),
        ev("USEA1", "uninstalled", "2025-12-05", "dev9", "A1", "Acme Corp"),
    ])
    s.seen_destinations([H_NINJA1, H_NINJA2, H_OURS, H_NUMBERED], own_hosts=set(), rules=CFG["destinations"], cfg=CFG)
    s.save_accounts("USEA1", {"A1": {"name": "Acme Corp", "salesforce_id": "001SECRETSF"}, "B2": {"name": "Beta GmbH"}})
    s.log("USEA1", "2025-11-16T06:00:00Z", 0, 0)
    s.log("EUCE1", "2025-11-16T06:00:00Z", 0, 0)
    s.set_meta("last_sync", "2026-12-09 23:35:08 UTC")
    s.conn.close()
    return tmp_path / "churn.db"


def page(db, **kw):
    """What the Churn page shows for the same filters."""
    s = svc.Store(db)
    try:
        return svc.summary(s, kw.get("start", "2026-04"), kw.get("end", "2026-06"), kw.get("granularity", "month"), kw.get("consoles"), kw.get("indicators"), kw.get("destination"), CFG)
    finally:
        s.conn.close()


def test_the_report_totals_equal_the_page_totals(db):
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG)
    t = page(db)["totals"]
    k = d["kpis"]
    assert (k["devices"], k["uninstalled"], k["moved"], k["moved_outside"], k["accounts"]) == \
           (t["devices"], t["uninstalled_devices"], t["migrated_devices"], t["migrated_external"], t["accounts"]) == (6, 3, 4, 3, 3)
    assert k["moved_inside"] == 1
    assert [x["devices"] for x in d["trend"]] == [x["devices"] for x in page(db)["trend"]] == [3, 2, 2]   # 7 per period, 6 in the range
    assert d["last_sync"] == "2026-12-09 23:35:08 UTC"


def test_filters_give_the_same_numbers_as_the_page(db):
    for kw in ({"consoles": ["EUCE1"]}, {"destination": ["competitor"]}, {"indicators": ["uninstalled"]}, {"granularity": "quarter"}):
        want = page(db, **kw)["totals"]
        d = rp.build(db, "2026-04", "2026-06", cfg=CFG, **{k: v for k, v in kw.items() if k != "granularity"}, granularity=kw.get("granularity", "month"))
        assert d["kpis"]["devices"] == want["devices"] and d["kpis"]["moved_outside"] == want["migrated_external"], kw


def test_competitor_groups_collapse_tenants_by_slug(db):
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG)
    ninja = next(c for c in d["competitors"] if c["key"] == "ninjaone")
    assert (ninja["devices"], ninja["consoles"], ninja["share_of_outside"]) == (2, 2, 66.7)     # usea1-ninjaone2 + euce1-ninjaone
    assert d["top_competitor"]["label"] == ninja["label"]
    assert {c["kind"] for c in d["competitors"] if c["key"] == "n-able"} == {"internal"}
    assert "n-able" not in d["outside"] and "ninjaone" in d["outside"]
    assert "NinjaOne took 2 devices across 2 consoles" == d["sentences"]["competitor"]["title"]


def test_previous_period_comparison(db):
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG)
    assert d["previous_period"] == {"start": "2026-01", "end": "2026-03", "text": "Jan 2026 to Mar 2026", "compared": True, "note": None}
    assert d["previous_kpis"]["devices"] == 2 and d["change"]["devices"] == {"previous": 2, "delta": 4, "pct": 200.0}
    assert d["sentences"]["headline"]["changes"]["devices"] == "up 200% from 2"


def test_no_comparison_when_the_previous_period_is_not_in_the_history(db):
    d = rp.build(db, "2025-12", "2026-06", cfg=CFG)          # previous window = Mar..Nov 2025, before the history starts
    assert d["previous_kpis"] is None and d["change"]["devices"] is None and not d["previous_period"]["compared"]
    assert "starts in Nov 2025" in d["previous_period"]["note"]
    assert "changes" in d["sentences"]["headline"] and d["sentences"]["headline"]["changes"] == {}


def test_other_bucket_follows_the_pages_rule():
    groups = {k: {"label": k.upper(), "kind": "competitor"} for k in "abcdefghijkl"}
    trend = [{"by_vendor": {k: n for k, n in zip("abcdefghijkl", (12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1))}},
             {"by_vendor": {"l": 5, "a": 1}}]
    segs = rp.competitor_segments(trend, groups, 10)           # the page keeps 10, folds the rest into one segment
    # totals: a 13, b 11, c 10, d 9, e 8, f 7, g 6 = l 6 (tie: by name), h 5, i 4, then j 3 and k 2 are folded
    assert [s["key"] for s in segs] == ["a", "b", "c", "d", "e", "f", "g", "l", "h", "i", "_rest"]
    assert segs[-1]["label"] == "Other (2 more)" and segs[-1]["values"] == [3 + 2, 0] and segs[0]["values"] == [12, 1]
    # nothing is lost: the stacks add up to the per-period totals
    assert [sum(s["values"][i] for s in segs) for i in range(2)] == [sum(t["by_vendor"].values()) for t in trend]
    six = rp.competitor_segments(trend, groups, 6)
    assert six[-1]["label"] == "Other (6 more)"


def test_other_bucket_ties_break_by_name():
    groups = {"x": {"label": "Zed"}, "y": {"label": "Alpha"}}
    segs = rp.competitor_segments([{"by_vendor": {"x": 3, "y": 3}}], groups, 1)
    assert [s["label"] for s in segs] == ["Alpha", "Other (1 more)"]


def test_share_preset_has_no_ids_hosts_or_device_details(db):
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG, preset="share")
    blob = json.dumps(d)
    for secret in ('"A1"', '"Z9"', "001SECRETSF", "ninjaone2.sentinelone.net", "euce1-109", "PC-dev", "Secret Site", "uuid-", "alice", "account_id", "salesforce"):
        assert secret not in blob, secret
    assert {a["account"] for a in d["accounts"]} == {"Acme Corp", "Beta GmbH", "Zeta Ltd"}      # names stay
    full = json.dumps(rp.build(db, "2026-04", "2026-06", cfg=CFG, preset="full"))
    assert "ninjaone2.sentinelone.net" in full and '"account_id": "A1"' in full and '"console": "USEA1"' in full


def test_an_empty_period_is_a_clear_message(db):
    with pytest.raises(rp.ReportError) as e:
        rp.build(db, "2024-01", "2024-03", cfg=CFG)
    assert e.value.empty and "No churn events between Jan 2024 and Mar 2024" in str(e.value)
    with pytest.raises(rp.ReportError) as e:
        rp.build(db, "2026-04", "2026-06", consoles=["APNE1"], cfg=CFG)
    assert e.value.empty


def test_a_missing_database_is_reported_not_created(tmp_path):
    with pytest.raises(rp.ReportError, match="No churn database"):
        rp.build(tmp_path / "nope.db", "2026-04", "2026-06")
    assert not (tmp_path / "nope.db").exists()


def test_the_report_never_writes_to_the_database(db):
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    rp.build(db, "2026-04", "2026-06", cfg=CFG)
    rp.build(db, "2025-12", "2026-06", cfg=CFG, preset="full")
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before
    store = rp.ReadOnlyStore(db)
    with pytest.raises(Exception):
        store.conn.execute("DELETE FROM events")
    store.conn.close()


def test_range_helpers():
    assert rp.previous_window("2026-04", "2026-06") == ("2026-01", "2026-03")
    assert rp.previous_window("2026-01", "2026-12") == ("2025-01", "2025-12")
    assert rp.resolve_range(start="2026-01", end="2026-03") == ("2026-01", "2026-03")
    for bad in (dict(start="2026-1", end="2026-03"), dict(start="2026-05", end="2026-03"), dict(start="2026-01"), dict(months=0)):
        with pytest.raises(rp.ReportError):
            rp.resolve_range(**bad)
    assert rp.period_label("2026-03") == "Mar 2026" and rp.period_label("2026-Q1") == "2026-Q1"


def test_headline_sentences_are_built_from_the_numbers(db):
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG)
    s = d["sentences"]
    assert s["headline"]["title"] == "6 devices churned, 3 moved outside N-able" and "3 accounts affected" in s["headline"]["line"]
    assert s["split"]["title"] == "3 devices moved outside N-able, 1 stayed inside"
    assert s["split"]["line"].startswith("75% of the 4 devices that moved went outside N-able")
    assert s["indicators"]["title"] == "4 devices confirmed moved, 3 uninstalled"
    assert s["trend"]["title"] == "Churn peaked in Apr 2026 at 3 devices"
    assert s["accounts"]["title"] == "The top 3 accounts hold 100% of churned devices"


def test_the_partial_last_month_is_flagged_and_not_compared(db):
    s = svc.Store(db); s.set_meta("last_sync", "2026-06-09 05:00:00 UTC"); s.conn.close()    # sync is mid-June, the range ends in June
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG)
    assert d["partial_last_period"] and "line" not in d["sentences"]["trend"]
    s = svc.Store(db); s.set_meta("last_sync", "2026-06-30 23:00:00 UTC"); s.conn.close()
    assert not rp.build(db, "2026-04", "2026-06", cfg=CFG)["partial_last_period"]


def test_a_sentence_is_left_out_when_its_number_cannot_be_computed(db):
    d = rp.build(db, "2026-04", "2026-04", cfg=CFG, indicators=["uninstalled"])      # one period, no moves at all
    assert d["kpis"]["moved"] == 0 and d["sentences"]["split"] == {"title": "Internal moves versus moves outside N-able"}
    assert d["sentences"]["competitor"] == {"title": "Where devices moved outside N-able"}
    assert d["sentences"]["trend"] == {"title": "Devices churned per month"}


# ── Excel ────────────────────────────────────────────────────────────────────

def _wb(data):
    import io
    import openpyxl
    return openpyxl.load_workbook(io.BytesIO(rp.to_xlsx(data)))


def test_excel_has_the_six_sheets_and_the_same_numbers_as_the_page(db):
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG)
    wb = _wb(d)
    assert wb.sheetnames == ["Summary", "By period", "By competitor", "By destination console", "Accounts", "Notes"]
    t = page(db)["totals"]
    summ = {r[0]: r[1] for r in wb["Summary"].iter_rows(min_row=4, max_row=9, values_only=True)}
    assert summ == {"Devices churned": t["devices"], "Uninstalled": t["uninstalled_devices"], "Moved to another console": t["migrated_devices"],
                    "Moved outside N-able": t["migrated_external"], "Moved inside N-able": 1, "Accounts affected": t["accounts"]}
    rows = list(wb["By period"].iter_rows(min_row=4, values_only=True))
    assert [r[1] for r in rows[:3]] == [x["devices"] for x in page(db)["trend"]] and rows[3][0] == "Whole period (each device once)" and rows[3][1] == 6
    comp = {r[0]: r for r in wb["By competitor"].iter_rows(min_row=4, values_only=True)}
    assert comp["Whole period (each device once)"][1:3] and wb["By competitor"].cell(row=3, column=2).value


def test_excel_stores_no_formulas_and_keeps_ids_as_text(db):
    wb = _wb(rp.build(db, "2026-04", "2026-06", cfg=CFG, preset="full"))
    for ws in wb:
        for row in ws.iter_rows():
            for c in row:
                assert not (isinstance(c.value, str) and c.value.startswith("=")), (ws.title, c.coordinate)
    ids = [r[0] for r in wb["Accounts"].iter_rows(min_row=4, min_col=4, max_col=4, values_only=True)]
    assert set(ids) == {"A1", "B2", "Z9"} and all(isinstance(i, str) for i in ids)
    assert "usea1-ninjaone2.sentinelone.net" in [r[0] for r in wb["By destination console"].iter_rows(min_row=4, values_only=True)]


def test_excel_share_preset_leaves_out_ids_and_hosts(db):
    wb = _wb(rp.build(db, "2026-04", "2026-06", cfg=CFG, preset="share"))
    text = " ".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None)
    for secret in ("Account ID", "Salesforce", "001SECRETSF", "ninjaone2.sentinelone.net", "euce1-109", "PC-dev", "Secret Site"):
        assert secret not in text, secret
    assert "Acme Corp" in text and "NinjaOne" in text and "Data as of" in text and "2026-12-09 23:35:08 UTC" in text
    header = [c.value for c in wb["Accounts"][3]]
    assert header[:2] == ["Rank", "Account"] and "Console" not in header


# ── PowerPoint ───────────────────────────────────────────────────────────────

def _deck(data):
    pytest.importorskip("pptx")
    import io
    from pptx import Presentation
    from s1am.churn import report_pptx
    return Presentation(io.BytesIO(report_pptx.to_pptx(data)))


def _slide_text(slide):
    out = []
    for sh in slide.shapes:
        if sh.has_text_frame:
            out.append(sh.text_frame.text)
        if getattr(sh, "has_table", False) and sh.has_table:
            out += [c.text for row in sh.table.rows for c in row.cells]
    return " | ".join(out)


def test_the_deck_has_eight_slides_in_order_with_native_charts(db):
    deck = _deck(rp.build(db, "2026-04", "2026-06", cfg=CFG))
    slides = list(deck.slides)
    assert len(slides) == 8
    assert "Platform churn report" in _slide_text(slides[0]) and "Data as of 2026-12-09 23:35:08 UTC" in _slide_text(slides[0])
    assert "6 devices churned, 3 moved outside N-able" in _slide_text(slides[1])
    kinds = [[str(sh.chart.chart_type).split(".")[-1].split(" ")[0] for sh in s.shapes if sh.has_chart] for s in slides]
    assert kinds == [[], [], ["COLUMN_STACKED"], ["BAR_CLUSTERED"], ["BAR_STACKED_100"], ["COLUMN_CLUSTERED"], [], []]
    assert "NinjaOne took 2 devices across 2 consoles" in _slide_text(slides[3])
    assert "Definitions" in _slide_text(slides[7]) and "A device counts once per period" in _slide_text(slides[7])


def test_deck_charts_carry_the_report_numbers(db):
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG)
    slides = list(_deck(d).slides)
    trend = next(sh.chart for sh in slides[2].shapes if sh.has_chart)
    got = {s.name: list(s.values) for s in trend.plots[0].series if s.name != "Total"}
    assert got == {seg["label"]: seg["values"] for seg in d["segments"]}
    bar = next(sh.chart for sh in slides[3].shapes if sh.has_chart)
    assert list(bar.plots[0].categories) == [c["label"] for c in d["competitors"] if c["kind"] != "internal"]
    assert list(bar.plots[0].series[0].values) == [c["devices"] for c in d["competitors"] if c["kind"] != "internal"]
    ind = next(sh.chart for sh in slides[5].shapes if sh.has_chart)
    assert {s.name: list(s.values) for s in ind.plots[0].series}["Agent uninstalled"] == [t["by_indicator"]["uninstalled"] for t in d["trend"]]


def test_share_deck_has_no_ids_hosts_or_console_details(db):
    text = " ".join(_slide_text(s) for s in _deck(rp.build(db, "2026-04", "2026-06", cfg=CFG, preset="share")).slides)
    for secret in ("A1", "Z9", "B2", "001SECRETSF", "ninjaone2", "euce1-109", "PC-dev", "Secret Site", "alice"):
        assert secret not in text.replace("USEA1", "").replace("EUCE1", ""), secret
    assert "Acme Corp" in text and "Console" not in _slide_text(list(_deck(rp.build(db, "2026-04", "2026-06", cfg=CFG, preset="share")).slides)[6])
    full = _slide_text(list(_deck(rp.build(db, "2026-04", "2026-06", cfg=CFG, preset="full")).slides)[6])
    assert "Console" in full and "USEA1" in full


def test_generate_builds_both_files_and_a_missing_pptx_does_not_stop_the_xlsx(db, monkeypatch):
    d = rp.build(db, "2026-04", "2026-06", cfg=CFG)
    files, errors = rp.generate(d, ("pptx", "xlsx"))
    assert set(files) == {"pptx", "xlsx"} and not errors
    assert files["xlsx"][0] == "s1-churn-report-2026-04-2026-06-share.xlsx"
    import sys
    import s1am.churn
    monkeypatch.setitem(sys.modules, "s1am.churn.report_pptx", None)       # as if python-pptx were not installed
    monkeypatch.delattr(s1am.churn, "report_pptx", raising=False)
    files, errors = rp.generate(d, ("pptx", "xlsx"))
    assert set(files) == {"xlsx"} and errors == {"pptx": rp.PPTX_MISSING} and "pip install python-pptx" in errors["pptx"]
    files, errors = rp.generate(d, ("doc",))
    assert not files and "Unknown format" in errors["doc"]


# ── CLI and web route ────────────────────────────────────────────────────────

def test_cli_writes_both_files_and_reports_them(db, tmp_path, capsys):
    from s1am import cli
    args = cli.build_parser().parse_args(["churn-report", "--from", "2026-04", "--to", "2026-06", "--out", str(tmp_path / "out"), "--db", str(db)])
    args.func(args)
    out = json.loads(capsys.readouterr().out)
    assert sorted(p.rsplit(".", 1)[1] for p in out["files"]) == ["pptx", "xlsx"] and out["preset"] == "share" and out["errors"] == {}
    assert all((tmp_path / "out").joinpath(p.rsplit("/", 1)[1]).stat().st_size > 5000 for p in out["files"])


def test_cli_xlsx_only_and_clear_errors(db, tmp_path, capsys):
    from s1am import cli
    p = cli.build_parser()
    a = p.parse_args(["churn-report", "--from", "2026-04", "--to", "2026-06", "--format", "xlsx", "--preset", "full", "--out", str(tmp_path), "--db", str(db)])
    a.func(a)
    assert [x.endswith("full.xlsx") for x in json.loads(capsys.readouterr().out)["files"]] == [True]
    for argv, msg in ((["--from", "2024-01", "--to", "2024-02"], "No churn events between Jan 2024 and Feb 2024"),
                      (["--from", "2026-04"], "both a start and an end"), (["--format", "doc"], "Unknown format"),
                      (["--months", "0"], "between 1 and 120")):
        a = p.parse_args(["churn-report", *argv, "--out", str(tmp_path), "--db", str(db)])
        with pytest.raises(ValueError, match=msg):
            a.func(a)


def _client(monkeypatch, db):
    import s1am.components.app as a
    monkeypatch.setattr(a, "_churn_store", svc.Store(db))
    monkeypatch.setattr(a, "_churn_consoles", lambda: ["USEA1", "EUCE1"])
    return a.app.test_client()


def test_route_downloads_a_zip_of_both_files_with_the_pages_filters(db, monkeypatch):
    import io
    import zipfile
    c = _client(monkeypatch, db)
    r = c.get("/api/churn/report?start=2026-04&end=2026-06&granularity=month&preset=share&format=pptx,xlsx")
    assert r.status_code == 200 and r.mimetype == "application/zip" and "s1-churn-report-2026-04-2026-06-share.zip" in r.headers["Content-Disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert sorted(z.namelist()) == ["s1-churn-report-2026-04-2026-06-share.pptx", "s1-churn-report-2026-04-2026-06-share.xlsx"]
    one = c.get("/api/churn/report?start=2026-04&end=2026-06&format=xlsx&consoles=EUCE1&preset=full")
    assert one.status_code == 200 and one.mimetype.endswith("spreadsheetml.sheet") and one.headers["X-Report-Warnings"] == ""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(one.data))
    assert wb["Summary"]["B4"].value == 1            # one device on EUCE1, the same as the page for that console


def test_route_errors_are_clear_json(db, monkeypatch):
    c = _client(monkeypatch, db)
    empty = c.get("/api/churn/report?start=2024-01&end=2024-02")
    assert empty.status_code == 404 and empty.get_json()["empty"] and "No churn events" in empty.get_json()["error"]
    assert c.get("/api/churn/report?start=2026-04&end=2026-06&format=doc").status_code == 400
    assert c.get("/api/churn/report?start=2026-04&end=2026-06&preset=secret").status_code == 400
    assert c.get("/api/churn/report?start=2026-9&end=2026-06").status_code == 400


def test_route_returns_the_excel_when_pptx_is_missing(db, monkeypatch):
    import sys
    import s1am.churn
    c = _client(monkeypatch, db)
    monkeypatch.setitem(sys.modules, "s1am.churn.report_pptx", None)
    monkeypatch.delattr(s1am.churn, "report_pptx", raising=False)
    r = c.get("/api/churn/report?start=2026-04&end=2026-06&format=pptx,xlsx")
    assert r.status_code == 200 and r.mimetype.endswith("spreadsheetml.sheet")
    assert "pip%20install%20python-pptx" in r.headers["X-Report-Warnings"]
    assert c.get("/api/churn/report?start=2026-04&end=2026-06&format=pptx").status_code == 500
