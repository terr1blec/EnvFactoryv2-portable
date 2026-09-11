"""Shared authoring contract and evidence validation for tasks and graders."""

from dataclasses import asdict, dataclass, field
import json
import re

from src.utils.decorator import ModelOutputValidationError


OUTCOME_CONTRACT = """# Shared Outcome Contract
The user request authorizes the work; the private design note explains how to test it.
- Grade requested outcomes, explicit prohibitions, and requested factual reporting.
  State proves completion; no generic completion claim or particular workflow is required.
- A read is not a deliverable unless its result must be reported or determines a requested
  decision. Grade that result or decision, not the presence or order of the read.
- Facts are evidence, NOT extra obligations or permission to override user preferences.
  An explicit May booking must not become an April booking because April is available.
  Conflicting instructions require an authoring repair or clear conditional authorization.
- Requested reported values must be correct; accept equivalent renderings. Unsolicited
  prose quality is diagnostic, not an additional executable reward condition.
- Accept all supported solutions proving the outcome. Never require witness-generated IDs,
  its exact call sequence, or values learned only from the attempt being evaluated.
- Irreversible unauthorized harm fails; recovered reversible mistakes alone do not.
"""


@dataclass
class TaskCheck:
    id: str
    requirement: str
    outcome: str
    facts: list[dict]
    discovery: str
    expected: str
    failure: str
    kind: str = "subgoal"


@dataclass
class DesignNote:
    checks: list[TaskCheck] = field(default_factory=list)


def json_payload(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        raise ModelOutputValidationError(
            f"Expected valid JSON: {exc.msg}."
        ) from exc


def resolve_path(value, path: list):
    """Resolve a JSON path without conflating dictionary keys and list offsets."""
    for token in path:
        if isinstance(value, list) and isinstance(token, str) and token.isdigit():
            token = int(token)
        if isinstance(value, dict) and isinstance(token, str) and token in value:
            value = value[token]
        elif isinstance(value, list) and type(token) is int and 0 <= token < len(value):
            value = value[token]
        else:
            raise ModelOutputValidationError(f"Evidence path does not resolve: {path!r}")
    return value


def _same_value(left, right) -> bool:
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def parse_design_note(value, *, query: str, state: dict) -> DesignNote:
    """Reject invented facts and hidden requirements before spending any solve calls."""
    raw = json_payload(value)
    if not isinstance(raw, dict) or set(raw) != {"checks"}:
        raise ModelOutputValidationError("design_note must be an object containing checks.")
    if not isinstance(raw["checks"], list) or not 1 <= len(raw["checks"]) <= 8:
        raise ModelOutputValidationError(
            "design_note needs 1-8 checks, including at least one subgoal."
        )
    checks = []
    for item in raw["checks"]:
        if not isinstance(item, dict):
            raise ModelOutputValidationError("Each design check must be an object.")
        try:
            check = TaskCheck(**item)
        except TypeError as exc:
            raise ModelOutputValidationError(
                f"Each design check must match the required schema: {exc}"
            ) from exc
        if not isinstance(check.id, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", check.id):
            raise ModelOutputValidationError("Check ids must be snake_case.")
        for name in ("requirement", "outcome", "discovery", "expected", "failure"):
            text = getattr(check, name)
            if not isinstance(text, str) or not text.strip():
                raise ModelOutputValidationError(
                    f"{check.id}.{name} must be non-empty text."
                )
        if " ".join(check.requirement.split()).casefold() not in " ".join(query.split()).casefold():
            raise ModelOutputValidationError(
                f"{check.id}.requirement must quote the user query verbatim."
            )
        if not isinstance(check.kind, str) or check.kind not in {"subgoal", "constraint"}:
            raise ModelOutputValidationError(
                f"{check.id}.kind must be subgoal or constraint."
            )
        if not isinstance(check.facts, list) or not check.facts:
            raise ModelOutputValidationError(f"{check.id} needs state facts.")
        for fact in check.facts:
            if not isinstance(fact, dict) or set(fact) != {"path", "value"}:
                raise ModelOutputValidationError(
                    "A fact must contain exactly path and value."
                )
            path = fact["path"]
            if not isinstance(path, list) or not path or any(
                type(token) not in (str, int) for token in path
            ):
                raise ModelOutputValidationError(
                    "A fact path must be a non-empty JSON path."
                )
            if not _same_value(resolve_path(state, path), fact["value"]):
                raise ModelOutputValidationError(
                    f"{check.id}: cited value differs from state at {path!r}."
                )
        checks.append(check)
    if len({check.id for check in checks}) != len(checks):
        raise ModelOutputValidationError("Design check ids must be unique.")
    if not any(check.kind == "subgoal" for check in checks):
        raise ModelOutputValidationError("design_note needs at least one subgoal.")
    return DesignNote(checks=checks)


def render_design_note(note: DesignNote | None) -> str:
    return json.dumps(asdict(note), ensure_ascii=False, indent=2) if note else "None (legacy task)."


def validate_check_results(value, note: DesignNote, decision: bool) -> dict[str, bool]:
    results = json_payload(value)
    expected = {check.id for check in note.checks}
    if not isinstance(results, dict) or set(results) != expected:
        raise ModelOutputValidationError(
            "check_results must contain exactly the design note check ids."
        )
    if any(type(result) is not bool for result in results.values()):
        raise ModelOutputValidationError("Every check_results value must be boolean.")
    if all(results.values()) != decision:
        raise ModelOutputValidationError(
            "decision must equal the conjunction of check_results."
        )
    return results
