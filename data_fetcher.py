"""Fetch market data from USDA, CME (via yfinance), EIA."""

import os
import concurrent.futures
import requests
import yfinance as yf
from datetime import timedelta
from config import (
    USDA_MPR_BASE, SLUGS, EIA_API_KEY, USDA_FAS_API_KEY,
    LC_MONTHS, FC_MONTHS, CORN_MONTHS,
    FEATURED_CUTS, FEATURED_TRIMMINGS,
    get_report_date, get_contract_tickers,
)

TIMEOUT = 15          # seconds per single network request
SOURCE_DEADLINE = 20  # max seconds to wait on one data source before giving up
# Trimmings may need a second, longer USDA lookup for older quotes.
SOURCE_DEADLINES = {"trimmings": 45}


def run_with_deadline(fn, seconds: int = SOURCE_DEADLINE):
    """Run a fetcher, but stop waiting after `seconds` and return None.

    A slow or stuck data source (USDA, Yahoo, EIA) then shows as "No data"
    instead of freezing the whole report or dashboard.
    """
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = pool.submit(fn)
    try:
        return future.result(timeout=seconds)
    except concurrent.futures.TimeoutError:
        return None
    finally:
        # Don't block on a stuck request; let its thread finish in the background.
        pool.shutdown(wait=False)


# ── USDA LMPRS Datamart ─────────────────────────────────────────────

