"""Inquiry storage, visitor access, and admin handling on a synthetic session."""

from __future__ import annotations

import inspect

import pytest
from fastapi.testclient import TestClient

from app import inquiries
from app.admin.sessions import hash_password, reset_auth_state
from app.inquiries import CREATE_INQUIRY, COUNT_INQUIRIES, GET_INQUIRY, LIST_INQUIRIES, UPDATE_INQUIRY
from app.knowledge.neo4j_persistent import bind_source_driver
from app.main import app


class _Result(list):
    def data(self):
        return list(self)


class _Tx:
    def __init__(self, nodes):
        self.nodes = nodes

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def commit(self):
        pass

    def run(self, query, params):
        nodes = self.nodes
        if query == CREATE_INQUIRY:
            nodes[params["properties"]["id"]] = dict(params["properties"])
            return _Result([{"id": params["properties"]["id"]}])
        if query == GET_INQUIRY:
            return _Result([dict(nodes[params["id"]])] if params["id"] in nodes else [])
        if query == LIST_INQUIRIES:
            rows = [n for n in nodes.values() if params["status"] in (None, n["status"])]
            names = inquiries._FIELDS
            return _Result([{k: n[k] for k in names} for n in rows][params["skip"]:][: params["limit"]])
        if query == COUNT_INQUIRIES:
            found = [n["status"] for n in nodes.values()]
            return _Result([{"status": s, "total": found.count(s)} for s in set(found)])
        if query == inquiries.DELETE_INQUIRY:
            return _Result([{"id": params["id"]}] if nodes.pop(params["id"], None) else [])
        if query in (inquiries.COUNT_EXPIRED, inquiries.DELETE_EXPIRED):
            old = [key for key, node in nodes.items() if node["created_at"] < params["cutoff"]]
            if query == inquiries.DELETE_EXPIRED:
                for key in old:
                    del nodes[key]
            return _Result([{"total": len(old)}])
        assert query == UPDATE_INQUIRY
        node = nodes[params["id"]]
        if node["version"] != params["version"]:
            return _Result()
        node.update({k: params[k] for k in ("status", "answer", "answered_at", "updated_at")})
        node["version"] += 1
        return _Result([{k: node[k] for k in inquiries._FIELDS}])


class _Manager:
    is_connected = True

    def __init__(self):
        self.nodes: dict[str, dict] = {}

    def session(self):
        manager = self

        class Session:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def begin_transaction(self):
                return _Tx(manager.nodes)

        return Session()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("test-password-value", n=2**4))
    monkeypatch.setenv("ADMIN_SESSION_SECRET", "s" * 32)
    monkeypatch.setenv("KNOWLEDGE_NEO4J_TEST_DOUBLE", "1")
    reset_auth_state()
    inquiries.create_limiter.reset()
    inquiries.lookup_limiter.reset()
    manager = _Manager()
    bind_source_driver(manager)
    return TestClient(app), manager


def _create(client, content="문의 내용", **extra):
    return client.post("/api/v1/inquiries", json={"content": content, "consent": True, **extra})


def _admin(client) -> dict[str, str]:
    body = client.post(
        "/api/v1/admin/session", json={"username": "admin", "password": "test-password-value"}
    ).json()
    return {"X-CSRF-Token": body["csrf_token"]}


def test_create_stores_only_the_token_hash(env):
    client, manager = env
    issued = _create(client, "  <b>질문</b>  ", ai_status="partial")
    assert issued.status_code == 201
    assert issued.headers["cache-control"] == "no-store"
    body = issued.json()
    node = manager.nodes[body["id"]]
    assert len(body["token"]) >= 40
    assert body["token"] not in str(node)
    assert node["token_hash"] == inquiries.hash_token(body["token"])
    assert node["content"] == "<b>질문</b>"
    assert node["consent_at"]


@pytest.mark.parametrize(
    "payload",
    [
        {"content": "질문"},
        {"content": "질문", "consent": False},
        {"content": "   ", "consent": True},
        {"content": "가" * 2001, "consent": True},
        {"content": "a\x00b", "consent": True},
        {"content": "질문", "consent": True, "ai_status": "answered"},
    ],
)
def test_invalid_inquiries_are_refused(env, payload):
    client, manager = env
    assert client.post("/api/v1/inquiries", json=payload).status_code == 422
    assert manager.nodes == {}


