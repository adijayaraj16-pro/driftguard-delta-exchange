# DriftGuard: keeps Delta's algo traders trading, and trading more

**More traders who stay, more volume, more fees for Delta Exchange.** DriftGuard sits inside Delta's algo flow. It spots when a
trader's strategy stops behaving like its backtest, and prepares a resize, hedge or block order *before* one bad week blows up
the account. A blown-up trader usually leaves the exchange. A guarded trader keeps trading, and keeps paying fees.

**Hedge first, cut last.** When drift is detected, DriftGuard's first suggestion is to keep the trader's position and add a
protective option from Delta's live option chain: the trader stays in the market and is protected, and Delta keeps the futures
volume and earns an extra options trade. Cutting size is only the fallback when the hedge is too expensive. DriftGuard never
suggests more leverage or more money.

- **Live app (no install):** https://driftguard-iitb.streamlit.app
- **Code:** https://github.com/adijayaraj16-pro/driftguard-delta-exchange
- Delta Exchange × Techfest IIT Bombay 2026, Round 2 · Team: Sarukesh, Kishore Varma V, Syed Ashfaq, Aditya Jayaraj (R.M.K. Engineering College)

### At a glance
| What Delta gets | What the trader gets |
|---|---|
| **+11% fees** (+173k USD / yr per 1,000 algo traders) and **+347M USD volume** | Blow-ups in crash weeks: **25% → 0%** |
| An **extra options trade** every time a hedge is placed | Stays in the market, protected, never pushed to add money |
| **247 traders kept** per 1,000 who would have quit | Plain-English warnings before and during every trade |
| Fits **Algo Builder**: build or import Futures / Options strategies | **ALLOW / RESIZE / BLOCK** on every new order, with the reason |
| Ships on Delta's own APIs, **no new infrastructure** | Orders go to Delta Demo **only on the trader's click** |

Real Delta data, every number labelled (REAL / PAPER / ESTIMATE / SIMULATED), code does the maths, 117 automated tests.

## 1. Value for Delta (tab 💰 Value for Delta, computed live in the app, every input editable)
Same strategy, same real crash weeks from Delta's own trade data (2024–2026), run without and with DriftGuard.
Example: aggressive preset, 1,000 algo traders, 300k USD volume per trader per month, taker fee 0.05%.

| Metric | Without DriftGuard | With DriftGuard |
|---|---|---|
| Blow-ups per crash week (liquidation or 50%+ loss) | 25% | 0% |
| Accounts saved per year | – | **≈ 369** |
| Traders kept (if 70% of blown-up traders quit) | – | **247** |
| Extra trading volume per year | – | **+347M USD** |
| Extra fee revenue per year | 1.58M USD | **1.75M USD (+173k, +11%)** |

These numbers use the cautious fallback (size cut) and are **net** of the smaller size. Hedge-first only adds options fees on top (not yet computed).
**Sensitivity:** if only 50% of blown-up traders quit, +6.8%; 30% → +2.9%; break-even is around 15–20%.
These are estimates, not guarantees. **Proposed next step for Delta:** an A/B test on AlgoHub users with Delta's real churn data.

**Why Delta can ship it:** Python, one guarded order path (`dashboard/dg/order_send.py`), no database, no new infrastructure.
It uses only Delta's own APIs and Trade Data. It fits next to Algo Builder (same strategy fields; strategies import/export as a file).
Similar guard rails already exist at Indian brokers (for example Zerodha's kill switch and Nudges).

## 2. The trader journey (tab 🟢 Live journey, real Delta data only)
Start with **🛠 Build your strategy** (Futures or Options, like Algo Builder; steps 1–8) or **📥 Import your strategy** (file; steps 2–8).
1. **Build**: direction, EMA entry/exit, timeframe (5m–4h), take-profit, stop-loss, leverage, size, max trades/day, max daily loss, option legs.
2. **Feedback**: instant warnings, for example "liquidation comes before your stop-loss".
3. **Passport**: what "normal" looks like for this strategy on recent real Delta prices.
4. **Crash test**: replays the worst real Delta weeks of 2024–2026, liquidation checked candle by candle.
5. **Paper run**: the strategy on real Delta prices with pretend money (runs automatically).
6. **Drift watch**: HEALTHY / WATCH / ALERT against the Passport; normal losing streaks are ignored.
7. **Explain why**: each loss split exactly into market move, slippage, fees and funding.
8. **Action**: first a ready **hedge** order (real put/call from Delta's live option chain); if the hedge is too expensive, a
   **resize** (reduce-only, 100% → 70% → 40%, back to 100% after recovery); a **pre-trade gate** that marks every new order ALLOW / RESIZE / BLOCK with the reason; a **Journey log** (CSV).
   **Send** places the exact order on **Delta Demo**, only when the trader clicks. DriftGuard never moves money on its own.

Change any input and every step recomputes. Nothing is scripted.

## 3. The intelligence (no black box)
- **Market regime model:** Hidden Markov Model trained on Delta Trade Data + long BTC history: CALM / ELEVATED / STRESS.
- **Drift detection:** exact losing-streak probability, CUSUM on standardised P&L, persistence + hysteresis (fewer false alarms).
- **Risk model:** 99% loss over the next hours from live volatility, compared with the distance to liquidation.
- **Explanations:** written from computed numbers only. An optional LLM can rephrase them; every number it writes is checked
  against the facts, and it falls back to the template if it fails a check.

## 4. Delta APIs used
| Purpose | Endpoint |
|---|---|
| Fees, margins, contract size | `GET /v2/products/BTCUSD` |
| Prices, funding history | `GET /v2/history/candles` (incl. `FUNDING:BTCUSD`) |
| Option chain, mark IV (hedges) | `GET /v2/tickers?contract_types=call_options,put_options` |
| Trader's position (signed) | `GET /v2/positions/margined` |
| Resize / hedge / new order (signed) | `POST /v2/orders` (Delta Demo testnet only, on the trader's click) |
| Backtest and crash history | Delta Trade Data monthly dumps (Apr 2024 – Dec 2026) |

## 5. Why Send is off on the public link
Delta only accepts API keys from a whitelisted Indian IP address. The public app runs on Streamlit's servers outside India, and we
never put a trading key on a public website (guidelines Fix 1: public endpoints only). So the public link shows every step with real
Delta prices and prepares the orders. The live **Send to Delta Demo** is shown from the team laptop, whose IP is whitelisted.
If Delta's price API answers with too little data, the app falls back to Delta's own saved Trade Data, so the demo never stalls.

## 6. Limits (honest)
- The risk model assumes normal price moves. Option prices inside past crash weeks use Black-Scholes (Delta doesn't publish expired option prices).
- The retention numbers in section 1 depend on the churn assumption; Delta can plug in its real churn.

## 7. Run it locally
```
git clone https://github.com/adijayaraj16-pro/driftguard-delta-exchange && cd driftguard-delta-exchange
SETUP.bat  (once)    START_DEMO.bat → http://127.0.0.1:8501
```
Mac/Linux: `python3 -m venv .venv && .venv/bin/pip install -r dashboard/requirements.txt && cd dashboard && ../.venv/bin/streamlit run app.py`
Delta **Demo** API key (needs a whitelisted Indian IP): paste it in the sidebar, or put it in `dashboard/.streamlit/secrets.toml`
(`DELTA_API_KEY`, `DELTA_API_SECRET`; git-ignored). Tests: `cd dashboard && ../.venv/bin/pytest`.
