# Research Swarm

Autonomous multi-agent research and orchestration platform.

**Principles:** open-source-first integration, zero-cost deployment target, web dashboard only, configurable NVIDIA model access, durable mission state, and explicit approval for sensitive or irreversible actions.

## Project status

The repository now has a minimal Python runtime foundation, an official NVIDIA model adapter, a dedicated Supabase Postgres database, private mission metadata tables, and an integration for LangGraph's official PostgreSQL checkpointer. The full agent runtime, dashboard and end-to-end mission lifecycle are still under development; do not treat this as a production-ready autonomous system yet.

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

GitHub Pages is static hosting and GitHub Actions jobs are bounded, quota-limited runs. This setup is not an always-on backend. Supabase Free also has finite quotas and inactivity pause behavior. See the persistence guide before enabling a live database workflow.

## License

The repository's own license and every upstream dependency's license must be reviewed before redistribution or vendoring. See the open-source review document.