def _fetch_usda_report(slug_id: int, report_date=None, days_back: int = 5):
    """Fetch a USDA LMPRS report, trying recent dates if target date has no data."""
    if report_date is None:
        report_date, _ = get_report_date()
    for offset in range(days_back):
        d = report_date - timedelta(days=offset)
        date_str = d.strftime("%m/%d/%Y")
        url = f"{USDA_MPR_BASE}/{slug_id}"
        params = {"allSections": "true", "q": f"report_date={date_str}"}
        try:
            resp = requests.get(url, params=params, timeout=TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            # Check if there are actual results
            if data and any(
                section.get("results") for section in data
                if isinstance(section, dict)
            ):
                return data, d
        except Exception:
            continue
    return None, None


def _fetch_usda_report_range(slug_id: int, start_date, end_date):
    """Fetch a USDA LMPRS report for a date range. Returns list of (data, date) tuples."""
    start_str = start_date.strftime("%m/%d/%Y")
    end_str = end_date.strftime("%m/%d/%Y")
    url = f"{USDA_MPR_BASE}/{slug_id}"
    params = {"allSections": "true", "q": f"report_date={start_str}:{end_str}"}
    try:
        resp = requests.get(url, params=params, timeout=TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return None


def _get_prior_week_range():
    """Return (monday, friday) of the prior full trading week."""
    report_date, _ = get_report_date()
    # Walk back to last Friday
    days_since_friday = (report_date.weekday() - 4) % 7
    if days_since_friday == 0 and report_date.weekday() != 4:
        days_since_friday = 7
    last_friday = report_date - timedelta(days=days_since_friday)
    last_monday = last_friday - timedelta(days=4)
    return last_monday, last_friday


def fetch_prior_week_boxed_beef():
    """Fetch prior week's avg Choice/Select cutout from daily reports."""
    monday, friday = _get_prior_week_range()
    data = _fetch_usda_report_range(SLUGS["boxed_beef_daily"], monday, friday)
    if not data:
        return None

    choice_prices = []
    select_prices = []
    for section in data:
        if not isinstance(section, dict):
            continue
        name = section.get("reportSection", "")
        if "Current Cutout" not in name:
            continue
        for row in section.get("results", []):
            c = _safe_float(row.get("choice_600_900_current"))
            s = _safe_float(row.get("select_600_900_current"))
            if c:
                choice_prices.append(c)
            if s:
                select_prices.append(s)

    result = {}
    if choice_prices:
        result["choice_avg"] = round(sum(choice_prices) / len(choice_prices), 2)
    if select_prices:
        result["select_avg"] = round(sum(select_prices) / len(select_prices), 2)
    return result if result else None


def fetch_prior_week_cuts():
    """Fetch prior week's avg prices for featured cuts."""
    monday, friday = _get_prior_week_range()
    data = _fetch_usda_report_range(SLUGS["boxed_beef_daily"], monday, friday)
    if not data:
        return None

    # Accumulate prices per cut across the week
    cut_prices = {}  # short_name -> [prices in cwt]
    for section in data:
        if not isinstance(section, dict):
            continue
        if "Choice Cuts" not in section.get("reportSection", ""):
            continue
        for row in section.get("results", []):
            desc = row.get("item_description", "")
            for featured in FEATURED_CUTS:
                if featured.lower() in desc.lower():
                    price = _safe_float(row.get("weighted_average"))
                    if price and price > 0:
                        cut_prices.setdefault(featured, []).append(price)
                    break

    result = {}
    for name, prices in cut_prices.items():
        result[name] = round(sum(prices) / len(prices) / 100, 2)  # avg in $/lb
    return result if result else None


def fetch_prior_week_trimmings():
    """Fetch prior week's avg trimmings prices by lean point."""
    monday, friday = _get_prior_week_range()
    data = _fetch_usda_report_range(SLUGS["trimmings_daily"], monday, friday)
    if not data:
        return None

    trim_prices = {}  # "Fresh_50%" -> [prices in cwt]
    for section in data:
        if not isinstance(section, dict):
            continue
        if "National" not in section.get("reportSection", ""):
            continue
        for row in section.get("results", []):
            desc = row.get("item_desc", "")
            price = _safe_float(row.get("price_range_avg"))
            if not price:
                continue
            for lean_pct in FEATURED_TRIMMINGS:
                if lean_pct in desc:
                    ff = "Fresh" if "Fresh" in desc else "Frozen"
                    key = f"{ff}_{lean_pct}"
                    trim_prices.setdefault(key, []).append(price)
                    break

    result = {}
    for key, prices in trim_prices.items():
        result[key] = round(sum(prices) / len(prices) / 100, 2)  # avg in $/lb
    return result if result else None


def fetch_prior_year_trimmings():
    """Fetch same-week-last-year trimmings prices (weekly report 2462 for better coverage)."""
    report_date, _ = get_report_date()
    # Same week, one year ago
    from datetime import date
    try:
        ly_date = report_date.replace(year=report_date.year - 1)
    except ValueError:
        # Handle leap year edge case
        ly_date = report_date.replace(year=report_date.year - 1, day=28)

    # Get the Monday-Friday of that week
    weekday = ly_date.weekday()
    monday = ly_date - timedelta(days=weekday)
    friday = monday + timedelta(days=4)

    # Try weekly report 2462 first (more complete coverage)
    data = _fetch_usda_report_range(SLUGS.get("trimmings_weekly", 2462), monday, friday)
    if not data:
        # Fall back to daily report 2451
        data = _fetch_usda_report_range(SLUGS["trimmings_daily"], monday, friday)
    if not data:
        return None

    trim_prices = {}  # "Fresh_50%" -> [prices in cwt]
    for section in data:
        if not isinstance(section, dict):
            continue
        if "National" not in section.get("reportSection", ""):
            continue
        for row in section.get("results", []):
            desc = row.get("item_desc", "")
            price = _safe_float(row.get("price_range_avg"))
            if not price:
                continue
            for lean_pct in FEATURED_TRIMMINGS:
                if lean_pct in desc:
                    ff = "Fresh" if "Fresh" in desc else "Frozen"
                    key = f"{ff}_{lean_pct}"
                    trim_prices.setdefault(key, []).append(price)
                    break

    result = {}
    for key, prices in trim_prices.items():
        result[key] = round(sum(prices) / len(prices) / 100, 2)  # avg in $/lb
    return result if result else None


def fetch_prior_year_ground_beef():
    """Fetch same-week-last-year ground beef prices."""
    report_date, _ = get_report_date()
    try:
        ly_date = report_date.replace(year=report_date.year - 1)
    except ValueError:
        ly_date = report_date.replace(year=report_date.year - 1, day=28)

    weekday = ly_date.weekday()
    monday = ly_date - timedelta(days=weekday)
    friday = monday + timedelta(days=4)

    data = _fetch_usda_report_range(SLUGS["boxed_beef_daily"], monday, friday)
    if not data:
        return None

    gb_prices = {}
    for section in data:
        if not isinstance(section, dict):
            continue
        if section.get("reportSection", "") != "Ground Beef":
            continue
        for row in section.get("results", []):
            desc = row.get("trim_description", "").strip()
            price = _safe_float(row.get("weighted_average"))
            if price and price > 0:
                gb_prices.setdefault(desc, []).append(price)

    result = {}
    for name, prices in gb_prices.items():
        result[name] = round(sum(prices) / len(prices) / 100, 2)
    return result if result else None


def fetch_import_trimmings():
    """Fetch imported beef trimmings from USDA NW_LS421 PDF report (weekly, Fridays)."""
    import re
    import tempfile
    try:
        import pdfplumber
    except ImportError:
        return _fetch_import_from_csv()

    pdf_url = "https://www.ams.usda.gov/mnreports/ams_2823.pdf"
    try:
        resp = requests.get(pdf_url, timeout=20)
        resp.raise_for_status()
    except Exception:
        return _fetch_import_from_csv()

    # Save to temp file and parse
    tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
    tmp.write(resp.content)
    tmp.close()

    items = []
    report_date = None
    try:
        with pdfplumber.open(tmp.name) as pdf:
            full_text = ""
            for page in pdf.pages:
                text = page.extract_text() or ""
                full_text += text + "\n"

        # Extract report date
        date_match = re.search(r"Report for:\s*(\d{2}/\d{2}/\d{4})", full_text)
        if date_match:
            report_date = date_match.group(1)

        # Parse prices — format: "Product (XX%) NNN.NN - NNN.NN [NNN.NN - NNN.NN]"
        region = None
        delivery = None

        for line in full_text.split("\n"):
            line = line.strip()

            if "Australia" in line and "Zealand" in line:
                region = "Aust/NZ"
            elif "South America" in line:
                region = "S. America"

            if "0-15 Days" in line:
                delivery = "0-15d"
            elif "16-45 Days" in line:
                delivery = "16-45d"

            price_match = re.match(
                r"(Bull Meat|Cow Meat|CFM Fores|Beef Trim)\s*\((\d+)%?\)\s+"
                r"(\d+\.\d+)\s*-\s*(\d+\.\d+)"
                r"(?:\s+(\d+\.\d+)\s*-\s*(\d+\.\d+))?",
                line,
            )
            if price_match:
                product = price_match.group(1).strip()
                pct = price_match.group(2)
                low = float(price_match.group(3))
                high = float(price_match.group(4))
                avg_cwt = (low + high) / 2
                avg_lb = round(avg_cwt / 100, 2)

                label = f"{product} {pct}%"
                tag = f"{region} {delivery}" if region and delivery else region or ""

                items.append({
                    "name": label,
                    "region": region or "Unknown",
                    "delivery": delivery or "",
                    "pct": pct,
                    "price_cwt": round(avg_cwt, 2),
                    "price_lb": avg_lb,
                    "range_low": round(low / 100, 2),
                    "range_high": round(high / 100, 2),
                    "tag": tag,
                })

                # West coast prices on same line
                if price_match.group(5):
                    wc_low = float(price_match.group(5))
                    wc_high = float(price_match.group(6))
                    wc_avg = (wc_low + wc_high) / 2
                    items.append({
                        "name": label,
                        "region": (region or "Unknown") + " WC",
                        "delivery": delivery or "",
                        "pct": pct,
                        "price_cwt": round(wc_avg, 2),
                        "price_lb": round(wc_avg / 100, 2),
                        "range_low": round(wc_low / 100, 2),
                        "range_high": round(wc_high / 100, 2),
                        "tag": f"{region} WC {delivery}" if region else "",
                    })
    except Exception:
        pass
    finally:
        os.unlink(tmp.name)

    if items:
        return {"items": items, "date": report_date, "source": "USDA NW_LS421"}
    return _fetch_import_from_csv()


def _fetch_import_from_csv():
    """Fallback: load import trimmings from CSV file."""
    import csv
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "import_trimmings.csv")
    if not os.path.exists(csv_path):
        return None
    items = []
    try:
        with open(csv_path, "r") as f:
            reader = csv.DictReader(f)
            for row in reader:
                price = _safe_float(row.get("price_lb"))
                if price:
                    items.append({
                        "name": row.get("product", "").strip(),
                        "region": "Import",
                        "delivery": "",
                        "pct": "",
                        "price_lb": price,
                        "price_cwt": round(price * 100, 2),
                        "tag": row.get("source", "CSV"),
                    })
    except Exception:
        return None
    return {"items": items, "source": "CSV"} if items else None


def fetch_frozen_domestic_last_reported():
    """Fetch the most recent frozen domestic trimmings (look back up to 90 days)."""
    report_date, _ = get_report_date()
    start = report_date - timedelta(days=90)
    data = _fetch_usda_report_range(SLUGS["trimmings_daily"], start, report_date)
    if not data:
        return None

    last_prices = {}  # "Frozen_50%" -> {"price_lb": x, "date": "..."}
    for section in data:
        if not isinstance(section, dict):
            continue
        if "National" not in section.get("reportSection", ""):
            continue
        for row in section.get("results", []):
            desc = row.get("item_desc", "")
            if "Frozen" not in desc:
                continue
            price = _safe_float(row.get("price_range_avg"))
            rdate = row.get("report_date", "")
            if not price:
                continue
            for lean_pct in FEATURED_TRIMMINGS:
                if lean_pct in desc:
                    key = f"Frozen_{lean_pct}"
                    if key not in last_prices or rdate > last_prices[key]["date_raw"]:
                        last_prices[key] = {
                            "price_cwt": price,
                            "price_lb": round(price / 100, 2),
                            "date_raw": rdate,
                            "date": rdate,
                        }
                    break

    return last_prices if last_prices else None


def fetch_blended_ground_beef():
    """Fetch blended ground beef prices from report 2453 (contains textured beef component)."""
    data, date = _fetch_usda_report(SLUGS["boxed_beef_daily"])
    if not data:
        return None

    result = {"date": date.strftime("%Y-%m-%d") if date else None, "items": []}
    for section in data:
        if not isinstance(section, dict):
            continue
        if section.get("reportSection", "") != "Blended Ground Beef":
            continue
        for row in section.get("results", []):
            desc = row.get("trim_description", "").strip()
            price = _safe_float(row.get("weighted_average"))
            trades = _safe_float(row.get("number_trades"))
            lbs = _safe_float(row.get("total_pounds"))
            if price and price > 0:
                result["items"].append({
                    "name": desc,
                    "price_cwt": price,
                    "price_lb": round(price / 100, 2),
                    "trades": int(trades) if trades else None,
                    "pounds": int(lbs) if lbs else None,
                })
    return result if result["items"] else None


def fetch_blended_gb_last_reported():
    """Look back 90 days for most recent blended ground beef trades."""
    report_date, _ = get_report_date()
    start = report_date - timedelta(days=90)
    data = _fetch_usda_report_range(SLUGS["boxed_beef_daily"], start, report_date)
    if not data:
        return None

    last_prices = {}
    for section in data:
        if not isinstance(section, dict):
            continue
        if section.get("reportSection", "") != "Blended Ground Beef":
            continue
        for row in section.get("results", []):
            desc = row.get("trim_description", "").strip()
            price = _safe_float(row.get("weighted_average"))
            rdate = row.get("report_date", "")
            if price and price > 0:
                if desc not in last_prices or rdate > last_prices[desc]["date_raw"]:
                    last_prices[desc] = {
                        "price_cwt": price,
                        "price_lb": round(price / 100, 2),
                        "date_raw": rdate,
                        "date": rdate,
                    }

    return last_prices if last_prices else None


def fetch_textured_beef():
    """Load textured beef (LFTB) prices from CSV — not published by USDA."""
    import csv
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textured_beef.csv")
    if not os.path.exists(csv_path):
        return None
    items = []
    try:
        with open(csv_path, "r") as f:
            reader = csv.DictReader(f)
            for row in reader:
                price = _safe_float(row.get("price_lb"))
                if price:
                    items.append({
                        "name": row.get("product", "").strip(),
                        "price_lb": price,
                        "price_cwt": round(price * 100, 2),
                        "last_wk_avg": _safe_float(row.get("last_wk_avg")),
                        "last_yr_avg": _safe_float(row.get("last_yr_avg")),
                        "source": row.get("source", "").strip(),
                        "date": row.get("date", "").strip(),
                    })
    except Exception:
        return None
    return {"items": items} if items else None


def fetch_prior_week_ground_beef():
    """Fetch prior week's avg ground beef prices."""
    monday, friday = _get_prior_week_range()
    data = _fetch_usda_report_range(SLUGS["boxed_beef_daily"], monday, friday)
    if not data:
        return None

    gb_prices = {}  # name -> [prices in cwt]
    for section in data:
        if not isinstance(section, dict):
            continue
        if section.get("reportSection", "") != "Ground Beef":
            continue
        for row in section.get("results", []):
            desc = row.get("trim_description", "").strip()
            price = _safe_float(row.get("weighted_average"))
            if price and price > 0:
                gb_prices.setdefault(desc, []).append(price)

    result = {}
    for name, prices in gb_prices.items():
        result[name] = round(sum(prices) / len(prices) / 100, 2)  # avg in $/lb
    return result if result else None


def fetch_boxed_beef():
    """Fetch Choice/Select cutout, load counts from LM_XB403."""
    data, date = _fetch_usda_report(SLUGS["boxed_beef_daily"])
    if not data:
        return None

    result = {"date": date.strftime("%Y-%m-%d") if date else None}
    for section in data:
        if not isinstance(section, dict):
            continue
        name = section.get("reportSection", "")
        rows = section.get("results", [])
        if not rows:
            continue
        row = rows[0]

        if "Current Cutout" in name:
            result["choice_cutout"] = _safe_float(row.get("choice_600_900_current"))
            result["select_cutout"] = _safe_float(row.get("select_600_900_current"))
        elif "Change From Prior" in name:
            result["choice_change"] = _safe_float(row.get("choice_600_900_change"))
            result["select_change"] = _safe_float(row.get("select_600_900_change"))
        elif "Current Volume" in name or "Volume" in name:
            result["choice_loads"] = _safe_float(row.get("choice_volume_loads"))
            result["select_loads"] = _safe_float(row.get("select_volume_loads"))
            result["total_loads"] = None
            cl = result.get("choice_loads")
            sl = result.get("select_loads")
            trim = _safe_float(row.get("trimmings_volume_loads"))
            coarse = _safe_float(row.get("coarse_volume_loads"))
            parts = [x for x in (cl, sl, trim, coarse) if x is not None]
            if parts:
                result["total_loads"] = round(sum(parts), 2)

    if result.get("choice_cutout") and result.get("select_cutout"):
        result["cs_spread"] = round(result["choice_cutout"] - result["select_cutout"], 2)
    return result


def fetch_cash_cattle():
    """Fetch 5-area daily and weekly cash cattle data."""
    # Try daily first
    data, date = _fetch_usda_report(SLUGS["cash_cattle_daily"])
    result = {"date": date.strftime("%Y-%m-%d") if date else None, "source": "daily"}

    if data:
        for section in data:
            if not isinstance(section, dict):
                continue
            rows = section.get("results", [])
            for row in rows:
                desc = row.get("class_description", "")
                basis = row.get("selling_basis_description", "")
                if "ALL BEEF" in desc.upper() or "TOTAL" in row.get("grade_description", "").upper():
                    price = _safe_float(row.get("weighted_avg_price"))
                    if price:
                        key = "live" if "LIVE" in basis.upper() else "dressed"
                        result[f"avg_{key}"] = price
                        result["head_count"] = _safe_float(row.get("head_count"))

    # Also grab weekly for richer data
    wdata, wdate = _fetch_usda_report(SLUGS["cash_cattle_weekly"])
    if wdata:
        result["weekly_date"] = wdate.strftime("%Y-%m-%d") if wdate else None
        for section in wdata:
            if not isinstance(section, dict):
                continue
            rows = section.get("results", [])
            for row in rows:
                price = _safe_float(row.get("weighted_avg_price") or row.get("AvgPrice"))
                wk_chg = _safe_float(row.get("WkChange") or row.get("price_change_from_prior_week"))
                if price and price > 100:
                    result["weekly_avg"] = price
                    if wk_chg:
                        result["weekly_change"] = wk_chg
                    break

    return result if (result.get("avg_live") or result.get("avg_dressed") or result.get("weekly_avg")) else None


def fetch_slaughter():
    """Fetch slaughter head counts from the 5-area daily report."""
    data, date = _fetch_usda_report(SLUGS["cash_cattle_daily"])
    if not data:
        return None

    result = {"date": date.strftime("%Y-%m-%d") if date else None}
    total_head = 0
    for section in data:
        if not isinstance(section, dict):
            continue
        for row in section.get("results", []):
            hc = _safe_float(row.get("head_count"))
            if hc and hc > total_head:
                total_head = hc
    if total_head:
        result["head_count"] = int(total_head)
    return result if result.get("head_count") else None


# ── Beef Cuts & Trimmings ────────────────────────────────────────────

def fetch_beef_cuts():
    """Fetch individual cut prices from report 2453 Choice Cuts section."""
    data, date = _fetch_usda_report(SLUGS["boxed_beef_daily"])
    if not data:
        return None

    result = {"date": date.strftime("%Y-%m-%d") if date else None, "cuts": []}
    for section in data:
        if not isinstance(section, dict):
            continue
        name = section.get("reportSection", "")
        if "Choice Cuts" not in name:
            continue
        for row in section.get("results", []):
            desc = row.get("item_description", "")
            # Match against featured cuts
            for featured in FEATURED_CUTS:
                if featured.lower() in desc.lower():
                    price = _safe_float(row.get("weighted_average"))
                    low = _safe_float(row.get("price_range_low"))
                    high = _safe_float(row.get("price_range_high"))
                    trades = _safe_float(row.get("number_trades"))
                    lbs = _safe_float(row.get("total_pounds"))
                    if price and price > 0:
                        # Convert from $/cwt to $/lb for display
                        result["cuts"].append({
                            "name": desc.strip(),
                            "short_name": featured,
                            "price_cwt": price,
                            "price_lb": round(price / 100, 2),
                            "range_low": round(low / 100, 2) if low else None,
                            "range_high": round(high / 100, 2) if high else None,
                            "trades": int(trades) if trades else None,
                            "pounds": int(lbs) if lbs else None,
                        })
                    break
    return result if result["cuts"] else None


def fetch_ground_beef():
    """Fetch ground beef prices from report 2453 Ground Beef section."""
    data, date = _fetch_usda_report(SLUGS["boxed_beef_daily"])
    if not data:
        return None

    result = {"date": date.strftime("%Y-%m-%d") if date else None, "items": []}
    for section in data:
        if not isinstance(section, dict):
            continue
        name = section.get("reportSection", "")
        if name != "Ground Beef":
            continue
        for row in section.get("results", []):
            desc = row.get("trim_description", "")
            price = _safe_float(row.get("weighted_average"))
            if price and price > 0:
                result["items"].append({
                    "name": desc.strip(),
                    "price_cwt": price,
                    "price_lb": round(price / 100, 2),
                })
    return result if result["items"] else None


def _parse_usda_date(val):
    """USDA rows carry report_date like "12/01/2026"; return a datetime or None."""
    from datetime import datetime
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(val).strip()[:10], fmt)
        except (ValueError, TypeError):
            continue
    return None


