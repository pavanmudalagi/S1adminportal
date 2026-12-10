"""Executive churn report: one data dict that the Excel file, the PowerPoint deck, the CLI and the web route all read.

Every number comes from churn.service.summary() (the function behind the Platform Churn page), so the report and the
page agree for the same period and filters. Nothing here talks to SentinelOne, writes to churn.db, or calls an AI
service: headline sentences are built from the computed numbers with fixed wording, and a sentence whose number
cannot be computed is left out.

Presets
  full   account names and IDs, Salesforce names, console names, destination consoles by host name
  share  account names only: no account IDs, Salesforce IDs, site or device details, destination host names
"""
import sqlite3
import threading
from datetime import date
from pathlib import Path
from urllib.parse import quote

from . import service as svc

PRESETS = ("full", "share")
FORMATS = ("pptx", "xlsx")
PAGE_TOP = 10        # competitor groups the page colours before folding the rest into "Other (N more)"
DECK_TOP = 6         # the deck shows fewer, so labels stay readable
DECK_ACCOUNTS = 10
SHEET_ACCOUNTS = 100
SENTINELONE_DIRECT = "SentinelOne direct (numbered console)"   # the page's own label for numbered consoles


class ReportError(Exception):
    """A problem the person generating the report can act on. `empty` marks a period with no data."""
    def __init__(self, message, empty=False):
        super().__init__(message)
        self.empty = empty


class ReadOnlyStore(svc.Store):
    """churn.db opened with SQLite mode=ro and query_only: the report cannot write to it, not even a group row."""

    def __init__(self, path=None):
        self.path = Path(path or svc.DEFAULT_DB)
        if not self.path.exists():
            raise ReportError(f"No churn database at {self.path}. Open the Churn page and sync first.")
        self._lock = threading.RLock()
        try:
            self.conn = sqlite3.connect(f"file:{quote(str(self.path))}?mode=ro", uri=True, check_same_thread=False, timeout=30)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA query_only=ON")
        except sqlite3.Error as exc:
            raise ReportError(f"Could not open the churn database read-only: {exc}") from exc

    def ensure_groups(self, cfg):   # the rollup calls this; it only upgrades old databases, which a report must not do
        return None


# ── periods ─────────────────────────────────────────────────────────────────

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def month_name(ym):
    return f"{_MONTHS[int(ym[5:7]) - 1]} {ym[:4]}"


def period_label(p):
    """'2026-03' → 'Mar 2026'; quarters and years stay as they are."""
    return month_name(p) if len(p) == 7 and p[4] == "-" and p[5:].isdigit() else p


def shift_month(ym, delta):
    y, m = int(ym[:4]), int(ym[5:7]) - 1 + delta
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def months_in(start, end):
    return (int(end[:4]) - int(start[:4])) * 12 + int(end[5:7]) - int(start[5:7]) + 1


def previous_window(start, end):
    """The equal-length window that ends the month before `start`."""
    n = months_in(start, end)
    return shift_month(start, -n), shift_month(start, -1)


def resolve_range(months=None, start=None, end=None, today=None):
    """(start, end) as YYYY-MM from --months or --from/--to, validated the same way the page does."""
    import re
    if start or end:
        if not (start and end):
            raise ReportError("Give both a start and an end month (YYYY-MM).")
        for v in (start, end):
            if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", v):
                raise ReportError(f"'{v}' is not a month; use YYYY-MM.")
        if start > end:
            raise ReportError("The start month must not be after the end month.")
        return start, end
    n = 12 if months is None else int(months)
    if not 1 <= n <= 120:
        raise ReportError("Months must be between 1 and 120.")
    return svc.default_range(n, today)


def default_db_path():
    """The churn database the app uses: S1AM_CHURN_DB_PATH, then [churn] db_path in the config, then the default."""
    import os
    from ..api.config import Config
    return os.environ.get("S1AM_CHURN_DB_PATH") or Config.section("churn").get("db_path") or svc.DEFAULT_DB


