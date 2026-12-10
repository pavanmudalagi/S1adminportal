"""The churn report as a PowerPoint deck: native (editable) charts on a light template, one accent colour.

Reads the dict from report.build(); never touches the database. python-pptx is imported lazily by report.generate()
so the Excel file still works when it is not installed.
"""
import io

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt
from lxml import etree

from . import report as rp

FONT = "Calibri"
ACCENT = RGBColor(0x5B, 0x2E, 0xE6)      # the app's light-theme accent
INK = RGBColor(0x12, 0x11, 0x17)
MUTED = RGBColor(0x6B, 0x6A, 0x75)
GRID = RGBColor(0xE4, 0xE3, 0xEA)
PANEL = RGBColor(0xF4, 0xF3, 0xF8)
RED, AMBER, GREEN = RGBColor(0xC4, 0x2F, 0x2F), RGBColor(0xA6, 0x7C, 0x00), RGBColor(0x2E, 0x8A, 0x47)
# series colours for competitors (the page's order), internal N-able in slate, "Other" in grey
SERIES = [RGBColor(*c) for c in ((0x5B, 0x2E, 0xE6), (0xC4, 0x2F, 0x2F), (0xD9, 0xA6, 0x20), (0x2A, 0x9D, 0x8F), (0xE0, 0x7A, 0x5F), (0x6C, 0x7B, 0xD9), (0x8A, 0xB1, 0x7D), (0xC7, 0x7D, 0xFF))]
SLATE, OTHER = RGBColor(0x3E, 0x4C, 0x6B), RGBColor(0xB9, 0xB8, 0xC4)
IND_COLOR = {"move_commanded": RGBColor(0xB7, 0xA6, 0xF0), "move_completed": ACCENT, "uninstalled": AMBER}

W, H = Inches(13.333), Inches(7.5)
MX = Inches(0.6)
CW = W - 2 * MX


def _n(v):
    return f"{v:,}"


def _text(slide, x, y, w, h, text, size=14, bold=False, color=INK, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, wrap=True):
    box = slide.shapes.add_textbox(x, y, w, h)
    tf = box.text_frame
    tf.word_wrap, tf.vertical_anchor = wrap, anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    lines = text if isinstance(text, list) else [text]
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        runs = line if isinstance(line, list) else [(line, {})]
        for t, o in runs:
            r = p.add_run(); r.text = t
            r.font.name, r.font.size, r.font.bold = FONT, Pt(o.get("size", size)), o.get("bold", bold)
            r.font.color.rgb = o.get("color", color)
        if i:
            p.space_before = Pt(4)
    return box


def _rect(slide, x, y, w, h, fill, line=None):
    s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
    s.fill.solid(); s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line; s.line.width = Pt(0.75)
    s.shadow.inherit = False
    return s


