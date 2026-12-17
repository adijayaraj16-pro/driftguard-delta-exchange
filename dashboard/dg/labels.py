"""Source badges and glossary. Every number on screen carries one of these."""
import math
REAL, PAPER, SIMULATED, ESTIMATE = "REAL", "PAPER", "SIMULATED", "ESTIMATE"
BADGE_COLORS = {REAL: ("#0e3b2e", "#34d399"), PAPER: ("#3a2a0c", "#fbbf24"),
                SIMULATED: ("#3b1d4a", "#d8b4fe"), ESTIMATE: ("#1e2a44", "#93c5fd")}
BADGE_HELP = {REAL: "Fetched from Delta Exchange (API or Trade Data).",
              PAPER: "Pretend trades computed on real prices. Nothing was sent to Delta.",
              SIMULATED: "Generated for the demo (seeded, repeatable). Not real data.",
              ESTIMATE: "Formula-based approximation. See the formula next to it."}
BANNER = "DriftGuard never sends an order by itself: Send reaches the Delta Demo testnet only, on your click. Not financial advice."
STRESS_NOTE = "Stress test, not a prediction."

GLOSSARY = {
    "leverage": "Borrowed exposure. 10x means 100 USD of margin controls 1,000 USD of BTC; losses grow 10x too.",
    "funding": "Small payment between longs and shorts every funding interval that keeps the perpetual near spot.",
    "drawdown": "How far equity fell from its highest point.",
    "slippage": "Difference between the price you expected and the price you got.",
    "liquidation": "The exchange closes your position when margin can no longer cover the loss.",
    "regime": "The market's current character: trending or sideways, calm or volatile.",
    "passport": "A saved snapshot of how your strategy normally behaves. Drift is measured against it.",
    "drift": "When live behaviour no longer matches the Passport.",
}


def badge_html(kind, text=None):
    bg, fg = BADGE_COLORS[kind]
    t = text or kind
    return (f"<span title='{BADGE_HELP[kind]}' style='background:{bg};color:{fg};border:1px solid {fg};"
            f"border-radius:6px;padding:1px 7px;font-size:.72rem;font-weight:700;letter-spacing:.04em'>{t}</span>")


def fmt(v, spec, missing="—"):
    """Format a number for display; a missing value (None, NaN, text) shows as a dash instead of crashing the page."""
    try:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return missing
        return format(v, spec)
    except (TypeError, ValueError):
        return missing
