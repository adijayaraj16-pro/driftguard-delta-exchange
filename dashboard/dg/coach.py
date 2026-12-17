"""
Beginner coach: crypto glossary, plain-English explanations, safety rails. Pure functions, no network, no orders.
"""
import math

# term -> (one-line meaning, why it matters for a beginner)
GLOSSARY = {
    "Perpetual future (perp)": ("A crypto contract that tracks the coin's price and never expires. You can go long (bet up) or short (bet down).",
                                "Most trading on Delta is in perps. You never own the BTC itself, only the contract."),
    "Long / short": ("Long = you profit if price rises. Short = you profit if price falls.",
                     "In crypto you can make or lose money in both directions."),
    "Contract size": ("How much coin one contract is worth. On Delta, 1 BTCUSD contract = 0.001 BTC.",
                      "10 contracts at BTC 46,000 is about 460 USD of exposure, not 10 BTC."),
    "Leverage": ("Borrowed exposure. 10× leverage means 100 USD of margin controls 1,000 USD of BTC.",
                 "Profits AND losses are multiplied. At 10×, a 10% move against you can wipe out the margin."),
    "Margin": ("The money you put up to open a leveraged position.",
               "If losses eat your margin, the exchange closes your position."),
    "Liquidation": ("The exchange force-closes your position because your margin can no longer cover the loss.",
                    "The fastest way beginners lose everything. Lower leverage = further away from liquidation."),
    "Mark price": ("A fair price the exchange uses to value positions and trigger liquidations (not just the last trade).",
                   "Protects you from one strange trade liquidating you."),
    "Funding rate": ("A small payment between longs and shorts every few hours that keeps the perp price close to the real BTC price.",
                     "Holding a perp for days costs (or pays) funding. It adds up."),
    "Order book": ("The live list of buy orders (bids) and sell orders (asks) waiting on the exchange.",
                   "A thin order book means your order can move the price against you."),
    "Bid / ask / spread": ("Bid = best price buyers offer, ask = best price sellers want. Spread = the gap between them.",
                           "Buying at the ask and selling at the bid costs you the spread every round trip."),
    "Market vs limit order": ("Market order fills now at whatever price is available. Limit order fills only at your price or better.",
                              "Market orders are fast but suffer slippage; limit orders may not fill at all."),
    "Maker / taker fee": ("Maker = your order rests in the book (cheaper fee). Taker = your order hits an existing one (higher fee).",
                          "Fees are charged on the full position value, not on your margin."),
    "Slippage": ("The difference between the price you intended and the price you actually got.",
                 "Small per trade, but over hundreds of trades it can eat a whole strategy's profit."),
    "Stop-loss": ("An order that closes your position automatically if price hits a level you choose.",
                  "Decide your exit BEFORE you enter. It caps a single trade's loss."),
    "Volatility": ("How much the price is swinging. Crypto trades 24/7 and is far more volatile than stocks.",
                   "High volatility = bigger wins AND bigger losses; trade smaller."),
    "Market regime": ("The market's current 'mood': CALM, ELEVATED or STRESS, judged from recent volatility.",
                      "A strategy that works in calm markets can lose in stress. Check the mood first."),
    "Win rate": ("Share of your trades that made money.",
                 "Only half the story: 40% wins can be profitable if wins are bigger than losses."),
    "Drawdown": ("How far your account has fallen from its highest point.",
                 "The number that tells you how painful the bad times are."),
    "Strategy drift": ("A strategy that used to work slowly stops working because the market changed.",
                       "It looks like bad luck at first. DriftGuard compares the strategy to its own normal to spot it."),
    "Paper trading": ("Practising with pretend trades on real live prices. No money and no orders.",
                      "The safest way to learn and to test a strategy before risking money."),
    "Position sizing": ("Choosing how big a trade is, usually from how much you are willing to lose.",
                        "Most beginners lose by betting too big, not by picking wrong."),
    "P&L (realised / unrealised)": ("Profit and loss. Realised = locked in after closing. Unrealised = on paper while open.",
                                    "Unrealised profit can disappear; it is not yours until you close."),
}

EXPLAIN = {  # short beginner notes shown next to dashboard numbers
    "slippage": "Slippage = intended price vs what you actually got. Positive = it cost you money. Small per trade, big over many trades.",
    "watch": "WATCH means the strategy is winning clearly less often than its own normal. Not a disaster yet: a signal to trade smaller and watch.",
    "allocation": "Allocation = how big DriftGuard suggests your next trade should be, compared with your normal size. 70% = trade a bit smaller.",
    "regime": "Market mood from how much BTC is swinging compared with the last 30 days. STRESS = unusually wild: beginners should trade smaller or wait.",
    "contract": "1 BTCUSD contract on Delta = 0.001 BTC. So 15 contracts = 0.015 BTC (about 700 USD at 46,000).",
    "unrealised": "Unrealised P&L = profit or loss on a trade that is still open. It changes every second until you close.",
    "fees": "Fees are charged on the full trade value. They are separate from slippage and add up fast for frequent traders.",
    "loss_parts": "A loss can come from the market moving against you, from bad fills (slippage), from fees, or from funding. Each needs a different fix.",
    "paper_strategy": "These are pretend trades on real Delta prices: nothing is sent to the exchange. It shows how a simple, well-known strategy really behaves, including losing streaks and costs.",
    "sizing": "Pick how much you are willing to lose first, then let the size follow from your stop-loss. This is how professionals keep one bad trade from hurting much.",
    "news": "News can move crypto prices, but a headline is context, not a reason to trade. Prices often move before the news is written.",
    "paper": "Paper copy = the same strategy on pretend money at 100% size, so we can see what we are avoiding or missing.",
}


