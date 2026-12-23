import builtins
import sys
import types

import pytest

from research_swarm.deep_agents import create_readonly_deep_agent


def test_deep_agent_factory_uses_only_readonly_filesystem_tools(monkeypatch):
    calls = {}
    deepagents = types.ModuleType("deepagents")
    deepagents.create_deep_agent = lambda **kwargs: calls.setdefault("agent", kwargs)
    backends = types.ModuleType("deepagents.backends")
    backends.StateBackend = lambda: "ephemeral-state-backend"
    middleware = types.ModuleType("deepagents.middleware")

    class FakeFilesystemMiddleware:
        def __init__(self, **kwargs):
            calls["filesystem"] = kwargs

    middleware.FilesystemMiddleware = FakeFilesystemMiddleware
    monkeypatch.setitem(sys.modules, "deepagents", deepagents)
    monkeypatch.setitem(sys.modules, "deepagents.backends", backends)
    monkeypatch.setitem(sys.modules, "deepagents.middleware", middleware)

    result = create_readonly_deep_agent(model="injected-test-model")

    assert result["model"] == "injected-test-model"
    assert calls["filesystem"]["backend"] == "ephemeral-state-backend"
    assert calls["filesystem"]["tools"] == ["read_file", "ls", "glob", "grep"]
    assert "execute" not in calls["filesystem"]["tools"]
    assert "write_file" not in calls["filesystem"]["tools"]
    assert "delete" not in calls["filesystem"]["tools"]


def test_deep_agent_factory_explains_missing_optional_dependency(monkeypatch):
    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "deepagents" or name.startswith("deepagents."):
            raise ImportError("not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    with pytest.raises(RuntimeError, match=r"\[deepagents\]"):
        create_readonly_deep_agent(model="injected-test-model")


def test_installed_deepagents_builds_real_readonly_graph():
    pytest.importorskip("deepagents")
    """Exercise the installed upstream package without model credentials or inference."""
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult

    class ConstructionOnlyModel(BaseChatModel):
        @property
        def _llm_type(self):
            return "research-swarm-construction-test"

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="construction test"))]
            )

    from deepagents import create_deep_agent
    from deepagents.backends import StateBackend
    from deepagents.middleware import FilesystemMiddleware

    allowed = ["read_file", "ls", "glob", "grep"]
    filesystem = FilesystemMiddleware(backend=StateBackend(), tools=allowed)
    agent = create_deep_agent(
        model=ConstructionOnlyModel(),
        middleware=[filesystem],
        system_prompt="Construction-only integration test.",
    )

    assert agent is not None
    assert set(agent.get_graph().nodes) >= {"model", "tools"}
    assert {tool.name for tool in filesystem.tools} == set(allowed)


def test_installed_deepagents_readonly_factory_uses_real_package():
    pytest.importorskip("deepagents")
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult

    class ConstructionOnlyModel(BaseChatModel):
        @property
        def _llm_type(self):
            return "research-swarm-factory-test"

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="construction test"))]
            )

    agent = create_readonly_deep_agent(model=ConstructionOnlyModel())
    assert agent is not None
    assert set(agent.get_graph().nodes) >= {"model", "tools"}


def test_deep_agent_factory_passes_only_caller_supplied_application_tools(monkeypatch):
    calls = {}
    deepagents = types.ModuleType("deepagents")
    deepagents.create_deep_agent = lambda **kwargs: calls.setdefault("agent", kwargs)
    backends = types.ModuleType("deepagents.backends")
    backends.StateBackend = lambda: "ephemeral-state-backend"
    middleware = types.ModuleType("deepagents.middleware")

    class FakeFilesystemMiddleware:
        def __init__(self, **kwargs):
            calls["filesystem"] = kwargs

    middleware.FilesystemMiddleware = FakeFilesystemMiddleware
    monkeypatch.setitem(sys.modules, "deepagents", deepagents)
    monkeypatch.setitem(sys.modules, "deepagents.backends", backends)
    monkeypatch.setitem(sys.modules, "deepagents.middleware", middleware)

    application_tool = object()
    create_readonly_deep_agent(model="injected-test-model", tools=[application_tool])

    assert calls["agent"]["tools"] == [application_tool]
    assert calls["filesystem"]["tools"] == ["read_file", "ls", "glob", "grep"]
