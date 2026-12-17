"""
DriftGuard · Delta Demo dashboard
Run:  E:\\DRIFTGUARD\\.venv\\Scripts\\python.exe -m streamlit run app.py      (from E:\\DRIFTGUARD\\dashboard)

Flow: record a signal -> place the trade manually in Delta Demo -> match its fills -> slippage -> strategy health.
Sends no order by itself. The only order path is dg/order_send.py: Delta Demo testnet only, on the trader's Send click.
"""
import html
import json
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dg import alerts, allocation, coach, demo, demo_view, effects, news, paper, audit, drift, explain, fillcheck, market, regime, sample_data, store, trades
from dg.delta_client import TESTNET_BASE, offline, DeltaClient, DeltaError, load_credentials

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
os.makedirs(DATA, exist_ok=True)
CANDLE_CACHE = os.path.join(DATA, "cache_candles.json")
PRODUCT_CACHE = os.path.join(DATA, "cache_product.json")
HOURLY_CACHE = os.path.join(DATA, "cache_candles_1h.json")
EXAMPLE_PATH = os.path.join(DATA, "examples", "fill_check_example.json")
AUDIT_PATH = os.path.join(DATA, "allocation_audit.jsonl")
ROOT = os.path.dirname(HERE)
SYMBOL = "BTCUSD"

