"""One Design contract and the small, check-aligned Propose packet."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from src.utils.decorator import ModelOutputValidationError


OUTCOME_CONTRACT = """# Shared Outcome Contract
The user request authorizes the work; Design goal IDs organize its verification.
- Grade requested outcomes, explicit prohibitions, and requested factual reporting.
  State proves completion; no generic completion claim or particular workflow is required.
- A read is not a deliverable unless its result must be reported or determines a requested
  decision. Grade that result or decision, not the presence or order of the read.
- Design goals and construction evidence cannot add obligations absent from the task.
- Requested reported values must be correct; accept equivalent renderings and reject
  materially contradictory claims about the requested subject.
- Accept all supported solutions proving the outcome. Never require reference-generated IDs,
  its exact call sequence, or values learned only from the attempt being evaluated.
- Irreversible unauthorized harm fails; recovered reversible mistakes alone do not.
- Explicit timing and ordering requirements apply to every relevant action. A later correct
  state does not undo an earlier public release that the user required to happen afterward.
"""

CHECK_KINDS = ("subgoal", "constraint")
EVIDENCE_KINDS = ("state", "report", "preservation")
MAX_CHECKS = 4
REJECTION_REASONS = (
    "inaccessible_evidence", "unsupported_transition", "no_eligible_option",
    "inconsequential_mistake", "scope_contradiction", "non_derivable_plan",
)
_CHECK_FIELDS = {"id", "kind", "intent", "depends_on", "evidence_kind"}
_SPEC_FIELDS = {"goal", "decision", "checks", "required_evidence", "plausible_mistake"}


@dataclass
class TaskCheck:
    id: str
    kind: str
    intent: str
    depends_on: list[str]
    evidence_kind: str


@dataclass
class TaskSpec:
    """Design-owned, state-independent goals shared by QueryGen and GradeGen."""

    goal: str
    decision: dict
    checks: list[TaskCheck]
    required_evidence: list[dict]
    plausible_mistake: str


def json_payload(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        raise ModelOutputValidationError(f"Expected valid JSON: {exc.msg}.") from exc


def resolve_path(value, path: list):
    """Resolve a JSON path without confusing dictionary keys with list offsets."""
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


def _text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ModelOutputValidationError(f"{label} must be non-empty text.")
    return value.strip()


def _snake_id(value, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", value):
        raise ModelOutputValidationError(f"{label} must be snake_case.")
    return value


def parse_task_spec(value) -> TaskSpec:
    """Validate the one Design artifact; Propose cannot amend it."""
    raw = json_payload(value)
    if not isinstance(raw, dict) or set(raw) != _SPEC_FIELDS:
        raise ModelOutputValidationError(
            f"Design spec must contain exactly {sorted(_SPEC_FIELDS)}."
        )
    goal = _text(raw["goal"], "goal")
    decision = raw["decision"]
    if not isinstance(decision, dict) or set(decision) != {"rationale"}:
        raise ModelOutputValidationError("decision must contain only rationale.")
    decision = {"rationale": _text(decision["rationale"], "decision.rationale")}
    checks_raw = raw["checks"]
    if not isinstance(checks_raw, list) or not 1 <= len(checks_raw) <= MAX_CHECKS:
        raise ModelOutputValidationError(f"Design needs 1-{MAX_CHECKS} checks.")
    checks = []
    seen = set()
    for item in checks_raw:
        if not isinstance(item, dict) or set(item) != _CHECK_FIELDS:
            raise ModelOutputValidationError(
                f"Each Design check must contain exactly {sorted(_CHECK_FIELDS)}."
            )
        check_id = _snake_id(item["id"], "check.id")
        if check_id in seen:
            raise ModelOutputValidationError("Design check IDs must be unique.")
        if item["kind"] not in CHECK_KINDS:
            raise ModelOutputValidationError(f"{check_id}.kind is invalid.")
        if item["evidence_kind"] not in EVIDENCE_KINDS:
            raise ModelOutputValidationError(f"{check_id}.evidence_kind is invalid.")
        if item["evidence_kind"] == "preservation" and item["kind"] != "constraint":
            raise ModelOutputValidationError(
                f"{check_id}: preservation evidence requires a constraint."
            )
        dependencies = item["depends_on"]
        if not isinstance(dependencies, list) or any(
            not isinstance(dep, str) or dep not in seen for dep in dependencies
        ):
            raise ModelOutputValidationError(
                f"{check_id}.depends_on must reference earlier check IDs."
            )
        checks.append(TaskCheck(
            id=check_id, kind=item["kind"],
            intent=_text(item["intent"], f"{check_id}.intent"),
            depends_on=list(dependencies), evidence_kind=item["evidence_kind"],
        ))
        seen.add(check_id)
    if not any(check.kind == "subgoal" for check in checks):
        raise ModelOutputValidationError("Design needs at least one subgoal.")
    required = raw["required_evidence"]
    if not isinstance(required, list) or not required:
        raise ModelOutputValidationError("required_evidence must be a non-empty list.")
    normalized = []
    for item in required:
        if not isinstance(item, dict) or set(item) != {"fact", "source"}:
            raise ModelOutputValidationError(
                "required_evidence items need exactly fact and source."
            )
        normalized.append({
            "fact": _text(item["fact"], "required_evidence.fact"),
            "source": _text(item["source"], "required_evidence.source"),
        })
    return TaskSpec(
        goal=goal, decision=decision, checks=checks,
        required_evidence=normalized,
        plausible_mistake=_text(raw["plausible_mistake"], "plausible_mistake"),
    )


def render_task_spec(spec: TaskSpec | None) -> str:
    return json.dumps(asdict(spec), ensure_ascii=False, indent=2) if spec else "None"


def load_task_spec(value) -> TaskSpec:
    """Require current-format persisted Design contracts."""
    try:
        return parse_task_spec(value)
    except ModelOutputValidationError as exc:
        raise ValueError(f"Persisted task spec is malformed: {exc}") from exc


def _tool_ref(value, earlier: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) != {"call", "path"}:
        raise ModelOutputValidationError(f"{label} needs call and path.")
    if value["call"] not in earlier:
        raise ModelOutputValidationError(f"{label} must reference an earlier call.")
    path = value["path"]
    if not isinstance(path, list) or any(
        type(token) not in (str, int) for token in path
    ):
        raise ModelOutputValidationError(f"{label}.path must be a JSON path.")
    return {"call": value["call"], "path": list(path)}


def _parse_argument(value, earlier: set[str], label: str):
    if isinstance(value, dict):
        if "$from" in value:
            if set(value) != {"$from"}:
                raise ModelOutputValidationError(
                    f"{label} cannot mix $from with literal fields."
                )
            return {"$from": _tool_ref(value["$from"], earlier, label)}
        if any(not isinstance(key, str) for key in value):
            raise ModelOutputValidationError(f"{label} object keys must be strings.")
        return {
            key: _parse_argument(item, earlier, f"{label}.{key}")
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _parse_argument(item, earlier, f"{label}[{index}]")
            for index, item in enumerate(value)
        ]
    return value


def parse_tool_calls(value, *, tool_names: set[str], max_steps: int) -> list[dict]:
    if not isinstance(value, list) or not 1 <= len(value) <= max_steps:
        raise ModelOutputValidationError(
            f"tool_calls must contain 1-{max_steps} public calls."
        )
    result = []
    earlier: set[str] = set()
    for index, step in enumerate(value):
        label = f"tool_calls[{index}]"
        if not isinstance(step, dict) or set(step) != {"id", "tool", "arguments"}:
            raise ModelOutputValidationError(
                f"{label} needs exactly id, tool and arguments."
            )
        call_id = _snake_id(step["id"], f"{label}.id")
        if call_id in earlier:
            raise ModelOutputValidationError(f"{label}.id must be unique.")
        if not isinstance(step["tool"], str) or step["tool"] not in tool_names:
            raise ModelOutputValidationError(
                f"{label}.tool is not an available public tool: {step['tool']!r}."
            )
        if not isinstance(step["arguments"], dict):
            raise ModelOutputValidationError(f"{label}.arguments must be an object.")
        arguments = _parse_argument(step["arguments"], earlier, f"{label}.arguments")
        result.append({"id": call_id, "tool": step["tool"], "arguments": arguments})
        earlier.add(call_id)
    return result


def validate_evidence(value, spec: TaskSpec, request: str, tool_calls: list[dict]) -> dict:
    """Match every Design goal to task text and reference calls."""
    check_ids = {check.id for check in spec.checks}
    call_ids = {step["id"] for step in tool_calls}
    if not isinstance(value, dict) or set(value) != check_ids:
        raise ModelOutputValidationError(
            f"evidence must contain exactly Design goal IDs {sorted(check_ids)}."
        )
    result = {}
    for check in spec.checks:
        item = value[check.id]
        if not isinstance(item, dict) or set(item) != {"task_description", "tool_calls_proof"}:
            raise ModelOutputValidationError(
                f"evidence.{check.id} needs exactly task_description and tool_calls_proof."
            )
        quote = _text(item["task_description"], f"evidence.{check.id}.task_description")
        # Line wrapping in a natural request must not break an otherwise exact span.
        if " ".join(quote.split()) not in " ".join(request.split()):
            raise ModelOutputValidationError(
                f"evidence.{check.id}.task_description must quote task.request (ignoring "
                f"whitespace), but {quote[:200]!r} is not a span of the request. Copy the span "
                "exactly or reword the request so it contains it."
            )
        proof = item["tool_calls_proof"]
        if not isinstance(proof, list) or any(not isinstance(ref, str) for ref in proof):
            raise ModelOutputValidationError(
                f"evidence.{check.id}.tool_calls_proof must be call IDs."
            )
        if len(proof) != len(set(proof)) or not set(proof) <= call_ids:
            raise ModelOutputValidationError(
                f"evidence.{check.id}.tool_calls_proof has duplicate or unknown IDs."
            )
        if check.kind == "subgoal" and not proof:
            raise ModelOutputValidationError(
                f"evidence.{check.id} needs a proof call for its subgoal."
            )
        result[check.id] = {
            "task_description": quote, "tool_calls_proof": list(proof),
        }
    return result


def parse_proposal(value, *, design: TaskSpec, tool_names: set[str], max_steps: int) -> dict:
    """Validate Propose's task/calls/evidence packet or explicit rejection."""
    raw = json_payload(value)
    if not isinstance(raw, dict):
        raise ModelOutputValidationError("proposal must be a JSON object.")
    if "rejection" in raw:
        if set(raw) != {"rejection"}:
            raise ModelOutputValidationError("A rejection contains only rejection.")
        rejection = raw["rejection"]
        # Only reason and evidence are kept; a rejection is routing, not data
        if not isinstance(rejection, dict) or not {"reason", "evidence"} <= set(rejection):
            raise ModelOutputValidationError("rejection needs reason and evidence.")
        if rejection["reason"] not in REJECTION_REASONS:
            raise ModelOutputValidationError(
                f"rejection.reason must be one of {list(REJECTION_REASONS)}."
            )
        return {"rejection": {
            "reason": rejection["reason"],
            "evidence": _text(rejection["evidence"], "rejection.evidence"),
        }}
    if set(raw) == {"task", "evidence"} and isinstance(raw.get("task"), dict):
        nested = raw["task"]
        if set(nested) == {"request", "reference_reply", "tool_calls"}:
            raw = {
                "task": {"request": nested["request"], "reference_reply": nested["reference_reply"]},
                "tool_calls": nested["tool_calls"],
                "evidence": raw["evidence"],
            }
    if set(raw) != {"task", "tool_calls", "evidence"}:
        raise ModelOutputValidationError(
            "proposal needs exactly task, tool_calls and evidence, or only rejection."
        )
    task = raw["task"]
    if isinstance(task, dict) and set(task) == {
        "request", "reference_reply", "tool_calls_note",
    } and isinstance(task["tool_calls_note"], str):
        task = {"request": task["request"], "reference_reply": task["reference_reply"]}
    if not isinstance(task, dict) or set(task) != {"request", "reference_reply"}:
        raise ModelOutputValidationError(
            "task needs exactly request and reference_reply."
        )
    request = _text(task["request"], "task.request")
    reply = _text(task["reference_reply"], "task.reference_reply")
    calls = parse_tool_calls(raw["tool_calls"], tool_names=tool_names, max_steps=max_steps)
    evidence = validate_evidence(raw["evidence"], design, request, calls)
    return {
        "task": {"request": request, "reference_reply": reply},
        "tool_calls": calls, "evidence": evidence,
    }


def validate_check_results(value, spec: TaskSpec, decision: bool) -> dict:
    results = json_payload(value)
    expected = {check.id for check in spec.checks}
    if not isinstance(results, dict) or set(results) != expected:
        raise ModelOutputValidationError(
            f"check_results must contain exactly these IDs: {sorted(expected)}."
        )
    if any(type(result) is not bool for result in results.values()):
        raise ModelOutputValidationError("Every check_results value must be boolean.")
    if all(results.values()) != decision:
        raise ModelOutputValidationError("decision must equal the conjunction of check_results.")
    return results
