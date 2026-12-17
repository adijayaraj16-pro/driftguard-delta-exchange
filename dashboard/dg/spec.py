"""StrategySpec: every dial the user sets. JSON-serialisable, validated, with presets."""
import hashlib
import json
from dataclasses import asdict, dataclass, field, fields

TIMEFRAMES = ["5m", "15m", "1h", "4h"]
DIRECTIONS = ["long", "short", "both"]
EXITS = ["reversal", "take_profit"]
OPT_STRUCTURES = ["none", "single", "short_strangle", "iron_condor"]


@dataclass
class OptionsLeg:
    structure: str = "none"          # none | single | short_strangle | iron_condor
    kind: str = "call"               # call | put (single only)
    side: str = "sell"               # buy | sell (single only)
    strike_offset: float = 0.05      # fraction from spot
    expiry_days: int = 7
    hedge_offset: float = 0.0        # buy wings this far beyond the short strikes; 0 = unhedged
    max_loss_cap: float = 0.0        # fraction of account; 0 = none
    contracts: int = 10


@dataclass
class StrategySpec:
    name: str = "Beginner EMA trend"
    symbol: str = "BTCUSD"
    direction: str = "both"
    fast: int = 12
    slow: int = 48
    exit_rule: str = "reversal"
    take_profit: float = 0.03        # fraction, used when exit_rule == take_profit
    stop_loss: float = 0.02          # fraction from entry; 0 = none
    size_pct: float = 0.10           # margin committed per trade, fraction of account
    leverage: float = 3.0
    timeframe: str = "1h"
    max_trades_day: int = 6
    max_daily_loss: float = 0.03     # fraction of account; 0 = none
    account: float = 10000.0         # USD
    options: OptionsLeg = field(default_factory=OptionsLeg)

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        d = dict(d)
        opt = OptionsLeg(**{k: v for k, v in (d.pop("options", None) or {}).items() if k in OptionsLeg.__annotations__})
        return StrategySpec(**{k: v for k, v in d.items() if k in {f.name for f in fields(StrategySpec)}}, options=opt)

    def hash(self):
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:12]

    @property
    def notional(self):
        return self.account * self.size_pct * self.leverage


def validate(s: StrategySpec, max_leverage=100):
    """Returns {field: message}. Empty dict = valid. Never raises."""
    e = {}
    if s.direction not in DIRECTIONS:
        e["direction"] = "Pick long, short or both."
    if not (isinstance(s.fast, int) and isinstance(s.slow, int)) or s.fast < 2 or s.slow < 3:
        e["fast"] = "EMA lengths must be whole numbers (fast >= 2, slow >= 3)."
    elif s.fast >= s.slow:
        e["fast"] = "Fast EMA must be shorter than slow EMA."
    if s.exit_rule not in EXITS:
        e["exit_rule"] = "Pick signal reversal or take-profit."
    if s.exit_rule == "take_profit" and not (0 < s.take_profit < 1):
        e["take_profit"] = "Take-profit must be between 0% and 100%."
    if not (0 <= s.stop_loss < 1):
        e["stop_loss"] = "Stop-loss must be between 0% and 100%."
    if not (0 < s.size_pct <= 1):
        e["size_pct"] = "Position size must be above 0% and at most 100% of the account."
    if not (1 <= s.leverage <= max_leverage):
        e["leverage"] = f"Leverage must be between 1x and {max_leverage}x (product limit)."
    if s.timeframe not in TIMEFRAMES:
        e["timeframe"] = "Pick a supported timeframe."
    if s.max_trades_day < 1:
        e["max_trades_day"] = "Allow at least 1 trade per day."
    if not (0 <= s.max_daily_loss < 1):
        e["max_daily_loss"] = "Daily loss limit must be between 0% and 100%."
    if s.account <= 0:
        e["account"] = "Account size must be positive."
    o = s.options
    if o.structure not in OPT_STRUCTURES:
        e["options"] = "Unknown options structure."
    elif o.structure != "none":
        if not (0 < o.strike_offset < 0.5):
            e["options"] = "Strike offset must be between 0% and 50% from spot."
        elif o.expiry_days < 1:
            e["options"] = "Expiry must be at least 1 day."
        elif o.hedge_offset < 0 or o.max_loss_cap < 0 or o.contracts < 1:
            e["options"] = "Hedge, max-loss and contracts must be positive."
    return e


PRESETS = {
    "Beginner EMA trend": StrategySpec(),
    "Aggressive high-leverage": StrategySpec(name="Aggressive high-leverage", fast=6, slow=18, stop_loss=0.06,
                                            size_pct=0.5, leverage=25.0, timeframe="15m", max_trades_day=30,
                                            max_daily_loss=0.0),
    "Demo: EMA trend, 10x, no stop": StrategySpec(name="Demo: EMA trend, 10x, no stop", leverage=10.0, stop_loss=0.0,
                                                 size_pct=0.10, max_daily_loss=0.03),
    "Short strangle (unhedged)": StrategySpec(name="Short strangle (unhedged)", direction="long", leverage=1.0,
                                             size_pct=0.05, options=OptionsLeg(structure="short_strangle",
                                                                               strike_offset=0.06, expiry_days=7,
                                                                               contracts=50)),
}


def preset(name):
    return StrategySpec.from_dict(PRESETS[name].to_dict())
