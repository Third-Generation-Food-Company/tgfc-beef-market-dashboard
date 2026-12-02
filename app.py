import os
import base64

import streamlit as st
import pandas as pd
from scipy.optimize import linprog

from data_fetcher import fetch_all_market_data, normalize_trim_prices
from trim_service import build_trim_arbitrage_section, build_import_arbitrage_section

st.set_page_config(
    page_title="TGFC LCF Calculator and Beef Arbitrage Dashboard",
    page_icon="tgfc_logo.png",
    layout="wide",
)

# ── Password Gate ──────────────────────────────────────────────────

try:
    APP_PASSWORD = st.secrets["APP_PASSWORD"]
except (KeyError, FileNotFoundError):
    APP_PASSWORD = os.environ.get("APP_PASSWORD", "")

if APP_PASSWORD:
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False

    if not st.session_state.authenticated:
        st.title("TGFC Beef Market Dashboard")
        pw = st.text_input("Enter password to continue:", type="password")
        if pw:
            if pw == APP_PASSWORD:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Incorrect password.")
        st.stop()

# ── TGFC Brand CSS ──────────────────────────────────────────────────

st.markdown("""
<style>
    header[data-testid="stHeader"] {
        background: linear-gradient(135deg, #2c5282, #1a365d);
    }
    div[data-testid="stMetric"] {
        background: #f7fafc;
        border: 1px solid #e2e8f0;
        border-left: 4px solid #2c5282;
        border-radius: 6px;
        padding: 12px 16px;
    }
    div[data-testid="stMetric"] label {
        color: #666666 !important;
        font-size: 0.85rem !important;
    }
    div[data-testid="stMetric"] div[data-testid="stMetricValue"] {
        color: #1a365d !important;
        font-weight: 700 !important;
    }
    h1 { color: #1a365d !important; }
    h2, h3 { color: #2c5282 !important; }
    hr { border-color: #e2e8f0 !important; }
    .tgfc-footer {
        text-align: center;
        color: #888888;
        font-size: 0.75rem;
        padding: 20px 0 10px 0;
        border-top: 1px solid #e2e8f0;
        margin-top: 40px;
    }
    .col-header {
        text-align: center;
        font-weight: 700;
        font-size: 1.1rem;
        padding: 8px;
        border-radius: 6px;
        margin-bottom: 8px;
    }
    .usda-header {
        background: #edf2f7;
        color: #2c5282;
        border: 1px solid #cbd5e0;
    }
    .actual-header {
        background: #2c5282;
        color: #ffffff;
        border: 1px solid #1a365d;
    }
    .divider-col {
        border-left: 3px solid #2c5282;
        min-height: 100%;
    }
</style>
""", unsafe_allow_html=True)

# ── Logo + Title ────────────────────────────────────────────────────

logo_path = os.path.join(os.path.dirname(__file__), "tgfc_logo.png")
if os.path.exists(logo_path):
    with open(logo_path, "rb") as f:
        logo_b64 = base64.b64encode(f.read()).decode()
    st.markdown(
        '<div style="text-align: center; padding: 10px 0 5px 0;">'
        '<img src="data:image/png;base64,%s" width="270" style="margin-bottom: 4px;">'
        '<h1 style="margin: 0; font-size: 1.8rem; color: #1a365d !important;'
        '           font-family: Georgia, serif; font-style: italic;">'
        'Third Generation Food Company'
        '</h1>'
        '<p style="color: #666666; margin: 0; font-size: 1.09rem;">'
        'LCF Calculator and Beef Arbitrage Dashboard'
        '</p>'
        '</div>' % logo_b64,
        unsafe_allow_html=True,
    )
else:
    st.title("TGFC LCF Calculator and Beef Arbitrage Dashboard")

# ── Fetch Data ──────────────────────────────────────────────────────

@st.cache_data(ttl=3600, show_spinner="Loading market data...")
def load_market_data():
    """Fetch all market data, re-fetching at most once an hour."""
    return normalize_trim_prices(fetch_all_market_data())


data = load_market_data()
if not data.get("trim_prices"):
    # Don't hold an empty USDA result for an hour; try again on the next load.
    load_market_data.clear()
    st.warning("USDA trimmings prices didn't load this time. Refresh the page in a minute to try again.")
