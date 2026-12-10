from app.sales.intelligence import SCENARIOS, resolve, resume_state, transition_state


def test_library_has_more_than_500_contextual_scenarios():
    assert len(SCENARIOS) >= 500
    assert len({item["scenario_id"] for item in SCENARIOS}) == len(SCENARIOS)


def test_price_objection_resolves_to_price_strategy():
    result = resolve("This apartment is too expensive for my budget")
    assert result["status"] == "ok"
    assert result["category"] == "price_value"
    assert result["strategy"]


def test_interruption_pushes_previous_tree_and_resume_pops_it():
    switched = transition_state(
        "price_value",
        "too_expensive",
        [],
        "location_connectivity",
        "metro",
        {"property_code": "EST-IN-KOL-0001"},
    )
    assert switched["interrupted"] is True
    assert switched["paused_stack"][-1]["tree"] == "price_value"
    resumed = resume_state(switched["paused_stack"])
    assert resumed["resumed"]["node"] == "too_expensive"
    assert resumed["active_tree"] == "price_value"
    assert resumed["paused_stack"] == []


def test_scenario_uses_selected_buyer_context():
    result = resolve(
        "This apartment is too expensive for my budget",
        buyer_context="family_home",
    )
    assert result["status"] == "ok"
    assert result["buyer_context"] == "family_home"
    assert result["scenario_id"].endswith("FAMILY_HOME")