def csv_list(value):
    return [v.strip() for v in (value or "").split(",") if v.strip()]


# ── helpers on the rollup ───────────────────────────────────────────────────

def _group_name(groups, key):
    return (groups.get(key) or {}).get("label") or key


def competitor_segments(trend, groups, top=PAGE_TOP):
    """The page's stacked-chart rule: the `top` biggest groups over the range keep their own series (ties by name),
    the rest fold into 'Other (N more)'. Returns [{key, label, kind, values: [per period]}] in trend order."""
    total = {}
    for t in trend:
        for k, n in (t.get("by_vendor") or {}).items():
            total[k] = total.get(k, 0) + n
    ordered = sorted(total, key=lambda k: (-total[k], _group_name(groups, k).lower()))
    head, rest = ordered[:top], ordered[top:]
    segs = [{"key": k, "label": _group_name(groups, k), "kind": (groups.get(k) or {}).get("kind") or "other",
             "values": [(t.get("by_vendor") or {}).get(k, 0) for t in trend]} for k in head]
    if rest:
        segs.append({"key": "_rest", "label": f"Other ({len(rest)} more)", "kind": "other",
                     "values": [sum((t.get("by_vendor") or {}).get(k, 0) for k in rest) for t in trend]})
    return segs


def _is_month_end(day):
    """True when `day` (YYYY-MM-DD) is the last day of its month, so the month is complete in the data."""
    y, m, dd = int(day[:4]), int(day[5:7]), int(day[8:10])
    return dd == (date(y + m // 12, m % 12 + 1, 1) - date(y, m, 1)).days


def _pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else None


def _change(now, before):
    """{previous, delta, pct} or None when there is nothing to compare with."""
    if before is None:
        return None
    return {"previous": before, "delta": now - before, "pct": _pct(now - before, before) if before else None}


def _kpis(totals, competitors):
    internal = sum(c["devices"] for c in competitors if c["kind"] == "internal")
    return {"devices": totals["devices"], "uninstalled": totals["uninstalled_devices"], "moved": totals["migrated_devices"],
            "moved_outside": totals["migrated_external"], "moved_inside": internal, "accounts": totals["accounts"]}


def _coverage(store, consoles):
    """(month the held history starts, consoles that have events). The history starts where each console's first
    sync began reading (sync_log.since), the latest of those over the chosen consoles; a console that simply had no
    churn early on does not shorten it. Without a sync log the first stored event is used."""
    where, args = "", []
    if consoles:
        where = f" WHERE console IN ({','.join('?' * len(consoles))})"; args = list(consoles)
    ev = store._q("SELECT console, MIN(created_at) AS m FROM events" + where + " GROUP BY console", args)
    with_data = sorted(r["console"] for r in ev if r["m"])
    sync = {r["console"]: r["m"] for r in store._q("SELECT console, MIN(since) AS m FROM sync_log" + where + (" AND" if where else " WHERE") + " since != '' GROUP BY console", args) if r["m"]}
    firsts = [(sync.get(r["console"]) or r["m"])[:7] for r in ev if r["m"]]
    return (max(firsts) if firsts else None), with_data


# ── the report ──────────────────────────────────────────────────────────────

def build(store_path, start, end, granularity="month", consoles=None, destination=None, indicators=None, preset="share", cfg=None, today=None):
    """Everything a report shows, already limited to the preset. Raises ReportError (empty=True for no data)."""
    if preset not in PRESETS:
        raise ReportError(f"Preset must be one of: {', '.join(PRESETS)}.")
    if granularity not in svc.GRANULARITIES:
        raise ReportError("Granularity must be month, quarter or year.")
    cfg = cfg or svc.load_indicators()
    store = ReadOnlyStore(store_path)
    try:
        cur = svc.summary(store, start, end, granularity, consoles or None, indicators or None, destination or None, cfg)
        if not cur["totals"]["devices"]:
            raise ReportError(f"No churn events between {month_name(start)} and {month_name(end)} for the chosen filters. "
                              f"Widen the period or clear the console, destination or indicator filters.", empty=True)
        groups = store.groups()
        earliest, with_data = _coverage(store, consoles)
        kp = _kpis(cur["totals"], cur["competitors"])

        # previous equal-length window: only when it lies fully inside the synced history, otherwise it would understate it
        p_start, p_end = previous_window(start, end)
        prev, prev_note = None, None
        if earliest is None or p_start <= earliest:
            prev_note = (f"No comparison with the previous {months_in(start, end)} months ({month_name(p_start)} to {month_name(p_end)}): "
                         f"the churn history held by s1am starts in {month_name(earliest)}, so that period is incomplete." if earliest
                         else "No comparison with the previous period: there is no earlier data.")
        else:
            ps = svc.summary(store, p_start, p_end, granularity, consoles or None, indicators or None, destination or None, cfg)
            prev = _kpis(ps["totals"], ps["competitors"])
        change = {k: _change(kp[k], prev[k]) if prev else None for k in kp}

        labels = [period_label(p) for p in cur["periods"]]
        trend = cur["trend"]
        inds = cur["indicators"]
        outside = [c for c in cur["competitors"] if c["kind"] != "internal"]
        share = preset == "share"

        last_sync = store.get_meta("last_sync") or ""
        partial = bool(last_sync) and last_sync[:7] <= end and not _is_month_end(last_sync[:10])
        data = {
            "preset": preset,
            "title": "Platform churn report",
            "period": {"start": start, "end": end, "text": f"{month_name(start)} to {month_name(end)}", "months": months_in(start, end),
                       "granularity": granularity, "periods": cur["periods"], "labels": labels},
            "previous_period": {"start": p_start, "end": p_end, "text": f"{month_name(p_start)} to {month_name(p_end)}", "compared": prev is not None, "note": prev_note},
            "consoles": consoles or with_data,
            "all_consoles": not consoles,
            "filters": {"consoles": consoles or [], "destination": destination or [], "indicators": indicators or []},
            "last_sync": last_sync,
            "partial_last_period": partial,
            "generated": (today or date.today()).isoformat(),
            "history_starts": earliest or "",
            "indicator_totals": {k: cur["totals"]["by_indicator"].get(k, 0) for k in (i["key"] for i in inds)},
            "kpis": kp, "previous_kpis": prev, "change": change,
            "indicators": [{"key": i["key"], "label": i["label"], "short": i["short"], "kind": i["kind"]} for i in inds],
            "trend": [{"period": t["period"], "label": lab, "devices": t["devices"], "events": t["events"], "accounts": t["accounts"],
                       "by_indicator": {k: t["by_indicator"].get(k, 0) for k in (i["key"] for i in inds)},
                       "by_destination": dict(t["by_destination"])} for t, lab in zip(trend, labels)],
            "segments": competitor_segments(trend, groups, DECK_TOP),
            "segments_page": competitor_segments(trend, groups, PAGE_TOP),
            "competitors": [{"key": c["key"], "label": c["label"], "kind": c["kind"], "consoles": c["consoles"], "devices": c["devices"],
                             "accounts": c["accounts"], "share_of_outside": _pct(c["devices"], kp["moved_outside"]),
                             "per_period": [(t.get("by_vendor") or {}).get(c["key"], 0) for t in trend]} for c in cur["competitors"]],
            "outside": [c["key"] for c in outside],
        }
        data["top_competitor"] = next((c for c in data["competitors"] if c["kind"] != "internal"), None)
        if share:
            data["destinations"] = [{"label": c["label"], "kind": c["kind"], "consoles": c["consoles"], "devices": c["devices"], "accounts": c["accounts"]}
                                    for c in data["competitors"]]
        else:
            data["destinations"] = [{"host": d["host"], "label": d["label"], "competitor": d["vendor_label"], "kind": d["kind"],
                                     "devices": d["devices"], "accounts": d["accounts"], "last_event": d["last_event"]} for d in cur["destinations"]]
        accounts = []
        for a in cur["accounts"][:SHEET_ACCOUNTS]:
            row = {"account": a["account"], "devices": a["devices"], "by_indicator": {k: a["by_indicator"].get(k, 0) for k in (i["key"] for i in inds)},
                   "share_of_devices": _pct(a["devices"], kp["devices"]),
                   "destinations": [{"label": d["label"], "devices": d["devices"]} for d in a["destinations"]]}
            if not share:
                row.update({"console": a["console"], "account_id": a["account_id"], "sf_account": a["sf_account"], "events": a["events"],
                            "first_event": a["first_event"], "last_event": a["last_event"]})
            accounts.append(row)
        data["accounts"] = accounts
        data["top_accounts_share"] = _pct(sum(a["devices"] for a in cur["accounts"][:DECK_ACCOUNTS]), kp["devices"])
        data["sentences"] = sentences(data)
        return data
    finally:
        store.conn.close()


# ── sentences ───────────────────────────────────────────────────────────────

def _n(v):
    return f"{v:,}"


def _plural(n, one, many=None):
    return f"{_n(n)} {one if n == 1 else (many or one + 's')}"


def _direction(ch):
    """'up 12% from 4,100' / 'down 8% from 5,000' / 'unchanged'; None when there is no comparison."""
    if not ch:
        return None
    if ch["delta"] == 0:
        return f"unchanged from {_n(ch['previous'])}"
    word = "up" if ch["delta"] > 0 else "down"
    return f"{word} {abs(ch['pct']):g}% from {_n(ch['previous'])}" if ch["pct"] is not None else f"{word} from {_n(ch['previous'])}"


def sentences(d):
    """Slide titles and one-line findings. Missing numbers leave a neutral title and no claim."""
    k, p, ch = d["kpis"], d["period"], d["change"]
    out = {}
    head = f"{_plural(k['devices'], 'device')} churned, {_n(k['moved_outside'])} moved outside N-able"
    out["headline"] = {"title": head, "line": f"{p['text']}, {_plural(k['accounts'], 'account')} affected"}
    out["headline"]["changes"] = {key: _direction(ch.get(key)) for key in k if _direction(ch.get(key))}

    tr = [t for t in d["trend"] if t["devices"]]
    peak = max(tr, key=lambda t: t["devices"]) if tr else None
    title = f"Churn peaked in {peak['label']} at {_plural(peak['devices'], 'device')}" if peak and len(d["trend"]) > 1 else f"Devices churned per {p['granularity']}"
    out["trend"] = {"title": title}
    last, before = (d["trend"][-1], d["trend"][-2]) if len(d["trend"]) > 1 else (None, None)
    if last and before and before["devices"] and not d["partial_last_period"]:
        c = _change(last["devices"], before["devices"])
        out["trend"]["line"] = f"{last['label']}: {_plural(last['devices'], 'device')}, {_direction(c)} in {before['label']}"

    top = d["top_competitor"]
    if top and k["moved_outside"]:
        out["competitor"] = {"title": f"{top['label']} took {_plural(top['devices'], 'device')} across {_plural(top['consoles'], 'console')}",
                             "line": f"{top['share_of_outside']:g}% of the {_n(k['moved_outside'])} devices that moved outside N-able"}
    else:
        out["competitor"] = {"title": "Where devices moved outside N-able"}

    if k["moved"]:
        out["split"] = {"title": f"{_plural(k['moved_outside'], 'device')} moved outside N-able, {_n(k['moved_inside'])} stayed inside",
                        "line": f"{_pct(k['moved_outside'], k['moved']):g}% of the {_n(k['moved'])} devices that moved went outside N-able. "
                                f"A device that moved more than once can be in both groups."}
    else:
        out["split"] = {"title": "Internal moves versus moves outside N-able"}

    ind = d["indicator_totals"]
    if "move_completed" in ind and "uninstalled" in ind:
        out["indicators"] = {"title": f"{_plural(ind['move_completed'], 'device')} confirmed moved, {_n(ind['uninstalled'])} uninstalled",
                             "line": f"The headline counts a device as moved when a move was commanded or completed. "
                                     f"A device counts once in each {p['granularity']} it appears in, so the {p['granularity']}ly figures can add to more than the period total."}
    else:
        out["indicators"] = {"title": "Churn indicators per period"}

    if d["accounts"] and d["top_accounts_share"] is not None:
        n = min(len(d["accounts"]), DECK_ACCOUNTS)
        out["accounts"] = {"title": f"The top {n} accounts hold {d['top_accounts_share']:g}% of churned devices"}
    else:
        out["accounts"] = {"title": "Accounts with the most churned devices"}
    out["notes"] = {"title": "Definitions and notes"}
    return out


# ── definitions and notes (shared by the Excel file and the deck) ───────────

KIND_LABEL = {"internal": "Internal (N-able)", "sentinelone": "Other SentinelOne console", "competitor": "Competitor", "other": "Unknown destination"}

DEFINITIONS = [
    ("Devices churned", "Distinct devices with at least one churn indicator in the period."),
    ("Uninstalled", "Distinct devices whose agent was uninstalled. SentinelOne cannot see what replaced it."),
    ("Moved to another console", "Distinct devices with a move to another console commanded or completed."),
    ("Moved outside N-able", "Moves whose target console is not one of ours."),
    ("Accounts affected", "Distinct accounts with at least one churned device."),
    ("Internal move", "A move to one of N-able's own consoles. It stays inside N-able."),
    (SENTINELONE_DIRECT, "A move to a numbered SentinelOne console that is not one of ours."),
    ("Competitor", "Destination consoles are grouped by the tenant name in their address, so several consoles run by one company count as one competitor."),
    ("Once per period", "A device counts once per period. A device that churns in two periods is in both, so per-period figures can add to more than the total for the whole period, which counts it once."),
]


def notes(d):
    """Plain-language lines for the Notes sheet and slide: the period, filters, sync time and caveats."""
    f, p = d["filters"], d["period"]
    lines = [("Period", f"{p['text']}, shown per {p['granularity']}"),
             ("Consoles", "All consoles with churn data" if d["all_consoles"] else ", ".join(f["consoles"])),
             ("Destination filter", ", ".join(KIND_LABEL.get(k, k) for k in f["destination"]) or "None"),
             ("Indicator filter", ", ".join(f["indicators"]) or "All enabled indicators"),
             ("Data as of", d["last_sync"] or "Not recorded"),
             ("Report type", "Share: account names only, no IDs or console addresses" if d["preset"] == "share" else "Full: includes account IDs and console addresses")]
    prev = d["previous_period"]
    lines.append(("Previous period", f"Compared with {prev['text']}" if prev["compared"] else (prev["note"] or "Not compared")))
    if d["partial_last_period"]:
        lines.append(("Latest period", f"{p['labels'][-1]} is not complete: data runs to {d['last_sync'][:10]}."))
    lines.append(("Source", "s1am's own record of SentinelOne activity logs, read from every console. Read-only; nothing is changed in SentinelOne."))
    return lines


# ── Excel ───────────────────────────────────────────────────────────────────

def to_xlsx(d):
    """The report as an .xlsx (bytes). Values only, no formulas. Same numbers as the page and the deck."""
    import io
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    head_fill, head_font = PatternFill("solid", fgColor="1E2538"), Font(bold=True, color="FFFFFF")
    wb = openpyxl.Workbook()
    inds = d["indicators"]
    share = d["preset"] == "share"

    def sheet(title, header, rows, first=False, widths=None, title_line=None, wrap_cols=()):
        ws = wb.active if first else wb.create_sheet(title)
        ws.title = title
        top = 1
        if title_line:
            ws.append([title_line]); ws["A1"].font = Font(bold=True, size=13); ws.append([]); top = 3
        ws.append(header)
        for c in ws[top]:
            c.font, c.fill = head_font, head_fill
            c.alignment = Alignment(vertical="center", wrap_text=True)
        for r in rows:
            ws.append(list(r))
        ws.freeze_panes = ws.cell(row=top + 1, column=1)
        for i in range(1, len(header) + 1):
            col = get_column_letter(i)
            longest = max([len(str(header[i - 1]))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r) and r[i - 1] is not None][:200])
            ws.column_dimensions[col].width = (widths or {}).get(i, min(max(10, longest + 2), 48))
        for c in wrap_cols:
            for row in ws.iter_rows(min_row=top + 1, min_col=c, max_col=c):
                for cell in row:
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
        return ws

    # Summary
    k, pk, ch = d["kpis"], d["previous_kpis"], d["change"]
    measures = [("Devices churned", "devices"), ("Uninstalled", "uninstalled"), ("Moved to another console", "moved"),
                ("Moved outside N-able", "moved_outside"), ("Moved inside N-able", "moved_inside"), ("Accounts affected", "accounts")]
    rows = []
    for label, key in measures:
        c = ch.get(key)
        rows.append([label, k[key], pk[key] if pk else None, c["delta"] if c else None, (c["pct"] / 100 if c and c["pct"] is not None else None)])
    ws = sheet("Summary", ["Measure", d["period"]["text"], d["previous_period"]["text"] if pk else "Previous period", "Change", "Change %"], rows,
               first=True, title_line=f"{d['title']}: {d['period']['text']} (data as of {d['last_sync'] or 'not recorded'})", widths={1: 30, 2: 24, 3: 24, 4: 12, 5: 12})
    for row in ws.iter_rows(min_row=4, min_col=5, max_col=5):
        for cell in row:
            cell.number_format = "0.0%"
    for row in ws.iter_rows(min_row=4, min_col=2, max_col=4):
        for cell in row:
            cell.number_format = "#,##0"
    ws.append([])
    ws.append(["Definitions"]); ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    for name, text in DEFINITIONS:
        ws.append([name, text])
        ws.cell(row=ws.max_row, column=2).alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=ws.max_row, start_column=2, end_row=ws.max_row, end_column=5)
        ws.row_dimensions[ws.max_row].height = 32
    if not pk:
        ws.append([]); ws.append(["Previous period", d["previous_period"]["note"] or ""])

    # By period
    kinds = sorted({kd for t in d["trend"] for kd in t["by_destination"]}, key=lambda x: list(KIND_LABEL).index(x) if x in KIND_LABEL else 9)
    header = ["Period", "Devices", "Events", "Accounts", *[i["label"] for i in inds], *[f"Moved to: {KIND_LABEL.get(x, x)}" for x in kinds]]
    rows = [[t["label"], t["devices"], t["events"], t["accounts"], *[t["by_indicator"].get(i["key"], 0) for i in inds], *[t["by_destination"].get(x, 0) for x in kinds]] for t in d["trend"]]
    rows.append(["Whole period (each device once)", k["devices"], None, k["accounts"], *[d["indicator_totals"].get(i["key"], 0) for i in inds], *[None for _ in kinds]])
    ws = sheet("By period", header, rows, title_line=f"Devices per {d['period']['granularity']}: a device counts once per period", widths={1: 30})
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)

    # By competitor (per period)
    comps = d["competitors"]
    header = ["Period", *[f"{c['label']}" for c in comps]]
    rows = [[t["label"], *[c["per_period"][i] for c in comps]] for i, t in enumerate(d["trend"])]
    rows.append(["Whole period (each device once)", *[c["devices"] for c in comps]])
    rows.append(["Kind", *[KIND_LABEL.get(c["kind"], c["kind"]) for c in comps]])
    ws = sheet("By competitor", header, rows, title_line="Devices moved to each competitor group, per period (all groups; internal N-able moves included)", widths={1: 30})
    for r in (ws.max_row - 1, ws.max_row):
        ws.cell(row=r, column=1).font = Font(bold=True)

    # By destination console
    if share:
        header = ["Competitor", "Kind", "Consoles", "Devices", "Accounts", "Share of moves outside N-able"]
        rows = [[x["label"], KIND_LABEL.get(x["kind"], x["kind"]), x["consoles"], x["devices"], x["accounts"],
                 next((c["share_of_outside"] / 100 for c in comps if c["label"] == x["label"] and c["share_of_outside"] is not None and c["kind"] != "internal"), None)]
                for x in d["destinations"]]
    else:
        header = ["Destination console", "Competitor", "Label", "Kind", "Devices", "Accounts", "Last event"]
        rows = [[x["host"], x["competitor"], x["label"], KIND_LABEL.get(x["kind"], x["kind"]), x["devices"], x["accounts"], x["last_event"]] for x in d["destinations"]]
    ws = sheet("By destination console", header, rows, title_line="Where devices moved to" + (" (grouped by competitor)" if share else ""))
    if share:
        for row in ws.iter_rows(min_row=4, min_col=6, max_col=6):
            for cell in row:
                cell.number_format = "0.0%"

    # Accounts
    header = ["Rank", "Account", *([] if share else ["Console", "Account ID", "Salesforce account"]), "Devices churned", "Share of all churned devices",
              *[i["label"] for i in inds], "Moved to", *([] if share else ["First event", "Last event"])]
    rows = []
    for n, a in enumerate(d["accounts"], 1):
        rows.append([n, a["account"], *([] if share else [a["console"], a["account_id"], a["sf_account"]]), a["devices"],
                     a["share_of_devices"] / 100 if a["share_of_devices"] is not None else None,
                     *[a["by_indicator"].get(i["key"], 0) for i in inds], "; ".join(f"{x['label']} ({x['devices']})" for x in a["destinations"]),
                     *([] if share else [a["first_event"], a["last_event"]])])
    ws = sheet("Accounts", header, rows, title_line=f"Accounts with the most churned devices (top {len(rows)})" + ("; names only" if share else ""), widths={2: 36})
    col = header.index("Share of all churned devices") + 1
    for row in ws.iter_rows(min_row=4, min_col=col, max_col=col):
        for cell in row:
            cell.number_format = "0.0%"
    if not share:   # IDs are text: never let Excel turn them into numbers
        for row in ws.iter_rows(min_row=4, min_col=4, max_col=4):
            for cell in row:
                cell.data_type = "s"

    # Notes
    sheet("Notes", ["Item", "Detail"], [[a, b] for a, b in notes(d)], widths={1: 22, 2: 110}, wrap_cols=(2,))
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()


# ── generating files ────────────────────────────────────────────────────────

PPTX_MISSING = "PowerPoint output needs the python-pptx package. Install it with:  pip install python-pptx   (the Excel file does not need it)"


def file_stem(d):
    return f"s1-churn-report-{d['period']['start']}-{d['period']['end']}-{d['preset']}"


def generate(d, formats=FORMATS):
    """({format: (filename, bytes)}, {format: message}). One format failing never stops the other, so the Excel
    file still comes out when python-pptx is missing."""
    files, errors = {}, {}
    for fmt in formats:
        if fmt not in FORMATS:
            errors[fmt] = f"Unknown format '{fmt}'; use pptx or xlsx."
            continue
        try:
            if fmt == "xlsx":
                files[fmt] = (f"{file_stem(d)}.xlsx", to_xlsx(d))
            else:
                try:
                    from . import report_pptx
                except ImportError:
                    errors[fmt] = PPTX_MISSING
                    continue
                files[fmt] = (f"{file_stem(d)}.pptx", report_pptx.to_pptx(d))
        except Exception as exc:   # a layout bug in one file must not hide the other
            errors[fmt] = f"Could not build the {fmt} file: {exc}"
    return files, errors
