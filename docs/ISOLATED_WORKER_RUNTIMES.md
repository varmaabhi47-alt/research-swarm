# Isolated worker runtimes

Research Swarm uses established open-source runtimes and keeps custom code to orchestration, policy, lifecycle, and persistence glue.

## Runtime selection

The LangGraph planner must choose a runtime for every assignment when `RS_WORKER_MODE=isolated`:

- `openhands`: one OpenHands SDK `Conversation` backed by its official `DockerWorkspace` and Agent Server container.
- `browser_use`: one disposable Browser Use worker container, with Chromium launched by Playwright and attached to Browser Use over CDP.

The graph rejects missing or unsupported runtime selections. It does not silently call the local specialist adapter in isolated mode. Browser assignments must also include a start URL and an explicit `allowed_domains` list.

## Open-source components

| Component | Role | Project |
|---|---|---|
| LangGraph | Mission graph, checkpoints and assignment orchestration | [LangGraph](https://github.com/langchain-ai/langgraph) |
| OpenHands SDK / Agent Server | Coding agent and disposable Docker workspace | [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) |
| Browser Use | Browser agent and browser action loop | [Browser Use](https://github.com/browser-use/browser-use) |
| Playwright | Launch Chromium with an explicit proxy and expose CDP | [Playwright](https://github.com/microsoft/playwright) |
| Squid | Domain/IP allowlist proxy | [Squid](https://github.com/squid-cache/squid) |
| Docker Engine | Disposable containers and isolated bridge networks | [Moby](https://github.com/moby/moby) |

We do not reimplement these frameworks. Research Swarm owns only the dispatcher, Docker policy, Squid configuration, event forwarding, and lease-aware cleanup.

## Egress enforcement

Browser Use workers are attached to a per-assignment Docker bridge created with `internal=true` and IPv6 disabled. A Squid gateway is the only container on that network with a second, external bridge connection. The browser worker has no direct route to the Internet.

The trusted host also installs two scoped iptables rules for the worker bridge:

1. `INPUT`: allow only established return traffic for host-initiated connections (needed for the OpenHands Agent Server API), then deny new worker-subnet connections to host services.
2. `DOCKER-USER`: deny forwarded traffic from the worker subnet to destinations outside that subnet.

Squid then permits only the assignment's exact allowed domains and the configured model API host. It denies private, loopback, link-local, carrier-grade NAT, reserved, and IPv6 local destinations after name resolution. This prevents a permitted hostname from being used to reach a private address through DNS rebinding. The browser's own domain restrictions are an additional navigation guard, not the network security boundary.

OpenHands Agent Server workspaces use a separate per-assignment internal-only Docker network with the same host/forwarding firewall rules. A Squid gateway is attached to that network and allows only the configured HTTPS model API hostname. The SDK's upstream DockerWorkspace remains responsible for the remote Agent Server lifecycle; a narrow adapter adds read-only-rootfs, dropped capabilities, no-new-privileges, resource limits, and proxy-only environment settings. Coding commands therefore have no direct Internet route and can reach only the explicitly allowlisted model endpoint through Squid.

**Fail closed:** isolated dispatch requires Linux Docker Engine, the `iptables` executable, the Docker `DOCKER-USER` chain, and root or passwordless sudo for narrowly scoped firewall rules. If the host cannot install these rules, the gateway does not start. Do not run this mode on a host where Docker firewall policy is unavailable.

## Lifecycle and D1

- The mission worker binds the active D1 lease to the dispatcher before graph execution.
- Browser worker stdout progress records are streamed while the container is running and persisted through the supervisor.
- OpenHands SDK Conversation callbacks are persisted through the same lease-fenced D1 event path. Its Agent Server runs on an internal network and receives a proxy URL whose Squid ACL permits only the configured model endpoint.
- Start, progress, completion, timeout, failure, and cleanup events are recorded. Worker log tails are returned to the local dispatcher but are not copied into D1 events.
- Event messages redact common provider/API-key and bearer-token formats.
- On worker startup, the supervisor reconciles containers and internal networks against the current D1 lease. It also removes stale host firewall rules for abandoned networks.

A lost or expired lease prevents the old worker from committing mission results. A replacement worker can remove its abandoned Docker resources.

## Running isolated missions

The scheduled `.github/workflows/mission-worker.yml` workflow sets `RS_WORKER_MODE=isolated`, builds the Browser Use image, and resolves immutable digests for the Browser Use, Squid, and OpenHands Agent Server images. It requires the existing D1 and NVIDIA credentials.

Optional repository variables:

- `OPENHANDS_MODEL`: OpenAI-compatible model name for OpenHands and Browser Use. If unset, Research Swarm uses `NVIDIA_MODEL` or its NVIDIA default.
- `OPENHANDS_BASE_URL`: OpenHands model endpoint. If unset, `NVIDIA_BASE_URL` or the NVIDIA NIM endpoint is used.
- `NVIDIA_BASE_URL`: NVIDIA-compatible API base URL; default is `https://integrate.api.nvidia.com/v1`.

The model credential is read from `OPENHANDS_API_KEY` or `NVIDIA_API_KEY`. Infrastructure credentials (D1/Cloudflare, GitHub, AWS, SSH) are never passed to worker containers.

For a separate Linux Docker host, build `Dockerfile.browser-worker`, pull the official Squid and OpenHands Agent Server images, resolve each to a digest, and supply:

- `RS_WORKER_MODE=isolated`
- `RS_BROWSER_WORKER_IMAGE`
- `RS_SQUID_IMAGE`
- `OPENHANDS_AGENT_SERVER_IMAGE`
- `NVIDIA_API_KEY` and the D1 connection settings

Do not replace immutable digests with mutable tags in a deployed dispatcher.

## Validation

The CI suite includes:

- Real Docker command execution, timeout cleanup, and orphan recovery.
- Real OpenHands DockerWorkspace command execution and network isolation.
- A Browser Use worker image build and import smoke test.
- Real Squid/worker network tests for direct Internet bypass, host-service bypass, disallowed domains, private IP destinations, and DNS rebinding.
- A real Chromium test proving Playwright routes browser traffic through Squid.
- OpenHands callback tests proving lifecycle events are written under the active D1 lease.

These tests run on disposable GitHub-hosted Linux runners. Do not point integration tests at a personal Docker host or production daemon.
