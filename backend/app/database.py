from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Generator

from neo4j import Driver, GraphDatabase
from neo4j.exceptions import AuthError, Neo4jError, ServiceUnavailable

from app.config import Settings

logger = logging.getLogger(__name__)


class Neo4jConfigurationError(Exception):
    """Neo4j connection settings are incomplete."""


class Neo4jAuthenticationError(Exception):
    """Neo4j authentication failed."""


class Neo4jConnectionError(Exception):
    """Neo4j is unreachable or timed out."""


class Neo4jManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._driver: Driver | None = None

    @property
    def is_connected(self) -> bool:
        return self._driver is not None

    def connect(self) -> None:
        if not self._settings.neo4j_configured():
            raise Neo4jConfigurationError("Neo4j environment variables are incomplete")

        if self._driver is not None:
            return

        try:
            self._driver = GraphDatabase.driver(
                self._settings.neo4j_uri,
                auth=(self._settings.neo4j_username, self._settings.neo4j_password),
                connection_acquisition_timeout=self._settings.neo4j_connection_timeout_seconds,
                # Aura closes idle connections. Check one before reusing it.
                liveness_check_timeout=30,
            )
            self._driver.verify_connectivity()
        except AuthError as exc:
            self.close()
            raise Neo4jAuthenticationError("Neo4j authentication failed") from exc
        except ServiceUnavailable as exc:
            self.close()
            raise Neo4jConnectionError("Neo4j service unavailable or timed out") from exc
        except Neo4jError as exc:
            self.close()
            raise Neo4jConnectionError("Neo4j connection failed") from exc

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None

    def open_session(self) -> Any:
        """Return a driver session. The caller closes it."""
        if self._driver is None:
            raise Neo4jConnectionError("Neo4j driver is not connected")
        return self._driver.session()

    @contextmanager
    def session(self) -> Generator[Any, None, None]:
        if self._driver is None:
            raise Neo4jConnectionError("Neo4j driver is not connected")
        session = self._driver.session()
        try:
            yield session
        finally:
            session.close()

    def run_readonly_probe(self) -> dict[str, Any]:
        """Read-only connectivity and status probes."""
        self.connect()
        assert self._driver is not None

        result: dict[str, Any] = {"connection_test": None, "components": []}

        with self.session() as session:
            row = session.run("RETURN 1 AS connection_test").single()
            if row:
                result["connection_test"] = row["connection_test"]

            try:
                components = session.run(
                    """
                    CALL dbms.components()
                    YIELD name, versions, edition
                    RETURN name, versions, edition
                    LIMIT 10
                    """
                )
                result["components"] = [dict(record) for record in components]
            except Neo4jError as exc:
                logger.warning("dbms.components probe skipped: %s", type(exc).__name__)
                result["components"] = []

        return result


def create_neo4j_manager(settings: Settings) -> Neo4jManager | None:
    if not settings.neo4j_configured():
        return None
    return Neo4jManager(settings)