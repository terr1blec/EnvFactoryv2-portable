"""One Design contract and the small, check-aligned Propose packet."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from src.utils.decorator import ModelOutputValidationError


OUTCOME_CONTRACT = """# Shared Outcome Contract
The user request authorizes the work; Design goal IDs organize its verification.
- Grade requested outcomes and explicit prohibitions. State and executed tool calls determine
  Design check labels; no particular workflow is required. Separately, the host checks frozen
  answer_facts for facts the user explicitly asks to be told in the final reply. Prose alone
  cannot prove an action or state outcome.
- Communication and persisted effects are distinct obligations. A state/tool fact alone does not
  prove it was told to the user; never silently replace telling with a persisted artifact.
  For NEW answer_facts use only explicitly requested retrieved/computed id, amount:<code>, or
  number:<unit> deliverables. Routine acknowledgments need no repeated stored statuses. Keep
  legacy frozen delivery contracts enforced. Essential free-form meaning outside this boundary
  remains unsupported; remove only casual Propose-added duties, never a user requirement.
- Incidental reads are not deliverables. An explicit source requirement or exclusion is an
  evidence obligation: establish substantive current source facts before the requested decision,
  through any supported public route or prior current public evidence, not a preferred getter.
- Design goals and construction evidence cannot add obligations absent from the task or from the
  public basis its evidence cites: a policy, tool document or discoverable record that leaves one
  reasonable reading.
- Accept all supported solutions proving the outcome. Never require reference-generated IDs,
  its exact call sequence, or values learned only from the attempt being evaluated.
- Every material requested value and relationship must be covered, including dependent context
  and the meaning inside a compound clause. A broad type, status, count or source identifier
  cannot replace required subject/content; declaring a required field unbound does not waive it.
  Review checks actual compared fields/event facts and dispositions for mandatory stored fields;
  a linked assertion does not cover a mandatory field that any binding declares arbitrary.
- Irreversible unauthorized harm fails; recovered reversible mistakes alone do not.
- Explicit timing and ordering requirements apply to every relevant action. A later correct
  state does not undo an earlier externally visible action the user required to happen afterward.
"""

EVIDENCE_RULES = """# Evidence Selection and Meaning
- Resolve subjects from authoritative opening identities and ownership/foreign keys across
  BOTH opening and final snapshots. Include relevant additions, reparenting, closed/paid records
  and irreversible events. Solver-written labels, notes or citations cannot exclude a protected
  subject. Preserve required existing record identity and unrelated authorized activity.
  A party-wide payment prohibition includes new owned accounts and every linked payment route,
  even when an order's counterparty label disagrees with its destination's actual owner.
- Evidence must entail the requested meaning. Order type, dates, citations, timestamps or delivery
  do not prove required message content or mediation. Require a documented authoritative structured
  outcome/template; arbitrary stored prose, keywords or a fabricated semantic flag cannot replace it.
  An essential unobservable outcome is an unsupported contract, never permission to weaken the ask.
- Compare linked observed facts independently: an accepted quote and its cover must agree on
  actual amount/currency regardless of compliance or another check. Do not pin supported choices
  to the reference amount. Normalize clock instants with moment(); equivalent offsets pass,
  different instants do not. Preserve publicly supported splits, recovery and equivalent routes.
- Declare concrete publicly supported recovery and representation routes in binding.supported_variations.
  Each item has id (simple identifier within this check), kind (recovery or representation), description
  (executable difference and preserved invariants), and sources using the existing request quote,
  public tool, or initial env/path/tool schema. Use [] when no such route is feasible. At most three
  requirements across the whole task fit the existing Contrast allowance; do not declare infeasible
  routes or silently omit a known supported one. Every declared route must be actually executable
  through public tools without refusal AND leave a distinct stable final business state from the
  reference (never declare an in-place draft edit whose final state is identical to the reference,
  or a same-version re-record that the tool rejects). Documentation must justify the difference,
  not a solver's claim of equivalence. Contrast must execute distinct whole-request-correct alternatives.
