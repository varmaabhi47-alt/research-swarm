from research_swarm.specialist_catalog import SPECIALISTS, get_specialist_profile, specialist_prompt


def test_catalog_covers_general_agent_capability_families():
    expected = {"research", "coding", "software_testing", "open_source_discovery",
                "web_research", "data_analysis", "cybersecurity_defense",
                "finance_research", "automation", "systems_architect", "critic", "creative"}
    assert expected <= set(SPECIALISTS)


def test_cybersecurity_role_is_defensive_and_requires_authorization():
    profile = SPECIALISTS["cybersecurity_defense"]
    assert any("authorized" in item for item in profile.allowed_work)
    assert any("unauthorized" in item for item in profile.prohibited)


def test_finance_role_cannot_trade_or_move_funds():
    profile = SPECIALISTS["finance_research"]
    assert "live trading" in profile.prohibited
    assert "placing orders" in profile.approval_required


def test_custom_role_gets_conservative_profile():
    profile = get_specialist_profile("materials_scientist")
    assert profile.name == "materials_scientist"
    assert "any external side effect" in profile.approval_required


def test_prompt_is_role_specific_and_does_not_grant_tools():
    prompt = specialist_prompt(SPECIALISTS["coding"], "Fix the parser")
    assert "repository analysis" in prompt
    assert "This prompt does not grant tools or permissions" in prompt
    assert "Fix the parser" in prompt
