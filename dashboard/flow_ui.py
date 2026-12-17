"""
The 8-step DriftGuard flow (Streamlit UI only; all logic lives in dg/).
Build -> Dial feedback -> Passport -> Crash stress test -> Live paper run -> Drift watch -> Explain why -> Advice
"""
import json
import math
import time

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import os

from dg import journal
from dg import advice, orders, attribution, config as C, data, drift, feedback, llm, paper, passport, simdata, spec, stress
from dg.labels import fmt, BANNER, GLOSSARY, STRESS_NOTE, badge_html

STEPS = ["1 Build", "2 Dial feedback", "3 Passport", "4 Crash test", "5 Live paper run", "6 Drift watch",
         "7 Explain why", "8 Advice"]
TF_DAYS = {"5m": 7, "15m": 21, "1h": 90, "4h": 365}
COL = {"HEALTHY": "#22c55e", "WATCH": "#f59e0b", "ALERT": "#ef4444", "NOT ENOUGH DATA": "#64748b"}
SS = st.session_state


def B(kind, text=None):
    return badge_html(kind, text)


def md(html):
    st.markdown(html, unsafe_allow_html=True)


# ---------------------------------------------------------------- cached data access
@st.cache_data(ttl=3600, show_spinner=False)
def _product():
    return data.product_spec()


@st.cache_data(ttl=600, show_spinner="Loading Delta candles…")
def _candles_ok(tf, days, offline_flag):
    s = data.candles(tf, days, max_age_s=600)          # raises on failure: failures are never cached
    return s.df, s.badge, s.source, s.fetched_utc, s.notes


def _candles(tf, days, offline_flag):
    for attempt in range(2):                              # one retry: Delta can be slow from servers abroad
        try:
            return _candles_ok(tf, days, offline_flag)
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(1.5)
    return data.simulated_candles(n=24 * 60), "SIMULATED", f"generated (seeded): {type(err).__name__}", "n/a", ["offline data"]


_candles.clear = _candles_ok.clear


@st.cache_data(ttl=3600, show_spinner="Loading Trade Data history…")
def _history(offline_flag):
    s = data.history_for_stress()
    return (None, "") if s is None else (s.df, s.source)


@st.cache_data(ttl=3600, show_spinner=False)
def _funding(offline_flag):
    s = data.funding_history(data.FUNDING_DAYS)
    return None if s is None else s.df


@st.cache_data(ttl=600, show_spinner="Loading Delta option chain…")
def _chain(offline_flag):
    c = data.option_chain()
    return (None, "", "", []) if c is None else (c.df, c.source, c.fetched_utc, c.notes)


def options_card(s):
    chain, src, fetched, notes = _chain(_off())
    st.markdown("#### Your options legs on Delta's live option chain")
    r = stress.options_today(s, chain)
    if r is None:
        st.info("Option chain unavailable (offline and no cache): options are priced only in the stress test (SIMULATED).")
        return
    md(f"Contracts, mark prices and IV {B('REAL')} from {src[:70]}… (fetched {fetched}) · shock P&L {B('ESTIMATE')} "
       f"(Black-Scholes at each leg's own IV)")
    chip(notes)
    st.dataframe(pd.DataFrame([{"Contract": l["symbol"], "Side": l["side"], "Strike": f"{l['strike']:,.0f}",
                                "Expiry": f"{l['expiry']:%d %b %Y %H:%M} UTC", "Mark price (USD/BTC)": round(l["mark"], 2),
                                "Mark IV": f"{l['iv']:.0%}"} for l in r["legs"]]), hide_index=True, width="stretch")
    a, b = st.columns(2)
    a.metric("Premium " + ("collected" if r["premium"] >= 0 else "paid"), f"{abs(r['premium']):,.2f} USD",
             help=f"{s.options.contracts} contracts x 0.001 BTC x mark prices; BTC spot {r['spot']:,.0f}")
    worst = min(x["pnl"] for x in r["shock"])
    b.metric("Worst instant shock (±20%)", f"{worst:+,.2f} USD")
    st.dataframe(pd.DataFrame([{"BTC move": f"{x['move']:+.0%}", "P&L right after the move": round(x["pnl"], 2),
                                "P&L if held to expiry": round(r["expiry_pnl"][x["move"]], 2)} for x in r["shock"]]),
                 hide_index=True)
    if r["premium"] > 0 and worst < 0:
        st.caption(f"A 20% move costs about {abs(worst) / r['premium']:.1f}x the premium collected.")


@st.cache_data(ttl=3600, show_spinner="Loading your timeframe's history…")
def _native_history(tf, offline_flag):
    if tf == "4h":
        h, src = _history(offline_flag)
        if h is None:
            return None, ""
        g = h.set_index("time").resample("4h")
        d = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                          "close": g["close"].last(), "volume": g["volume"].sum()}).dropna(subset=["close"]).reset_index()
        return d, "4h resampled from the 1h history"
    s = data.history_for_stress(res=tf)
    return (None, "") if s is None else (s.df, s.source)


def _off():
    from dg.delta_client import offline
    return offline()


def chip(notes):
    if notes:
        md(B("ESTIMATE", "offline data") + f" <span style='color:#8a96b0;font-size:.8rem'>{'; '.join(notes)}</span>")


def why(text):
    with st.expander("Why this matters"):
        st.markdown(text)


# ---------------------------------------------------------------- stepper
def stepper(ready):
    cur = SS.setdefault("flow_step", 1)
    labels = (["1 Import"] + STEPS[1:]) if SS.get("flow_mode") == "import" else STEPS
    cols = st.columns(len(labels))
    for i, (c, name) in enumerate(zip(cols, labels), start=1):
        ok, reason = ready(i)
        label = ("● " if i == cur else "") + name
        if c.button(label, key=f"flow_nav_{i}", disabled=not ok, help=None if ok else reason, width="stretch",
                    type="primary" if i == cur else "secondary"):
            SS["flow_step"] = i
            st.rerun()
    return SS["flow_step"]


def nav(i, ready, label="Next ▶"):
    ok, reason = ready(i + 1) if i < 8 else (False, "")
    if i < 8:
        if st.button(label, key=f"flow_next_{i}", disabled=not ok, help=None if ok else reason, type="primary"):
            SS["flow_step"] = i + 1
            st.rerun()


# ---------------------------------------------------------------- step 1
def set_dials(sp):
    """Write a StrategySpec into the dial widgets' state. Must run before the dials are drawn (e.g. in an on_click
    callback): with keyed widgets the browser's old values would otherwise win over a new default."""
    o = sp.options
    SS["flow_spec"] = sp.to_dict()
    SS.update({"dial_dir": sp.direction, "dial_fast": int(sp.fast), "dial_slow": int(sp.slow), "dial_tf": sp.timeframe,
               "dial_exit": sp.exit_rule, "dial_tp": max(0.1, sp.take_profit * 100), "dial_sl": sp.stop_loss * 100,
               "dial_lev": float(sp.leverage), "dial_acct": float(sp.account), "dial_size": sp.size_pct * 100,
               "dial_mtd": int(sp.max_trades_day), "dial_mdl": sp.max_daily_loss * 100, "dial_ostr": o.structure,
               "dial_okind": o.kind, "dial_oside": o.side, "dial_ocon": int(o.contracts), "dial_ooff": min(49.0, max(0.5, o.strike_offset * 100)),
               "dial_oexp": int(o.expiry_days), "dial_ohedge": o.hedge_offset * 100, "dial_ocap": o.max_loss_cap * 100,
               "dial_type": "options" if o.structure != "none" else "futures"})


DIAL_KEYS = ("dial_dir", "dial_fast", "dial_slow", "dial_tf", "dial_exit", "dial_tp", "dial_sl", "dial_lev", "dial_acct",
             "dial_size", "dial_mtd", "dial_mdl", "dial_ostr", "dial_okind", "dial_oside", "dial_ocon", "dial_ooff",
             "dial_oexp", "dial_ohedge", "dial_ocap", "dial_type")


def _load_preset():
    set_dials(spec.preset(SS.get("flow_preset", "Beginner EMA trend")))


