"""Manual GitHub Actions smoke test for durable LangGraph checkpoints.

Run this module twice with the same thread ID: first with "write", then "read".
The two invocations use separate Python processes and separate DB connections.
"""

from __future__ import annotations

import argparse
import asyncio

from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from research_swarm.persistence import open_checkpointer


class SmokeState(TypedDict):
    marker: str


def build_graph(checkpointer):
    builder = StateGraph(SmokeState)
    builder.add_node("record", lambda state: {"marker": state["marker"]})
    builder.add_edge(START, "record")
    builder.add_edge("record", END)
    return builder.compile(checkpointer=checkpointer)


async def run(mode: str, thread_id: str) -> None:
    config = {"configurable": {"thread_id": thread_id}}
    async with open_checkpointer() as checkpointer:
        graph = build_graph(checkpointer)
        if mode == "write":
            await graph.ainvoke({"marker": thread_id}, config=config)
            print("Checkpoint written.")
            return

        snapshot = await graph.aget_state(config)
        if not snapshot.values or snapshot.values.get("marker") != thread_id:
            raise RuntimeError("Persisted checkpoint could not be read back.")
        print("Checkpoint read successfully from a fresh process.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("write", "read"))
    parser.add_argument("thread_id")
    args = parser.parse_args()
    asyncio.run(run(args.mode, args.thread_id))


if __name__ == "__main__":
    main()
