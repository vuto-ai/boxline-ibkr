#!/usr/bin/env python3
"""
Boxline Local IBKR Bridge v2.3 (USD SPX on CBOE + EUR ESTX50 on Eurex)
Runs 100% locally against your own TWS or IB Gateway session, plus standalone
Portfolio Margin & Section 1256 after-tax break-even mode (--compare-pm).
Zero custody. Zero third-party credentials. Never transmits live orders.

Solves IBKR "Guaranteed-to-Lose combination orders are not allowed" note:
In TWS: Global Configuration -> Presets -> Options -> Precautionary Settings ->
uncheck "Bypass Order Precautions" only if needed or route via CBOE/EUREX combo
with explicit limit credit on the 4-leg BAG contract after inspecting WhatIf.

Install:
    pip install ib_async

Examples:
    python3 boxline_sync.py --market spx --port 7496 --bills 15000 --months 12 --open-url
    python3 boxline_sync.py --market estx50 --port 7496 --bills 10000 --months 12 --open-url
    python3 boxline_sync.py --market spx --port 7497 --bills 15000 --months 12 --whatif --csv boxline_basket.csv
"""

import argparse
import calendar
import csv
import datetime as dt
import json
import math
import sys
import urllib.parse
import urllib.request

try:
    from ib_async import IB, ComboLeg, Contract, LimitOrder, Option
    HAS_IB_ASYNC = True
except ImportError:
    IB = ComboLeg = Contract = LimitOrder = Option = None  # type: ignore[assignment]
    HAS_IB_ASYNC = False

BOXLINE_EDGE_ORIGIN = "https://boxline-ibkr.vuto-lilt.workers.dev"
BOXLINE_VERCEL_ORIGIN = "https://boxline-ibkr.vercel.app"
BOXLINE_APP_URL = f"{BOXLINE_EDGE_ORIGIN}/app"


def third_friday_expiry(months_ahead: int) -> tuple[str, int]:
    today = dt.date.today()
    total_months = (today.year * 12 + (today.month - 1)) + months_ahead
    year, month = total_months // 12, (total_months % 12) + 1
    cal = calendar.monthcalendar(year, month)
    fridays = [week[calendar.FRIDAY] for week in cal if week[calendar.FRIDAY] != 0]
    exp_date = dt.date(year, month, fridays[2])
    dte = max(14, (exp_date - today).days)
    return exp_date.strftime("%Y%m%d"), dte


def fetch_boxline_market_rates() -> dict:
    fallback = {
        "sofrPct": 3.91,
        "estrPct": 2.44,
        "spxSpot": 7258.0,
        "estx50Spot": 6171.0,
        "cboeSpreadBps": 28,
        "eurexSpreadBps": 30,
        "treasuryCurve": {
            "m3": 4.38,
            "m6": 4.54,
            "m12": 4.70,
            "m24": 4.78,
            "m36": 4.74,
            "m60": 4.78,
        },
    }
    for origin in (BOXLINE_EDGE_ORIGIN, BOXLINE_VERCEL_ORIGIN):
        try:
            req = urllib.request.Request(
                f"{origin}/api/rates",
                headers={"User-Agent": "boxline-sync/2.2"},
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, dict) and data.get("spxSpot"):
                    return data
        except Exception:
            continue
    return fallback


def pick_matched_rate(market_key: str, months: int, rates: dict) -> float:
    if market_key == "estx50":
        estr = float(rates.get("estrPct", 2.44))
        slope = 0.14 if months >= 12 else 0.05
        spread_bps = float(rates.get("eurexSpreadBps", 30))
        return round(estr + slope + spread_bps / 100.0, 2)

    curve = rates.get("treasuryCurve") or {}
    m24 = float(curve.get("m24", 4.78))
    m36 = float(curve.get("m36", m24))
    m60 = float(curve.get("m60", m36))
    points = [
        (3, float(curve.get("m3", 4.38))),
        (6, float(curve.get("m6", 4.54))),
        (12, float(curve.get("m12", 4.70))),
        (24, m24),
        (36, m36),
        (60, m60),
    ]
    base = points[-1][1]
    if months <= points[0][0]:
        base = points[0][1]
    else:
        for (m1, r1), (m2, r2) in zip(points, points[1:]):
            if m1 <= months <= m2:
                w = (months - m1) / (m2 - m1)
                base = r1 + w * (r2 - r1)
                break
    spread_bps = float(rates.get("cboeSpreadBps", 28))
    return round(base + spread_bps / 100.0, 2)


