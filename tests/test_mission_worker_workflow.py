"""Regression tests for the GitHub Actions mission-worker credential handoff."""

from pathlib import Path


WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "mission-worker.yml"


def test_unprivileged_coordinator_receives_required_runtime_environment():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    process_step = workflow.split(
        "      - name: Process bounded mission batch behind enforced model and D1 egress",
        1,
    )[1]

    assert "sudo -u rs-coordinator env" in process_step
    assert "sudo -E" not in process_step
    for variable in (
        "NVIDIA_API_KEY",
        "CLOUDFLARE_API_TOKEN",
        "CLOUDFLARE_ACCOUNT_ID",
        "D1_DATABASE_ID",
        "OPENHANDS_API_KEY",
        "OPENHANDS_MODEL",
        "OPENHANDS_BASE_URL",
        "NVIDIA_BASE_URL",
        "RS_WORKER_MODE",
        "RS_WORKSPACE_ROOT",
        "RS_SQUID_IMAGE",
        "OPENHANDS_AGENT_SERVER_IMAGE",
        "RS_BROWSER_WORKER_IMAGE",
        "PYTHONUNBUFFERED",
    ):
        assert f'{variable}="${variable}"' in process_step