def _trim_item(row, lean_pct, desc, price):
    low = _safe_float(row.get("price_range_low"))
    high = _safe_float(row.get("price_range_high"))
    trades = _safe_float(row.get("number_trades"))
    return {
        "name": desc.strip(),
        "lean_pct": lean_pct,
        "fresh_frozen": "Fresh" if "fresh" in desc.lower() else "Frozen",
        "price_cwt": price,
        "price_lb": round(price / 100, 2) if price else None,
        "range_low": round(low / 100, 2) if low else None,
        "range_high": round(high / 100, 2) if high else None,
        "trades": int(trades) if trades else None,
    }


def _match_lean(desc):
    for lean_pct in FEATURED_TRIMMINGS:
        if lean_pct in desc:
            return lean_pct
    return None


def fetch_trimmings():
    """Fetch boneless trimmings by lean point from report 2451 (LM_XB401).

    USDA often has no trades for some lean points on a given day (and
    today's report isn't out until the afternoon). So each lean point uses
    its last USDA quote, looking back up to 90 days, instead of only the
    single latest report, which left 90s/50s blank. Each item carries the
    date of its quote.
    """
    report_date, _ = get_report_date()
    best = {}  # (fresh_frozen, lean_pct) -> (date, item)

    def collect(data):
        for section in data or []:
            if not isinstance(section, dict):
                continue
            if "national" not in section.get("reportSection", "").lower():
                continue
            for row in section.get("results", []):
                desc = row.get("item_desc", "") or ""
                lean_pct = _match_lean(desc)
                price = _safe_float(row.get("price_range_avg"))
                if not lean_pct or not price:
                    continue
                rdate = _parse_usda_date(row.get("report_date"))
                item = _trim_item(row, lean_pct, desc, price)
                key = (item["fresh_frozen"], lean_pct)
                if key not in best or (rdate and (best[key][0] is None or rdate > best[key][0])):
                    item["date"] = rdate.strftime("%Y-%m-%d") if rdate else None
                    best[key] = (rdate, item)

    # Recent days first (small, fast request).
    collect(_fetch_usda_report_range(
        SLUGS["trimmings_daily"], report_date - timedelta(days=10), report_date
    ))
    # Any fresh lean point still without a quote: look back up to 90 days
    # for its last quote. Capped so a slow request can't lose what we have.
    if any(("Fresh", lp) not in best for lp in FEATURED_TRIMMINGS):
        older = run_with_deadline(lambda: _fetch_usda_report_range(
            SLUGS["trimmings_daily"], report_date - timedelta(days=90), report_date
        ), seconds=20)
        collect(older)

    if best:
        dates = [d for d, _ in best.values() if d]
        return {
            "date": max(dates).strftime("%Y-%m-%d") if dates else None,
            "items": [item for _, item in best.values()],
        }

    # Fallback: the original single-day lookup.
    data, date = _fetch_usda_report(SLUGS["trimmings_daily"])
    if not data:
        return None
    result = {"date": date.strftime("%Y-%m-%d") if date else None, "items": []}
    for section in data:
        if not isinstance(section, dict):
            continue
        if "national" not in section.get("reportSection", "").lower():
            continue
        for row in section.get("results", []):
            desc = row.get("item_desc", "") or ""
            lean_pct = _match_lean(desc)
            if lean_pct:
                price = _safe_float(row.get("price_range_avg"))
                result["items"].append(_trim_item(row, lean_pct, desc, price))
    return result if result["items"] else None


