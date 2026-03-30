"""Generate formatted beef market report from fetched data."""

from config import get_report_date
from trim_service import build_trim_arbitrage


def _fmt(val, decimals=2, prefix="$", suffix=""):
    if val is None:
        return "Not reported"
    sign = "+" if val > 0 else ""
    return f"{prefix}{val:,.{decimals}f}{suffix}" if prefix else f"{sign}{val:,.{decimals}f}{suffix}"


def _chg(val, decimals=2):
    if val is None:
        return "unch"
    sign = "+" if val > 0 else ""
    return f"{sign}{val:,.{decimals}f}"


def _trend_word(change):
    if change is None:
        return ""
    if change > 1.5:
        return "Firm"
    elif change > 0.25:
        return "Steady-firm"
    elif change > -0.25:
        return "Steady"
    elif change > -1.5:
        return "Steady-weak"
    else:
        return "Weak"


def generate_report(data: dict) -> str:
    """Build the full markdown report."""
    report_date, is_weekend = get_report_date()
    date_str = report_date.strftime("%A, %B %-d, %Y")

    lines = []

    # Header
    lines.append(f"# U.S. Beef Market Report — {date_str}")
    if is_weekend:
        lines.append(f"\n*Market closed — reporting last available data from Friday {date_str}*")
    lines.append("")

    # ── 1. Executive Summary ──
    lines.append("## 1. Executive Summary")
    lines.append("")
    summary_bullets = _build_executive_summary(data)
    for b in summary_bullets:
        lines.append(f"- {b}")
    lines.append("")

    # ── 2. Futures Market Snapshot ──
    lines.append("## 2. Futures Market Snapshot")
    lines.append("")

    lc = data.get("live_cattle", [])
    fc = data.get("feeder_cattle", [])

    lines.append("**Live Cattle (LC)**")
    if lc:
        for c in lc:
            trend = _trend_word(c.get("change"))
            lines.append(f"- {c['ticker']}: {_fmt(c['price'])}/cwt ({_chg(c['change'])}) — {trend}")
    else:
        lines.append("- Not reported")

    lines.append("")
    lines.append("**Feeder Cattle (FC)**")
    if fc:
        for c in fc:
            trend = _trend_word(c.get("change"))
            lines.append(f"- {c['ticker']}: {_fmt(c['price'])}/cwt ({_chg(c['change'])}) — {trend}")
    else:
        lines.append("- Not reported")
    lines.append("")

    # ── 3. Cash Cattle Market ──
    lines.append("## 3. Cash Cattle Market")
    lines.append("")
    cash = data.get("cash_cattle")
    if cash:
        if cash.get("weekly_avg"):
            lines.append(f"- 5-Area Weighted Avg: {_fmt(cash['weekly_avg'])}/cwt")
            if cash.get("weekly_change"):
                lines.append(f"- Week-over-week: {_chg(cash['weekly_change'])}")
        if cash.get("avg_live"):
            lines.append(f"- Daily Live Avg: {_fmt(cash['avg_live'])}/cwt")
        if cash.get("avg_dressed"):
            lines.append(f"- Daily Dressed Avg: {_fmt(cash['avg_dressed'])}/cwt")
        if cash.get("head_count"):
            lines.append(f"- Reported head count: {int(cash['head_count']):,}")
        lines.append(f"- *Data as of {cash.get('weekly_date') or cash.get('date', 'N/A')}*")
    else:
        lines.append("- Not reported — cash trade may not have developed yet this week")
    lines.append("")

    # ── 4. Boxed Beef Summary ──
    lines.append("## 4. Boxed Beef Summary")
    lines.append("")
    bb = data.get("boxed_beef")
    if bb:
        lines.append(f"- **Choice Cutout:** {_fmt(bb.get('choice_cutout'))}/cwt ({_chg(bb.get('choice_change'))})")
        lines.append(f"- **Select Cutout:** {_fmt(bb.get('select_cutout'))}/cwt ({_chg(bb.get('select_change'))})")
        if bb.get("cs_spread") is not None:
            lines.append(f"- **Choice-Select Spread:** {_fmt(bb['cs_spread'])}/cwt")
        if bb.get("total_loads") is not None:
            lines.append(f"- **Total Loads:** {bb['total_loads']:.1f}")
            if bb.get("choice_loads"):
                lines.append(f"  - Choice: {bb['choice_loads']:.1f} | Select: {bb.get('select_loads', 0):.1f}")
        lines.append(f"- *Data as of {bb.get('date', 'N/A')}*")
        lines.append("")
        lines.append(_interpret_boxed_beef(bb))
    else:
        lines.append("- Not reported")
    lines.append("")

    # ── 5. Slaughter & Production ──
    lines.append("## 5. Slaughter & Production")
    lines.append("")
    sl = data.get("slaughter")
    if sl and sl.get("head_count"):
        lines.append(f"- Reported negotiated head count: {sl['head_count']:,}")
        lines.append(f"  *(Negotiated trade only — total fed slaughter significantly higher; USDA est. slaughter is PDF-only)*")
        lines.append(f"- *Data as of {sl.get('date', 'N/A')}*")
    else:
        lines.append("- Daily slaughter estimate: Not reported (PDF-only release)")
    lines.append("")

    # ── 6. Feed & Input Costs ──
    lines.append("## 6. Feed & Input Costs")
    lines.append("")
    corn = data.get("corn")
    if corn:
        lines.append(f"- **Corn (front month):** {_fmt(corn['price'])}/bu ({_chg(corn.get('change'))})")
        lines.append(_interpret_corn(corn, fc))
    else:
        lines.append("- Corn futures: Not reported")

    diesel = data.get("diesel")
    if diesel:
        lines.append(f"- **Diesel (U.S. avg):** {_fmt(diesel['price'], 3)}/gal ({_chg(diesel.get('change'), 3)})")
    lines.append("")

    # ── 7. Trade & Demand Signals ──
    lines.append("## 7. Trade & Demand Signals")
    lines.append("")
    lines.append("- Weekly export sales: Not reported (check USDA-FAS Thursday release)")
    lines.append(_interpret_demand(data))
    lines.append("")

    # ── 8. Trim Arbitrage / Fat Premium ──
    lines.append("## 8. Trim Arbitrage / Fat Premium")
    lines.append("")
    arb = build_trim_arbitrage(data)
    if arb:
        lines.append(f"- **90s:** {_fmt(arb['price_90'])}/lb")
        lines.append(f"- **50s:** {_fmt(arb['price_50'])}/lb")
        lines.append(f"- **Lean Point Value:** {_fmt(arb['lpv'], 4)}/lb")
        lines.append(f"- **Implied Lean Value (100%):** {_fmt(arb['lean_value'], 4)}/lb")
        lines.append(f"- **Implied Fat Value (0%):** {_fmt(arb['fat_value'], 4)}/lb")
        if arb.get("premium_30") is not None:
            lines.append(f"- **30s Premium:** {_chg(arb['premium_30'], 4)}/lb vs formula")
        lines.append("")
        lines.append(f"{'Trim':<6} {'Formula':>10} {'Market':>10} {'Spread':>10} {'Signal':>12}")
        lines.append(f"{'─'*6} {'─'*10} {'─'*10} {'─'*10} {'─'*12}")
        for t in arb["trims"]:
            formula = f"${t['formula']:.4f}"
            market = f"${t['market']:.4f}" if t["market"] is not None else "N/A"
            spread = f"{t['spread']:+.4f}" if t["spread"] is not None else "—"
            signal = t["signal"] or "—"
            lines.append(f"{t['cl']:>4}CL {formula:>10} {market:>10} {spread:>10} {signal:>12}")
        lines.append("")
        lines.append(_trim_arbitrage_commentary(arb))
    else:
        lines.append("- Insufficient data (need 90CL and 50CL prices)")
    lines.append("")

    # ── 9. Market Interpretation ──
    lines.append("## 9. Market Interpretation")
    lines.append("")
    lines.append(_build_interpretation(data))
    lines.append("")

    # ── 10. Forward-Looking Signals ──
    lines.append("## 10. Forward-Looking Signals")
    lines.append("")
    lines.append(_build_forward_look(data))
    lines.append("")

    return "\n".join(lines)


