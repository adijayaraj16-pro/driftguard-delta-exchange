"""'🧪 Judge tests' tab: live scenarios to show the judges, plus the automated test suite run live with plain-English names."""
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import streamlit as st

from dg import spec

DASH = Path(__file__).resolve().parent
SS = st.session_state

# (title, what it proves, set-up: preset/timeframe/step, what to click, what the judges should see)
SCENARIOS = [
    ("1. The danger warning before any trade",
     "DriftGuard catches a dangerous setup before money is at risk.",
     ("Demo: EMA trend, 10x, no stop", None, 2),
     "Live journey → step 2 (already opened by the button).",
     "Pre-flight: 'Liquidation comes before your stop' and 'each trade risks ~X% of the account'. Every number has a formula."),
    ("2. Strategy Passport (what 'normal' looks like)",
     "We measure normal behaviour first, so drift is judged against it.",
     ("Beginner EMA trend", None, 3),
     "Step 3 → Create Passport.",
     "Built-for market type, trades/day, win rate, avg win/loss, fee share. Badges: PAPER trades on REAL prices."),
    ("3. Crash stress test on real Delta history",
     "How the dials behave in the worst real weeks (Aug 2024, Feb 2026, Aug 2026, Dec 2026).",
     ("Beginner EMA trend", None, 4),
     "Create Passport in step 3 first, then step 4 → Run crash stress test.",
     "4 windows found automatically, P&L bars, drawdown curves, Strength Score with its formula. 'Stress test, not a prediction.'"),
    ("4. Same strategy, faster timeframe = much riskier",
     "Replays on the strategy's own 15-minute candles from Delta Trade Data.",
     ("Aggressive high-leverage", "15m", 4),
     "Step 3 → Create Passport, then step 4 → Run crash stress test.",
     "Strength Score about 27 (vs 59 on 1h candles): drawdowns 64-88%, ~13,000 USD in fees. 'Candles' column says 15m."),
    ("5. Options on Delta's live option chain",
     "Real contracts, real mark prices and implied vol from Delta; what a ±20% move does.",
     ("Short strangle (unhedged)", None, 2),
     "Step 2, scroll to 'Your options legs on Delta's live option chain'.",
     "Real symbols (e.g. C-BTC-51000-...), premium collected ~50 USD vs ~-285 USD on a 20% move: '5.7x the premium'."),
    ("6. Live paper run (pretend trades, zero risk)",
     "Paper trading on Delta prices, no look-ahead, nothing sent to Delta.",
     ("Beginner EMA trend", None, 5),
     "Create Passport (step 3), then step 5 → pick the longest replay → ⏭ Jump to end (or ▶ Start at 600x).",
     "Equity curve, trade list with fees and funding per trade, open position with estimated liquidation price."),
    ("7. Drift watch on our own paper trades",
     "Detects when the strategy stops behaving like its Passport, and ignores normal losing streaks.",
     ("Beginner EMA trend", None, 6),
     "After scenario 6 (20+ trades), open step 6.",
     "HEALTHY / WATCH / ALERT chip, which dial is hurt, state timeline, 'ignored as normal' note. Badge PAPER."),
    ("8. Explain why: the loss split adds up exactly",
     "Every loss = market + slippage + fees + funding, to the cent.",
     ("Beginner EMA trend", None, 7),
     "After step 6, open step 7 → 'Show the numbers'.",
     "Stacked bars, totals, rounding residual ~0. Text is a template or 'AI-written, numbers computed by code'."),
    ("9. Advice only: you decide, nothing is executed",
     "DriftGuard never sends an order by itself.",
     ("Beginner EMA trend", None, 8),
     "Step 8 → type a reason → press Pause.",
     "Size ladder 100/70/40, what-if table, choice log saying 'executed: nothing (advice only)'."),
    ("11. Resize, hedge or block (the action)",
     "DriftGuard turns its decision into orders for Delta's API: resize, hedge with a real option, or block a new order.",
     ("Aggressive high-leverage", None, 8),
     "Create Passport (step 3), open step 6, then step 8 → Position guard. Change contracts, risk limit or horizon.",
     "Decision OK / RESIZE with reasons, a reduce-only order ticket, a hedge ticket on a real Delta option, and the "
     "pre-trade gate turning ALLOW → RESIZE → BLOCK as the judge raises the order size or sets drift to ALERT."),
    ("12. Value for Delta",
     "Same trader through Delta's real crash weeks with and without the guard → traders kept and fee revenue.",
     None,
     "Open the 💰 Value for Delta tab. Change the strategy, number of traders, volume or quit share.",
     "Aggressive preset: 1 in 4 crash weeks blows the account without DriftGuard, none with it; ~247 of 1,000 traders "
     "kept; Delta fee revenue about +11%. Safe presets: about 0 to -2% (the cost of the guard)."),
    ("10. Works with no internet",
     "Full 8-step walkthrough from cached Delta data, same result every time.",
     None,
     "Backup only, if the internet fails: sidebar → turn on '🛟 Backup: Flow demo (8 steps, offline)' → press 'Skip to next ▶' 7 times.",
     "All 8 steps play without network. Banner 'Advice only…' on every screen."),
]

