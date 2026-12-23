# Ephemeral GitHub Actions worker

## Construction

Research Swarm uses GitHub-hosted Linux runners as **on-demand, disposable workers**.
This is not a permanent Docker host and does not promise always-on agents.

1. The dashboard/API or an approved producer writes a mission to Cloudflare D1.
2. The scheduled workflow polls every five minutes; a user can also start a run
   from Actions -> On-demand mission worker -> Run workflow.
3. GitHub allocates a fresh Ubuntu runner. The workflow installs the Python 3.12
   coordinator (the OpenHands SDK requires Python 3.12+), validates its required
   secrets without printing them, and runs
   at most one mission by default (manual dispatch can select up to three).
4. The worker claims a D1 lease, renews it while the NVIDIA/LangGraph mission
   runs, and writes checkpoints and final status to D1.
5. The runner exits after its bounded batch. A later run can reclaim an expired
   lease and resume from the LangGraph checkpoint.

## Required repository secrets

Configure these in Settings -> Secrets and variables -> Actions:

- \`NVIDIA_API_KEY\`: NVIDIA inference credential.
- \`CLOUDFLARE_API_TOKEN\`: token scoped to the Research Swarm D1 database.
- \`CLOUDFLARE_ACCOUNT_ID\`: account identifier.
- \`D1_DATABASE_ID\`: Research Swarm database identifier.

Never put secrets in workflow YAML, mission inputs, artifacts, or logs. The
workflow grants only \`contents: read\`; the mission agent does not receive a
GitHub write token.

## Triggers and limits

- Scheduled polling: every five minutes (GitHub may delay scheduled events).
- Manual start: Actions -> On-demand mission worker -> Run workflow.
- Concurrency: one worker workflow at a time; no overlapping queue consumers.
- Batch: one mission by default; manually bounded to three.
- Job timeout: 25 minutes. A timed-out job loses its runner; D1 lease expiry and
  checkpoint resume provide recovery. Do not interpret a timeout as success.
- GitHub Actions usage is quota-limited. Public repository standard runners are
  currently the zero-hosting-cost target, but Actions is not an unlimited
  compute service. Monitor usage and never enable billing/paid upgrades as an
  automatic fallback.

## What the worker runs

The ephemeral runner executes the LangGraph/NVIDIA mission graph and persists
state through D1. In isolated mode, every planned assignment is dispatched to
its own disposable OpenHands Agent Server workspace or Browser Use container.
The planner must provide browser start URLs and explicit domain allowlists;
missing runtime metadata is rejected rather than silently executed locally.

The coordinator's outbound traffic is restricted by per-UID host firewall rules
to a loopback-only Squid proxy. The proxy permits only the configured NVIDIA
model endpoint and Cloudflare's D1 API. Browser and OpenHands workers use
separate internal Docker networks and per-assignment Squid gateways. Coding
workers cannot directly reach the Internet; their proxy permits only the
configured model endpoint. Browser workers can reach only their explicit
domain allowlist and the model endpoint. If firewall tooling or Docker network
isolation is unavailable, isolated mode fails closed.

The supervisor streams Browser Use progress and OpenHands Conversation callback
events into lease-fenced D1 mission events. Worker containers and network
resources are removed after each assignment; orphaned resources are reconciled
against the current D1 lease on worker startup.

## Live activity and dashboard

D1 mission events and checkpoints remain durable when a runner exits. The
dashboard can show the latest persisted events when it queries the existing
read API. This workflow does not create an always-on WebSocket server; the
dashboard will show updates on refresh/polling until a separate live API is
deployed. No always-on service or paid infrastructure is provisioned.

## Zero-cost guardrails

- No Oracle Cloud, VPS, paid sandbox, or persistent host.
- No billing enablement or automatic upgrade.
- No self-hosted runner registration.
- No deployment or repository write token passed to agents.
- No merging, publishing, external messaging, purchases, or production changes
  from the worker.
