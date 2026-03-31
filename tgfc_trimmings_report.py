#!/usr/bin/env python3
"""
TGFC Daily Boneless Beef Trimmings Report — PDF Generator
==========================================================
Focused report on domestic and imported boneless beef trimmings
with daily, last-week-avg, and last-year-avg side by side.

Usage:
    python tgfc_trimmings_report.py              # Generate PDF
    python tgfc_trimmings_report.py --open        # Generate and open
"""

import argparse
import os
import subprocess
import sys

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from config import get_report_date
from data_fetcher import (
    fetch_blended_gb_last_reported,
    fetch_blended_ground_beef,
    fetch_boxed_beef,
    fetch_corn,
    fetch_frozen_domestic_last_reported,
    fetch_ground_beef,
    fetch_import_trimmings,
    fetch_live_cattle,
    fetch_prior_week_ground_beef,
    fetch_prior_week_trimmings,
    fetch_prior_year_ground_beef,
    fetch_prior_year_trimmings,
    fetch_textured_beef,
    fetch_trimmings,
    normalize_trim_prices,
)
from trim_service import build_trim_arbitrage

# ── Colors ───────────────────────────────────────────────────────────

NAVY = colors.HexColor("#1B3A5C")
HEADER_BG = colors.HexColor("#D9E2EC")
ROW_ALT = colors.HexColor("#F4F7FA")
SECTION_BLUE = colors.HexColor("#2B5EA7")
BLACK = colors.black
LIGHT_GRAY = colors.HexColor("#E8E8E8")
GREEN = colors.HexColor("#1A7A3A")
RED = colors.HexColor("#B91C1C")
MUTED = colors.HexColor("#666666")

# ── Styles ───────────────────────────────────────────────────────────

TITLE_STYLE = ParagraphStyle(
    "Title", fontName="Times-Italic", fontSize=15, leading=19,
    alignment=1, spaceAfter=4, textColor=NAVY,
)
DATE_STYLE = ParagraphStyle(
    "Date", fontName="Helvetica", fontSize=9, leading=11,
    spaceAfter=10, textColor=BLACK,
)
SECTION_STYLE = ParagraphStyle(
    "Section", fontName="Helvetica-Bold", fontSize=11, leading=14,
    spaceBefore=14, spaceAfter=4, textColor=SECTION_BLUE,
)
SUBSECTION_STYLE = ParagraphStyle(
    "Subsection", fontName="Helvetica-Bold", fontSize=9, leading=12,
    spaceBefore=8, spaceAfter=3, textColor=NAVY,
)
BODY_STYLE = ParagraphStyle(
    "Body", fontName="Helvetica", fontSize=8.5, leading=11,
    spaceAfter=4, textColor=BLACK,
)
BULLET_STYLE = ParagraphStyle(
    "Bullet", fontName="Helvetica", fontSize=8.5, leading=11,
    spaceAfter=2, textColor=BLACK, leftIndent=12, bulletIndent=0,
)
NOTE_STYLE = ParagraphStyle(
    "Note", fontName="Helvetica-Oblique", fontSize=7.5, leading=10,
    spaceAfter=2, textColor=MUTED,
)
SUMMARY_STYLE = ParagraphStyle(
    "Summary", fontName="Helvetica", fontSize=8.5, leading=12,
    spaceAfter=6, textColor=BLACK, leftIndent=4,
)


# ── Helpers ──────────────────────────────────────────────────────────

def _p(val, decimals=2):
    """Format price."""
    if val is None:
        return "N/A"
    return f"{val:,.{decimals}f}"


def _chg(current, reference):
    """Format change between two prices."""
    if current is None or reference is None:
        return "—"
    diff = current - reference
    sign = "+" if diff > 0 else ""
    return f"{sign}{diff:.2f}"


def _pct_chg(current, reference):
    """Format percentage change."""
    if current is None or reference is None or reference == 0:
        return "—"
    pct = ((current - reference) / reference) * 100
    sign = "+" if pct > 0 else ""
    return f"{sign}{pct:.1f}%"


def _make_table(header, rows, col_widths=None):
    """Build a styled table."""
    data = [header] + rows
    t = Table(data, colWidths=col_widths, hAlign="LEFT")

    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
        ("TEXTCOLOR", (0, 0), (-1, 0), NAVY),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 7),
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
    for i in range(1, len(data)):
        if i % 2 == 0:
            style_cmds.append(("BACKGROUND", (0, i), (-1, i), ROW_ALT))

    t.setStyle(TableStyle(style_cmds))
    return t


# ── PDF Builder ──────────────────────────────────────────────────────

