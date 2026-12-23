# System architecture

**Product:** web-dashboard-only autonomous agent swarm  
**Budget target:** ₹0 / $0; no automatic paid billing  
**Deployment target:** GitHub Pages + bounded GitHub Actions workflows  
**Implementation rule:** integrate open-source systems first; custom code is limited to the glue and product-specific configuration that existing projects do not provide.

## Product shape

- A central mission coordinator creates a plan, assigns work and tracks dependencies.
- Specialist agents can research, debate, delegate bounded subtasks and return evidence-backed results.
- A web dashboard provides chat, mission status, agent activity, approvals, logs, reports and history.
- Finance research and backtesting are supported; live orders and movement of money are disabled.
- Cybersecurity work is limited to defensive analysis, CTFs and explicitly authorized testing only.

## Implemented foundation

1. **Orchestration:** [LangGraph](https://github.com/langchain-ai/langgraph) (MIT) owns graph execution and checkpointing. `mission_graph.py` provides a bounded plan → specialist execution → synthesis graph.
2. **NVIDIA agents:** `nvidia_agents.py` uses the already-installed official `langchain-nvidia-ai-endpoints` package. The planner, each specialist, and synthesizer receive separate strict structured-output schemas. Specialist names are allowlisted; no arbitrary tool execution is exposed.
3. **Evidence guard:** specialist reports separate findings, evidence references and uncertainties. When no specialist returns evidence, synthesis confidence is forced to low and an explicit evidence gap is added. This is a guardrail, not independent verification that cited sources are genuine.
4. **Persistence:** Cloudflare D1 stores LangGraph checkpoints; `MissionStore` provides atomic claims, lease fencing, approval records, ordered events and idempotency primitives.
5. **Validation:** offline tests use fake model adapters; they do not make NVIDIA inference calls or incur provider usage.

## Next integration layers

1. **Lifecycle integration:** connect LangGraph execution to `MissionStore` claims, lease renewal, terminal transitions and crash recovery before claiming end-to-end resumability.
2. **Research tools:** select mature open-source MCP-compatible search/retrieval adapters and audit each server, its license, data policy, credentials and free usage limits before enabling it.
3. **Coding specialist:** evaluate [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) for isolated coding tasks; integrate only after confirming a zero-cost execution path and least-privilege sandboxing.
4. **Dashboard:** static GitHub Pages frontend. It must not contain provider or D1 credentials.
5. **Job trigger:** GitHub Actions workflow dispatch and scheduled workflows for bounded runs. This is not an always-on server.

## Mission lifecycle

queued → planning → running → validating → completed | failed | cancelled

Sensitive actions can transition into an approval wait before execution. A failed specialist blocks synthesis. Persisted LangGraph state is keyed by mission ID; mission lifecycle transitions must also be connected to `MissionStore` before claiming full end-to-end crash recovery.

Every mission should record:
- immutable mission ID and input;
- plan and agent assignments;
- tool calls, timestamps and bounded retry counts;
- evidence/source references;
- approval decisions;
- validation results and final outcome.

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

## Non-goals

- No Telegram bots or Telegram interface.
- No live trading or autonomous financial transactions.
- No unrestricted internet or arbitrary shell access for agents.
- No always-on paid server.
- No wholesale cloning of large frameworks into this repository.
- No claims of autonomy, persistence or security until verified by tests.
