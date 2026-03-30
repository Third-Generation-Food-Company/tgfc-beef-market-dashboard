"""Configuration and date handling for beef market report."""

import os
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

# Optional API keys (free at https://api.data.gov/signup/)
EIA_API_KEY = os.getenv("EIA_API_KEY", "")
USDA_FAS_API_KEY = os.getenv("USDA_FAS_API_KEY", "")

# USDA LMPRS Datamart (no auth required)
USDA_MPR_BASE = "https://mpr.datamart.ams.usda.gov/services/v1.1/reports"

# Report slug IDs
SLUGS = {
    "boxed_beef_daily": 2453,       # LM_XB403 - National Daily Boxed Beef Cutout PM
    "trimmings_daily": 2451,        # LM_XB401 - National Daily Boneless Processing Beef/Trimmings
    "trimmings_weekly": 2462,       # LM_XB460 - Weekly Boneless Processing Beef
    "cash_cattle_daily": 2466,      # LM_CT100 - 5 Area Daily Weighted Avg
    "cash_cattle_weekly": 2477,     # LM_CT150 - 5 Area Weekly Weighted Avg
    "fed_cattle_comprehensive": 2700,  # LSWFEDCC - National Weekly Fed Cattle
}

# Key cuts to feature in the TGFC report (from USDA report 2453 Choice Cuts section)
FEATURED_CUTS = [
    "Rib, ribeye, bnls, heavy",
    "Loin, strip, bnls, 0x1",
    "Loin, tndrloin, trmd, heavy",
    "Loin, top butt, boneless",
    "Chuck, roll, lxl, neck/off",
    "Brisket, deckle-off, bnls",
    "Round, top inside round",
    "Loin, bottom sirloin, flap",
    "Flank, flank steak",
    "Short Plate, short rib",
]

# Trimmings lean points to feature
FEATURED_TRIMMINGS = ["50%", "65%", "73%", "81%", "85%", "90%"]

# Live Cattle contract months: Feb(G), Apr(J), Jun(M), Aug(Q), Oct(V), Dec(Z)
LC_MONTHS = [(2, "G"), (4, "J"), (6, "M"), (8, "Q"), (10, "V"), (12, "Z")]

# Feeder Cattle contract months: Jan(F), Mar(H), Apr(J), May(K), Aug(Q), Sep(U), Oct(V), Nov(X)
FC_MONTHS = [(1, "F"), (3, "H"), (4, "J"), (5, "K"), (8, "Q"), (9, "U"), (10, "V"), (11, "X")]

# Corn contract months: Mar(H), May(K), Jul(N), Sep(U), Dec(Z)
CORN_MONTHS = [(3, "H"), (5, "K"), (7, "N"), (9, "U"), (12, "Z")]


def get_report_date():
    """Return the effective report date (Friday if weekend)."""
    today = datetime.now()
    weekday = today.weekday()  # 0=Mon, 6=Sun
    is_weekend = weekday >= 5
    if weekday == 5:  # Saturday
        report_date = today - timedelta(days=1)
    elif weekday == 6:  # Sunday
        report_date = today - timedelta(days=2)
    else:
        report_date = today
    return report_date, is_weekend


def get_contract_tickers(root: str, months: list[tuple[int, str]], count: int = 3) -> list[str]:
    """Build front-month + N deferred contract tickers for CME futures."""
    report_date, _ = get_report_date()
    year = report_date.year
    tickers = []

    # Build candidates for this year and next
    candidates = []
    for y in (year, year + 1, year + 2):
        for month_num, code in months:
            # Contract expiry is roughly mid-month; use 1st as cutoff
            from datetime import date
            exp = date(y, month_num, 1)
            if exp >= report_date.date():
                suffix = f"{y % 100:02d}"
                candidates.append(f"{root}{code}{suffix}.CME")
            if len(candidates) >= count + 2:
                break
        if len(candidates) >= count + 2:
            break

    return candidates[:count]
