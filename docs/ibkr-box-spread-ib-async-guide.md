# Pricing and Verifying 4-Leg SPX & ESTX50 Box Spreads on Interactive Brokers with Python ib_async

A short box spread is a synthetic zero coupon loan. You sell a call spread and sell a put spread at the same two strikes, collect a credit today, and owe exactly the strike width at expiration. On SPX the 1 year market clears near 4.96% implied pre tax, which is roughly 3.77% after tax once Section 1256 60/40 treatment is applied. That beats every broker margin desk on the same day: IBKR Pro blended USD margin sits near 5.01% floating, Schwab PAL lists about 6.78%, Fidelity SBLOC about 6.23%.

The engineering problem is not the math. It is getting four legs into TWS as one atomic combo without tripping a precaution reject, and verifying the fill against a real overnight benchmark instead of a stale guess.

## The structure, and why the index matters

For strikes K1 < K2 on the same expiry:

1. SELL K1 Call
2. BUY K1 Put
3. BUY K2 Call
4. SELL K2 Put

Net delta is near zero, net vega is near zero, and the position is worth exactly K2 minus K1 at expiry. You are long the credit and short the width.

Use SPX (CBOE) or ESTX50 (Eurex), never SPY or a single name. Both index products are European exercise and cash settled, so there is no early assignment window and no share delivery. A short call cannot be pulled away from you on a dividend date, and a short put cannot hand you 100 shares of something you did not want. For European IBIE accounts this is also the only clean path to settled cash, because IBKR Ireland blocks direct margin cash withdrawals while option premium credits settle as real EUR.

## Read only pricing with ib_async

The snippet below never transmits an order. It pulls the live benchmark from the Boxline quote API, qualifies four contracts, and asks TWS for a margin preview through `whatIfOrder()` with `transmit=False`.

```python
import asyncio
import json
import urllib.request

from ib_async import IB, ComboLeg, Contract, LimitOrder, Option

API = "https://useboxline.com/api/quote"


def live_benchmark(market: str = "SPX_USD") -> dict:
    with urllib.request.urlopen(f"{API}?market={market}&borrow=500000&nlv=3000000&term=12&tax=24", timeout=15) as resp:
        data = json.load(resp)
    m = data["market"]
    return {
        "sofr": m["sofrPct"],
        "estr": m["estrPct"],
        "implied": data["quote"]["impliedAprPct"],
        "after_tax": data["quote"]["afterTaxAprPct"],
        "legs": data["quote"]["legs"],
        "expiry": data["quote"]["expiryIbkr"],
        "contracts": data["quote"]["contracts"],
        "credit": data["quote"]["limitCreditPerContract"],
    }


async def preview(market: str = "SPX_USD", port: int = 7497) -> None:
    q = live_benchmark(market)
    symbol = "SPX" if market == "SPX_USD" else "ESTX50"
    exchange = "CBOE" if symbol == "SPX" else "EUREX"
    currency = "USD" if symbol == "SPX" else "EUR"
    trading_class = "SPX" if symbol == "SPX" else "OESX"

    ib = IB()
    await ib.connectAsync("127.0.0.1", port, clientId=91, readonly=True)
    try:
        opts = [
            Option(symbol, q["expiry"], leg["strike"], leg["right"],
                   exchange, currency=currency, tradingClass=trading_class)
            for leg in q["legs"]
        ]
        qualified = await ib.qualifyContractsAsync(*opts)
        if len(qualified) != 4 or any(not c.conId for c in qualified):
            raise RuntimeError("Could not qualify all four legs")

        bag = Contract(
            symbol=symbol, secType="BAG", currency=currency, exchange=exchange,
            comboLegs=[
                ComboLeg(conId=c.conId, ratio=1, action=leg["action"], exchange=exchange)
                for c, leg in zip(qualified, q["legs"])
            ],
        )
        order = LimitOrder(
            action="BUY",
            totalQuantity=q["contracts"],
            lmtPrice=-abs(q["credit"]),
            tif="DAY",
            transmit=False,
            whatIf=True,
        )
        state = await ib.whatIfOrderAsync(bag, order)
        print(f"SOFR {q['sofr']}% ESTR {q['estr']}%")
        print(f"implied {q['implied']:.2f}% after tax {q['after_tax']:.2f}%")
        print(f"init margin {state.initMarginChange} maint {state.maintMarginChange}")
        print(f"commission {state.commission} warnings {state.warningText!r}")
    finally:
        ib.disconnect()


asyncio.run(preview())
```

Two details that matter. The combo order is a `BUY` with a negative limit price, because a credit combo is bought for less than zero. And `readonly=True` on the connection guarantees the socket cannot place anything even if you forget a flag.

## The "Guaranteed to Lose" reject

TWS refuses a short box with `Guaranteed-to-Lose combination orders are not allowed`. The message is accurate and unhelpful: a short box always has a negative maximum payoff, so the combo looks like a guaranteed loss to a naive risk check.

The fix is staging, not math:

1. Open Global Configuration, Presets, Options, Precautionary Settings, and enable combo order precautions rather than blanket blocking.
2. Build the four legs as a single BAG combo in the Combo Builder, never as four standalone option tickets.
3. Enter the net credit as a negative limit on the combo, then run the What If preview before submitting.
4. If the reject persists, route the BAG explicitly to CBOE or EUREX instead of SMART.

## Cost comparison

| Route | All-in 1Y cost on 500k borrowed (pre-tax) | Software / RIA fee | Custody |
| --- | --- | --- | --- |
| IBKR Pro margin (~5.01% floating) | about 25,050 USD | 0 USD | Broker holds assets |
| Fidelity SBLOC (~6.23% floating) | about 31,150 USD | 0 USD | Broker holds assets |
| Schwab PAL (~6.78% list floating) | about 33,900 USD | 0 USD | Broker holds assets |
| SPX box (4.96%) + SyntheticFi (0.50% AUM) | about 27,300 USD | 2,500 USD/yr | RIA linked to account |
| SPX box (4.96%) + Haven Finance (0.45% AUM) | about 27,050 USD | 2,250 USD/yr | RIA linked to account |
| SPX box (4.96%) + Boxline Annual (flat) | about 26,790 USD (about 20,840 USD after-tax Sec 1256) | 1,990 USD/yr flat | You keep the account |

The flat fee only wins above a threshold. Against 0.50% that break even is about 398,000 USD borrowed, and against 0.45% about 442,000 USD. For an RIA running many sub accounts, the 1,500 USD per month desk breaks even at 3.6M USD of aggregate client borrowing at 0.50%, and 4.0M USD at 0.45%. Below those numbers a percentage wrapper is cheaper, and pretending otherwise is marketing.

- Live calculator and TWS basket CSV export: https://useboxline.com/app
- Boxline vs BoxTrades: https://useboxline.com/boxtrades-alternative
- IBKR SBLOC alternative: https://useboxline.com/ibkr-sbloc-alternative
- MIT licensed CLI and MCP server: https://github.com/vuto-ai/boxline-ibkr

## Caveats

Reg-T or Portfolio Margin approval (with options Level 3/4) is required; Reg-T supports short SPX boxes at tighter LTV than Portfolio Margin, and IBKR can raise the haircut on a box during stress. Early exit before expiry means paying the spread twice. The 60/40 treatment applies to broad based index options under Section 1256 and is reported on Form 6781, which is a different tax profile from ordinary margin interest.

Informational software and tax math illustration only. Not investment or tax advice. Verify live CBOE and Eurex quotes before submitting anything.
