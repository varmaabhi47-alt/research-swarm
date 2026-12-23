# Research Swarm

Autonomous multi-agent research and orchestration platform.

**Principles:** open-source-first integration, zero-cost deployment target, web dashboard only, configurable NVIDIA model access, durable mission state, and explicit approval for sensitive or irreversible actions.

## Project status

The repository now includes a first checkpointed LangGraph mission orchestration core, an official NVIDIA model adapter, a Cloudflare D1 LangGraph checkpoint adapter, and transactional mission primitives for queue claims, lease fencing, approvals, ordered events and external-effect idempotency. The mission graph accepts replaceable planner/specialist/synthesizer adapters and validates specialist registration and execution outcomes. The full production agent runtime, external tool gateway, dashboard and end-to-end lifecycle are still under development; this is not production-ready yet.

## Start here

- [Proposed architecture](docs/ARCHITECTURE.md)
- [Open-source foundation review](docs/OPEN_SOURCE_STACK.md)
- [Integration decisions and gates](docs/INTEGRATION_DECISIONS.md)
- [Database schema](docs/DB_SCHEMA.md)
- [Persistence setup](docs/PERSISTENCE.md)
- [NVIDIA model provider](docs/MODEL_PROVIDER.md)

## Scope

- General research, coding assistance, automation and open-source discovery.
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
