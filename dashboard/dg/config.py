"""Single place for hosts, defaults and thresholds. Fractions internally (0.01 = 1%)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # E:/DRIFTGUARD
DASH = ROOT / "dashboard"
CACHE = ROOT / "data" / "cache"
PASSPORTS = ROOT / "passports"
LOGS = ROOT / "logs"

REGION = os.environ.get("DG_REGION", "india")
HOSTS = {"india": "https://api.india.delta.exchange",
         "india_testnet": "https://cdn-ind.testnet.deltaex.org",
         "global": "https://api.delta.exchange"}
PUBLIC_HOST = os.environ.get("DELTA_PUBLIC_URL", HOSTS["india"])
SYMBOL = "BTCUSD"
SCHEMA_VERSION = 2

# Fallbacks used only when /v2/products cannot be read (badged ESTIMATE)
DEFAULT_PRODUCT = {"contract_value": 0.001, "tick_size": 0.5, "maker_fee": 0.0002, "taker_fee": 0.0005,
                   "maintenance_margin": 0.0025, "initial_margin": 0.005, "funding_interval_h": 8}
DEFAULT_SLIPPAGE = 0.0002          # per side, fraction of price (ESTIMATE)
DEFAULT_FUNDING_8H = 0.0001        # 0.01% per 8h when funding history is missing (ESTIMATE)

HTTP_TIMEOUT = float(os.environ.get("DG_HTTP_TIMEOUT", "10"))
CANDLES_PER_REQUEST = 2000         # docs: "upto 2000 candles maximum in a response"

# Stress test
STRESS_WINDOWS = 4
STRESS_WINDOW_DAYS = 5
STRESS_WARMUP_H = 24 * 10
SCORE_DD_CAP = 0.30                # 30% drawdown -> dd_term = 1
SCORE_COST_CAP = 1.0

# Drift watch
MIN_TRADES = 20
DRIFT_WINDOW = 10
STREAK_P = 0.05
CUSUM_K = 0.5
CUSUM_H = 4.0
PERSIST = 2                        # evaluations in a row before WATCH
RECOVER = 3                        # clean evaluations in a row before HEALTHY again

# Advice
LADDER = (1.0, 0.7, 0.4)
RECOVERY_K = 10                    # shadow copy: last K trades must have expectancy > 0 and win rate >= passport - 10pp

# Pre-flight
RISK_PER_TRADE_WARN = 0.02
FEE_SHARE_WARN = 0.30

LLM_TIMEOUT = 10
LLM_MAX_TOKENS = 400
