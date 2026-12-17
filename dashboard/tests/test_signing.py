import hashlib
import hmac

import pytest
import requests

from dg.delta_client import DeltaClient, DeltaError, build_query, load_credentials, sign
from tests.fakes import FakeResp, FakeSession

SECRET = "test-secret-not-real"


def test_sign_known_vector():
    # message = METHOD + timestamp + path + query_string + body (empty body for GET)
    msg = "GET1700000000/v2/fills?page_size=100"
    expected = hmac.new(SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()
    assert sign(SECRET, "GET", "1700000000", "/v2/fills", "?page_size=100", "") == expected
    # fixed value, independently computed, so a refactor cannot silently change the scheme
    assert sign("a", "GET", "1", "/p", "", "") == hmac.new(b"a", b"GET1/p", hashlib.sha256).hexdigest()


def test_sign_includes_body_and_uppercases_method():
    a = sign(SECRET, "post", "1", "/v2/orders", "", '{"size":1}')
    b = hmac.new(SECRET.encode(), b'POST1/v2/orders{"size":1}', hashlib.sha256).hexdigest()
    assert a == b


def test_query_string_exact_and_ordered():
    assert build_query(None) == ""
    assert build_query({"page_size": 100, "after": "abc"}) == "?page_size=100&after=abc"


def test_client_signs_exact_url_query():
    s = FakeSession(FakeResp(200, {"success": True, "result": [], "meta": {}}))
    c = DeltaClient("https://x.test", "key123", SECRET, session=s, clock=lambda: 1700000000)
    c.fills(page_size=50)
    call = s.calls[0]
    assert call["url"] == "https://x.test/v2/fills?page_size=50"
    h = call["headers"]
    assert h["api-key"] == "key123" and h["timestamp"] == "1700000000"
    assert h["signature"] == sign(SECRET, "GET", "1700000000", "/v2/fills", "?page_size=50", "")


def test_no_query_means_empty_query_in_signature():
    s = FakeSession(FakeResp(200, {"success": True, "result": []}))
    DeltaClient("https://x.test", "k", SECRET, session=s, clock=lambda: 5).positions()
    assert s.calls[0]["url"] == "https://x.test/v2/positions/margined"
    assert s.calls[0]["headers"]["signature"] == sign(SECRET, "GET", "5", "/v2/positions/margined", "", "")


def test_missing_credentials_raises_without_request():
    s = FakeSession(FakeResp(200, {"success": True, "result": []}))
    with pytest.raises(DeltaError) as e:
        DeltaClient("https://x.test", session=s).positions()
    assert e.value.kind == "missing_credentials" and not s.calls


def test_secret_never_in_repr_or_errors():
    s = FakeSession(FakeResp(401, {"success": False, "error": {"code": "invalid_api_key"}}))
    c = DeltaClient("https://x.test", "key123", SECRET, session=s)
    assert SECRET not in repr(c) and "key123" not in repr(c)
    with pytest.raises(DeltaError) as e:
        c.fills()
    assert e.value.kind == "unauthorized" and SECRET not in str(e.value) and "key123" not in str(e.value)


def test_load_credentials_env_then_secrets(monkeypatch):
    monkeypatch.delenv("DELTA_API_KEY", raising=False)
    monkeypatch.delenv("DELTA_API_SECRET", raising=False)
    assert load_credentials(None) == (None, None, None)
    assert load_credentials({"DELTA_API_KEY": "k", "DELTA_API_SECRET": "s"})[2] == "secrets.toml"
    monkeypatch.setenv("DELTA_API_KEY", "ek")
    monkeypatch.setenv("DELTA_API_SECRET", "es")
    assert load_credentials({"DELTA_API_KEY": "k", "DELTA_API_SECRET": "s"}) == ("ek", "es", "environment")


@pytest.mark.parametrize("resp,exc,kind", [
    (None, requests.Timeout(), "timeout"),
    (None, requests.ConnectionError(), "network"),
    (FakeResp(404, {"success": False, "error": {"code": "not_found"}}), None, "not_found"),
    (FakeResp(500, None, text="<html>"), None, "http"),
    (FakeResp(200, None, text="<html>oops</html>"), None, "invalid_response"),
    (FakeResp(200, {"success": False}), None, "invalid_response"),
    (FakeResp(200, {"success": True, "result": {"not": "a list"}}), None, "invalid_response"),
])
def test_error_mapping(resp, exc, kind):
    c = DeltaClient("https://x.test", "k", SECRET, session=FakeSession(resp, exc))
    with pytest.raises(DeltaError) as e:
        c.positions()
    assert e.value.kind == kind
