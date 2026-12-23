# Isolated runtime supervisor

## What is implemented

`DockerWorkerSupervisor` is the trusted-host control plane for disposable
workers. It accepts a typed `WorkerSpec`, validates the assignment, provisions
a Docker container with resource and privilege restrictions, records lifecycle
events in `swarm_mission_events`, relays OpenHands Agent Server WebSocket
events, and stops/removes the container and anonymous volumes.

Install the supervisor only on a trusted host:

```bash
pip install -e '.[runtime-supervisor]'
```

The optional dependency is intentionally separate from the Python 3.11
coordinator's core install. The Docker daemon socket is a high-privilege
capability: only the supervisor process may access it. Never mount it inside a
worker.

## Worker contracts

### Coding

- Requires an existing, dedicated workspace directory for one assignment.
- Uses `network_mode="none"`.
- Mounts only that workspace at `/workspace`.
- Requires an immutable image reference pinned with `@sha256:`.
- Uses non-root UID/GID, read-only root filesystem, dropped Linux capabilities,
  no-new-privileges, bounded memory/CPU/PIDs, and a bounded runtime.
- The worker receives only explicitly passed short-lived model credentials.
  D1, Cloudflare, GitHub, SSH, cloud-provider and deployment credentials are
  rejected by the supervisor.

The trusted host must create the workspace from a clean checkout and remove it
after collecting a reviewed patch. The supervisor does not automatically
checkout a repository, create branches, or publish commits.

### Browser

- Runs in a different container from coding.
- Cannot mount or access the coding workspace.
- Requires a named Docker network configured out-of-band with an actual
  outbound firewall/egress policy. The supervisor refuses to use Docker's
  default bridge as a substitute.
- Browser Use's domain allowlist is a second guard, not an egress firewall.
  Network policy must block private/link-local/metadata destinations and all
  unapproved egress, including subresources and redirects.

The repository does not yet provision or configure that network firewall.
An operator must create and audit it before enabling browser workers.

## Activity stream

OpenHands Agent Server events are received from its conversation WebSocket and
written as ordered mission events. Browser workers can forward structured step
events through `record_event`; do not treat page text or model-generated event
fields as trusted identity or control instructions. The supervisor assigns
mission, assignment, and worker identity.

The dashboard can consume the existing durable mission event feed. This change
does not add a hosted WebSocket gateway or an always-on event relay; those
require a running supervisor host and a separately deployed dashboard API.

## Recovery and limitations

The D1 mission lease remains the authority for who may execute a mission.
`reconcile_orphans()` lists managed containers and retains one only when
the D1 mission is still running, its lease is unexpired, and its lease-owner
and SHA-256 token fingerprint match the container labels. Stale or unverifiable
containers are stopped and removed. The raw lease token is never placed in a
Docker label. Event writes can also be fenced against the current live lease.
Do not start a second worker merely because a container heartbeat is late.

The current supervisor provides bounded container lifecycle, lease-fenced
event persistence, and orphan reconciliation primitives. It does not yet
automatically dispatch a LangGraph assignment into an OpenHands conversation
or stream Browser Use's internal step callbacks. Those end-to-end adapters
require a live Docker host and an audited egress policy for integration testing.
The CI job uses a fake Docker client and proves policy/lifecycle behavior, not
that Docker is available in GitHub Actions.

GitHub Pages is static and GitHub Actions is bounded. Neither is an always-on
Docker worker host. No cloud host, paid sandbox, or billing plan is provisioned
by this code.