- Project required active business outcomes separately from correction history. Publicly documented
  voided/superseded drafts are not extra active obligations; keep their identities and relationships
  auditable. Compare authoritative current endpoints and their actual versions, not every historical
  correction to the reference version. Do not pin optional display names, memos, or equivalent public
  representations. Preserve exact mandatory values, event ordering, no-touch and protected records;
  never globally filter statuses or treat restoration as erasing a forbidden event.
- Join the actual authoritative producer and required recipient on complete contracted identity,
  version/predecessor, values and source instant; independently current copies are not agreement.
  Generated IDs are observable: select mismatch rows with actual IDs and expected=[] instead of
  freezing reference allocations. Preserve emission-only ownership when another actor imports;
  prove receipt when the request requires peer agreement, not merely a successful send.
- Keep exact identities, signed/opaque values and required copied payloads exact. Apply only
  publicly justified normalization. For an unordered collection with declared stable business
  IDs, observe complete child rows with those IDs; missing, extra and duplicate members fail.
  Do not sort genuinely ordered wire payloads or pin optional prose to the reference spelling.
"""

CHECK_KINDS = ("subgoal", "constraint")
EVIDENCE_KINDS = ("state", "report", "preservation") # "report" loads legacy packets only
AUTHORED_EVIDENCE_KINDS = ("state", "preservation") # Graders read tool use and state, never the reply
MAX_INITIAL_CHECKS = 5 # Initial Design cap; leaves headroom for depth evolution up to MAX_CHECKS
MAX_CHECKS = 7 # Evolution ceiling (fits inside GradeGen MAX_SUBGOALS = 8)
# A prohibition a do-nothing attempt satisfies rewards no work; Oct 17 easy specs had 3 of 4
MAX_HARD_INITIAL_CHECKS = 4
MAX_PRESERVATION_CHECKS = 2
MIN_LEVERS = 2
MAX_LEVERS = 4
# Design's difficulty rubric: request levers shape the wording, world levers bind to real records
DIFFICULTY_LEVERS = {
    "implicit_reference": "The request identifies records, people or earlier artifacts by context "
        "(history, description, relationship) instead of identifiers, including choosing among similar records.",
    "action_compression": "The request states the outcome and leaves the logically required discovery "
        "and intermediate steps implied.",
    "implicit_constraint": "A constraint follows from the persona, situation or documented policy "
        "with one reasonable reading, instead of being spelled out as a rule.",
    "latent_goal": "A secondary need the context makes necessary is woven in as a natural expectation "
        "instead of an explicit instruction.",
    "affected_set": "The solver must determine which records are in scope.",
    "differential_treatment": "Members of the affected set need different handling based on their attributes.",
    "derivation": "Values follow from documented policy, reference data, calculation or history, not from the request.",
    "reconciliation": "Sources disagree or one is stale; the solver must establish which is authoritative.",
    "ordering": "Explicit before, after or deadline conditions constrain several actions.",
    "prerequisite": "A documented guard refuses the direct action until a prerequisite is satisfied.",
    "history": "The work depends on an artifact or commitment from an earlier turn (never in the first phase).",
}
REQUEST_LEVERS = ("implicit_reference", "action_compression", "implicit_constraint", "latent_goal")
WORLD_LEVERS = tuple(k for k in DIFFICULTY_LEVERS if k not in REQUEST_LEVERS)
REJECTION_REASONS = (
    "inaccessible_evidence", "unsupported_transition", "no_eligible_option",
    "inconsequential_mistake", "scope_contradiction", "non_derivable_plan",
)
_CHECK_FIELDS = {"id", "intent", "evidence_kind", "mistake"}
_LEGACY_CHECK_FIELDS = {"kind", "depends_on"} # Persisted before kind was derived and depends_on dropped
_SPEC_FIELDS = {"goal", "rationale", "levers", "checks"}
_LEGACY_SPEC_FIELDS = {"required_evidence"} # Persisted before it was dropped; no reader


@dataclass
class TaskCheck:
    id: str
    kind: str # Derived: preservation checks are constraints, every other check is a subgoal
    intent: str
    evidence_kind: str
    mistake: str # A plausible substantive failure of this check, realized by Contrast


@dataclass
class TaskSpec:
    """Design-owned, state-independent goals shared by QueryGen and GradeGen."""

    goal: str
    rationale: str
    levers: list[dict] # [{"lever": DIFFICULTY_LEVERS key, "realization": str}]
    checks: list[TaskCheck]
    required_evidence: list[dict] = field(default_factory=list) # Legacy: loaded from stored specs, never authored or read


def json_payload(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value, object_pairs_hook=unique_json_keys)
    except json.JSONDecodeError as exc:
        raise ModelOutputValidationError(f"Expected valid JSON: {exc.msg}.") from exc


def unique_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ModelOutputValidationError(f"Duplicate JSON key {key!r}; provide each field once.")
        result[key] = value
    return result


def _container_hint(value) -> str:
    """What a failed path step found instead, so one correction suffices."""
    if isinstance(value, dict):
        return f"an object with keys {sorted(value)[:12]}"
    if isinstance(value, list):
        return f"a list of {len(value)} items (index it with an integer)"
    return f"a {type(value).__name__} value"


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
            raise ModelOutputValidationError(
                f"Evidence path does not resolve: {path!r}; step {token!r} meets {_container_hint(value)}."
            )
    return value


def _text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ModelOutputValidationError(f"{label} must be non-empty text.")
    return value.strip()


def _snake_id(value, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", value):
        raise ModelOutputValidationError(f"{label} must be snake_case.")
    return value


def validate_hard_lever_mix(levers: list[dict]) -> None:
    """Check already-validated levers, independently of initial Design's check floors."""
    names = {item["lever"] for item in levers}
    if len(names.intersection(WORLD_LEVERS)) < 2 or not names.intersection(REQUEST_LEVERS):
        raise ModelOutputValidationError("Hard Design needs at least two world levers and one request lever.")