def step_build(prod, demo):
    st.subheader("1 · Build your strategy")
    st.caption("Set every dial yourself, or start from a preset. DriftGuard only reads these settings; it never trades them.")
    c1, c2 = st.columns([2, 1])
    names = list(spec.PRESETS)
    pick = c1.selectbox("Preset", names, key="flow_preset")
    c2.button("Load preset", key="flow_load", width="stretch", help="Replaces all dials with the preset",
              on_click=_load_preset)
    if "flow_spec" not in SS:
        set_dials(spec.preset(pick))
    elif any(k not in SS for k in DIAL_KEYS):          # dials were not drawn last run (other step): restore them
        set_dials(spec.StrategySpec.from_dict(SS["flow_spec"]))
    s = spec.StrategySpec.from_dict(SS["flow_spec"])
    stype = st.radio("Strategy type (as in Delta's Algo Builder)", ["futures", "options"], key="dial_type", horizontal=True,
                     format_func={"futures": "🚀 Futures · perpetual futures",
                                  "options": "🔀 Options · multi-leg calls and puts"}.get)
    if stype == "options" and SS.get("dial_ostr", "none") == "none":
        SS["dial_ostr"] = "short_strangle"
    st.markdown("**Entry / exit conditions** (EMA crossover on BTCUSD" + (" perpetual)" if stype == "futures" else
                ", times the option entries)") + " · **Universal exit**: take profit, stop loss")
    a, b, c, d = st.columns(4)
    s.direction = a.selectbox("Direction", spec.DIRECTIONS, key="dial_dir")
    s.fast = int(b.number_input("Fast EMA (candles)", 2, 400, "min", key="dial_fast"))
    s.slow = int(c.number_input("Slow EMA (candles)", 3, 800, "min", key="dial_slow"))
    s.timeframe = d.selectbox("Timeframe", spec.TIMEFRAMES, key="dial_tf")
    a, b, c, d = st.columns(4)
    s.exit_rule = a.selectbox("Exit rule", spec.EXITS, key="dial_exit",
                              format_func={"reversal": "signal reversal", "take_profit": "take-profit %"}.get)
    s.take_profit = b.number_input("Take-profit %", 0.1, 99.0, "min", 0.5, key="dial_tp",
                                   disabled=s.exit_rule != "take_profit") / 100
    s.stop_loss = c.number_input("Stop-loss % (0 = none)", 0.0, 99.0, "min", 0.5, key="dial_sl") / 100
    s.leverage = d.number_input(f"Leverage (1-{prod['max_leverage']}x)", 1.0, 1000.0, "min", 1.0, key="dial_lev")
    a, b, c, d = st.columns(4)
    s.account = a.number_input("Account (USD)", 1.0, 1e8, "min", 100.0, key="dial_acct")
    s.size_pct = b.number_input("Margin per trade (% of account)", 0.1, 100.0, "min", 1.0, key="dial_size") / 100
    s.max_trades_day = int(c.number_input("Max trades / day", 1, 500, "min", key="dial_mtd"))
    s.max_daily_loss = d.number_input("Max daily loss % (0 = none)", 0.0, 99.0, "min", 0.5, key="dial_mdl") / 100
    opt_box = st.container(border=True) if stype == "options" else st.empty()
    with opt_box:
      if stype == "options":
        st.markdown("**Options legs** (BTC options on Delta)")
        o = s.options
        a, b, c, d = st.columns(4)
        o.structure = a.selectbox("Structure", spec.OPT_STRUCTURES[1:], key="dial_ostr")
        o.kind = b.selectbox("Call / put (single)", ["call", "put"], key="dial_okind")
        o.side = c.selectbox("Buy / sell (single)", ["buy", "sell"], key="dial_oside")
        o.contracts = int(d.number_input("Option contracts", 1, 100000, "min", key="dial_ocon"))
        a, b, c, d = st.columns(4)
        o.strike_offset = a.number_input("Strike offset % from spot", 0.5, 49.0, "min", 0.5, key="dial_ooff") / 100
        o.expiry_days = int(b.number_input("Expiry (days)", 1, 90, "min", key="dial_oexp"))
        o.hedge_offset = c.number_input("Hedge wing % beyond strike (0 = none)", 0.0, 49.0, "min", 0.5, key="dial_ohedge") / 100
        o.max_loss_cap = d.number_input("Max-loss cap % of account (0 = none)", 0.0, 100.0, "min", 1.0, key="dial_ocap") / 100
        st.caption("Option legs are priced in the crash test with Black-Scholes at recent realised volatility (SIMULATED), "
                   "because Delta does not publish prices of expired options. Hedges in step 8 use Delta's live option chain.")
    if stype == "futures":
        s.options.structure = "none"
    errs = spec.validate(s, prod["max_leverage"])
    for f, m in errs.items():
        st.error(f"{f}: {m}")
    SS["flow_spec"] = s.to_dict()
    SS["flow_valid"] = not errs
    if SS.get("flow_run_hash") and SS["flow_run_hash"] != s.hash():
        st.warning("You changed dials while a paper run exists. Reset the live paper run (step 5) to apply them.")
    with st.expander("StrategySpec JSON"):
        st.json(s.to_dict())
    st.download_button("⬇ Export strategy (JSON)", json.dumps({"driftguard_strategy": 1, **s.to_dict()}, indent=2),
                       f"{s.name.replace(' ', '_')}.driftguard.json", "application/json", key="flow_export",
                       help="Save this strategy. Anyone can load it with 'Import your strategy' and start at step 2.")
    why("Every later step (Passport, stress test, drift watch) measures *this* exact set of dials. "
        "Changing a dial creates a new spec hash.")
    return s


def parse_strategy(text):
    """Strategy file (JSON) -> (StrategySpec, errors). Accepts DriftGuard's export, or the same fields under "strategy"."""
    try:
        d = json.loads(text)
    except (ValueError, TypeError) as e:
        return None, {"file": f"Not valid JSON ({e})."}
    if isinstance(d, dict) and isinstance(d.get("strategy"), dict):
        d = d["strategy"]
    if not isinstance(d, dict):
        return None, {"file": "Expected a JSON object with the strategy fields."}
    d = {k: v for k, v in d.items() if k != "driftguard_strategy"}
    try:
        sp = spec.StrategySpec.from_dict(d)
    except (TypeError, ValueError) as e:
        return None, {"file": f"Unknown field or wrong type: {e}"}
    return sp, {}


def _do_import(sp):
    for k in ["flow_pp", "flow_stress", "flow_drift", "flow_paper", "flow_live_trades", "flow_paper_open",
              "flow_run_hash", "flow_autopaper_hash", "flow_baseline", "flow_saved_msg"]:
        SS.pop(k, None)
    set_dials(sp)
    SS["flow_valid"], SS["flow_imported"], SS["flow_step"] = True, sp.name, 2


def step_import(prod):
    st.subheader("1 · Import your strategy")
    st.caption("Already have a strategy? Load its file and DriftGuard starts at step 2: dial feedback, Passport, crash "
               "test, paper run on real Delta prices, drift watch, explain why and advice.")
    up = st.file_uploader("Strategy file (.json)", type=["json"], key="flow_upload")
    txt = st.text_area("…or paste the strategy JSON", key="flow_paste", height=120)
    c1, c2 = st.columns([1, 1])
    sample = c2.selectbox("No file? Download a sample strategy", list(spec.PRESETS), key="flow_sample")
    sp0 = spec.preset(sample)
    c2.download_button("⬇ Sample file", json.dumps({"driftguard_strategy": 1, **sp0.to_dict()}, indent=2),
                       f"{sample.replace(' ', '_').replace(':', '')}.driftguard.json", "application/json", key="flow_sample_dl")
    src = up.getvalue().decode("utf-8", "replace") if up is not None else (txt or "").strip()
    if c1.button("📥 Load strategy and continue", key="flow_do_import", type="primary", disabled=not src):
        sp, errs = parse_strategy(src)
        if not errs:
            errs = spec.validate(sp, prod["max_leverage"])
        if errs:
            for f, m in errs.items():
                st.error(f"{f}: {m}")
        else:
            _do_import(sp)
            _log("SETUP", f"Imported strategy '{sp.name}'", f"{'Options' if sp.options.structure != 'none' else 'Futures'}, "
                 f"{sp.direction}, {fmt(sp.leverage, 'g')}x, {sp.timeframe}", "Strategy loaded", "Valid strategy file.",
                 "Journey continues at step 2")
            st.rerun()
    if SS.get("flow_imported"):
        st.success(f"Loaded: {SS['flow_imported']}. Go on with step 2.")
    st.caption("The file has the same building blocks as Delta's Algo Builder: type (futures or options), entry/exit "
               "conditions, take profit, stop loss, size, leverage and option legs. Export any strategy from "
               "'Build your strategy' with ⬇ Export.")


# ---------------------------------------------------------------- step 2
def step_feedback(s, prod, pbadge, cdf, cbadge):
    st.subheader("2 · Dial feedback and pre-flight")
    st.caption("Plain-language trade-offs of your dials, computed by code. Warnings never block you.")
    base = SS.get("flow_baseline")
    if base is None:
        r = paper.simulate(cdf, s, prod, None)
        days = max(1e-9, (cdf.time.max() - cdf.time.min()).total_seconds() / 86400)
        base = passport.baseline_stats(r.trades, days)
    for f in feedback.dial_feedback(s, prod, cdf, base):
        md(f"{B(f['badge'])} **{f['title']}:** {f['text']}")
        with st.expander(f"Formula: {f['title']}"):
            st.code(f["formula"])
    md(f"<span style='color:#8a96b0;font-size:.8rem'>Fees and margins: {B(pbadge)} from /v2/products/{s.symbol}. "
       f"Daily range from {B(cbadge)} candles.</span>")
    st.markdown("#### Pre-flight check")
    w = feedback.preflight(s, prod, base)
    if not w:
        st.success("No pre-flight warnings.")
    for x in w:
        st.warning(f"⚠ {x['text']}")
    if s.options.structure != "none":
        options_card(s)
    why("Most retail losses come from size and leverage, not from the entry signal. These checks catch the "
        "classic ones before the first trade.")


