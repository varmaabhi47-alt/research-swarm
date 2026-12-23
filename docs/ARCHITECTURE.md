# System architecture (proposal)

**Product:** web-dashboard-only autonomous agent swarm  
**Budget target:** ₹0 / $0; no automatic paid billing  
**Deployment target:** GitHub Pages + bounded GitHub Actions workflows  
**Implementation rule:** integrate open-source systems first; custom code is limited to the glue and product-specific configuration that existing projects do not provide.

## Product shape

- A central mission coordinator creates a plan, assigns work and tracks dependencies.
- Specialist agents can research, debate, delegate bounded subtasks and return evidence-backed results.
- A web dashboard provides chat, mission status, agent activity, approvals, logs, reports and history.
- Finance research and backtesting are supported; live orders and movement of money are disabled.
- Cybersecurity work is limited to defensive analysis, CTFs and explicitly authorized targets.

## Proposed layers

1. **Dashboard:** static web app hosted on GitHub Pages. It must not contain provider credentials.
2. **Job trigger:** GitHub Actions workflow dispatch and scheduled workflows for bounded runs. This is not an always-on server.
3. **Orchestration:** evaluate LangGraph for graph-based mission state, checkpointing, resumability and approval interrupts.
4. **Specialist runtimes:** evaluate OpenHands SDK for coding tasks; evaluate FinRobot for finance workflows; evaluate security tooling only after its licensing and isolation review.
5. **Tool protocol:** MCP-compatible adapters and individually audited MCP servers.
6. **Model gateway:** configurable provider interface, initially NVIDIA API when a valid secret is configured; no model key committed to the repository.
7. **Persistence:** select a free, durable option only after validating quotas, retention, concurrency and GitHub Actions compatibility. Git commits/artifacts may hold non-secret run records, but are not a substitute for a transactional database.

## Mission lifecycle

queued -> planning -> awaiting_approval (when required) -> running -> validating -> completed | failed | cancelled

Every mission should record:
- immutable mission ID and input;
- plan and agent assignments;
- tool calls, timestamps and bounded retry counts;
- evidence/source references;
- approval decisions;
- validation results and final outcome.

A failed or interrupted mission must resume from persisted state without repeating already-committed irreversible actions. Tool actions should be idempotent where possible.

## Approval boundary

Require explicit approval before:
- sending messages or publishing content externally;
- changing production systems, repositories or account settings;
- spending money, placing trades or moving funds;
- testing a target that is not explicitly authorized;
- granting agents new permissions or credentials;
- deleting data or performing other irreversible actions.

Agents may autonomously research, draft code, run tests in isolated environments and propose pull requests within granted repository permissions. They may not silently expand their own authority.

## Deployment reality check

GitHub Pages serves the dashboard only. GitHub Actions provides finite runner jobs with quotas and time limits; it does not provide a continuously running backend. A genuinely always-on agent service or hosted database may require a separate provider and may violate the zero-cost constraint. The initial architecture therefore favors user-triggered/scheduled bounded missions and must expose when a run is waiting for a runner.

## Non-goals for the first milestone

- No Telegram bots or Telegram interface.
- No live trading or autonomous financial transactions.
- No unrestricted internet or arbitrary shell access for agents.
- No always-on paid server.
- No wholesale cloning of large frameworks into this repository.
- No claims of autonomy, persistence or security until verified by tests.