def parse_task_spec(
    value, *, authoring: bool = False, max_preservation: int = MAX_PRESERVATION_CHECKS, max_checks: int = MAX_CHECKS,
    difficulty_tier: str = "standard",
) -> TaskSpec:
    """Validate the one Design artifact; Propose cannot amend it. Size bounds apply when authoring."""
    raw = json_payload(value)
    allowed_spec = _SPEC_FIELDS if authoring else _SPEC_FIELDS | _LEGACY_SPEC_FIELDS
    if not isinstance(raw, dict) or not _SPEC_FIELDS <= set(raw) <= allowed_spec:
        detail = []
        if isinstance(raw, dict):
            extra = sorted(set(raw) - allowed_spec)
            missing = sorted(_SPEC_FIELDS - set(raw))
            if extra:
                detail.append(f"unexpected keys: {extra} — remove them")
            if missing:
                detail.append(f"missing keys: {missing}")
        suffix = f" ({'; '.join(detail)})" if detail else ""
        raise ModelOutputValidationError(
            f"Design spec must contain exactly {sorted(_SPEC_FIELDS)}{suffix}."
        )
    goal = _text(raw["goal"], "goal")
    levers_raw = raw["levers"]
    if not isinstance(levers_raw, list) or not MIN_LEVERS <= len(levers_raw) <= MAX_LEVERS:
        raise ModelOutputValidationError(f"levers needs {MIN_LEVERS} to {MAX_LEVERS} difficulty levers.")
    levers = []
    for item in levers_raw:
        if not isinstance(item, dict) or set(item) != {"lever", "realization"}:
            keys = sorted(item) if isinstance(item, dict) else type(item).__name__
            raise ModelOutputValidationError(f"Each lever needs exactly lever and realization, not {keys}.")
        if item["lever"] not in DIFFICULTY_LEVERS:
            raise ModelOutputValidationError(
                f"lever must be one of {list(DIFFICULTY_LEVERS)}, not {item['lever']!r}."
            )
        if any(item["lever"] == seen_lever["lever"] for seen_lever in levers):
            raise ModelOutputValidationError(f"lever {item['lever']} is listed twice.")
        levers.append({
            "lever": item["lever"],
            "realization": _text(item["realization"], f"{item['lever']}.realization"),
        })
    hard = authoring and difficulty_tier == "hard"
    if hard:
        validate_hard_lever_mix(levers)
    checks_raw = raw["checks"]
    if not isinstance(checks_raw, list) or not checks_raw or (authoring and len(checks_raw) > max_checks):
        raise ModelOutputValidationError(f"Design needs 1-{max_checks} checks." if authoring else "Design needs checks.")
    checks = []
    seen = set()
    for item in checks_raw:
        allowed = _CHECK_FIELDS if authoring else _CHECK_FIELDS | _LEGACY_CHECK_FIELDS
        if not isinstance(item, dict) or not _CHECK_FIELDS <= set(item) <= allowed:
            raise ModelOutputValidationError(
                f"Each Design check must contain exactly {sorted(_CHECK_FIELDS)}."
            )
        check_id = _snake_id(item["id"], "check.id")
        if check_id in seen:
            raise ModelOutputValidationError("Design check IDs must be unique.")
        if item["evidence_kind"] not in (AUTHORED_EVIDENCE_KINDS if authoring else EVIDENCE_KINDS):
            raise ModelOutputValidationError(
                f"{check_id}.evidence_kind must be one of "
                f"{list(AUTHORED_EVIDENCE_KINDS if authoring else EVIDENCE_KINDS)}: Design checks use state/tool "
                "evidence; the host separately checks requested typed reply facts through binding.answer_facts. "
                "Unsupported reply meaning must not be replaced with a stored-state proxy."
            )
        kind = item.get("kind") or ("constraint" if item["evidence_kind"] == "preservation" else "subgoal")
        if kind not in CHECK_KINDS:
            raise ModelOutputValidationError(f"{check_id}.kind is invalid.")
        checks.append(TaskCheck(
            id=check_id, kind=kind,
            intent=_text(item["intent"], f"{check_id}.intent"),
            evidence_kind=item["evidence_kind"],
            mistake=_text(item["mistake"], f"{check_id}.mistake"),
        ))
        seen.add(check_id)
    if hard and (len(checks) < 3 or sum(c.evidence_kind == "state" for c in checks) < 2):
        raise ModelOutputValidationError("Hard Design needs at least three checks including two state subgoals.")
    if not any(check.kind == "subgoal" for check in checks):
        raise ModelOutputValidationError("Design needs at least one state check.")
    if authoring and sum(check.evidence_kind == "preservation" for check in checks) > max_preservation:
        raise ModelOutputValidationError(
            f"Design allows at most {max_preservation} preservation checks: keep the prohibitions the "
            "request tempts a solver to break and spend the rest on state outcomes."
        )
    return TaskSpec(
        goal=goal, rationale=_text(raw["rationale"], "rationale"), levers=levers,
        checks=checks, required_evidence=list(raw.get("required_evidence") or []),
    )