# ---------------------------------------------------------------- step 3
def step_passport(s, prod, cdf, cbadge, fund, hist, now, demo=False):
    st.subheader("3 · Strategy Passport")
    st.caption("A saved snapshot of how this strategy normally behaves. Drift is measured against it.")
    if cdf is None or len(cdf) < s.slow + 20:
        st.info("Need more candles: the slow EMA needs history. Pick a longer timeframe or smaller slow EMA.")
        return
    auto = demo and not SS.get("flow_pp")
    if st.button("Create Passport", key="flow_mkpp", type="primary") or auto:
        with st.spinner("Running the baseline on real prices…"):
            pp, _ = passport.build(s, prod, cdf, fund, hist, now=now, data_badge=cbadge)
            path = passport.save(pp)
            had = SS.get("flow_pp") is not None
            SS["flow_pp"], SS["flow_baseline"] = pp, pp["baseline"]
            bl = pp["baseline"]
            _log("SETUP", f"Built strategy: {s.direction}, leverage {fmt(s.leverage, 'g')}x, timeframe {s.timeframe}",
                 f"Passport on {cbadge} prices: {bl.get('trades') or 0} trades, win rate {fmt((bl.get('win_rate') or 0), '.0%')}, {fmt((bl.get('trades_per_day') or 0), '.2f')} trades/day",
                 "Baseline saved", "Drift is measured against this snapshot.", f"Passport {path.name}")
            SS["flow_saved_msg"] = f"Saved {path.name}"
    if SS.get("flow_saved_msg"):
        st.success(SS["flow_saved_msg"])
    pp = SS.get("flow_pp")
    if not pp:
        st.info("No Passport yet: click Create Passport.")
        return
    if pp["spec_hash"] != s.hash():
        st.warning("This Passport belongs to an older set of dials. Create a new one.")
    b, r = pp["baseline"], pp["designed_for_regime"]
    md(f"Prices {B(pp['window']['prices_badge'])} · trades {B('PAPER')} · funding {B(pp['funding_badge'])} · "
       f"window {pp['window']['start'][:10]} → {pp['window']['end'][:10]} ({pp['window']['days']} days, {pp['window']['timeframe']})")
    a, bb, c, d = st.columns(4)
    a.metric("Built for", r["trend"].title(), r["vol"], delta_color="off", help=f"Trend strength (efficiency ratio, {r['window_bars']} bars) {fmt(r['trend_strength'], '.2f')}; "
                                           f"7-day vol {fmt(r['vol_ann'], '.0%')} = percentile {fmt(r['vol_percentile'], '.0%')}")
    bb.metric("Trades / day", f"{fmt(b['trades_per_day'], '.2f')}")
    c.metric("Win rate", "—" if b["win_rate"] is None else f"{fmt(b['win_rate'], '.0%')}")
    d.metric("Fees+funding share", "—" if b["fee_share"] is None else f"{fmt(b['fee_share'], '.0%')}")
    a, bb, c, d = st.columns(4)
    a.metric("Avg win", "—" if b["avg_win"] is None else f"{fmt(b['avg_win'], ',.2f')} USD")
    bb.metric("Avg loss", "—" if b["avg_loss"] is None else f"{fmt(b['avg_loss'], ',.2f')} USD")
    c.metric("Expectancy / trade", "—" if b["expectancy"] is None else f"{fmt(b['expectancy'], '+,.2f')} USD")
    d.metric("Max drawdown", f"{fmt(pp['max_drawdown'], '.1%')}")
    md(f"All figures above: {B('PAPER')} (pretend trades on {B(pp['window']['prices_badge'])} prices).")
    if pp["confidence"] == "low":
        st.warning(f"Low confidence: only {b['trades']} baseline trades (< {C.MIN_TRADES}). Saved anyway.")
    st.caption(f"Guardrails: max daily loss {fmt(pp['guardrails']['max_daily_loss'], '.0%')}, max {pp['guardrails']['max_trades_day']} "
               f"trades/day, size cap {fmt(pp['guardrails']['size_cap_notional'], ',.0f')} USD. Spec hash {pp['spec_hash']}.")
    why("Without a 'normal', a losing week can't be told apart from a broken strategy. The Passport is that normal.")


# ---------------------------------------------------------------- step 4
def step_stress(s, prod, hist, hsrc, fund, demo=False):
    st.subheader("4 · Crash stress test")
    st.caption("Replays your strategy through the most violent windows in Delta's real data. " + STRESS_NOTE)
    st.info(STRESS_NOTE + " It shows how the dials behave under stress, not what will happen next.")
    if hist is None:
        st.warning("No stress windows in data: see coverage (scripts/check_data_coverage.py).")
        return
    f_first = None if fund is None or len(fund) == 0 else fund["time"].min()
    f_real = f_first is not None and f_first <= hist["time"].min() + pd.Timedelta(days=30)
    md(f"Prices {B('REAL')} {hsrc[:160]} · results {B('PAPER')} · funding "
       + (f"{B('REAL')} Delta FUNDING:BTCUSD history from {f_first:%d %b %Y}, charged every 8 h" if f_real else
          f"{B('ESTIMATE')} (no full funding history cached: a default rate is used where it is missing)"))
    native, nsrc = _native_history(s.timeframe, _off()) if s.timeframe != "1h" else (None, "")
    if s.timeframe != "1h":
        st.caption(f"Windows are found on 1h candles, then replayed on your {s.timeframe} candles ({nsrc[:110]})"
                   if native is not None else
                   f"No {s.timeframe} Trade Data candles built (run scripts/build_hourly_candles.py --res 5m): "
                   f"replaying on 1h candles.")
    if st.button("Run crash stress test", key="flow_stress_btn", type="primary") or (demo and not SS.get("flow_stress")):
        bar = st.progress(0.0, "Finding the worst windows…")
        t0 = time.time()
        wins = stress.find_windows(hist)
        s1h = s if native is not None else spec.StrategySpec.from_dict(dict(s.to_dict(), timeframe="1h"))
        ivr = stress.iv_to_realised(_chain(_off())[0], hist) if s.options.structure != "none" else None
        rows = stress.replay(hist, s1h, prod, fund, wins, progress=lambda f: bar.progress(f, "Replaying…"),
                             iv_ratio=ivr[0] if ivr else 1.0, native=native)
        SS["flow_stress"] = {"rows": rows, "score": stress.strength_score(rows, s.account), "secs": time.time() - t0, "ivr": ivr,
                             "hash": s.hash()}
        bar.empty()
    res = SS.get("flow_stress")
    if not res:
        st.info("No results yet: click Run crash stress test.")
        return
    rows, sc = res["rows"], res["score"]
    if len(rows) < 3:
        st.warning(f"Only {len(rows)} stress windows exist in the available data.")
    a, b = st.columns([1, 2])
    a.metric("Strength Score", "—" if sc["score"] is None else f"{fmt(sc['score'], '.0f')} / 100")
    a.caption(f"{B('ESTIMATE')} heuristic", unsafe_allow_html=True)
    b.markdown("**Formula:** `100 - (40 x dd_term + 30 x loss_event_share + 30 x fee_loss_term)`, clamped to 0-100")
    b.markdown(f"- dd_term = min(worst drawdown {fmt(sc['worst_drawdown'], '.1%')} / {fmt(C.SCORE_DD_CAP, '.0%')}, 1)"
               f"{' = 1 (a liquidation happened)' if sc['dd_term'] == 1 and any(r['liquidated'] for r in rows) else ''} → **{fmt(sc['dd_term'], '.2f')}**\n"
               f"- loss_event_share = losing windows / windows → **{fmt(sc['loss_event_share'], '.2f')}**\n"
               f"- fee_loss_term = costs {fmt(sc['costs'], ',.0f')} / (|total P&L| {fmt(sc['abs_total_pnl'], ',.0f')} + costs) → **{fmt(sc['fee_loss_term'], '.2f')}**")
    tab = pd.DataFrame([{"Window": r["event"], "Candles": r.get("resolution", "1h"), "P&L (USD)": round(r["pnl"], 2), "Max drawdown": f"{fmt(r['max_drawdown'], '.1%')}",
                         "Trades": r["trades"], "Fees": round(r["fees"], 2), "Funding": round(r["funding"], 2),
                         "Liquidated": "YES" if r["liquidated"] else "no", "Worst trade": round(r["worst_trade"], 2)}
                        for r in rows])
    st.dataframe(tab, hide_index=True, width="stretch")
    fig = go.Figure(go.Bar(x=[r["event"].split(":")[0] for r in rows], y=[r["pnl"] for r in rows],
                           marker_color=["#ef4444" if r["pnl"] < 0 else "#22c55e" for r in rows]))
    fig.update_layout(template="plotly_dark", height=260, margin=dict(l=10, r=10, t=30, b=10), title="P&L per window (PAPER)",
                      paper_bgcolor="#0b1220", plot_bgcolor="#0b1220", yaxis_title="USD")
    st.plotly_chart(fig, width="stretch", key="stress_bar")
    fig2 = go.Figure()
    for r in rows:
        e = r["equity"]
        if len(e):
            dd = (e["equity"].cummax() - e["equity"]) / e["equity"].cummax()
            fig2.add_trace(go.Scatter(x=(e["time"] - e["time"].iloc[0]).dt.total_seconds() / 3600, y=-dd * 100,
                                      mode="lines", name=r["event"].split(":")[0]))
    fig2.update_layout(template="plotly_dark", height=260, margin=dict(l=10, r=10, t=30, b=10), title="Drawdown curves (PAPER)",
                       xaxis_title="hours into window", yaxis_title="drawdown %", paper_bgcolor="#0b1220", plot_bgcolor="#0b1220")
    st.plotly_chart(fig2, width="stretch", key="stress_dd")
    for r in rows:
        st.markdown("- " + stress.one_liner(r) + (f" Options leg: {fmt(r['options_pnl'], '+,.0f')} USD, worst point "
                                                  f"{fmt(r['options_worst'], '+,.0f')} USD (SIMULATED pricing at {fmt(r['options_vol'], '.0%')} vol)."
                                                  if "options_pnl" in r else ""))
    if res.get("ivr"):
        ratio, atm, rv = res["ivr"]
        md(f"Options vol per window = BTC's realised vol before the window x {fmt(ratio, '.2f')}. The {fmt(ratio, '.2f')} is today's "
           f"at-the-money IV on Delta ({fmt(atm, '.0%')}, {B('REAL')}) / BTC's 14-day realised vol ({fmt(rv, '.0%')}, {B('REAL')}). "
           f"Result: {B('ESTIMATE')}. Delta does not publish historical option prices for expired contracts here.")
    st.caption(f"Finished in {fmt(res['secs'], '.1f')} s. Same fee ({fmt(prod['taker_fee'], '.2%')} taker) and slippage "
               f"({fmt(C.DEFAULT_SLIPPAGE, '.2%')}/side, {B('ESTIMATE')}) as the paper run.", unsafe_allow_html=True)
    why("Backtests average over calm and wild periods. Strategies usually die in the wild ones; this shows "
        "what your dials do there, with liquidation checked candle by candle.")