# ── Analytical helpers ───────────────────────────────────────────────

def _build_executive_summary(data: dict) -> list[str]:
    bullets = []
    bb = data.get("boxed_beef")
    lc = data.get("live_cattle", [])
    fc = data.get("feeder_cattle", [])
    cash = data.get("cash_cattle")

    # Futures direction
    if lc:
        front = lc[0]
        chg = front.get("change")
        if chg is not None:
            direction = "higher" if chg > 0 else "lower" if chg < 0 else "unchanged"
            bullets.append(f"Live cattle futures settled {direction} ({_chg(chg)}) at {_fmt(front['price'])}/cwt")

    # Boxed beef
    if bb and bb.get("choice_cutout"):
        chg = bb.get("choice_change")
        direction = "firmed" if chg and chg > 0 else "softened" if chg and chg < 0 else "held steady"
        bullets.append(f"Choice cutout {direction} at {_fmt(bb['choice_cutout'])}/cwt")

    # Cash cattle
    if cash and cash.get("weekly_avg"):
        bullets.append(f"Cash cattle 5-area avg at {_fmt(cash['weekly_avg'])}/cwt")

    # Spread / notable
    if bb and bb.get("cs_spread") is not None:
        spread = bb["cs_spread"]
        if spread < 0:
            bullets.append(f"**Inverted Choice-Select spread ({_fmt(spread)})** — anomalous; Select trading above Choice")
        elif abs(spread) < 5:
            bullets.append(f"Tight Choice-Select spread ({_fmt(spread)}) signals limited quality premium")
        elif spread > 20:
            bullets.append(f"Wide Choice-Select spread ({_fmt(spread)}) — strong quality demand")

    # Bias
    bias = _assess_bias(data)
    bullets.append(f"**Directional bias: {bias}**")

    return bullets[:5]


