# Durable persistence (Supabase + LangGraph)

Research Swarm uses the dedicated Supabase Postgres project as its durable store.
The project is in the Mumbai region and was created on the Free organization plan.
The repository does not contain a database password, service-role key, or connection URI.

## What is persisted

The migration `create_swarm_runtime_tables` creates a private `swarm` schema:

- `missions`: mission input, status, plan/result/error, and worker lease metadata.
- `mission_events`: ordered append-only activity records per mission.
- `approvals`: explicit human decisions for sensitive actions.
- `idempotency_keys`: operation keys to prevent duplicate side effects after retries.

All four tables have Row Level Security enabled. The schema is not exposed to
`anon` or `authenticated`; direct worker access uses a server-side Postgres
connection. The `service_role` has table grants for a future API integration,
but its key must never be placed in dashboard JavaScript.

LangGraph's official `AsyncPostgresSaver` stores graph checkpoints in the same
private `swarm` schema. The worker sets a fixed schema search path and calls
`setup()` before using the saver. Checkpoint serialization runs with
`LANGGRAPH_STRICT_MSGPACK=true`.

## Configure GitHub Actions

1. Open the Supabase project: https://supabase.com/dashboard/project/gduljrnzknllnedqweyx
2. Open **Connect** and copy the PostgreSQL connection string. Prefer the
   Shared Pooler **Session** connection if the GitHub runner cannot reach the
   direct IPv6 endpoint. Keep SSL enabled (`sslmode=require`).
3. In GitHub, open **Settings → Secrets and variables → Actions → New repository secret**.
4. Create a secret named `DATABASE_URL` and paste the connection string.
5. Never paste the database password into chat, source files, workflow YAML,
   artifacts, or dashboard JavaScript.

The connection string must be a PostgreSQL URI. The application does not print
it. The database password can be rotated in Supabase; update the GitHub secret
after rotation.

## Operational limits and safety

- This does not make GitHub Actions an always-on service. Runs remain bounded
  by GitHub-hosted runner availability and quotas.
- Supabase Free has finite database, storage, egress and inactivity limits.
  Monitor usage in the Supabase dashboard; do not upgrade automatically.
- A free Supabase project may pause after inactivity. A paused database cannot
  serve mission runs until restored.
- The first worker connection runs LangGraph's checkpoint table setup. The
  GitHub runner must connect to Postgres using the configured URI.
- Do not use the Supabase publishable/anon key for checkpoint writes.
- Never let model output authorize a sensitive action. Approval checks remain
  in the application layer and must be enforced before a tool executes.
- Database checkpointing is not yet a complete mission runtime: queue leasing,
  mission repository operations, event writes, and resume-after-process-exit
  still require implementation and integration tests.