def render_design_brief(spec: TaskSpec) -> str:
    """What Propose realizes: no mistakes or rationale, which it would otherwise pre-empt in the request."""
    return json.dumps({
        "goal": spec.goal,
        "levers": spec.levers,
        "checks": [
            {"id": check.id, "evidence_kind": check.evidence_kind, "intent": check.intent}
            for check in spec.checks
        ],
    }, ensure_ascii=False, separators=(",", ":"))


def render_checks(spec: TaskSpec | None, *, mistakes: bool = True) -> str:
    """Only the checks: grading and labeling roles must not read goal, levers or evidence plans as obligations."""
    if not spec:
        return "None"
    fields = ("id", "kind", "evidence_kind", "intent", *(("mistake",) if mistakes else ()))
    return json.dumps(
        [{name: getattr(check, name) for name in fields} for check in spec.checks],
        ensure_ascii=False, separators=(",", ":"),
    )


def load_task_spec(value) -> TaskSpec:
    """Require current-format persisted Design contracts."""
    try:
        return parse_task_spec(value)
    except ModelOutputValidationError as exc:
        raise ValueError(f"Persisted task spec is malformed: {exc}") from exc


def _tool_ref(value, earlier: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) != {"call", "path"}:
        raise ModelOutputValidationError(f"{label} needs call and path.")
    if not isinstance(value["call"], str):
        raise ModelOutputValidationError(f"{label}.call must be the string ID of an earlier call.")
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