# Plain-English names for the tests judges care about most.
HEADLINE = {
    "test_no_order_placement_code": ("Safety", "The code base contains no order-placing or money-moving calls"),
    "test_secret_never_in_repr_or_errors": ("Safety", "API secret never appears in logs, errors or printouts"),
    "test_llm_guardrails": ("Safety", "AI text with made-up numbers is rejected; falls back to the template"),
    "test_llm_facts_are_cleaned": ("Safety", "Account ids, keys and emails are stripped before anything goes to the AI"),
    "test_offline_mode_never_calls_network": ("Reliability", "Offline mode never touches the network"),
    "test_modules_import_offline": ("Reliability", "Everything loads with no internet"),
    "test_flow_demo_offline_end_to_end": ("Reliability", "Full 8-step demo runs end to end offline"),
    "test_flow_real_paper_trades_feed_drift_watch": ("Reliability", "Real paper trades flow into the drift watch"),
    "test_attribution_sums_to_loss": ("Correct maths", "Loss split (market+slippage+fees+funding) equals the loss exactly"),
    "test_simulation_deterministic_and_no_lookahead": ("Correct maths", "Simulator never peeks at future prices; same input = same output"),
    "test_liquidation": ("Correct maths", "Liquidation distance formula at 2x, 10x, 50x"),
    "test_strength_score": ("Correct maths", "Strength Score stays between 0 and 100 and punishes liquidation"),
    "test_streak_probability": ("Correct maths", "Losing-streak probability matches exact maths"),
    "test_drift_ignores_normal_streak_and_flags_shift": ("Drift detection", "Normal losing streak ignored; real shift flagged"),
    "test_drift_min_trades_and_hysteresis": ("Drift detection", "Needs 20 trades; no flip-flopping between states"),
    "test_preflight_rules": ("Risk checks", "Each pre-flight warning fires exactly when it should"),
    "test_spec_validation": ("Risk checks", "Impossible dial values are rejected"),
    "test_wiped_account_stops_trading": ("Risk checks", "A wiped account stops trading"),
    "test_stress_windows_on_real_cached_history": ("Real data", "Crash windows found in real Delta history"),
    "test_stress_replays_on_native_timeframe_when_covered": ("Real data", "Stress test uses the strategy's own timeframe"),
    "test_clean_spikes_fixes_isolated_prints_only": ("Real data", "Bad single prints cleaned; real moves kept"),
    "test_option_chain_parses_and_picks_nearest": ("Real data", "Delta option chain parsed; nearest listed contract chosen"),
    "test_options_today_premium_and_shocks": ("Real data", "Options premium and shock losses computed correctly"),
    "test_guard_resizes_only_when_risk_exceeds_limit": ("Order actions", "Guard resizes only when risk is above the limit; reduce-only ticket"),
    "test_gate_allow_resize_block": ("Order actions", "Pre-trade gate: ALLOW, RESIZE and BLOCK each fire when they should"),
    "test_orders_module_never_sends": ("Safety", "Order tickets are prepared, never sent by DriftGuard"),
    "test_value_for_delta_economics": ("Value for Delta", "Retention and fee revenue maths"),
    "test_paging_splits_requests": ("Real data", "Long histories fetched in pages of 2000 candles"),
    "test_candle_normalisation": ("Real data", "Out-of-order, duplicate and unfinished candles handled"),
    "test_lfs_pointer": ("Real data", "Missing Git LFS data detected with a clear message"),
    "test_sign_known_vector": ("Delta API", "Request signature matches Delta's documented example"),
}

FILE_AREA = {"test_signing.py": "Delta API", "test_fills_and_slippage.py": "Fills & slippage", "test_upgrades.py": "Strategy health",
             "test_drift_and_fallback.py": "Drift detection", "test_coach.py": "Beginner coach", "test_alerts.py": "Alerts",
             "test_effects.py": "Visuals", "test_demo_and_outage.py": "Reliability", "test_v2.py": "8-step engine",
             "test_flow_demo.py": "Reliability"}


