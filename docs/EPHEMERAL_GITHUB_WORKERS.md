# Ephemeral GitHub Actions worker

## Construction

Research Swarm uses GitHub-hosted Linux runners as **on-demand, disposable workers**.
This is not a permanent Docker host and does not promise always-on agents.

1. The dashboard/API or an approved producer writes a mission to Cloudflare D1.
2. The scheduled workflow polls every five minutes; a user can also start a run
   from Actions -> On-demand mission worker -> Run workflow.
3. GitHub allocates a fresh Ubuntu runner. The workflow installs the Python 3.11
   coordinator, validates its required secrets without printing them, and runs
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

## What this first phase runs

The ephemeral runner executes the existing LangGraph/NVIDIA mission graph and
persists state through D1. It is the queue consumer/coordinator, not yet a full
per-specialist OpenHands/Browser Use Docker dispatch path. GitHub-hosted runners
have Docker available for bounded jobs, but this workflow does not yet start
the separate OpenHands and Browser Use images for each graph assignment.

The next phase is to add an assignment dispatcher that launches a pinned,
disposable coding container or a separate browser container, returns only
structured results/diffs, and records activity events in D1. Browser workers
must use an actual egress-filtered network; Browser Use domain allowlists alone
are not a firewall. Coding workers get no network by default.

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