_ELLIPSIS = re.compile(r"\.{3}|\u2026")
_QUOTE_PUNCTUATION = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def quotes_request(quote: str, request: str) -> bool:
    """Whether `quote` is a span of `request`, or ordered spans joined by an ellipsis; whitespace, case and typographic punctuation are free."""
    haystack, start = " ".join(request.translate(_QUOTE_PUNCTUATION).split()).casefold(), 0
    segments = [" ".join(part.translate(_QUOTE_PUNCTUATION).split()).casefold() for part in _ELLIPSIS.split(quote)]
    segments = [part for part in segments if part]
    for part in segments:
        found = haystack.find(part, start)
        if found < 0:
            return False
        start = found + len(part)
    return bool(segments)


def validate_evidence(value, spec: TaskSpec, request: str, *, authoring: bool = True,
                      require_bindings: bool = False, tools: set[str] | None = None) -> dict:
    """Ground every Design check in a request quote, a public basis, or both."""
    check_ids = {check.id for check in spec.checks}
    if not isinstance(value, dict) or set(value) != check_ids:
        got = set(value) if isinstance(value, dict) else set()
        detail = ""
        if isinstance(value, dict):
            missing, extra = sorted(check_ids - got), sorted(got - check_ids)
            parts = [*(f"missing={missing}" for _ in (1,) if missing), *(f"unexpected={extra}" for _ in (1,) if extra)]
            detail = f" ({', '.join(parts)})" if parts else ""
        raise ModelOutputValidationError(
            f"evidence must contain exactly Design goal IDs {sorted(check_ids)}{detail}."
        )
    result = {}
    unquoted = []
    for check in spec.checks:
        item = value[check.id]
        if not authoring and isinstance(item, dict):
            # Stored packets carry tool_calls_proof from before it was dropped
            item = {key: item[key] for key in item if key != "tool_calls_proof"}
        if not isinstance(item, dict):
            raise ModelOutputValidationError(f"evidence.{check.id} must be an object.")
        unknown = sorted(set(item) - {"task_description", "basis", "binding"})
        if unknown:
            raise ModelOutputValidationError(
                f"evidence.{check.id} has unsupported fields {unknown}; allowed fields are "
                "task_description, basis and binding. Put assertions and allowed_variation inside binding."
            )
        if not {"task_description", "basis"} & set(item):
            raise ModelOutputValidationError(
                f"evidence.{check.id} needs task_description, basis, or both."
            )
        entry = {}
        if "task_description" in item:
            quote = _text(item["task_description"], f"evidence.{check.id}.task_description")
            if not quotes_request(quote, request):
                unquoted.append(f"evidence.{check.id}.task_description {quote[:200]!r}")
            entry["task_description"] = quote
        if "basis" in item:
            entry["basis"] = _text(item["basis"], f"evidence.{check.id}.basis")
        if require_bindings and "binding" not in item:
            raise ModelOutputValidationError(f"evidence.{check.id} needs a reviewed binding.")
        if "binding" in item:
            from src.gen.grade_gen.bindings import validate_binding
            _reject_binding_plan_refs(item["binding"], f"evidence.{check.id}.binding")
            entry["binding"] = validate_binding(item["binding"], request, tools=tools)
        result[check.id] = entry
    if unquoted:
        # Every offender at once: a single retry must be able to fix them all
        raise ModelOutputValidationError(
            "task_description must quote task.request (ignoring whitespace and letter case; '...' may "
            "join separate spans in order). These are not spans of the request: " + "; ".join(unquoted)
            + ". Copy each span exactly, reword the request so it contains it, or give a basis instead."
        )
    return result


