"""Run the upstream LangGraph checkpoint contract suite against D1's SQL semantics."""

import asyncio
import sqlite3
import threading
from pathlib import Path

from langgraph.checkpoint.conformance import checkpointer_test, validate

from research_swarm.persistence import D1CheckpointSaver


@checkpointer_test(name="D1CheckpointSaver")
async def d1_checkpointer():
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    lock = threading.Lock()
    schema = Path("migrations/0001_runtime.sql").read_text(encoding="utf-8")
    connection.executescript(schema)
    connection.executescript(
        Path("migrations/0002_mission_runtime.sql").read_text(encoding="utf-8")
    )
    saver = D1CheckpointSaver("test-token", "test-account", "test-database")

    def query(sql, params=()):
        with lock:
            cursor = connection.execute(sql, tuple(params))
            if cursor.description is None:
                connection.commit()
                return []
            return [dict(row) for row in cursor.fetchall()]

    def query_batch(statements):
        with lock:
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

    saver._query = query
    saver._query_batch = query_batch
    try:
        yield saver
    finally:
        connection.close()


def test_langgraph_base_checkpoint_conformance():
    async def run():
        report = await validate(d1_checkpointer)
        report.print_report()
        assert report.passed_all_base(), "D1 checkpoint saver failed LangGraph base conformance"

    asyncio.run(run())