def position_size(account_usd, risk_pct, stop_pct, price, leverage=1.0, contract_btc=0.001, regime_mult=1.0):
    """Beginner position-size helper.
    Risk budget = account x risk%. If price moves stop% against you, loss = notional x stop%.
    So notional = risk budget / stop%, capped by account x leverage; then scaled by the regime multiplier.
    Returns dict with contracts, notional, margin, approx liquidation move and warnings."""
    if min(account_usd, risk_pct, stop_pct, price, leverage, contract_btc) <= 0:
        raise ValueError("all inputs must be positive")
    budget = account_usd * risk_pct / 100.0
    notional = budget / (stop_pct / 100.0)
    cap = account_usd * leverage
    capped = notional > cap
    notional = min(notional, cap) * regime_mult
    contracts = math.floor(notional / (price * contract_btc))
    notional = contracts * price * contract_btc
    margin = notional / leverage
    liq_move = 100.0 / leverage          # rough: ignores maintenance margin and fees, so real liquidation comes earlier
    warn = []
    if leverage > 5:
        warn.append(f"Leverage {leverage:g}×: a move of about {liq_move:.0f}% against you can wipe out the margin. "
                    "Beginners usually stay at 1–3×.")
    if stop_pct >= liq_move * 0.8:
        warn.append(f"Your stop ({stop_pct:g}%) is close to or beyond the rough liquidation distance ({liq_move:.0f}%). "
                    "Lower the leverage or tighten the stop.")
    if risk_pct > 2:
        warn.append(f"Risking {risk_pct:g}% of the account on one trade is aggressive. A common beginner rule is 1% or less.")
    if regime_mult < 1:
        warn.append(f"Size reduced to {regime_mult:.0%} because of the current market mood / strategy health.")
    if capped:
        warn.append("Size limited by your leverage: you cannot open the full risk-based size.")
    if contracts == 0:
        warn.append("Too small for even 1 contract at these settings.")
    return {"contracts": contracts, "btc": contracts * contract_btc, "notional": notional, "margin": margin,
            "max_loss_at_stop": notional * stop_pct / 100.0, "liq_move_pct": liq_move, "warnings": warn}


def regime_multiplier(regime, health_alloc=1.0):
    """Beginner rule of thumb: STRESS halves the size, ELEVATED trims it; multiplied by DriftGuard's allocation."""
    return {"CALM": 1.0, "ELEVATED": 0.75, "STRESS": 0.5}.get(regime, 1.0) * health_alloc


def what_happened(regime=None, vol_ratio=None, change_24h=None, trend=None, drift_status=None, base_wr=None,
                  recent_wr=None, alloc=None, headlines=()):
    """Plain-English 'What just happened?' lines. Evidence, not certainty."""
    lines = []
    if regime:
        mood = {"CALM": "calm", "ELEVATED": "busier than usual", "STRESS": "unusually wild"}.get(regime, regime)
        lines.append(f"**Market:** BTC is {mood} right now ({regime}): it is swinging {vol_ratio:.1f}× as much as its "
                     f"30-day normal" + (f", {change_24h:+.1f}% in the last 24h" if change_24h is not None else "")
                     + (f", trend {trend.lower()}" if trend else "") + ".")
    if headlines:
        lines.append("**In the news (possible context, not proof of cause):** " +
                     " · ".join(f"“{h['title']}” ({h['source']})" for h in headlines[:3]))
    if drift_status == "WATCH":
        lines.append(f"**Your strategy:** winning {recent_wr:.0%} of recent trades vs {base_wr:.0%} normally. "
                     "That is a real drop, so DriftGuard is cautious.")
    elif drift_status == "OK":
        lines.append(f"**Your strategy:** winning {recent_wr:.0%} of recent trades, close to its normal {base_wr:.0%}.")
    elif drift_status == "INSUFFICIENT":
        lines.append("**Your strategy:** not enough closed trades yet to judge it.")
    if alloc is not None:
        lines.append(f"**Suggestion:** trade at **{alloc:.0%}** of your normal size next time." +
                     (" Beginners: when the market is STRESS, smaller or no trades is a valid choice." if regime == "STRESS" else ""))
    lines.append("_DriftGuard explains and suggests. It never places trades or moves money: you decide._")
    return lines