def _reject_binding_plan_refs(value, label: str) -> None:
    """Plan references are executable arguments, never literal binding comparisons."""
    if isinstance(value, dict):
        if "$from" in value:
            raise ModelOutputValidationError(
                f"{label} cannot contain $from plan references; use relationship assertions for generated identities."
            )
        for key, item in value.items():
            _reject_binding_plan_refs(item, f"{label}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_binding_plan_refs(item, f"{label}[{index}]")


def check_phrase(item: dict) -> str:
    """One check's grounding as graders read it: the request quote, else its public basis."""
    if item.get("task_description"):
        return item["task_description"]
    return f"(implied, not stated in the request) {item['basis']}"


def _answer_fact_rows(assertions: dict, fact: dict) -> list[dict]:
    """Delivery rows are an unordered multiset, just like their frozen assertion."""
    rows = [{field: row[field] for field in fact["fields"]}
            for row in assertions.get(fact["assertion"], {}).get("expected", [])]
    return sorted(rows, key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False))


def parse_proposal(value, *, design: TaskSpec, tool_names: set[str], max_steps: int,
                   require_bindings: bool = False, existing_evidence: dict | None = None) -> dict:
    """Validate new proposals, preserving unchanged inherited legacy answer-fact contracts."""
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
            "proposal needs exactly task, tool_calls and evidence, or only rejection. "
            f"Got top-level keys: {sorted(raw, key=str)}. "
            "tool_calls and evidence must be siblings of task, not nested within it."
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
    evidence = validate_evidence(raw["evidence"], design, request,
                                 require_bindings=require_bindings, tools=tool_names)
    for check_id, entry in evidence.items():
        binding = entry.get("binding", {})
        previous = (existing_evidence or {}).get(check_id, {}).get("binding", {})
        old_assertions = {item["id"]: item for item in previous.get("assertions", [])}
        assertions = {item["id"]: item for item in binding.get("assertions", [])}
        for fact in binding.get("answer_facts", []):
            # Quote-only refreshes may retain an inherited delivery obligation, but a new
            # field/type or changed expected row must meet the new authoring boundary.
            old = next((item for item in previous.get("answer_facts", [])
                        if item["assertion"] == fact["assertion"]), None)
            inherited = (old is not None and old["key"] == fact["key"] and old["fields"] == fact["fields"]
                         and _answer_fact_rows(old_assertions, fact) == _answer_fact_rows(assertions, fact))
            if inherited:
                continue
            for name, kind in fact["fields"].items():
                if kind != "id" and not kind.startswith(("amount:", "number:")):
                    raise ModelOutputValidationError(
                        f"New answer_facts {check_id}/{fact['assertion']}.{name} must use id, "
                        "amount:<code> or number:<unit> for an explicitly requested deliverable, "
                        f"not {kind!r}. Do not replace natural explanations with status/reason regexes."
                    )
    return {
        "task": {"request": request, "reference_reply": reply},
        "tool_calls": calls, "evidence": evidence,
    }


def validate_check_results(value, spec: TaskSpec, decision: bool) -> dict:
    results = json_payload(value)
    expected = {check.id for check in spec.checks}
    if not isinstance(results, dict) or set(results) != expected:
        detail = ""
        if isinstance(results, dict):
            got = set(results)
            missing, extra = sorted(expected - got), sorted(got - expected)
            parts = [*(f"missing={missing}" for _ in (1,) if missing), *(f"unexpected={extra}" for _ in (1,) if extra)]
            detail = f" ({', '.join(parts)})" if parts else ""
        raise ModelOutputValidationError(
            f"check_results must contain exactly these IDs: {sorted(expected)}{detail}."
        )
    if any(type(result) is not bool for result in results.values()):
        raise ModelOutputValidationError("Every check_results value must be boolean.")
    expected_decision = all(results.values())
    if expected_decision != decision:
        raise ModelOutputValidationError(
            "decision must equal the conjunction of check_results "
            f"(all(check_results.values()) is {str(expected_decision).lower()}, "
            f"got <decision>{str(decision).lower()}</decision>; output <evidence> and <check_results> first, "
            f"then set <decision>{str(expected_decision).lower()}</decision> based ONLY on <check_results>, "
            "even when <request_satisfied> is false)."
        )
    return results
