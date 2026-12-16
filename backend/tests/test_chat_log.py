"""ChatQuery recording: masking, best effort, and the admin listing."""

from __future__ import annotations

from app import chat_log
from app.ingestion.pii import mask_pii


class _Result(list):
    def data(self):
        return list(self)

    def consume(self):
        return None


class _Session:
    def __init__(self, store, fail=False):
        self.store, self.fail = store, fail

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def run(self, query, params):
        if self.fail:
            raise RuntimeError("down")
        if query == chat_log.CREATE_CHAT_QUERY:
            self.store.append(dict(params["properties"]))
            return _Result()
        if query == chat_log.DELETE_EXPIRED_CHAT_QUERIES:
            self.store[:] = [n for n in self.store if n["created_at"] >= params["cutoff"]]
            return _Result()
        if query == chat_log.LIST_CHAT_QUERIES:
            rows = [n for n in self.store if params["status"] in (None, n["status"])]
            return _Result(rows[params["skip"]:][: params["limit"]])
        assert query == chat_log.COUNT_CHAT_QUERIES
        found = [n["status"] for n in self.store]
        return _Result([{"status": s, "total": found.count(s)} for s in set(found)])


class _Manager:
    is_connected = True

    def __init__(self, fail=False):
        self.store, self.fail = [], fail

    def session(self):
        return _Session(self.store, self.fail)


def test_mask_pii_hides_contacts():
    text = mask_pii("메일 a.b@example.com 전화 010-1234-5678 로 연락")
    assert "example.com" not in text and "5678" not in text
    assert "[email]" in text and "[phone]" in text


def test_record_and_list():
    manager = _Manager()
    chat_log.record_chat_query(manager, question=" 경력은? me@x.io ", status="answered", citations=["D1"], request_id="r1")
    chat_log.record_chat_query(manager, question="오류", status="error")
    page = chat_log.list_chat_queries(manager, status=None, skip=0, retention_days=90)
    assert len(page["queries"]) == 2
    assert page["queries"][0]["question"] == "경력은? [email]"
    assert page["counts"] == {"answered": 1, "error": 1}
    only = chat_log.list_chat_queries(manager, status="error", skip=0, retention_days=90)
    assert [q["question"] for q in only["queries"]] == ["오류"]


def test_record_failure_is_swallowed():
    chat_log.record_chat_query(_Manager(fail=True), question="q", status="answered")
    chat_log.record_chat_query(None, question="q", status="answered")
