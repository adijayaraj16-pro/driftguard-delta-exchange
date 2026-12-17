"""'💰 Value for Delta' tab: retention and fee revenue from the prototype's own stress-test numbers."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import flow_ui
from dg import spec, value
from dg.labels import badge_html as B

SS = st.session_state


@st.cache_data(ttl=3600, show_spinner="Replaying the crash weeks with and without DriftGuard…")
def _compare(spec_dict, risk_limit, offline_flag):
    s = spec.StrategySpec.from_dict(spec_dict)
    s1h = spec.StrategySpec.from_dict(dict(spec_dict, timeframe="1h"))
    prod, _ = flow_ui._product()
    hist, _ = flow_ui._history(offline_flag)
    fund = flow_ui._funding(offline_flag)
    cdf = flow_ui._candles("1h", 90, offline_flag)[0]
    cm = value.compare(hist, s1h, prod, fund, cdf, risk_limit)
    for k in ("raw", "managed"):
        cm[k] = [{x: r[x] for x in ("event", "pnl", "max_drawdown", "liquidated", "trades", "fees")} for r in cm[k]]
    return cm, prod["taker_fee"]


def render():
    st.subheader("💰 Value for Delta")
    st.caption("Traders who blow up their account in a crash week usually stop trading. DriftGuard's position guard cuts "
               "size before those weeks hurt. Below: the same strategy replayed through Delta's real crash weeks with and "
               "without the guard, turned into yearly volume and fee revenue. Change any input.")
    names = list(spec.PRESETS)
    a, b, c = st.columns(3)
    pick = a.selectbox("Typical trader's strategy", names, index=names.index("Aggressive high-leverage"), key="val_preset")
    users = int(b.number_input("Traders using DriftGuard", 10, 10_000_000, 1000, 100, key="val_users"))
    lim = c.number_input("Risk limit they set (% of account)", 0.5, 50.0, 2.0, 0.5, key="val_lim") / 100
    s = spec.preset(pick)
    a, b, c = st.columns(3)
    mvol = a.number_input("Monthly trading volume per trader (USD)", 1000.0, 1e9, 300000.0, 10000.0, key="val_vol",
                          help="Default 300,000 USD: about 30x a 10,000 USD account per month (ESTIMATE, change it)")
    quit_ = b.slider("Traders who quit after blowing up", 0, 100, 70, 5, key="val_quit") / 100
    c.metric("Delta taker fee", "0.05%", help="REAL, from /v2/products/BTCUSD")
    cm, fee = _compare(s.to_dict(), lim, flow_ui._off())
    e = value.economics(cm, users, mvol, quit_, fee)
    st.markdown("#### 1 · Same trader, same crash weeks: without vs with DriftGuard")
    rows = [{"Crash week": r["event"].split(":")[0], "P&L without": round(r["pnl"]), "Max drawdown without": f"{r['max_drawdown']:.0%}",
             "Liquidated without": "YES" if r["liquidated"] else "no", "P&L with DriftGuard": round(m["pnl"]),
             "Max drawdown with": f"{m['max_drawdown']:.0%}", "Liquidated with": "YES" if m["liquidated"] else "no"}
            for r, m in zip(cm["raw"], cm["managed"])]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.markdown(f"{B('REAL')} prices and funding · {B('PAPER')} results · the guard keeps **{cm['keep_share']:.0%}** of the "
                f"position (so the {lim:.1%} risk limit holds) · blow-up = liquidated or drawdown ≥ 50%: "
                f"**{cm['p_raw']:.0%}** of crash weeks without, **{cm['p_man']:.0%}** with.", unsafe_allow_html=True)
    st.markdown("#### 2 · What that means for Delta in a year")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Traders who quit (without)", f"{e['churn_raw'] * users:,.0f}", f"{e['churn_raw']:.0%}", delta_color="off")
    m2.metric("Traders who quit (with)", f"{e['churn_man'] * users:,.0f}", f"{e['churn_man']:.0%}", delta_color="off")
    m3.metric("Traders kept active", f"{e['traders_kept']:,.0f}")
    m4.metric("Fee revenue change", f"{e['revenue_gain']:+,.0f} USD/yr",
              f"{e['revenue_gain'] / e['revenue_raw']:+.1%}" if e["revenue_raw"] else None)
    n1, n2, n3, n4 = st.columns(4)
    n1.metric("Accounts saved / yr", f"{e['accounts_saved']:,.0f}",
              help="Blow-ups (liquidation or a loss of 50%+ in a crash week) that no longer happen: "
                   "traders × crash weeks per year × (blow-up share without − with).")
    n2.metric("Liquidations avoided / yr", f"{e['liquidations_avoided']:,.0f}",
              help="Same, counting only windows where the account hit Delta's maintenance margin (REAL 0.25%).")
    n3.metric("Volume kept / yr", f"{e['volume_kept'] / 1e6:+,.1f} M USD",
              help="Trading volume with DriftGuard minus without: kept traders add volume, smaller size in crash weeks removes some.")
    n4.metric("Fees kept / yr", f"{e['fees_kept']:+,.0f} USD", help="Volume kept × Delta's REAL taker fee.")
    st.caption(f"All computed live in this app from the replay above ({B('PAPER')} on {B('REAL')} prices). Change any input and they change.",
               unsafe_allow_html=True)
    fig = go.Figure(go.Bar(x=["Without DriftGuard", "With DriftGuard"], y=[e["revenue_raw"], e["revenue_man"]],
                           marker_color=["#64748b", "#fd7d02"], text=[f"{e['revenue_raw']:,.0f}", f"{e['revenue_man']:,.0f}"],
                           textposition="outside"))
    fig.update_layout(template="plotly_dark", height=280, margin=dict(l=10, r=10, t=30, b=10), title="Delta fee revenue per year (USD)",
                      paper_bgcolor="#0b1220", plot_bgcolor="#0b1220")
    st.plotly_chart(fig, width="stretch", key="val_chart")
    with st.expander("How these numbers are computed"):
        st.markdown(
            f"- Crash weeks per year in Delta's data: {len(cm['raw'])} weeks / history length = **{cm['bad_weeks_per_year']:.2f}**\n"
            f"- Yearly quit rate = 1 − (1 − blow-up share × quit share)^(crash weeks per year)\n"
            f"- Fee revenue = traders × (1 − quit rate / 2) × yearly volume × taker fee (a quitter leaves mid-year on average)\n"
            f"- With DriftGuard, size is cut only in the weeks the guard fires: volume × {e['vol_factor']:.3f}\n"
            f"- Not counted (upside): hedge orders the guard prepares (options volume), and new beginners who start "
            f"trading because the coach makes it safer.")
        st.caption("Blow-up shares come from the stress replay (PAPER on REAL prices). Quit share and volume are your inputs "
                   "(ESTIMATE). Safe strategies gain little or lose a little volume; high-leverage traders are where Delta "
                   "keeps customers.")
    st.markdown("#### 3 · Where else DriftGuard helps Delta")
    st.markdown("- **More orders:** every resize or hedge is an order sent through Delta's API (`POST /v2/orders`).\n"
                "- **Options volume:** hedge suggestions use real contracts from Delta's option chain.\n"
                "- **New traders:** the Learn tab and Beginner mode make a first trade less scary.\n"
                "- **Easy to ship:** public endpoints + one signed GET for positions + the existing POST /v2/orders; no new infrastructure.")