_t = data.get("trimmings") or {}
print("Trimmings: %s, fresh prices %s" % (_t.get("date"), data.get("trim_prices")), flush=True)
trim_data = build_trim_arbitrage_section(data)

# ── Trim Arbitrage Section — Domestic vs Import ─────────────────────

import_data = build_import_arbitrage_section(data)

if trim_data or import_data:
    st.markdown("---")
    arb_left, arb_right = st.columns([1, 1])

    # ── Domestic ──
    with arb_left:
        st.markdown(
            '<div class="col-header usda-header">Domestic Trim Arbitrage</div>',
            unsafe_allow_html=True,
        )
        if trim_data:
            dc1, dc2, dc3 = st.columns(3)
            dc1.metric("90s", "$%.4f" % trim_data["price_90"])
            dc2.metric("50s", "$%.4f" % trim_data["price_50"])
            dc3.metric("LPV", "$%.4f" % trim_data["lean_point_value"])

            dc4, dc5 = st.columns(2)
            dc4.metric("Lean Value", "$%.4f" % trim_data["lean_value"])
            dc5.metric("Fat Intercept", "$%.4f" % trim_data["fat_value"])

            if trim_data["fat_value"] < 0:
                st.markdown(
                    '<div style="background: #edf2f7; color: #2c5282; padding: 8px 14px; '
                    'border: 1px solid #cbd5e0; border-radius: 6px; font-size: 0.85rem; margin: 4px 0 8px 0;">'
                    'Negative fat value — wide 90s/50s spread. Use as relative signal only.'
                    '</div>',
                    unsafe_allow_html=True,
                )

            df_dom = pd.DataFrame(trim_data["rows"])
            df_dom["trim"] = df_dom["trim"].astype(str) + "CL"
            df_dom.columns = ["Trim", "Formula", "Market", "Spread", "Signal"]
            st.dataframe(
                df_dom.style.map(
                    lambda v: "color: #e53e3e; font-weight: bold" if v == "FAT RICH"
                    else ("color: #48bb78; font-weight: bold" if v == "FAT CHEAP" else ""),
                    subset=["Signal"],
                ),
                use_container_width=True,
                hide_index=True,
            )
            # Notes
            dom_available = [r["trim"] for r in trim_data["rows"] if r["market"] is not None]
            dom_missing = [r["trim"] for r in trim_data["rows"] if r["market"] is None]
            if dom_missing:
                missing_str = ", ".join(str(t) for t in dom_missing)
                st.caption("No domestic trades reported: %sCL" % missing_str.replace("CL", ""))
            _tr = data.get("trimmings") or {}
            _older = [
                "%sCL %s/%s" % (i["lean_pct"].rstrip("%"), i["date"][5:7], i["date"][8:10])
                for i in _tr.get("items", [])
                if i.get("fresh_frozen") == "Fresh" and i.get("date") and _tr.get("date")
                and i["date"] != _tr["date"]
            ]
            if _older:
                st.caption("Last quote used (no trade in the latest report): %s" % ", ".join(sorted(_older)))
        else:
            st.info("Need domestic 90CL and 50CL.")

    # ── Import ──
    with arb_right:
        st.markdown(
            '<div class="col-header actual-header">Import Trim Arbitrage</div>',
            unsafe_allow_html=True,
        )
        if import_data:
            ic1, ic2, ic3 = st.columns(3)
            ic1.metric("90s", "$%.4f" % import_data["price_90"])
            ic2.metric("50s", "$%.4f" % import_data["price_50"])
            ic3.metric("LPV", "$%.4f" % import_data["lean_point_value"])

            ic4, ic5 = st.columns(2)
            ic4.metric("Lean Value", "$%.4f" % import_data["lean_value"])
            ic5.metric("Fat Intercept", "$%.4f" % import_data["fat_value"])

            if import_data["fat_value"] < 0:
                st.markdown(
                    '<div style="background: #2c5282; color: #ffffff; padding: 8px 14px; '
                    'border: 1px solid #1a365d; border-radius: 6px; font-size: 0.85rem; margin: 4px 0 8px 0;">'
                    'Negative fat value — wide 90s/50s spread. Use as relative signal only.'
                    '</div>',
                    unsafe_allow_html=True,
                )

            df_imp = pd.DataFrame(import_data["rows"])
            df_imp["trim"] = df_imp["trim"].astype(str) + "CL"
            df_imp.columns = ["Trim", "Formula", "Market", "Spread", "Signal"]
            st.dataframe(
                df_imp.style.map(
                    lambda v: "color: #e53e3e; font-weight: bold" if v == "FAT RICH"
                    else ("color: #48bb78; font-weight: bold" if v == "FAT CHEAP" else ""),
                    subset=["Signal"],
                ),
                use_container_width=True,
                hide_index=True,
            )
            # Notes
            imp_available = [r["trim"] for r in import_data["rows"] if r["market"] is not None]
            imp_missing = [r["trim"] for r in import_data["rows"] if r["market"] is None]
            notes = []
            if imp_missing:
                missing_str = ", ".join(str(t) for t in imp_missing)
                notes.append("No import trades: %sCL" % missing_str.replace("CL", ""))
            # Check if 50CL is from domestic
            imp_raw = data.get("import_trimmings")
            has_imp_50 = False
            if imp_raw and imp_raw.get("items"):
                for item in imp_raw["items"]:
                    if item.get("pct") == "50":
                        has_imp_50 = True
                        break
            if not has_imp_50:
                notes.append("50CL anchor: domestic (no import 50CL reported)")
            if notes:
                st.caption(" | ".join(notes))
        else:
            st.info("Need import 90CL pricing.")

    # Key signals from both
    all_signals = []
    for label, arb in [("Dom", trim_data), ("Imp", import_data)]:
        if not arb:
            continue
        for row in arb["rows"]:
            if row["spread"] is not None and abs(row["spread"]) > 0.25:
                side = "CHEAP" if row["spread"] < 0 else "RICH"
                color = "#48bb78" if side == "CHEAP" else "#e53e3e"
                all_signals.append(
                    '<span style="color:%s; font-weight:bold;">%s %dCL $%.2f %s</span>'
                    % (color, label, row["trim"], abs(row["spread"]), side)
                )
    if all_signals:
        st.markdown("Key Signals: " + " | ".join(all_signals), unsafe_allow_html=True)