def _slide(prs, d, title, line=None, n=None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    size = 28 if len(title) <= 60 else 24 if len(title) <= 95 else 20
    _text(s, MX, Inches(0.45), CW, Inches(1.0), title, size=size, bold=True, anchor=MSO_ANCHOR.TOP)
    if line:
        _text(s, MX, Inches(1.4), CW, Inches(0.4), line, size=14, color=MUTED)
    _rect(s, MX, Inches(0.3), Inches(0.6), Inches(0.06), ACCENT)
    foot = f"{d['title']}  ·  {d['period']['text']}  ·  data as of {d['last_sync'][:16] if d['last_sync'] else 'not recorded'}"
    _text(s, MX, Inches(7.05), Inches(10), Inches(0.25), foot, size=10, color=MUTED)
    if n:
        _text(s, W - MX - Inches(1), Inches(7.05), Inches(1), Inches(0.25), str(n), size=10, color=MUTED, align=PP_ALIGN.RIGHT)
    return s


def _style_axes(chart, size=11, number_format="#,##0", gridlines=True):
    chart.font.name, chart.font.size = FONT, Pt(size)
    chart.font.color.rgb = INK
    va, ca = chart.value_axis, chart.category_axis
    va.has_major_gridlines = gridlines
    if gridlines:
        va.major_gridlines.format.line.color.rgb = GRID
    va.format.line.fill.background()
    va.tick_labels.number_format, va.tick_labels.number_format_is_linked = number_format, False
    va.tick_labels.font.color.rgb = MUTED
    ca.format.line.color.rgb = GRID
    ca.tick_labels.font.color.rgb = INK
    ca.has_major_gridlines = False


def _legend(chart, pos=XL_LEGEND_POSITION.BOTTOM, size=11):
    chart.has_legend = True
    chart.legend.position, chart.legend.include_in_layout = pos, False
    chart.legend.font.size, chart.legend.font.name = Pt(size), FONT


def _hide_legend_entry(chart, idx):
    legend = chart.legend._element
    entry = etree.SubElement(legend, qn("c:legendEntry"))
    etree.SubElement(entry, qn("c:idx")).set("val", str(idx))
    etree.SubElement(entry, qn("c:delete")).set("val", "1")
    pos = legend.find(qn("c:legendPos"))
    legend.remove(entry)
    pos.addnext(entry)            # schema order: legendPos, legendEntry, layout, overlay


def _label(point, text, size=11, color=INK, bold=False, position=None):
    dl = point.data_label
    tf = dl.text_frame
    tf.text = text
    r = tf.paragraphs[0].runs[0]
    r.font.size, r.font.name, r.font.bold = Pt(size), FONT, bold
    r.font.color.rgb = color
    if position is not None:
        dl.position = position


def _series_color(seg, i):
    if seg["key"] == "_rest":
        return OTHER
    if seg["kind"] == "internal":
        return SLATE
    return SERIES[i % len(SERIES)]


# ── slides ──────────────────────────────────────────────────────────────────

def _title_slide(prs, d):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    _rect(s, 0, 0, Inches(0.35), H, ACCENT)
    _text(s, Inches(1.2), Inches(2.0), Inches(11), Inches(1.0), d["title"], size=44, bold=True)
    _text(s, Inches(1.2), Inches(3.2), Inches(11), Inches(0.5), d["period"]["text"], size=24, color=ACCENT, bold=True)
    consoles = "All consoles with churn data" + f" ({len(d['consoles'])})" if d["all_consoles"] else f"Consoles: {', '.join(d['filters']['consoles'])}"
    _text(s, Inches(1.2), Inches(4.2), Inches(11), Inches(1.2), [consoles, f"Data as of {d['last_sync'] or 'not recorded'}",
                                                                 "Devices lost to other consoles and uninstalls, and who they went to"], size=16, color=MUTED)


def _headline_slide(prs, d, n):
    sen = d["sentences"]["headline"]
    s = _slide(prs, d, sen["title"], sen["line"], n)
    k, ch = d["kpis"], d["change"]
    tiles = [("devices", "devices churned", INK), ("uninstalled", "uninstalled", AMBER), ("moved", "moved to another console", ACCENT),
             ("moved_outside", "moved outside N-able", RED), ("accounts", "accounts affected", INK)]
    gap = Inches(0.2)
    w = int((CW - 4 * gap) / 5)
    for i, (key, label, color) in enumerate(tiles):
        x = MX + i * (w + gap)
        _rect(s, x, Inches(2.3), w, Inches(2.6), PANEL)
        _rect(s, x, Inches(2.3), w, Inches(0.07), color)
        _text(s, x + Inches(0.2), Inches(2.7), w - Inches(0.4), Inches(0.9), _n(k[key]), size=38, bold=True, color=color)
        _text(s, x + Inches(0.2), Inches(3.6), w - Inches(0.4), Inches(0.6), label, size=15, color=INK)
        chg = sen["changes"].get(key)
        if chg:
            c = ch[key]
            arrow = "▲ " if c["delta"] > 0 else "▼ " if c["delta"] < 0 else ""
            _text(s, x + Inches(0.2), Inches(4.3), w - Inches(0.4), Inches(0.5), f"{arrow}{chg}", size=12, color=MUTED)
    prev = d["previous_period"]
    note = f"Change is against the previous {d['period']['months']} months ({prev['text']})." if prev["compared"] else prev["note"]
    if note:
        _text(s, MX, Inches(5.3), CW, Inches(0.8), note, size=12, color=MUTED)
    return s


def _trend_slide(prs, d, n):
    sen = d["sentences"]["trend"]
    s = _slide(prs, d, sen["title"], sen.get("line"), n)
    labels = [t["label"] for t in d["trend"]]
    totals = [t["devices"] for t in d["trend"]]
    cd = CategoryChartData(); cd.categories = labels
    for seg in d["segments"]:
        cd.add_series(seg["label"], seg["values"])
    pad = max(1, int(max(totals + [1]) * 0.09))
    cd.add_series("Total", [pad] * len(labels))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, MX, Inches(1.9), CW, Inches(5.0), cd)
    ch = gf.chart
    _style_axes(ch, size=11 if len(labels) <= 13 else 9)
    _legend(ch)
    ch.plots[0].gap_width, ch.plots[0].overlap = 45, 100
    for i, (ser, seg) in enumerate(zip(ch.plots[0].series, d["segments"])):
        ser.format.fill.solid(); ser.format.fill.fore_color.rgb = _series_color(seg, i)
    tot = ch.plots[0].series[len(d["segments"])]
    tot.format.fill.background(); tot.format.line.fill.background()
    for i, v in enumerate(totals):
        _label(tot.points[i], _n(v) if v else "", size=11 if len(labels) <= 13 else 9, bold=True, position=XL_LABEL_POSITION.INSIDE_BASE)
    _hide_legend_entry(ch, len(d["segments"]))
    return s


