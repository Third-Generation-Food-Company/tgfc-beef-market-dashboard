#!/usr/bin/env python3
"""
TGFC Daily Beef Market Update — PDF Generator
==============================================
Generates a styled PDF matching the TGFC poultry report format.

Usage:
    python tgfc_beef_report.py                # Generate PDF to reports/
    python tgfc_beef_report.py --open         # Generate and open
"""

import argparse
import os
import subprocess
import sys
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from config import get_report_date
from data_fetcher import (
    fetch_beef_cuts,
    fetch_boxed_beef,
    fetch_cash_cattle,
    fetch_corn,
    fetch_diesel,
    fetch_feeder_cattle,
    fetch_ground_beef,
    fetch_live_cattle,
    fetch_primals,
    fetch_prior_week_boxed_beef,
    fetch_prior_week_cuts,
    fetch_prior_week_futures,
    fetch_prior_week_ground_beef,
    fetch_prior_week_trimmings,
    fetch_slaughter,
    fetch_trimmings,
    normalize_trim_prices,
)
from trim_service import build_trim_arbitrage

# ── Colors matching poultry report ───────────────────────────────────

NAVY = colors.HexColor("#1B3A5C")
HEADER_BG = colors.HexColor("#D9E2EC")
ROW_ALT = colors.HexColor("#F4F7FA")
SECTION_BLUE = colors.HexColor("#2B5EA7")
BLACK = colors.black
LIGHT_GRAY = colors.HexColor("#E8E8E8")

# ── Styles ───────────────────────────────────────────────────────────

TITLE_STYLE = ParagraphStyle(
    "Title", fontName="Times-Italic", fontSize=16, leading=20,
    alignment=1, spaceAfter=4, textColor=NAVY,
)
DATE_STYLE = ParagraphStyle(
    "Date", fontName="Helvetica", fontSize=9, leading=11,
    spaceAfter=10, textColor=BLACK,
)
SECTION_STYLE = ParagraphStyle(
    "Section", fontName="Helvetica-Bold", fontSize=11, leading=14,
    spaceBefore=12, spaceAfter=4, textColor=SECTION_BLUE,
    borderWidth=0, underlineWidth=0.5,
)
BODY_STYLE = ParagraphStyle(
    "Body", fontName="Helvetica", fontSize=8.5, leading=11,
    spaceAfter=4, textColor=BLACK,
)
BULLET_STYLE = ParagraphStyle(
    "Bullet", fontName="Helvetica", fontSize=8.5, leading=11,
    spaceAfter=2, textColor=BLACK, leftIndent=12, bulletIndent=0,
)
SMALL_STYLE = ParagraphStyle(
    "Small", fontName="Helvetica", fontSize=7.5, leading=10,
    spaceAfter=2, textColor=colors.HexColor("#555555"),
)
NOTE_STYLE = ParagraphStyle(
    "Note", fontName="Helvetica-Oblique", fontSize=7.5, leading=10,
    spaceAfter=2, textColor=colors.HexColor("#666666"),
)


def _chg_str(val):
    if val is None:
        return "—"
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.2f}"


def _price_str(val, decimals=2):
    if val is None:
        return "N/A"
    return f"{val:,.{decimals}f}"


def _wow_str(current, prior_wk):
    """Week-over-week change string."""
    if current is None or prior_wk is None:
        return "—"
    diff = current - prior_wk
    sign = "+" if diff > 0 else ""
    return f"{sign}{diff:.2f}"


