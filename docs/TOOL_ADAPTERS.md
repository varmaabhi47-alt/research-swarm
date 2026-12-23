# Tool adapters and execution boundaries

## Current implementation

Research Swarm uses an explicit runtime tool registry. Specialist prompts do not grant capabilities; tool_policy.py determines which tools are passed to each agent.

The first adapter is fetch_public_page, a read-only HTTPS retrieval tool for the research, web-research, open-source-discovery, and systems-architect roles. It:

- permits HTTPS only, with the standard port;
- rejects local/private/reserved IP destinations and credentials in URLs;
- revalidates every redirect and caps redirects at three;
- disables environment proxy inheritance;
- caps response size at 2 MiB and request time at 12 seconds;
- extracts HTML/plain text only and caps returned text at 12,000 characters;
- never submits forms, authenticates, clicks, executes JavaScript, or downloads files.

This is a public-page fetcher, not an interactive browser. DNS validation is a best-effort SSRF defense; it is not a substitute for an egress firewall or isolated network namespace. Do not expose it to untrusted multi-tenant workloads without network-level controls.

## Open-source choices

- Deep Agents (MIT): optional specialist harness while LangGraph remains the durable mission coordinator. Its tools argument supports application tools; its filesystem middleware can be replaced with a read-only allowlist.
- Trafilatura (Apache-2.0 from v1.8.0 onward): mature HTML article/text extraction. Pin the v2.x range; do not vendor its code.
- OpenHands Software Agent SDK (MIT): strong candidate for isolated coding workspaces, but current SDK metadata requires Python 3.12+, while core CI is Python 3.11. Defer in-process integration until a separately isolated Python 3.12 worker exists.
- Browser Use (MIT): candidate for interactive browser automation. Its current package brings a browser harness, model integrations and an MCP dependency; do not add it to the core runtime until browser isolation, domain/action policies, download controls, and prompt-injection handling are tested.
- MCP Python SDK: standardized server/client protocol, but connecting arbitrary MCP servers is itself a supply-chain and permission boundary. Defer remote MCP server connections until each server has an audited manifest and role allowlist.

## Not yet implemented

- Interactive browser navigation or page actions.
- Repository checkout/worktree access for coding agents.
- Shell execution or test-running by agents.
- Arbitrary MCP server connections.
- Any write, publish, message, financial, production, or security-testing action.

The next safe sequence is: add an isolated ephemeral workspace runner; add OpenHands in a Python 3.12 worker or equivalent sandbox; add Browser Use only behind a separate browser worker; then add MCP server connections one reviewed server at a time. GitHub Actions and GitHub Pages remain bounded/static and are not an always-on worker.
