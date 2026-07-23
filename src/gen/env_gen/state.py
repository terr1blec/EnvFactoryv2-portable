from dataclasses import dataclass, field
from typing import Dict, List, Optional

Message = Dict[str, object]


def render_guidelines(guidelines: List[str]) -> str:
    """Render guidelines with [G*], or "None" if there are none."""
    if not guidelines:
        return "None"
    return "\n".join(f"[G{i}] {item}" for i, item in enumerate(guidelines, 1))


@dataclass
class Verdict:
    """One judge pass's result on one seeded world."""
    decision: bool = False
    feedback: str = ""
    target: str = "code"
    checklist: str = ""
    trajectory: List[Message] = field(default_factory=list)


@dataclass
class Seed:
    """Seeded scenario and state for agent-as-judge."""
    scenario: str = ""
    state: dict = field(default_factory=dict)
    init_state: Optional[dict] = None

    full_trajectory: List[Message] = field(default_factory=list)
    verdict: Optional[Verdict] = None
    defect: str = ""


DUMP_STATE_TOOL = {
    "type": "function",
    "function": {
        "name": "dump_state",
        "description": "Return the FULL current environment state as JSON. At most 2 calls per round. More expensive than dump_state_diff.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}

DUMP_STATE_DIFF_TOOL = {
    "type": "function",
    "function": {
        "name": "dump_state_diff",
        "description": "Return what has CHANGED in the environment state since initial state (added / removed / changed values).",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}

RESET_STATE_TOOL = {
    "type": "function",
    "function": {
        "name": "reset_state",
        "description": "Reset the environment state to its initial state. Use ONLY when your previous actions have made a checklist item unreachable.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}
