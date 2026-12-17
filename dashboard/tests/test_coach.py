import pandas as pd
import pytest

from dg import coach, news, paper
from dg.delta_client import DeltaClient  # noqa: F401  (import check)


def test_position_size_basic_and_warnings():
    r = coach.position_size(1000, 1, 2, 50000, leverage=3, contract_btc=0.001)
    # risk 10 USD at a 2% stop -> 500 USD notional -> 10 contracts of 0.001 BTC at 50,000
    assert r["contracts"] == 10 and r["notional"] == pytest.approx(500) and r["margin"] == pytest.approx(500 / 3)
    assert r["max_loss_at_stop"] == pytest.approx(10)
    assert r["warnings"] == []
    hi = coach.position_size(1000, 5, 9, 50000, leverage=10)
    assert any("Leverage 10" in w for w in hi["warnings"]) and any("liquidation" in w for w in hi["warnings"])
    assert any("aggressive" in w for w in hi["warnings"])
    cap = coach.position_size(1000, 10, 1, 50000, leverage=1)
    assert cap["notional"] <= 1000 and any("limited by your leverage" in w for w in cap["warnings"])
    with pytest.raises(ValueError):
        coach.position_size(0, 1, 2, 50000)


def test_regime_multiplier_reduces_size():
    assert coach.regime_multiplier("STRESS", 0.7) == pytest.approx(0.35)
    calm = coach.position_size(1000, 1, 2, 50000, regime_mult=1.0)["contracts"]
    stress = coach.position_size(1000, 1, 2, 50000, regime_mult=coach.regime_multiplier("STRESS"))["contracts"]
    assert stress == calm // 2


def test_what_happened_is_plain_and_never_says_buy():
    lines = coach.what_happened("STRESS", 1.8, -3.2, "DOWN", "WATCH", 0.7, 0.3, 0.7,
                                [{"title": "Bitcoin slides as Fed hikes", "source": "X"}])
    text = " ".join(lines).lower()
    assert "unusually wild" in text and "70%" in text and "possible context" in text and "never places trades" in text
    assert "buy now" not in text and "sell now" not in text


def test_glossary_is_crypto():
    for term in ("Perpetual future (perp)", "Funding rate", "Liquidation", "Leverage", "Order book"):
        assert term in coach.GLOSSARY


RSS = """<rss><channel>
<item><title>Bitcoin ETF outflows hit record</title><link>https://x/1</link><pubDate>Thu, 11 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>New Zealand central bank pulls website</title><link>https://x/2</link><pubDate>Thu, 11 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>Exchange drained in hack</title><link>https://x/3</link><pubDate>Wed, 10 Dec 2026 09:00:00 GMT</pubDate></item>
</channel></rss>"""


def test_news_parse_tag_and_filter():
    items = news.parse_rss(RSS, "T")
    assert [i["tags"] for i in items] == [["ETF / institutions", "Bitcoin"], [], ["Hack / exploit"]]
    rel = news.relevant(items, since=pd.Timestamp("2026-12-11", tz="UTC"))
    assert [r["title"] for r in rel] == ["Bitcoin ETF outflows hit record"]


def test_news_offline_uses_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("DG_OFFLINE", "1")
    items, origin, _ = news.fetch(str(tmp_path / "n.json"))
    assert items == [] and origin == "unavailable"
    (tmp_path / "n.json").write_text('{"fetched_utc": "2026-12-11 10:00 UTC", "items": [{"title": "a"}]}')
    items, origin, _ = news.fetch(str(tmp_path / "n.json"))
    assert origin.startswith("cached") and items[0]["title"] == "a"


def _candles(prices):
    t = pd.date_range("2026-12-01", periods=len(prices), freq="h", tz="UTC")
    return pd.DataFrame({"time": t, "open": prices, "close": prices})


def test_paper_strategy_no_lookahead_and_costs():
    up = [100.0] * 60 + [100.0 + i for i in range(1, 41)] + [140.0 - i for i in range(1, 61)]
    tr, op = paper.ema_cross_trades(_candles(up), fast=3, slow=10, btc=1, fee=0, slip=0)
    assert len(tr) >= 1
    first = tr.iloc[0]
    # fill happens at the open of the candle AFTER the signal candle
    sig_i = list(_candles(up)["time"]).index(first["open_utc"]) - 1
    assert sig_i >= 10
    tr2, _ = paper.ema_cross_trades(_candles(up), fast=3, slow=10, btc=1, fee=0.001, slip=0.001)
    assert (tr2["net_pnl"] < tr["net_pnl"].values[:len(tr2)]).all()
