# Open-source foundation review

**Status:** initial shortlist; integration is not yet approved.  
**Policy:** reuse maintained open-source projects wherever practical. Do not recreate an existing capability unless the candidate fails a documented requirement.

## Candidate decisions

| Capability | Candidate | Current decision | License / caveat |
|---|---|---|---|
| Stateful multi-agent orchestration | [LangGraph](https://github.com/langchain-ai/langgraph) | Primary orchestration candidate | MIT. Supports persistent checkpoints, durable execution, streaming and human approval. Validate the free self-hosted persistence path before adoption. |
| Coding agent runtime | [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) | Integrate as a specialist runtime, not as the whole platform | Inspect the SDK's current component licenses and runtime requirements before pinning. Ephemeral workspaces may need infrastructure beyond GitHub Pages/Actions. |
| Tool interoperability | [Model Context Protocol](https://github.com/modelcontextprotocol/modelcontextprotocol) | Adopt the protocol and compatible existing servers | Specification repository is MIT; each server/tool has its own license, security posture and terms. Audit each integration separately. |
| Finance research | [FinRobot](https://github.com/AI4Finance-Foundation/FinRobot) | Candidate finance specialist | Apache-2.0. Its NOTICE identifies third-party dependencies and a commercial Financial Modeling Prep API; do not assume every example runs for free. |
| Authorized security testing | [Strix](https://github.com/Strixgov/strix) | Conditional; use only the clearly MIT-licensed trust primitives unless separately cleared | Repository has a mixed licensing boundary: some MCP runtime packages are Elastic License 2.0 and governed egress is proprietary. Do not treat the whole repo as MIT. |

## Important constraints

- A permissive code license does not make hosted services, model inference, data feeds, or compute free.
- GitHub Pages is a static frontend host; it cannot run a persistent Python agent server.
- GitHub Actions is suitable for bounded jobs and scheduled workflows, not a guaranteed always-on agent process. Respect account quotas and runner limits.
- No secrets in browser code, committed files, logs, artifacts, or public workflow output.
- No live trading, money movement, production changes, or security testing outside an explicitly authorized target without explicit user approval.
- Keep provider adapters replaceable. NVIDIA API credentials must be supplied through repository secrets; never hardcode credentials.
- Record exact upstream commit/tag, license, dependency tree, and local modifications for every vendored or adapted project.

## Next validation gates

1. Inspect OpenHands SDK license files, supported model interfaces, workspace isolation and server deployment costs.
2. Verify LangGraph checkpoint backend options and whether the chosen backend fits the zero-cost deployment constraint.
3. Audit candidate MCP servers individually; do not install arbitrary community servers by default.
4. Inspect FinRobot's current code, dependencies, data providers and reproducibility before integrating any finance workflow.
5. Compare security-agent alternatives and verify target authorization controls, isolation, and licensing.
6. Build a capability-to-repository map before writing replacement code.

## Sources checked

- LangGraph README and license: https://github.com/langchain-ai/langgraph
- LangGraph checkpoint package: https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint
- OpenHands Software Agent SDK: https://github.com/OpenHands/software-agent-sdk
- MCP specification and documentation: https://github.com/modelcontextprotocol/modelcontextprotocol
- FinRobot README, LICENSE and NOTICE: https://github.com/AI4Finance-Foundation/FinRobot
- Strix README and licensing boundary: https://github.com/Strixgov/strix