def _assess_bias(data: dict) -> str:
    score = 0
    lc = data.get("live_cattle", [])
    bb = data.get("boxed_beef")
    if lc and lc[0].get("change"):
        score += 1 if lc[0]["change"] > 0 else -1
    if bb:
        if bb.get("choice_change") and bb["choice_change"] > 0:
            score += 1
        elif bb.get("choice_change") and bb["choice_change"] < 0:
            score -= 1
    if score >= 2:
        return "Bullish"
    elif score <= -2:
        return "Bearish"
    elif score > 0:
        return "Cautiously Bullish"
    elif score < 0:
        return "Cautiously Bearish"
    return "Neutral"


def _interpret_boxed_beef(bb: dict) -> str:
    loads = bb.get("total_loads")
    chg = bb.get("choice_change")
    if loads and loads < 80:
        return "Light load count suggests tepid packer offerings or limited buyer interest."
    elif loads and loads > 150:
        return "Heavy load count — packers moving product aggressively."
    if chg and chg > 3:
        return "Strong cutout gains point to robust wholesale demand."
    elif chg and chg < -3:
        return "Cutout under pressure — retailers may be resisting higher prices."
    return "Wholesale activity in line with seasonal norms."


def _interpret_corn(corn: dict, fc: list) -> str:
    price = corn.get("price", 0)
    chg = corn.get("change")
    msg = ""
    if price and price > 500:
        msg = "\n- Elevated corn prices continue to pressure feeder margins and limit replacement demand."
    elif price and price < 400:
        msg = "\n- Sub-$4 corn supportive of feeder values and feedlot profitability."
    else:
        msg = "\n- Corn in mid-range; feed costs a neutral factor for now."

    if chg and abs(chg) > 10:
        direction = "spike" if chg > 0 else "drop"
        msg += f" Notable corn {direction} today worth monitoring."
    return msg


def _interpret_demand(data: dict) -> str:
    bb = data.get("boxed_beef")
    if bb and bb.get("total_loads") and bb["total_loads"] > 130:
        return "- Elevated boxed beef movement suggests solid downstream pull-through."
    elif bb and bb.get("choice_change") and bb["choice_change"] > 0:
        return "- Positive cutout movement suggests adequate retail/foodservice demand."
    return "- Demand signals mixed; watching for weekly grind and export data for clarity."


