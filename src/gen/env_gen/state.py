from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

STATIC_IDS = ("S1",)
LIVE_IDS = ("L1", "L2", "L3", "L4", "L5", "L6")
# Host tool that moves the Judge's world clock; never evidence for an item
ADVANCE_TIME = "advance_time"


class JudgeEvidenceError(ValueError):
    """Structured Judge claims contradicted by controller-owned evidence.

    `defects` names failures the implementation caused; the rest are calls the Judge omitted.
    """

    def __init__(
        self,
        items: Dict[str, Dict[str, Any]],
        failures: Dict[str, str],
        defects: Optional[Set[str]] = None,
    ) -> None:
        self.items = items
        self.failures = failures
        self.defects = defects or set()
        super().__init__(
            "Judge evidence is invalid: "
            + " ".join(f"[{item_id}] {message}" for item_id, message in failures.items())
        )


def render_guidelines(guidelines: List[str]) -> str:
    """Render guidelines with [G*], or "None" if there are none."""
    if not guidelines:
        return "None"
    return "\n".join(f"[G{i}] {item}" for i, item in enumerate(guidelines, 1))


def expected_checklist_ids(n_guidelines: int) -> List[str]:
    """Return every result ID required from the Judge."""
    return list(STATIC_IDS) + list(LIVE_IDS) + [
        f"G{i}" for i in range(1, n_guidelines + 1)
    ]


