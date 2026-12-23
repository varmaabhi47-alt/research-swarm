import logging

from research_swarm.browser_runtime import _ProgressHandler
from research_swarm.runtime_supervisor import DockerWorkerSupervisor


class Store:
    def __init__(self):
        self.events = []

    def append_event(self, mission_id, event_type, payload, **lease):
        self.events.append((mission_id, event_type, payload, lease))
        return {"mission_id": mission_id}


class LogContainer:
    id = "browser-container"

    def logs(self, **kwargs):
        assert kwargs["stream"] is True
        assert kwargs["follow"] is True
        return iter([
            b"ordinary log line\n",
            b'RESEARCH_SWARM_EVENT:{"kind":"browser_step","message":"step 1"}\n',
            b'RESEARCH_SWARM_EVENT:not-json\n',
            b'RESEARCH_SWARM_EVENT:{"kind":"browser_step","message":"step 2"}\n',
        ])


def test_browser_use_progress_handler_emits_structured_callback():
    events = []
    handler = _ProgressHandler(events.append)
    record = logging.LogRecord(
        "browser_use", logging.INFO, "browser_runtime.py", 10,
        "step 1: open public documentation", (), None,
    )

    handler.emit(record)

    assert events == [{
        "kind": "browser_step",
        "message": "step 1: open public documentation",
        "timestamp": int(record.created),
    }]


def test_supervisor_streams_browser_worker_stdout_events_to_mission_store():
    store = Store()
    supervisor = DockerWorkerSupervisor(store=store, docker_client=object())
    count = supervisor.stream_worker_events(
        mission_id="mission-1",
        assignment_id="assignment-1",
        worker_id="browser-container",
        container=LogContainer(),
        stop_event=__import__("threading").Event(),
    )

    assert count == 2
    assert [event[2]["message"] for event in store.events] == ["step 1", "step 2"]
    assert all(event[2]["worker_id"] == "browser-container" for event in store.events)