def test_visitor_reads_only_their_own_inquiry(env):
    client, manager = env
    first, second = _create(client, "첫째").json(), _create(client, "둘째").json()
    own = client.post("/api/v1/inquiries/lookup", json=first)
    assert own.status_code == 200
    assert own.json()["content"] == "첫째"
    assert set(own.json()) == {"id", "content", "status", "created_at", "answer", "answered_at"}
    swapped = client.post("/api/v1/inquiries/lookup", json={"id": first["id"], "token": second["token"]})
    unknown = client.post("/api/v1/inquiries/lookup", json={"id": "INQ-0", "token": second["token"]})
    hashed = client.post(
        "/api/v1/inquiries/lookup",
        json={"id": first["id"], "token": manager.nodes[first["id"]]["token_hash"]},
    )
    assert swapped.status_code == unknown.status_code == hashed.status_code == 404
    assert swapped.json() == unknown.json()
    assert client.get("/api/v1/inquiries").status_code == 405


def test_admin_needs_session_and_csrf_and_answers(env):
    client, _manager = env
    issued = _create(client).json()
    url = f"/api/v1/admin/inquiries/{issued['id']}"
    assert client.get("/api/v1/admin/inquiries").status_code == 401
    assert client.get(url).status_code == 401
    draft = {"status": "in_progress", "answer": "작성 중", "version": 1}
    assert client.put(url, json=draft).status_code == 401
    headers = _admin(client)
    assert client.put(url, json=draft).status_code == 403
    listed = client.get("/api/v1/admin/inquiries?status=open")
    assert listed.json()["counts"] == {"open": 1}
    assert "token" not in listed.text and "token" not in client.get(url).text

    assert client.put(url, json=draft, headers=headers).status_code == 200
    assert client.post("/api/v1/inquiries/lookup", json=issued).json()["answer"] is None
    assert client.put(url, json=draft, headers=headers).status_code == 409
    empty = {"status": "answered", "answer": " ", "version": 2}
    assert client.put(url, json=empty, headers=headers).json()["detail"] == "answer_required"
    long = {"status": "answered", "answer": "가" * 5001, "version": 2}
    assert client.put(url, json=long, headers=headers).status_code == 422
    done = client.put(url, json={"status": "answered", "answer": "답변", "version": 2}, headers=headers)
    assert done.status_code == 200
    seen = client.post("/api/v1/inquiries/lookup", json=issued).json()
    assert (seen["answer"], seen["status"]) == ("답변", "answered")


def test_requests_are_limited(env):
    client, manager = env
    codes = [_create(client).status_code for _ in range(6)]
    assert codes == [201] * 5 + [429]
    assert len(manager.nodes) == 5
    wrong = {"id": "INQ-0", "token": "x"}
    codes = [client.post("/api/v1/inquiries/lookup", json=wrong).status_code for _ in range(31)]
    assert codes == [404] * 30 + [429]


def test_missing_database_fails_without_a_memory_store(env, monkeypatch):
    client, _manager = env
    monkeypatch.setenv("KNOWLEDGE_RUNTIME", "operational")
    bind_source_driver(None)
    assert _create(client).status_code == 503
    _admin(client)
    assert client.get("/api/v1/admin/inquiries").status_code == 503


def test_inquiries_stay_out_of_knowledge_and_retrieval():
    from app.knowledge import neo4j_persistent, public_content, published_content
    from app.retrieval import neo4j_store, operational

    for module in (neo4j_persistent, public_content, published_content, neo4j_store, operational):
        assert "Inquiry" not in inspect.getsource(module)
    source = inspect.getsource(inquiries)
    assert "encode_texts" not in source
    for query in (CREATE_INQUIRY, GET_INQUIRY, LIST_INQUIRIES, UPDATE_INQUIRY):
        assert ":Note" not in query and ":KnowledgeDocument" not in query


def test_admin_deletes_one_confirmed_inquiry(env):
    client, manager = env
    first, second = _create(client).json()["id"], _create(client).json()["id"]
    url = f"/api/v1/admin/inquiries/{first}"
    assert client.delete(url, params={"confirm": first}).status_code == 401
    headers = _admin(client)
    assert client.delete(url, params={"confirm": first}).status_code == 403
    assert client.delete(url, headers=headers).status_code == 422
    assert client.delete(url, params={"confirm": second}, headers=headers).status_code == 422
    assert set(manager.nodes) == {first, second}
    assert client.delete(url, params={"confirm": first}, headers=headers).status_code == 200
    assert set(manager.nodes) == {second}
    assert client.delete(url, params={"confirm": first}, headers=headers).status_code == 404


def test_listing_reports_expired_inquiries_and_deletes_none(env):
    client, manager = env
    old, _new = _create(client).json()["id"], _create(client)
    manager.nodes[old]["created_at"] = "2020-01-01T00:00:00+00:00"
    _admin(client)
    retention = client.get("/api/v1/admin/inquiries").json()["retention"]
    assert retention == {"days": 90, "auto_delete": False, "expired": 1}
    assert len(manager.nodes) == 2
    assert inquiries.InquiryStore(manager).delete_expired(90) == 1
    assert old not in manager.nodes