def build_box_params(market_key: str, target_borrow: int, months: int, spot: float, apr_pct: float) -> dict:
    is_eur = market_key == "estx50"
    symbol = "ESTX50" if is_eur else "SPX"
    exchange = "EUREX" if is_eur else "CBOE"
    currency = "EUR" if is_eur else "USD"
    multiplier = 10 if is_eur else 100

    expiry_ibkr, dte = third_friday_expiry(months)
    years = dte / 365.0
    rate = apr_pct / 100.0
    face_needed = target_borrow * ((1.0 + rate) ** years)

    widths = [50, 100, 250, 500, 1000, 2500, 5000] if is_eur else [25, 50, 100, 250, 500, 1000, 2500]
    width = widths[-1]
    for candidate in widths:
        if math.ceil(face_needed / (candidate * multiplier)) <= 60:
            width = candidate
            break

    tick_step = 10.0 if is_eur else 20.0
    limit_credit = round((width / ((1.0 + rate) ** years)) * tick_step) / tick_step
    credit_per_contract = limit_credit * multiplier

    contracts = max(1, math.ceil(face_needed / (width * multiplier)))
    while credit_per_contract * contracts < target_borrow and contracts < 10_000:
        contracts += 1

    face_value = contracts * width * multiplier
    strike_tick = 50 if is_eur else 25
    spot_tick = int(round(spot / strike_tick) * strike_tick)
    half_width = int(round((width / 2.0) / strike_tick) * strike_tick)
    lower_strike = max(1000, spot_tick - half_width)
    upper_strike = lower_strike + width
    net_proceeds = round(credit_per_contract * contracts, 2)

    return {
        "market": "ESTX50_EUR" if is_eur else "SPX_USD",
        "symbol": symbol,
        "exchange": exchange,
        "currency": currency,
        "multiplier": multiplier,
        "expiryIbkr": expiry_ibkr,
        "daysToExpiry": dte,
        "contracts": contracts,
        "strikeWidth": width,
        "lowerStrike": lower_strike,
        "upperStrike": upper_strike,
        "limitCreditPerContract": limit_credit,
        "faceValue": face_value,
        "estimatedNetProceeds": net_proceeds,
        "targetAprPct": apr_pct,
        "legs": [
            {"action": "SELL", "right": "C", "strike": lower_strike, "symbol": symbol, "exchange": exchange, "currency": currency, "expiry": expiry_ibkr},
            {"action": "BUY", "right": "P", "strike": lower_strike, "symbol": symbol, "exchange": exchange, "currency": currency, "expiry": expiry_ibkr},
            {"action": "BUY", "right": "C", "strike": upper_strike, "symbol": symbol, "exchange": exchange, "currency": currency, "expiry": expiry_ibkr},
            {"action": "SELL", "right": "P", "strike": upper_strike, "symbol": symbol, "exchange": exchange, "currency": currency, "expiry": expiry_ibkr},
        ],
    }