def build_pdf(output_path: str):
    report_date, is_weekend = get_report_date()
    date_str = report_date.strftime("%B %-d, %Y")
    ly_week_label = f"Wk of {report_date.replace(year=report_date.year - 1).strftime('%m/%d/%y')}"

    print(f"Fetching trimmings market data for {date_str}...\n")

    # ── Fetch ────────────────────────────────────────────────────
    fetchers = {
        "trimmings": ("Domestic trimmings (daily)", fetch_trimmings),
        "pw_trimmings": ("Prior week avg", fetch_prior_week_trimmings),
        "py_trimmings": ("Prior year avg", fetch_prior_year_trimmings),
        "frozen_last": ("Frozen domestic (last reported)", fetch_frozen_domestic_last_reported),
        "import_trimmings": ("Import trimmings (USDA PDF)", fetch_import_trimmings),
        "textured_beef": ("Textured beef (CSV)", fetch_textured_beef),
        "blended_gb": ("Blended ground beef", fetch_blended_ground_beef),
        "blended_gb_last": ("Blended GB (last reported)", fetch_blended_gb_last_reported),
        "ground_beef": ("Ground beef", fetch_ground_beef),
        "pw_ground_beef": ("Prior wk ground beef", fetch_prior_week_ground_beef),
        "py_ground_beef": ("Prior yr ground beef", fetch_prior_year_ground_beef),
        "boxed_beef": ("Boxed beef cutout", fetch_boxed_beef),
        "live_cattle": ("Live cattle futures", fetch_live_cattle),
        "corn": ("Corn futures", fetch_corn),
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
    print()

    # Normalize trim prices and compute arbitrage
    normalize_trim_prices(data)
    data["trim_arbitrage"] = build_trim_arbitrage(data)

    # ── Build PDF ────────────────────────────────────────────────
    doc = SimpleDocTemplate(
        output_path, pagesize=letter,
        topMargin=0.4 * inch, bottomMargin=0.4 * inch,
        leftMargin=0.5 * inch, rightMargin=0.5 * inch,
    )
    story = []
    W = letter[0] - 1.0 * inch

    # Logo
    logo_path = os.path.join(os.path.dirname(__file__), "tgfc_logo.png")
    if os.path.exists(logo_path):
        logo = Image(logo_path, width=1.2 * inch, height=0.7 * inch)
        logo.hAlign = "CENTER"
        story.append(logo)
        story.append(Spacer(1, 3))

    story.append(Paragraph(
        "Third Generation Food Company (TGFC) — Daily Boneless Beef Trimmings Report",
        TITLE_STYLE,
    ))
    if is_weekend:
        story.append(Paragraph(
            f"<i>Market closed — reporting last available data from Friday {date_str}</i>",
            NOTE_STYLE,
        ))
    story.append(Paragraph(date_str, DATE_STYLE))

    # ── At a Glance ──────────────────────────────────────────────
    story.append(Paragraph("At a Glance", SECTION_STYLE))
    for b in _build_glance(data, ly_week_label):
        story.append(Paragraph(f"• {b}", BULLET_STYLE))

    # ── Domestic Boneless Trimmings ──────────────────────────────
    story.append(Paragraph("Domestic Boneless Trimmings", SECTION_STYLE))

    trims = data.get("trimmings")
    pw = data.get("pw_trimmings") or {}
    py = data.get("py_trimmings") or {}
    frozen_last = data.get("frozen_last") or {}

    all_pcts = ["90%", "85%", "81%", "73%", "65%", "50%"]

    if trims and trims.get("items"):
        # Group by lean pct
        by_lean = {}
        for item in trims["items"]:
            pct = item["lean_pct"]
            ff = item["fresh_frozen"]
            if pct not in by_lean:
                by_lean[pct] = {}
            by_lean[pct][ff] = item.get("price_lb")

        # ── Fresh table — show all CL rows, N/A if no trades ──
        story.append(Paragraph("Fresh", SUBSECTION_STYLE))
        header = ["CL", "Today ($/lb)", "Last Wk Avg", "WoW Chg", ly_week_label, "YoY Chg", "YoY %"]
        rows = []
        for pct in all_pcts:
            today = by_lean.get(pct, {}).get("Fresh")
            pw_val = pw.get(f"Fresh_{pct}")
            py_val = py.get(f"Fresh_{pct}")
            rows.append([
                f"CL {pct}",
                _p(today),
                _p(pw_val),
                _chg(today, pw_val),
                _p(py_val),
                _chg(today, py_val),
                _pct_chg(today, py_val),
            ])

        story.append(_make_table(
            header, rows,
            col_widths=[0.9 * inch, 1.0 * inch, 1.0 * inch, 0.8 * inch, 1.0 * inch, 0.8 * inch, 0.7 * inch],
        ))

        # ── Frozen table — show all CL rows with last-reported fallback ──
        story.append(Spacer(1, 4))
        story.append(Paragraph("Frozen", SUBSECTION_STYLE))
        frozen_rows = []
        for pct in all_pcts:
            today = by_lean.get(pct, {}).get("Frozen")
            pw_val = pw.get(f"Frozen_{pct}")
            py_val = py.get(f"Frozen_{pct}")

            # If no current trade, show last-reported value with date
            today_display = _p(today)
            if today is None:
                last = frozen_last.get(f"Frozen_{pct}")
                if last:
                    today_display = f"{_p(last['price_lb'])}*"
                else:
                    today_display = "N/A"

            frozen_rows.append([
                f"CL {pct}",
                today_display,
                _p(pw_val),
                _chg(today, pw_val) if today else "—",
                _p(py_val),
                _chg(today, py_val) if today else "—",
                _pct_chg(today, py_val) if today else "—",
            ])

        story.append(_make_table(
            header, frozen_rows,
            col_widths=[0.9 * inch, 1.0 * inch, 1.0 * inch, 0.8 * inch, 1.0 * inch, 0.8 * inch, 0.7 * inch],
        ))

        # Frozen footnote
        has_last_reported = any(frozen_last.get(f"Frozen_{p}") for p in all_pcts)
        if has_last_reported:
            dates_noted = set()
            for p in all_pcts:
                lr = frozen_last.get(f"Frozen_{p}")
                if lr:
                    dates_noted.add(lr["date"])
            date_str_note = ", ".join(sorted(dates_noted)[:3])
            story.append(Paragraph(
                f"* Last reported value — frozen domestic trades are infrequent. "
                f"Most recent trade date(s): {date_str_note}",
                NOTE_STYLE,
            ))
        else:
            story.append(Paragraph(
                "No frozen domestic trades reported in the last 90 days.",
                NOTE_STYLE,
            ))

        # Domestic summary
        story.append(Spacer(1, 3))
        story.append(Paragraph(_domestic_summary(by_lean, pw, py), SUMMARY_STYLE))
    else:
        story.append(Paragraph("Not reported", BODY_STYLE))

    # ── Import Boneless Trimmings ────────────────────────────────
    story.append(Paragraph("Import Boneless Trimmings", SECTION_STYLE))
    imports = data.get("import_trimmings")
    if imports and imports.get("items"):
        source_label = imports.get("source", "")
        import_date = imports.get("date", "")
        if import_date:
            story.append(Paragraph(
                f"Source: {source_label} | Report date: {import_date}",
                NOTE_STYLE,
            ))
            story.append(Spacer(1, 2))

        # Group by region + delivery for organized display
        # Aust/NZ section
        anz_items = [i for i in imports["items"] if "Aust" in i.get("region", "")
                     and "WC" not in i.get("region", "")]
        sa_items = [i for i in imports["items"] if "America" in i.get("region", "")]
        anz_wc = [i for i in imports["items"] if "WC" in i.get("region", "")]

        for label, items_group in [
            ("Australia / New Zealand — East Coast", anz_items),
            ("Australia / New Zealand — West Coast", anz_wc),
            ("South America", sa_items),
        ]:
            if not items_group:
                continue
            story.append(Paragraph(label, SUBSECTION_STYLE))

            # Sub-group by delivery window
            by_delivery = {}
            for item in items_group:
                d = item.get("delivery", "")
                by_delivery.setdefault(d, []).append(item)

            for deliv, ditems in sorted(by_delivery.items()):
                header = ["Product", "$/lb (avg)", "Range ($/lb)", "$/cwt (avg)", "Delivery"]
                rows = []
                for item in ditems:
                    range_str = f"{_p(item.get('range_low'))}–{_p(item.get('range_high'))}"
                    rows.append([
                        item["name"],
                        _p(item["price_lb"]),
                        range_str,
                        _p(item["price_cwt"]),
                        item.get("delivery", ""),
                    ])
                story.append(_make_table(
                    header, rows,
                    col_widths=[1.4 * inch, 1.0 * inch, 1.2 * inch, 1.1 * inch, 0.8 * inch],
                ))
                story.append(Spacer(1, 2))

        # ── Domestic vs Import Spread ────────────────────────────
        by_lean = {}
        if trims and trims.get("items"):
            for item in trims["items"]:
                pct = item["lean_pct"]
                ff = item["fresh_frozen"]
                if pct not in by_lean:
                    by_lean[pct] = {}
                by_lean[pct][ff] = item.get("price_lb")

        # Use Aust/NZ 0-15d East Coast for spread comparison
        spread_imports = [i for i in anz_items if i.get("delivery") == "0-15d"]
        if spread_imports and by_lean:
            story.append(Paragraph("Domestic vs Import Spread (Aust/NZ EC, 0-15d)", SUBSECTION_STYLE))
            spread_rows = []
            for imp in spread_imports:
                pct_str = imp.get("pct", "")
                # Match to domestic CL
                dom_pct = f"{pct_str}%"
                dom_price = by_lean.get(dom_pct, {}).get("Fresh")
                if dom_price:
                    spread = round(dom_price - imp["price_lb"], 2)
                    signal = "Import discount" if spread > 0 else "Import premium" if spread < 0 else "Parity"
                    if abs(spread) > 0.20:
                        signal += " — significant"
                    spread_rows.append([
                        f"CL {dom_pct}",
                        _p(dom_price),
                        _p(imp["price_lb"]),
                        _chg(dom_price, imp["price_lb"]),
                        signal,
                    ])
            if spread_rows:
                story.append(_make_table(
                    ["CL", "Domestic ($/lb)", "Import ($/lb)", "Spread", "Signal"],
                    spread_rows,
                    col_widths=[0.9 * inch, 1.2 * inch, 1.2 * inch, 0.9 * inch, 1.8 * inch],
                ))

        story.append(Spacer(1, 3))
        # Import commentary
        commentary = imports.get("items", [])
        if any("America" in i.get("region", "") for i in commentary):
            story.append(Paragraph(
                "Note: South American product trading at a discount to Aust/NZ origin — "
                "some substitution reported where specifications allow.",
                NOTE_STYLE,
            ))
    else:
        story.append(Paragraph(
            "Import data not available. USDA NW_LS421 PDF could not be parsed. "
            "Fallback: update import_trimmings.csv with Steiner/broker quotes.",
            NOTE_STYLE,
        ))

    # ── Ground Beef (downstream link) ────────────────────────────
    story.append(Paragraph("Ground Beef (Downstream)", SECTION_STYLE))
    gb = data.get("ground_beef")
    pw_gb = data.get("pw_ground_beef") or {}
    py_gb = data.get("py_ground_beef") or {}
    if gb and gb.get("items"):
        header = ["Product", "Today ($/lb)", "Last Wk Avg", "WoW Chg", ly_week_label, "YoY Chg"]
        rows = []
        for item in gb["items"]:
            name = item["name"]
            today = item["price_lb"]
            pw_val = pw_gb.get(name)
            py_val = py_gb.get(name)
            rows.append([
                name,
                _p(today),
                _p(pw_val),
                _chg(today, pw_val),
                _p(py_val),
                _chg(today, py_val),
            ])
        story.append(_make_table(
            header, rows,
            col_widths=[1.6 * inch, 1.0 * inch, 1.0 * inch, 0.8 * inch, 1.0 * inch, 0.8 * inch],
        ))
        story.append(Spacer(1, 3))
        story.append(Paragraph(_grind_commentary(gb, trims), SUMMARY_STYLE))
    else:
        story.append(Paragraph("Not reported", BODY_STYLE))

    # ── Textured Beef & Blended Ground Beef ────────────────────
    story.append(Paragraph("Textured Beef & Blended Ground Beef", SECTION_STYLE))

    tb = data.get("textured_beef")
    blended = data.get("blended_gb")
    blended_last = data.get("blended_gb_last") or {}

    # Textured beef from CSV
    if tb and tb.get("items"):
        story.append(Paragraph("Textured Beef (LFTB)", SUBSECTION_STYLE))
        tb_rows = []
        for item in tb["items"]:
            tb_rows.append([
                item["name"],
                _p(item["price_lb"]),
                _p(item.get("last_wk_avg")),
                _chg(item["price_lb"], item.get("last_wk_avg")),
                _p(item.get("last_yr_avg")),
                item.get("source", ""),
            ])
        story.append(_make_table(
            ["Product", "$/lb", "Last Wk Avg", "WoW Chg", "Last Yr Avg", "Source"],
            tb_rows,
            col_widths=[2.0 * inch, 0.8 * inch, 1.0 * inch, 0.8 * inch, 1.0 * inch, 0.8 * inch],
        ))
    else:
        story.append(Paragraph(
            "Textured beef (LFTB) pricing is proprietary — update textured_beef.csv with supplier quotes. "
            "Columns: product, lean_pct, price_lb, last_wk_avg, last_yr_avg, source, date",
            NOTE_STYLE,
        ))

    # Blended Ground Beef from USDA
    story.append(Spacer(1, 4))
    story.append(Paragraph("Blended Ground Beef (USDA)", SUBSECTION_STYLE))
    if blended and blended.get("items"):
        blended_rows = []
        for item in blended["items"]:
            blended_rows.append([
                item["name"],
                _p(item["price_lb"]),
                str(item["trades"]) if item.get("trades") else "—",
            ])
        story.append(_make_table(
            ["Product", "$/lb", "Trades"],
            blended_rows,
            col_widths=[2.4 * inch, 1.2 * inch, 0.8 * inch],
        ))
    elif blended_last:
        # Show last reported with dates
        bl_rows = []
        for name, info in sorted(blended_last.items()):
            bl_rows.append([name, f"{_p(info['price_lb'])}*", info["date"]])
        story.append(_make_table(
            ["Product", "$/lb", "Last Trade Date"],
            bl_rows,
            col_widths=[2.4 * inch, 1.2 * inch, 1.2 * inch],
        ))
        story.append(Paragraph("* Last reported value — blended GB trades are infrequent.", NOTE_STYLE))
    else:
        story.append(Paragraph("No blended ground beef trades reported (last 90 days).", NOTE_STYLE))

    # ── Least Cost Formulation (LCF) ────────────────────────────
    story.append(Paragraph("Least Cost Formulation (LCF)", SECTION_STYLE))
    lcf_rows, lcf_notes = _build_lcf(data)
    if lcf_rows:
        story.append(_make_table(
            ["Target", "Optimal $/lb", "Optimal Blend", "Diversified $/lb", "Diversified Blend"],
            lcf_rows,
            col_widths=[0.6 * inch, 0.9 * inch, 2.0 * inch, 0.9 * inch, 2.0 * inch],
        ))
        story.append(Spacer(1, 3))
        for note in lcf_notes:
            story.append(Paragraph(note, NOTE_STYLE))
    else:
        story.append(Paragraph("Insufficient pricing data for LCF calculation.", NOTE_STYLE))

    # ── Trim Arbitrage / Fat Premium ────────────────────────────
    story.append(Paragraph("Trim Arbitrage / Fat Premium", SECTION_STYLE))
    arb = data.get("trim_arbitrage")
    if arb:
        story.append(Paragraph(
            f"90s: ${_p(arb['price_90'])}/lb &nbsp;|&nbsp; "
            f"50s: ${_p(arb['price_50'])}/lb &nbsp;|&nbsp; "
            f"LPV: ${_p(arb['lpv'], 4)}/lb &nbsp;|&nbsp; "
            f"Lean: ${_p(arb['lean_value'], 4)}/lb &nbsp;|&nbsp; "
            f"Fat: ${_p(arb['fat_value'], 4)}/lb"
            + (f" &nbsp;|&nbsp; 30s Prem: {_chg(arb['premium_30'], arb['premium_30']) if arb.get('premium_30') is not None else ''}"
               if arb.get('premium_30') is not None else ""),
            BODY_STYLE,
        ))
        story.append(Spacer(1, 3))

        arb_header = ["Trim", "Formula ($/lb)", "Market ($/lb)", "Spread", "Signal"]
        arb_rows = []
        for t in arb["trims"]:
            mkt = _p(t["market"], 4) if t["market"] is not None else "N/A"
            sprd = f"{t['spread']:+.4f}" if t["spread"] is not None else "—"
            sig = t["signal"] or "—"
            arb_rows.append([f"{t['cl']}CL", _p(t["formula"], 4), mkt, sprd, sig])
        story.append(_make_table(
            arb_header, arb_rows,
            col_widths=[0.8 * inch, 1.3 * inch, 1.3 * inch, 1.0 * inch, 1.2 * inch],
        ))
        story.append(Spacer(1, 3))
        story.append(Paragraph(_arb_commentary(arb), BODY_STYLE))
    else:
        story.append(Paragraph("Insufficient data (need 90CL and 50CL prices)", NOTE_STYLE))

    # ── Market Context ───────────────────────────────────────────
    story.append(Paragraph("Market Context", SECTION_STYLE))
    bb = data.get("boxed_beef")
    lc = data.get("live_cattle", [])
    corn = data.get("corn")
    ctx_items = []
    if bb:
        ctx_items.append(f"Choice Cutout: ${_p(bb.get('choice_cutout'))}/cwt ({'+' if (bb.get('choice_change') or 0) > 0 else ''}{_p(bb.get('choice_change'))})")
    if lc:
        ctx_items.append(f"LC Front Month: ${_p(lc[0]['price'])}/cwt")
    if corn:
        ctx_items.append(f"Corn: ${_p(corn['price'])}/bu")
    for c in ctx_items:
        story.append(Paragraph(f"• {c}", BULLET_STYLE))

    # ── Outlook ──────────────────────────────────────────────────
    story.append(Paragraph("Outlook", SECTION_STYLE))
    story.append(Paragraph(_build_outlook(data, pw, py), BODY_STYLE))

    doc.build(story)
    print(f"Report saved to {output_path}")
    return output_path


# ── Analytical helpers ───────────────────────────────────────────────

def _build_glance(data, ly_label):
    bullets = []
    trims = data.get("trimmings")
    pw = data.get("pw_trimmings") or {}
    py = data.get("py_trimmings") or {}

    if trims and trims.get("items"):
        fresh = {i["lean_pct"]: i["price_lb"] for i in trims["items"]
                 if i["fresh_frozen"] == "Fresh" and i.get("price_lb")}

        # 90CL
        if "90%" in fresh:
            val = fresh["90%"]
            pw_val = pw.get("Fresh_90%")
            py_val = py.get("Fresh_90%")
            wow = f" (WoW {_chg(val, pw_val)})" if pw_val else ""
            yoy = f" | YoY {_pct_chg(val, py_val)}" if py_val else ""
            bullets.append(f"Fresh 90CL: ${_p(val)}/lb{wow}{yoy}")

        # 50CL
        if "50%" in fresh:
            val = fresh["50%"]
            pw_val = pw.get("Fresh_50%")
            py_val = py.get("Fresh_50%")
            wow = f" (WoW {_chg(val, pw_val)})" if pw_val else ""
            yoy = f" | YoY {_pct_chg(val, py_val)}" if py_val else ""
            bullets.append(f"Fresh 50CL: ${_p(val)}/lb{wow}{yoy}")

        # 90/50 spread
        if "90%" in fresh and "50%" in fresh:
            spread = round(fresh["90%"] - fresh["50%"], 2)
            bullets.append(f"90/50 CL spread: ${_p(spread)}/lb — "
                           f"{'wide, lean premium elevated' if spread > 2.5 else 'narrow, lean premium compressed' if spread < 1.5 else 'in line with norms'}")

    imports = data.get("import_trimmings")
    if imports and imports.get("items"):
        # Find Aust/NZ 90CL 0-15d
        imp90 = next((i for i in imports["items"]
                      if i.get("pct") == "90" and "Aust" in i.get("region", "")
                      and i.get("delivery") == "0-15d"), None)
        if imp90:
            bullets.append(f"Import 90CL (Aust/NZ EC): ${_p(imp90['price_lb'])}/lb")
            # Dom vs import spread
            if "90%" in fresh:
                spread = round(fresh["90%"] - imp90["price_lb"], 2)
                bullets.append(f"Domestic/Import 90CL spread: ${_p(spread)}/lb — "
                               f"{'domestic premium' if spread > 0 else 'import premium'}")
        else:
            bullets.append(f"Import market: {len(imports['items'])} products via USDA NW_LS421")
    else:
        bullets.append("Import market: data unavailable")

    gb = data.get("ground_beef")
    if gb and gb.get("items"):
        gb73 = next((i for i in gb["items"] if "73%" in i["name"]), None)
        gb81 = next((i for i in gb["items"] if "81%" in i["name"]), None)
        if gb73 and gb81:
            bullets.append(f"Ground beef: 73% at ${_p(gb73['price_lb'])}/lb, 81% at ${_p(gb81['price_lb'])}/lb")

    return bullets[:5]


def _domestic_summary(by_lean, pw, py):
    parts = []
    # YoY trend
    yoy_moves = []
    for pct in ["90%", "85%", "65%", "50%"]:
        if pct in by_lean and by_lean[pct].get("Fresh"):
            today = by_lean[pct]["Fresh"]
            py_val = py.get(f"Fresh_{pct}")
            if today and py_val:
                pct_chg = ((today - py_val) / py_val) * 100
                yoy_moves.append((pct, pct_chg))

    if yoy_moves:
        avg_yoy = sum(m[1] for m in yoy_moves) / len(yoy_moves)
        if avg_yoy > 10:
            parts.append(f"Domestic trimmings running {avg_yoy:.0f}% above year-ago levels on average — "
                         "reflecting tighter cow slaughter and elevated lean demand.")
        elif avg_yoy > 0:
            parts.append(f"Trimmings modestly firmer YoY ({avg_yoy:.0f}%) — supply adequate but not burdensome.")
        else:
            parts.append(f"Trimmings softer YoY ({avg_yoy:.0f}%) — ample supply pressuring lean values.")

    # WoW direction
    wow_up = 0
    wow_down = 0
    for pct in ["90%", "85%", "65%", "50%"]:
        if pct in by_lean and by_lean[pct].get("Fresh"):
            today = by_lean[pct]["Fresh"]
            pw_val = pw.get(f"Fresh_{pct}")
            if today and pw_val:
                if today > pw_val:
                    wow_up += 1
                elif today < pw_val:
                    wow_down += 1

    if wow_up > wow_down:
        parts.append("Week-over-week direction: firmer across most lean points.")
    elif wow_down > wow_up:
        parts.append("Week-over-week direction: softer; watch for grinder pullback.")
    else:
        parts.append("Week-over-week: mixed signals across lean points.")

    return " ".join(parts)


def _build_spread_rows(by_lean, import_items):
    rows = []
    for imp in import_items:
        name = imp["name"]
        imp_price = imp["price_lb"]
        # Try to match to domestic CL
        domestic_pct = None
        for pct in ["90%", "85%", "65%", "50%"]:
            if pct.replace("%", "") in name:
                domestic_pct = pct
                break
        if domestic_pct and domestic_pct in by_lean and by_lean[domestic_pct].get("Fresh"):
            dom_price = by_lean[domestic_pct]["Fresh"]
            spread = round(dom_price - imp_price, 2)
            signal = "Import discount" if spread > 0 else "Import premium" if spread < 0 else "Parity"
            if abs(spread) > 0.20:
                signal += " — significant"
            rows.append([
                f"CL {domestic_pct}",
                _p(dom_price),
                _p(imp_price),
                _p(spread),
                signal,
            ])
    return rows


def _grind_commentary(gb, trims):
    parts = []
    gb73 = next((i for i in gb["items"] if "73%" in i["name"]), None)
    gb81 = next((i for i in gb["items"] if "81%" in i["name"]), None)

    if gb73 and gb81:
        spread = round(gb81["price_lb"] - gb73["price_lb"], 2)
        parts.append(f"73/81 ground beef spread at ${_p(spread)}/lb.")
        if spread > 0.50:
            parts.append("Wide lean premium supports demand for lower-CL trim in blending.")
        elif spread < 0.20:
            parts.append("Narrow spread limits blending incentive for cheaper fat trims.")

    if trims and trims.get("items"):
        cl50 = next((i for i in trims["items"] if i["lean_pct"] == "50%" and i["fresh_frozen"] == "Fresh"), None)
        if cl50 and cl50.get("price_lb") and gb73:
            # Rough grinder margin: GB73 - (50CL * ~0.73 blend ratio proxy)
            trim_cost = cl50["price_lb"]
            gb_val = gb73["price_lb"]
            margin_proxy = round(gb_val - trim_cost, 2)
            parts.append(f"GB73 vs 50CL spread: ${_p(margin_proxy)}/lb — "
                         f"{'healthy grinder margins' if margin_proxy > 1.5 else 'margins tightening' if margin_proxy > 0.8 else 'margins under pressure'}.")

    return " ".join(parts) if parts else "Limited ground beef data for margin analysis."


def _gather_lcf_components(data):
    """Gather all available blend components from market data."""
    components = []

    # Domestic fresh trimmings
    trims = data.get("trimmings")
    if trims and trims.get("items"):
        for item in trims["items"]:
            if item["fresh_frozen"] == "Fresh" and item.get("price_lb"):
                lean = int(item["lean_pct"].replace("%", ""))
                components.append({
                    "name": "Dom %s" % item["lean_pct"],
                    "lean": lean,
                    "price": item["price_lb"],
                    "source": "domestic",
                    "max_pct": 100,  # no cap by default
                })

    # Import trimmings (Aust/NZ EC 0-15d)
    imports = data.get("import_trimmings")
    if imports and imports.get("items"):
        seen = set()
        for item in imports["items"]:
            if "Aust" in item.get("region", "") and "WC" not in item.get("region", "") \
               and item.get("delivery") == "0-15d":
                pct = item.get("pct", "")
                if pct and pct not in seen:
                    seen.add(pct)
                    components.append({
                        "name": "Imp %s%%" % pct,
                        "lean": int(pct),
                        "price": item["price_lb"],
                        "source": "import",
                        "max_pct": 100,
                    })

    # South America imports
    if imports and imports.get("items"):
        sa_seen = set()
        for item in imports["items"]:
            if "America" in item.get("region", "") and item.get("delivery") == "0-15d":
                pct = item.get("pct", "")
                if pct and pct not in sa_seen:
                    sa_seen.add(pct)
                    components.append({
                        "name": "SA %s%%" % pct,
                        "lean": int(pct),
                        "price": item["price_lb"],
                        "source": "import_sa",
                        "max_pct": 100,
                    })

    # Textured beef from CSV
    tb = data.get("textured_beef")
    if tb and tb.get("items"):
        import csv
        csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textured_beef.csv")
        if os.path.exists(csv_path):
            try:
                with open(csv_path, "r") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        price = None
                        lean = None
                        try:
                            price = float(row.get("price_lb", "").strip())
                            lean = int(row.get("lean_pct", "").strip())
                        except (ValueError, TypeError):
                            pass
                        if price and lean:
                            components.append({
                                "name": row.get("product", "TB").strip()[:16],
                                "lean": lean,
                                "price": price,
                                "source": "textured",
                                "max_pct": 40,
                            })
            except Exception:
                pass

    components.sort(key=lambda c: c["lean"])
    return components


def _solve_lcf(components, target_cl, max_usage=None):
    """Solve N-component least-cost blend for a target lean point using LP.

    Args:
        components: List of component dicts with 'lean', 'price', 'name', 'max_pct'.
        target_cl: Target lean percentage (e.g., 73).
        max_usage: Optional global max % per component (forces multi-component blends).
                   If None, uses each component's own max_pct.

    Returns:
        Dict with blend details, or None if infeasible.
    """
    from scipy.optimize import linprog

    n = len(components)
    if n < 2:
        return None

    # Objective: minimize cost = sum(price_i * x_i)
    c = [comp["price"] for comp in components]

    # Equality constraints: sum(x_i) = 1 and sum(lean_i * x_i) = target
    A_eq = [
        [1.0] * n,                                    # weights sum to 1
        [comp["lean"] for comp in components],         # lean constraint
    ]
    b_eq = [1.0, float(target_cl)]

    # Bounds: 0 <= x_i <= max_pct/100
    bounds = []
    for comp in components:
        cap = max_usage if max_usage is not None else comp.get("max_pct", 100)
        bounds.append((0, cap / 100.0))

    result = linprog(c, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")

    if not result.success:
        return None

    # Build blend breakdown (only components with > 0.5% usage)
    blend = []
    for i, x in enumerate(result.x):
        if x > 0.005:
            blend.append({
                "name": components[i]["name"],
                "lean": components[i]["lean"],
                "price": components[i]["price"],
                "pct": round(x * 100, 1),
            })

    blend.sort(key=lambda b: -b["pct"])

    return {
        "target": target_cl,
        "cost": round(result.fun, 4),
        "blend": blend,
        "n_components": len(blend),
    }


def _build_lcf(data):
    """Build least-cost formulation tables for target lean points.

    Runs two scenarios:
    1. Unconstrained — pure cost optimization (may use only 2 components)
    2. Constrained — max 40% per component (forces diversified blends)
    """
    components = _gather_lcf_components(data)

    if len(components) < 2:
        return [], []

    targets = [73, 75, 80, 81, 85, 90]
    rows = []
    notes = []

    # Run unconstrained (optimal) and constrained (diversified) side by side
    for target in targets:
        # Unconstrained solve
        opt = _solve_lcf(components, target)
        # Constrained solve — max 40% per component to force multi-ingredient blends
        div = _solve_lcf(components, target, max_usage=40)

        if opt:
            blend_str = " + ".join(
                "%s %.0f%%" % (b["name"], b["pct"]) for b in opt["blend"]
            )
            div_cost = _p(div["cost"]) if div else "N/A"
            div_blend = ""
            if div and div["n_components"] != opt["n_components"]:
                div_blend = " + ".join(
                    "%s %.0f%%" % (b["name"], b["pct"]) for b in div["blend"]
                )

            rows.append([
                "%d%%" % target,
                "$%s" % _p(opt["cost"]),
                blend_str,
                "$%s" % div_cost if div else "N/A",
                div_blend if div_blend else blend_str,
            ])

    notes.append(
        "Optimal: unconstrained LP across all sources. "
        "Diversified: max 40% per component to force multi-ingredient blends."
    )
    notes.append("Adjust max-usage caps in textured_beef.csv (default LFTB cap: 40%).")
    notes.append("Prices FOB/delivered — adjust for freight, yield loss, and processing costs.")

    comp_str = ", ".join("%s $%s" % (c["name"], _p(c["price"])) for c in components)
    notes.append("Components: %s" % comp_str)

    return rows, notes


def _arb_commentary(arb: dict) -> str:
    parts = []
    parts.append(f"Implied lean value at ${_p(arb['lean_value'], 4)}/lb; "
                 f"fat value at ${_p(arb['fat_value'], 4)}/lb.")
    if arb.get("premium_30") is not None:
        p30 = arb["premium_30"]
        if p30 > 0.10:
            parts.append(f"30s trading ${abs(p30):.4f} RICH to formula — fat premium elevated.")
        elif p30 < -0.10:
            parts.append(f"30s trading ${abs(p30):.4f} CHEAP to formula — fat discount.")
        else:
            parts.append("30s near fair value.")
    rich = [t for t in arb["trims"] if t["signal"] == "FAT RICH"]
    cheap = [t for t in arb["trims"] if t["signal"] == "FAT CHEAP"]
    if rich:
        rich_names = ", ".join(str(t["cl"]) + "CL" for t in rich)
        parts.append("Rich: %s." % rich_names)
    if cheap:
        cheap_names = ", ".join(str(t["cl"]) + "CL" for t in cheap)
        parts.append("Cheap: %s." % cheap_names)
    if not rich and not cheap:
        parts.append("All trims near formula — no clear arb today.")
    return " ".join(parts)


def _build_outlook(data, pw, py):
    parts = []
    trims = data.get("trimmings")
    bb = data.get("boxed_beef")

    if trims and trims.get("items"):
        fresh = {i["lean_pct"]: i["price_lb"] for i in trims["items"]
                 if i["fresh_frozen"] == "Fresh" and i.get("price_lb")}

        # 90CL direction
        if "90%" in fresh:
            pw_90 = pw.get("Fresh_90%")
            if pw_90 and fresh["90%"] > pw_90:
                parts.append("Lean trim (90CL) firming — tight cow kill and strong grinder demand supportive.")
            elif pw_90 and fresh["90%"] < pw_90:
                parts.append("Lean trim (90CL) easing — watch for increased cow harvest or import arrivals.")

        # 50CL as demand proxy
        if "50%" in fresh:
            pw_50 = pw.get("Fresh_50%")
            if pw_50 and fresh["50%"] > pw_50:
                parts.append("Fat trim (50CL) gaining — grinding demand healthy.")
            elif pw_50 and fresh["50%"] < pw_50:
                parts.append("Fat trim (50CL) under pressure — may signal softer grind activity.")

    if bb and bb.get("choice_change"):
        if bb["choice_change"] < -3:
            parts.append("Weak cutout may reduce packer kill pace, tightening trim availability.")
        elif bb["choice_change"] > 3:
            parts.append("Strong cutout encourages robust kill, adding trim supply.")

    parts.append("Key watches: weekly grind volumes, import vessel arrivals, cow slaughter pace, and retail feature activity on ground beef.")

    return " ".join(parts)


def main():
    parser = argparse.ArgumentParser(description="Generate TGFC Boneless Beef Trimmings Report PDF")
    parser.add_argument("--open", action="store_true", help="Open PDF after generation")
    parser.add_argument("--output", type=str, default=None, help="Custom output path")
    args = parser.parse_args()

    report_date, _ = get_report_date()
    date_tag = report_date.strftime("%Y-%m-%d")

    os.makedirs("reports", exist_ok=True)
    output_path = args.output or f"reports/TGFC_Trimmings_Report_{date_tag}.pdf"

    build_pdf(output_path)

    if args.open:
        subprocess.run(["open", output_path])


if __name__ == "__main__":
    main()