def _competitor_slide(prs, d, n):
    sen = d["sentences"]["competitor"]
    s = _slide(prs, d, sen["title"], sen.get("line"), n)
    outside = [c for c in d["competitors"] if c["kind"] != "internal"]
    shown = outside[:10]
    if not shown:
        _text(s, MX, Inches(2.2), CW, Inches(1), "No devices moved outside N-able in this period.", size=18, color=MUTED)
        return s
    cd = CategoryChartData(); cd.categories = [c["label"] for c in shown]
    cd.add_series("Devices", [c["devices"] for c in shown])
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, MX, Inches(1.9), CW, Inches(4.7), cd)
    ch = gf.chart
    _style_axes(ch, size=12, gridlines=False)
    ch.has_legend = False
    ch.category_axis.reverse_order = True
    ch.value_axis.visible = False
    ch.value_axis.tick_label_position = XL_TICK_LABEL_POSITION.NONE
    ch.plots[0].gap_width = 40
    ser = ch.plots[0].series[0]
    ser.format.fill.solid(); ser.format.fill.fore_color.rgb = ACCENT
    for i, c in enumerate(shown):
        pt = ser.points[i]
        if i == 0:
            pt.format.fill.solid(); pt.format.fill.fore_color.rgb = RED
        share = f" · {c['share_of_outside']:g}%" if c["share_of_outside"] is not None else ""
        _label(pt, f"{_n(c['devices'])}{share}", size=12, bold=(i == 0), position=XL_LABEL_POSITION.OUTSIDE_END)
    more = len(outside) - len(shown)
    foot = "Share is of all devices that moved outside N-able. " + (f"{more} more competitors are in the Excel file. " if more else "") \
        + "A device that moved to two competitors counts for both."
    _text(s, MX, Inches(6.62), CW, Inches(0.35), foot, size=11, color=MUTED)
    return s