os.environ.setdefault("DG_OFFLINE_BASE", os.environ.get("DG_OFFLINE", ""))   # value at server start, kept once
_ORIG_OFFLINE = os.environ["DG_OFFLINE_BASE"].strip() in ("1", "true", "yes")
st.set_page_config(page_title="DriftGuard · Delta Demo", page_icon="🛡️", layout="wide", initial_sidebar_state="collapsed")
st.markdown("""<style>
.st-key-dg_health_card{position:relative;border:1px solid #343d4a;border-radius:14px;padding:16px 18px;overflow:hidden;background:#1d222b}
.st-key-dg_health_card .st-key-dgfx_bg{position:absolute!important;inset:0;z-index:0;pointer-events:none;margin:0!important}
.st-key-dg_health_card .st-key-dgfx_bg iframe{position:absolute;inset:0;height:100%!important;width:100%!important;pointer-events:none}
.st-key-dg_health_card [data-testid="stHorizontalBlock"]{position:relative;z-index:1}
.st-key-dgfx_hero iframe,.st-key-dgfx_spiral iframe{display:block}
.dg-state{border:2px solid;border-radius:10px;padding:10px 12px;margin-bottom:8px;font-size:1.05rem;background:rgba(20,23,29,.85)}
.dg-say{font-size:1.15rem;line-height:1.5;background:#1d222b;border-left:4px solid #ff812f;padding:.8rem 1rem;border-radius:6px;margin:.4rem 0 1rem}
.dg-badge{display:inline-block;padding:3px 12px;border-radius:999px;font-weight:700;font-size:13px;letter-spacing:.5px}
.real{background:rgba(34,197,94,.15);color:#22c55e;border:1px solid #22c55e}
.cached{background:rgba(59,130,246,.15);color:#60a5fa;border:1px solid #60a5fa}
.sim{background:rgba(245,165,36,.15);color:#f5a524;border:1px solid #f5a524}
.bad{background:rgba(239,68,68,.15);color:#ef4444;border:1px solid #ef4444}
.ok{background:rgba(34,197,94,.15);color:#22c55e;border:1px solid #22c55e}
.watch{background:rgba(239,68,68,.15);color:#ef4444;border:1px solid #ef4444}
.ins{background:#1b2540;color:#8a96b0;border:1px solid #2a3a5c}
</style>""", unsafe_allow_html=True)
st.markdown(f"<style>{Path(HERE, 'theme.css').read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


def badge(text, cls):
    st.markdown(f'<span class="dg-badge {cls}">{text}</span>', unsafe_allow_html=True)


def ist(ts):
    return "—" if ts is None or pd.isna(ts) else pd.Timestamp(ts).tz_convert("Asia/Kolkata").strftime("%d %b %H:%M:%S IST")


# ---------------------------------------------------------------- sidebar
try:
    _secrets = st.secrets
    _ = len(_secrets)
except Exception:
    _secrets = None
API_KEY, API_SECRET, CRED_SRC = load_credentials(_secrets)
BASE = os.environ.get("DELTA_BASE_URL", TESTNET_BASE)

def _remote():
    """True when the page is opened through the public link (not on the laptop itself)."""
    try:
        h = st.context.headers
        host = (h.get("Host") or "").split(":")[0].lower()
        return bool(h.get("Cf-Connecting-Ip")) or host not in ("localhost", "127.0.0.1", "", "[::1]")
    except Exception:  # noqa: BLE001
        return False


REMOTE = _remote()

with st.sidebar:
    st.markdown("## 🛡️ Drift**Guard**")
    st.caption("Delta Demo guard · sends only on your click")
    st.write("**API:**", BASE)
    st.write("**Credentials:**", f"found ({CRED_SRC})" if API_KEY else "missing")
    if REMOTE:
        st.caption("🔒 Key setup and phone alerts can only be changed on the laptop itself, not through the public link.")
    with st.expander("🔑 Connect Delta Demo API key", expanded=not bool(API_KEY) and not REMOTE):
      if not REMOTE:
        if API_KEY:
            st.success("✅ A Delta Demo key is saved on this laptop. You do NOT need to paste it again.")
            if st.button("🔌 Test the saved key", key="dg_test_saved"):
                try:
                    _c = DeltaClient(BASE, API_KEY, API_SECRET, timeout=12)
                    st.success(f"WORKS: Delta accepted the key ({len(_c.positions())} open position(s)).")
                except DeltaError as _e:
                    if _e.kind in ("timeout", "network"):
                        st.warning("The internet is slow right now, so Delta did not answer in time. Not a key problem: try again in a minute.")
                    elif "whitelist" in str(_e):
                        st.error("Delta blocked this network's IP. Add this laptop's current IP to the key's whitelist on Delta.")
                    else:
                        st.error(f"Delta said: {_e}")
            st.caption("Only fill the form below to REPLACE the key with a new one.")
        st.caption("Paste from the Delta page (Ctrl+V). Saved only to .streamlit/secrets.toml on this laptop (git-ignored), never shown.")
        with st.form("keyform", clear_on_submit=True):
            in_key = st.text_input("API key", type="password")
            in_sec = st.text_input("API secret", type="password")
            if st.form_submit_button("Save & test"):
                in_key, in_sec = (in_key or "").strip(), (in_sec or "").strip()
                if not in_key or not in_sec:
                    st.error("Both fields are needed.")
                else:
                    os.makedirs(os.path.join(HERE, ".streamlit"), exist_ok=True)
                    with open(os.path.join(HERE, ".streamlit", "secrets.toml"), "w", encoding="utf-8") as fh:
                        fh.write(f'DELTA_API_KEY = "{in_key}"\nDELTA_API_SECRET = "{in_sec}"\n')
                    os.environ["DELTA_API_KEY"], os.environ["DELTA_API_SECRET"] = in_key, in_sec
                    try:
                        _c = DeltaClient(BASE, in_key, in_sec, timeout=12)
                        _p, _f = _c.positions(), _c.fills(max_pages=1)
                        st.success(f"WORKS: {len(_p)} position(s), {len(_f)} fill(s). Saved.")
                        st.cache_data.clear()
                    except DeltaError as _e:
                        if _e.kind in ("timeout", "network"):
                            st.warning("Saved. The internet is slow right now, so Delta did not answer in time. "
                                       "This is not a key problem: refresh the page in a minute.")
                        else:
                            st.error(f"Saved, but Delta said: {_e}. A new key needs ~5 min to activate; "
                                     "also check the IP whitelist.")
    TG_PATH = os.path.join(HERE, ".streamlit", "telegram.json")
    tg_token, tg_chat = alerts.load(TG_PATH)
    with st.expander("📱 Phone alerts (Telegram)", expanded=False):
        st.caption("DriftGuard sends you a Telegram message when strategy health changes. Messages only: it never trades.")
        if not tg_token:
            st.markdown("1. In Telegram, open **@BotFather**, send `/newbot`, pick any name.\n"
                        "2. Copy the token it gives you and paste it here.\n"
                        "3. Open your new bot in Telegram and press **Start** (send it 'hi').")
        with (st.form("tgform", clear_on_submit=True) if not REMOTE else st.container()):
          if not REMOTE:
            in_tok = st.text_input("Bot token", type="password", placeholder="saved" if tg_token else "123456:ABC…")
            if st.form_submit_button("Save & connect"):
                tok = (in_tok or "").strip() or tg_token
                try:
                    cid = alerts.find_chat_id(tok)
                    if not cid:
                        st.error("Token saved check failed: open your bot in Telegram, press Start / send 'hi', then try again.")
                    else:
                        alerts.save(TG_PATH, tok, cid)
                        tg_token, tg_chat = tok, cid
                        alerts.send(tok, cid, "✅ DriftGuard is connected. You'll get strategy health alerts here.")
                        st.success("Connected: check your Telegram.")
                except Exception as _e:  # noqa: BLE001
                    st.error(f"Could not reach Telegram: {type(_e).__name__}. Check the token and internet.")
        tg_on = st.toggle("Send alerts on health changes", value=bool(tg_token and tg_chat), key="dg_tg_on",
                          disabled=not (tg_token and tg_chat))
        if tg_token and tg_chat and st.button("Send test alert", key="dg_tg_test"):
            try:
                alerts.send(tg_token, tg_chat, "🔔 DriftGuard test alert. If you see this, phone alerts work.")
                st.success("Sent.")
            except Exception as _e:  # noqa: BLE001
                st.error(str(_e)[:200])
    beginner = st.toggle("🎓 Beginner mode (explain everything)", value=True, key="dg_beginner",
                         help="Adds a plain-English note next to the important numbers.")
    effects_on = st.toggle("✨ Effects on/off", value=False, key="dg_effects",
                           help="Decorative WebGL effects. Also off automatically if your system asks for reduced motion.")
    st.markdown("**🛟 Backup (only if the internet fails)**")
    flow_demo = st.toggle("🛟 Backup: Flow demo (8 steps, offline)", value=False, key="dg_flow_demo",
                          help="BACKUP only. The main path is the live journey on real Delta data. This replays the 8 steps on cached data with a SIMULATED drift scenario. No network.")
    demo_on = st.toggle("🛟 Backup: guided story (offline)", value=False,
                        help="Walks through DriftGuard in 8 steps with one sentence to read aloud per step.")
    st.divider()
    EXTRAS = st.toggle("🧰 Show extra tools", value=False, key="dg_extras",
                       help="Demo account, Regime Matcher, Loss Explainer, Start here, Learn & practise, Automated checks.")
    big_font = st.toggle("🔠 Large fonts (projector)", value=False, key="dg_big")
    use_sim = st.toggle("Show SIMULATED example when the Demo account is unavailable or has no fills yet", value=False, key="dg_use_sim")
    st.divider()
    st.markdown("**Drift detector**")
    recent_n = st.number_input("Recent window (closed trades)", 3, 100, 10)
    baseline_n = st.number_input("Baseline window (earlier trades)", 3, 200, 20)
    drop = st.slider("WATCH when win rate falls by (relative)", 0.05, 0.50, 0.20, 0.05)
    max_delay = st.number_input("Max minutes from signal to fill", 1, 1440, 120)
    if st.button("🔄 Refresh data"):
        st.cache_data.clear()
        st.rerun()

offline_mode = offline()
fx_cfg = effects.load_config()


# ---------------------------------------------------------------- data
@st.cache_data(ttl=60, show_spinner="Fetching BTCUSD candles…")
def get_market():
    return market.fetch_candles(CANDLE_CACHE, SYMBOL, "5m", 24)


@st.cache_data(ttl=900, show_spinner="Fetching 80 days of hourly candles…")
def get_hourly80():
    return market.fetch_candles(os.path.join(DATA, "cache_candles_1h_80d.json"), SYMBOL, "1h", 24 * 80)


@st.cache_data(ttl=900, show_spinner="Reading crypto headlines…")
def get_news():
    return news.fetch(os.path.join(DATA, "cache_news.json"))


def paper_trades():
    return paper.ema_cross_trades(get_hourly80().df)


def tip(key):
    if beginner:
        st.caption("💡 " + coach.EXPLAIN[key])


@st.cache_data(ttl=600, show_spinner="Fetching 30 days of hourly candles…")
def get_hourly():
    return market.fetch_candles(HOURLY_CACHE, SYMBOL, "1h", 24 * 30)


@st.cache_data(ttl=300)
def get_contract_value():
    return market.contract_value(PRODUCT_CACHE, SYMBOL, DeltaClient(BASE))


@st.cache_data(ttl=30, show_spinner="Reading Delta Demo account…")
def get_account(key_present):
    c = DeltaClient(BASE, API_KEY, API_SECRET)
    out = {"positions": None, "fills": None, "wallet": None, "errors": []}
    if not API_KEY:
        out["errors"].append("no API key")
        return out
    try:
        out["positions"] = c.positions()
    except DeltaError as e:
        out["errors"].append(f"positions: {e}")
        if e.kind in ("timeout", "network"):      # Delta unreachable: don't wait on more calls
            return out
    try:
        out["fills"] = c.fills(max_pages=2)
    except DeltaError as e:
        out["errors"].append(f"fills: {e}")
    if out["fills"] is not None:
        try:
            out["wallet"] = c.wallet_transactions()
        except DeltaError:
            out["wallet"] = None          # funding shown as "not available"
    return out


md = get_market()
cv, cv_note = get_contract_value()
acct = get_account(bool(API_KEY))
real_fills_ok = acct["fills"] is not None
if real_fills_ok and (acct["fills"] or not use_sim):
    fills_origin, fills_raw = "real", acct["fills"]
elif use_sim:
    fills_origin, fills_raw = "simulated", sample_data.simulated_fills()
else:
    fills_origin, fills_raw = "unavailable", []
if acct["positions"] is not None and (fills_origin == "real" or acct["positions"]):
    pos_origin, pos_raw = "real", acct["positions"]
elif use_sim:
    pos_origin, pos_raw = "simulated", sample_data.simulated_positions(float(md.df["close"].iloc[-1]))
else:
    pos_origin, pos_raw = "unavailable", []
fills = fillcheck.fills_frame(fills_raw)
db = store.connect(os.path.join(DATA, "signals.db" if fills_origin == "real" else "signals_simulated.db"))


def all_signals():
    s = store.signals(db)
    if fills_origin == "simulated":
        s = pd.concat([s, sample_data.simulated_signals(fills_raw)], ignore_index=True)
    return s


def closed_trade_frame():
    if cv is None or fills.empty:
        return None
    s = all_signals()
    omap = dict(zip(s.dropna(subset=["order_id"])["order_id"], s.dropna(subset=["order_id"])["strategy"]))
    return trades.closed_trades(fills, cv, omap, SYMBOL)


def allocation_status(row):
    """Presentation label only: allocation and drift decisions are unchanged."""
    if str(row["note"]).startswith("restore:") or (row["state"] == "OK" and row["alloc_next"] < 1):
        return "RECOVERY", "cached"
    state = effects.health_state(float(row["alloc_next"]), row["state"])
    return state, {"HEALTHY": "ok", "WATCH": "sim", "CRITICAL": "bad"}[state]


def status_chip(text, tone):
    return f'<span class="dg-badge {tone}">{html.escape(str(text))}</span>'


def market_is_stale(m):
    return m.origin == "cached" or (m.origin in ("testnet", "public") and
                                    pd.Timestamp.now(tz="UTC") - m.end > pd.Timedelta(minutes=15))


market_source, market_tone = {"testnet": ("REAL · Delta Demo market data", "real"),
                              "public": ("REAL · Delta public market data", "real"),
                              "cached": ("STALE · cached market data", "cached"),
                              "synthetic": ("SIMULATED market data", "sim")}[md.origin]
if market_is_stale(md) and md.origin != "cached":
    market_source, market_tone = "STALE · " + market_source, "cached"
_hct = closed_trade_frame()
_hsteps = (allocation.run(_hct["net_pnl"].tolist(), allocation.AllocParams(baseline_n=int(baseline_n),
           recent_n=int(recent_n), drop=float(drop)))[0] if _hct is not None and len(_hct) else pd.DataFrame())
strategy_status, strategy_tone = allocation_status(_hsteps.iloc[-1]) if len(_hsteps) else ("INSUFFICIENT HISTORY", "ins")
fill_text = {"real": "REAL · Demo fills", "simulated": "SIMULATED fills", "unavailable": "Demo fills UNAVAILABLE"}[fills_origin]
fill_tone = {"real": "real", "simulated": "sim", "unavailable": "ins"}[fills_origin]
st.markdown(
    '<header class="dg-header"><div class="dg-header-copy">'
    '<h1>Drift<span>Guard</span></h1>'
    '<p class="dg-market">BTCUSD perpetual · Delta Demo · strategy-risk workspace</p>'
    '<div class="dg-status-row">'
    + status_chip("STRATEGY · " + strategy_status, strategy_tone)
    + status_chip(fill_text, fill_tone)
    + status_chip(market_source, market_tone)
    + '</div></div><div class="dg-market-summary">'
    '<p>Last sampled close · USD</p>'
    f'<strong>${float(md.df["close"].iloc[-1]):,.2f}</strong>'
    f'<p>{html.escape(ist(md.end))}</p>'
    '</div></header>', unsafe_allow_html=True)


def origin_badge(origin):
    badge({"real": "REAL · Delta Demo account", "simulated": "SIMULATED EXAMPLE DATA",
           "unavailable": "UNAVAILABLE"}[origin], {"real": "real", "simulated": "sim", "unavailable": "bad"}[origin])


def sim_offer(key):
    """No account fills here (e.g. the public link has no key): offer the labelled SIMULATED example."""
    if fills_origin == "unavailable":
        st.info("No Delta Demo fills on this link (the account key stays on the team laptop). "
                "Load the labelled SIMULATED example to see this screen work, or use the allocation replays.")
        st.button("▶ Show the SIMULATED example", key=key, type="primary",
                  on_click=lambda: st.session_state.update(dg_use_sim=True))


if big_font:
    st.markdown("<style>html,body,[class*='st-']{font-size:1.12rem}</style>", unsafe_allow_html=True)
st.markdown("<div style='border:1px solid #f59e0b55;color:#fbbf24;border-radius:8px;padding:4px 12px;font-size:.85rem'>"
            "⚠ DriftGuard never sends an order by itself: Send reaches the Delta Demo testnet only, on your click. Not financial advice.</div>", unsafe_allow_html=True)
if flow_demo:
    os.environ["DG_OFFLINE"] = "1"
    import flow_ui
    flow_ui.render(demo=True)
    st.stop()
elif not _ORIG_OFFLINE:
    os.environ.pop("DG_OFFLINE", None)

if demo_on:
    demo_view.render(badge, md, {"testnet": "real", "public": "real", "cached": "cached", "synthetic": "sim"}[md.origin],
                     cv, get_hourly(), regime.hmm_latest(ROOT), (int(recent_n), int(baseline_n), float(drop)), EXAMPLE_PATH)
    st.stop()

MAIN_TABS = ["📈 Market", "🩺 Strategy Health", "🎯 Signals & Fill Check", "⚖️ Paper Allocation",
             "🟢 Live journey (8 steps)", "💰 Value for Delta"]
EXTRA_TABS = ["💼 Demo account", "🧭 Regime Matcher", "🔍 Loss Explainer", "⭐ Start here", "🎓 Learn & practise",
              "🧪 Automated checks"]
with st.container(key="dg_workspace"):
    _tabs = st.tabs(MAIN_TABS + (EXTRA_TABS if EXTRAS else []))
tab_m, tab_h, tab_s, tab_p, tab_f, tab_v = _tabs[:6]
tab_a, tab_r, tab_x, tab_o, tab_l, tab_j = _tabs[6:] if EXTRAS else [None] * 6

with tab_f:
    import flow_ui
    flow_ui.render(demo=False)

with tab_v:
    import value_ui
    value_ui.render()

if EXTRAS:
    with tab_j:
        import judge_tests
        judge_tests.render()

# ---------------------------------------------------------------- market
with tab_m:
    st.subheader("Market")
    st.caption("BTCUSD perpetual · 5-minute close · prices from Delta's API")
    badge(md.label, {"testnet": "real", "public": "real", "cached": "cached", "synthetic": "sim"}[md.origin])
    fig = go.Figure(go.Scatter(x=md.df["time"], y=md.df["close"], mode="lines", line=dict(color="#ff812f", width=2.25),
                               name="close", hovertemplate="%{x|%d %b %H:%M} UTC<br>$%{y:,.2f}<extra></extra>"))
    fig.update_layout(template="plotly_dark", height=380, margin=dict(l=12, r=12, t=42, b=20),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      xaxis=dict(gridcolor="#343d4a"), yaxis=dict(gridcolor="#343d4a", ticksuffix=" USD"),
                      title=f"{SYMBOL} perpetual · 5-minute close" + (" · SYNTHETIC" if md.origin == "synthetic" else ""))
    st.plotly_chart(fig, width="stretch")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Last close", f"{md.df['close'].iloc[-1]:,.1f}")
    c2.metric("24h change", f"{(md.df['close'].iloc[-1] / md.df['close'].iloc[0] - 1) * 100:+.2f}%")
    c3.metric("Candles", len(md.df))
    c4.metric("Contract size", f"{cv} BTC" if cv else "unverified")
    st.caption(f"Source: `{md.source}` · range {md.start:%Y-%m-%d %H:%M} → {md.end:%Y-%m-%d %H:%M} UTC "
               f"({ist(md.start)} → {ist(md.end)}) · fetched {md.fetched_utc} · contract size: {cv_note}")
    if md.errors:
        with st.expander("Data source notes"):
            for e in md.errors:
                st.write("•", e)

# ---------------------------------------------------------------- account
if EXTRAS:
    with tab_a:
        origin_badge(pos_origin)
        if acct["errors"]:
            st.warning("Delta Demo account could not be read: " + " · ".join(acct["errors"])
                       + ("  — showing SIMULATED example data instead." if use_sim else ""))
        st.subheader("Open positions")
        pos = pd.DataFrame(pos_raw)
        if pos.empty:
            st.info("No open positions." if pos_origin == "real" else "No position data.")
        else:
            keep = [c for c in ["product_symbol", "size", "entry_price", "mark_price", "unrealized_pnl", "realized_pnl", "margin",
                                "liquidation_price"] if c in pos]
            pos = pos[keep].copy()
            for c in keep[1:]:
                pos[c] = pd.to_numeric(pos[c], errors="coerce")
            if "unrealized_pnl" in pos:
                st.metric("Total unrealised P&L (USD)", f"{pos['unrealized_pnl'].sum():+,.4f}")
                tip("unrealised")
            st.dataframe(pos, width="stretch", hide_index=True)
        st.subheader("Recent fills")
        origin_badge(fills_origin)
        if fills.empty:
            st.info("No fills yet." if fills_origin == "real" else "No fill data.")
        else:
            show = fills.sort_values("created_at", ascending=False).head(100).copy()
            show["time (IST)"] = show["created_at"].map(ist)
            st.dataframe(show[["time (IST)", "order_id", "product_symbol", "side", "size", "price", "commission", "role", "id"]],
                         width="stretch", hide_index=True)

# ---------------------------------------------------------------- signals & fill check
with tab_s:
    st.subheader("Signals & Fill Check")
    origin_badge(fills_origin)
    sim_offer("dg_sim_s")
    if fills_origin == "simulated":
        st.caption("Signals entered here are stored in data/signals_simulated.db, separate from your real signal log. "
                   "The last 8 simulated round trips also carry SIMULATED signals (entry and exit).")
    left, right = st.columns(2)
    with left:
        st.subheader("1 · Record the signal BEFORE placing the order")
        st.caption("Record one for the opening order and one for the closing order, so the Loss Explainer can split both slippages.")
        with st.form("sig", clear_on_submit=False):
            sym = st.selectbox("Symbol", [SYMBOL])
            side = st.radio("Side", ["Buy", "Sell"], horizontal=True)
            price = st.number_input("Intended price (USD)", min_value=0.0, value=float(round(md.df["close"].iloc[-1], 1)),
                                    step=0.5, format="%.1f")
            strat = st.text_input("Strategy", value="manual-demo")
            leg = st.radio("Leg", ["Open", "Close"], horizontal=True)
            note = st.text_input("Note (optional)")
            if st.form_submit_button("Record signal"):
                try:
                    sid = store.add_signal(db, sym, side, price, strat, f"{leg}. {note}".strip(". "))
                    st.success(f"Signal #{sid} recorded at {pd.Timestamp.now(tz='UTC'):%H:%M:%S} UTC. "
                               "Now place the order manually in Delta Demo.")
                except ValueError as e:
                    st.error(str(e))
    sigs = all_signals()
    with right:
        st.subheader("2 · Link the executed Delta order")
        dbs = store.signals(db)
        unlinked = dbs[dbs["order_id"].isna()]
        linked_ids = set(sigs["order_id"].dropna())
        orders = fills.groupby("order_id")["created_at"].min().sort_values(ascending=False) if len(fills) else pd.Series(dtype=object)
        opts = [o for o in orders.index if o not in linked_ids]
        if unlinked.empty:
            st.info("No unlinked signals.")
        elif not opts:
            st.info("No unlinked Delta orders found in recent fills yet. Refresh after the order fills.")
        else:
            s_pick = st.selectbox("Signal", unlinked["id"],
                                  format_func=lambda i: (lambda r: f"#{i} · {r.side.upper()} {r.symbol} @ {r.intended_price:,.1f} · "
                                                         f"{r.strategy} · {ist(r.created_utc)}")(unlinked.set_index("id").loc[i]))
            o_pick = st.selectbox("Delta order ID", opts, format_func=lambda o: f"{o} · first fill {ist(orders[o])}")
            if st.button("Check & link"):
                try:
                    store.link_order(db, int(s_pick), o_pick, fills, max_delay)
                    st.success(f"Linked signal #{s_pick} to order {o_pick}.")
                    st.rerun()
                except ValueError as e:
                    st.error(f"Not linked: {e}")
    st.subheader("3 · Fill Check")
    replay = st.toggle("Offline replay: show the saved sanitized example", value=False)
    if replay:
        badge("CACHED EXAMPLE · sanitized, offline", "cached")
        try:
            with open(EXAMPLE_PATH, encoding="utf-8") as fh:
                ex = json.load(fh)
            rc = fillcheck.replay_example(ex)
            st.write(f"**{ex['side'].upper()} {ex['symbol']}** · signal {ex['signal_price']:,.1f} at {ex['signal_utc'][:19]} UTC · "
                     f"contract size {ex['contract_value_btc']} BTC")
            st.dataframe(pd.DataFrame(ex["fills"]), hide_index=True, width="stretch")
            st.markdown(f"Quantity-weighted fill = Σ(price × contracts) / Σ contracts = **{rc['avg_fill_price']:,.2f}** · "
                        f"filled **{rc['btc']:.4f} BTC**")
            st.markdown("**Slippage Cost (before fees):** " + fillcheck.formula(ex["side"], ex["signal_price"], rc["avg_fill_price"], rc["btc"]))
            st.caption(f"Saved value {ex['slippage_cost_usd']:+.4f} USD · recomputed {rc['slippage_cost_usd']:+.4f} USD. Negative = saving.")
        except (OSError, ValueError, KeyError):
            st.info("No saved example yet. Select a matched order below and click 'Save sanitized example'.")
    elif cv is None:
        st.error(f"Slippage not computed: {cv_note}")
    elif fills.empty:
        st.info("No fills to check yet.")
    else:
        fc = fillcheck.fill_check(fills, sigs, cv)
        m = fc[fc["status"] == "matched"]
        a, b, c = st.columns(3)
        a.metric("Slippage Cost (before fees)", f"{m['slippage_cost'].sum():+,.4f} USD" if len(m) else "—",
                 help="Buy: (fill − signal) × BTC · Sell: (signal − fill) × BTC. Negative = saving.")
        b.metric("Matched orders", len(m))
        c.metric("Orders with no signal", int((fc["status"] == fillcheck.NO_SIGNAL).sum()))
        tip("slippage")
        view = fc.copy()
        view["first fill"] = view["first_fill_utc"].map(ist)
        view["Slippage Cost (USD)"] = view["slippage_cost"].map(lambda v: fillcheck.NO_SIGNAL if pd.isna(v) else f"{v:+.4f}")
        st.dataframe(view[["first fill", "order_id", "side", "fills", "contracts", "btc", "avg_fill_price", "signal_price",
                           "Slippage Cost (USD)", "fees", "strategy", "status"]],
                     width="stretch", hide_index=True,
                     column_config={"avg_fill_price": st.column_config.NumberColumn("avg fill (qty-weighted)", format="%.2f"),
                                    "btc": st.column_config.NumberColumn("BTC", format="%.4f")})
        if len(m):
            pick = st.selectbox("Show the calculation for", m["order_id"],
                                format_func=lambda o: (lambda r: f"order {o} · {r.side} {r.btc:.4f} BTC")(m.set_index("order_id").loc[o]))
            r = m.set_index("order_id").loc[pick]
            st.markdown(f"Intended **{r.signal_price:,.1f}** · weighted fill **{r.avg_fill_price:,.2f}** over {int(r.fills)} fill(s) · "
                        f"**{r.btc:.4f} BTC** ({r.contracts:g} contracts × {cv})")
            st.markdown("**Slippage Cost (before fees):** " + fillcheck.formula(r.side, r.signal_price, r.avg_fill_price, r.btc))
            if st.button("Save sanitized example"):
                ex = fillcheck.sanitized_example(r.rename({"order_id": "_"}), fills[fills["order_id"] == pick], cv)
                ex["data_origin"] = fills_origin
                os.makedirs(os.path.dirname(EXAMPLE_PATH), exist_ok=True)
                with open(EXAMPLE_PATH, "w", encoding="utf-8") as fh:
                    json.dump(ex, fh, indent=2)
                st.success("Saved to data/examples/fill_check_example.json (no order ids, keys or account data).")
        st.caption(f"Partial fills de-duplicated by fill id and averaged by quantity. Contracts → BTC using {cv} BTC/contract "
                   f"({cv_note}). Fees shown separately, not included in slippage.")
    with st.expander("Signal log"):
        st.dataframe(sigs, width="stretch", hide_index=True)


# ---------------------------------------------------------------- shared: closed trades
ct = closed_trade_frame()
strategies = sorted(ct["strategy"].dropna().unique()) if ct is not None else []
scope_label = lambda name: ("account-level" if name is None else f"strategy '{name}'") + (
    " · SIMULATED example" if fills_origin == "simulated" else "")

# ---------------------------------------------------------------- strategy health card (replay + effects)
REPLAY_STREAMS = {"Replay: sustained deterioration (SIMULATED)": "deterioration",
                  "Replay: short losing streak (SIMULATED)": "short_streak",
                  "Paper strategy on real Delta prices (PAPER)": "paper",
                  "Your closed trades (account-level)": "account"}


def _replay_steps(kind):
    p = allocation.AllocParams(baseline_n=int(baseline_n), recent_n=int(recent_n), drop=float(drop))
    if kind == "account":
        if ct is None or ct.empty:
            return None, f"{fills_origin.upper()} · account-level", "Insufficient history: no closed trades."
        stp, ch = allocation.run(ct["net_pnl"].tolist(), p)
        lab = "SIMULATED example account · account-level" if fills_origin == "simulated" else "REAL · Delta Demo account · account-level"
        return (stp if not stp.empty else None), lab, (ch[0]["reason"] if stp.empty else "")
    if kind == "paper":
        ptr, _ = paper_trades()
        stp, ch = allocation.run(ptr["net_pnl"].tolist() if len(ptr) else [], p)
        src = get_hourly80().origin
        lab = ("REAL Delta prices · PAPER trades" if src in ("testnet", "public") else
               "Saved real Delta prices · PAPER trades" if src == "cached" else "SIMULATED prices · PAPER trades")
        return (stp if not stp.empty else None), lab, (ch[0]["reason"] if stp.empty else "")
    stp, _ = allocation.run(allocation.scenario(kind), p)
    return stp, "SIMULATED replay", ""


def _toggle_play():
    n = st.session_state.get("dg_replay_n", 1)
    playing = not st.session_state.get("dg_playing", False)
    st.session_state["dg_playing"] = playing
    if playing and st.session_state.get("dg_replay_pt", 1) >= n:
        st.session_state["dg_replay_pt"] = 1


def health_card():
    stream = st.radio("Replay", list(REPLAY_STREAMS), horizontal=True, key="dg_replay_stream")
    steps, label, why = _replay_steps(REPLAY_STREAMS[stream])
    if steps is None:
        st.info(why)
        return
    n = len(steps)
    st.session_state["dg_replay_n"] = n
    first = int(baseline_n) + int(recent_n)
    if st.session_state.get("dg_replay_for") != stream:
        st.session_state["dg_replay_for"] = stream
        st.session_state["dg_replay_pt"] = min(first, n)
    playing = st.session_state.get("dg_playing", False)
    if playing:
        nxt = st.session_state.get("dg_replay_pt", first) + 1
        if nxt > n:
            st.session_state["dg_playing"] = False
            playing = False
            st.rerun(scope="app")
        st.session_state["dg_replay_pt"] = nxt
    pt = replay_pt = st.session_state.get("dg_replay_pt", first)
    info = effects.replay_point(steps, replay_pt)
    _sig = (stream, replay_pt, info["state"])
    if (info["state_changed"] or info["allocation_change"]) and tg_on and st.session_state.get("dg_tg_last") != _sig:
        st.session_state["dg_tg_last"] = _sig
        try:
            alerts.send(tg_token, tg_chat, alerts.health_message(info, replay_pt, label))
            st.toast("📱 Telegram alert sent")
        except Exception as _e:  # noqa: BLE001 - alerts must never break the dashboard
            st.toast(f"Telegram alert failed: {type(_e).__name__}")
    with st.container(key="dg_health_card"):
        effects.fx("bg", key="dgfx_bg", effects_on=effects_on, offline=offline_mode, cfg=fx_cfg, height=10,
                   state=info["state"], color=info["color"], level=info["level"], allocation=info["allocation"],
                   ripple_id=effects.last_event_id(steps, replay_pt))
        left, right = st.columns([3, 1.15], gap="medium")
        with left:
            badge(label, "sim" if "SIMULATED" in label else "real")
            st.markdown(f"#### Strategy health at closed trade #{pt} of {n}")
            a, b, c = st.columns(3)
            a.metric("Health", info["state"].title())
            b.metric("Next trade", f"{info['allocation']:.0%}")
            wr = info["recent_win_rate"]
            c.metric(f"Win rate ({int(recent_n)})", "—" if pd.isna(wr) else f"{wr:.0%}")
            ev = []
            if info["alert"]:
                ev.append("⚠ drift alert starts here")
            if info["allocation_change"]:
                ev.append("allocation changes after this trade")
            st.markdown(("**" + " · ".join(ev) + ".** ") * bool(ev) + (info["note"] or "No change at this trade."))
            tip("watch" if info["state"] != "HEALTHY" else "allocation")
            s = steps[steps["trade"] <= pt]
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=s["trade"], y=s["paper_full"].cumsum(), name="100% paper copy",
                                     line=dict(color="#8a96b0")))
            fig.add_trace(go.Scatter(x=s["trade"], y=s["paper_throttled"].cumsum(), name="DriftGuard-sized copy",
                                     line=dict(color="#ff812f", width=2.5)))
            fig.add_trace(go.Scatter(x=s["trade"], y=s["alloc_applied"], name="allocation", yaxis="y2",
                                     line=dict(color=info["color"], shape="hv", dash="dot")))
            fig.update_layout(template="plotly_dark", height=300, margin=dict(l=10, r=10, t=10, b=10),
                              paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(20,23,29,.85)",
                              xaxis=dict(title="closed trade #", range=[0.5, n + 0.5]), yaxis_title="cumulative P&L (USD)",
                              yaxis2=dict(overlaying="y", side="right", range=[0, 1.05], tickformat=".0%"),
                              legend=dict(orientation="h", y=-0.3))
            st.plotly_chart(fig, width="stretch", key="dg_health_chart")
            st.slider("Replay point (closed trade #)", 1, n, key="dg_replay_pt", disabled=playing)
            b1, b3 = st.columns(2)
            b1.button("⏮ Start", key="dg_rp_start", disabled=playing, width="stretch",
                      on_click=lambda: st.session_state.update(dg_replay_pt=1))
            b3.button("Next ⏭", key="dg_rp_next", disabled=playing or pt >= n, width="stretch",
                      on_click=lambda: st.session_state.update(dg_replay_pt=min(n, pt + 1)))
        with right:
            st.markdown(f"<div class='dg-state' style='border-color:{info['color']}'>"
                        f"<span style='color:{info['color']}'>●</span> <b>{info['state'].title()}</b><br>"
                        f"Next trade: <b>{info['allocation']:.0%}</b></div>", unsafe_allow_html=True)
            effects.fx("spiral", key="dgfx_spiral", effects_on=effects_on, offline=offline_mode, cfg=fx_cfg, height=230,
                       state=info["state"], color=info["color"], level=info["level"], allocation=info["allocation"])
            st.caption("Teal = Healthy (100%) · amber = Watch (reduced or alert) · red = Critical (40% or less).")


