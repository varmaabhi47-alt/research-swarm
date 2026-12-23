import pytest

from research_swarm.run_worker import main


def test_worker_cli_rejects_more_than_three_missions():
    with pytest.raises(SystemExit) as exc:
        main(["--max-missions", "4"])
    assert exc.value.code == 2


def test_worker_cli_rejects_zero_missions():
    with pytest.raises(SystemExit) as exc:
        main(["--max-missions", "0"])
    assert exc.value.code == 2
