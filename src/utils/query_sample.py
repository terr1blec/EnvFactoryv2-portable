def is_query_sample(sample: object) -> bool:
    """Whether a mapping carries either supported QueryGen artifact schema."""
    if not isinstance(sample, dict):
        return False
    if "turns" in sample:
        return True
    return any(
        isinstance(scenario, dict) and "turns" in scenario
        for scenario in sample.get("scenarios") or []
    )


def sample_turns(sample: dict) -> list:
    """Return turns from either the nested or legacy flat sample schema."""
    if "turns" in sample:
        return list(sample.get("turns") or [])
    return [
        turn
        for scenario in sample.get("scenarios") or []
        for turn in scenario.get("turns") or []
    ]


def sample_narrative(sample: dict) -> str:
    """Return the legacy narrative or derive it from nested scenarios."""
    if "scenario" in sample:
        return sample.get("scenario") or ""
    return "\n\n".join(
        scenario.get("narrative", "")
        for scenario in sample.get("scenarios") or []
        if scenario.get("narrative")
    )


def sample_init_state(sample: dict) -> dict:
    """Return the legacy initial state or the first scenario's opening state."""
    if "init_state" in sample:
        return sample.get("init_state") or {}
    scenarios = sample.get("scenarios") or []
    return (scenarios[0].get("state") or {}) if scenarios else {}
