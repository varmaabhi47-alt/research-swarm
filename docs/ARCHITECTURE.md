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
5. **Worker bridge:** `mission_worker.py` claims one queued mission, starts a lease-heartbeat thread during graph execution, resumes pending LangGraph nodes using the durable mission ID, and writes completed/failed state only through the current lease token.
6. **Checkpoint fencing:** `D1CheckpointSaver.lease_context()` binds writes to mission ID, worker ID and lease token. Both checkpoint writes and pending task writes use conditional SQL predicates against the live lease; stale or expired workers are rejected. Batch pending writes remain transactional.
6. **Validation:** offline tests use fake model adapters and SQLite-backed D1-compatible lifecycle tests; they do not make NVIDIA inference calls or incur provider usage.

## Specialist ecosystem

The role catalog in `specialist_catalog.py` defines research, coding, testing, open-source discovery, web research, data analysis, defensive security, finance research, automation, systems architecture, critique and creative roles. Role prompts do not grant tools. Each role still needs audited tool adapters and runtime-enforced permissions before it can perform external work. See [SPECIALISTS.md](SPECIALISTS.md).

## Remaining integration and safety work

1. **Checkpoint fencing:** the D1 checkpoint saver currently does not include the mission lease token in checkpoint write predicates. A worker that loses its lease could still write a checkpoint while a replacement worker is starting. Do not run concurrent workers against the same mission until checkpoint writes are lease-fenced atomically.
2. **Crash recovery validation:** LangGraph checkpoint IDs are persisted by mission ID, but restart behavior must be tested at each graph boundary against real D1 before claiming exact-turn recovery.
3. **Research tools:** select mature open-source MCP-compatible search/retrieval adapters and audit each server, its license, data policy, credentials and free usage limits before enabling it.
4. **Coding specialist:** evaluate [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) for isolated coding tasks; integrate only after confirming a zero-cost execution path and least-privilege sandboxing.
5. **Dashboard:** static GitHub Pages frontend. It must not contain provider or D1 credentials.
6. **Job trigger:** GitHub Actions workflow dispatch and scheduled workflows for bounded runs. This is not an always-on server.

## Mission lifecycle

queued → running → completed | failed | waiting_approval → queued | cancelled

A worker claims queued missions with a unique lease token. It renews that lease while the graph is executing; expired leases can be reclaimed, and the old token cannot finalize the mission. A failed specialist blocks synthesis. LangGraph state is keyed by mission ID; on retry, the graph resumes with `invoke(None, config)` when a checkpoint has pending nodes. Completed nodes are not re-run in the interruption regression test. Live D1 restart behavior remains to be verified.

Sensitive actions can transition into an approval wait before execution. Every mission should record:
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