def write_tws_basket_csv(path: str, box: dict) -> None:
    fieldnames = [
        "Action",
        "Quantity",
        "Symbol",
        "SecType",
        "LastTradeDateOrContractMonth",
        "Strike",
        "Right",
        "Exchange",
        "Currency",
        "OrderType",
        "LmtPrice",
        "ComboLimitCredit",
        "TimeInForce",
        "Transmit",
        "Note",
    ]
    combo_credit = f"{-abs(box['limitCreditPerContract']):.2f}"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for leg in box["legs"]:
            writer.writerow(
                {
                    "Action": leg["action"],
                    "Quantity": box["contracts"],
                    "Symbol": leg["symbol"],
                    "SecType": "OPT",
                    "LastTradeDateOrContractMonth": leg["expiry"],
                    "Strike": leg["strike"],
                    "Right": leg["right"],
                    "Exchange": leg["exchange"],
                    "Currency": leg["currency"],
                    "OrderType": "LMT",
                    "LmtPrice": "",
                    "ComboLimitCredit": combo_credit,
                    "TimeInForce": "DAY",
                    "Transmit": "FALSE",
                    "Note": "Stage as 4-leg BAG combo in TWS; never transmit standalone legs",
                }
            )


def run_whatif_preview(ib: IB, box: dict) -> dict:
    opts = [
        Option(
            box["symbol"],
            leg["expiry"],
            leg["strike"],
            leg["right"],
            box["exchange"],
            currency=box["currency"],
            tradingClass="OESX" if box["symbol"] == "ESTX50" else "SPX",
        )
        for leg in box["legs"]
    ]
    qualified = ib.qualifyContracts(*opts)
    if len(qualified) != 4 or any(not getattr(c, "conId", 0) for c in qualified):
        return {"ok": False, "error": f"Could not qualify all 4 {box['symbol']} {box['exchange']} legs for this expiry."}

    bag = Contract(
        symbol=box["symbol"],
        secType="BAG",
        currency=box["currency"],
        exchange=box["exchange"],
        comboLegs=[
            ComboLeg(conId=contract.conId, ratio=1, action=leg["action"], exchange=box["exchange"])
            for contract, leg in zip(qualified, box["legs"])
        ],
    )
    order = LimitOrder(
        action="BUY",
        totalQuantity=box["contracts"],
        lmtPrice=-abs(box["limitCreditPerContract"]),
        tif="DAY",
        transmit=False,
        whatIf=True,
    )
    state = ib.whatIfOrder(bag, order)
    return {
        "ok": True,
        "initMarginChange": getattr(state, "initMarginChange", None),
        "maintMarginChange": getattr(state, "maintMarginChange", None),
        "equityWithLoanAfter": getattr(state, "equityWithLoanAfter", None),
        "commission": getattr(state, "commission", None),
        "warningText": getattr(state, "warningText", ""),
    }