with tab_h:
    st.subheader("Strategy Health")
    play_now = st.session_state.get("dg_playing", False)
    st.button("⏸ Pause replay" if play_now else "▶ Play replay", key="dg_rp_play", type="primary",
              on_click=_toggle_play, help="Steps through the replay one closed trade at a time.")
    st.fragment(run_every=0.9 if play_now else None)(health_card)()
    st.divider()
    st.markdown("##### Drift check on your closed trades")
    origin_badge(fills_origin)
    sim_offer("dg_sim_h")
    if ct is None:
        st.info("Insufficient history: no fills available." if cv else f"Cannot rebuild trades: {cv_note}")
    else:
        scope = st.selectbox("Scope", ["Account-level (all closed trades)"] + [f"Strategy: {s}" for s in strategies])
        name = scope.split(": ", 1)[1] if scope.startswith("Strategy") else None
        sel = ct[ct["strategy"] == name] if name else ct
        if not name and ct["strategy"].isna().any():
            st.caption(f"Account-level result: {int(ct['strategy'].isna().sum())} of {len(ct)} closed trades could not be "
                       "assigned reliably to a strategy (orders not linked to signals).")
        res = drift.evaluate(sel["net_pnl"], int(recent_n), int(baseline_n), float(drop))
        badge({"OK": "OK", "WATCH": "WATCH", "INSUFFICIENT": "Insufficient history"}[res.status],
              {"OK": "ok", "WATCH": "watch", "INSUFFICIENT": "ins"}[res.status])
        st.write(res.message)
        st.markdown(f"**Scope:** {scope_label(name)} · {len(sel)} closed trades")
        if res.status != "INSUFFICIENT":
            n_all = len(sel)
            bw = int(round(res.baseline_win_rate * baseline_n))
            rw = int(round(res.recent_win_rate * recent_n))
            st.markdown(
                f"- **Baseline:** trades #{n_all - recent_n - baseline_n + 1}–#{n_all - recent_n} · {bw} wins of {baseline_n} = "
                f"**{res.baseline_win_rate:.0%}**\n"
                f"- **Recent:** trades #{n_all - recent_n + 1}–#{n_all} · {rw} wins of {recent_n} = **{res.recent_win_rate:.0%}**\n"
                f"- **Threshold:** {res.baseline_win_rate:.0%} × (1 − {drop:.0%}) = **{res.threshold:.0%}**\n"
                f"- **Test:** {res.recent_win_rate:.0%} {'≤' if res.status == 'WATCH' else '>'} {res.threshold:.0%} → **{res.status}**")
        else:
            st.markdown(f"Need {recent_n + baseline_n} closed trades in this scope ({baseline_n} baseline + {recent_n} recent); "
                        f"have {len(sel)}. Strategy-level results appear once enough trades are linked to that strategy.")
        a, b, c, d = st.columns(4)
        pct = lambda v: "—" if v is None else f"{v:.0%}"
        pr = lambda v: "—" if v is None else f"{v:.2f}"
        a.metric("Baseline win rate", pct(res.baseline_win_rate))
        b.metric("Recent win rate", pct(res.recent_win_rate),
                 None if res.recent_win_rate is None else f"{(res.recent_win_rate - res.baseline_win_rate) * 100:+.0f} pts")
        c.metric("Baseline payoff ratio", pr(res.baseline_payoff))
        d.metric("Recent payoff ratio", pr(res.recent_payoff))
        if len(sel):
            rm = drift.rolling_metrics(sel["net_pnl"], int(recent_n))
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=rm["trade"], y=rm["rolling_win_rate"], name=f"rolling win rate ({recent_n})",
                                     line=dict(color="#ff812f")))
            if res.threshold is not None:
                fig.add_hline(y=res.threshold, line=dict(color="#ef4444", dash="dash"), annotation_text="WATCH threshold")
            fig.update_layout(template="plotly_dark", height=300, margin=dict(l=10, r=10, t=30, b=10),
                              paper_bgcolor="#1d222b", plot_bgcolor="#1d222b", yaxis_tickformat=".0%",
                              xaxis_title="closed trade #")
            st.plotly_chart(fig, width="stretch")
            view = sel.copy()
            view["closed"] = view["close_utc"].map(ist)
            st.dataframe(view[["closed", "size_btc", "gross_pnl", "fees", "net_pnl", "strategy", "orders"]].iloc[::-1],
                         width="stretch", hide_index=True)
        st.caption("Net P&L = realised P&L (average-cost method on BTCUSD fills) − commissions.")

