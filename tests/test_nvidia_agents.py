import json

import pytest
from langgraph.checkpoint.memory import MemorySaver

from research_swarm import nvidia_agents
from research_swarm.nvidia_agents import _deep_agent_report, create_nvidia_mission_graph


class FakeStructuredModel:
    def __init__(self, schema, responses):
        self.schema = schema
        self.responses = responses

    def invoke(self, prompt):
        self.responses.prompts.append(prompt)
        return self.responses.next()


class Responses:
    def __init__(self, values):
        self.values = list(values)
        self.prompts = []

    def next(self):
        return self.values.pop(0)


class FakeChatModel:
    def __init__(self, responses):
        self.responses = responses
        self.schemas = []

    def with_structured_output(self, schema):
        self.schemas.append(schema)
        return FakeStructuredModel(schema, self.responses)


def test_nvidia_graph_uses_role_specific_structured_schemas():
    responses = Responses([
        {"assignments": [
            {"specialist": "research", "objective": "Find primary sources"},
            {"specialist": "critic", "objective": "Check limitations"},
        ]},
        {"summary": "Evidence review", "findings": ["A"], "evidence": ["https://example.org/a"],
         "uncertainties": []},
        {"summary": "Critical review", "findings": ["B"], "evidence": ["https://example.org/b"],
         "uncertainties": ["Small sample"]},
        {"answer": "Supported answer", "key_findings": ["A"], "evidence_gaps": [],
         "next_steps": ["Replicate"], "confidence": "high"},
    ])
    model = FakeChatModel(responses)
    graph = create_nvidia_mission_graph(
        specialist_names=["research", "critic"], checkpointer=MemorySaver(), model=model
    )
    result = graph.invoke("nvidia-1", "Review a scientific claim")
    assert result["status"] == "completed"
    assert len(model.schemas) == 3
    assert model.schemas[0]["properties"]["assignments"]["items"]["properties"]["specialist"]["enum"] == [
        "research", "critic"
    ]
    assert result["result"]["confidence"] == "high"
    assert len(responses.prompts) == 4


def test_nvidia_synthesis_forces_low_confidence_without_evidence():
    responses = Responses([
        {"assignments": [{"specialist": "research", "objective": "Investigate"}]},
        {"summary": "No sources", "findings": ["Possibility"], "evidence": [],
         "uncertainties": ["Not verified"]},
        {"answer": "Tentative", "key_findings": ["Possibility"], "evidence_gaps": [],
         "next_steps": ["Find sources"], "confidence": "high"},
    ])
    graph = create_nvidia_mission_graph(
        specialist_names=["research"], checkpointer=MemorySaver(),
        model=FakeChatModel(responses)
    )
    result = graph.invoke("nvidia-2", "Investigate a claim")
    assert result["status"] == "completed"
    assert result["result"]["confidence"] == "low"
    assert any("No specialist supplied source evidence" in gap
               for gap in result["result"]["evidence_gaps"])


def test_nvidia_factory_rejects_empty_specialist_registry():
    with pytest.raises(ValueError, match="specialist_names"):
        create_nvidia_mission_graph(
            specialist_names=[], checkpointer=MemorySaver(),
            model=FakeChatModel(Responses([]))
        )


def test_deep_agent_report_accepts_only_exact_structured_contract():
    report = {"summary": "Done", "findings": ["Finding"], "evidence": [],
              "uncertainties": ["Unverified"]}

    class Agent:
        def invoke(self, payload):
            return {"messages": [type("Message", (), {"content": json.dumps(report)})()]}

    assert _deep_agent_report(Agent(), "test") == report


def test_deep_agent_report_rejects_non_json_and_wrong_schema():
    class Agent:
        def invoke(self, payload):
            return {"messages": [type("Message", (), {"content": "not json"})()]}

    with pytest.raises(ValueError, match="valid JSON"):
        _deep_agent_report(Agent(), "test")


def test_deep_agents_can_be_wired_into_mission_specialist_execution(monkeypatch):
    created = []

    class FakeAgent:
        def invoke(self, payload):
            created.append(payload)
            report = {"summary": "Reviewed", "findings": ["Finding"],
                      "evidence": ["https://example.org/source"], "uncertainties": []}
            return {"messages": [type("Message", (), {"content": json.dumps(report)})()]}

    factory_calls = []
    def fake_factory(**kwargs):
        factory_calls.append(kwargs)
        return FakeAgent()

    monkeypatch.setattr(nvidia_agents, "create_readonly_deep_agent", fake_factory)
    responses = Responses([
        {"assignments": [{"specialist": "research", "objective": "Find evidence"}]},
        {"answer": "Supported", "key_findings": ["Finding"], "evidence_gaps": [],
         "next_steps": [], "confidence": "high"},
    ])
    graph = create_nvidia_mission_graph(
        specialist_names=["research"], checkpointer=MemorySaver(),
        model=FakeChatModel(responses), use_deep_agents=True,
    )
    result = graph.invoke("deep-agent-mission", "Investigate topic")
    assert result["status"] == "completed"
    assert result["outputs"][0]["result"]["summary"] == "Reviewed"
    assert len(created) == 1
    assert len(factory_calls) == 1
    assert [tool.name for tool in factory_calls[0]["tools"]] == ["fetch_public_page"]
