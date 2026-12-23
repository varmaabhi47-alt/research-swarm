# Durable persistence (Cloudflare D1 + LangGraph)

Research Swarm uses the dedicated Cloudflare D1 database `research-swarm` in APAC. It does not require a PostgreSQL password or Supabase connection string.

## Configure GitHub Actions secrets

Create these repository secrets in **Settings → Secrets and variables → Actions**:

- `CLOUDFLARE_API_TOKEN`: a scoped API token with D1 read/write permissions for this database.
- `CLOUDFLARE_ACCOUNT_ID`: the Cloudflare account ID.
- `D1_DATABASE_ID`: the D1 database UUID.

Never put the API token in dashboard JavaScript, source files, logs, or chat. The workflow uses only server-side secrets.

## Schema and checkpointing

Apply `migrations/0001_runtime.sql` and `migrations/0002_mission_runtime.sql`. The live smoke workflow applies both and adds the approval-consumption column to existing databases when needed. It then verifies checkpoint round-trip across fresh processes, mission lifecycle invariants, and lease fencing against the configured live D1 database. Migration 0002 installs database triggers for ordered events and approval lifecycle transitions.

The custom `D1CheckpointSaver` implements LangGraph's `BaseCheckpointSaver`. Checkpoints and pending writes are serialized by LangGraph's serializer and stored as base64 text. During mission execution, `lease_context()` fences both checkpoint and pending-write inserts/upserts against the current running mission, owner, token and unexpired lease. Stale workers are rejected.

## Mission runtime guarantees

- `MissionStore.claim_next()` claims one queued or expired mission in one conditional `UPDATE ... RETURNING`; simultaneous workers cannot both win the same claim.
- Lease renewal, completion and failure are fenced by the current owner and an unexpired lease.
- Approval requests move missions into `waiting_approval`. Approval decisions are one-shot; approved missions return to the queue and rejected missions are cancelled.
- Sensitive effects require an exact JSON match against an unconsumed approval. The idempotency claim consumes that approval through a database trigger.
- Mission insert/update and approval-decision triggers append per-mission events with `MAX(sequence)+1` in the same database write transaction.
- `claim_effect()` records an external effect before execution. Completed keys replay their stored result; started/failed keys fail closed and require reconciliation.

## External side-effect limitation

A database cannot guarantee exactly-once behavior across an external provider and a process crash. Always pass the same idempotency key to the downstream provider when supported. If a process crashes after the provider accepts a request but before local completion is stored, the operation remains `started` and must be reconciled rather than blindly retried.

## Operational limits

- D1 is SQLite-compatible, not PostgreSQL.
- The D1 REST API is subject to Cloudflare API limits. For sustained production volume, put a narrowly scoped Worker API in front of D1 rather than exposing the D1 token to clients.
- GitHub Actions is bounded and GitHub Pages is static; this is not an always-on worker.
- No paid Cloudflare upgrade or billing change is required or configured by this code.