def _make_table(header, rows, col_widths=None):
    """Build a styled table matching the poultry report look."""
    data = [header] + rows
    t = Table(data, colWidths=col_widths, hAlign="LEFT")

    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
        ("TEXTCOLOR", (0, 0), (-1, 0), NAVY),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 7.5),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 1), (-1, -1), 7.5),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("ALIGN", (0, 0), (0, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, LIGHT_GRAY),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    # Alternating row colors
    for i in range(1, len(data)):
        if i % 2 == 0:
            style_cmds.append(("BACKGROUND", (0, i), (-1, i), ROW_ALT))

    t.setStyle(TableStyle(style_cmds))
    return t


def build_pdf(output_path: str):
    """Fetch all data and build the TGFC-styled PDF."""
    report_date, is_weekend = get_report_date()
    date_str = report_date.strftime("%B %-d, %Y")

    print(f"Fetching beef market data for {date_str}...\n")

    # ── Fetch current data ───────────────────────────────────────
    fetchers = {
        "boxed_beef": ("Boxed beef cutout", fetch_boxed_beef),
        "cuts": ("Beef cuts", fetch_beef_cuts),
        "ground_beef": ("Ground beef", fetch_ground_beef),
        "trimmings": ("Boneless trimmings", fetch_trimmings),
        "primals": ("Composite primals", fetch_primals),
        "live_cattle": ("Live Cattle futures", fetch_live_cattle),
        "feeder_cattle": ("Feeder Cattle futures", fetch_feeder_cattle),
        "cash_cattle": ("Cash cattle", fetch_cash_cattle),
        "corn": ("Corn futures", fetch_corn),
        "diesel": ("Diesel prices", fetch_diesel),
    }

    data = {}
    for key, (label, fn) in fetchers.items():
        try:
            sys.stdout.write(f"  {label}... ")
            sys.stdout.flush()
            result = fn()
            data[key] = result
            print("OK" if result else "No data")
        except Exception as e:
            data[key] = None
            print(f"Error: {e}")

    # ── Fetch prior week averages ────────────────────────────────
    pw_fetchers = {
        "pw_boxed_beef": ("Prior wk boxed beef", fetch_prior_week_boxed_beef),
        "pw_cuts": ("Prior wk cuts", fetch_prior_week_cuts),
        "pw_trimmings": ("Prior wk trimmings", fetch_prior_week_trimmings),
        "pw_ground_beef": ("Prior wk ground beef", fetch_prior_week_ground_beef),
        "pw_futures": ("Prior wk futures", fetch_prior_week_futures),
    }

    for key, (label, fn) in pw_fetchers.items():
        try:
            sys.stdout.write(f"  {label}... ")
            sys.stdout.flush()
            result = fn()
            data[key] = result
            print("OK" if result else "No data")
        except Exception as e:
            data[key] = None
            print(f"Error: {e}")

    print()

    # Normalize trim prices and compute arbitrage
    normalize_trim_prices(data)
    data["trim_arbitrage"] = build_trim_arbitrage(data)

    # ── Build PDF ────────────────────────────────────────────────
    doc = SimpleDocTemplate(
        output_path, pagesize=letter,
        topMargin=0.4 * inch, bottomMargin=0.4 * inch,
        leftMargin=0.6 * inch, rightMargin=0.6 * inch,
    )
    story = []
    W = letter[0] - 1.2 * inch  # usable width

    # Logo
    logo_path = os.path.join(os.path.dirname(__file__), "tgfc_logo.png")
    if os.path.exists(logo_path):
        logo = Image(logo_path, width=0.8 * inch, height=0.8 * inch)
        logo.hAlign = "CENTER"
        story.append(logo)
        story.append(Spacer(1, 4))

    # Title
    story.append(Paragraph(
        "Third Generation Food Company (TGFC) — Daily Beef Market Update",
        TITLE_STYLE,
    ))
    story.append(Paragraph(date_str, DATE_STYLE))

    # ── At a Glance ──────────────────────────────────────────────
    story.append(Paragraph("At a Glance", SECTION_STYLE))
    bullets = _build_at_a_glance(data)
    for b in bullets:
        story.append(Paragraph(f"• {b}", BULLET_STYLE))

    # ── Boxed Beef Cutout ────────────────────────────────────────
    story.append(Paragraph("Boxed Beef Cutout", SECTION_STYLE))
    bb = data.get("boxed_beef")
    pw_bb = data.get("pw_boxed_beef") or {}
    if bb:
        rows = []
        rows.append([
            "Choice (600-900 lb)",
            _price_str(bb.get("choice_cutout")),
            _chg_str(bb.get("choice_change")),
            _price_str(pw_bb.get("choice_avg")),
            _wow_str(bb.get("choice_cutout"), pw_bb.get("choice_avg")),
        ])
        rows.append([
            "Select (600-900 lb)",
            _price_str(bb.get("select_cutout")),
            _chg_str(bb.get("select_change")),
            _price_str(pw_bb.get("select_avg")),
            _wow_str(bb.get("select_cutout"), pw_bb.get("select_avg")),
        ])
        spread = bb.get("cs_spread")
        rows.append(["Choice-Select Spread", _price_str(spread) if spread is not None else "N/A", "", "", ""])
        if bb.get("total_loads"):
            rows.append(["Total Loads", f"{bb['total_loads']:.1f}", "", "", ""])
        story.append(_make_table(
            ["", "$/cwt", "Day Chg", "Last Wk Avg", "WoW Chg"],
            rows,
            col_widths=[2.0 * inch, 1.1 * inch, 0.9 * inch, 1.2 * inch, 0.9 * inch],
        ))
    else:
        story.append(Paragraph("Not reported", BODY_STYLE))

    # ── USDA AMS Beef Cut Prices ─────────────────────────────────
    story.append(Paragraph("USDA AMS Beef Cut Prices (Choice)", SECTION_STYLE))
    cuts = data.get("cuts")
    pw_cuts = data.get("pw_cuts") or {}
    if cuts and cuts.get("cuts"):
        header = ["Cut", "$/lb", "Range", "Last Wk Avg", "WoW Chg"]
        rows = []
        for c in cuts["cuts"]:
            range_str = f"{_price_str(c['range_low'])}–{_price_str(c['range_high'])}" if c.get("range_low") else "N/A"
            pw_price = pw_cuts.get(c["short_name"])
            rows.append([
                c["short_name"],
                _price_str(c["price_lb"]),
                range_str,
                _price_str(pw_price),
                _wow_str(c["price_lb"], pw_price),
            ])
        story.append(_make_table(
            header, rows,
            col_widths=[2.2 * inch, 0.9 * inch, 1.2 * inch, 1.1 * inch, 0.9 * inch],
        ))
    else:
        story.append(Paragraph("Not reported", BODY_STYLE))

    # ── Boneless Trimmings (Domestic + Import Market) ────────────
    story.append(Paragraph("Boneless Trimmings", SECTION_STYLE))
    trims = data.get("trimmings")
    pw_trims = data.get("pw_trimmings") or {}
    if trims and trims.get("items"):
        header = ["Product", "Fresh ($/lb)", "Last Wk Avg", "WoW Chg", "Frozen ($/lb)"]
        # Group by lean pct
        by_lean = {}
        for item in trims["items"]:
            pct = item["lean_pct"]
            if pct not in by_lean:
                by_lean[pct] = {"fresh": None, "frozen": None}
            key = "fresh" if item["fresh_frozen"] == "Fresh" else "frozen"
            by_lean[pct][key] = item.get("price_lb")

        rows = []
        for pct in ["90%", "85%", "81%", "73%", "65%", "50%"]:
            if pct in by_lean:
                fresh = by_lean[pct]["fresh"]
                frozen = by_lean[pct]["frozen"]
                pw_key = f"Fresh_{pct}"
                pw_price = pw_trims.get(pw_key)
                rows.append([
                    f"CL {pct}",
                    _price_str(fresh),
                    _price_str(pw_price),
                    _wow_str(fresh, pw_price),
                    _price_str(frozen),
                ])
        if rows:
            story.append(_make_table(
                header, rows,
                col_widths=[1.4 * inch, 1.2 * inch, 1.2 * inch, 0.9 * inch, 1.2 * inch],
            ))

        # Import market note
        story.append(Spacer(1, 3))
        story.append(Paragraph(
            "Import Market (Aust/NZ 90CL, 85CL): Not available via USDA public API. "
            "Source from Steiner Consulting Daily Livestock Report or USDA MARS API (requires credentials). "
            "Contact USDA LP&G Market News: (515) 284-4460 for imported boneless beef quotes.",
            NOTE_STYLE,
        ))
    else:
        story.append(Paragraph("Not reported", BODY_STYLE))

    # ── Ground Beef ──────────────────────────────────────────────
    gb = data.get("ground_beef")
    pw_gb = data.get("pw_ground_beef") or {}
    if gb and gb.get("items"):
        story.append(Paragraph("Ground Beef", SECTION_STYLE))
        header = ["Product", "$/lb", "Last Wk Avg", "WoW Chg"]
        rows = []
        for item in gb["items"]:
            pw_price = pw_gb.get(item["name"])
            rows.append([
                item["name"],
                _price_str(item["price_lb"]),
                _price_str(pw_price),
                _wow_str(item["price_lb"], pw_price),
            ])
        story.append(_make_table(
            header, rows,
            col_widths=[2.2 * inch, 1.1 * inch, 1.2 * inch, 1.0 * inch],
        ))

    # ── Live Cattle & Cash Market ────────────────────────────────
    story.append(Paragraph("Live Cattle & Cash Market", SECTION_STYLE))
    lc = data.get("live_cattle", [])
    fc = data.get("feeder_cattle", [])
    cash = data.get("cash_cattle")
    pw_fut = data.get("pw_futures") or {}

    cattle_rows = []
    for c in (lc or [])[:1]:  # front month only for LC
        pw = pw_fut.get("LC")
        cattle_rows.append([
            f"LC {c['ticker'].replace('.CME', '')}",
            _price_str(c["price"]),
            _chg_str(c.get("change")),
            _price_str(pw),
            _wow_str(c["price"], pw),
        ])
    for c in (lc or [])[1:]:  # deferred
        cattle_rows.append([
            f"LC {c['ticker'].replace('.CME', '')}",
            _price_str(c["price"]),
            _chg_str(c.get("change")),
            "", "",
        ])
    for c in (fc or [])[:1]:  # front month only for FC
        pw = pw_fut.get("FC")
        cattle_rows.append([
            f"FC {c['ticker'].replace('.CME', '')}",
            _price_str(c["price"]),
            _chg_str(c.get("change")),
            _price_str(pw),
            _wow_str(c["price"], pw),
        ])
    for c in (fc or [])[1:]:
        cattle_rows.append([
            f"FC {c['ticker'].replace('.CME', '')}",
            _price_str(c["price"]),
            _chg_str(c.get("change")),
            "", "",
        ])
    if cash:
        if cash.get("weekly_avg"):
            chg = _chg_str(cash.get("weekly_change"))
            cattle_rows.append(["Cash 5-Area Wkly Avg", _price_str(cash["weekly_avg"]), chg, "", ""])
        if cash.get("avg_live"):
            cattle_rows.append(["Cash Daily Live Avg", _price_str(cash["avg_live"]), "", "", ""])

    if cattle_rows:
        story.append(_make_table(
            ["Contract / Market", "$/cwt", "Day Chg", "Last Wk Avg", "WoW Chg"],
            cattle_rows,
            col_widths=[2.0 * inch, 1.1 * inch, 0.9 * inch, 1.2 * inch, 0.9 * inch],
        ))
    else:
        story.append(Paragraph("Not reported", BODY_STYLE))

    # ── Feed Costs & Global Currency Snapshot ────────────────────
    story.append(Paragraph("Feed Costs & Global Currency Snapshot", SECTION_STYLE))
    corn = data.get("corn")
    diesel = data.get("diesel")
    pw_corn = pw_fut.get("Corn")

    feed_rows = []
    if corn:
        feed_rows.append([
            "Corn (front)",
            f"${_price_str(corn['price'])} /bu",
            _chg_str(corn.get("change")),
            f"${_price_str(pw_corn)} /bu" if pw_corn else "N/A",
        ])
    if diesel:
        feed_rows.append([
            "Diesel (U.S. avg)",
            f"${_price_str(diesel['price'], 3)} /gal",
            _chg_str(diesel.get("change")),
            "",
        ])
    if not feed_rows:
        feed_rows.append(["Corn (front)", "Not reported", "", ""])

    story.append(_make_table(
        ["Contract", "Price", "Day Chg", "Last Wk Avg"],
        feed_rows,
        col_widths=[1.6 * inch, 1.5 * inch, 1.0 * inch, 1.5 * inch],
    ))

    # ── Trim Arbitrage / Fat Premium ────────────────────────────
    story.append(Paragraph("Trim Arbitrage / Fat Premium", SECTION_STYLE))
    arb = data.get("trim_arbitrage")
    if arb:
        # Key metrics
        story.append(Paragraph(
            f"90s: ${_price_str(arb['price_90'])}/lb &nbsp;|&nbsp; "
            f"50s: ${_price_str(arb['price_50'])}/lb &nbsp;|&nbsp; "
            f"LPV: ${_price_str(arb['lpv'], 4)}/lb &nbsp;|&nbsp; "
            f"Lean Value: ${_price_str(arb['lean_value'], 4)}/lb &nbsp;|&nbsp; "
            f"Fat Value: ${_price_str(arb['fat_value'], 4)}/lb"
            + (f" &nbsp;|&nbsp; 30s Premium: {_chg_str(arb['premium_30'])}"
               if arb.get('premium_30') is not None else ""),
            BODY_STYLE,
        ))
        story.append(Spacer(1, 3))

        # Arbitrage table
        header = ["Trim", "Formula ($/lb)", "Market ($/lb)", "Spread", "Signal"]
        arb_rows = []
        for t in arb["trims"]:
            mkt = _price_str(t["market"], 4) if t["market"] is not None else "N/A"
            sprd = f"{t['spread']:+.4f}" if t["spread"] is not None else "—"
            sig = t["signal"] or "—"
            arb_rows.append([
                f"{t['cl']}CL",
                _price_str(t["formula"], 4),
                mkt,
                sprd,
                sig,
            ])
        story.append(_make_table(
            header, arb_rows,
            col_widths=[0.8 * inch, 1.3 * inch, 1.3 * inch, 1.0 * inch, 1.2 * inch],
        ))

        # Commentary
        story.append(Spacer(1, 3))
        story.append(Paragraph(_arb_commentary(arb), BODY_STYLE))
    else:
        story.append(Paragraph("Insufficient data (need 90CL and 50CL prices)", BODY_STYLE))

    # ── Outlook ──────────────────────────────────────────────────
    story.append(Paragraph("Outlook", SECTION_STYLE))
    outlook = _build_outlook(data)
    story.append(Paragraph(outlook, BODY_STYLE))

    # Build
    doc.build(story)
    print(f"Report saved to {output_path}")
    return output_path


# ── Content builders ─────────────────────────────────────────────────

def _build_at_a_glance(data: dict) -> list[str]:
    bullets = []
    bb = data.get("boxed_beef")
    lc = data.get("live_cattle", [])
    cash = data.get("cash_cattle")
    trims = data.get("trimmings")
    pw_bb = data.get("pw_boxed_beef") or {}

    if bb:
        chg = bb.get("choice_change")
        tone = "firmer" if chg and chg > 0 else "weaker" if chg and chg < 0 else "steady"
        wow = ""
        if pw_bb.get("choice_avg") and bb.get("choice_cutout"):
            diff = bb["choice_cutout"] - pw_bb["choice_avg"]
            wow = f" ({'+' if diff > 0 else ''}{diff:.2f} vs last wk avg)"
        bullets.append(f"Choice cutout {tone} at ${_price_str(bb.get('choice_cutout'))}/cwt{wow}; "
                       f"loads at {bb.get('total_loads', 'N/A')}")

    if lc:
        front = lc[0]
        tone = "higher" if front.get("change", 0) > 0 else "lower" if front.get("change", 0) < 0 else "unchanged"
        bullets.append(f"Live cattle futures settled {tone}; front month at ${_price_str(front['price'])}/cwt")

    if trims and trims.get("items"):
        fresh_items = [i for i in trims["items"] if i["fresh_frozen"] == "Fresh" and i.get("price_lb")]
        if fresh_items:
            # Find 50CL
            cl50 = next((i for i in fresh_items if i["lean_pct"] == "50%"), None)
            cl90 = next((i for i in fresh_items if i["lean_pct"] == "90%"), None)
            parts = []
            if cl90:
                parts.append(f"90CL ${_price_str(cl90['price_lb'])}")
            if cl50:
                parts.append(f"50CL ${_price_str(cl50['price_lb'])}")
            if parts:
                bullets.append(f"Domestic trimmings: {'; '.join(parts)} /lb")

    if cash and cash.get("weekly_avg"):
        bullets.append(f"Cash cattle 5-area avg: ${_price_str(cash['weekly_avg'])}/cwt")

    bullets.append("Import trim market: not sourced (Steiner/MARS required)")

    return bullets[:5]


def _arb_commentary(arb: dict) -> str:
    parts = []
    parts.append(f"Implied lean value at ${_price_str(arb['lean_value'], 4)}/lb; "
                 f"fat value at ${_price_str(arb['fat_value'], 4)}/lb.")
    if arb.get("premium_30") is not None:
        p30 = arb["premium_30"]
        if p30 > 0.10:
            parts.append(f"30s trading ${abs(p30):.4f} RICH to formula — fat premium elevated.")
        elif p30 < -0.10:
            parts.append(f"30s trading ${abs(p30):.4f} CHEAP to formula — fat discount, weak rendering demand.")
        else:
            parts.append("30s near fair value.")
    rich = [t for t in arb["trims"] if t["signal"] == "FAT RICH"]
    cheap = [t for t in arb["trims"] if t["signal"] == "FAT CHEAP"]
    if rich:
        names = ", ".join(f"{t['cl']}CL" for t in rich)
        parts.append(f"Rich: {names}.")
    if cheap:
        names = ", ".join(f"{t['cl']}CL" for t in cheap)
        parts.append(f"Cheap: {names}.")
    if not rich and not cheap:
        parts.append("All trims near formula — no clear arb today.")
    return " ".join(parts)


def _build_outlook(data: dict) -> str:
    parts = []
    bb = data.get("boxed_beef")
    lc = data.get("live_cattle", [])
    corn = data.get("corn")

    if bb and bb.get("choice_change"):
        if bb["choice_change"] < -3:
            parts.append("Cutout under pressure signals packers may resist paying up for cash cattle.")
        elif bb["choice_change"] > 3:
            parts.append("Strong cutout supports packer bids; cash cattle likely to trade steady-firm.")
        else:
            parts.append("Cutout relatively steady; expect sideways cash trade without a clear catalyst.")

    if lc and len(lc) >= 2:
        front_chg = lc[0].get("change", 0)
        deferred_chg = lc[-1].get("change", 0)
        if front_chg < 0 and deferred_chg < 0:
            parts.append("Futures curve weakening across the board; bearish technical tone.")
        elif front_chg > 0 and deferred_chg > 0:
            parts.append("Broad-based futures strength; market pricing tighter supply ahead.")

    if corn and corn.get("price"):
        if corn["price"] > 500:
            parts.append("Elevated corn remains a headwind for feeder placement and feedlot margins.")
        elif corn["price"] < 400:
            parts.append("Cheap corn supportive for feedlot margins and feeder demand.")

    parts.append("Watch cash cattle trade development, weekly export sales (Thursday), and grind volumes for near-term direction.")

    return " ".join(parts)


def main():
    parser = argparse.ArgumentParser(description="Generate TGFC Daily Beef Market Update PDF")
    parser.add_argument("--open", action="store_true", help="Open PDF after generation")
    parser.add_argument("--output", type=str, default=None, help="Custom output path")
    args = parser.parse_args()

    report_date, _ = get_report_date()
    date_tag = report_date.strftime("%Y-%m-%d")

    os.makedirs("reports", exist_ok=True)
    output_path = args.output or f"reports/TGFC_Daily_Beef_Market_Update_{date_tag}.pdf"

    build_pdf(output_path)

    if args.open:
        subprocess.run(["open", output_path])


if __name__ == "__main__":
    main()
