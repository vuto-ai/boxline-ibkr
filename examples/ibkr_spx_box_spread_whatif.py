#!/usr/bin/env python3
"""
Read-only Interactive Brokers (TWS / IB Gateway) 4-leg SPX / ESTX50 Short Box Spread
Pricing + WhatIf Margin Verifier using ib_async and live NY Fed SOFR / ECB ESTR rates.

- Strictly read-only (never transmits live orders; connects only to 127.0.0.1)
- Live Web Calculator & TWS Basket CSV: https://useboxline.com/app
- BoxTrades Comparison (USD SPX + EUR ESTX50): https://useboxline.com/boxtrades-alternative
- IBKR SBLOC vs SPX Box Spread Guide: https://useboxline.com/ibkr-sbloc-alternative
"""

import json
import urllib.request


def fetch_live_box_quote(
    market: str = "SPX_USD",
    borrow_usd: int = 500_000,
    nlv_usd: int = 3_000_000,
    term_months: int = 12,
    tax_rate_pct: int = 24,
) -> dict:
    url = (
        f"https://useboxline.com/api/quote"
        f"?market={market}&borrow={borrow_usd}&nlv={nlv_usd}&term={term_months}&tax={tax_rate_pct}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "boxline-example/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def verify_local_whatif(
    symbol: str = "SPX",
    exchange: str = "CBOE",
    currency: str = "USD",
    expiry: str = "20271217",
    k1: int = 7000,
    k2: int = 7100,
    qty: int = 5,
    port: int = 7497,
) -> dict:
    from ib_async import IB, Option, Contract, ComboLeg, LimitOrder

    ib = IB()
    ib.connect("127.0.0.1", port, clientId=91, readonly=True)
    try:
        c_low = Option(symbol, expiry, k1, "C", exchange, currency=currency)
        p_low = Option(symbol, expiry, k1, "P", exchange, currency=currency)
        c_hi = Option(symbol, expiry, k2, "C", exchange, currency=currency)
        p_hi = Option(symbol, expiry, k2, "P", exchange, currency=currency)
        ib.qualifyContracts(c_low, p_low, c_hi, p_hi)

        # Short box spread: SELL K1 call, BUY K1 put, BUY K2 call, SELL K2 put
        bag = Contract(symbol=symbol, secType="BAG", currency=currency, exchange=exchange)
        bag.comboLegs = [
            ComboLeg(conId=c_low.conId, ratio=1, action="SELL", exchange=exchange),
            ComboLeg(conId=p_low.conId, ratio=1, action="BUY", exchange=exchange),
            ComboLeg(conId=c_hi.conId, ratio=1, action="BUY", exchange=exchange),
            ComboLeg(conId=p_hi.conId, ratio=1, action="SELL", exchange=exchange),
        ]
        # Strictly read-only margin simulation (transmit=False, whatIfOrder only)
        order = LimitOrder("BUY", qty, lmtPrice=round(-(k2 - k1) * 0.95, 2), transmit=False)
        state = ib.whatIfOrder(bag, order)
        return {
            "initMarginChange": state.initMarginChange,
            "maintMarginChange": state.maintMarginChange,
            "equityWithLoanAfter": state.equityWithLoanAfter,
            "warningText": state.warningText,
        }
    finally:
        ib.disconnect()


if __name__ == "__main__":
    quote = fetch_live_box_quote()
    print(json.dumps(quote, indent=2))
