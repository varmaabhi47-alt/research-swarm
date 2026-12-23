# Durable persistence (Cloudflare D1 + LangGraph)

Research Swarm uses the dedicated Cloudflare D1 database `research-swarm` in APAC. It does not require a PostgreSQL password or Supabase connection string.

## Configure GitHub Actions secrets

Create these repository secrets in **Settings → Secrets and variables → Actions**:

- `CLOUDFLARE_API_TOKEN`: a scoped API token with D1 read/write permissions for this database.
- `CLOUDFLARE_ACCOUNT_ID`: the Cloudflare account ID.
- `D1_DATABASE_ID`: the D1 database UUID.

Never put the API token in dashboard JavaScript, source files, logs, or chat. The workflow uses only server-side secrets. Do not grant broad account permissions when a scoped D1 token is sufficient.

## Schema and checkpointing

Run `migrations/0001_runtime.sql` against the D1 database. The workflow can apply it idempotently before its smoke test. It creates mission, ordered event, approval, idempotency, LangGraph checkpoint and pending-write tables.

The custom `D1CheckpointSaver` implements LangGraph's `BaseCheckpointSaver` contract and uses the Cloudflare D1 SQL API with bound parameters. Checkpoints and pending writes are serialized by LangGraph's serializer and stored as base64 text. `LANGGRAPH_STRICT_MSGPACK=true` is enabled to restrict unsafe deserialization.

## Important limits

- D1 is SQLite-compatible, not PostgreSQL. Do not use Postgres drivers, PostgresSaver, or PostgreSQL connection URIs.
- D1's HTTP SQL API has request/latency limits. This adapter is a minimal first implementation; run the checkpoint conformance suite and a live multi-process smoke test before production use.
- The adapter issues individual SQL requests; it does not yet provide atomic multi-statement mission leasing or idempotent external side-effect transactions. Those need dedicated repository methods and concurrency tests.
- GitHub Actions is bounded and not an always-on worker. GitHub Pages is static hosting.
- No paid Cloudflare upgrade or billing change is required or configured by this code.
