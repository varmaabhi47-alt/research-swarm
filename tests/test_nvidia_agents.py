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
        self.bound_schemas = []

    def bind(self, **kwargs):
        self.bound_schemas.append(kwargs)
        return FakeStructuredModel(kwargs["guided_json"], self.responses)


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
    assert len(model.bound_schemas) == 3
    assert all(
        set(binding) == {"guided_json", "max_tokens", "reasoning_budget"}
        and binding["max_tokens"] == nvidia_agents.NVIDIA_STRUCTURED_MAX_TOKENS
        and binding["reasoning_budget"] == nvidia_agents.NVIDIA_STRUCTURED_REASONING_BUDGET
        for binding in model.bound_schemas
    )
    assert model.bound_schemas[0]["guided_json"]["properties"]["assignments"]["items"]["properties"]["specialist"]["enum"] == [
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



def test_structured_json_runnable_parses_and_validates_top_level_guided_json():
    schema = {"type": "object", "properties": {"answer": {"type": "string"}},
              "required": ["answer"], "additionalProperties": False}

    class Bound:
        def invoke(self, prompt):
            return type("Message", (), {"content": '{"answer":"ok"}'})()

    runnable = nvidia_agents._StructuredJsonRunnable(Bound(), schema)
    assert runnable.invoke("test") == {"answer": "ok"}


def test_structured_json_runnable_rejects_malformed_or_out_of_schema_json():
    schema = {"type": "object", "properties": {"answer": {"type": "string"}},
              "required": ["answer"], "additionalProperties": False}

    class Bound:
        def __init__(self, content):
            self.content = content

        def invoke(self, prompt):
            return type("Message", (), {"content": self.content})()

    with pytest.raises(ValueError, match="bounded repair attempt"):
        nvidia_agents._StructuredJsonRunnable(Bound("not-json"), schema).invoke("test")
    with pytest.raises(ValueError, match="missing required"):
        nvidia_agents._StructuredJsonRunnable(Bound('{"other":"x"}'), schema).invoke("test")
    with pytest.raises(ValueError, match="bounded repair attempt"):
        nvidia_agents._StructuredJsonRunnable(Bound('{"answer":"ok","extra":1}'), schema).invoke("test")


def test_structured_json_runnable_extracts_fenced_and_prefixed_json():
    schema = {"type": "object", "properties": {"answer": {"type": "string"}},
              "required": ["answer"], "additionalProperties": False}

    class Bound:
        def __init__(self, content):
            self.content = content

        def invoke(self, prompt):
            return type("Message", (), {"content": self.content})()

    for content in (
        '~~~json\n{"answer":"ok"}\n~~~',
        'Reasoning summary:\n{"answer":"ok"}\nFinished.',
        [{"type": "text", "text": '{"answer":"ok"}'}],
    ):
        assert nvidia_agents._StructuredJsonRunnable(Bound(content), schema).invoke(
            "test"
        ) == {"answer": "ok"}



def test_structured_json_runnable_reports_empty_provider_response_without_retry():
    schema = {"type": "object", "properties": {"answer": {"type": "string"}},
              "required": ["answer"], "additionalProperties": False}

    class Bound:
        def __init__(self):
            self.calls = 0

        def invoke(self, prompt):
            self.calls += 1
            return type("Message", (), {
                "content": "",
                "response_metadata": {
                    "finish_reason": "length",
                    "model_name": "test-model",
                    "token_usage": {"prompt_tokens": 12, "completion_tokens": 0,
                                    "total_tokens": 12},
                },
                "usage_metadata": {"input_tokens": 12, "output_tokens": 0,
                                   "total_tokens": 12},
                "additional_kwargs": {"refusal": ""},
                "id": "provider-response-id",
            })()

    bound = Bound()
    with pytest.raises(ValueError, match="empty structured response") as error:
        nvidia_agents._StructuredJsonRunnable(bound, schema).invoke("test")
    message = str(error.value)
    assert bound.calls == 1
    assert "finish_reason" in message
    assert "length" in message
    assert "completion_tokens" in message
    assert "output_tokens" in message
    assert "response_id_present=True" in message
    assert "provider-response-id" not in message

def test_structured_json_runnable_repairs_once_and_revalidates():
    schema = {"type": "object", "properties": {"answer": {"type": "string"}},
              "required": ["answer"], "additionalProperties": False}

    class Bound:
        def __init__(self):
            self.prompts = []

        def invoke(self, prompt):
            self.prompts.append(prompt)
            content = "not json" if len(self.prompts) == 1 else '{"answer":"recovered"}'
            return type("Message", (), {"content": content})()

    bound = Bound()
    result = nvidia_agents._StructuredJsonRunnable(bound, schema).invoke("original")
    assert result == {"answer": "recovered"}
    assert len(bound.prompts) == 2
    assert "untrusted data" in bound.prompts[1]


def test_structured_json_runnable_repair_is_bounded_and_reports_redacted_preview():
    schema = {"type": "object", "properties": {"answer": {"type": "string"}},
              "required": ["answer"], "additionalProperties": False}

    class Bound:
        def __init__(self):
            self.calls = 0

        def invoke(self, prompt):
            self.calls += 1
            return type("Message", (), {"content": "Bearer abcdefghijklmnop not-json"})()

    bound = Bound()
    with pytest.raises(ValueError, match="one bounded repair attempt") as error:
        nvidia_agents._StructuredJsonRunnable(bound, schema).invoke("test")
    assert bound.calls == 2
    assert "Bearer [REDACTED]" in str(error.value)
    assert "abcdefghijklmnop" not in str(error.value)


def test_structured_json_runnable_validates_nested_schema_types_and_enum():
    schema = {
        "type": "object",
        "properties": {
            "items": {"type": "array", "minItems": 1, "items": {
                "type": "object",
                "properties": {"kind": {"type": "string", "enum": ["valid"]}},
                "required": ["kind"],
                "additionalProperties": False,
            }}
        },
        "required": ["items"],
        "additionalProperties": False,
    }

    class Bound:
        def __init__(self, content):
            self.content = content

        def invoke(self, prompt):
            return type("Message", (), {"content": self.content})()

    with pytest.raises(ValueError, match="enum"):
        nvidia_agents._StructuredJsonRunnable(
            Bound('{"items":[{"kind":"wrong"}]}'), schema
        ).invoke("test")
