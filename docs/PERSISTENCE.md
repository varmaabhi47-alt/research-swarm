# Durable persistence (Cloudflare D1 + LangGraph)

Research Swarm uses the dedicated Cloudflare D1 database `research-swarm` in APAC. It does not require a PostgreSQL password or Supabase connection string.

## Configure GitHub Actions secrets

Create these repository secrets in **Settings → Secrets and variables → Actions**:

- `CLOUDFLARE_API_TOKEN`: a scoped API token with D1 read/write permissions for this database.
- `CLOUDFLARE_ACCOUNT_ID`: the Cloudflare account ID.
- `D1_DATABASE_ID`: the D1 database UUID.

Never put the API token in dashboard JavaScript, source files, logs, or chat. The workflow uses only server-side secrets. Do not grant broad account permissions when a scoped D1 token is sufficient.

## Schema and checkpointing

Run `migrations/0001_runtime.sql` and `migrations/0002_mission_runtime.sql` against the D1 database. The live smoke workflow applies both and adds the approval-consumption column to existing databases when needed. Migration 0002 installs database triggers for monotonic event sequencing and approval lifecycle transitions.

The custom `D1CheckpointSaver` implements LangGraph's `BaseCheckpointSaver` methods. Checkpoints and pending writes are serialized by LangGraph's serializer and stored as base64 text. `LANGGRAPH_STRICT_MSGPACK=true` is enabled in the live smoke workflow.

## Consistency behavior

- `put_writes()` submits all pending writes in one D1 REST batch. D1 commits the batch atomically or rolls it back.
- `delete_thread()` removes writes and checkpoints in one D1 REST batch.
- `list()` applies metadata filtering before its result limit. A `before` cursor is scoped to its thread and namespace; a cursor from a different scope returns no results.
- The adapter uses bound SQL parameters. The D1 REST API accepts string parameters, so values are encoded as strings at the transport boundary.
- The CI suite includes SQLite-backed behavior tests and LangGraph's open-source checkpoint conformance suite. The live D1 workflow separately checks cross-process persistence.

## Important limits

- D1 is SQLite-compatible, not PostgreSQL. Do not use Postgres drivers, PostgresSaver, or PostgreSQL connection URIs.
- D1's REST API is intended primarily for administrative/control-plane access and is subject to Cloudflare API limits. For sustained production request volume, put a narrowly scoped Worker API in front of D1 rather than exposing the D1 API token to application clients.
- Atomicity applies to each D1 batch. It does not make external network side effects transactional.
- Mission queue claiming/lease renewal, approval enforcement, monotonic mission-event sequencing and safe external side-effect idempotency still require dedicated repository methods and their own concurrency tests. The presence of schema tables alone does not implement those guarantees.
- GitHub Actions is bounded and not an always-on worker. GitHub Pages is static hosting.
- No paid Cloudflare upgrade or billing change is required or configured by this code.
