"""Live Cloudflare D1 smoke test for lease-fenced checkpoint writes."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

from research_swarm.mission_runtime import MissionStore
from research_swarm.persistence import D1CheckpointSaver


def main() -> None:
    suffix = uuid.uuid4().hex
    mission_id = f"checkpoint-lease-smoke-{suffix}"
    saver = D1CheckpointSaver()
    store = MissionStore(saver)
    store.create_mission(mission_id, {"task": "checkpoint lease smoke", "kind": "smoke"})
    first = store.claim_mission(mission_id, "smoke-worker-a", lease_seconds=90)
    config = {"configurable": {"thread_id": mission_id}}

    with saver.lease_context(mission_id, "smoke-worker-a", first["lease_token"]):
        first_config = saver.put(
            config,
            {
                "v": 2,
                "id": f"checkpoint-a-{suffix}",
                "ts": datetime.now(timezone.utc).isoformat(),
                "channel_values": {"value": "worker-a"},
                "channel_versions": {"value": 1},
                "versions_seen": {},
                "pending_sends": [],
            },
            {"source": "live-d1-lease-smoke"},
            {},
        )
        saver.put_writes(first_config, [("result", "worker-a")], "task-a")

    # Force expiry deterministically; the next claim rotates the fencing token.
    saver._query(
        "UPDATE swarm_missions SET lease_expires_at=? WHERE mission_id=?",
        (int(time.time()) - 1, mission_id),
    )
    second = store.claim_mission(mission_id, "smoke-worker-b", lease_seconds=90)
    if second["lease_token"] == first["lease_token"]:
        raise RuntimeError("D1 did not rotate the lease token on reclaim")

    with saver.lease_context(mission_id, "smoke-worker-a", first["lease_token"]):
        try:
            saver.put(
                first_config,
                {
                    "v": 2,
                    "id": f"checkpoint-stale-{suffix}",
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "channel_values": {"value": "stale"},
                    "channel_versions": {"value": 2},
                    "versions_seen": {},
                    "pending_sends": [],
                },
                {"source": "stale-worker"},
                {},
            )
        except RuntimeError as exc:
            if "lease is no longer current" not in str(exc):
                raise
        else:
            raise RuntimeError("D1 accepted a checkpoint write from a stale worker")

        try:
            saver.put_writes(first_config, [("result", "stale")], "task-stale")
        except RuntimeError as exc:
            if "lease is no longer current" not in str(exc):
                raise
        else:
            raise RuntimeError("D1 accepted pending writes from a stale worker")

    with saver.lease_context(mission_id, "smoke-worker-b", second["lease_token"]):
        current_config = saver.put(
            first_config,
            {
                "v": 2,
                "id": f"checkpoint-b-{suffix}",
                "ts": datetime.now(timezone.utc).isoformat(),
                "channel_values": {"value": "worker-b"},
                "channel_versions": {"value": 2},
                "versions_seen": {},
                "pending_sends": [],
            },
            {"source": "live-d1-lease-smoke"},
            {},
        )
        saver.put_writes(current_config, [("result", "worker-b")], "task-b")

    saved = saver.get_tuple(current_config)
    if saved is None or saved.checkpoint["channel_values"]["value"] != "worker-b":
        raise RuntimeError("Current lease could not persist and read its checkpoint")
    if ("task-b", "result", "worker-b") not in saved.pending_writes:
        raise RuntimeError("Current lease could not persist pending writes")
    if any(task_id == "task-stale" for task_id, _, _ in saved.pending_writes):
        raise RuntimeError("Stale worker pending writes were persisted")

    store.finish_mission(
        mission_id,
        second["lease_owner"],
        second["lease_token"],
        {"smoke": "completed"},
    )

    print("Live D1 checkpoint lease fencing passed: stale writes rejected, current writes persisted")


if __name__ == "__main__":
    main()
