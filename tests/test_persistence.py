import pytest

from research_swarm.persistence import D1CheckpointSaver, _settings


def test_settings_fail_closed(monkeypatch):
    for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "D1_DATABASE_ID"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError, match="Missing required Cloudflare settings"):
        _settings()


def test_settings_read_cloudflare_environment(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account")
    monkeypatch.setenv("D1_DATABASE_ID", "database")
    assert _settings() == ("test-token", "account", "database")


def test_saver_uses_configured_d1_endpoint():
    saver = D1CheckpointSaver("token", "account", "database")
    assert saver.endpoint.endswith("/accounts/account/d1/database/database/query")
    assert saver.token == "token"


def test_saver_requires_configuration(monkeypatch):
    for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "D1_DATABASE_ID"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError, match="Missing required Cloudflare settings"):
        D1CheckpointSaver()


def test_checkpoint_blob_round_trip():
    value = ("json", b'{"ok":true}')
    kind, blob = D1CheckpointSaver._blob(value)
    assert D1CheckpointSaver._unblob(kind, blob) == value


@pytest.fixture
def sqlite_backed_saver(monkeypatch):
    import sqlite3
    import threading
    from pathlib import Path

    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection_lock = threading.Lock()
    connection.row_factory = sqlite3.Row
    schema = Path("migrations/0001_runtime.sql").read_text(encoding="utf-8")
    connection.executescript(schema)

    saver = D1CheckpointSaver("token", "account", "database")

    def query(sql, params=()):
        with connection_lock:
            cursor = connection.execute(sql, tuple(params))
            if cursor.description is None:
                connection.commit()
                return []
            return [dict(row) for row in cursor.fetchall()]

    monkeypatch.setattr(saver, "_query", query)
    yield saver
    connection.close()


def _checkpoint(checkpoint_id, value):
    return {
        "v": 1,
        "id": checkpoint_id,
        "ts": "2026-12-23T00:00:00+00:00",
        "channel_values": {"value": value},
        "channel_versions": {"value": 1},
        "versions_seen": {},
    }


def test_checkpoint_put_get_and_parent_round_trip(sqlite_backed_saver):
    saver = sqlite_backed_saver
    first_config = {"configurable": {"thread_id": "thread-1"}}
    first = _checkpoint("0001", "first")
    saved_first = saver.put(first_config, first, {"source": "test"}, {})

    second = _checkpoint("0002", "second")
    saved_second = saver.put(saved_first, second, {"source": "test", "step": 2}, {})

    loaded = saver.get_tuple(saved_second)
    assert loaded is not None
    assert loaded.checkpoint == second
    assert loaded.metadata == {"source": "test", "step": 2}
    assert loaded.parent_config == saved_first
    assert saver.get_tuple(saved_first).checkpoint == first


def test_checkpoint_writes_round_trip_and_upsert(sqlite_backed_saver):
    saver = sqlite_backed_saver
    config = saver.put(
        {"configurable": {"thread_id": "thread-writes"}},
        _checkpoint("0001", "state"),
        {},
        {},
    )

    saver.put_writes(config, [("answer", {"ok": True})], "task-1", "node/path")
    saver.put_writes(config, [("answer", {"ok": False})], "task-1", "node/path")

    loaded = saver.get_tuple(config)
    assert loaded is not None
    assert loaded.pending_writes == [("task-1", "answer", {"ok": False})]


def test_list_filter_before_and_limit(sqlite_backed_saver):
    saver = sqlite_backed_saver
    base = {"configurable": {"thread_id": "thread-list"}}
    first = saver.put(base, _checkpoint("0001", "one"), {"group": "a"}, {})
    saver.put(first, _checkpoint("0002", "two"), {"group": "b"}, {})
    saver.put(first, _checkpoint("0003", "three"), {"group": "a"}, {})

    all_items = list(saver.list(base))
    assert [item.config["configurable"]["checkpoint_id"] for item in all_items] == [
        "0003", "0002", "0001"
    ]
    filtered = list(saver.list(base, filter={"group": "a"}, limit=10))
    assert [item.checkpoint["channel_values"]["value"] for item in filtered] == [
        "three", "one"
    ]
    before = list(saver.list(base, before={"configurable": {"checkpoint_id": "0003"}}))
    assert [item.config["configurable"]["checkpoint_id"] for item in before] == [
        "0002", "0001"
    ]


def test_delete_thread_removes_checkpoints_and_writes(sqlite_backed_saver):
    saver = sqlite_backed_saver
    config = saver.put(
        {"configurable": {"thread_id": "thread-delete"}},
        _checkpoint("0001", "value"),
        {},
        {},
    )
    saver.put_writes(config, [("answer", 42)], "task-1")
    saver.delete_thread("thread-delete")
    assert saver.get_tuple(config) is None
    assert list(saver.list({"configurable": {"thread_id": "thread-delete"}})) == []


def test_async_checkpoint_methods_round_trip(sqlite_backed_saver):
    import asyncio

    async def exercise():
        saver = sqlite_backed_saver
        config = {"configurable": {"thread_id": "thread-async"}}
        saved = await saver.aput(config, _checkpoint("0001", "async"), {"mode": "async"}, {})
        loaded = await saver.aget_tuple(saved)
        assert loaded is not None
        assert loaded.checkpoint["channel_values"]["value"] == "async"
        listed = [item async for item in saver.alist(config)]
        assert len(listed) == 1
        await saver.adelete_thread("thread-async")
        assert await saver.aget_tuple(saved) is None

    asyncio.run(exercise())
