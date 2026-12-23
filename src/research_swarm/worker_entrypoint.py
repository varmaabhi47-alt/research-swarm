"""Minimal Browser Use worker process entrypoint for disposable Docker images."""
from __future__ import annotations

import json
import os
import sys
import traceback

from research_swarm.browser_runtime import run_browser_task


def main() -> int:
    try:
        payload = json.loads(os.environ["RS_WORKER_PAYLOAD"])
        if not isinstance(payload, dict):
            raise ValueError("Worker payload must be a JSON object")
        task = payload["task"]
        start_url = payload["start_url"]
        domains = tuple(payload["allowed_domains"])
        if (
            not isinstance(task, str)
            or not isinstance(start_url, str)
            or not domains
            or any(not isinstance(domain, str) for domain in domains)
        ):
            raise ValueError("Invalid browser worker payload")
        result = run_browser_task(task, start_url, domains)
        print("RESEARCH_SWARM_RESULT:" + json.dumps({"result": result}), flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001 - report failure to trusted supervisor
        print("RESEARCH_SWARM_EVENT:" + json.dumps({
            "kind": "worker_failed",
            "message": f"{type(exc).__name__}: {str(exc)[:800]}",
        }), flush=True)
        traceback.print_exc(file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
