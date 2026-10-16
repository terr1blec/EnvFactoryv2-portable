import json

from src.gen.query_gen import QueryGenConfig
from src.gen.query_gen.complexity import count_tool_calls
from src.gen.query_gen.prompts import DESIGN_AGENT_PROMPT, PROPOSE_AGENT_PROMPT
from src.gen.query_gen.query import Attempt, Judge, Task


def _trajectory(results):
    steps = [{"role": "user", "content": "Do the work."}]
    for index, result in enumerate(results):
        steps.extend([
            {
                "role": "assistant",
                "content": "",
                "tools": [{
                    "name": "app_lookup",
                    "arguments": json.dumps({"id": index}),
                }],
            },
            {
                "role": "tool",
                "content": "",
                "tools": [{"name": "app_lookup", "result": result}],
            },
        ])
    steps.append({"role": "assistant", "content": "Done.", "tools": []})
    return steps


def test_tool_calls_count_every_assistant_call():
    assert count_tool_calls(_trajectory(["ok", "ok", "Error calling app_lookup: unknown tool."])) == 3
    assert count_tool_calls(_trajectory([])) == 0


def test_a_completed_reference_is_solvability_evidence():
    reference = Attempt(termination_reason="assistant_final", judge=Judge(decision=True))
    assert Task(reference=reference, validity_status="valid").solvable
    assert not Task(reference=reference, validity_status="defect").solvable
    assert not Task(validity_status="valid").solvable


def test_querygen_config_has_no_generation_time_difficulty_controls(tmp_path):
    config = QueryGenConfig(save_folder=tmp_path)

    assert not hasattr(config, "pass_k")
    assert not hasattr(config, "difficulty_min")
    assert not hasattr(config, "difficulty_max")
    assert not hasattr(config, "mutate_max_tokens")


def test_decision_prompts_require_consequential_supported_choices():
    assert "plausible substantive failure" in DESIGN_AGENT_PROMPT
    assert "reachable with public tools" in DESIGN_AGENT_PROMPT
    assert "inconsequential_mistake" in PROPOSE_AGENT_PROMPT
    assert "Design fields are immutable" in PROPOSE_AGENT_PROMPT


def test_judge_does_not_turn_a_broad_phrase_into_authorization():
    from src.gen.query_gen.prompts import JUDGE_AGENT_PROMPT

    assert "does not authorize every field-specific predicate" in JUDGE_AGENT_PROMPT
    assert "preserve its subject, resource and authorized time interval" in JUDGE_AGENT_PROMPT


def test_a_hand_written_row_must_carry_what_the_tools_require():
    from src.gen.query_gen.prompts import WORLD_AGENT_PROMPT

    assert "atomic batch" in WORLD_AGENT_PROMPT
    assert "Environment user\ntools and clock changes are not authoring operations" in WORLD_AGENT_PROMPT
    assert "companion fields, deadlines, and links" in WORLD_AGENT_PROMPT
