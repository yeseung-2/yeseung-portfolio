"""Small stand-ins for Neo4j driver objects shared by tests."""

from __future__ import annotations


class FakeResult(list):
    """A driver result: rows as a list, with ``data()`` and ``consume()``."""

    def data(self):
        return list(self)

    def consume(self):
        return None
