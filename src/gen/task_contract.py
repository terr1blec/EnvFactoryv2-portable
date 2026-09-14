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
  prose quality is diagnostic, not an additional executable reward condition. A correct
  token does not satisfy a report predicate when the same reply explicitly assigns a
  conflicting value to that requested subject.
- Accept all supported solutions proving the outcome. Never require witness-generated IDs,
  its exact call sequence, or values learned only from the attempt being evaluated.
- Irreversible unauthorized harm fails; recovered reversible mistakes alone do not.
"""


@dataclass
class TaskPredicate:
    id: str
    assertion: str
    evidence: str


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
    predicates: list[TaskPredicate] = field(default_factory=list)


@dataclass
class DesignNote:
    checks: list[TaskCheck] = field(default_factory=list)


@dataclass
class DecisionSketch:
    """Stage 1 output: the decision a task tests, before it is bound to concrete records."""
    goal: str
    decision: str
    required_evidence: list[str]
    plausible_mistake: str


_SKETCH_TEXT_FIELDS = ("goal", "decision", "plausible_mistake")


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
    if not isinstance(raw["checks"], list) or not 1 <= len(raw["checks"]) <= 4:
        raise ModelOutputValidationError(
            "design_note needs 1-4 checks, including at least one subgoal."
        )
    checks = []
    for item in raw["checks"]:
        if not isinstance(item, dict):
            raise ModelOutputValidationError("Each design check must be an object.")
        try:
            predicate_items = item.get("predicates")
            if not isinstance(predicate_items, list) or not predicate_items:
                raise ModelOutputValidationError(
                    f"{item.get('id', 'check')}.predicates must be a non-empty list."
                )
            check = TaskCheck(
                **{
                    **item,
                    "predicates": [
                        predicate
                        if isinstance(predicate, TaskPredicate)
                        else TaskPredicate(**predicate)
                        for predicate in predicate_items
                    ],
                }
            )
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
        predicate_ids = []
        for predicate in check.predicates:
            if (
                not isinstance(predicate.id, str)
                or not re.fullmatch(r"[a-z][a-z0-9_]*", predicate.id)
            ):
                raise ModelOutputValidationError(
                    f"{check.id} predicate ids must be snake_case."
                )
            if not isinstance(predicate.assertion, str) or not predicate.assertion.strip():
                raise ModelOutputValidationError(
                    f"{check.id}.{predicate.id}.assertion must be non-empty text."
                )
            if not isinstance(predicate.evidence, str) or not predicate.evidence.strip():
                raise ModelOutputValidationError(
                    f"{check.id}.{predicate.id}.evidence must be non-empty text."
                )
            predicate_ids.append(predicate.id)
        if len(predicate_ids) != len(set(predicate_ids)):
            raise ModelOutputValidationError(
                f"{check.id} predicate ids must be unique within the check."
            )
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


def parse_decision_sketch(value) -> DecisionSketch:
    """Validate a sketch's shape; whether its decision is supported is Stage 2's job."""
    raw = json_payload(value)
    expected = set(_SKETCH_TEXT_FIELDS) | {"required_evidence"}
    if not isinstance(raw, dict) or set(raw) != expected:
        raise ModelOutputValidationError(
            f"sketch must be an object with exactly these fields: {sorted(expected)}."
        )

    def text(name: str, item) -> str:
        if not isinstance(item, str) or not item.strip():
            raise ModelOutputValidationError(f"sketch.{name} must be non-empty text.")
        return item.strip()

    fields = {name: text(name, raw[name]) for name in _SKETCH_TEXT_FIELDS}
    items = raw["required_evidence"]
    if not isinstance(items, list) or not items:
        raise ModelOutputValidationError(
            "sketch.required_evidence must be a non-empty list of facts and their discovery sources."
        )
    fields["required_evidence"] = [text("required_evidence", item) for item in items]
    return DecisionSketch(**fields)


def render_decision_sketch(sketch: DecisionSketch) -> str:
    return json.dumps(asdict(sketch), ensure_ascii=False, indent=2)


# Stage 2 classifies why a sketch cannot become a task; the host records the reference audit's validity instead.
REJECTION_REASONS = (
    "inaccessible_evidence",
    "unsupported_transition",
    "no_eligible_option",
    "inconsequential_mistake",
    "scope_contradiction",
)
_DECISION_FIELDS = ("check", "correct", "wrong")


def parse_proposal(value, *, state: dict) -> dict:
    """Validate Stage 2's binding output: either a classified rejection or query + note + decision."""
    raw = json_payload(value)
    if not isinstance(raw, dict):
        raise ModelOutputValidationError("proposal must be a JSON object.")
    if "rejection" in raw:
        if set(raw) != {"rejection"}:
            raise ModelOutputValidationError(
                "A rejection proposal must contain only the rejection object."
            )
        rejection = raw["rejection"]
        if not isinstance(rejection, dict) or set(rejection) != {"reason", "evidence"}:
            raise ModelOutputValidationError(
                "rejection must contain exactly reason and evidence."
            )
        if rejection["reason"] not in REJECTION_REASONS:
            raise ModelOutputValidationError(
                f"rejection.reason must be one of {list(REJECTION_REASONS)}."
            )
        if not isinstance(rejection["evidence"], str) or not rejection["evidence"].strip():
            raise ModelOutputValidationError("rejection.evidence must be non-empty text.")
        return {"rejection": {"reason": rejection["reason"], "evidence": rejection["evidence"].strip()}}
    if set(raw) != {"query", "design_note", "decision"}:
        raise ModelOutputValidationError(
            "proposal must contain exactly query, design_note, and decision, or only rejection."
        )
    query = raw["query"]
    if not isinstance(query, str) or not query.strip():
        raise ModelOutputValidationError("proposal.query must be non-empty text.")
    query = query.strip()
    note = parse_design_note(raw["design_note"], query=query, state=state)
    decision = raw["decision"]
    if not isinstance(decision, dict) or set(decision) != set(_DECISION_FIELDS):
        raise ModelOutputValidationError(
            f"proposal.decision must contain exactly {list(_DECISION_FIELDS)}."
        )
    for name in _DECISION_FIELDS:
        if not isinstance(decision[name], str) or not decision[name].strip():
            raise ModelOutputValidationError(f"decision.{name} must be non-empty text.")
    decision = {name: decision[name].strip() for name in _DECISION_FIELDS}
    if decision["check"] not in {check.id for check in note.checks}:
        raise ModelOutputValidationError(
            "decision.check must name the design note check the plausible mistake fails."
        )
    if " ".join(decision["correct"].split()).casefold() == " ".join(decision["wrong"].split()).casefold():
        raise ModelOutputValidationError(
            "decision.correct and decision.wrong select the same outcome; reject as inconsequential_mistake instead."
        )
    return {"query": query, "design_note": note, "decision": decision}


def render_design_note(note: DesignNote | None) -> str:
    return json.dumps(asdict(note), ensure_ascii=False, indent=2) if note else "None."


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
