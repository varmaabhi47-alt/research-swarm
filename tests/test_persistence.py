import sqlite3
import time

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
    connection.executescript(
        Path("migrations/0002_mission_runtime.sql").read_text(encoding="utf-8")
    )

    saver = D1CheckpointSaver("token", "account", "database")

    def query(sql, params=()):
        with connection_lock:
            cursor = connection.execute(sql, tuple(params))
            if cursor.description is None:
                connection.commit()
                return []
            return [dict(row) for row in cursor.fetchall()]

    def query_batch(statements):
        with connection_lock:
            results = []
            with connection:
                for sql, params in statements:
                    cursor = connection.execute(sql, tuple(params))
                    results.append(
                        [dict(row) for row in cursor.fetchall()]
                        if cursor.description is not None
                        else []
                    )
            return results

    monkeypatch.setattr(saver, "_query", query)
    monkeypatch.setattr(saver, "_query_batch", query_batch)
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

    saver.put_writes(
        config,
        [("answer", {"ok": True}), ("other", [1, 2, 3])],
        "task-1",
        "node/path",
    )
    saver.put_writes(config, [("answer", {"ok": False})], "task-1", "node/path")

    loaded = saver.get_tuple(config)
    assert loaded is not None
    assert loaded.pending_writes == [
        ("task-1", "answer", {"ok": False}),
        ("task-1", "other", [1, 2, 3]),
    ]


def test_list_filter_is_applied_before_limit(sqlite_backed_saver):
    saver = sqlite_backed_saver
    base = {"configurable": {"thread_id": "thread-list"}}
    first = saver.put(base, _checkpoint("0001", "one"), {"group": "a"}, {})
    saver.put(first, _checkpoint("0002", "two"), {"group": "b"}, {})
    saver.put(first, _checkpoint("0003", "three"), {"group": "a"}, {})
    saver.put(first, _checkpoint("0004", "four"), {"group": "b"}, {})
    saver.put(first, _checkpoint("0005", "five"), {"group": "a"}, {})

    filtered = list(saver.list(base, filter={"group": "a"}, limit=2))
    assert [item.checkpoint["channel_values"]["value"] for item in filtered] == [
        "five",
        "three",
    ]
    assert len(list(saver.list(base, filter={"group": "a"}, limit=10))) == 3


def test_before_cursor_is_scoped_to_thread_and_namespace(sqlite_backed_saver):
    saver = sqlite_backed_saver
    base = {"configurable": {"thread_id": "thread-cursor", "checkpoint_ns": "ns-a"}}
    first = saver.put(base, _checkpoint("0001", "one"), {}, {})
    saver.put(first, _checkpoint("0002", "two"), {}, {})
    other_ns = {"configurable": {"thread_id": "thread-cursor", "checkpoint_ns": "ns-b"}}
    saver.put(other_ns, _checkpoint("0003", "other namespace"), {}, {})
    other_thread = {"configurable": {"thread_id": "another-thread"}}
    saver.put(other_thread, _checkpoint("0004", "other thread"), {}, {})

    cursor = {"configurable": {"thread_id": "thread-cursor", "checkpoint_ns": "ns-a", "checkpoint_id": "0002"}}
    results = list(saver.list(base, before=cursor))
    assert [item.checkpoint["channel_values"]["value"] for item in results] == ["one"]
    assert list(saver.list(base, before=other_ns)) == []
    unscoped = list(saver.list(None, before=cursor))
    assert [item.checkpoint["channel_values"]["value"] for item in unscoped] == ["one"]


def test_list_rejects_negative_limit(sqlite_backed_saver):
    with pytest.raises(ValueError, match="non-negative"):
        list(sqlite_backed_saver.list(None, limit=-1))


def test_delete_thread_removes_checkpoints_and_writes_atomically(sqlite_backed_saver):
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


def test_batch_rolls_back_all_statements_on_failure(sqlite_backed_saver):
    saver = sqlite_backed_saver
    with pytest.raises(sqlite3.OperationalError):
        saver._query_batch(
            [
                (
                    (
                        "INSERT INTO swarm_missions "
                        "(mission_id,status,input_json,created_at,updated_at) VALUES (?,?,?,?,?)"
                    ),
                    ("atomic-test", "queued", "{}", 1, 1),
                ),
                ("INSERT INTO table_that_does_not_exist (id) VALUES (?)", ("x",)),
            ]
        )
    assert saver._query(
        "SELECT mission_id FROM swarm_missions WHERE mission_id=?", ("atomic-test",)
    ) == []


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



def test_checkpoint_writes_reject_stale_mission_lease(sqlite_backed_saver):
    from research_swarm.mission_runtime import MissionStore

    saver = sqlite_backed_saver
    store = MissionStore(saver)
    store.create_mission("lease-thread", {"task": "test"})
    now = int(time.time())
    first = store.claim_mission("lease-thread", "worker-a", lease_seconds=10, now=now)
    config = {"configurable": {"thread_id": "lease-thread"}}
    with saver.lease_context("lease-thread", "worker-a", first["lease_token"]):
        saved = saver.put(config, _checkpoint("0001", "owned"), {}, {})
        saver.put_writes(saved, [("answer", "first")], "task-a")

    second = store.claim_mission("lease-thread", "worker-b", lease_seconds=10, now=now + 11)
    assert second["lease_token"] != first["lease_token"]
    with saver.lease_context("lease-thread", "worker-a", first["lease_token"]):
        with pytest.raises(RuntimeError, match="lease is no longer current"):
            saver.put(saved, _checkpoint("0002", "stale"), {}, {})
        with pytest.raises(RuntimeError, match="lease is no longer current"):
            saver.put_writes(saved, [("answer", "stale")], "task-b")

    with saver.lease_context("lease-thread", "worker-b", second["lease_token"]):
        current = saver.put(saved, _checkpoint("0002", "current"), {}, {})
        saver.put_writes(current, [("answer", "current")], "task-c")
    loaded = saver.get_tuple(current)
    assert loaded is not None
    assert loaded.checkpoint["channel_values"]["value"] == "current"
    assert ("task-c", "answer", "current") in loaded.pending_writes
    assert ("task-b", "answer", "stale") not in loaded.pending_writes


def test_checkpoint_lease_context_rejects_wrong_thread(sqlite_backed_saver):
    saver = sqlite_backed_saver
    with (
        saver.lease_context("mission-a", "worker-a", "token-a"),
        pytest.raises(RuntimeError, match="does not match"),
    ):
        saver.put(
                {"configurable": {"thread_id": "mission-b"}},
                _checkpoint("0001", "wrong thread"), {}, {},
            )


def test_expired_lease_cannot_write_checkpoint(sqlite_backed_saver):
    from research_swarm.mission_runtime import MissionStore

    saver = sqlite_backed_saver
    store = MissionStore(saver)
    store.create_mission("expired-thread", {"task": "test"})
    claim = store.claim_mission("expired-thread", "worker-a", lease_seconds=2, now=100)
    with (
        saver.lease_context("expired-thread", "worker-a", claim["lease_token"]),
        pytest.raises(RuntimeError, match="lease is no longer current"),
    ):
        saver.put(
                {"configurable": {"thread_id": "expired-thread"}},
                _checkpoint("0001", "expired"), {}, {},
            )
