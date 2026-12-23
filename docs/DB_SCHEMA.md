# Cloudflare D1 runtime schema

The D1 database contains these tables, created by `migrations/0001_runtime.sql`:

| Table | Purpose | Key invariants |
|---|---|---|
| `swarm_missions` | Mission lifecycle and lease metadata | Constrained statuses, optimistic version |
| `swarm_mission_events` | Ordered activity log | Unique mission + sequence |
| `swarm_approvals` | Human approval decisions | Unique mission + approval key |
| `swarm_idempotency_keys` | Duplicate-operation protection | Unique operation key |
| `swarm_checkpoints` | LangGraph superstep snapshots | Thread + namespace + checkpoint ID |
| `swarm_checkpoint_writes` | Pending node writes | Thread + namespace + checkpoint + task + index |

D1 does not provide PostgreSQL roles or RLS. Access is controlled by the Cloudflare API token, which must be scoped to D1 read/write and kept server-side. Do not expose it to browser clients.

The tables are storage primitives. Atomic lease claiming, lease renewal, approval enforcement, monotonic event sequencing and safe external side effects still require transactional repository methods and tests.