def _is_num(v: str) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def run_compare_pm(market_arg: str, borrow: float, nlv: float, months: int, tax_pct: float, as_json: bool) -> None:
    market_key = "ESTX50_EUR" if market_arg == "estx50" else "SPX_USD"
    ccy = "EUR" if market_arg == "estx50" else "USD"
    sym = "EUR " if ccy == "EUR" else "$"
    quote_payload = None
    qs = urllib.parse.urlencode(
        {
            "borrow": int(round(borrow)),
            "months": months,
            "nlv": int(round(nlv)),
            "market": market_key,
            "tax": tax_pct,
        }
    )
    for origin in (BOXLINE_EDGE_ORIGIN, BOXLINE_VERCEL_ORIGIN):
        try:
            req = urllib.request.Request(
                f"{origin}/api/quote?{qs}",
                headers={"User-Agent": "boxline-sync/2.2"},
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, dict) and data.get("ok") and data.get("quote"):
                    quote_payload = data
                    break
        except Exception:
            continue

    rates = quote_payload["market"] if quote_payload else fetch_boxline_market_rates()
    q = quote_payload["quote"] if quote_payload else None
    benchmark = float(rates.get("estrPct", 2.44) if ccy == "EUR" else rates.get("sofrPct", 3.91))
    box_gross_apr = float(q["impliedAprPct"]) if q else round(pick_matched_rate(market_arg, months, rates), 2)
    box_after_tax_apr = (
        float(q["afterTaxAprPct"])
        if q
        else round(box_gross_apr * (1.0 - (0.0 if ccy == "EUR" else tax_pct / 100.0)), 2)
    )
    ibkr_pm_apr = round(benchmark + (0.95 if borrow <= 1_000_000 else 0.72), 2)
    syntheticfi_apr = round(box_gross_apr + 0.50, 2)
    private_bank_apr = round(benchmark + 1.85, 2)

    years = months / 12.0
    box_after_tax_cost = round(borrow * (box_after_tax_apr / 100.0) * years)
    pm_personal_cash_cost = round(borrow * (ibkr_pm_apr / 100.0) * years)
    syntheticfi_after_tax_cost = round(
        borrow * ((box_after_tax_apr + 0.50) / 100.0) * years
    )
    boxline_annual_fee = 1990
    deep_link = f"{BOXLINE_EDGE_ORIGIN}/?nlv={int(round(nlv))}&borrow={int(round(borrow))}&term={months}&market={market_key}"

    result = {
        "version": "2.2.0",
        "market": market_key,
        "currency": ccy,
        "portfolioNlv": int(round(nlv)),
        "borrowAmount": int(round(borrow)),
        "termMonths": months,
        "effectiveCapGainsTaxPct": tax_pct,
        "benchmarkPct": benchmark,
        "options": {
            "boxlineSelfDirectedBox": {
                "grossAprPct": box_gross_apr,
                "afterTaxPersonalCashAprPct": box_after_tax_apr,
                "termAfterTaxCost": box_after_tax_cost,
                "softwareFeeAnnualUsd": boxline_annual_fee,
                "taxNote": "Section 1256 60/40 capital loss on Form 6781 offsets capital gains even on personal cash withdrawals"
                if ccy == "USD"
                else "Unlocks withdrawable EUR cash on IBIE accounts where direct margin cash withdrawals are blocked",
            },
            "ibkrFloatingMarginPersonalCash": {
                "grossAprPct": ibkr_pm_apr,
                "afterTaxPersonalCashAprPct": ibkr_pm_apr,
                "termAfterTaxCost": pm_personal_cash_cost,
                "taxNote": "IRC Sec 163(d) makes margin interest 0% deductible when proceeds fund personal spend, taxes, or real estate",
            },
            "managedRiaBox050Bps": {
                "grossAprPct": syntheticfi_apr,
                "afterTaxPersonalCashAprPct": round(box_after_tax_apr + 0.50, 2),
                "termAfterTaxCost": syntheticfi_after_tax_cost,
                "extraAumFeeVsFlatAnnual": round(borrow * 0.005 * years) - boxline_annual_fee,
            },
            "privateBankSbloc": {
                "grossAprPct": private_bank_apr,
            },
        },
        "netSavingsVsFloatingMarginAfterTax": pm_personal_cash_cost - box_after_tax_cost,
        "liveCalculatorUrl": deep_link,
    }

    if as_json:
        print(json.dumps(result, indent=2))
        return

    print(f"Boxline v2.3.1 Portfolio Margin & After-Tax Box Comparator ({market_key})")
    print(
        f"Book: {sym}{int(round(nlv)):,} NLV | Borrow: {sym}{int(round(borrow)):,} | Term: {months}m | Benchmark: {benchmark:.2f}%"
    )
    print("-" * 78)
    print(f"{'Financing Rail (Personal Cash Withdrawal)':<42} {'Gross APR':>10} {'After-Tax':>10} {'Term Cost':>13}")
    print("-" * 78)
    print(
        f"{'4-Leg Short Box (Sec 1256 Form 6781)' if ccy == 'USD' else '4-Leg Eurex ESTX50 Short Box':<42} "
        f"{box_gross_apr:>9.2f}% {box_after_tax_apr:>9.2f}% {sym + format(box_after_tax_cost, ','):>13}"
    )
    print(
        f"{'IBKR Floating PM/Tiered Margin (0% ded.)':<42} "
        f"{ibkr_pm_apr:>9.2f}% {ibkr_pm_apr:>9.2f}% {sym + format(pm_personal_cash_cost, ','):>13}"
    )
    print(
        f"{'0.50% AUM RIA Box Wrapper (SyntheticFi)':<42} "
        f"{syntheticfi_apr:>9.2f}% {box_after_tax_apr + 0.50:>9.2f}% {sym + format(syntheticfi_after_tax_cost, ','):>13}"
    )
    print("-" * 78)
    print(
        f"After-tax savings vs floating IBKR margin on personal cash: {sym}{pm_personal_cash_cost - box_after_tax_cost:,}"
    )
    print(f"Live interactive curve & WhatIf TWS Basket CSV: {deep_link}")


