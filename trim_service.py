"""Trim Arbitrage — service layer.

Adapts fetched market data into the structure trim_calculator expects,
and returns a ready-to-render arbitrage payload.
"""

from typing import Optional

from trim_calculator import compute_trim_arbitrage


def build_trim_arbitrage(data: dict) -> Optional[dict]:
    """Extract trim prices from market data and compute arbitrage.

    Args:
        data: The full market data dict (as built by report.py / tgfc_beef_report.py).
              Expects data["trim_prices"] = {"90": x, "50": y, ...} if normalized,
              or falls back to data["trimmings"] from the USDA fetcher.

    Returns:
        Full arbitrage result dict, or None if 90s/50s are unavailable.
    """
    trim_prices = _extract_trim_prices(data)

    price_90 = trim_prices.get(90)
    price_50 = trim_prices.get(50)

    if price_90 is None or price_50 is None:
        return None

    # Build market price dict for comparison (exclude 90 and 50, they're anchors)
    market_prices = {}
    for cl, price in trim_prices.items():
        if price is not None:
            market_prices[cl] = price

    return compute_trim_arbitrage(price_90, price_50, market_prices)


def _extract_trim_prices(data: dict) -> dict:
    """Pull trim prices from the data dict.

    Checks data["trim_prices"] first (normalized), then falls back
    to parsing data["trimmings"] (raw USDA fetcher output).
    """
    # Prefer normalized structure
    if "trim_prices" in data and data["trim_prices"]:
        raw = data["trim_prices"]
        return {int(k): float(v) for k, v in raw.items() if v is not None}

    # Fall back to raw trimmings data
    trims = data.get("trimmings")
    if not trims or not trims.get("items"):
        return {}

    prices = {}
    for item in trims["items"]:
        if item.get("fresh_frozen") != "Fresh":
            continue
        price = item.get("price_lb")
        if price is None:
            continue
        pct_str = item.get("lean_pct", "").replace("%", "")
        try:
            cl = int(pct_str)
            prices[cl] = price
        except (ValueError, TypeError):
            continue

    return prices
