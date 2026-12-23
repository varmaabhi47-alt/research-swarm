# Integration decisions and implementation gates

**Repository:** research-swarm  
**Decision date:** 2026-12-23  
**Principle:** adopt upstream systems; write only the integration glue and policy/configuration that the upstream projects do not provide.

## Decision 1 — LangGraph is the mission orchestration foundation

Use LangGraph rather than writing a custom graph engine, agent scheduler, checkpoint model or interrupt system.

Responsibilities delegated to upstream:
- graph/state execution;
- node/edge routing;
- checkpoint interfaces;
- human-in-the-loop interrupts;
- resumable execution primitives.

Our code should be limited to project-specific mission schemas, role configuration, policy gates, adapters and tests. The graph must not treat model output as permission to invoke a sensitive tool.

**Blocking gate:** choose a persistent checkpoint backend and prove resume-after-process-exit in CI before claiming durable missions. An in-memory checkpointer is test-only. SQLite on a temporary GitHub runner is not durable across runs unless its state is safely carried forward. Artifacts are bounded retention, not a transactional database.

## Decision 2 — OpenHands is the coding specialist

Use the OpenHands Software Agent SDK/Agent Server for code editing and terminal-based coding tasks instead of implementing a home-grown coding agent.

- Keep code execution isolated from the dashboard.
- Prefer ephemeral workspaces.
- Restrict repository access to the target repository and approved branch.
- Require review/approval before merge, deployment, secret changes or destructive actions.
- First validate whether the NVIDIA API endpoint and chosen model work with the SDK's supported OpenAI-compatible/LiteLLM configuration.

**Blocking gate:** no execution of untrusted code on a privileged runner. GitHub-hosted runners are ephemeral and bounded; do not claim a persistent OpenHands service from Pages/Actions alone.

## Decision 3 — MCP is the tool integration standard

Adopt the MCP protocol and official SDKs where suitable. Do not create a proprietary tool protocol.

Each server must have:
- individually reviewed source and license;
- pinned version or commit;
- explicit tool allowlist;
- scoped credentials;
- network and filesystem restrictions;
- visible invocation logs;
- explicit approval for sensitive actions.

Do not auto-install or auto-trust tools discovered by an agent. Discovery may propose a tool; a human must approve adding it to the allowlist.

## Decision 4 — FinRobot is a finance workflow source

Reuse selected research, valuation and report-generation components after inspecting the exact module and data source.

- Disable commercial API-dependent paths unless the user separately authorizes a paid service.
- Prefer documented free/public data sources where their terms permit.
- Keep all financial outputs labeled as research, not validated predictions.
- Backtests must include costs, slippage, survivorship/look-ahead controls and reproducible data provenance.
- Live trading and money movement remain disabled.

Do not clone the entire FinRobot repository into this project merely to use one workflow.

## Decision 5 — Strix is an opt-in security specialist

Strix is Apache-2.0 at the repository root and package metadata, but it has substantial runtime requirements (Python 3.12+, Docker, model/API access).

- Keep it out of the default build and CI pipeline.
- Only run against a target with explicit authorization recorded in the mission.
- Use isolated containers and least privilege.
- Require approval before active testing, exploitation, persistence, data modification or other potentially disruptive activity.
- Do not infer that a free code license means model inference or compute is free.

## Architecture boundary

The initial deployment choice is GitHub Pages plus bounded GitHub Actions workflows. This can host a static dashboard and run finite jobs. It cannot by itself provide an always-on backend.

Therefore the first operational milestone must be an honest, bounded-run workflow. A persistent agent service, durable cross-run database, or public dashboard-to-backend authentication flow must not be fabricated. Evaluate any additional free service separately and do not enable paid billing.

## Implementation sequence

1. Lock the upstream choices above and record version/license metadata.
2. Add CI for repository validation and Python compatibility.
3. Integrate LangGraph with a minimal mission graph and policy boundary; test with fake model/tool adapters first.
4. Add a persistent checkpoint adapter only after selecting a viable zero-cost storage design; test process restart and duplicate-side-effect prevention.
5. Integrate OpenHands as an isolated optional coding runtime.
6. Add MCP tool registration with explicit allowlists and approval gates.
7. Add finance and security specialists as opt-in modules after provider, license and safety validation.
8. Add the dashboard once the actual run/status interface exists; do not build a mock control panel.

## Acceptance criteria

- A mission can be interrupted and resumed from a persisted checkpoint after the worker process exits.
- Successful completed steps are not repeated on resume.
- Tool access is deny-by-default and allowlisted.
- Sensitive actions pause for explicit human approval.
- No secret is exposed in client-side code, logs, artifacts or commits.
- Tests use fake providers and do not require paid APIs.
- A failed acquisition/tool run cannot be presented as a successful mission.
- UI status reflects real workflow state and failures, not simulated activity.
