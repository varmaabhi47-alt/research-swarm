# Cloudflare D1 runtime schema

The D1 database contains these tables, created by `migrations/0001_runtime.sql`:

| Table | Purpose | Key invariants |
|---|---|---|
| `swarm_missions` | Mission lifecycle and lease metadata | Constrained statuses, optimistic version |
| `swarm_mission_events` | Ordered activity log | Unique mission + sequence |
| `swarm_approvals` | Human approval decisions | Unique mission + approval key; one-shot consumption |
| `swarm_idempotency_keys` | Duplicate-operation protection | Unique operation key |
| `swarm_checkpoints` | LangGraph superstep snapshots | Thread + namespace + checkpoint ID |
| `swarm_checkpoint_writes` | Pending node writes | Thread + namespace + checkpoint + task + index |

D1 does not provide PostgreSQL roles or RLS. Access is controlled by the Cloudflare API token, which must be scoped to D1 read/write and kept server-side. Do not expose it to browser clients.

Migration `0002_mission_runtime.sql` adds approval-consumption state and database triggers. `MissionStore` uses conditional single-statement writes for atomic queue claims, lease fencing, approval decisions and idempotency claims. Event sequence numbers are assigned by triggers in the same write transaction as mission transitions.

External side effects are not magically exactly-once. Pass the same idempotency key to the downstream provider. An operation left in `started` after a crash is deliberately blocked until reconciled; do not blindly retry it.