# ---------------------------------------------------------------- regime matcher
if EXTRAS:
    with tab_r:
        st.subheader("Market regime now")
        mh = get_hourly()
        badge(mh.label, {"testnet": "real", "public": "real", "cached": "cached", "synthetic": "sim"}[mh.origin])
        lab = regime.label(mh.df)
        cur = lab.dropna(subset=["regime"]).tail(1)
        if cur.empty:
            st.info("Insufficient history: needs at least 8 days of hourly candles.")
        else:
            cr = cur.iloc[0]
            a, b, c, d = st.columns(4)
            a.metric("Volatility regime (rolling)", cr["regime"])
            b.metric("Trend (24h)", cr["trend"] or "—")
            c.metric("24h vol vs 30-day median", f"{cr['vol_ratio']:.2f}×")
            d.metric("24h volatility (ann.)", f"{cr['vol24']:.0%}")
            tip("regime")
            _nit, _nori, _ = get_news()
            _rel = news.relevant(_nit, since=pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=36), limit=4)
            if _rel:
                st.markdown("**Headlines in the last 36 hours (possible context, not proof of cause):**  \n" +
                            "  \n".join(f"• [{h['title']}]({h['link']}) · {h['source']}" for h in _rel))
            st.caption(f"As of {ist(cr['time'])}. Rule: STRESS ≥ 1.5× the 30-day median of 24h volatility, ELEVATED ≥ 1.15×, "
                       "else CALM; trend UP/DOWN when the 24h move exceeds 1.5× the 24h volatility. Named CALM / ELEVATED / STRESS "
                       "to match the DriftGuard HMMs, whose middle state is medium volatility.")
        hm = regime.hmm_latest(ROOT)
        if hm:
            cols = st.columns(len(hm))
            for col, (nm, v) in zip(cols, hm.items()):
                col.metric(f"DriftGuard {nm}", v["regime"], help=str(v["probs"]))
                col.caption(f"as of {v['as_of']} (daily, causal forward filter; precomputed offline)")
        fig = go.Figure(go.Scatter(x=lab["time"], y=lab["close"], mode="lines", line=dict(color="#8a96b0", width=1), name="close"))
        for st_, colr in (("ELEVATED", "#f5a524"), ("STRESS", "#ef4444")):
            z = lab[lab["regime"] == st_]
            fig.add_trace(go.Scatter(x=z["time"], y=z["close"], mode="markers", marker=dict(color=colr, size=4), name=st_))
        fig.update_layout(template="plotly_dark", height=300, margin=dict(l=10, r=10, t=30, b=10), paper_bgcolor="#1d222b",
                          plot_bgcolor="#1d222b", title="BTCUSD hourly, coloured by regime (30 days)")
        st.plotly_chart(fig, width="stretch")
        st.subheader("This strategy in comparable conditions")
        origin_badge(fills_origin)
        if ct is None or ct.empty:
            st.info("Insufficient history: no closed trades.")
        else:
            rs = st.selectbox("Strategy", ["Account-level (all closed trades)"] + [f"Strategy: {s}" for s in strategies], key="rs")
            nm = rs.split(": ", 1)[1] if rs.startswith("Strategy") else None
            t_sel = ct[ct["strategy"] == nm] if nm else ct
            tbl, unknown = regime.results_by_regime(t_sel, regime.regime_at(lab, t_sel["open_utc"]))
            if not cur.empty:
                row = tbl.set_index("regime").loc[cr["regime"]]
                if row["verdict"] == "Insufficient history":
                    st.markdown(f"Market is **{cr['regime']}**. Insufficient history: only {int(row['trades'])} closed trades "
                                f"({scope_label(nm)}) opened in {cr['regime']} (need 5).")
                else:
                    st.markdown(f"Market is **{cr['regime']}**. In comparable periods this {scope_label(nm)} **{row['verdict']}**: "
                                f"{row['avg_net_pnl']:+,.2f} USD per trade over {int(row['trades'])} trades, "
                                f"win rate {row['win_rate']:.0%}.")
            st.dataframe(tbl, hide_index=True, width="stretch")
            if unknown:
                st.caption(f"{unknown} trade(s) opened before the regime history starts, so they are not counted.")