def fetch_primals():
    """Fetch composite primal values from report 2453."""
    data, date = _fetch_usda_report(SLUGS["boxed_beef_daily"])
    if not data:
        return None

    result = {"date": date.strftime("%Y-%m-%d") if date else None, "primals": []}
    for section in data:
        if not isinstance(section, dict):
            continue
        name = section.get("reportSection", "")
        if "Composite Primal" not in name:
            continue
        for row in section.get("results", []):
            desc = row.get("primal_desc", "")
            choice = _safe_float(row.get("choice_600_900"))
            select = _safe_float(row.get("select_600_900"))
            if desc and (choice or select):
                result["primals"].append({
                    "name": desc.strip(),
                    "choice_cwt": choice,
                    "select_cwt": select,
                    "choice_lb": round(choice / 100, 2) if choice else None,
                    "select_lb": round(select / 100, 2) if select else None,
                })
    return result if result["primals"] else None


# ── CME Futures via yfinance ─────────────────────────────────────────

def _fetch_futures_strip(root: str, months: list, label: str):
    """Fetch front month + 2 deferred contracts."""
    tickers = get_contract_tickers(root, months, count=3)
    # Also fetch continuous for fallback
    continuous = f"{root}=F"
    all_tickers = [continuous] + tickers

    results = []
    for ticker_str in all_tickers:
        try:
            t = yf.Ticker(ticker_str)
            hist = t.history(period="5d", timeout=TIMEOUT)
            if hist.empty:
                continue
            last_row = hist.iloc[-1]
            prev_row = hist.iloc[-2] if len(hist) > 1 else None
            price = round(last_row["Close"], 3)
            change = round(price - prev_row["Close"], 3) if prev_row is not None else None
            results.append({
                "ticker": ticker_str,
                "price": price,
                "change": change,
                "pct_change": round((change / prev_row["Close"]) * 100, 2) if change and prev_row is not None else None,
                "date": str(hist.index[-1].date()),
            })
        except Exception:
            continue

    # Use specific contracts if available, otherwise fall back to continuous
    if len(results) > 1:
        # Skip continuous if we have specific contracts
        specific = [r for r in results if r["ticker"] != continuous]
        if len(specific) >= 1:
            return specific[:3]
    return results[:3]


