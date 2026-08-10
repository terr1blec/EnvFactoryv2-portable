import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

Message = Dict[str, object]

_CHECKLIST_LINE_RE = re.compile(
    r"\[(?P<id>[A-Z]\d+)\]\s*[-—–:]*\s*(?P<status>PASS|FAIL|UNTESTED|N/A)\b\s*[-—–:]*\s*(?P<evidence>.*)",
    re.IGNORECASE,
)

N_RUBRIC_ITEMS = 9


def render_guidelines(guidelines: List[str]) -> str:
    """Render guidelines with [G*], or "None" if there are none."""
    if not guidelines:
        return "None"
    return "\n".join(f"[G{i}] {item}" for i, item in enumerate(guidelines, 1))


@dataclass
class ChecklistItem:
    """One parsed checklist line."""
    id: str
    status: str
    evidence: str = ""


def parse_checklist(text: Any) -> Dict[str, ChecklistItem]:
    """Parse checklist text into items keyed by ID; the last duplicate wins."""
    if isinstance(text, list):
        text = "\n".join(str(line) for line in text)
    items: Dict[str, ChecklistItem] = {}
    for line in str(text).splitlines():
        match = _CHECKLIST_LINE_RE.search(line)
        if match:
            item_id = match.group("id").upper()
            items[item_id] = ChecklistItem(item_id, match.group("status").upper(), match.group("evidence").strip())
    return items


def expected_checklist_ids(n_guidelines: int) -> List[str]:
    """IDs the judge must grade: [C1..C{N_RUBRIC_ITEMS}] plus one [G*] per guideline."""
    return [f"C{i}" for i in range(1, N_RUBRIC_ITEMS + 1)] + [f"G{i}" for i in range(1, n_guidelines + 1)]


def open_checklist_ids(items: Dict[str, ChecklistItem]) -> List[str]:
    """IDs still blocking acceptance (FAIL or UNTESTED)."""
    return [item.id for item in items.values() if item.status in ("FAIL", "UNTESTED")]


def render_checklist(items: Dict[str, ChecklistItem]) -> str:
    """Render items back to `[ID] STATUS — evidence` lines."""
    return "\n".join(
        f"[{item.id}] {item.status} — {item.evidence}" if item.evidence else f"[{item.id}] {item.status}"
        for item in items.values()
    )


@dataclass
class Verdict:
    """One judge pass's result on one seeded world."""
    decision: bool = False
    feedback: str = ""
    target: str = "code"
    checklist: str = ""
    items: Dict[str, ChecklistItem] = field(default_factory=dict)
    trajectory: List[Message] = field(default_factory=list)


@dataclass
class Seed:
    """Seeded scenario and state for agent-as-judge."""
    scenario: str = ""
    state: dict = field(default_factory=dict)

    full_trajectory: List[Message] = field(default_factory=list)
    verdict: Optional[Verdict] = None
    defect: str = ""
