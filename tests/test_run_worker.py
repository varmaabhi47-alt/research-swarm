import pytest

from research_swarm import run_worker
from research_swarm.run_worker import main


def test_worker_cli_rejects_more_than_three_missions():
    with pytest.raises(SystemExit) as exc:
        main(["--max-missions", "4"])
    assert exc.value.code == 2


def test_worker_cli_rejects_zero_missions():
    with pytest.raises(SystemExit) as exc:
        main(["--max-missions", "0"])
    assert exc.value.code == 2


def test_worker_cli_fails_batch_when_a_mission_fails(monkeypatch, capsys):
    class FailedWorker:
        def run_once(self):
            return {
                "mission_id": "bad-mission",
                "status": "failed",
                "error": "invalid task",
            }

    monkeypatch.setattr(run_worker, "build_worker", lambda: FailedWorker())
    assert main(["--max-missions", "1"]) == 1
    output = capsys.readouterr().out
    assert '"status": "failed"' in output
    assert '"status": "batch_failed"' in output


def test_worker_cli_succeeds_only_when_mission_completes(monkeypatch, capsys):
    class CompletedWorker:
        def run_once(self):
            return {"mission_id": "good-mission", "status": "completed"}

    monkeypatch.setattr(run_worker, "build_worker", lambda: CompletedWorker())
    assert main(["--max-missions", "1"]) == 0
    assert '"status": "batch_finished"' in capsys.readouterr().out
