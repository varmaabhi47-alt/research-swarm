# Research Swarm

Autonomous multi-agent research and orchestration platform.

**Principles:** open-source-first integration, zero-cost deployment target, web dashboard only, configurable NVIDIA model access, and explicit approval for sensitive or irreversible actions.

## Project status

The repository contains an upstream integration review, architecture decisions, a Python runtime foundation using LangGraph and NVIDIA's official LangChain integration, and an automated CI workflow. The full multi-agent runtime, durable cross-run storage and dashboard are not yet implemented.

## Start here

- [Proposed architecture](docs/ARCHITECTURE.md)
- [Open-source foundation review](docs/OPEN_SOURCE_STACK.md)
- [Integration decisions](docs/INTEGRATION_DECISIONS.md)
- [NVIDIA model configuration](docs/MODEL_PROVIDER.md)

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

## Development

Python 3.11+ is required.

```bash
python -m pip install -e ".[dev]"
ruff check .
pytest
```

Set NVIDIA_API_KEY as an environment variable or repository secret before running inference. No key is required for the test suite.

## Important deployment note

GitHub Pages is static hosting and GitHub Actions jobs are bounded, quota-limited runs. This setup is not an always-on backend. Any future persistent service or database must pass a free-tier and security review before adoption.

## License

The repository's own license and every upstream dependency's license must be reviewed before redistribution or vendoring. See the open-source review document.
