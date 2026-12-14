from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from app import rate_limit
from app.config import Settings, get_settings
from app.llm.providers import GeminiProvider
from app.main import app
from app.rate_limit import WindowLimiter, chat_limiter, client_host


def _request(peer: str, forwarded: str | None = None) -> Request:
    headers = [] if forwarded is None else [(b"x-forwarded-for", forwarded.encode())]
    return Request({"type": "http", "client": (peer, 1), "headers": headers})


def test_forwarded_header_is_ignored_without_a_trusted_proxy(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "[]")
    get_settings.cache_clear()
    assert client_host(_request("127.0.0.1", "1.1.1.1")) == "127.0.0.1"


def test_trusted_proxy_uses_the_rightmost_untrusted_address(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", '["127.0.0.1", "10.0.0.0/8"]')
    get_settings.cache_clear()
    assert client_host(_request("127.0.0.1", "1.1.1.1, 203.0.113.9, 10.0.0.4")) == "203.0.113.9"
    assert client_host(_request("198.51.100.7", "1.1.1.1")) == "198.51.100.7"
    assert client_host(_request("127.0.0.1", "203.0.113.9, junk")) == "127.0.0.1"
    assert client_host(_request("127.0.0.1")) == "127.0.0.1"


def test_windows_and_retry_after(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: clock[0])
    limiter = WindowLimiter()
    limits = [(60, 2), (3600, 3)]
    assert [limiter.check("a", limits) for _ in range(3)] == [None, None, 60]
    assert limiter.check("b", limits) is None
    clock[0] += 61
    assert limiter.check("a", limits) is None
    assert limiter.check("a", limits) == 3600 - 61
    clock[0] += 3600
    assert limiter.check("a", limits) is None


def test_chat_returns_429_and_a_spoofed_header_does_not_help(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "[]")
    monkeypatch.setenv("CHAT_RATE_LIMIT_PER_MINUTE", "5")
    get_settings.cache_clear()
    chat_limiter.reset()
    client = TestClient(app)
    responses = [
        client.post("/api/v1/chat", json={"question": "질문"}, headers={"X-Forwarded-For": f"1.1.1.{n}"})
        for n in range(6)
    ]
    chat_limiter.reset()
    assert [item.status_code for item in responses] == [503] * 5 + [429]
    assert 1 <= int(responses[-1].headers["retry-after"]) <= 60
    assert client.post("/api/v1/chat", json={"question": "가" * 2001}).status_code == 422


def test_invalid_limits_stop_startup():
    for values in ({"chat_rate_limit_per_minute": 0}, {"trusted_proxy_ips": ["*"]}, {"inquiry_retention_days": 0}):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **values)


def test_chat_timeout_reaches_the_provider():
    settings = Settings(_env_file=None, gemini_api_key="test", llm_timeout_seconds=15)
    assert GeminiProvider(settings)._client._api_client._http_options.timeout == 15000
