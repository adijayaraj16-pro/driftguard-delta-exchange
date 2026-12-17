"""Test fixtures: fake HTTP session and fake Delta clients. No network, no real credentials."""
import requests

from dg.delta_client import DeltaError


class FakeResp:
    def __init__(self, status=200, payload=None, text=None):
        self.status_code, self._payload, self._text = status, payload, text

    def json(self):
        if self._text is not None:
            raise ValueError("not json")
        return self._payload


class FakeSession:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.calls = resp, exc, []

    def get(self, url, headers=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "timeout": timeout})
        if self.exc:
            raise self.exc
        return self.resp


class FakeClient:
    """Stands in for DeltaClient in market.fetch_candles."""

    def __init__(self, base, rows=None, error=None):
        self.base, self.rows, self.error = base, rows, error

    def candles(self, *a):
        if self.error:
            raise self.error
        return self.rows

    def product(self, symbol):
        if self.error:
            raise self.error
        return {"symbol": symbol, "contract_value": "0.001"}


def candle_rows(n=5, t0=1_796_000_000, price=46000.0):
    return [{"time": t0 + 300 * i, "open": price, "high": price + 5, "low": price - 5, "close": price + i, "volume": 10}
            for i in range(n)]


TIMEOUT = DeltaError("timeout", "timed out")
NOT_FOUND = DeltaError("not_found", "404", 404)
_ = requests  # keep import for type hints in tests
