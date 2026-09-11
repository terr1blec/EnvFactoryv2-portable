def is_query_sample(sample: object) -> bool:
    """Whether a mapping carries the current nested QueryGen artifact shape."""
    if not isinstance(sample, dict):
        return False
    return any(
        isinstance(scenario, dict) and "turns" in scenario
        for scenario in sample.get("scenarios") or []
    )


def sample_turns(sample: dict) -> list:
    """Return all turns from the current nested scenario schema."""
    return [
        turn
        for scenario in sample.get("scenarios") or []
        for turn in scenario.get("turns") or []
    ]


def sample_narrative(sample: dict) -> str:
    """Return the combined scenario narrative."""
    return "\n\n".join(
        scenario.get("narrative", "")
        for scenario in sample.get("scenarios") or []
        if scenario.get("narrative")
    )


def sample_init_state(sample: dict) -> dict:
    """Return the first scenario's opening state."""
    scenarios = sample.get("scenarios") or []
    return (scenarios[0].get("state") or {}) if scenarios else {}