# ---------------------------------------------------------------- loss explainer
if EXTRAS:
    with tab_x:
        origin_badge(fills_origin)
        st.caption("For a closed BTCUSD round trip with one entry order and one exit order. Components add up to net P&L.")
        tip("loss_parts")
        if ct is None or ct.empty:
            st.info("No closed trades yet.")
        else:
            s_all = all_signals()
            linked_orders = set(s_all["order_id"].dropna())
            cand = ct[ct["orders"].map(lambda o: any(x in linked_orders for x in o.split(",")))]
            if cand.empty:
                st.info("No closed trade has a linked signal yet. Record a signal, place and close the trade, then link both orders.")
            else:
                i = st.selectbox("Trade", cand.index[::-1],
                                 format_func=lambda k: f"closed {ist(cand.loc[k, 'close_utc'])} · net {cand.loc[k, 'net_pnl']:+.2f} USD")
                tr = cand.loc[i]
                fund = explain.funding_for(acct.get("wallet"), SYMBOL, tr["open_utc"], tr["close_utc"]) if fills_origin == "real" else None
                out, err = explain.explain(tr, fills, s_all, cv, fund)
                if err:
                    st.warning(err)
                else:
                    st.markdown(f"**{out['direction'].upper()} {out['qty_btc']:.4f} BTC** · entry fill {out['entry_fill']:,.2f} → "
                                f"exit fill {out['exit_fill']:,.2f}")
                    tb = out["table"].copy()
                    tb["usd"] = tb["usd"].map(lambda v: f"{v:+,.4f}")
                    st.dataframe(tb, hide_index=True, width="stretch")
                    a, b, c = st.columns(3)
                    a.metric("Sum of components", f"{out['sum']:+,.4f}")
                    b.metric("Net P&L", f"{out['net_pnl']:+,.4f}")
                    c.metric("Residual", f"{out['residual']:+,.6f}")
                    for fl in out["flags"]:
                        st.warning(fl)
                    st.caption("Vega and theta: not applicable to perpetuals. Kept for an options replay when option data is available.")