else:
    st.info("Trim arbitrage requires 90CL and 50CL. Use the LCF calculator below with any components.")

# ── LCF Calculator ──────────────────────────────────────────────────

st.markdown("---")
st.markdown('<h2 style="color: #2c5282;">Least Cost Formulation (LCF) Calculator</h2>', unsafe_allow_html=True)
st.markdown(
    "**USDA Market** prices are pre-filled from today's data. "
    "Enter your **Actual** purchase prices on the right. "
    "The solver runs both side by side so you can see how your buys compare to market."
)

# Pull live domestic and import prices separately
dom_prices = {}
imp_prices = {}

dom_dates = {}  # CL -> "MM/DD" for quotes older than the latest report

trims_data = data.get("trimmings")
if trims_data and trims_data.get("items"):
    latest = trims_data.get("date")
    for item in trims_data["items"]:
        if item.get("fresh_frozen") == "Fresh" and item.get("price_lb"):
            cl = int(item["lean_pct"].replace("%", ""))
            dom_prices[cl] = item["price_lb"]
            qd = item.get("date")
            if qd and latest and qd != latest:
                dom_dates[cl] = "%s/%s" % (qd[5:7], qd[8:10])

imports = data.get("import_trimmings")
if imports and imports.get("items"):
    # Aust/NZ East Coast 0-15d
    seen = set()
    for item in imports["items"]:
        if "Aust" in item.get("region", "") and "WC" not in item.get("region", "") \
           and item.get("delivery") == "0-15d":
            pct = item.get("pct", "")
            if pct and pct not in seen:
                seen.add(pct)
                imp_prices[int(pct)] = item["price_lb"]
    # South America 0-15d
    sa_seen = set()
    for item in imports["items"]:
        if "America" in item.get("region", "") and item.get("delivery") == "0-15d":
            pct = item.get("pct", "")
            if pct and pct not in sa_seen:
                sa_seen.add(pct)
                key = int(pct)
                # Only use SA if cheaper than Aust/NZ
                if key not in imp_prices or item["price_lb"] < imp_prices[key]:
                    imp_prices[key] = item["price_lb"]

