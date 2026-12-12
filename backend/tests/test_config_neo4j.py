from app.config import Settings, get_settings


def test_neo4j_username_from_env(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("NEO4J_URI", "neo4j+s://example.io")
    monkeypatch.setenv("NEO4J_USERNAME", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "secret")
    settings = Settings(_env_file=None)
    assert settings.neo4j_username == "neo4j"
    assert settings.neo4j_configured() is True


def test_neo4j_legacy_user_not_loaded(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.delenv("NEO4J_USERNAME", raising=False)
    monkeypatch.setenv("NEO4J_USER", "legacy")
    monkeypatch.setenv("NEO4J_URI", "neo4j+s://example.io")
    monkeypatch.setenv("NEO4J_PASSWORD", "x")
    settings = Settings(_env_file=None)
    assert settings.neo4j_username is None
    assert settings.neo4j_configured() is False