def _setup(sc, i=None):
    SS["judge_loaded"] = i
    preset, tf, step = sc
    s = spec.preset(preset)
    if tf:
        s.timeframe = tf
    import flow_ui
    flow_ui.set_dials(s)
    SS["flow_preset"] = preset
    SS["flow_valid"] = True
    if SS.get("flow_pp") and SS["flow_pp"].get("spec_hash") != s.hash():
        for k in ("flow_pp", "flow_stress", "flow_drift", "flow_paper", "flow_live_trades", "flow_run_hash", "flow_baseline"):
            SS.pop(k, None)
    SS["flow_step"] = step if (step <= 3 or SS.get("flow_pp")) else 3


def _run_suite():
    xml = DASH / "tests" / ".last_run.xml"
    t0 = time.time()
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}"],
                       cwd=str(DASH), capture_output=True, text=True, timeout=600)
    rows = []
    for tc in ET.parse(xml).getroot().iter("testcase"):
        name = tc.get("name", "")
        base = name.split("[")[0]
        f = tc.get("classname", "").split(".")[-1] + ".py"
        status = "FAIL" if tc.find("failure") is not None or tc.find("error") is not None else (
            "skipped" if tc.find("skipped") is not None else "PASS")
        area, plain = HEADLINE.get(base, (FILE_AREA.get(f, "Other"), base.replace("test_", "").replace("_", " ").capitalize()))
        rows.append({"Area": area, "What it proves": plain + (f"  [{name[len(base):]}]" if "[" in name else ""),
                     "Result": status, "Headline": base in HEADLINE, "Test": f"{f}::{name}", "Time (s)": float(tc.get("time", 0))})
    return pd.DataFrame(rows), time.time() - t0, p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""


SAVED = DASH / "tests" / "last_results.json"


def save_results():
    """Run the suite once (locally or in CI) and save the results the app shows read-only."""
    import json
    df, secs, summary = _run_suite()
    SAVED.write_text(json.dumps({"ran_utc": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "secs": secs,
                                 "summary": summary, "rows": df.to_dict("records")}, indent=1), encoding="utf-8")
    return summary


def _saved():
    import json
    try:
        d = json.loads(SAVED.read_text(encoding="utf-8"))
        return pd.DataFrame(d["rows"]), d["secs"], f"{d['summary']} · ran {d['ran_utc']}"
    except (OSError, ValueError, KeyError):
        return None


def render():
    st.subheader("🧪 Tests to show the judges")
    st.caption("Part A: live scenarios to demonstrate (each button loads the right setup in the 🟢 Live journey tab). "
               "Part B: the automated checks, run live in front of the judges.")
    st.markdown("### A · Live scenarios")
    for i, (title, proves, sc, click, see) in enumerate(SCENARIOS):
        with st.container(border=True):
            a, b = st.columns([4, 1])
            a.markdown(f"**{title}**  \n{proves}")
            a.markdown(f"<span style='color:#8a96b0'>How: {click}<br>Judges should see: {see}</span>", unsafe_allow_html=True)
            if sc:
                b.button("Load this setup", key=f"judge_sc_{i}", width="stretch", on_click=_setup, args=(sc, i))
                if SS.get("judge_loaded") == i:
                    b.success("Loaded. Open the 🟢 Live journey tab.")
    st.markdown("### B · Automated checks (read-only results)")
    st.caption("Results of the last full pytest run, saved with the code (`python judge_tests.py`). "
               "Visitors cannot start test runs from the public app.")
    res = _saved()
    if res is None:
        return
    df, secs, summary = res
    n_pass, n_fail = int((df["Result"] == "PASS").sum()), int((df["Result"] == "FAIL").sum())
    a, b, c = st.columns(3)
    a.metric("Passed", n_pass)
    b.metric("Failed", n_fail)
    c.metric("Time", f"{secs:.0f} s")
    (st.success if n_fail == 0 else st.error)(summary or f"{n_pass} passed, {n_fail} failed")
    st.markdown("**Headline checks** (the ones to read out)")
    h = df[df["Headline"]].sort_values(["Area", "What it proves"])
    st.dataframe(h[["Area", "What it proves", "Result"]], hide_index=True, width="stretch", height=38 + 35 * len(h))
    with st.expander(f"All {len(df)} tests"):
        st.dataframe(df.sort_values(["Area", "Test"])[["Area", "What it proves", "Result", "Test", "Time (s)"]],
                     hide_index=True, width="stretch")


if __name__ == "__main__":
    print(save_results())