def fetch_live_cattle():
    return _fetch_futures_strip("LE", LC_MONTHS, "Live Cattle")


def fetch_feeder_cattle():
    return _fetch_futures_strip("GF", FC_MONTHS, "Feeder Cattle")


def fetch_corn():
    """Corn specific contracts often 404 on yfinance; use continuous ticker."""
    try:
        t = yf.Ticker("ZC=F")
        hist = t.history(period="5d", timeout=TIMEOUT)
        if hist.empty:
            return None
        last = hist.iloc[-1]
        prev = hist.iloc[-2] if len(hist) > 1 else None
        price = round(last["Close"], 2)
        change = round(price - prev["Close"], 2) if prev is not None else None
        return {
            "ticker": "ZC=F",
            "price": price,
            "change": change,
            "date": str(hist.index[-1].date()),
        }
    except Exception:
        return None


def fetch_prior_week_futures():
    """Fetch prior week's avg close for LC, FC, corn continuous contracts."""
    result = {}
    for ticker, key in [("LE=F", "LC"), ("GF=F", "FC"), ("ZC=F", "Corn")]:
        try:
            t = yf.Ticker(ticker)
            hist = t.history(period="1mo", timeout=TIMEOUT)
            if hist.empty:
                continue
            monday, friday = _get_prior_week_range()
            week_data = hist[(hist.index.date >= monday.date()) & (hist.index.date <= friday.date())]
            if not week_data.empty:
                result[key] = round(week_data["Close"].mean(), 2)
        except Exception:
            continue
    return result if result else None


