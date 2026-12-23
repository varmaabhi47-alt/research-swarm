import asyncio

import pytest

from research_swarm.persistence import _database_url, open_checkpointer


def test_database_url_requires_configuration(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        _database_url()


@pytest.mark.parametrize("value", ["https://example.com", "postgresql://", "not-a-url"])
def test_database_url_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="valid PostgreSQL"):
        _database_url(value)


def test_checkpointer_fails_before_importing_database_driver_without_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    async def run():
        with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
            async with open_checkpointer():
                pass

    asyncio.run(run())