# ---------------------------------------------------------------- paper allocation
with tab_p:
    st.subheader("Paper Allocation")
    st.caption("Recommended size of the NEXT trade. The full-size paper copy keeps trading at 100% so recovery evidence keeps coming.")
    params = allocation.AllocParams(baseline_n=int(baseline_n), recent_n=int(recent_n), drop=float(drop))
    src = st.radio("Trade stream", ["Your closed trades (account-level)", "Replay: sustained deterioration (SIMULATED)",
                                    "Replay: short losing streak (SIMULATED)", "Side by side (SIMULATED)"], horizontal=False)

    def show_stream(x, label, origin, stream_key, chart_key):
        stp, ch = allocation.run(x, params)
        if stp.empty:
            st.info(ch[0]["reason"])
            return
        nxt = stp["alloc_next"].iloc[-1]
        badge(label, "sim" if origin != "real" else "real")
        a, b, c = st.columns(3)
        a.metric("Next-trade allocation", f"{nxt:.0%}")
        last = [c_ for c_ in ch if "trade" in c_]
        b.metric("Last change", f"trade #{last[-1]['trade']}: {last[-1]['from']:.0%} → {last[-1]['to']:.0%}" if last else "none")
        c.metric("Closed trades", len(stp))
        if last:
            st.markdown(f"**Why:** {last[-1]['reason']}")
            if last[-1]["to_restore"]:
                st.markdown(f"**To restore:** {last[-1]['to_restore']} (then one level at a time).")
        sm = allocation.summary(stp)
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=stp["trade"], y=stp["paper_full"].cumsum(), name="100% paper copy", line=dict(color="#8a96b0")))
        fig.add_trace(go.Scatter(x=stp["trade"], y=stp["paper_throttled"].cumsum(), name="throttled paper copy",
                                 line=dict(color="#ff812f", width=2.5)))
        fig.add_trace(go.Scatter(x=stp["trade"], y=stp["alloc_applied"], name="allocation", yaxis="y2",
                                 line=dict(color="#22c55e", shape="hv", dash="dot")))
        fig.update_layout(template="plotly_dark", height=340, margin=dict(l=10, r=10, t=30, b=10), paper_bgcolor="#1d222b",
                          plot_bgcolor="#1d222b", xaxis_title="closed trade #", yaxis_title="cumulative P&L (USD)",
                          yaxis2=dict(overlaying="y", side="right", range=[0, 1.05], tickformat=".0%", title="allocation"),
                          legend=dict(orientation="h"))
        st.plotly_chart(fig, width="stretch", key=chart_key)
        st.dataframe(pd.DataFrame([{"copy": "100% paper", "final P&L": round(sm["paper_full"]["final_pnl"], 2),
                                    "max drawdown": round(sm["paper_full"]["max_drawdown"], 2)},
                                   {"copy": "throttled paper", "final P&L": round(sm["paper_throttled"]["final_pnl"], 2),
                                    "max drawdown": round(sm["paper_throttled"]["max_drawdown"], 2)}]),
                     hide_index=True, width="stretch")
        if last:
            st.dataframe(pd.DataFrame([{"trade": c_["trade"], "from": f"{c_['from']:.0%}", "to": f"{c_['to']:.0%}",
                                        "reason": c_["reason"]} for c_ in last]), hide_index=True, width="stretch")
        else:
            st.caption(f"No change: a losing streak must last {params.confirm} closed trades in a row on both windows "
                       f"(last {params.recent_n} and last {params.short_n}) before DriftGuard cuts.")
        n_new = audit.append_changes(AUDIT_PATH, stream_key, origin, last)
        if n_new:
            st.caption(f"{n_new} new change(s) written to data/allocation_audit.jsonl")

    if src.startswith("Your"):
        origin_badge(fills_origin)
        if ct is None or ct.empty:
            st.info("Insufficient history: no closed trades.")
        else:
            show_stream(ct["net_pnl"].tolist(), f"{fills_origin.upper()} · account-level", fills_origin,
                        f"account-{fills_origin}", "p_live")
    elif src.startswith("Side"):
        l, r = st.columns(2)
        with l:
            st.markdown("**Sustained deterioration** → DriftGuard cuts, then restores in stages")
            show_stream(allocation.scenario("deterioration"), "SIMULATED replay", "simulated", "replay-deterioration", "p_d2")
        with r:
            st.markdown("**Short losing streak (3 losses)** → confirmation rule keeps 100%")
            show_stream(allocation.scenario("short_streak"), "SIMULATED replay", "simulated", "replay-short-streak", "p_s2")
    else:
        kind = "deterioration" if "deterioration" in src else "short_streak"
        show_stream(allocation.scenario(kind), "SIMULATED replay", "simulated", f"replay-{kind}", "p_one")
    with st.expander("Audit trail (data/allocation_audit.jsonl)"):
        rows = audit.read(AUDIT_PATH)
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch") if rows else st.caption("Empty.")


