import json
import time

import numpy as np
import pandas as pd
import pytest
import requests

from dg import delta_client, demo, fillcheck
from dg.delta_client import DeltaClient, DeltaError


def _hourly(days=20):
    n = 24 * days
    r = 0.4 / np.sqrt(24 * 365) * np.where(np.arange(n) % 2, 1.0, -1.0)
    return pd.DataFrame({"time": pd.date_range("2026-11-20", periods=n, freq="h", tz="UTC"),
                         "close": 46000 * np.exp(np.cumsum(r))})


def test_context_and_all_eight_sentences():
    ctx = demo.build_context(0.001, _hourly(), origin="cached", fetched="2026-12-11 17:00 UTC")
    assert ctx["status"] == "WATCH" and ctx["base_wr"] == pytest.approx(0.7) and ctx["recent_wr"] == pytest.approx(0.3)
    assert ctx["cut70"] < ctx["cut40"]
    assert ctx["dd_thr"] < ctx["dd_full"]
    ctx.update(fill=46010.0, signal=46000.0, btc=0.01, slip=0.1)
    texts = [demo.step_text(i, ctx) for i in range(len(demo.TITLES))]
    assert len(texts) == 8 and all(len(t) > 40 for t in texts)
    assert "saved at 2026-12-11 17:00 UTC" in texts[0] and "CALM" in texts[0]
    assert "56%" in texts[4] and "WATCH" in texts[4]
    with pytest.raises(IndexError):
        demo.step_text(8, ctx)


def test_sentence_labels_synthetic_prices():
    assert "SIMULATED" in demo.step_text(0, {"origin": "synthetic", "vol_ratio": 1.0, "regime": "CALM"})


def test_example_fallback_and_saved(tmp_path):
    ex, label = demo.load_or_make_example(str(tmp_path / "missing.json"), 0.001)
    assert label == "SIMULATED example" and "order_id" not in json.dumps(ex)
    p = tmp_path / "ex.json"
    p.write_text(json.dumps({**ex, "data_origin": "real"}))
    ex2, label2 = demo.load_or_make_example(str(p), 0.001)
    assert label2.startswith("CACHED EXAMPLE") and "Delta Demo" in label2
    assert fillcheck.replay_example(ex2)["slippage_cost_usd"] == pytest.approx(ex["slippage_cost_usd"])


def test_explained_trade_reconciles():
    tr, out = demo.explained_trade(0.001)
    assert out is not None and abs(out["residual"]) < 1e-9


class _Hanging:
    calls = 0

    def get(self, *a, **k):
        _Hanging.calls += 1
        raise requests.Timeout()


def test_outage_memo_skips_dead_host_quickly():
    c = DeltaClient("https://dead.example", session=_Hanging())
    with pytest.raises(DeltaError) as e:
        c.candles("BTCUSD", "5m", 0, 1)
    assert e.value.kind == "timeout"
    t = time.time()
    with pytest.raises(DeltaError) as e2:
        DeltaClient("https://dead.example", session=_Hanging()).product("BTCUSD")
    assert e2.value.kind == "network" and _Hanging.calls == 1 and time.time() - t < 0.5


def test_offline_mode_never_calls_network(monkeypatch):
    monkeypatch.setenv("DG_OFFLINE", "1")
    _Hanging.calls = 0
    with pytest.raises(DeltaError) as e:
        DeltaClient("https://x.example", session=_Hanging()).product("BTCUSD")
    assert e.value.kind == "network" and "offline" in str(e.value) and _Hanging.calls == 0
    assert "https://x.example" not in delta_client._DOWN
