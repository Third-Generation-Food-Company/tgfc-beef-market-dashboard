#!/usr/bin/env python3
"""
U.S. Beef Market Report — Daily Generator
==========================================
Pulls latest data from USDA, CME (yfinance), and EIA,
then generates a concise, actionable market report.

Usage:
    python report.py              # Print to stdout
    python report.py --save       # Also save to reports/ directory
    python report.py --save --json  # Also save raw data as JSON
"""

import argparse
import json
import os
import sys
from datetime import datetime

from config import get_report_date
from data_fetcher import (
    fetch_boxed_beef,
    fetch_cash_cattle,
    fetch_corn,
    fetch_diesel,
    fetch_feeder_cattle,
    fetch_live_cattle,
    fetch_slaughter,
    fetch_trimmings,
    normalize_trim_prices,
)
from report_generator import generate_report


def main():
    parser = argparse.ArgumentParser(description="Generate daily U.S. Beef Market Report")
    parser.add_argument("--save", action="store_true", help="Save report to reports/ directory")
    parser.add_argument("--json", action="store_true", help="Also save raw data as JSON (requires --save)")
    args = parser.parse_args()

    report_date, is_weekend = get_report_date()
    date_tag = report_date.strftime("%Y-%m-%d")

    print(f"Fetching market data for {date_tag}...\n")

    # Fetch all data
    data = {}
    fetchers = {
        "live_cattle": ("Live Cattle futures", fetch_live_cattle),
        "feeder_cattle": ("Feeder Cattle futures", fetch_feeder_cattle),
        "corn": ("Corn futures", fetch_corn),
        "boxed_beef": ("Boxed beef cutout", fetch_boxed_beef),
        "cash_cattle": ("Cash cattle", fetch_cash_cattle),
        "slaughter": ("Slaughter data", fetch_slaughter),
        "diesel": ("Diesel prices", fetch_diesel),
        "trimmings": ("Boneless trimmings", fetch_trimmings),
    }

    for key, (label, fetcher) in fetchers.items():
        try:
            sys.stdout.write(f"  {label}... ")
            sys.stdout.flush()
            result = fetcher()
            data[key] = result
            status = "OK" if result else "No data"
            print(status)
        except Exception as e:
            data[key] = None
            print(f"Error: {e}")

    print()

    # Normalize trim prices for arbitrage module
    normalize_trim_prices(data)

    # Generate report
    report = generate_report(data)
    print(report)

    # Save if requested
    if args.save:
        os.makedirs("reports", exist_ok=True)
        report_path = f"reports/beef-market-report-{date_tag}.md"
        with open(report_path, "w") as f:
            f.write(report)
        print(f"\nReport saved to {report_path}")

        if args.json:
            json_path = f"reports/beef-market-data-{date_tag}.json"
            # Convert to JSON-safe format
            with open(json_path, "w") as f:
                json.dump(data, f, indent=2, default=str)
            print(f"Data saved to {json_path}")


if __name__ == "__main__":
    main()
