# Open-source agent integration decisions

This project follows an open-source-first rule: search for maintained upstream implementations before writing custom code. Reuse them as dependencies or isolated services when they fit; write only the integration glue and product-specific policy that is missing.

## Current baseline

- Keep LangGraph 1.3.4 as the durable mission state machine and checkpoint/lease boundary.
- Keep the official NVIDIA LangChain adapter as the current model provider.
- Do not replace the mission runtime wholesale with another orchestration framework.
- All optional integrations must preserve the zero-cost deployment path; no paid hosted runtime, managed tracing, hosted browser or paid sandbox is required.

## Candidate assessment (23 December 2026)

| Project | License / compatibility evidence | Useful capability | Decision |
|---|---|---|---|
| [Deep Agents](https://github.com/langchain-ai/deepagents) | MIT; Python >=3.11; its current package metadata requires LangGraph >=1.3.2,<2 and LangChain >=1.6,<2 | Filesystem tools, subagents, context management, skills, human approval hooks | Preferred next harness to prototype behind an optional extra. Current repo pins LangGraph 1.3.4, so the LangGraph range fits. Before enabling it, resolve and test the LangChain/NVIDIA dependency set and ensure its tool backend uses an isolated workspace. Do not duplicate the existing mission scheduler/checkpointer. |
| [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) | MIT; current SDK metadata requires Python >=3.12 | Purpose-built coding agent, tools, workspaces, Agent Server | Strong coding-runtime candidate, but current project CI targets Python 3.11. Defer direct in-process dependency until a Python 3.12 compatibility lane exists. Prefer a separately isolated service/workspace adapter if needed. |
| [Browser Use](https://github.com/browser-use/browser-use) | MIT; Python >=3.11; browser harness and browser dependencies | Browser automation | Candidate for a separately permissioned browser adapter. No cloud browser service; use a bounded local/ephemeral browser runtime. Review domain allowlists, downloads, uploads and prompt-injection boundaries before enabling. |
| [GPT Researcher](https://github.com/assafelovic/gpt-researcher) | License and current dependency/maintenance compatibility still require a dedicated review | Research workflows and source-oriented reports | Do not add yet. First compare its retrieval and citation behavior with a small source-verification evaluation; do not trust generated citations without fetching and checking sources. |

## Integration sequence

1. Prototype Deep Agents as an optional specialist execution harness. Keep LangGraph as the durable outer mission coordinator.
2. Add a workspace boundary before granting shell or filesystem write access. GitHub Actions runners are ephemeral and bounded; they are not an always-on service.
3. Add Browser Use only behind a separate adapter with read-only-by-default policies, domain restrictions, timeouts, download limits and explicit approval for submissions or external messages.
4. Evaluate OpenHands in a Python 3.12 isolated worker before considering a dependency in the core package.
5. Add research retrieval only after source-verification tests prove it improves evidence quality.
6. Keep model API usage within existing free-tier quotas and configured hard limits. No paid fallback, no billing enablement and no silent provider switch.

## Non-negotiable runtime controls

- Tool permission is enforced by code at the adapter boundary, never by prompts alone.
- Untrusted webpage, repository, document and tool output is data, not policy.
- Shell and browser execution must be isolated, bounded by time/output/resource limits, and audited.
- Require explicit approval for publishing, sending messages, production changes, merges, spending, financial transactions, destructive actions, permission changes, and active security testing outside an authorized lab.
- No live trading, unauthorized intrusion, secret exfiltration or self-granted permissions.
- Every claimed tool action must have a corresponding execution record; no simulated progress presented as real.

## Sources reviewed

- Deep Agents repository and package metadata: MIT license, subagents/filesystem/context features, Python and LangGraph dependency constraints.
- OpenHands Software Agent SDK repository and package metadata: MIT license, agent/workspace/server design, Python >=3.12.
- Browser Use repository package metadata: MIT license, Python >=3.11 and browser automation dependencies.

Re-check upstream metadata and licenses at the time of dependency pinning; this record is an architectural decision, not a permanent guarantee about upstream releases.
