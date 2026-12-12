from unittest.mock import MagicMock, patch

import pytest
from neo4j.exceptions import AuthError, ServiceUnavailable

from app.config import Settings
from app.database import (
    Neo4jAuthenticationError,
    Neo4jConfigurationError,
    Neo4jConnectionError,
    Neo4jManager,
)


def test_configuration_error_when_incomplete():
    settings = Settings(_env_file=None)
    manager = Neo4jManager(settings)
    with pytest.raises(Neo4jConfigurationError):
        manager.connect()


@patch("app.database.GraphDatabase.driver")
def test_connect_success(mock_driver):
    settings = Settings(
        neo4j_uri="neo4j+s://example.databases.neo4j.io",
        neo4j_username="neo4j",
        neo4j_password="secret",
        _env_file=None,
    )
    driver = MagicMock()
    mock_driver.return_value = driver

    manager = Neo4jManager(settings)
    manager.connect()

    driver.verify_connectivity.assert_called_once()
    manager.close()
    driver.close.assert_called_once()


@patch("app.database.GraphDatabase.driver")
def test_auth_error(mock_driver):
    settings = Settings(
        neo4j_uri="neo4j+s://example.databases.neo4j.io",
        neo4j_username="neo4j",
        neo4j_password="bad",
        _env_file=None,
    )
    driver = MagicMock()
    driver.verify_connectivity.side_effect = AuthError("auth failed")
    mock_driver.return_value = driver

    manager = Neo4jManager(settings)
    with pytest.raises(Neo4jAuthenticationError):
        manager.connect()
    driver.close.assert_called()


@patch("app.database.GraphDatabase.driver")
def test_service_unavailable(mock_driver):
    settings = Settings(
        neo4j_uri="neo4j+s://example.databases.neo4j.io",
        neo4j_username="neo4j",
        neo4j_password="x",
        _env_file=None,
    )
    driver = MagicMock()
    driver.verify_connectivity.side_effect = ServiceUnavailable("down")
    mock_driver.return_value = driver

    manager = Neo4jManager(settings)
    with pytest.raises(Neo4jConnectionError):
        manager.connect()