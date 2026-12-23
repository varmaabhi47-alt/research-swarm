"""Run a bounded batch of queued missions in an ephemeral GitHub Actions runner."""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
from typing import Any

from research_swarm.mission_runtime import MissionStore
from research_swarm.mission_worker import MissionWorker
from research_swarm.nvidia_agents import create_nvidia_mission_graph
from research_swarm.persistence import D1CheckpointSaver
from research_swarm.specialist_catalog import SPECIALISTS


def build_worker() -> MissionWorker:
    """Construct the coordinator using only D1 and the configured NVIDIA API."""
    saver = D1CheckpointSaver()
    store = MissionStore(saver)
    graph = create_nvidia_mission_graph(
        specialist_names=list(SPECIALISTS),
        checkpointer=saver,
        max_assignments=8,
        max_task_chars=12_000,
        use_deep_agents=False,
    )
    worker_id = (
        f"gha-{os.getenv('GITHUB_RUN_ID', 'local')}-"
        f"{os.getenv('GITHUB_RUN_ATTEMPT', '1')}-{socket.gethostname()}"
    )[:120]
    return MissionWorker(
        store=store,
        graph=graph,
        worker_id=worker_id,
        lease_seconds=180,
        heartbeat_interval=45,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-missions", type=int, default=1)
    args = parser.parse_args(argv)
    if not 1 <= args.max_missions <= 3:
        parser.error("--max-missions must be between 1 and 3")

    worker = build_worker()
    outcomes: list[dict[str, Any]] = []
    for _ in range(args.max_missions):
        started = time.monotonic()
        result = worker.run_once()
        if result is None:
            print(json.dumps({"status": "idle", "processed": len(outcomes)}), flush=True)
            return 0
        summary = {
            "mission_id": result.get("mission_id"),
            "status": result.get("status"),
            "error": result.get("error"),
            "elapsed_seconds": round(time.monotonic() - started, 2),
        }
        outcomes.append(summary)
        print(json.dumps(summary, sort_keys=True), flush=True)
    print(json.dumps({"status": "batch_finished", "processed": len(outcomes)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