# ---------------------------------------------------------------- step 5
def _paper_state():
    return SS.setdefault("flow_paper", {"running": False, "mode": "offline replay", "cursor": None, "start": None,
                                        "speed": 60, "hash": None, "stopped": None})


PAPER_DAYS = {"5m": 30, "15m": 60, "1h": 900, "4h": 900}
PAPER_WINDOWS = {"5m": [30, 60], "15m": [60, 120], "1h": [365, 900], "4h": [900]}   # tried in order if < 20 trades
OPTION_FEE_CAP = 0.035   # Delta option products: premium_commission_rate (fee capped at 3.5% of the premium)
NO_KEY_NOTE = "**Why no live order here:** Delta only accepts API keys from whitelisted Indian IP addresses. This public app runs on Streamlit's US servers, so we keep the key off the internet. Orders are still prepared (Resize / Hedge / Block). The live Send to Delta Demo runs from our team laptop, and only when the trader clicks."   # longer REAL history used only if the short window has < 20 trades


def _auto_paper(s, prod, cdf, cbadge, fund):
    """Live journey: run the paper strategy over all recent REAL Delta candles at once (no simulated data).
    A fast timeframe (5m) loads only 7 days for the chart; if that gives fewer than 20 trades, the run uses a longer
    window of REAL Delta candles for the same timeframe."""
    def run(df):
        end = df["time"].iloc[-1]
        days = max(1, int((end - df["time"].iloc[0]).total_seconds() / 86400) - 3)
        begin = end - pd.Timedelta(days=days)
        return paper.simulate(df, s, prod, fund, start=begin, force_close=False), begin, end, days
    best = None
    try:
        if len(cdf) > 50 and cbadge in ("REAL", "CACHED"):
            best = run(cdf)
    except Exception:  # noqa: BLE001
        best = None
    for wdays in PAPER_WINDOWS.get(s.timeframe, []):
        if best is not None and len(best[0].trades) >= C.MIN_TRADES:
            break
        try:
            ldf, lbadge = _candles(s.timeframe, wdays, _off())[:2]
            if lbadge in ("REAL", "CACHED") and len(ldf) > 50:
                r2 = run(ldf)
                if best is None or len(r2[0].trades) > len(best[0].trades):
                    best, cbadge = r2, lbadge
        except Exception:  # noqa: BLE001 - try the next window
            continue
    if best is None or len(best[0].trades) < C.MIN_TRADES:
        # last resort: REAL Delta history saved with the app (Delta Trade Data dumps), same timeframe
        try:
            td = data.trade_data_candles("1h" if s.timeframe == "4h" else s.timeframe)
            tdf = None if td is None else td.df
            if tdf is not None and s.timeframe == "4h":
                g = tdf.set_index("time").resample("4h")
                tdf = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                                    "close": g["close"].last(), "volume": g["volume"].sum()}).dropna(subset=["close"]).reset_index()
            if tdf is not None and len(tdf) > 50:
                tdf = tdf.tail({"5m": 60 * 288, "15m": 120 * 96, "1h": 900 * 24}.get(s.timeframe, len(tdf))).reset_index(drop=True)
                r3 = run(tdf)
                if best is None or len(r3[0].trades) > len(best[0].trades):
                    best, cbadge = r3, "REAL (saved Delta Trade Data)"
        except Exception:  # noqa: BLE001
            pass
    if best is None:
        st.warning("Delta's price API did not answer just now. Press ⚡ Make the paper trades now to try again.")
        return
    r, begin, end, days = best
    SS["flow_live_trades"], SS["flow_paper_open"] = r.trades, r.open_position
    SS["flow_paper_why"] = None
    if len(r.trades) < C.MIN_TRADES:
        try:
            price = float(cdf["close"].iloc[-1])
            contracts = s.notional / (price * float(prod.get("contract_value") or 0.001))
        except Exception:  # noqa: BLE001
            contracts = 1
        SS["flow_paper_why"] = ("position size rounds to 0 contracts (account × margin × leverage is smaller than one "
                                "BTCUSD contract)" if contracts < 1 else
                                f"this strategy closed only {len(r.trades)} trades in {days} days of REAL Delta prices")
    ps = _paper_state()
    ps.update(mode="offline replay", start=begin, cursor=end, running=False, hash=s.hash(), days=days,
              stopped=f"Replayed the last {days} days of {cbadge} Delta prices automatically.")
    SS["flow_run_hash"] = SS["flow_autopaper_hash"] = s.hash()
    st.toast(f"Paper run on the last {days} days of real Delta prices: {len(r.trades)} trades")
    _log("SETUP", "Opened drift watch", f"Paper run on the last {days} days of {cbadge} Delta prices: {len(r.trades)} trades",
         "Enough history" if len(r.trades) >= C.MIN_TRADES else "Not enough trades", "Drift watch needs real trade history.",
         "Paper trades ready (no real orders)", key=(s.hash(), len(r.trades)))


