# Supabase runtime schema

The `swarm` schema is private and is intended for trusted worker connections.
It is not an exposed client API.

## Tables

| Table | Purpose | Key invariants |
|---|---|---|
| `swarm.missions` | Mission lifecycle and current summary | Unique `thread_id`; constrained lifecycle status; optimistic `version`; expiring worker lease fields |
| `swarm.mission_events` | Ordered mission activity | Unique `(mission_id, sequence)`; foreign key to mission |
| `swarm.approvals` | Human approval decisions | Unique `(mission_id, approval_key)`; constrained decision state |
| `swarm.idempotency_keys` | Duplicate-operation protection | Primary key on operation idempotency key; constrained execution state |

All tables have RLS enabled and no policies for public or authenticated browser access.
The schema has no grants to `anon` or `authenticated`. The trusted worker connects
using the server-side Postgres URI. LangGraph checkpoint tables are created by the
official checkpointer's `setup()` method in this same schema.

## Important distinction

The schema establishes storage primitives; it does not by itself implement
atomic queue claiming, lease renewal, approval enforcement, event sequencing,
or idempotent external side effects. Those require transactional repository
methods and tests before the runtime can claim reliable autonomous execution.