ALL_CLS = [30, 42, 50, 65, 72, 73, 75, 80, 81, 85, 90, 95]
LFTB_CL = 95  # separate manual input

SHORT = {
    30: "30CL", 42: "42CL", 50: "50CL", 65: "65CL",
    72: "72CL", 73: "73CL", 75: "75CL", 80: "80CL",
    81: "81CL", 85: "85CL", 90: "90CL", 95: "95CL (Bull)",
}

# ── Two-column price grid: USDA Market | Actual ─────────────────────

left_col, right_col = st.columns([1, 1])

with left_col:
    st.markdown(
        '<div class="col-header usda-header">USDA Market Prices</div>',
        unsafe_allow_html=True,
    )

with right_col:
    st.markdown(
        '<div class="col-header actual-header">Actual Purchase Prices</div>',
        unsafe_allow_html=True,
    )

usda_prices = {}
actual_prices = {}

# Each CL gets a Domestic + Import input on each side
for row_start in range(0, len(ALL_CLS), 3):
    row_cls = ALL_CLS[row_start:row_start + 3]

    # ── USDA side: Domestic | Import per CL ──
    usda_sub = left_col.columns(len(row_cls) * 2)
    for j, cl in enumerate(row_cls):
        # Domestic
        dom_default = dom_prices.get(cl, 0.0)
        dom_tag = " *" if cl in dom_prices else ""
        if cl in dom_dates:
            dom_tag += " (%s)" % dom_dates[cl]
        d_key = "usda_dom_%d" % cl
        usda_dom = usda_sub[j * 2].number_input(
            "%s Dom%s" % (SHORT[cl], dom_tag),
            min_value=0.0, max_value=20.0,
            value=round(dom_default, 4),
            step=0.01, format="%.4f",
            key=d_key,
        )
        # Import
        imp_default = imp_prices.get(cl, 0.0)
        imp_tag = " *" if cl in imp_prices else ""
        i_key = "usda_imp_%d" % cl
        usda_imp = usda_sub[j * 2 + 1].number_input(
            "%s Imp%s" % (SHORT[cl], imp_tag),
            min_value=0.0, max_value=20.0,
            value=round(imp_default, 4),
            step=0.01, format="%.4f",
            key=i_key,
        )
        # Store both as separate components for solver
        if usda_dom > 0:
            usda_prices["D%d" % cl] = {"name": "%s Dom" % SHORT[cl], "lean": cl, "price": usda_dom}
        if usda_imp > 0:
            usda_prices["I%d" % cl] = {"name": "%s Imp" % SHORT[cl], "lean": cl, "price": usda_imp}

    # ── Actual side: Domestic | Import per CL ──
    act_sub = right_col.columns(len(row_cls) * 2)
    for j, cl in enumerate(row_cls):
        act_dom = act_sub[j * 2].number_input(
            "%s Dom" % SHORT[cl],
            min_value=0.0, max_value=20.0,
            value=0.0,
            step=0.01, format="%.4f",
            key="act_dom_%d" % cl,
        )
        act_imp = act_sub[j * 2 + 1].number_input(
            "%s Imp" % SHORT[cl],
            min_value=0.0, max_value=20.0,
            value=0.0,
            step=0.01, format="%.4f",
            key="act_imp_%d" % cl,
        )
        if act_dom > 0:
            actual_prices["D%d" % cl] = {"name": "%s Dom" % SHORT[cl], "lean": cl, "price": act_dom}
        if act_imp > 0:
            actual_prices["I%d" % cl] = {"name": "%s Imp" % SHORT[cl], "lean": cl, "price": act_imp}

left_col.caption("* = pre-filled from USDA/import data. Dom = Domestic, Imp = Imported")
if dom_dates:
    left_col.caption(
        "No USDA trades in the latest report (%s/%s) for some lean points; "
        "using their last quote, dated in brackets." % (trims_data["date"][5:7], trims_data["date"][8:10])
    )
right_col.caption("Enter your actual domestic and import purchase prices")

# ── LFTB (manual input, not USDA reported) ───────────────────────────

