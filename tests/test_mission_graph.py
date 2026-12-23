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
