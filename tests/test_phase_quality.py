import json

from src.gen.query_gen.complexity import count_tool_calls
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