st.markdown("---")
st.markdown(
    '<p style="color: #1a365d; font-weight: 700; font-size: 0.95rem; margin-bottom: 4px;">'
    'LFTB / Textured Beef (not USDA reported — enter supplier quotes)'
    '</p>',
    unsafe_allow_html=True,
)

lftb_left, lftb_div, lftb_right = st.columns([10, 1, 10])

with lftb_left:
    lc1, lc2 = st.columns(2)
    usda_lftb = lc1.number_input(
        "LFTB (95CL) Market Est.",
        min_value=0.0, max_value=20.0, value=0.0,
        step=0.01, format="%.4f", key="usda_lftb",
    )
    usda_lftb_lean = lc2.number_input(
        "LFTB Lean %",
        min_value=50, max_value=99, value=95,
        step=1, key="usda_lftb_lean",
    )

with lftb_right:
    rc1, rc2 = st.columns(2)
    actual_lftb = rc1.number_input(
        "LFTB (95CL) Actual",
        min_value=0.0, max_value=20.0, value=0.0,
        step=0.01, format="%.4f", key="act_lftb",
    )
    actual_lftb_lean = rc2.number_input(
        "LFTB Lean %",
        min_value=50, max_value=99, value=95,
        step=1, key="act_lftb_lean",
    )

if usda_lftb > 0:
    usda_prices["LFTB"] = {"name": "LFTB", "lean": usda_lftb_lean, "price": usda_lftb}
if actual_lftb > 0:
    actual_prices["LFTB"] = {"name": "LFTB", "lean": actual_lftb_lean, "price": actual_lftb}

st.markdown("---")

# ── Controls ────────────────────────────────────────────────────────

target_col, cap_col, _ = st.columns([1, 1, 2])
target_cl = target_col.number_input(
    "Target CL %", min_value=1, max_value=99, value=73, step=1,
)
max_usage = cap_col.slider(
    "Max % per component", min_value=10, max_value=100, value=50, step=5,
    help="100% = unconstrained. Lower = forces diversified blends.",
)


