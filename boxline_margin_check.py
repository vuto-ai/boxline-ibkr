#!/usr/bin/env python3
"""
boxline_margin_check.py: zero-dependency broker margin vs short box spread comparator.

Compares what a broker charges on a cash borrow against the implied APR of a
European cash-settled short box spread on CBOE SPX (USD) or Eurex ESTX50 (EUR),
then prints the annual dollar or euro difference plus the Section 1256 after-tax
view for US index options.

Stdlib only. No credentials, no custody, no order transmission.

Quickstart:
    python3 boxline_margin_check.py --borrow 500000 --broker schwab
    python3 boxline_margin_check.py --borrow 250000 --broker eu_lombard --json
    python3 boxline_margin_check.py --borrow 500000 --broker fidelity --offline
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

RATES_URL = "https://useboxline.com/api/rates"
TRIAL_URL = "https://useboxline.com/?broker={broker}"
MCP_URL = "https://useboxline.com/api/mcp"

# Deterministic offline snapshot so tests and air-gapped runs never flake.
FALLBACK_RATES = {
    "sofrPct": 4.15,
    "estrPct": 2.44,
    "spxSpot": 7046.1,
    "estx50Spot": 6025.94,
    "cboeSpreadBps": 28,
    "eurexSpreadBps": 30,
    "source": "offline-fallback",
}

# Published headline broker rates in percent. None means compute from live tiers.
BROKER_RATES = {
    "ibkr": None,
    "schwab": 11.50,
    "fidelity": 11.33,
    "etrade": 11.70,
    "wealthfront": 8.15,
    "eu_lombard": 6.85,
}

BROKER_LABELS = {
    "ibkr": "IBKR Pro tiered margin",
    "schwab": "Schwab margin",
    "fidelity": "Fidelity margin",
    "etrade": "E*TRADE margin",
    "wealthfront": "Wealthfront PLOC",
    "eu_lombard": "EU private bank Lombard",
}

EUR_BROKERS = {"eu_lombard"}

# IRC Section 1256 60/40 blended rate: 60 pct long-term, 40 pct short-term.
LONG_TERM_WEIGHT = 0.60
SHORT_TERM_WEIGHT = 0.40

IBKR_TIERS = (
    (100_000, 1.50),
    (1_000_000, 1.00),
    (50_000_000, 0.75),
    (float("inf"), 0.50),
)


def fetch_rates(live: bool = True, timeout: float = 6.0) -> dict:
    """Fetch live benchmark rates, falling back to a fixed offline snapshot."""
    if not live:
        return dict(FALLBACK_RATES)
    try:
        with urllib.request.urlopen(RATES_URL, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return dict(FALLBACK_RATES)
    if not isinstance(payload, dict) or "sofrPct" not in payload:
        return dict(FALLBACK_RATES)
    merged = dict(FALLBACK_RATES)
    merged.update({k: v for k, v in payload.items() if v is not None})
    return merged


def market_for_broker(broker: str) -> str:
    return "ESTX50_EUR" if broker in EUR_BROKERS else "SPX_USD"


def currency_for_market(market: str) -> str:
    return "EUR" if market == "ESTX50_EUR" else "USD"


def currency_symbol(currency: str) -> str:
    return "EUR " if currency == "EUR" else "$"


def box_implied_apr_pct(rates: dict, market: str, months: int) -> float:
    """Benchmark plus exchange complex-order-book spread, in percent."""
    is_eur = market == "ESTX50_EUR"
    if is_eur:
        base = float(rates.get("estrPct", FALLBACK_RATES["estrPct"]))
        base += 0.14 if months >= 12 else 0.05
        spread_bps = float(rates.get("eurexSpreadBps", FALLBACK_RATES["eurexSpreadBps"]))
    else:
        base = float(rates.get("sofrPct", FALLBACK_RATES["sofrPct"]))
        spread_bps = float(rates.get("cboeSpreadBps", FALLBACK_RATES["cboeSpreadBps"]))
    return round(base + spread_bps / 100.0, 3)


def section_1256_after_tax_pct(gross_apr_pct: float, tax_pct: float) -> float:
    """Apply the 60/40 Section 1256 split to a short-term rate.

    The long-term half is taxed at half the short-term rate, so the blended
    effective rate is 0.6 * 0.5 * tax + 0.4 * tax, which is 0.7 * tax.
    """
    blended = LONG_TERM_WEIGHT * (tax_pct * 0.5) + SHORT_TERM_WEIGHT * tax_pct
    return round(gross_apr_pct * (1.0 - blended / 100.0), 3)


def ibkr_blended_pct(borrow: float, benchmark_pct: float) -> float:
    """Tiered IBKR Pro blended margin, mirroring the public engine."""
    remaining = max(borrow, 1.0)
    previous_cap = 0.0
    weighted = 0.0
    for cap, spread in IBKR_TIERS:
        if remaining <= 0:
            break
        chunk = min(remaining, cap - previous_cap)
        weighted += chunk * (benchmark_pct + spread)
        remaining -= chunk
        previous_cap = cap
    return round(weighted / max(borrow, 1.0), 3)


def broker_apr_pct(broker: str, borrow: float, rates: dict, market: str) -> float:
    fixed = BROKER_RATES[broker]
    if fixed is not None:
        return float(fixed)
    benchmark = float(
        rates.get("estrPct", FALLBACK_RATES["estrPct"])
        if market == "ESTX50_EUR"
        else rates.get("sofrPct", FALLBACK_RATES["sofrPct"])
    )
    return ibkr_blended_pct(borrow, benchmark)


def build_comparison(borrow: float, broker: str, months: int, tax_pct: float, rates: dict) -> dict:
    market = market_for_broker(broker)
    currency = currency_for_market(market)
    gross_box = box_implied_apr_pct(rates, market, months)
    after_tax_box = (
        gross_box if currency == "EUR" else section_1256_after_tax_pct(gross_box, tax_pct)
    )
    broker_rate = broker_apr_pct(broker, borrow, rates, market)
    years = months / 12.0
    return {
        "broker": broker,
        "brokerLabel": BROKER_LABELS[broker],
        "market": market,
        "currency": currency,
        "borrow": borrow,
        "termMonths": months,
        "ratesSource": rates.get("source", "unknown"),
        "brokerAprPct": broker_rate,
        "boxGrossAprPct": gross_box,
        "boxAfterTaxAprPct": after_tax_box,
        "brokerAnnualCost": round(borrow * broker_rate / 100.0),
        "boxGrossAnnualCost": round(borrow * gross_box / 100.0),
        "boxAfterTaxAnnualCost": round(borrow * after_tax_box / 100.0),
        "annualSavingsGross": round(borrow * (broker_rate - gross_box) / 100.0),
        "annualSavingsAfterTax": round(borrow * (broker_rate - after_tax_box) / 100.0),
        "termSavingsAfterTax": round(borrow * (broker_rate - after_tax_box) / 100.0 * years),
        "trialUrl": TRIAL_URL.format(broker=broker),
        "mcpUrl": MCP_URL,
    }


def render_table(result: dict) -> str:
    sym = currency_symbol(result["currency"])
    money = lambda value: f"{sym}{value:,.0f}"
    rule = "-" * 74
    lines = [
        "Boxline Broker Margin vs Short Box Spread",
        f"Borrow {money(result['borrow'])} | Term {result['termMonths']}m | "
        f"Market {result['market']} | Rates {result['ratesSource']}",
        rule,
        f"{'Financing rail':<34}{'Gross APR':>11}{'After-tax APR':>15}{'Annual cost':>14}",
        rule,
        f"{result['brokerLabel']:<34}{result['brokerAprPct']:>10.2f}%"
        f"{result['brokerAprPct']:>14.2f}%{money(result['brokerAnnualCost']):>14}",
        f"{'Short box spread (4 legs)':<34}{result['boxGrossAprPct']:>10.2f}%"
        f"{result['boxAfterTaxAprPct']:>14.2f}%{money(result['boxAfterTaxAnnualCost']):>14}",
        rule,
        f"Annual savings gross:     {money(result['annualSavingsGross'])}",
        f"Annual savings after tax: {money(result['annualSavingsAfterTax'])}",
        f"Term savings after tax:   {money(result['termSavingsAfterTax'])}",
        rule,
        f"7-day free trial: {result['trialUrl']}",
        f"Live MCP endpoint: {result['mcpUrl']}",
    ]
    if result["currency"] == "EUR":
        lines.insert(6, "EUR rail: Eurex ESTX50 box, no US Section 1256 offset applied.")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare broker margin cost against a short SPX or ESTX50 box spread APR."
    )
    parser.add_argument("--borrow", type=float, required=True, help="Cash amount to borrow")
    parser.add_argument(
        "--broker",
        default="ibkr",
        choices=sorted(BROKER_RATES),
        help="Broker or credit line to compare against",
    )
    parser.add_argument("--months", type=int, default=12, help="Box term in months (default 12)")
    parser.add_argument(
        "--tax",
        type=float,
        default=24.0,
        help="Blended Section 1256 capital gains rate in percent (default 24)",
    )
    parser.add_argument("--offline", action="store_true", help="Skip the live rates fetch")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of a table")
    parser.add_argument(
        "mode",
        nargs="?",
        choices=["live", "offline"],
        help="Optional positional mode, same as --offline when set to offline",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.borrow <= 0:
        print("Borrow amount must be positive.", file=sys.stderr)
        return 2
    if args.months <= 0:
        print("Term months must be positive.", file=sys.stderr)
        return 2
    offline = args.offline or args.mode == "offline"
    rates = fetch_rates(live=not offline)
    result = build_comparison(args.borrow, args.broker, args.months, args.tax, rates)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(render_table(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
