# Isolated coding and browser runtimes

## Architecture

The Python 3.11 LangGraph coordinator remains the durable mission owner. It
dispatches bounded work to two separate, disposable Python 3.12+ workers:

1. **Coding worker:** OpenHands Software Agent SDK with terminal and file-editor
   tools. It receives one disposable repository checkout, can edit files and run
   approved tests, and returns a patch/report. It must not receive the host
   filesystem, D1 credentials, GitHub write credentials, or deployment secrets.
2. **Browser worker:** Browser Use with local Chromium, in a different container
   and profile. It receives an explicit HTTPS domain allowlist and returns
   extracted results/screenshots. It never mounts the coding checkout or its
   credentials.

The workers are separate processes/containers and are never given access to the
coordinator's Docker socket. The runtime adapter functions in this repository
construct agents only; a trusted worker supervisor must provision and destroy
the actual isolated containers. The adapters are not yet wired into mission
dispatch, and CI validates packaging and policy rather than live end-to-end
worker execution.

## Open-source components

- OpenHands Software Agent SDK and tools: MIT; current SDK requires Python 3.12+.
  Its Docker Agent Server supports disposable workspaces. See
  https://github.com/OpenHands/software-agent-sdk and
  https://docs.openhands.dev/sdk/guides/agent-server/docker-sandbox.
- Browser Use: MIT; local Chromium mode avoids its paid cloud browser. Pin the
  browser worker dependency exactly and run it separately. See
  https://github.com/browser-use/browser-use and
  https://docs.browser-use.com/open-source/advanced.

The coordinator does not install either runtime. Keep their dependency trees,
browser binaries, and Python versions out of core CI.

## Required sandbox settings

A deployment supervisor must enforce all of the following before enabling a
worker:

- disposable, non-root container; read-only root filesystem;
- only the assigned workspace mounted read-write for coding;
- no host Docker socket, host home directory, SSH agent, or cloud metadata;
- CPU, memory, process-count, disk, and wall-clock limits;
- no network for coding by default; tests needing network use an explicit
  reviewed network profile;
- browser egress firewall allowlist in addition to Browser Use's domain guard;
- no cookies, authenticated profiles, or long-lived browser state by default;
- short-lived model credential only; never pass D1/GitHub/deployment secrets;
- capture tool calls, command output, changed-file manifest, and final diff;
- destroy the container and browser profile after each mission.

Browser Use's allowed-domain feature is a navigation guard, not an egress
firewall. Do not treat it as protection against DNS rebinding or browser
subresource requests. The browser worker needs network-level egress enforcement.

## Approval boundary

Agents may edit their disposable checkout and run tests there. Returning a patch
does not merge or publish it. Human approval is required for publishing, merging,
deployment, external messages, form submission, purchases, account changes,
permission changes, remote deletion, and active external security testing.
The runtime must not turn a prompt into a capability grant.

## Cost and deployment

Both projects are open source and can run locally in containers. No Browser Use
Cloud, OpenHands Cloud, paid proxy, or paid hosted sandbox is required. GitHub
Actions can provide bounded ephemeral Linux jobs for tests, but it is not an
always-on mission worker and does not provide a persistent interactive browser.
A production interactive worker needs a separately operated host or on-demand
container platform; do not silently provision paid infrastructure.
