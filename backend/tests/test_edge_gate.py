from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import embedding
from app.config import get_settings
from app.main import app
from app.rate_limit import chat_limiter

SECRET = "s" * 40


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("EDGE_PROXY_SECRET", SECRET)
    monkeypatch.setenv("CHAT_RATE_LIMIT_PER_MINUTE", "2")
    get_settings.cache_clear()
    chat_limiter.reset()
    yield TestClient(app)
    chat_limiter.reset()
    get_settings.cache_clear()


def _chat(client, address, secret=SECRET, **extra):
    headers = {"X-Edge-Auth": secret, "X-Edge-Client-IP": address, **extra}
    return client.post("/api/v1/chat", json={"question": "질문"}, headers=headers).status_code


def test_only_health_is_open_without_the_secret(client):
    assert client.get("/health").status_code == 200
    for path in ("/", "/docs", "/openapi.json", "/api/v1/public/projects", "/api/v1/admin/session"):
        assert client.get(path).status_code == 403
    assert _chat(client, "203.0.113.1", secret="wrong") == 403


def test_limit_follows_the_edge_address_and_ignores_forwarded_for(client):
    codes = [_chat(client, "203.0.113.1", **{"X-Forwarded-For": f"1.1.1.{n}"}) for n in range(3)]
    assert codes == [503, 503, 429]
    assert _chat(client, "203.0.113.2") == 503


def test_one_ipv6_prefix_shares_a_limit(client):
    assert [_chat(client, f"2001:db8:1:1::{n}") for n in range(1, 4)] == [503, 503, 429]


def test_first_calls_do_not_load_the_model_in_parallel(monkeypatch):
    active, overlaps = [], []

    def slow_load():
        overlaps.append(len(active))
        active.append(1)
        time.sleep(0.02)
        active.pop()

    monkeypatch.setattr(embedding, "_load_embedding_model", slow_load)
    threads = [threading.Thread(target=embedding.get_embedding_model) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert overlaps == [0, 0, 0, 0]