def _validate_results(
    raw: Any,
    expected_ids: List[str],
    *,
    final: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Validate and normalize the Judge's structured result list."""
    if not isinstance(raw, list):
        raise ValueError("Results must be a JSON array.")

    errors: List[str] = []
    items: Dict[str, Dict[str, Any]] = {}
    allowed_keys = {"id", "decision", "evidence", "feedback", "target"}

    for index, raw_item in enumerate(raw):
        if not isinstance(raw_item, dict):
            errors.append(f"Result {index} must be an object.")
            continue

        unexpected = sorted(set(raw_item) - allowed_keys)
        if unexpected:
            errors.append(
                f"Result {index} has unexpected fields: {', '.join(unexpected)}."
            )

        item_id = raw_item.get("id")
        decision = raw_item.get("decision")
        evidence = raw_item.get("evidence")
        feedback = raw_item.get("feedback")
        target = raw_item.get("target", "code")

        if not isinstance(item_id, str) or not item_id:
            errors.append(f"Result {index} id must be a non-empty string.")
            continue
        if item_id in items:
            errors.append(f"Duplicate result {item_id}.")
            continue
        if not isinstance(decision, bool):
            errors.append(f"Result {index} decision must be true or false.")
        if not isinstance(evidence, str) or not evidence.strip():
            errors.append(f"Result {index} evidence must be a non-empty string.")
        if decision is False and (
            not isinstance(feedback, str) or not feedback.strip()
        ):
            errors.append(f"Result {index} requires feedback when false.")
        if "target" in raw_item and (decision is not False or not isinstance(target, str) or target not in {"code", "draft"}):
            errors.append(f"Result {index} target is only allowed on FAIL and must be code or draft.")
        if decision is True and "feedback" in raw_item:
            # Passing findings often carry an empty placeholder from the
            # model. Normalize that semantically empty field away, while
            # retaining strict rejection of substantive contradictory text.
            if final and isinstance(feedback, str) and feedback.strip():
                decision = False # A final audit cannot be re-asked; the named defect stands
            elif not isinstance(feedback, str) or feedback.strip():
                errors.append(f"Result {index} must omit feedback when true.")

        item = {
            "id": item_id,
            "decision": decision,
            "evidence": evidence.strip() if isinstance(evidence, str) else "",
        }
        if decision is False:
            item["feedback"] = feedback.strip() if isinstance(feedback, str) else ""
            if target == "draft":
                item["target"] = "draft"
        items[item_id] = item

    missing = [item_id for item_id in expected_ids if item_id not in items]
    unexpected_ids = [item_id for item_id in items if item_id not in expected_ids]
    if missing:
        errors.append(f"Missing required results: {', '.join(missing)}.")
    if unexpected_ids:
        errors.append(f"Unexpected results: {', '.join(unexpected_ids)}.")
    if errors:
        raise ValueError("Judge results are invalid: " + " ".join(errors))
    return items


def validate_judge_output(
    output: Dict[str, Any],
    expected_ids: List[str],
    *,
    tool_ledger: Optional[List[Dict[str, Any]]] = None,
    expected_tool_names: Optional[List[str]] = None,
    prior_passed_ids: Optional[Set[str]] = None,
    prior_successful_tool_names: Optional[Set[str]] = None,
    mixed_l1_tool_names: Optional[Set[str]] = None,
    pre_verified_tools: Optional[Set[str]] = None,
    final: bool = False,
) -> tuple[Dict[str, Dict[str, Any]], bool, str]:
    """Validate the audit and return items, overall decision, and feedback."""
    if not isinstance(output, dict):
        raise ValueError("Judge output must be a structured object.")
    if "results" not in output:
        raise ValueError("Judge output must include <results></results>.")

    items = _validate_results(output["results"], expected_ids, final=final)
    ledger = [entry for entry in (tool_ledger or [])
              if isinstance(entry, dict) and entry.get("tool_name") != ADVANCE_TIME]
    reusable_passes = prior_passed_ids or set()
    evidence_errors: Dict[str, str] = {}
    defects: Set[str] = set()

    def outcome(entry: Dict[str, Any]) -> str:
        value = entry.get("outcome")
        if value in {"success", "rejected", "error"}:
            return value
        return "unknown"

    if not ledger:
        for item_id, item in items.items():
            if item["decision"] is True and item_id.startswith(("L", "G")) and item_id not in reusable_passes:
                evidence_errors[item_id] = "Live result claims PASS, but this attempt made no tool calls."

    l1 = items.get("L1")
    if (
        l1
        and l1["decision"] is True
        and "L1" not in evidence_errors
        and expected_tool_names is not None
    ):
        successful_names = {
            entry.get("tool_name")
            for entry in ledger
            if outcome(entry) == "success"
        }
        fresh_successful_names = set(successful_names)
        if pre_verified_tools:
            successful_names.update(pre_verified_tools)
        if "L1" in reusable_passes:
            # A prior PASS covers only tools actually exercised before the revision.
            successful_names.update(prior_successful_tool_names or set())
        elif l1["evidence"].startswith("Fresh+Reused:"):
            # Mixed reuse never exempts L3/L5 or supplies a fresh call by itself.
            if not fresh_successful_names.intersection(expected_tool_names):
                evidence_errors["L1"] = "Fresh+Reused: L1 requires a fresh successful public tool call."
            successful_names.update(mixed_l1_tool_names or set())
        missing_tools = sorted(set(expected_tool_names) - successful_names)
        if missing_tools:
            evidence_errors["L1"] = (
                "L1 is not backed by a successful call for every tool; missing: "
                + ", ".join(missing_tools)
                + "."
            )

    l3 = items.get("L3")
    if l3 and l3["decision"] is True:
        def state_unchanged(entry: Dict[str, Any]) -> bool:
            before_hash = entry.get("before_state_hash")
            return (
                isinstance(before_hash, str)
                and bool(before_hash)
                and before_hash == entry.get("after_state_hash")
            )

        unsafe_failures = [
            entry
            for entry in ledger
            if outcome(entry) in {"rejected", "error"} and not state_unchanged(entry)
        ]
        if unsafe_failures:
            probes = ", ".join(
                f"{entry.get('tool_name')}({entry.get('arguments')})"
                for entry in unsafe_failures[:3]
            )
            evidence_errors["L3"] = (
                "L3 cannot PASS because a rejected call changed state, or a crashed "
                f"call changed state or lacks valid before/after state hashes: {probes}."
            )
            defects.add("L3")

        valid_probe = any(
            outcome(entry) == "rejected" and state_unchanged(entry)
            for entry in ledger
        )
        for entry_index, entry in enumerate(ledger):
            if valid_probe:
                break
            repeated_mutation = any(
                prior.get("tool_name") == entry.get("tool_name")
                and prior.get("arguments") == entry.get("arguments")
                and outcome(prior) == "success"
                and prior.get("before_state_hash") != prior.get("after_state_hash")
                and prior.get("after_state_hash") == entry.get("before_state_hash")
                for prior in ledger[:entry_index]
            )
            if state_unchanged(entry) and repeated_mutation:
                valid_probe = True
        if not valid_probe and "L3" not in reusable_passes and "L3" not in defects:
            evidence_errors["L3"] = (
                "L3 is not backed by a rejected or no-op probe whose state hash "
                "remained unchanged."
            )

    l5 = items.get("L5")
    if l5 and l5["decision"] is True and "L5" not in reusable_passes and not any(
        outcome(entry) == "rejected" for entry in ledger
    ):
        evidence_errors["L5"] = (
            "L5 is not backed by at least one rejected invalid-input call. A refusal is recognized by "
            "a top-level `error` key, `success: false`, or a body of only error fields with an error-like `code` or a 400-599 `status`."
        )

    if evidence_errors:
        raise JudgeEvidenceError(items, evidence_errors, defects)

    failed = [item for item in items.values() if item["decision"] is False]
    feedback = "\n".join(
        f"[{item['id']}] {item['feedback']}" for item in failed
    )
    return items, not failed, feedback


def validate_check_waivers(raw: Any, findings: List[str]) -> Dict[str, str]:
    """Accept only explicit reasons for exact, currently waivable findings."""
    if not isinstance(raw, dict):
        raise ValueError("check_waivers must be a JSON object mapping exact findings to reasons.")
    waivers = {}
    for finding, reason in raw.items():
        if finding not in findings:
            raise ValueError(f"check_waivers names an unknown or nonwaivable finding: {finding!r}.")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"check_waivers requires a nonempty auditable reason for {finding!r}.")
        waivers[finding] = reason.strip()
    return waivers


@dataclass
class Verdict:
    """Validated findings from one complete or partial Judge audit."""

    decision: bool = False
    feedback: str = ""
    items: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    trajectory: List[Dict[str, object]] = field(default_factory=list)
    tool_ledger: List[Dict[str, Any]] = field(default_factory=list)
    successful_tool_names: Set[str] = field(default_factory=set)
    code_hash: str = ""
    default_state_hash: str = ""
    check_findings: List[str] = field(default_factory=list)
    incomplete: bool = False # Partial audits may retain concrete failures, never unproven PASSes
    check_waivers: Dict[str, str] = field(default_factory=dict)
    check_resolutions: Dict[str, Dict[str, str]] = field(default_factory=dict)


def verdict_artifact(verdict: Optional[Verdict]) -> dict:
    """Return persisted fields for a validated Judge pass."""
    return {
        "decision": verdict.decision if verdict else None,
        "feedback": verdict.feedback if verdict else "",
        "checklist_items": list(verdict.items.values()) if verdict else [],
        "tool_ledger": verdict.tool_ledger if verdict else [],
        "trajectory": verdict.trajectory if verdict else [],
        "code_hash": verdict.code_hash if verdict else "",
        "default_state_hash": verdict.default_state_hash if verdict else "",
        "check_findings": verdict.check_findings if verdict else [],
    }