def step_paper(s, prod, cdf, cbadge, fund, demo, now):
    st.subheader("5 · Live paper run")
    st.caption("Pretend trades on Delta prices. Signals use CLOSED candles only; fills at the next candle's open plus "
               "modelled slippage. Nothing is sent to Delta.")
    ps = _paper_state()
    a, b, c, d, e = st.columns([1.3, 1, 1, 1, 1])
    mode_opts = ["offline replay"] if (demo or _off()) else ["offline replay", "live (poll Delta)"]
    ps["mode"] = a.radio("Mode", mode_opts, index=0 if ps["mode"] not in mode_opts else mode_opts.index(ps["mode"]),
                         key="flow_pmode", horizontal=True,
                         format_func=lambda m: {"offline replay": "Replay recent REAL Delta prices",
                                                "live (poll Delta)": "Live (poll Delta now)"}.get(m, m))
    ps["speed"] = b.select_slider("Replay speed", [1, 10, 60, 600], value=ps["speed"], key="flow_speed",
                                  help="Minutes of market time per second.", disabled=ps["mode"] != "offline replay")
    span = cdf["time"].iloc[-1] - cdf["time"].iloc[0]
    max_days = max(1, int(span.total_seconds() / 86400) - 3)
    choices = sorted({d0 for d0 in (7, 30, max_days) if d0 <= max_days})
    ps.setdefault("days", 7)
    ps["days"] = a.select_slider("Replay the last … days", choices, value=min(choices, key=lambda x: abs(x - ps["days"])),
                                 key="flow_pdays", disabled=ps["mode"] != "offline replay" or ps["cursor"] is not None)
    auto = demo and ps["cursor"] is None and not SS.get("flow_demo_started")
    if auto:
        SS["flow_demo_started"] = True
        ps["speed"] = 600
    if c.button("▶ Start" if not ps["running"] else "⏸ Pause", key="flow_pstart", width="stretch") or auto:
        if not ps["running"] and ps["cursor"] is None:
            begin = cdf["time"].iloc[-1] - pd.Timedelta(days=ps["days"]) if ps["mode"] == "offline replay" else pd.Timestamp(now, unit="s", tz="UTC")
            ps.update(start=begin, cursor=begin, hash=s.hash(), stopped=None)
            SS["flow_run_hash"] = s.hash()
        ps["running"] = not ps["running"]
        st.rerun()
    if e.button("⏭ Jump to end", key="flow_pjump", width="stretch", disabled=ps["mode"] != "offline replay",
                help="Finish the offline replay instantly"):
        if ps["cursor"] is None:
            begin = cdf["time"].iloc[-1] - pd.Timedelta(days=ps["days"])
            ps.update(start=begin, hash=s.hash(), stopped=None)
            SS["flow_run_hash"] = s.hash()
        ps["cursor"], ps["running"] = cdf["time"].iloc[-1], False
        ps["stopped"] = "Replay finished (jumped to the end of the cached data)."
        st.rerun()
    if d.button("⟲ Reset", key="flow_preset_btn", width="stretch"):
        SS["flow_paper"] = {"running": False, "mode": ps["mode"], "cursor": None, "start": None, "speed": ps["speed"],
                            "hash": None, "stopped": None, "days": ps.get("days", 7)}
        SS.pop("flow_run_hash", None)
        st.rerun()
    if ps["hash"] and ps["hash"] != s.hash():
        st.warning("Dials changed since this run started. Press Reset to apply them.")
        ps["running"] = False

    @st.fragment(run_every=1.0 if ps["running"] else None)
    def live_panel():
        ps = _paper_state()
        if ps["cursor"] is None:
            st.info("No run yet: press Start. Offline replay plays the chosen number of days of cached prices at the chosen "
                    "speed; Jump to end finishes it instantly.")
            return
        if ps["mode"] == "offline replay":
            if ps["running"]:
                ps["cursor"] = min(cdf["time"].iloc[-1], ps["cursor"] + pd.Timedelta(minutes=ps["speed"]))
                if ps["cursor"] >= cdf["time"].iloc[-1]:
                    ps["running"], ps["stopped"] = False, "Replay reached the end of the cached data."
            visible = cdf[cdf["time"] <= ps["cursor"]]
            src_badge, upd = cbadge, f"replay clock {ps['cursor']:%d %b %H:%M} UTC"
        else:
            live = _candles(s.timeframe, 3, _off())
            visible, src_badge = live[0], live[1]
            upd = f"fetched {live[3]}"
        r = paper.simulate(visible, s, prod, fund, start=ps["start"], force_close=False)
        if r.wiped or r.liquidated:
            ps["running"] = False
            ps["stopped"] = "Paper position liquidated: run stopped." if r.liquidated else "Paper account wiped out: run stopped."
        SS["flow_live_trades"] = r.trades
        SS["flow_paper_open"] = r.open_position
        eq = r.equity
        md(f"Prices {B(src_badge)} · trades {B('PAPER')} · {upd}")
        if ps["stopped"]:
            st.warning(ps["stopped"])
        a, b, c, d = st.columns(4)
        last_eq = float(eq["equity"].iloc[-1]) if len(eq) else s.account
        a.metric("Equity", f"{fmt(last_eq, ',.2f')} USD", f"{fmt(last_eq - s.account, '+,.2f')}")
        b.metric("Closed trades", len(r.trades))
        c.metric("Running drawdown", f"{fmt(paper.max_drawdown(eq['equity']) if len(eq) else 0, '.1%')}")
        d.metric("Fees / funding", f"{fmt(r.trades['fees'].sum() if len(r.trades) else 0, ',.2f')} / "
                                   f"{fmt(r.trades['funding'].sum() if len(r.trades) else 0, ',.2f')}")
        if r.open_position:
            op = r.open_position
            st.markdown(f"**Open position:** {op['side']} {op['contracts']} contracts from {fmt(op['entry'], ',.1f')} · "
                        f"unrealised {fmt(op['unrealised'], '+,.2f')} USD · liquidation ≈ {fmt(op['liq'], ',.0f')} {B('ESTIMATE')}",
                        unsafe_allow_html=True)
        if len(eq):
            fig = go.Figure(go.Scatter(x=eq["time"], y=eq["equity"], mode="lines", line=dict(color="#fd7d02")))
            fig.update_layout(template="plotly_dark", height=230, margin=dict(l=10, r=10, t=10, b=10),
                              paper_bgcolor="#0b1220", plot_bgcolor="#0b1220", yaxis_title="USD (PAPER)")
            st.plotly_chart(fig, width="stretch", key="paper_eq_live")
        if len(r.trades):
            st.dataframe(r.trades[["entry_time", "exit_time", "side", "contracts", "entry_fill", "exit_fill", "exit_reason",
                                   "fees", "funding", "net"]].round({"entry_fill": 1, "exit_fill": 1, "fees": 2, "funding": 2, "net": 2}).iloc[::-1], hide_index=True, width="stretch", height=200)
    live_panel()
    why("A strategy that looked fine in a backtest can behave differently with real-time prices, fees and "
        "funding. The paper run is the first contact with reality, at zero risk.")


# ---------------------------------------------------------------- step 6
def _drift_trades(demo):
    """Live journey: only PAPER trades on REAL Delta prices. SIMULATED data only in the offline Backup demo."""
    if demo:
        return simdata.drift_scenario(SS["flow_pp"]), "SIMULATED"
    return SS.get("flow_live_trades"), "PAPER"


def step_drift(demo):
    st.subheader("6 · Drift watch")
    st.caption("Compares recent trades to the Passport. Ignores normal losing streaks; needs persistent evidence.")
    pp = SS["flow_pp"]
    live = SS.get("flow_live_trades")
    n_live = 0 if live is None else len(live)
    if not demo and n_live < C.MIN_TRADES:
        reason = SS.get("flow_paper_why") or f"the paper run has only {n_live} trades on REAL Delta prices"
        st.warning(f"Drift watch needs {C.MIN_TRADES} trades: {reason}. Steps 7 and 8 still open.")
        cur_tf = (SS.get("flow_spec") or {}).get("timeframe")
        if cur_tf != "1h" and st.button("Switch the timeframe to 1h", key="flow_tf_1h", type="primary"):
            sp = spec.StrategySpec.from_dict(SS["flow_spec"])
            sp.timeframe = "1h"
            set_dials(sp)
            for k in ("flow_autopaper_hash", "flow_live_trades", "flow_paper_open", "flow_paper_why"):
                SS.pop(k, None)
            SS["flow_autopaper"] = True
            st.rerun()
        t = live if live is not None and len(live) else pd.DataFrame(columns=["entry_time", "exit_time", "net"])
        SS["flow_drift"] = {"trades": t, "badge": "PAPER", "states": pd.DataFrame(columns=["trade", "state"]),
                            "state": "NOT ENOUGH DATA"}
        md(f"<div style='display:inline-block;padding:8px 18px;border-radius:10px;border:2px solid {COL['NOT ENOUGH DATA']};"
           f"color:{COL['NOT ENOUGH DATA']};font-weight:800;font-size:1.3rem'>NOT ENOUGH DATA</div>")
        return
    trades, tb = _drift_trades(demo)
    states, w = drift.watch_series(trades, pp)
    first = SS.get("flow_drift") is None
    SS["flow_drift"] = {"trades": trades, "badge": tb, "states": states, "state": states["state"].iloc[-1] if len(states) else "NOT ENOUGH DATA"}

    cur = SS["flow_drift"]["state"]
    _log("DRIFT", f"Strategy ran {len(trades)} {tb} trades", f"Drift watch vs Passport: {cur}",
         cur, "Compared win rate, losing streaks and P&L drift with the Passport baseline.",
         {"HEALTHY": "Keep 100% size", "WATCH": "Advise 70% size", "ALERT": "Advise 40% size, block new risk"}.get(cur, "Wait for more trades"),
         key=(cur, len(trades)))
    md(f"Trades {B(tb)}" + (" · generated to match the Passport, then drift (seeded, repeatable)" if tb == "SIMULATED" else ""))
    md(f"<div style='display:inline-block;padding:8px 18px;border-radius:10px;border:2px solid {COL[cur]};"
       f"color:{COL[cur]};font-weight:800;font-size:1.3rem'>{cur}</div>")
    last = drift.DriftWatch(pp)
    for i in range(1, len(trades) + 1):
        res = last.update(trades.iloc[:i], at=trades["exit_time"].iloc[i - 1])
    if res["dials"]:
        st.markdown("**Which dial is being hurt**")
        for x in res["dials"]:
            st.markdown(f"- **{x['dial']}**: {x['why']}  \n  <span style='color:#8a96b0'>Evidence: {x['evidence']}</span>",
                        unsafe_allow_html=True)
    if w.ignored:
        x = w.ignored[0]
        st.caption(f"Ignored as normal: a {x['streak']}-loss streak around trade {x['trade']} was not unusual for the "
                   f"Passport win rate (p ≥ {C.STREAK_P}).")
    fig = go.Figure(go.Scatter(x=states["trade"], y=trades["net"].cumsum(), mode="lines", line=dict(color="#94a3b8"),
                               name="cumulative P&L"))
    for s0 in ("HEALTHY", "WATCH", "ALERT", "NOT ENOUGH DATA"):
        m = states["state"] == s0
        fig.add_trace(go.Scatter(x=states.loc[m, "trade"], y=trades["net"].cumsum()[m.values], mode="markers",
                                 marker=dict(color=COL[s0], size=8), name=s0))
    fig.update_layout(template="plotly_dark", height=260, margin=dict(l=10, r=10, t=10, b=10), xaxis_title="closed trade #",
                      yaxis_title=f"USD ({tb})", paper_bgcolor="#0b1220", plot_bgcolor="#0b1220")
    st.plotly_chart(fig, width="stretch", key="drift_chart")
    if w.timeline:
        st.markdown("**State timeline**")
        st.dataframe(pd.DataFrame([{"trade #": t["trade"], "time": str(t["at"])[:16], "from": t["from"], "to": t["to"]}
                                   for t in w.timeline]), hide_index=True, width="stretch")
    with st.expander("Thresholds used"):
        st.markdown(f"- Minimum trades: {C.MIN_TRADES}; window: last {C.DRIFT_WINDOW} trades\n"
                    f"- Losing streak counts only if P(streak this long | Passport win rate) < {C.STREAK_P}\n"
                    f"- CUSUM on standardised P&L, k = {C.CUSUM_K}, alarm h = {C.CUSUM_H}\n"
                    f"- WATCH after {C.PERSIST} evaluations in a row with evidence; ALERT when evidence strength ≥ 3; "
                    f"back to HEALTHY after {C.RECOVER} clean evaluations")
    why("A strategy rarely breaks in one trade. It drifts. Catching the drift early is the difference between a "
        "small drawdown and a blown account.")