# ── EIA Diesel ───────────────────────────────────────────────────────

def fetch_diesel():
    """Fetch latest U.S. retail diesel price from EIA API v2."""
    if not EIA_API_KEY:
        return None
    try:
        url = "https://api.eia.gov/v2/petroleum/pri/gnd/data"
        params = {
            "api_key": EIA_API_KEY,
            "frequency": "weekly",
            "data[]": "value",
            "facets[product][]": "EPD2DXL0",
            "facets[duoarea][]": "NUS",
            "facets[process][]": "PTE",
            "sort[0][column]": "period",
            "sort[0][direction]": "desc",
            "length": 2,
        }
        resp = requests.get(url, params=params, timeout=TIMEOUT)
        resp.raise_for_status()
        rows = resp.json().get("response", {}).get("data", [])
        if rows:
            current = _safe_float(rows[0].get("value"))
            prior = _safe_float(rows[1].get("value")) if len(rows) > 1 else None
            return {
                "price": current,
                "change": round(current - prior, 3) if current and prior else None,
                "date": rows[0].get("period"),
            }
    except Exception:
        pass
    return None


# ── Helpers ──────────────────────────────────────────────────────────

def normalize_trim_prices(data: dict) -> dict:
    """Extract trim prices into a flat {cl: price_lb} dict from fetched data.

    Populates data["trim_prices"] in-place and returns it.
    Pulls from data["trimmings"] (USDA fresh domestic).
    """
    prices = {}
    trims = data.get("trimmings")
    if trims and trims.get("items"):
        for item in trims["items"]:
            if item.get("fresh_frozen") != "Fresh":
                continue
            price = item.get("price_lb")
            if price is None:
                continue
            pct_str = item.get("lean_pct", "").replace("%", "")
            try:
                prices[pct_str] = price
            except (ValueError, TypeError):
                continue

    data["trim_prices"] = prices
    return data


def fetch_all_market_data() -> dict:
    """Fetch all market data into a single dict. Used by the Streamlit dashboard."""
    data = {}
    fetchers = {
        "trimmings": fetch_trimmings,
        "boxed_beef": fetch_boxed_beef,
        "cash_cattle": fetch_cash_cattle,
        "live_cattle": fetch_live_cattle,
        "feeder_cattle": fetch_feeder_cattle,
        "corn": fetch_corn,
        "ground_beef": fetch_ground_beef,
        "slaughter": fetch_slaughter,
        "diesel": fetch_diesel,
        "import_trimmings": fetch_import_trimmings,
    }
    for key, fn in fetchers.items():
        try:
            data[key] = run_with_deadline(fn, SOURCE_DEADLINES.get(key, SOURCE_DEADLINE))
        except Exception:
            data[key] = None
    return data


def _safe_float(val):
    if val is None:
        return None
    try:
        return float(str(val).replace(",", "").strip())
    except (ValueError, TypeError):
        return None