def _split_slide(prs, d, n):
    sen = d["sentences"]["split"]
    s = _slide(prs, d, sen["title"], sen.get("line"), n)
    k = d["kpis"]
    if not k["moved"]:
        _text(s, MX, Inches(2.2), CW, Inches(1), "No devices moved to another console in this period.", size=18, color=MUTED)
        return s
    cd = CategoryChartData(); cd.categories = ["Devices that moved"]
    cd.add_series("Stayed inside N-able", [k["moved_inside"]]); cd.add_series("Moved outside N-able", [k["moved_outside"]])
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_STACKED_100, MX, Inches(1.9), CW, Inches(1.9), cd)
    ch = gf.chart
    _style_axes(ch, size=12, number_format="0%", gridlines=False)
    ch.value_axis.visible = False
    _legend(ch, size=12)
    ch.plots[0].gap_width, ch.plots[0].overlap = 30, 100
    for ser, color, v in zip(ch.plots[0].series, (SLATE, RED), (k["moved_inside"], k["moved_outside"])):
        ser.format.fill.solid(); ser.format.fill.fore_color.rgb = color
        _label(ser.points[0], _n(v), size=14, color=RGBColor(255, 255, 255), bold=True, position=XL_LABEL_POSITION.CENTER)
    direct = next((c for c in d["competitors"] if c["key"] == "sentinelone-numbered"), None)
    cols = [("Stayed inside N-able", SLATE, f"{_n(k['moved_inside'])} devices moved to one of N-able's own consoles."),
            ("Moved outside N-able", RED, f"{_n(k['moved_outside'])} devices moved to a console that is not one of ours.")]
    w = int((CW - Inches(0.3)) / 2)
    for i, (head, color, body) in enumerate(cols):
        x = MX + i * (w + Inches(0.3))
        _rect(s, x, Inches(4.1), w, Inches(1.2), PANEL); _rect(s, x, Inches(4.1), Inches(0.07), Inches(1.2), color)
        _text(s, x + Inches(0.25), Inches(4.2), w - Inches(0.4), Inches(1.0), [[(head, {"bold": True, "size": 16, "color": color})], [(body, {"size": 14})]])
    if direct:
        _text(s, MX, Inches(5.55), CW, Inches(1.2),
              [[("SentinelOne direct", {"bold": True, "size": 14}), (f" ({rp.SENTINELONE_DIRECT}): ", {"size": 14, "color": MUTED}),
                (f"{_n(direct['devices'])} devices moved to a numbered SentinelOne console that is not one of ours. They are counted as moved outside N-able, "
                 f"but s1am cannot see which company runs that console.", {"size": 14})]])
    return s


def _indicator_slide(prs, d, n):
    sen = d["sentences"]["indicators"]
    s = _slide(prs, d, sen["title"], None, n)
    labels = [t["label"] for t in d["trend"]]
    cd = CategoryChartData(); cd.categories = labels
    for i in d["indicators"]:
        cd.add_series(i["label"], [t["by_indicator"].get(i["key"], 0) for t in d["trend"]])
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, MX, Inches(1.5), CW, Inches(4.6), cd)
    ch = gf.chart
    _style_axes(ch, size=11 if len(labels) <= 13 else 9)
    _legend(ch)
    ch.plots[0].gap_width, ch.plots[0].overlap = 60, -5
    for ser, ind in zip(ch.plots[0].series, d["indicators"]):
        ser.format.fill.solid(); ser.format.fill.fore_color.rgb = IND_COLOR.get(ind["key"], MUTED)
    if len(labels) <= 8:
        ch.plots[0].has_data_labels = True
        dl = ch.plots[0].data_labels
        dl.number_format, dl.number_format_is_linked, dl.position = "#,##0", False, XL_LABEL_POSITION.OUTSIDE_END
        dl.font.size, dl.font.name = Pt(10), FONT
    if sen.get("line"):
        _text(s, MX, Inches(6.25), CW, Inches(0.7), sen["line"], size=11, color=MUTED)
    return s


