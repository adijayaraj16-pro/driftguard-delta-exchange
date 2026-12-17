"""Value for Delta: retention and fee revenue, computed from the prototype's own stress-test results."""
from dataclasses import replace

from . import config as C
from .orders import guard
from .stress import find_windows, replay


def managed_spec(spec, product, candles, risk_limit_pct=0.02, horizon_h=12):
    """The same strategy with DriftGuard's position guard applied: size cut to the guard's 'keep' share."""
    price = float(candles["close"].iloc[-1])
    n = max(1, int(round(spec.notional / (product["contract_value"] * price))))
    g = guard({"side": "long", "contracts": n, "price": price, "leverage": spec.leverage}, product, candles,
              spec.account, risk_limit_pct, "HEALTHY", None, horizon_h)
    share = g["keep"] / n if n else 1.0
    return replace(spec, size_pct=max(0.001, spec.size_pct * share)), share


def blowup(rows, account, dd_cut=0.5):
    """Share of stress windows that end a typical trader: liquidation, wiped account or drawdown above dd_cut."""
    if not rows:
        return 0.0
    return sum(1 for r in rows if r["liquidated"] or r["max_drawdown"] >= dd_cut) / len(rows)


def compare(history, spec, product, funding_df, candles, risk_limit_pct=0.02, windows=None):
    wins = windows if windows is not None else find_windows(history)
    m_spec, share = managed_spec(spec, product, candles, risk_limit_pct)
    raw = replay(history, spec, product, funding_df, wins)
    man = replay(history, m_spec, product, funding_df, wins)
    years = max(0.5, (history["time"].max() - history["time"].min()).total_seconds() / (365 * 86400))
    return {"raw": raw, "managed": man, "keep_share": share, "bad_weeks_per_year": len(wins) / years,
            "p_raw": blowup(raw, spec.account), "p_man": blowup(man, spec.account),
            "liq_raw": sum(bool(r["liquidated"]) for r in raw) / max(1, len(raw)),
            "liq_man": sum(bool(r["liquidated"]) for r in man) / max(1, len(man)),
            "turnover_raw": sum(abs(r["fees"]) for r in raw), "turnover_man": sum(abs(r["fees"]) for r in man)}


def economics(cmp, users, monthly_volume_per_trader, quit_share, taker_fee=0.0005, cut_weeks_per_year=None):
    """Yearly fee revenue for Delta with and without DriftGuard. Fee = volume x taker fee (Delta's REAL rate).
    A trader who quits stops trading; on average that happens mid-year, so a churned trader brings half a year.
    With DriftGuard, size is cut only in the weeks the guard fires (default: the bad weeks found in the data)."""
    k = cmp["bad_weeks_per_year"]
    churn_raw = 1 - (1 - cmp["p_raw"] * quit_share) ** k
    churn_man = 1 - (1 - cmp["p_man"] * quit_share) ** k
    vol_year = monthly_volume_per_trader * 12
    cut_weeks = k if cut_weeks_per_year is None else cut_weeks_per_year
    vol_factor = 1 - (cut_weeks / 52) * (1 - cmp["keep_share"])
    rev_raw = users * (1 - churn_raw / 2) * vol_year * taker_fee
    rev_man = users * (1 - churn_man / 2) * vol_year * vol_factor * taker_fee
    return {"churn_raw": churn_raw, "churn_man": churn_man, "traders_kept": users * (churn_raw - churn_man),
            "vol_factor": vol_factor, "revenue_raw": rev_raw, "revenue_man": rev_man, "revenue_gain": rev_man - rev_raw,
            "volume_raw": rev_raw / taker_fee, "volume_man": rev_man / taker_fee,
            # accounts saved = blow-ups (liquidation or >= 50% drawdown) that no longer happen, per year
            "accounts_saved": users * k * max(0.0, cmp["p_raw"] - cmp["p_man"]),
            "liquidations_avoided": users * k * max(0.0, cmp.get("liq_raw", 0.0) - cmp.get("liq_man", 0.0)),
            "volume_kept": (rev_man - rev_raw) / taker_fee, "fees_kept": rev_man - rev_raw}
