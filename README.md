# boxline-ibkr: Non-Custodial IBKR Box Spread & WhatIf Margin CLI

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-vuto-ai-boxline-ibkr-41c4ed69/badge.svg)](https://www.tensorblock.co/mcp/servers/github-vuto-ai-boxline-ibkr-41c4ed69)

[![Boxline MCP connector](https://glama.ai/mcp/connectors/app.vercel.boxline-ibkr/boxline/badges/score.svg)](https://glama.ai/mcp/connectors/app.vercel.boxline-ibkr/boxline)
[![Listed on AllMCPs](https://allmcps.com/api/badge/boxline-ibkr-box-spread-options-desk-mcp?style=shield)](https://allmcps.com/mcp/boxline-ibkr-box-spread-options-desk-mcp)
[![nohumans x402 status](https://nohumans.directory/badge/cca8f021-cd8.svg)](https://nohumans.directory/l/cca8f021-cd8)
[![x402 Trust Verified Provider](https://img.shields.io/badge/x402--trust-Verified%20Provider-10b981)](https://x402-trust.com/verify/useboxline.com)
[![Live SPX 1Y Box Rate](https://useboxline.com/api/badge?market=SPX_USD&term=12)](https://useboxline.com/?market=SPX_USD) [![Live ESTX50 1Y Box Rate](https://useboxline.com/api/badge?market=ESTX50_EUR&term=12)](https://useboxline.com/?market=ESTX50_EUR) [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/vuto-ai/boxline-ibkr/blob/main/notebooks/spx_estx50_box_spread_study_dec2026.ipynb)

Price 4-leg European cash-settled short box spreads inside Interactive Brokers (**USD SPX on CBOE** + **EUR ESTX50 on Eurex**), inspect live `whatIfOrder` initial and maintenance margin impacts strictly on `127.0.0.1`, and export untransmitted TWS Basket CSVs (`Transmit=FALSE`).

- **Live Web Calculator & $0 7-Day Free Trial**: [https://useboxline.com](https://useboxline.com) · [Reproducible Colab Study](https://colab.research.google.com/github/vuto-ai/boxline-ibkr/blob/main/notebooks/spx_estx50_box_spread_study_dec2026.ipynb)
- **Live JSON Rates & Dual-Rail x402 / Tempo MPP API**: [https://useboxline.com/api/rates](https://useboxline.com/api/rates) · [OpenAPI 3.1](https://useboxline.com/openapi.json) · [x402 Trust Verified](https://x402-trust.com/verify/useboxline.com)
- **Official MCP Registry (`com.useboxline/boxline` v1.3.0)**: `https://useboxline.com/api/mcp`

## 1 Command Quickstart: Broker Margin vs Box Spread APR

Zero dependencies, stdlib only, no account or API key needed. Compare what your broker charges on a cash borrow against the live CBOE SPX or Eurex ESTX50 box spread implied APR, including the IRS Section 1256 after-tax view:

```bash
curl -fsSL https://useboxline.com/boxline_margin_check.py -o boxline_margin_check.py
python3 boxline_margin_check.py --borrow 500000 --broker schwab
```

Supported brokers: `ibkr`, `schwab`, `fidelity`, `etrade`, `wealthfront`, `eu_lombard`. Add `--json` for machine output, `--months 24` for a longer term, or `--offline` to skip the live rates fetch. Every run prints your direct trial link (`https://useboxline.com/?broker=<broker>`) and the live MCP endpoint (`https://useboxline.com/api/mcp`).

## Broker Margin vs SPX Box Spreads ($200,000 Borrowed)

| Venue | Headline Rate | Annual Interest | Boxline Comparison Guide |
| :--- | :--- | :--- | :--- |
| **E*TRADE Margin** | `11.70%` | `$23,400/yr` | [E*TRADE vs SPX Box](https://useboxline.com/etrade-margin-rates-vs-box-spread) |
| **Schwab Margin** | `11.50%` | `$23,000/yr` | [Schwab vs SPX Box](https://useboxline.com/schwab-margin-rates-vs-box-spread) |
| **Fidelity Margin** | `11.33%` | `$22,660/yr` | [Interactive Broker Switcher](https://useboxline.com/?broker=fidelity) |
| **Wealthfront PLOC** | `8.15%` | `$16,300/yr` | [Wealthfront PLOC vs SPX Box](https://useboxline.com/wealthfront-portfolio-line-of-credit-vs-box-spread) |
| **IBKR Pro Blended** | `6.83%` | `$13,660/yr` | [IBKR vs SPX Box](https://useboxline.com/?broker=ibkr) |
| **SPX Short Box (Section 1256 After-Tax)** | **`~3.12%`** | **`~$6,240/yr`** | [Live Calculator ($0 7-Day Trial)](https://useboxline.com/) |

## Why Boxline Exists

1. **Zero RIA Custody or 0.50% AUM Drag**: Advisory box-spread wrappers charge ~0.50%/yr on borrowed principal and require linking an external advisor to your brokerage account ([Break-Even Calculator vs SyntheticFi](https://useboxline.com/syntheticfi-alternative) · [vs Haven Finance](https://useboxline.com/haven-finance-alternative)). Above $398,000 borrowed, flat software beats a 0.50% percentage fee every year.
2. **IBIE (EU) Margin Cash Withdrawal Workaround**: Interactive Brokers Ireland restricts direct margin cash withdrawals. A 4-leg European cash-settled **ESTX50** short box on Eurex credits settled EUR option proceeds near **ECB ESTR + 30 bps** without selling appreciated equities ([IBIE EU Eurex Playbook](https://useboxline.com/ibie-eu-box-spread)).
3. **Fix IBKR `"Guaranteed-to-Lose combination orders are not allowed"`**: Short box spreads borrow cash today and repay fixed face value at expiration. Routing all 4 legs (`[SELL Call K1, BUY Put K1, BUY Call K2, SELL Put K2]`) as one atomic CBOE/Eurex `BAG` combo with `BUY` + negative limit credit and running `whatIfOrder` first eliminates blind TWS rejects ([IBKR Combo Reject Fix](https://useboxline.com/ibkr-guaranteed-to-lose-fix)).
4. **IRC Section 1256 (60/40 Form 6781) After-Tax Math**: SPX index options report 60% long-term / 40% short-term capital gain or loss regardless of holding period, unlike non-deductible personal consumption margin interest ([Section 1256 Calculator](https://useboxline.com/spx-section-1256-tax-calculator)).
5. **Keep Your Existing Cards Globally**: Wrap Amex, Chase, Wise, or Revolut across IBLLC (US), IBIE (EU), IBUK (UK), IBSG (SG), and IBHK (HK) instead of switching to a $300/yr US-only broker card ([vs Karta Visa](https://useboxline.com/karta-ibkr-alternative)).

## Security & Zero-Custody Architecture

- Connects strictly to `127.0.0.1` against your own local TWS or IB Gateway socket (`7496` live read-only, `7497` paper, `4001`/`4002` IB Gateway).
- **Never transmits live orders**: read-only telemetry by default; `--whatif` calls IBKR's dry-run `whatIfOrder` margin preview with `transmit=False`, and `--csv` writes `Transmit=FALSE`.
- **Zero telemetry upload**: your account ID, Net Liquidation Value, and margin numbers never leave your machine (`--open-url` passes figures strictly via browser-only `#hash` fragment).

## Quickstart

```bash
curl -fsSL https://useboxline.com/boxline_sync.py -o boxline_sync.py

# 0. Standalone Portfolio Margin vs Short SPX Box after-tax break-even (zero TWS needed!)
python3 boxline_sync.py --compare-pm --borrow 500000 --nlv 6000000 --months 12

# Optional: install ib_async for live local TWS / IB Gateway 127.0.0.1 dry-run checks
pip install ib_async

# 1. Read-only USD SPX 12-month box quote + local browser workspace #hash URL
python3 boxline_sync.py --market spx --port 7496 --bills 20000 --months 12 --open-url

# 2. IBIE / EU EUR ESTX50 Eurex box + dry-run WhatIf margin check + TWS Basket CSV
python3 boxline_sync.py --market estx50 --port 7497 --bills 15000 --months 12 --whatif --csv boxline_estx50.csv

# 3. 3-year or 5-year fixed-term SPX box ladder check
python3 boxline_sync.py --market spx --port 7497 --bills 25000 --months 60 --whatif
```

## Use in Claude Code, Cursor, or Quant Agents (MCP)

Boxline is published on the Official Model Context Protocol Registry (`com.useboxline/boxline` v1.3.0) as a zero-auth streamable HTTP MCP server:

```json
{
  "mcpServers": {
    "boxline-ibkr": {
      "type": "http",
      "url": "https://useboxline.com/api/mcp"
    }
  }
}
```

Available live tools:
- `get_live_sofr_and_estr_rates`: Live NY Fed SOFR, ECB ESTR, US Treasury 3M-5Y par yield curve, SPX & ESTX50 spot.
- `price_ibkr_short_box_spread`: Exact 4-leg strikes, implied APR, Section 1256 after-tax APR, and untransmitted TWS Basket CSV.
- `get_box_spread_term_curve`: Full 3M to 5Y box spread term structure vs tiered IBKR Pro margin.
- `compare_syntheticfi_karta_break_even`: Dollar break-even vs 0.50% RIA wrappers and broker margin cards.
- `calculate_form_6781_tax_shield`: models IRC Section 1256 (60% long-term / 40% short-term) Form 6781 after-tax borrowing rate vs non-deductible personal-use margin interest under IRC Section 163(d).
- `compare_ria_desk_vs_syntheticfi`: compares Boxline flat $1,500/mo ($18,000/yr) RIA & Family Office Desk against 0.50%/yr box-spread wrappers across multi-client advisor books.

## Public JSON API

```bash
curl -s "https://useboxline.com/api/quote?borrow=500000&months=12&nlv=3000000&market=SPX_USD" | jq .
curl -s "https://useboxline.com/api/curve?borrow=500000&nlv=3000000&market=ESTX50_EUR" | jq .
```

## Metered x402 Base USDC API

Machine-payable endpoints settle per call in USDC on Base, no API key or signup:

| Endpoint | Price | Returns |
| --- | --- | --- |
| `https://useboxline.com/api/x402/live-box-quote` | $0.01 | Live SPX or ESTX50 box quote with strikes, implied APR, and after-tax APR |
| `https://useboxline.com/api/x402/institutional-pack` | $0.05 | Full institutional pack: term ladder, margin cushion, and TWS Basket CSV |
| `https://useboxline.com/api/x402/ria-tearsheet` | $0.10 | Multi-client RIA tearsheet with per-client break-even vs 0.50% wrappers |

Discovery manifest: `https://useboxline.com/.well-known/x402.json` (verified on x402scan.com).

## Disclaimer

Boxline is non-custodial financial engineering software, not a bank, broker-dealer, or registered investment advisor. Indicative quotes use live public benchmarks plus exchange complex-order-book spread estimates. Always inspect live CBOE or Eurex quotes and consult a qualified CPA regarding Section 1256 tax treatment in your jurisdiction.

## Zero-Install 1-Line Quickstart (macOS / Linux / Windows)

```bash
# Auto-detect open IB Gateway / TWS ports (4001/4002/7496/7497) + verify live SOFR/ESTR
uvx --from git+https://github.com/vuto-ai/boxline-ibkr.git boxline-sync --doctor

# Standalone Portfolio Margin vs Section 1256 Short Box after-tax comparator (no TWS needed)
uvx --from git+https://github.com/vuto-ai/boxline-ibkr.git boxline-sync --compare-pm --nlv 3000000 --borrow 500000
```

- **Comparison Guides**: [Boxline vs BoxTrades](https://useboxline.com/boxtrades-alternative) · [IBKR SBLOC Alternative vs Schwab PAL](https://useboxline.com/ibkr-sbloc-alternative) · [vs SyntheticFi](https://useboxline.com/syntheticfi-alternative) · [RIA Desk ($1,500/mo flat)](https://useboxline.com/ria-family-office-box-spread)
- **Live Trader Calculators**: [SPX Box Spread Calculator](https://useboxline.com/spx-box-spread-calculator) · [ESTX50 EUR Calculator](https://useboxline.com/estx50-box-spread-calculator) · [IBKR Margin Rate Calculator](https://useboxline.com/ibkr-margin-rate-calculator) · [IBKR Margin Call Survival Calculator](https://useboxline.com/ibkr-margin-call-calculator) · [Public API & MCP Docs](https://useboxline.com/api-docs)
