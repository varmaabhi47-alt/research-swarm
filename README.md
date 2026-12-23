# Research Swarm

Autonomous multi-agent research and orchestration platform.

**Principles:** open-source-first integration, zero-cost deployment target, web dashboard only, configurable NVIDIA model access, durable mission state, and explicit approval for sensitive or irreversible actions.

## Project status

The repository includes a checkpointed LangGraph mission graph, NVIDIA structured-output planner/specialist/synthesizer adapters, a Cloudflare D1 checkpoint adapter, transactional mission lifecycle primitives, and a lease-managed worker that claims queued missions, renews its lease during graph execution, and records terminal outcomes. Offline tests cover the worker lifecycle, lease heartbeat, stale/expired checkpoint-write rejection, and resumption from the last completed LangGraph node after a simulated worker interruption. The lease-fencing SQL is exercised against SQLite in CI; a live Cloudflare D1 recovery smoke test is still required before production use. Live NVIDIA inference has not been validated by CI. Research/tool integrations, coding runtime and dashboard are still under development. This is not production-ready yet.

## Start here

- [Architecture](docs/ARCHITECTURE.md)
- [Open-source foundation review](docs/OPEN_SOURCE_STACK.md)
- [Integration decisions and gates](docs/INTEGRATION_DECISIONS.md)
- [Database schema](docs/DB_SCHEMA.md)
- [Persistence setup](docs/PERSISTENCE.md)
- [NVIDIA model provider](docs/MODEL_PROVIDER.md)

## Scope

- General-purpose specialist ecosystem: research, coding, testing, web research, data analysis, open-source discovery, defensive security, finance research, automation, architecture, critique and creative simulation. See [Specialist ecosystem](docs/SPECIALISTS.md).
- Defensive security, CTFs and explicitly authorized testing only.
- Financial research, quantitative analysis and backtesting; no live trading or movement of money.
- Central mission coordination with specialist collaboration.
- Web dashboard only; no Telegram interface.

## Operating constraints

- Target ₹0 / $0; no automatic paid billing.
- GitHub Pages for the static dashboard and bounded GitHub Actions jobs where practical.
- Never commit API keys or other secrets.
- Prefer established open-source projects; add custom code only for missing integration glue or product-specific behavior.
- Sensitive actions require explicit approval.

## Important deployment note

GitHub Pages is static hosting and GitHub Actions jobs are bounded, quota-limited runs. This setup is not an always-on backend. Cloudflare Free has finite quotas; monitor usage and do not upgrade automatically.

## License

The repository's own license and every upstream dependency's license must be reviewed before redistribution or vendoring. See the open-source review document.


## Isolated worker runtimes

Research Swarm can dispatch every mission assignment into a disposable OpenHands or Browser Use worker. See [Isolated Worker Runtimes](docs/ISOLATED_WORKER_RUNTIMES.md) for the open-source component choices, egress enforcement, D1 lifecycle, runtime configuration, and Docker integration tests.