def _accounts_slide(prs, d, n):
    sen = d["sentences"]["accounts"]
    s = _slide(prs, d, sen["title"], None, n)
    rows = d["accounts"][:rp.DECK_ACCOUNTS]
    if not rows:
        return s
    full = d["preset"] == "full"
    heads = ["#", "Account", *(["Console"] if full else []), "Devices churned", "% of all", "Uninstalled", "Moved", "Moved to"]
    widths = [0.45, 3.5 if not full else 2.9, *([1.1] if full else []), 1.4, 0.95, 1.2, 0.95]
    widths.append(12.1 - sum(widths))
    tbl = s.shapes.add_table(len(rows) + 1, len(heads), MX, Inches(1.5), CW, Inches(0.42 * (len(rows) + 1))).table
    for i, w in enumerate(widths):
        tbl.columns[i].width = Inches(w)
    num_cols = {heads.index(h) for h in ("Devices churned", "% of all", "Uninstalled", "Moved")}

    def cell(r, c, text, bold=False, color=INK, fill=None):
        ce = tbl.cell(r, c)
        ce.text = text
        p = ce.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.RIGHT if c in num_cols else PP_ALIGN.LEFT
        run = p.runs[0]
        run.font.size, run.font.name, run.font.bold, run.font.color.rgb = Pt(12), FONT, bold, color
        ce.margin_left = ce.margin_right = Inches(0.08); ce.margin_top = ce.margin_bottom = Inches(0.03)
        ce.vertical_anchor = MSO_ANCHOR.MIDDLE
        ce.fill.solid(); ce.fill.fore_color.rgb = fill or RGBColor(255, 255, 255)

    for c, h in enumerate(heads):
        cell(0, c, h, bold=True, color=RGBColor(255, 255, 255), fill=ACCENT)
    for r, a in enumerate(rows, 1):
        dests = ", ".join(f"{x['label']} ({_n(x['devices'])})" for x in a["destinations"][:2]) or "—"
        vals = [str(r), a["account"], *([a["console"]] if full else []), _n(a["devices"]), f"{a['share_of_devices']:g}%" if a["share_of_devices"] is not None else "—",
                _n(a["by_indicator"].get("uninstalled", 0)), _n(a["by_indicator"].get("move_completed", 0)), dests]
        for c, v in enumerate(vals):
            cell(r, c, v, fill=PANEL if r % 2 == 0 else None)
        tbl.rows[r].height = Inches(0.42)
    tbl.rows[0].height = Inches(0.42)
    _text(s, MX, Inches(6.5), CW, Inches(0.4), "Accounts are ranked by distinct devices churned. “Moved” counts confirmed moves; “Moved to” shows the two biggest destinations.", size=11, color=MUTED)
    return s


def _notes_slide(prs, d, n):
    s = _slide(prs, d, d["sentences"]["notes"]["title"], None, n)
    half = int((CW - Inches(0.4)) / 2)
    _text(s, MX, Inches(1.5), half, Inches(5.4), [[("Definitions", {"bold": True, "size": 15, "color": ACCENT})]]
          + [[(f"{a}: ", {"bold": True, "size": 11}), (b, {"size": 11})] for a, b in rp.DEFINITIONS])
    _text(s, MX + half + Inches(0.4), Inches(1.5), half, Inches(5.4), [[("This report", {"bold": True, "size": 15, "color": ACCENT})]]
          + [[(f"{a}: ", {"bold": True, "size": 11}), (b, {"size": 11})] for a, b in rp.notes(d)])
    return s


def to_pptx(d):
    """The deck as .pptx bytes. Eight slides; every number comes from the report dict."""
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H
    _title_slide(prs, d)
    for i, fn in enumerate((_headline_slide, _trend_slide, _competitor_slide, _split_slide, _indicator_slide, _accounts_slide, _notes_slide), 2):
        fn(prs, d, i)
    prs.core_properties.title = f"{d['title']}: {d['period']['text']}"
    prs.core_properties.author = "s1am"
    buf = io.BytesIO(); prs.save(buf)
    return buf.getvalue()