def connection_hint(port: int) -> str:
    if port == 4001:
        return (
            "IB Gateway is not accepting API connections on 4001. Open IB Gateway, log in, then "
            "Configure > Settings > API > check Enable ActiveX and Socket Clients and allow 127.0.0.1."
        )
    if port == 7497:
        return (
            "TWS paper is not accepting API connections on 7497. In TWS paper, Global Configuration > "
            "API > Settings > check Enable ActiveX and Socket Clients and allow 127.0.0.1."
        )
    if port == 7496:
        return (
            "TWS live is not accepting API connections on 7496. In TWS, Global Configuration > "
            "API > Settings > check Enable ActiveX and Socket Clients and allow 127.0.0.1."
        )
    return (
        "Check that the app is running, API access is enabled, and the port matches 4001 (Gateway), "
        "7497 (TWS paper) or 7496 (TWS live)."
    )



def run_doctor(host: str = "127.0.0.1", as_json: bool = False) -> int:
    import socket
    import importlib.util
    import json
    import urllib.request
    import sys

    PORTS = [
        (4001, "IB Gateway (Live)"),
        (4002, "IB Gateway (Paper)"),
        (7496, "TWS (Live)"),
        (7497, "TWS (Paper)"),
    ]
    RATES_URL = "https://boxline-ibkr.vuto-lilt.workers.dev/api/rates"

    def _port_open(port: int) -> bool:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.35)
        try:
            return sock.connect_ex((host, port)) == 0
        except OSError:
            return False
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def _module_installed(name: str) -> bool:
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            return False

    def _check_rates():
        try:
            req = urllib.request.Request(
                RATES_URL,
                headers={"User-Agent": "boxline-sync-doctor/1.0", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
            if not isinstance(payload, dict):
                return False, {}
            rates = {
                "sofrPct": payload.get("sofrPct"),
                "estrPct": payload.get("estrPct"),
                "spxSpot": payload.get("spxSpot"),
            }
            return True, rates
        except Exception:
            return False, {}

    ports = [{"port": p, "label": label, "open": _port_open(p)} for p, label in PORTS]
    open_ports = [entry["port"] for entry in ports if entry["open"]]

    ib_async_installed = _module_installed("ib_async")
    ib_insync_installed = _module_installed("ib_insync")
    live_rates_ok, rates = _check_rates()

    if 4002 in open_ports:
        recommended_command = "python3 boxline_sync.py --port 4002 --whatif"
        next_action = "Paper Gateway is listening. Run the recommended command."
    elif 4001 in open_ports:
        recommended_command = "python3 boxline_sync.py --port 4001 --whatif"
        next_action = "Live Gateway is listening. Run the recommended command."
    elif 7497 in open_ports:
        recommended_command = "python3 boxline_sync.py --port 7497 --whatif"
        next_action = "Paper TWS is listening. Run the recommended command."
    elif 7496 in open_ports:
        recommended_command = "python3 boxline_sync.py --port 7496 --whatif"
        next_action = "Live TWS is listening. Run the recommended command."
    else:
        recommended_command = "python3 boxline_sync.py --compare-pm"
        next_action = (
            "No IBKR API port is open. In IB Gateway open Configure > Settings > API > Settings, "
            "enable ActiveX and Socket Clients, allow 127.0.0.1, then rerun this doctor."
        )

    if as_json:
        report = {
            "host": host,
            "ports": ports,
            "openPorts": open_ports,
            "ibAsyncInstalled": ib_async_installed,
            "ibInsyncInstalled": ib_insync_installed,
            "liveRatesOk": live_rates_ok,
            "recommendedCommand": recommended_command,
            "nextAction": next_action,
        }
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
        return 0

    out = []
    out.append("Boxline Sync Doctor")
    out.append("host: " + host)
    out.append("")
    out.append("Port scan (0.35s timeout)")
    for entry in ports:
        status = "OPEN" if entry["open"] else "closed"
        out.append("  %d  %-20s %s" % (entry["port"], entry["label"], status))
    out.append("")
    out.append("Python driver")
    if ib_async_installed:
        out.append("  ib_async installed")
    elif ib_insync_installed:
        out.append("  ib_insync installed (legacy), upgrade with: pip install ib_async")
    else:
        out.append("  no driver found, install with: pip install ib_async")
    out.append("")
    out.append("Live benchmark feed (NY Fed SOFR / ECB ESTR)")
    if live_rates_ok:
        out.append(
            "  reachable  sofrPct=%s  estrPct=%s  spxSpot=%s"
            % (rates.get("sofrPct"), rates.get("estrPct"), rates.get("spxSpot"))
        )
    else:
        out.append("  unreachable (offline is fine, cached rates will be used)")
    out.append("")
    out.append("Next command")
    out.append("  " + recommended_command)
    if not open_ports:
        out.append("")
        out.append("No API port open. Fix in IB Gateway:")
        out.append("  Configure > Settings > API > Settings > Enable ActiveX and Socket Clients")
        out.append("  Allow connection from 127.0.0.1, then rerun this doctor.")
        out.append("  Offline compare needs no TWS: python3 boxline_sync.py --compare-pm")
    out.append("")
    sys.stdout.write("\n".join(out) + "\n")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Boxline local IBKR telemetry + USD SPX / EUR ESTX50 box planner v2.3")
    parser.add_argument("--market", choices=["spx", "estx50"], default="spx", help="spx (USD CBOE) or estx50 (EUR Eurex for IBIE)")
    parser.add_argument("--host", default="127.0.0.1", help="IB Gateway / TWS host")
    parser.add_argument("--port", type=int, default=4001, help="4001 IB Gateway, 7497 TWS paper, 7496 TWS live")
    parser.add_argument("--client-id", type=int, default=42, help="API client ID")
    parser.add_argument("--bills", type=float, default=15000.0, help="Monthly credit card bills in account currency")
    parser.add_argument("--borrow", type=float, default=500000.0, help="Target box borrow amount for --compare-pm")
    parser.add_argument("--nlv", type=float, default=6000000.0, help="Portfolio NLV for --compare-pm")
    parser.add_argument("--tax", type=float, default=24.0, help="Effective Section 1256 60/40 blended cap-gains tax rate (%%)")
    parser.add_argument("--doctor", action="store_true", help="Scan local IB Gateway/TWS ports (4001/4002/7496/7497), check ib_async, and print exact next command")
    parser.add_argument("--compare-pm", action="store_true", help="Run standalone Portfolio Margin vs Short Box after-tax comparison (no TWS needed)")
    parser.add_argument("--json", action="store_true", help="Output JSON in --compare-pm mode")
    parser.add_argument(
        "--months",
        type=int,
        choices=[3, 6, 9, 12, 24, 36, 60],
        default=12,
        help="Box spread duration in months (3, 6, 9, 12, 24, 36, 60)",
    )
    parser.add_argument("--rate", type=float, default=None, help="Override target box borrow APR (%%)")
    parser.add_argument("--whatif", action="store_true", help="Run IBKR non-transmitting whatIfOrder margin preview")
    parser.add_argument("--csv", default="", help="Write untransmitted TWS Basket CSV to path")
    parser.add_argument("--open-url", action="store_true", help="Print privacy-safe browser #hash URL for Boxline")
    args = parser.parse_args()

    if args.doctor:
        raise SystemExit(run_doctor(host=args.host, as_json=args.json))
    if args.compare_pm:
        run_compare_pm(args.market, args.borrow, args.nlv, args.months, args.tax, args.json)
        return

    if not HAS_IB_ASYNC:
        print("Missing dependency for live TWS/IB Gateway mode: run `pip install ib_async` first (or use `--compare-pm`).", file=sys.stderr)
        sys.exit(1)

    market = fetch_boxline_market_rates()
    apr_pct = args.rate if args.rate is not None else pick_matched_rate(args.market, args.months, market)
    spot = float(market.get("estx50Spot", 6171.0) if args.market == "estx50" else market.get("spxSpot", 7258.0))
    ccy = "EUR" if args.market == "estx50" else "USD"

    ib = IB()
    try:
        ib.connect(args.host, args.port, clientId=args.client_id, readonly=not args.whatif, timeout=8)
    except Exception as exc:
        print(f"Could not connect to IBKR at {args.host}:{args.port}: {exc}", file=sys.stderr)
        print(connection_hint(args.port), file=sys.stderr)
        sys.exit(2)

    try:
        rows = [
            row
            for row in ib.accountSummary()
            if row.currency in (ccy, "BASE") and _is_num(row.value)
        ]
        summary: dict[str, float] = {}
        for row in rows:
            if row.currency == ccy:
                summary[row.tag] = float(row.value)
        for row in rows:
            if row.currency == "BASE":
                summary[row.tag] = float(row.value)
        nlv = summary.get("NetLiquidation", 0.0)
        excess = summary.get("ExcessLiquidity", 0.0)
        cash = summary.get("TotalCashValue", 0.0)
        maint = summary.get("MaintMarginReq", 0.0)
        sma = summary.get("SMA", 0.0)

        target_borrow = max(10_000, int(math.ceil((args.bills * args.months) / 10_000.0) * 10_000))
        cushion_pct = (excess / nlv * 100.0) if nlv > 0 else 0.0
        box = build_box_params(args.market, target_borrow, args.months, spot, apr_pct)

        if args.csv:
            write_tws_basket_csv(args.csv, box)

        whatif_result = None
        if args.whatif:
            try:
                whatif_result = run_whatif_preview(ib, box)
            except Exception as exc:
                whatif_result = {"ok": False, "error": str(exc)}

        report = {
            "schema": "boxline-ibkr-snapshot-v2.1",
            "market": box["market"],
            "currency": ccy,
            "unit": ccy,
            "mode": "whatif_preview_no_transmit" if args.whatif else "read_only_local_bridge",
            "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
            "netLiquidationUsd": round(nlv, 2),
            "excessLiquidityUsd": round(excess, 2),
            "settledCashUsd": round(cash, 2),
            "maintMarginReqUsd": round(maint, 2),
            "smaUsd": round(sma, 2),
            "excessCushionPct": round(cushion_pct, 2),
            "recommendedBoxBorrowUsd": target_borrow,
            "boxProposal": box,
            "whatIfMarginPreview": whatif_result,
            "ibkrRejectTip": "If TWS displays 'Guaranteed-to-Lose combination orders are not allowed', route as a single 4-leg CBOE/EUREX BAG with negative limit credit or check TWS Order Precautions.",
            "note": "Dry-run only. Zero orders transmitted. Paste this JSON in Boxline -> IBKR Bridge (stays 100% local in browser).",
        }
        if args.csv:
            report["twsBasketCsvPath"] = args.csv

        if args.open_url:
            frag = urllib.parse.urlencode(
                {
                    "nlv": int(round(nlv)),
                    "borrow": target_borrow,
                    "term": args.months,
                    "cash": int(round(max(0.0, cash))),
                    "market": box["market"],
                }
            )
            report["localBrowserImportUrl"] = f"{BOXLINE_APP_URL}#{frag}"

        print(json.dumps(report, indent=2))
    finally:
        ib.disconnect()


if __name__ == "__main__":
    main()