def _build_interpretation(data: dict) -> str:
    parts = []
    lc = data.get("live_cattle", [])
    bb = data.get("boxed_beef")
    cash = data.get("cash_cattle")

    # Futures vs cash divergence
    if lc and cash and cash.get("weekly_avg"):
        futures_price = lc[0]["price"]
        cash_price = cash["weekly_avg"]
        gap = futures_price - cash_price
        if abs(gap) > 5:
            direction = "premium" if gap > 0 else "discount"
            parts.append(
                f"Futures trading at a {_fmt(abs(gap))} {direction} to cash — "
                f"{'market pricing in tighter supply ahead' if gap > 0 else 'suggests near-term cash weakness'}."
            )

    # Packer margins
    if bb and bb.get("choice_cutout") and cash and cash.get("weekly_avg"):
        cutout = bb["choice_cutout"]
        # Rough packer margin proxy: cutout * 0.63 (yield) vs cash
        implied = cutout * 0.63
        cash_val = cash.get("avg_dressed") or cash.get("weekly_avg", 0)
        if cash_val and implied > cash_val * 1.05:
            parts.append("Packer margins appear constructive — cutout strength outpacing cattle costs.")
        elif cash_val and implied < cash_val * 0.95:
            parts.append("Packer margins under pressure — cattle costs compressing kill margins.")

    # Pricing power
    if bb and bb.get("choice_change") and bb["choice_change"] > 0 and cash and cash.get("weekly_change") and cash["weekly_change"] > 0:
        parts.append("Pricing power tilted toward cattle feeders — both cash and cutout moving higher.")
    elif bb and bb.get("choice_change") and bb["choice_change"] < 0:
        parts.append("Packers gaining leverage as cutout weakens — may push back harder on cash bids.")

    if not parts:
        parts.append("Market in a holding pattern. Watch for cash trade development and cutout direction for next directional catalyst.")

    return "\n".join(f"- {p}" for p in parts)


def _trim_arbitrage_commentary(arb: dict) -> str:
    """Generate commentary on the trim arbitrage results."""
    parts = []

    # Lean/fat value context
    parts.append(f"Implied lean value at {_fmt(arb['lean_value'], 4)}/lb; "
                 f"fat value at {_fmt(arb['fat_value'], 4)}/lb.")

    # 30s premium
    if arb.get("premium_30") is not None:
        p30 = arb["premium_30"]
        if p30 > 0.10:
            parts.append(f"30s trading {_fmt(abs(p30), 4)} RICH to formula — "
                         "fat premium elevated, pet food/rendering demand strong or trim supply tight.")
        elif p30 < -0.10:
            parts.append(f"30s trading {_fmt(abs(p30), 4)} CHEAP to formula — "
                         "fat discount signals weak tallow/rendering demand.")
        else:
            parts.append("30s near fair value to formula.")

    # Scan for rich/cheap trims
    rich = [t for t in arb["trims"] if t["signal"] == "FAT RICH"]
    cheap = [t for t in arb["trims"] if t["signal"] == "FAT CHEAP"]

    if rich:
        names = ", ".join(f"{t['cl']}CL" for t in rich)
        parts.append(f"Rich to formula: {names} — consider selling/reducing coverage.")
    if cheap:
        names = ", ".join(f"{t['cl']}CL" for t in cheap)
        parts.append(f"Cheap to formula: {names} — buying opportunity vs formula value.")

    if not rich and not cheap:
        parts.append("All trims pricing near formula — no clear arbitrage today.")

    return " ".join(parts)


def _build_forward_look(data: dict) -> str:
    items = [
        "**Watch list for next 1–5 trading days:**",
    ]
    watch = []
    watch.append("Cash cattle trade development — volume and price direction will set tone")
    watch.append("Boxed beef cutout trajectory — key for packer margin/bid calculus")

    corn = data.get("corn")
    if corn and corn.get("price") and corn["price"] > 475:
        watch.append("Corn volatility — any further rally pressures feeder placement economics")

    watch.append("USDA weekly export sales (Thursday) — beef demand from Asia critical")
    watch.append("Macro: consumer confidence / retail sales data for demand destruction signals")

    items.extend(f"- {w}" for w in watch)

    items.append("")
    items.append("**Key risks:** Weather disruptions in Southern Plains, unexpected feed cost spikes, "
                 "potential demand destruction from macro headwinds, any trade policy shifts affecting beef exports.")

    return "\n".join(items)
