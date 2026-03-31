"""Trim Arbitrage — pure calculation logic.

Computes implied lean/fat values from 90CL and 50CL anchor prices,
derives formula prices for intermediate lean points, and identifies
arbitrage signals (FAT RICH / FAT CHEAP / FAIR).
"""


def compute_lean_point_value(price_90: float, price_50: float) -> float:
    """Value of one lean point: (90s - 50s) / 40."""
    return (price_90 - price_50) / 40.0


def compute_implied_lean_value(price_90: float, price_50: float) -> float:
    """Implied lean value = 100% lean equivalent, extrapolated from the 90/50 line."""
    lpv = compute_lean_point_value(price_90, price_50)
    return price_50 + (100 - 50) * lpv


def compute_implied_fat_value(price_90: float, price_50: float) -> float:
    """Implied fat value = 0% lean equivalent, extrapolated from the 90/50 line."""
    lpv = compute_lean_point_value(price_90, price_50)
    return price_50 - 50 * lpv


def compute_formula_price(price_90: float, price_50: float, target_cl: int) -> float:
    """Formula price for any CL% using the 90/50 linear model.

    Formula = 50s + ((CL - 50) / 40) * (90s - 50s)
    """
    lpv = compute_lean_point_value(price_90, price_50)
    return price_50 + (target_cl - 50) * lpv


def compute_spread(market_price: float, formula_price: float) -> float:
    """Spread = market price - formula price."""
    return round(market_price - formula_price, 4)


def assign_signal(spread: float) -> str:
    """Classify the spread into a trading signal."""
    if spread > 0.10:
        return "FAT RICH"
    elif spread < -0.10:
        return "FAT CHEAP"
    return "FAIR"


# ── Target lean points for the arbitrage table ───────────────────────

TARGET_CLS = [30, 42, 50, 65, 72, 81, 90, 95]


def compute_trim_arbitrage(price_90: float, price_50: float,
                           market_prices: dict = None) -> dict:
    """Full trim arbitrage computation.

    Args:
        price_90: Market price for 90CL ($/lb).
        price_50: Market price for 50CL ($/lb).
        market_prices: Optional dict of {cl_pct: market_price} for comparison.
                       Keys are integers (30, 42, 50, 65, 72, 81, 90).

    Returns:
        Dict with lean_value, fat_value, lpv, and per-trim breakdown.
    """
    if market_prices is None:
        market_prices = {}

    lpv = compute_lean_point_value(price_90, price_50)
    lean_value = compute_implied_lean_value(price_90, price_50)
    fat_value = compute_implied_fat_value(price_90, price_50)

    trims = []
    for cl in TARGET_CLS:
        formula = compute_formula_price(price_90, price_50, cl)
        market = market_prices.get(cl)
        spread = compute_spread(market, formula) if market is not None else None
        signal = assign_signal(spread) if spread is not None else None

        trims.append({
            "cl": cl,
            "formula": round(formula, 4),
            "market": market,
            "spread": spread,
            "signal": signal,
        })

    # 30s premium: how much 30s trade above formula (fat premium indicator)
    t30 = next((t for t in trims if t["cl"] == 30), None)
    premium_30 = t30["spread"] if t30 and t30["spread"] is not None else None

    return {
        "price_90": price_90,
        "price_50": price_50,
        "lpv": round(lpv, 4),
        "lean_value": round(lean_value, 4),
        "fat_value": round(fat_value, 4),
        "premium_30": premium_30,
        "trims": trims,
    }