# ---------------------------------------------------------------- step 7
def step_explain():
    st.subheader("7 · Explain why")
    st.caption("Splits each loss into market move, slippage, fees and funding. The parts add up exactly to the loss.")
    dd = SS["flow_drift"]
    trades, tb = dd["trades"], dd["badge"]
    losers = trades[trades["net"] < 0]
    if losers.empty:
        st.info("No losses yet.")
        return
    sp = attribution.split_all(trades.tail(C.DRIFT_WINDOW * 2), losers_only=True)
    fig = go.Figure()
    colors = {"market": "#60a5fa", "slippage": "#f59e0b", "fees": "#ef4444", "funding": "#a78bfa"}
    for k in attribution.PARTS:
        fig.add_trace(go.Bar(x=sp["trade"].astype(str), y=sp[k], name=k, marker_color=colors[k]))
    fig.update_layout(barmode="relative", template="plotly_dark", height=280, margin=dict(l=10, r=10, t=10, b=10),
                      xaxis_title="losing trade (recent)", yaxis_title=f"USD ({tb})", paper_bgcolor="#0b1220", plot_bgcolor="#0b1220")
    st.plotly_chart(fig, width="stretch", key="attr_bar")
    tot = attribution.total(losers.tail(C.DRIFT_WINDOW))
    a, b, c, d, e = st.columns(5)
    for col, k in zip((a, b, c, d), attribution.PARTS):
        col.metric(k.title(), f"{fmt(tot[k], '+,.2f')}")
    e.metric("= Total loss", f"{fmt(tot['net'], '+,.2f')}", help=f"rounding residual {fmt(tot['rounding'], '+.2e')}")
    md(f"{B(tb)} · rounding residual {fmt(tot['rounding'], '+.2e')} USD")
    cause = attribution.main_cause(tot) or "market"
    span = (pd.Timestamp(trades["exit_time"].iloc[-1]) - pd.Timestamp(trades["entry_time"].iloc[-min(C.DRIFT_WINDOW, len(trades))])).total_seconds() / 86400
    tpd = min(C.DRIFT_WINDOW, len(trades)) / span if span > 0 else None
    templ = attribution.sentence(tot, SS["flow_pp"], tpd)
    facts = {"total_loss_usd": round(tot["net"], 2), "market_usd": round(tot["market"], 2), "slippage_usd": round(tot["slippage"], 2),
             "fees_usd": round(tot["fees"], 2), "funding_usd": round(tot["funding"], 2), "largest_part": cause,
             "dial": attribution.DIAL_FOR[cause][0], "trades_per_day_now": round(tpd or 0, 2),
             "trades_per_day_passport": round(SS["flow_pp"]["baseline"].get("trades_per_day") or 0, 2)}
    dial = {"market": "entry signal", "slippage": "timeframe", "fees": "max trades per day", "funding": "holding time"}[cause]
    out = llm.explain(facts, {"summary": templ, "main_cause": cause, "dial": dial, "confidence": "high"})
    st.markdown(f"> {out['summary']}")
    tag = {"ai": "AI-written, numbers computed by code", "saved": "AI-written (saved), numbers computed by code",
           "template": "Template text (no AI); numbers computed by code"}[out["source"]]
    st.caption(tag)
    with st.expander("Show the numbers"):
        st.json(facts)
    why("'I lost money' has four different fixes. Losing to the market means the signal or regime; losing to "
        "fees means trading less often; slippage means order type; funding means holding time.")


# ---------------------------------------------------------------- step 8
def _demo_account_positions():
    """Open BTCUSD position on the trader's Delta Demo account (read-only, signed GET). None if no key/offline."""
    try:
        from dg.delta_client import TESTNET_BASE, DeltaClient, load_credentials
        try:
            sec = st.secrets
        except Exception:  # noqa: BLE001
            sec = None
        k, sct, _ = load_credentials(sec)
        if not k or _off():
            return None, "no Delta API key loaded" if not k else "offline"
        for p in DeltaClient(TESTNET_BASE, k, sct).positions():
            if p.get("product_symbol") == "BTCUSD" and float(p.get("size") or 0) != 0:
                n = float(p["size"])
                return {"side": "long" if n > 0 else "short", "contracts": int(abs(n)),
                        "price": float(p.get("entry_price") or 0), "leverage": 10.0}, "Delta Demo account"
        return None, "no open BTCUSD position on the Delta Demo account"
    except Exception as e:  # noqa: BLE001
        return None, f"could not read the Delta Demo account ({type(e).__name__})"




JPATH = journal.path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _log(stage, did, detected, decision, why, action, key=None):
    """Add one journey-log event; skips repeats of the same state (Streamlit reruns the page on every click)."""
    last = SS.setdefault("jlog_last", {})
    if key is not None and last.get(stage) == key:
        return
    last[stage] = key
    try:
        journal.add(JPATH, stage, did, detected, decision, why, action)
    except OSError:
        pass


def journal_panel():
    st.markdown("### 📒 Journey log")
    st.caption("Every step of the trade, newest first: what the trader did, what DriftGuard detected, the decision, "
               "why, and the action. Saved on this laptop (data/journal.jsonl).")
    ev = journal.read(JPATH)
    if not ev:
        st.info("No events yet. Create a Passport, open the drift watch, change the position or try an order.")
        return
    df = pd.DataFrame(ev[::-1])[list(journal.FIELDS)]
    df.columns = ["Time", "Stage", "Trader did", "DriftGuard detected", "Decision", "Why", "Action"]
    st.dataframe(df, hide_index=True, width="stretch", height=320)
    c1, c2 = st.columns([1, 1])
    c1.download_button("⬇ Download log (CSV)", df.to_csv(index=False).encode("utf-8"), "driftguard_journey_log.csv",
                       "text/csv", key="jlog_dl")
    if c2.button("🗑 Clear log", key="jlog_clear"):
        journal.clear(JPATH)
        SS["jlog_last"] = {}
        st.rerun()


def _demo_creds():
    from dg.delta_client import load_credentials
    try:
        sec = st.secrets
    except Exception:  # noqa: BLE001
        sec = None
    try:
        k, sct, _ = load_credentials(sec)
    except Exception:  # noqa: BLE001
        k = sct = None
    return k, sct


