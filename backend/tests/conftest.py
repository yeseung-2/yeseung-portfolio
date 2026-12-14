import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    from app.knowledge.neo4j_persistent import bind_source_driver

    get_settings.cache_clear()
    bind_source_driver(None)
    yield
    bind_source_driver(None)
    get_settings.cache_clear()