# ---------------------------------------------------------------- start here (filled last, shown first)
if EXTRAS:
    with tab_o:
        effects.fx("hero", key="dgfx_hero", effects_on=effects_on, offline=offline_mode, cfg=fx_cfg, height=150,
                   title="Is it the strategy, the market, or the execution?",
                   subtitle="DriftGuard watches a BTCUSD strategy's results, the market's mood and every fill, "
                            "then sizes the next trade: 100% → 70% → 40%, and back up when the evidence returns.")
        with st.container(border=True):
            st.markdown("#### 🧭 What just happened?")
            try:
                _lab = regime.label(get_hourly().df).dropna(subset=["regime"]).iloc[-1]
                _ni, _no, _ = get_news()
                _hl = news.relevant(_ni, since=pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=36), limit=3)
                _r0 = drift.evaluate(ct["net_pnl"], int(recent_n), int(baseline_n), float(drop)) if ct is not None and not ct.empty else None
                _st0 = allocation.run(ct["net_pnl"].tolist(), allocation.AllocParams(baseline_n=int(baseline_n), recent_n=int(recent_n),
                                      drop=float(drop)))[0] if ct is not None and not ct.empty else pd.DataFrame()
                _chg = (md.df["close"].iloc[-1] / md.df["close"].iloc[0] - 1) * 100
                for line in coach.what_happened(_lab["regime"], float(_lab["vol_ratio"]), _chg, _lab["trend"],
                                                _r0.status if _r0 else None, _r0 and _r0.baseline_win_rate,
                                                _r0 and _r0.recent_win_rate,
                                                None if _st0.empty else float(_st0["alloc_next"].iloc[-1]), _hl):
                    st.markdown(line)
                st.caption(f"Market: {get_hourly().label} · Strategy: {fills_origin.upper()} trades · Headlines: {_no}")
            except Exception as _e:  # noqa: BLE001 - the overview must never break the page
                st.info(f"Summary unavailable: {_e}")
        st.subheader("Three questions DriftGuard answers")
        origin_badge(fills_origin)
        if fills_origin == "simulated":
            st.caption("Your Delta Demo account has no closed trades yet, so these answers use the SIMULATED example account. "
                       "Turn off the sidebar switch to see only your real account.")
        q1, q2, q3 = st.columns(3)
        with q1:
            st.markdown("#### 1 · Is the strategy weakening?")
            if ct is None or ct.empty:
                st.info("Insufficient history: no closed trades yet.")
            else:
                r0 = drift.evaluate(ct["net_pnl"], int(recent_n), int(baseline_n), float(drop))
                badge({"OK": "OK", "WATCH": "WATCH", "INSUFFICIENT": "Insufficient history"}[r0.status],
                      {"OK": "ok", "WATCH": "watch", "INSUFFICIENT": "ins"}[r0.status])
                if r0.status != "INSUFFICIENT":
                    st.markdown(f"Win rate fell from **{r0.baseline_win_rate:.0%}** (previous {baseline_n} trades) to "
                                f"**{r0.recent_win_rate:.0%}** (last {recent_n}). Alarm line: "
                                f"{r0.baseline_win_rate:.0%} × (1 − {drop:.0%}) = **{r0.threshold:.0%}**.")
                else:
                    st.markdown(r0.message)
                st0, ch0 = allocation.run(ct["net_pnl"].tolist(),
                                          allocation.AllocParams(baseline_n=int(baseline_n), recent_n=int(recent_n), drop=float(drop)))
                if not st0.empty:
                    st.metric("Recommended size of next trade", f"{st0['alloc_next'].iloc[-1]:.0%}")
                st.caption("Details: 🩺 Strategy health and ⚖️ Paper allocation tabs.")
        with q2:
            st.markdown("#### 2 · Have market conditions changed?")
            try:
                lab0 = regime.label(get_hourly().df).dropna(subset=["regime"])
                c0 = lab0.iloc[-1]
                badge(c0["regime"], {"CALM": "ok", "ELEVATED": "watch", "STRESS": "bad"}[c0["regime"]])
                prev = lab0[lab0["time"] <= c0["time"] - pd.Timedelta(days=7)]
                was = prev.iloc[-1]["regime"] if len(prev) else None
                st.markdown(f"BTCUSD volatility is **{c0['vol_ratio']:.2f}×** its 30-day normal; trend **{c0['trend']}**."
                            + (f" A week ago it was **{was}**." if was else ""))
                hm0 = regime.hmm_latest(ROOT)
                if hm0:
                    st.markdown("Trained models: " + ", ".join(f"{k} → **{v['regime']}**" for k, v in hm0.items()))
            except Exception as e:  # noqa: BLE001 - overview must never break the page
                st.info(f"Regime unavailable: {e}")
            st.caption("Details: 🧭 Regime Matcher tab.")
        with q3:
            st.markdown("#### 3 · What contributed to the loss?")
            shown = False
            if ct is not None and not ct.empty and cv:
                s0 = all_signals()
                lk = set(s0["order_id"].dropna())
                cand0 = ct[ct["orders"].map(lambda o: all(x in lk for x in o.split(",")))]
                for _, tr0 in cand0.iloc[::-1].iterrows():
                    out0, err0 = explain.explain(tr0, fills, s0, cv, None)
                    if out0:
                        st.markdown(f"Latest explained trade: net **{out0['net_pnl']:+.2f} USD**")
                        tb0 = out0["table"][["component", "usd"]].copy()
                        tb0["usd"] = tb0["usd"].map(lambda v: f"{v:+.2f}")
                        st.dataframe(tb0, hide_index=True, width="stretch")
                        shown = True
                        break
            if not shown:
                st.info("No closed trade with recorded signals yet.")
            st.caption("Details: 🔍 Loss Explainer and 🎯 Fill Check tabs.")
        st.divider()
        st.markdown("**How to demo:** record a signal → place the order by hand in Delta Demo → link it → Fill Check shows the "
                    "slippage → Strategy health watches the win rate → Paper allocation shows how much to trade next.")

