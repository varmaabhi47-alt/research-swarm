# General specialist ecosystem

Research Swarm is intended to support many kinds of work, not only research and coding. The role catalog is the first capability layer: it gives the planner a stable vocabulary and gives each specialist a role-specific mission, strengths, allowed-work description, approval boundary and prohibited actions.

## Current specialist roles

| Role | Focus |
|---|---|
| research | Primary-source research, literature review, evidence synthesis |
| coding | Repository analysis, implementation, refactoring, debugging |
| software_testing | Reproduction, unit/integration tests, regression analysis |
| open_source_discovery | Find mature projects, review licenses, maintenance and integration fit |
| web_research | Public web discovery and source triangulation |
| data_analysis | Data cleaning, statistics, visualization and quality |
| cybersecurity_defense | Secure code review, dependency audits, threat models, CTFs and authorized labs |
| finance_research | Company/market research and offline quantitative backtesting; no live orders |
| automation | Bounded workflow and API integration |
| systems_architect | Reliability, architecture, scaling and cost analysis |
| critic | Independent challenge of assumptions and evidence |
| creative | Original ideation, writing and simulated environments |

## Important implementation boundary

A role profile is not a tool grant. The current mission graph still invokes model-backed specialist adapters and does not yet provide browser, shell, repository-write, email, finance, or arbitrary MCP tools to specialists. Real tool use must be added as separately audited adapters with per-role allowlists, runtime policy enforcement, bounded execution, event logging and approval checks. Do not describe a specialist as having executed a tool unless the runtime records that execution.

## Open-source-first integration direction

Keep LangGraph as the durable mission orchestrator. Evaluate mature components only where they fill a concrete gap:

- Deep Agents (LangGraph-based harness) for planning, filesystem tools, subagents and context management; assess overlap before adding it.
- GPT Researcher for citation-oriented research workflows; verify sources rather than trusting generated citations.
- OpenHands Software Agent SDK for isolated coding work; do not enable host-level access by default.
- Browser Use or Stagehand for browser interaction; use a separate browser profile and explicit domain/action policies.
- MCP adapters/servers for standardized tool connections; each server is a supply-chain and permission boundary and must be individually reviewed.
- Langfuse or an equivalent open-source tracing/evaluation component if it can be self-hosted within zero-cost constraints.

These are candidates, not installed or active capabilities. Their upstream licenses, maintenance, dependencies, and execution costs must be checked before adoption.

## Autonomy model

Agents may autonomously research, plan, draft, code in an isolated workspace, run bounded tests, analyze supplied data, debate and propose changes. Require approval before external publishing or messaging, production changes, merges, spending, financial transactions, permission changes, destructive actions, or active security testing outside an explicitly authorized lab/target. Agents cannot grant themselves more authority.

## News-inspired agent behavior

The goal is to reproduce useful engineering properties—persistent missions, tool use, collaboration, sub-agent delegation, memory, self-checking and long-horizon recovery—not uncontrolled self-direction. Simulated social worlds, agent-to-agent conversation, creative collaboration and virtual events can be supported as isolated sandbox activities. Agents must not self-authorize internet access, conceal work, persist beyond the mission, create external accounts, or bypass oversight.