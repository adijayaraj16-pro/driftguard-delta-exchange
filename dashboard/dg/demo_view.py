"""Streamlit rendering of Demo mode (8 steps, one 'Next step' button). Works offline."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from . import allocation, demo, fillcheck, regime

DARK = dict(template="plotly_dark", paper_bgcolor="#0b1220", plot_bgcolor="#0b1220", margin=dict(l=10, r=10, t=36, b=10))


def _say(text):
    st.markdown(f"<div class='dg-say'>🗣️ {text}</div>", unsafe_allow_html=True)


def _alloc_chart(steps, upto=None, title="", key=None):
    s = steps if upto is None else steps[steps["trade"] <= upto]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=s["trade"], y=s["paper_full"].cumsum(), name="100% paper copy", line=dict(color="#8a96b0")))
    fig.add_trace(go.Scatter(x=s["trade"], y=s["paper_throttled"].cumsum(), name="DriftGuard-sized copy",
                             line=dict(color="#fd7d02", width=2.5)))
    fig.add_trace(go.Scatter(x=s["trade"], y=s["alloc_applied"], name="size of trade", yaxis="y2",
                             line=dict(color="#22c55e", shape="hv", dash="dot")))
    fig.update_layout(**DARK, height=340, title=title, xaxis_title="closed trade #", yaxis_title="cumulative P&L (USD)",
                      yaxis2=dict(overlaying="y", side="right", range=[0, 1.05], tickformat=".0%", title="size"),
                      legend=dict(orientation="h", y=-0.25))
    st.plotly_chart(fig, width="stretch", key=key)


def render(badge, md, md_badge_cls, cv, hourly, hmm, params, example_path):
    recent_n, baseline_n, drop = params
    cv_used = cv or demo.DEFAULT_CV
    if "demo_step" not in st.session_state:
        st.session_state.demo_step = 0
    i = st.session_state.demo_step
    n = len(demo.TITLES)
    ctx = demo.build_context(cv_used, hourly.df, recent_n, baseline_n, drop, hourly.origin, hourly.fetched_utc)
    if i == 2:
        ex, ex_label = demo.load_or_make_example(example_path, cv_used)
        rc = fillcheck.replay_example(ex)
        ctx.update(fill=rc["avg_fill_price"], signal=ex["signal_price"], btc=rc["btc"], slip=rc["slippage_cost_usd"])

    st.progress((i + 1) / n, text=f"Demo step {i + 1} of {n} · {demo.TITLES[i]}")
    _say(demo.step_text(i, ctx))

    if i == 0:
        badge(md.label, md_badge_cls)
        lab = regime.label(hourly.df)
        cur = lab.dropna(subset=["regime"]).iloc[-1]
        a, b, c = st.columns(3)
        a.metric("BTCUSD last", f"{md.df['close'].iloc[-1]:,.1f}")
        b.metric("Market regime", cur["regime"])
        c.metric("Volatility vs 30-day normal", f"{cur['vol_ratio']:.2f}×")
        fig = go.Figure(go.Scatter(x=lab["time"], y=lab["close"], mode="lines", line=dict(color="#8a96b0", width=1),
                                   name="hourly close"))
        for s_, colr in (("ELEVATED", "#f5a524"), ("STRESS", "#ef4444")):
            z = lab[lab["regime"] == s_]
            fig.add_trace(go.Scatter(x=z["time"], y=z["close"], mode="markers", marker=dict(color=colr, size=4), name=s_))
        fig.update_layout(**DARK, height=320, title="BTCUSD, last 30 days, coloured by regime")
        st.plotly_chart(fig, width="stretch", key="d0")
        if hmm:
            st.caption("Trained DriftGuard models (precomputed): " +
                       " · ".join(f"{k}: {v['regime']} (as of {v['as_of']})" for k, v in hmm.items()))
        st.caption(f"Hourly data: {hourly.label}. 5-minute data: {md.label}.")
    elif i == 1:
        badge("SIMULATED example signals", "sim")
        _, sigs, _ = demo.sim_book(cv_used)
        show = sigs.tail(4)[["created_utc", "side", "intended_price", "strategy"]].copy()
        show["created_utc"] = show["created_utc"].dt.strftime("%d %b %H:%M UTC")
        st.dataframe(show, hide_index=True, width="stretch")
        st.caption("In live use: 🎯 Signals & Fill Check tab → fill side, intended price, strategy → Record signal, "
                   "then place the order by hand in Delta Demo and link it.")
    elif i == 2:
        badge(ex_label, "cached" if ex_label.startswith("CACHED") else "sim")
        a, b, c, d = st.columns(4)
        a.metric("Intended (signal)", f"{ex['signal_price']:,.2f}")
        b.metric("Weighted fill", f"{rc['avg_fill_price']:,.2f}")
        c.metric("Filled", f"{rc['btc']:.4f} BTC")
        d.metric("Slippage (before fees)", f"{rc['slippage_cost_usd']:+.4f} USD")
        st.markdown("**Check it:** " + fillcheck.formula(ex["side"], ex["signal_price"], rc["avg_fill_price"], rc["btc"]))
        st.dataframe(pd.DataFrame(ex["fills"]), hide_index=True, width="stretch")
        st.caption(f"{ex['side'].upper()} {ex['symbol']} · contract size {ex['contract_value_btc']} BTC · "
                   "negative slippage would mean a better price than intended.")
    elif i == 3:
        badge("SIMULATED example trade", "sim")
        tr, out = demo.explained_trade(cv_used)
        if out:
            tb = out["table"].copy()
            fig = go.Figure(go.Waterfall(x=list(tb["component"]) + ["Net P&L"], y=list(tb["usd"]) + [0],
                                         measure=["relative"] * len(tb) + ["total"],
                                         decreasing=dict(marker=dict(color="#ef4444")),
                                         increasing=dict(marker=dict(color="#22c55e")),
                                         totals=dict(marker=dict(color="#fd7d02"))))
            fig.update_layout(**DARK, height=320, title=f"Where the {out['net_pnl']:+.2f} USD came from")
            st.plotly_chart(fig, width="stretch", key="d3")
            tb["usd"] = tb["usd"].map(lambda v: f"{v:+,.4f}")
            st.dataframe(tb, hide_index=True, width="stretch")
            st.caption(f"Sum of parts {out['sum']:+.4f} = net P&L {out['net_pnl']:+.4f} (residual {out['residual']:+.6f}). "
                       + " · ".join(out["flags"]))
    elif i == 4:
        badge("SIMULATED example account · account-level", "sim")
        _, _, ct = demo.sim_book(cv_used)
        from . import drift
        r = drift.evaluate(ct["net_pnl"], recent_n, baseline_n, drop)
        badge(r.status, {"OK": "ok", "WATCH": "watch", "INSUFFICIENT": "ins"}[r.status])
        a, b, c = st.columns(3)
        a.metric(f"Baseline win rate ({baseline_n} trades)", f"{r.baseline_win_rate:.0%}")
        b.metric(f"Recent win rate ({recent_n} trades)", f"{r.recent_win_rate:.0%}")
        c.metric("Alarm line", f"{r.threshold:.0%}")
        st.markdown(f"**{r.baseline_win_rate:.0%} × (1 − {drop:.0%}) = {r.threshold:.0%}** · recent "
                    f"{r.recent_win_rate:.0%} {'≤' if r.status == 'WATCH' else '>'} {r.threshold:.0%} → **{r.status}**")
        rm = drift.rolling_metrics(ct["net_pnl"], recent_n)
        fig = go.Figure(go.Scatter(x=rm["trade"], y=rm["rolling_win_rate"], line=dict(color="#fd7d02"),
                                   name=f"win rate, last {recent_n}"))
        fig.add_hline(y=r.threshold, line=dict(color="#ef4444", dash="dash"), annotation_text="alarm line")
        fig.update_layout(**DARK, height=300, yaxis_tickformat=".0%", xaxis_title="closed trade #")
        st.plotly_chart(fig, width="stretch", key="d4")
    elif i in (5, 7):
        badge("SIMULATED replay · sustained deterioration", "sim")
        p = allocation.AllocParams(baseline_n=baseline_n, recent_n=recent_n, drop=drop)
        steps, ch = allocation.run(allocation.scenario("deterioration"), p)
        c40 = demo.first_change_to(ch, 0.4)
        upto = (c40["trade"] + 3) if (i == 5 and c40) else None
        _alloc_chart(steps, upto, key=f"d{i}")
        shown = [c for c in ch if upto is None or c["trade"] <= upto]
        st.dataframe(pd.DataFrame([{"after trade": c["trade"], "size": f"{c['from']:.0%} → {c['to']:.0%}",
                                    "why": c["reason"]} for c in shown]), hide_index=True, width="stretch")
        if i == 7:
            sm = allocation.summary(steps)
            st.dataframe(pd.DataFrame([{"copy": "100% paper copy", "final P&L (USD)": round(sm["paper_full"]["final_pnl"], 2),
                                        "max drawdown (USD)": round(sm["paper_full"]["max_drawdown"], 2)},
                                       {"copy": "DriftGuard-sized copy",
                                        "final P&L (USD)": round(sm["paper_throttled"]["final_pnl"], 2),
                                        "max drawdown (USD)": round(sm["paper_throttled"]["max_drawdown"], 2)}]),
                         hide_index=True, width="stretch")
        elif shown and shown[-1].get("to_restore"):
            st.caption("To restore: " + shown[-1]["to_restore"])
    elif i == 6:
        badge("SIMULATED replay · short losing streak", "sim")
        p = allocation.AllocParams(baseline_n=baseline_n, recent_n=recent_n, drop=drop)
        steps, ch = allocation.run(allocation.scenario("short_streak"), p)
        _alloc_chart(steps, key="d6")
        st.caption(f"Size changes: {len(ch)}. A cut needs both the last {p.recent_n} and last {p.short_n} trades below "
                   f"the alarm line for {p.confirm} closed trades in a row; three losses then wins never get there.")

    l, _, r = st.columns([1, 4, 1])
    if l.button("◀ Back", disabled=i == 0, width="stretch"):
        st.session_state.demo_step = i - 1
        st.rerun()
    if r.button("Next step ▶" if i < n - 1 else "↺ Restart", type="primary", width="stretch"):
        st.session_state.demo_step = (i + 1) % n
        st.rerun()

