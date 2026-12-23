from langgraph.checkpoint.memory import MemorySaver

from research_swarm.mission_graph import MissionGraph


def build_graph(planner=None, specialists=None, synthesizer=None):
    return MissionGraph(
        planner=planner or (lambda task: [
            {"specialist": "research", "objective": f"Find evidence for: {task}"},
            {"specialist": "critic", "objective": "Identify gaps"},
        ]),
        specialists=specialists or {
            "research": lambda objective: {"findings": ["source A"], "objective": objective},
            "critic": lambda objective: {"risks": ["insufficient evidence"]},
        },
        synthesizer=synthesizer or (
            lambda task, outputs: {"task": task, "specialist_count": len(outputs)}
        ),
        checkpointer=MemorySaver(),
    )


def test_mission_graph_runs_registered_specialists_and_synthesizes():
    graph = build_graph()
    result = graph.invoke("mission-1", "Study battery recycling")
    assert result["status"] == "completed"
    assert len(result["plan"]) == 2
    assert len(result["outputs"]) == 2
    assert result["result"]["specialist_count"] == 2


def test_mission_graph_blocks_unregistered_specialist():
    graph = build_graph(planner=lambda task: [
        {"specialist": "shell", "objective": "Run arbitrary command"}
    ])
    try:
        graph.invoke("mission-2", "Test")
    except ValueError as exc:
        assert "Unregistered specialist" in str(exc)
    else:
        raise AssertionError("Unregistered specialist must be rejected.")


def test_mission_graph_does_not_synthesize_after_specialist_failure():
    graph = build_graph(specialists={
        "research": lambda objective: (_ for _ in ()).throw(RuntimeError("upstream unavailable")),
        "critic": lambda objective: {"risks": []},
    })
    result = graph.invoke("mission-3", "Research")
    assert result["status"] == "failed"
    assert "Synthesis blocked" in result["error"]
    assert "research" in result["error"]
    assert "RuntimeError: upstream unavailable" in result["error"]
    assert result.get("result") is None


def test_mission_graph_enforces_assignment_limit():
    graph = build_graph(
        planner=lambda task: [
            {"specialist": "research", "objective": "one"},
            {"specialist": "critic", "objective": "two"},
        ],
    )
    graph._max_assignments = 1
    try:
        graph.invoke("mission-4", "Research")
    except ValueError as exc:
        assert "assignment limit" in str(exc)
    else:
        raise AssertionError("Assignment limit must be enforced.")


def test_mission_graph_rejects_empty_task():
    graph = build_graph()
    try:
        graph.invoke("mission-5", "   ")
    except ValueError as exc:
        assert "empty" in str(exc)
    else:
        raise AssertionError("Empty mission task must be rejected.")


def test_docker_dispatcher_runs_one_worker_per_assignment():
    calls = []

    def dispatch(mission_id, assignment_id, specialist, runtime, objective, assignment):
        calls.append((mission_id, assignment_id, specialist, runtime, objective, assignment))
        return {"worker": assignment_id, "runtime": runtime}

    graph = MissionGraph(
        planner=lambda task: [
            {"specialist": "research", "runtime": "openhands", "objective": "inspect source"},
            {"specialist": "critic", "runtime": "browser_use", "objective": "verify claims",
             "start_url": "https://example.com", "allowed_domains": ["example.com"]},
        ],
        specialists={
            "research": lambda objective: {"local": True},
            "critic": lambda objective: {"local": True},
        },
        synthesizer=lambda task, outputs: {"workers": len(outputs)},
        checkpointer=MemorySaver(),
        assignment_dispatcher=dispatch,
    )

    result = graph.invoke("mission-dispatch", "Verify a claim")
    assert result["status"] == "completed"
    assert len(calls) == 2
    assert len(calls[0][1]) == 32
    assert calls[0][3] == "openhands"
    assert len(calls[1][1]) == 32
    assert calls[0][1] != calls[1][1]
    assert calls[1][3] == "browser_use"
    assert calls[1][5]["allowed_domains"] == ["example.com"]


def test_docker_dispatcher_rejects_missing_runtime_without_local_fallback():
    graph = MissionGraph(
        planner=lambda task: [{"specialist": "research", "objective": "inspect source"}],
        specialists={"research": lambda objective: {"local": True}},
        synthesizer=lambda task, outputs: {"ok": True},
        checkpointer=MemorySaver(),
        assignment_dispatcher=lambda *args: {"worker": True},
    )
    try:
        graph.invoke("mission-dispatch-no-fallback", "Verify")
    except ValueError as exc:
        assert "explicitly select" in str(exc)
    else:
        raise AssertionError("Docker mode must not silently fall back to local adapters.")



def test_mission_graph_preserves_safe_nvidia_provider_diagnostics():
    diagnostic = (
        "ValueError: NVIDIA returned an empty structured response; "
        "response_type=AIMessage; content_chars=0; "
        "finish_metadata={'finish_reason': 'length', 'token_usage': "
        "{'prompt_tokens': 120, 'completion_tokens': 8192}}; "
        "usage={'output_tokens': 8192}; response_id_present=True"
    )
    graph = build_graph(specialists={
        "research": lambda objective: (_ for _ in ()).throw(ValueError(diagnostic)),
        "critic": lambda objective: {"risks": []},
    })
    result = graph.invoke("mission-provider-diagnostics", "Research")
    assert result["status"] == "failed"
    assert "finish_reason" in result["error"]
    assert "'length'" in result["error"]
    assert "completion_tokens" in result["error"]
    assert "response_id_present=True" in result["error"]
    assert result.get("result") is None


def test_mission_graph_redacts_credentials_from_specialist_diagnostics():
    graph = build_graph(specialists={
        "research": lambda objective: (_ for _ in ()).throw(
            RuntimeError("request failed: Bearer abcdefghijklmnop nvapi-abcdefghijklmnop")
        ),
        "critic": lambda objective: {"risks": []},
    })
    result = graph.invoke("mission-redaction", "Research")
    assert result["status"] == "failed"
    assert "Bearer [REDACTED]" in result["error"]
    assert "[REDACTED_KEY]" in result["error"]
    assert "abcdefghijklmnop" not in result["error"]
