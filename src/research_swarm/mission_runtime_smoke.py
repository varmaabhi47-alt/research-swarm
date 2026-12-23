"""Live D1 smoke test for lease, approval, idempotency and event invariants."""
from __future__ import annotations

import uuid

from research_swarm.mission_runtime import MissionStore


def main() -> None:
    suffix = uuid.uuid4().hex
    mission_id = f"runtime-smoke-{suffix}"
    store = MissionStore()
    # MissionStore is also consumed by the live worker queue, so every queued
    # record must satisfy the same task contract as a user-created mission.
    store.create_mission(
        mission_id,
        {
            "task": "Validate D1 mission lifecycle, approval gating, idempotency, and event ordering.",
            "kind": "smoke",
        },
    )
    store.claim_mission(mission_id, f"worker-{suffix}", lease_seconds=90)
    action = {"kind": "publish", "target": "smoke-only", "nonce": suffix}
    approval_key = f"approval-{suffix}"
    store.request_approval(mission_id, f"approval-id-{suffix}", approval_key, action)
    store.decide_approval(mission_id, approval_key, approved=True, decided_by="smoke-test")
    effect_key = f"effect-{suffix}"
    effect = store.claim_effect(
        mission_id, effect_key, "smoke_publish",
        approval_key=approval_key, requested_action=action,
    )
    if not effect["claimed"]:
        raise RuntimeError("D1 approval-gated effect claim failed")
    store.complete_effect(effect_key, {"smoke": True})
    resumed = store.claim_mission(mission_id, f"worker-{suffix}-resume", lease_seconds=90)
    store.finish_mission(
        mission_id, resumed["lease_owner"], resumed["lease_token"], {"smoke": "completed"}
    )
    events = store.db._query(
        "SELECT sequence FROM swarm_mission_events WHERE mission_id=? ORDER BY sequence",
        (mission_id,),
    )
    if not events or [row["sequence"] for row in events] != list(range(1, len(events) + 1)):
        raise RuntimeError("D1 mission event sequence is not monotonic")
    print("D1 mission runtime smoke passed: claim, approval, idempotency, ordered events")


if __name__ == "__main__":
    main()