def show_ticket(t, label):
    """Order ticket + the one Send button. Sends to the Delta Demo testnet only, and only on this click."""
    from dg import order_send
    st.markdown(f"**{label}** · `{t['verb'].upper()} {t['endpoint']}` · ready to send to Delta Demo (testnet)")
    if t.get("why"):
        st.caption(t["why"])
    st.code(json.dumps(t["body"], indent=2), language="json")
    k, sct = _demo_creds()
    try:
        order_send.check(t)
        bad = None
    except order_send.SendRefused as e:
        bad = str(e)
    why_off = bad or ("offline mode" if _off() else None) or (None if k else "connect a Delta Demo API key in the sidebar")
    key = "send_" + "".join(ch for ch in label.lower() if ch.isalnum())[:24]
    c1, c2 = st.columns([1, 3])
    if c1.button("📤 Send to Delta Demo", key=key, disabled=why_off is not None, help=why_off or
                 "Sends this exact order to your Delta Demo (testnet) account. Test funds only; never the live exchange."):
        try:
            res = order_send.send_to_demo(t, k, sct, confirmed=True)
        except order_send.SendRefused as e:
            res = {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "error": f"network ({type(e).__name__})"}
        res["label"], res["at"] = label, pd.Timestamp.now(tz="UTC").strftime("%H:%M:%S UTC")
        b = t["body"]
        _log("ORDER", f"Clicked Send: {label}", f"{b.get('side')} {b.get('size')} {b.get('product_symbol')}"
             + (" (reduce-only)" if b.get("reduce_only") else ""),
             "SENT" if res.get("ok") else "REJECTED", t.get("why") or label,
             f"Delta Demo order {res.get('id')} · state {res.get('state')}" if res.get("ok") else f"Delta Demo said: {res.get('error')}")
        SS.setdefault("sent_orders", []).append(res)
        SS[key + "_res"] = res
    c2.caption("Demo testnet only · sent only when you click · " + (why_off or "key loaded"))
    if not k and not _off():
        st.info(NO_KEY_NOTE)
    r = SS.get(key + "_res")
    if r:
        if r.get("ok"):
            st.success(f"Sent to Delta Demo at {r['at']}: order {r.get('id')} · {r.get('side')} {r.get('size')} · state {r.get('state')}")
        else:
            st.error(f"Delta Demo did not accept it ({r.get('error')}). Nothing was sent to the live exchange.")


