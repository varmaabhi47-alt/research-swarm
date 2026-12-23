# Open-source foundation review

**Status:** upstream audit completed for the first shortlist; integration decisions are recorded separately.  
**Policy:** reuse maintained open-source projects wherever practical. Do not recreate a capability unless a candidate fails a documented requirement.

## Audited candidates

| Capability | Upstream | Verified license | Decision | Important caveat |
|---|---|---|---|---|
| Stateful orchestration | [LangGraph](https://github.com/langchain-ai/langgraph) | MIT | **Adopt as orchestration foundation** | Python package currently requires Python 3.11+. The core library is not a hosted backend or database. Select and test durable checkpoint storage separately. |
| Coding agent | [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) | MIT (SDK repository) | **Adopt as optional coding specialist** | Real execution requires a workspace. Its Agent Server supports ephemeral Docker/Kubernetes workspaces; GitHub Actions runners are finite and not a persistent workspace service. Validate NVIDIA-compatible model configuration in a real run. |
| Tool interoperability | [Model Context Protocol](https://github.com/modelcontextprotocol/modelcontextprotocol) | Licensing transition: new code/spec contributions Apache-2.0; documentation excluding specs CC-BY-4.0; some older contributions remain MIT | **Adopt protocol; audit each SDK/server** | Do not label all historical MCP code MIT. A connected MCP server can execute code and access resources available to its process. |
| Finance research | [FinRobot](https://github.com/AI4Finance-Foundation/FinRobot) | Apache-2.0 | **Reuse selected finance workflows after provider audit** | Its NOTICE lists Financial Modeling Prep API as commercial. Replace or disable paid data paths; do not assume the complete sample stack is free. |
| Authorized security testing | [Strix](https://github.com/usestrix/strix) | Apache-2.0 (root LICENSE and package metadata) | **Conditional specialist, not part of default CI** | Current package metadata requires Python 3.12+ and includes Docker, model/provider integrations and a large dependency set. Run only against explicitly authorized targets in an isolated environment. |

## Corrections to the preliminary shortlist

- **Strix:** the root LICENSE and package metadata identify the project as Apache-2.0. The earlier preliminary note describing a mixed-license boundary was not supported by the root license evidence and is superseded here. Always re-check individual bundled components and external services before redistribution or use.
- **MCP:** its repository LICENSE describes an ongoing transition. License conclusions must be made per contribution/package, not by assuming one license covers all historical code.
- **OpenHands:** the SDK repository LICENSE is MIT. This does not mean OpenHands Cloud, hosted sandboxes, or other hosted services are free or open source under the same terms.

## Verified technical constraints

- LangGraph's current package metadata requires Python 3.11+ and declares MIT. Its core dependencies include langchain-core, checkpoint interfaces, SDK/prebuilt packages, xxhash, and pydantic.
- LangGraph checkpoints preserve graph state and successful node writes, supporting recovery after another node fails. Durable recovery still depends on a persistent checkpointer backend and correct idempotency for side effects.
- OpenHands SDK exposes Python, TypeScript and REST interfaces. Its workspaces can use a local machine or ephemeral Docker/Kubernetes environments.
- OpenHands documents local/OpenAI-compatible model endpoints and LiteLLM-compatible providers. NVIDIA compatibility must be validated against the exact NVIDIA endpoint/model configuration, not assumed from provider labels.
- MCP security guidance calls out arbitrary code execution, data exfiltration, confused-deputy risks, token audience validation and the need for consent and sandboxing.
- FinRobot's NOTICE explicitly identifies a commercial Financial Modeling Prep API integration.
- Strix package metadata specifies Python 3.12+, Docker-related dependencies, and model-provider dependencies. This is not a zero-compute solution.

## Zero-cost and security rules

- A permissive code license does not make hosted services, model inference, data feeds, or compute free.
- GitHub Pages is static frontend hosting; it cannot run a persistent Python agent server.
- GitHub Actions is suitable for bounded jobs and scheduled workflows, not a guaranteed always-on agent process. Respect quotas and runner limits.
- No secrets in browser code, committed files, logs, public artifacts, or generated reports.
- No live trading, money movement, production changes, or security testing outside an explicitly authorized target without explicit approval.
- Keep model/provider adapters replaceable. NVIDIA credentials must be supplied through repository secrets; never hardcode them.
- Record exact upstream commit/tag, license, dependency tree, and local modifications for every vendored or adapted project.

## Sources

- LangGraph package metadata: https://github.com/langchain-ai/langgraph/blob/main/libs/langgraph/pyproject.toml
- LangGraph persistence: https://docs.langchain.com/oss/python/langgraph/persistence
- OpenHands SDK and license: https://github.com/OpenHands/software-agent-sdk
- OpenHands model configuration: https://docs.openhands.dev/openhands/usage/llms/llms
- MCP licensing: https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/LICENSE
- MCP security best practices: https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices
- FinRobot license and NOTICE: https://github.com/AI4Finance-Foundation/FinRobot
- Strix package metadata and license: https://github.com/usestrix/strix/blob/main/pyproject.toml
