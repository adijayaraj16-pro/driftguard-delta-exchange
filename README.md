# DriftGuard

**A risk guard for algo traders on Delta Exchange.** It notices when a strategy stops behaving like its backtest, and
resizes, hedges or blocks orders before one bad week wipes out the account.

Live app: https://driftguard-iitb.streamlit.app · Delta Exchange × Techfest IIT Bombay 2026, Round 2
Prices come from Delta's public endpoints (guidelines Fix 1). Reading the Demo account and Send use our API key, which Delta only accepts from a whitelisted Indian IP, so we show those live from the team laptop.

**App layout:** 📈 Market (opens first) · 🩺 Strategy Health · 🎯 Signals & Fill Check · ⚖️ Paper Allocation · 🟢 Live journey (8 steps) · 💰 Value for Delta. Without an account key the app offers a clearly labelled SIMULATED example and allocation replays. Design notes: [DESIGN.md](DESIGN.md).

## The problem
Retail algo traders run strategies with leverage. When the market changes ("drift"), the bot keeps trading as before.
One bad week liquidates the account or loses 50%+, and most of those traders leave the exchange.

## The journey (tab 🟢 Live journey, real Delta data only)
Two ways in, like Delta's Algo Builder: **🛠 Build your strategy** (type Futures or Options, steps 1–8) or **📥 Import your strategy** (load a strategy file, steps 2–8). Any built strategy can be exported as a file.
1. **Build**: the trader sets the strategy rules: direction, leverage, stop, size, max trades/day, max daily loss.
2. **Feedback**: warnings such as "liquidation comes before your stop-loss".
3. **Passport**: what "normal" looks like for this strategy, on recent real Delta prices.
4. **Crash test**: replay through the worst real Delta weeks of 2024–2026.
5. **Paper run**: the strategy on real Delta prices with pretend money.
6. **Drift watch**: HEALTHY / WATCH / ALERT against the Passport; normal losing streaks are ignored.
7. **Explain why**: each loss split exactly into market, slippage, fees and funding.
8. **Action**:
   - **In-trade guard**: estimates the 99% loss over the next N hours from live volatility. Above the trader's limit,
     or on WATCH / ALERT, it prepares a **resize** (reduce-only) or a **hedge** (a real put/call from the live option chain).
   - **Pre-trade gate**: every new order gets **ALLOW / RESIZE / BLOCK**, with the reason.
   - **Send**: sends the exact order to **Delta Demo**, only when the trader clicks Send.
   - **Journey log**: records each step: what the trader did, what DriftGuard detected, the decision, why, and the action.

## Delta APIs used
| Purpose | Endpoint |
|---|---|
| Fees, margins, contract size | `GET /v2/products/BTCUSD` |
| Prices, funding history | `GET /v2/history/candles` (incl. `FUNDING:BTCUSD`) |
| Option chain, mark IV (hedges) | `GET /v2/tickers?contract_types=call_options,put_options` |
| Trader's position (signed) | `GET /v2/positions/margined` |
| Resize / hedge / new order (signed) | `POST /v2/orders` (Delta Demo testnet only, on click) |
| Backtest history | Delta Trade Data monthly dumps |

## Value for Delta (tab 💰 Value for Delta, computed in the app)
Same trader, same real crash weeks, without and with the guard. Example: aggressive preset, 1,000 traders,
300k USD volume per month each, 70% of traders quit after a blow-up. All inputs are editable.
- Blow-ups (liquidation or a 50%+ loss) per crash week: **25% → 0%**
- **≈ 369 accounts saved / yr**, **247 traders kept**
- **+347M USD volume** and **+173k USD fees / yr (+11%)**, net of the smaller size in crash weeks

If only 30% of blown-up traders quit, the gain is still +2.9%. Delta can plug in its real churn.

## How it works, and limits
- **Logic** (no black box):
  - drift: exact losing-streak probability, CUSUM, hysteresis;
  - risk: realised volatility × z-score × √horizon, against the liquidation distance;
  - explanations: built from the computed numbers.
- **Shipping**: Python + Streamlit; one guarded send path (`dashboard/dg/order_send.py`). No database, no new
  infrastructure. 116 automated tests.
- **Limits**:
  - The risk model assumes normal price moves.
  - Option prices inside past crash weeks use Black-Scholes, because Delta doesn't publish expired option prices.
  - The retention inputs are assumptions.

## Run it
```
git clone https://github.com/adijayaraj16-pro/driftguard-delta-exchange && cd driftguard-delta-exchange
SETUP.bat  (once)    START_DEMO.bat → http://127.0.0.1:8501
```
Mac/Linux: `python3 -m venv .venv && .venv/bin/pip install -r dashboard/requirements.txt && cd dashboard && ../.venv/bin/streamlit run app.py`
Your Delta account (position, Send to Delta Demo) needs a Delta key from a whitelisted Indian IP, so run it locally or on an India server (see Run it). Delta **Demo** API key: paste it in the sidebar, or `dashboard/.streamlit/secrets.toml` (`DELTA_API_KEY`, `DELTA_API_SECRET`; git-ignored).

## Data note
The raw Delta monthly trade files (`data/delta_trades/`, 1.8 GB) are not in this repo. The app does not need them: it uses Delta's API and the small caches in `data/cache/`. The offline training scripts (`aggregate_delta_trades.py`, `scripts/build_hourly_candles.py`) expect them there.