def step_guard(s, prod, cdf, cbadge, state):
    st.markdown("### Position guard: resize, hedge or block")
    st.caption("Change the position, the risk limit or the horizon: the risk estimate and the decision update live. "
               "Orders are prepared for Delta's order API. Nothing is sent until the trader clicks Send, and Send only reaches the Delta Demo testnet.")
    price = float(cdf["close"].iloc[-1])
    live_pos, live_src = _demo_account_positions()
    paper_pos = None
    op = (SS.get("flow_paper_open") or None)
    if op:
        paper_pos = {"side": op["side"], "contracts": int(op["contracts"]), "price": float(op["entry"]), "leverage": s.leverage}
    sources = ["Enter a position"] + (["Paper run open position"] if paper_pos else []) + (["My Delta Demo account"] if live_pos else [])
    a, b = st.columns([1, 2])
    src = a.radio("Position", sources, key="guard_src")
    b.caption(f"Delta Demo account: {live_src}. Price now {fmt(price, ',.1f')} ({cbadge}).")
    base = live_pos if src == "My Delta Demo account" else paper_pos if src == "Paper run open position" else \
        {"side": "long", "contracts": max(1, int(round(s.notional / (prod["contract_value"] * price)))), "price": price,
         "leverage": float(s.leverage)}
    c1, c2, c3, c4 = st.columns(4)
    side = c1.selectbox("Side", ["long", "short"], index=["long", "short"].index(base["side"]), key=f"guard_side_{src}")
    n = int(c2.number_input("Contracts (0.001 BTC each)", 1, 10_000_000, int(base["contracts"]), key=f"guard_n_{src}"))
    lev = c3.number_input("Leverage", 1.0, float(prod["max_leverage"]), float(min(base["leverage"], prod["max_leverage"])),
                          1.0, key=f"guard_lev_{src}")
    acct = c4.number_input("Account (USD)", 100.0, 1e8, max(100.0, float(s.account)), 100.0, key="guard_acct")
    c1, c2, c3, c4 = st.columns(4)
    lim = c1.number_input("Risk limit (% of account)", 0.1, 100.0, 2.0, 0.5, key="guard_lim") / 100
    hz = int(c2.select_slider("Horizon (hours)", [1, 4, 8, 12, 24, 48], value=12, key="guard_hz"))
    conf = c3.select_slider("Confidence", [0.95, 0.99], value=0.99, key="guard_conf")
    st_over = c4.selectbox("Drift state", ["from step 6", "HEALTHY", "WATCH", "ALERT"], key="guard_state")
    dstate = state if st_over == "from step 6" else st_over
    pos = {"side": side, "contracts": n, "price": float(base["price"] or price), "leverage": lev}
    g = orders.guard(pos, prod, cdf, acct, lim, dstate, _chain(_off())[0], hz, conf)
    r = g["risk"]
    act = ("No order needed" if g["action"] == "OK" else
           f"Resize order ready: {g['tickets'][0]['body']['side']} {g['tickets'][0]['body']['size']} reduce-only"
           if g["tickets"] else "Resize advised") + (f" · hedge ready: buy {g['hedge']['ticket']['body']['size']} "
                                                     f"{g['hedge']['symbol']}" if g.get("hedge") else "")
    _log("IN-TRADE", f"Holds {side} {n} contracts at {fmt(lev, 'g')}x, account {fmt(acct, ',.0f')} USD, risk limit {fmt(lim, '.1%')}",
         f"{fmt(conf, '.0%')} loss over {hz} h ≈ {fmt(r['loss'], ',.0f')} USD (limit {fmt(g['limit'], ',.0f')}); liquidation {fmt(r['liq_distance'], '.1%')} away; drift {dstate}",
         g["action"] + ("" if g["action"] == "OK" else f": keep {g['keep']} of {n}"), " ".join(g["reasons"]) or "Within limit",
         act, key=(side, n, lev, acct, lim, hz, conf, dstate, g["action"], g["keep"]))
    col = {"OK": "#22c55e", "RESIZE": "#f59e0b"}[g["action"]]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Position size", f"{fmt(r['notional'], ',.0f')} USD")
    m2.metric(f"Est. {fmt(conf, '.0%')} loss in {hz} h", f"{fmt(r['loss'], ',.0f')} USD", f"limit {fmt(g['limit'], ',.0f')}", delta_color="off")
    m3.metric("Move used", f"{fmt(r['move'], '.2%')}", help=f"{orders.Z[conf]} x hourly vol {fmt(r['vol_h'], '.3%')} x sqrt({hz})")
    m4.metric("Liquidation distance", f"{fmt(r['liq_distance'], '.1%')}")
    md(f"{B('ESTIMATE')} risk from BTC's realised volatility ({B(cbadge)} candles) · drift state <b>{dstate}</b>")
    md(f"<div style='border:2px solid {col};border-radius:10px;padding:10px 14px;margin:8px 0'>"
       f"<b style='color:{col};font-size:1.2rem'>Decision: {g['action']}</b>"
       + ("" if g["action"] == "OK" else f" · keep {g['keep']} of {n} contracts") + "<br>"
       + "<br>".join(f"• {x}" for x in g["reasons"]) + "</div>")
    if g["risk_after"]:
        st.caption(f"After the cut: estimated loss {fmt(g['risk_after']['loss'], ',.0f')} USD (limit {fmt(g['limit'], ',.0f')}).")
    h = g["hedge"]
    if h:
        show_ticket(h["ticket"], f"Recommended: hedge (keep full position) · {h['symbol']} (REAL contract, mark {fmt(h['mark'], ',.1f')}, "
                                 f"IV {fmt(h['iv'], '.0%')}, cost about {fmt(h['cost'], ',.0f')} USD)")
    for t in g["tickets"]:
        show_ticket(t, "Fallback: resize (if the hedge costs too much)" if h else "Recommended: resize")
    if h:
        unit = prod["contract_value"] * float(pos["price"])           # USD notional per contract
        fee = prod["taker_fee"]
        opt_fee = min(h["contracts"] * unit * fee, OPTION_FEE_CAP * h["cost"])   # Delta caps option fees at 3.5% of premium
        fee_hedge = n * unit * fee + opt_fee                           # full futures position kept + the new option trade
        fee_resize = g["keep"] * unit * fee                            # only the kept futures volume
        st.dataframe(pd.DataFrame([
            {"": "Futures volume kept", "Hedge": "100%", "Resize": f"{g['keep'] / n:.0%}" if n else "0%"},
            {"": "Extra options trade", "Hedge": "yes", "Resize": "no"},
            {"": "Cost to the trader", "Hedge": f"{fmt(h['cost'], ',.0f')} USD", "Resize": "0 USD"},
            {"": "Estimated Delta fee", "Hedge": f"{fmt(fee_hedge, ',.2f')} USD", "Resize": f"{fmt(fee_resize, ',.2f')} USD"},
        ]), hide_index=True, width="stretch")
        md(f"{B('ESTIMATE')} Delta fee = futures contracts kept × {fmt(prod['contract_value'], 'g')} BTC × price × taker fee "
           f"{fmt(fee, '.2%')}, plus the option trade at the same rate, capped at {OPTION_FEE_CAP:.1%} of the premium "
           f"(Delta's option fee cap).")
    st.markdown("### Pre-trade gate: try a new order")
    st.caption("Type the order a trader is about to send. DriftGuard answers ALLOW, RESIZE or BLOCK before it goes out.")
    c1, c2, c3 = st.columns(3)
    oside = c1.selectbox("New order side", ["buy", "sell"], key="gate_side")
    on = int(c2.number_input("New order contracts", 1, 10_000_000, max(1, n // 2), key="gate_n"))
    olev = c3.number_input("New order leverage", 1.0, float(prod["max_leverage"]), float(lev), 1.0, key="gate_lev")
    gt = orders.gate({"side": oside, "contracts": on, "price": price, "leverage": olev}, pos, prod, cdf, acct, lim, dstate,
                     horizon_h=hz, conf=conf)
    _log("PRE-TRADE", f"Tries to {oside} {on} contracts at {fmt(olev, 'g')}x", f"Open risk vs limit {fmt(lim, '.1%')}; drift {dstate}",
         f"{gt['decision']} ({gt['size']} contracts)", gt["reason"],
         "Order ticket ready to send" if gt["ticket"] else "Order stopped before it reached Delta",
         key=(oside, on, olev, n, side, lim, dstate, gt["decision"], gt["size"]))
    gc = {"ALLOW": "#22c55e", "RESIZE": "#f59e0b", "BLOCK": "#ef4444"}[gt["decision"]]
    md(f"<div style='border:2px solid {gc};border-radius:10px;padding:10px 14px;margin:8px 0'>"
       f"<b style='color:{gc};font-size:1.2rem'>{gt['decision']}</b> · {gt['size']} contracts<br>{gt['reason']}</div>")
    if gt["ticket"]:
        show_ticket(gt["ticket"], "Order as DriftGuard would let it go out")
    SS["guard_last"] = {"action": g["action"], "keep": g["keep"], "n": n, "gate": gt["decision"]}
    st.divider()
    journal_panel()


def step_advice(s=None, prod=None, cdf=None, cbadge=None):
    st.subheader("8 · Advice and action")
    st.caption("A size decision, order tickets ready for Delta's API, and a pre-trade gate. The trader sends the order.")
    dd, pp = SS["flow_drift"], SS["flow_pp"]
    state = dd["state"]
    ok, why_txt = advice.shadow_recovered(dd["trades"], pp)
    size, msg = advice.recommend(state, ok)
    a, b = st.columns([1, 2])
    a.metric("Suggested size", f"{fmt(size, '.0%')}")
    a.markdown(B("ESTIMATE", "rule-based"), unsafe_allow_html=True)
    b.markdown(f"**{msg}**")
    b.markdown("Ladder: " + " → ".join(f"**{fmt(x, '.0%')}**" if abs(x - size) < 1e-9 else f"{fmt(x, '.0%')}" for x in C.LADDER))
    b.caption(f"Return to 100% rule: {why_txt}")
    if state in ("HEALTHY", "NOT ENOUGH DATA"):
        st.success("Nothing to advise: HEALTHY." if state == "HEALTHY" else "Not enough trades yet to advise.")
    wi = advice.what_if(dd["trades"], ladder_size=size if size < 1 else C.LADDER[1])
    st.markdown("**What would have happened over the last 10 trades**")
    st.dataframe(pd.DataFrame([{"Option": x["option"], "P&L (USD)": round(x["pnl"], 2)} for x in wi]), hide_index=True)
    md(f"{B(dd['badge'])} trades · {B('ESTIMATE')} scaling (P&L assumed proportional to size)")
    log = SS.setdefault("flow_choices", [])
    reason = st.text_input("Your reason (optional)", key="flow_reason", placeholder="e.g. market too wild this week")
    c1, c2, c3 = st.columns(3)
    for col, (lbl, choice) in zip((c1, c2, c3), (("Reduce size", f"reduce to {fmt(size if size < 1 else C.LADDER[1], '.0%')}"),
                                                  ("Pause", "pause"), ("Keep going", "keep going (100%)"))):
        if col.button(lbl, key=f"flow_choice_{choice}", width="stretch"):
            advice.log_choice(log, choice, reason, state, pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M:%S UTC"))
    if log:
        st.markdown("**Choice log** (recorded only; nothing was executed)")
        st.dataframe(pd.DataFrame(log).iloc[::-1], hide_index=True, width="stretch")
    if s is not None:
        st.divider()
        step_guard(s, prod, cdf, cbadge, state)


# ---------------------------------------------------------------- page
def render(demo=False):
    now = int(time.time())
    prod, pbadge = _product()
    if demo:
        _demo_prepare(prod)
    s = spec.StrategySpec.from_dict(SS["flow_spec"]) if "flow_spec" in SS else spec.preset("Beginner EMA trend")
    cdf, cbadge, csrc, cfetched, cnotes = _candles(s.timeframe, TF_DAYS[s.timeframe], _off())
    fund = _funding(_off())
    hist, hsrc = _history(_off())

    def ready(i):
        if i <= 1:
            return True, ""
        if SS.get("flow_mode") == "import" and not SS.get("flow_imported"):
            return False, "Load a strategy file in step 1 first."
        if not SS.get("flow_valid", True):
            return False, "Fix the dial errors in step 1 first."
        if i == 2:
            return True, ""
        if i == 3:
            return True, ""
        if not SS.get("flow_pp"):
            return False, "Create the Passport in step 3 first."
        if i in (4, 5, 6):
            return True, ""
        if not SS.get("flow_drift"):
            return False, f"Step 6 needs {C.MIN_TRADES} paper trades on real prices: run step 5 over more days first."
        return True, ""

    if demo:
        st.warning("🛟 BACKUP offline demo (use only if the internet fails): a preset strategy, cached real prices and a SIMULATED drift scenario. No network needed. "
                "Use **Skip to next ▶** to walk through all 8 steps.")
    elif not _off():
        k, _ = _demo_creds()
        st.success(f"🟢 LIVE journey: prices ({cbadge}), funding, option chain and order book come from Delta's API now. "
                   + ("Your Delta Demo key is loaded: step 8 can read your position and send orders to the Demo testnet on your click."
                      if k else "Connect a Delta Demo API key in the sidebar to read your position and enable Send in step 8."))
    if not demo:
        mode = st.radio("How do you want to start?", ["build", "import"], key="flow_mode", horizontal=True,
                        format_func={"build": "🛠 Build your strategy (steps 1–8)",
                                     "import": "📥 Import your strategy (file → steps 2–8)"}.get)
    else:
        mode = "build"
    if not demo and not _off() and not _demo_creds()[0]:
        st.info(NO_KEY_NOTE)
    nav_box = st.container()          # stepper is drawn after the step runs, so it reflects what the step just did
    step = SS.setdefault("flow_step", 1)
    live_n = len(SS.get("flow_live_trades")) if SS.get("flow_live_trades") is not None else 0
    if (not demo and SS.get("flow_pp") and live_n < C.MIN_TRADES
            and (step >= 6 or SS.pop("flow_autopaper", False)) and SS.get("flow_autopaper_hash") != s.hash()):
        _auto_paper(s, prod, cdf, cbadge, fund)
    chip(cnotes)
    if step == 1 and mode == "import":
        step_import(prod)
    elif step == 1:
        s = step_build(prod, demo)
    elif step == 2:
        step_feedback(s, prod, pbadge, cdf, cbadge)
    elif step == 3:
        step_passport(s, prod, cdf, cbadge, fund, hist, now, demo)
    elif step == 4:
        step_stress(s, prod, hist, hsrc, fund, demo)
    elif step == 5:
        step_paper(s, prod, cdf, cbadge, fund, demo, now)
    elif step == 6:
        step_drift(demo)
    elif step == 7:
        step_explain()
    elif step == 8:
        step_advice(s, prod, cdf, cbadge)
    with nav_box:
        stepper(ready)
    st.divider()
    nav(step, ready, "Skip to next ▶" if demo else "Next ▶")
    with st.expander("Glossary"):
        for k, v in GLOSSARY.items():
            st.markdown(f"**{k.title()}**: {v}")
    st.caption(f"Data: prices {cbadge} from {csrc[:90]} (fetched {cfetched}) · products {pbadge} · "
               f"history: {hsrc[:90] if hsrc else 'unavailable'} · times in UTC")


def _demo_prepare(prod):
    """Deterministic demo: preset, Passport and stress results prepared from cached data, no network."""
    if SS.get("flow_demo_ready"):
        return
    s = spec.preset("Demo: EMA trend, 10x, no stop")
    SS["flow_preset"] = "Demo: EMA trend, 10x, no stop"
    for k in ["flow_pp", "flow_stress", "flow_drift", "flow_paper",
                                                               "flow_live_trades", "flow_run_hash", "flow_demo_started"]:
        SS.pop(k, None)
    SS["flow_valid"] = True
    SS["flow_step"] = 1
    SS["flow_use_sim"] = True
    SS["flow_demo_ready"] = True
    set_dials(s)