# ---------------------------------------------------------------- learn & practise (beginner coach)
if EXTRAS:
    with tab_l:
        st.subheader("Learn & practise: a crypto risk coach")
        st.caption("DriftGuard explains and suggests. It never moves money and only sends an order when you click Send (Delta Demo testnet).")

        st.markdown("#### 1 · Paper strategy on real Delta prices")
        p80 = get_hourly80()
        badge({"testnet": "REAL prices · Delta Demo (testnet) · PAPER trades", "public": "REAL prices · Delta India public · PAPER trades",
               "cached": f"Saved real prices · PAPER trades ({p80.fetched_utc})", "synthetic": "SIMULATED prices · PAPER trades"}[p80.origin],
              "real" if p80.origin in ("testnet", "public") else ("cached" if p80.origin == "cached" else "sim"))
        ptr, popen = paper_trades()
        if ptr.empty:
            st.info("Not enough candles for the paper strategy yet.")
        else:
            pr = drift.evaluate(ptr["net_pnl"], int(recent_n), int(baseline_n), float(drop))
            a, b, c, d = st.columns(4)
            a.metric("Paper trades", len(ptr))
            b.metric("Net P&L (0.01 BTC each)", f"{ptr['net_pnl'].sum():+,.2f} USD")
            c.metric("Win rate", f"{(ptr['net_pnl'] > 0).mean():.0%}")
            d.metric("DriftGuard health", {"OK": "OK", "WATCH": "WATCH", "INSUFFICIENT": "Too few trades"}[pr.status])
            st.markdown("Strategy: **EMA(12) vs EMA(48) on hourly BTCUSD**: long when the fast average is above the slow one, "
                        "short when below; each flip closes the trade. Fills at the next candle's open, with an assumed "
                        "0.02% slippage and 0.05% taker fee per side.")
            tip("paper_strategy")
            eq = ptr["net_pnl"].cumsum()
            fig = go.Figure(go.Scatter(x=ptr["close_utc"], y=eq, mode="lines+markers", line=dict(color="#ff812f"),
                                       name="cumulative paper P&L"))
            fig.update_layout(template="plotly_dark", height=260, margin=dict(l=10, r=10, t=10, b=10),
                              paper_bgcolor="#1d222b", plot_bgcolor="#1d222b", yaxis_title="USD")
            st.plotly_chart(fig, width="stretch", key="paper_eq")
            if popen:
                st.caption(f"Open paper position: {popen['side']} from {popen['entry']:,.1f} since {ist(popen['since_utc'])}, "
                           f"unrealised {popen['unrealised']:+.2f} USD.")
            st.caption("This real-price paper strategy is also a replay option on the 🩺 Strategy health card.")

        st.markdown("#### 2 · Position-size helper (beginner safety rails)")
        tip("sizing")
        last_px = float(md.df["close"].iloc[-1])
        try:
            lab_now = regime.label(get_hourly().df).dropna(subset=["regime"]).iloc[-1]["regime"]
        except Exception:  # noqa: BLE001
            lab_now = None
        c1, c2, c3, c4 = st.columns(4)
        acct_usd = c1.number_input("Account size (USD)", 10.0, 1e7, 1000.0, 50.0, key="ps_acct")
        risk_pct = c2.number_input("Max loss on this trade (% of account)", 0.1, 20.0, 1.0, 0.1, key="ps_risk")
        stop_pct = c3.number_input("Stop-loss distance (%)", 0.1, 50.0, 2.0, 0.1, key="ps_stop")
        lev = c4.number_input("Leverage (×)", 1.0, 100.0, 3.0, 1.0, key="ps_lev")
        adj = st.toggle(f"Trade smaller when the market is wild (now: {lab_now or 'unknown'})", value=True, key="ps_adj")
        mult = coach.regime_multiplier(lab_now, 1.0) if adj else 1.0
        try:
            ps = coach.position_size(acct_usd, risk_pct, stop_pct, last_px, lev, cv or demo.DEFAULT_CV, mult)
            a, b, c, d = st.columns(4)
            a.metric("Suggested size", f"{ps['contracts']} contracts", help=f"= {ps['btc']:.3f} BTC (1 contract = 0.001 BTC)")
            b.metric("Position value", f"{ps['notional']:,.0f} USD")
            c.metric("Margin needed", f"{ps['margin']:,.0f} USD")
            d.metric("Loss if stop is hit", f"{ps['max_loss_at_stop']:,.2f} USD")
            st.caption(f"{ps['contracts']} contracts = {ps['btc']:.3f} BTC at BTC {last_px:,.1f}. Rough liquidation distance at {lev:g}× ≈ {ps['liq_move_pct']:.0f}% "
                       "(real liquidation comes a bit earlier because of maintenance margin and fees).")
            for w in ps["warnings"]:
                st.warning(w)
        except ValueError as e:
            st.error(str(e))

        st.markdown("#### 3 · Crypto news (context, not signals)")
        nitems, norigin, _ = get_news()
        badge({"live": "LIVE headlines · CoinDesk, Cointelegraph, Decrypt (RSS)"}.get(norigin, f"Headlines · {norigin}"),
              "real" if norigin == "live" else ("cached" if norigin.startswith("cached") else "bad"))
        tip("news")
        rel = news.relevant(nitems, limit=10)
        if not rel:
            st.info("No headlines available (offline and nothing saved yet).")
        for h in rel:
            tags = " · ".join(t for t in h["tags"] if t != "Bitcoin")
            when = ist(pd.Timestamp(h["time_utc"])) if h.get("time_utc") else ""
            st.markdown(f"- [{h['title']}]({h['link']}) <span style='color:#8a96b0'>· {h['source']} · {when}"
                        f"{' · ' + tags if tags else ''}</span>", unsafe_allow_html=True)

        st.markdown("#### 4 · Crypto terms, in plain English")
        q = st.text_input("Search a term", key="gl_q", placeholder="e.g. funding, leverage, liquidation")
        for term, (meaning, why) in coach.GLOSSARY.items():
            if q and q.lower() not in (term + meaning + why).lower():
                continue
            with st.expander(term):
                st.markdown(f"{meaning}\n\n**Why it matters:** {why}")