def solve_lcf(prices, target, cap):
    """Run LP solver on a price dict. Returns (cost, blend_list, components).

    prices: dict of {key: {"name": str, "lean": int, "price": float}}
    """
    components = []
    for key in sorted(prices.keys()):
        comp = prices[key]
        components.append({"name": comp["name"], "lean": comp["lean"], "price": comp["price"]})

    if len(components) == 0:
        return None, None, []

    if len(components) == 1:
        c = components[0]
        if c["lean"] == target:
            return c["price"], [{"Component": c["name"], "CL": c["lean"],
                                 "Price": c["price"], "Blend %": 100.0,
                                 "Cost Contribution": c["price"]}], components
        return None, None, components

    n = len(components)
    c_obj = [c["price"] for c in components]
    A_eq = [[1.0] * n, [float(c["lean"]) for c in components]]
    b_eq = [1.0, float(target)]
    bounds = [(0, cap / 100.0) for _ in components]

    result = linprog(c_obj, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
    if not result.success:
        return None, None, components

    blend = []
    for i, x in enumerate(result.x):
        if x > 0.005:
            blend.append({
                "Component": components[i]["name"],
                "CL": components[i]["lean"],
                "Price": components[i]["price"],
                "Blend %": round(x * 100, 1),
                "Cost Contribution": round(x * components[i]["price"], 4),
            })
    blend.sort(key=lambda b: -b["Blend %"])
    return round(result.fun, 4), blend, components


# ── Solve both ──────────────────────────────────────────────────────

usda_cost, usda_blend, usda_comps = solve_lcf(usda_prices, target_cl, max_usage)
actual_cost, actual_blend, actual_comps = solve_lcf(actual_prices, target_cl, max_usage)

has_usda = usda_cost is not None
has_actual = actual_cost is not None

# ── Results ─────────────────────────────────────────────────────────

st.markdown('<h2 style="color: #2c5282;">LCF Results — %dCL Target</h2>' % target_cl, unsafe_allow_html=True)

# Top metrics — side by side comparison
if has_usda or has_actual:
    m1, m2, m3, m4 = st.columns(4)

    usda_label = "${:.4f}/lb".format(usda_cost) if has_usda else "N/A"
    actual_label = "${:.4f}/lb".format(actual_cost) if has_actual else "N/A"
    m1.metric("USDA Blend Cost", usda_label)
    m2.metric("Actual Blend Cost", actual_label)

    if has_usda and has_actual:
        savings = usda_cost - actual_cost
        savings_pct = (savings / usda_cost) * 100 if usda_cost > 0 else 0
        if savings > 0:
            m3.metric("Savings vs Market", "${:.4f}/lb".format(savings))
            m4.metric("Target CL", "{}%".format(target_cl), "{:.1f}% under market".format(savings_pct))
        else:
            m3.metric("Over Market", "${:.4f}/lb".format(abs(savings)))
            m4.metric("Target CL", "{}%".format(target_cl), "{:.1f}% over market".format(abs(savings_pct)), delta_color="inverse")
    else:
        m3.metric("Savings vs Market", "—")
        m4.metric("Target CL", "{}%".format(target_cl))

# Blend tables side by side
res_left, res_right = st.columns([1, 1])

with res_left:
    st.markdown(
        '<div class="col-header usda-header">USDA Market LCF</div>',
        unsafe_allow_html=True,
    )
    if has_usda:
        usda_df = pd.DataFrame(usda_blend)
        st.dataframe(usda_df, use_container_width=True, hide_index=True)
        actual_cl_check = sum(b["CL"] * b["Blend %"] / 100.0 for b in usda_blend)
        st.caption("Weighted lean: %.2f%% | Components: %d" % (actual_cl_check, len(usda_blend)))
    else:
        n_usda = len([p for p in usda_prices.values() if (p.get("price") or 0) > 0])
        if n_usda < 2:
            st.info("Need at least 2 USDA prices to solve.")
        else:
            st.error("No feasible blend at %d%% with %d%% cap." % (target_cl, max_usage))

with res_right:
    st.markdown(
        '<div class="col-header actual-header">Actual Purchase LCF</div>',
        unsafe_allow_html=True,
    )
    if has_actual:
        actual_df = pd.DataFrame(actual_blend)
        st.dataframe(actual_df, use_container_width=True, hide_index=True)
        actual_cl_check = sum(b["CL"] * b["Blend %"] / 100.0 for b in actual_blend)
        st.caption("Weighted lean: %.2f%% | Components: %d" % (actual_cl_check, len(actual_blend)))
    else:
        n_act = len([p for p in actual_prices.values() if (p.get("price") or 0) > 0])
        if n_act == 0:
            st.info("Enter your actual purchase prices above to compare.")
        elif n_act < 2:
            st.info("Need at least 2 actual prices to solve.")
        else:
            st.error("No feasible blend at %d%% with %d%% cap." % (target_cl, max_usage))

# ── Comparison chart ────────────────────────────────────────────────

if has_usda and has_actual:
    st.markdown("---")
    st.markdown('<h3 style="color: #2c5282;">Cost Comparison</h3>', unsafe_allow_html=True)

    comp_df = pd.DataFrame({
        "Source": ["USDA Market", "Actual"],
        "Blend Cost ($/lb)": [usda_cost, actual_cost],
    }).set_index("Source")
    st.bar_chart(comp_df, color="#2c5282")

    savings = usda_cost - actual_cost
    pct = (savings / usda_cost) * 100 if usda_cost > 0 else 0
    load_impact = savings * 40000
    if savings > 0:
        st.success(
            "Your actual blend is ${:.4f}/lb ({:.1f}%) UNDER market. "
            "On a 40,000 lb load that is ${:,.0f} in savings.".format(savings, pct, load_impact)
        )
    elif savings < 0:
        st.error(
            "Your actual blend is ${:.4f}/lb ({:.1f}%) OVER market. "
            "On a 40,000 lb load that is ${:,.0f} in extra cost.".format(abs(savings), abs(pct), abs(load_impact))
        )
    else:
        st.info("Your actual blend cost matches the USDA market blend exactly.")

# ── Footer ──────────────────────────────────────────────────────────

st.markdown(
    '<div class="tgfc-footer">'
    'Third Generation Food Company (TGFC) &mdash; Beef Market Intelligence<br>'
    'Data: USDA AMS &bull; CME Group &bull; EIA'
    '</div>',
    unsafe_allow_html=True,
)
