"""One Design contract and the small, check-aligned Propose packet."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from src.utils.decorator import ModelOutputValidationError


OUTCOME_CONTRACT = """# Shared Outcome Contract
The user request authorizes the work; Design goal IDs organize its verification.
- Grade requested outcomes and explicit prohibitions. State and the executed tool calls prove
  completion; the final reply is never graded, and no particular workflow is required.
- Incidental reads are not deliverables. An explicit source requirement or exclusion is an
  evidence obligation: establish substantive current source facts before the requested decision,
  through any supported public route or prior current public evidence, not a preferred getter.
- Design goals and construction evidence cannot add obligations absent from the task or from the
  public basis its evidence cites: a policy, tool document or discoverable record that leaves one
  reasonable reading.
- Check the public contract's JOINT satisfiability before authoring a reference. A tool's need to
  renumber or omit an unavailable course is not permission to break preservation or omit that course.
  Reject unsupported Design; a private exception cannot amend the frozen original request.
- Communication is not a state artifact: "hold AND tell me the unresolved digits" has two material
  components. Required reply content is unsupported here even when a tool knows the answer. Only an
  explicitly requested persisted deliverable can be graded as one; never silently replace telling.
- Accept all supported solutions proving the outcome. Never require reference-generated IDs,
  its exact call sequence, or values learned only from the attempt being evaluated.
- Every material requested value and relationship must be covered, including dependent context
  and the meaning inside a compound clause. A broad type, status, count or source identifier
  cannot replace required subject/content. Review links mandatory fields to actual comparisons;
  incidental reference choices are advisory facts, never proof of coverage or authorization.
  Free generated spelling is distinct from required identity/equality; neither can excuse a gap.
- A publicly required full-content digest/byte count is not optional caller metadata. Bind complete
  authoritative bytes, their UTF-8 size and computed digest. Declared/stored equality does not prove
  authenticity. A preview alone cannot support full-artifact claims; reject unsupported evidence.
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
- Evidence must entail the requested meaning. Exact copying of an authoritative title, scope,
  body or payload is a value comparison, including text. A writer's caller-supplied arguments are
  not a guarantee it copies from that source; compare the material source and recipient values.
  Newly authored free prose is different: its required facts/relevance need independent structured
  evidence or a public template, not a kind/status/pointer, nonempty note or semantic flag.
  An essential unobservable outcome is unsupported, never permission to weaken the ask.
- Separate source correctness, faithful receiver transfer, event-time evidence and final completion.
  A copy check compares the actual producer/receiver pair even when a separate source check fails.
  Capture-time facts use immutable creation/event evidence, not a later overwritten final note.
  Whole-request success still requires every obligation and the collateral guard.
- Compare linked observed facts independently: an accepted quote and its cover must agree on
  actual amount/currency regardless of compliance or another check. Do not pin supported choices
  to the reference amount. Normalize clock instants with moment(); equivalent offsets pass,
  different instants do not. Preserve publicly supported splits, recovery and equivalent routes.
- Distinguish final net from signed change: settlement/credit deltas accumulate against their
  authentic opening balance; final owed totals and peer mirrors compare the resulting net.
  Preserve the adjustment history and reject wrong-source, wrong-amount or unrelated changes.
- Current lineage means the actual live predecessor chain, not this reference's generated
  predecessor or number of corrections. Preserve required retired originals/history separately.
  Distinguish a genuine correction of a wrong fact from gratuitous identical-fact supersession.
  One rejected recovery example cannot justify banning every cancelled/superseded predecessor;
  inspect its actual reason, changed facts, public route and any forbidden commitment separately.
- A public interval permits every instant in that interval, not just the reference timestamp;
  a required source timestamp must still match its actual producer. Required partial order
  constrains only the named dependencies, not unrelated actions or all successful-call positions.
- Each partial check owns its own intent. Do not append a whole-batch footing assertion to an
  unrelated line-level check: place global totals/completeness with their owning Design intent.
  Whole-request success requires the global outcome as well as every independent local outcome.
- For a whole-set reconciliation, examine every member against its pinned public terms and
  published calculation or authoritative public preview, not merely the planned discrepancies.
  Private Seed descriptions, a claim that other rows are clean, and historical posted totals are
  not proof of correctness. Apply each documented rule to its own component: late-fee grace does
  not waive separately billed elapsed hours. Preserve old postings as history while correcting
  every provable error; never rewrite the history or narrow the public set to fit the reference.
- Join the actual authoritative producer and required recipient on complete contracted identity,
  version/predecessor, values and source instant; independently current copies are not agreement.
  A recipient artifact's own revision is not its source's revision: follow the explicit source
  foreign-key/version pair. A publication/read instant copied from another desk is source data,
  not optional local bookkeeping merely because the writer accepts a caller-supplied timestamp.
  Generated IDs are observable: select mismatch rows with actual IDs and expected=[] instead of
  freezing reference allocations. Preserve emission-only ownership when another actor imports;
  prove receipt when the request requires peer agreement, not merely a successful send.
- Keep exact identities, signed/opaque values and required copied payloads exact. For a derived
  native view, reproduce its actual selection/equivalence rules (including documented filter
  trimming/case handling), not a similar-looking comparator. Test a permitted representation and
  a materially different value separately; normalization is not a global string-folding license.
  For an unordered collection with stable business IDs, observe complete child rows with those IDs;
  missing, extra and duplicate members fail. Do not sort genuinely ordered wire payloads or pin
  optional prose to the reference spelling. Optional unordered_fields applies only to the OUTER
  multiset of named projected lists, such as code memberships; dish positions, recipe steps,
  nested inner sequences, duplicates, value types and literal signed wires remain strict.
"""

# Semantic labels describe success conditions, not evidence kinds, extra checks or reward weights.
CHECK_SEMANTIC_DIMENSIONS = {
    "outcome_correctness": "The requested business result is actually effective with its material values.",
    "identity_relation": "The correct subjects, owners and linked counterparts satisfy the requested relationship.",
    "set_completeness": "The entire required set is handled, without missing, extra or duplicate members.",
    "joint_feasibility": "The whole solution satisfies coupled totals, capacity, exclusivity and dependencies.",
    "optimality": "The solution meets a publicly requested comparison objective, not merely feasible bounds.",
    "temporal_validity": "The applicable as-of time, validity window and required event order hold.",
    "source_fidelity": "The recipient faithfully carries the actual authoritative source's material content.",
    "authority_lineage": "The applicable authority, version and real predecessor chain support the outcome.",
    "recovery": "A supported correction restores the required outcome without forbidden irreversible effects.",
    "preservation": "A meaningful protected commitment or prohibition remains satisfied independently of new work.",
}

TASK_QUALITY_GUIDANCE = """# Three-tier task rubrics (no combined score)
- Tier 1 gates: grounded solvability, well-posed acceptability, and intent completeness. Necessary
  facts/rules must be public and an authorized executable path must exist. Accept multiple equally
  valid solutions unless a public business rule requires a tie-break. Missing authority, an
  unarbitrated contradiction or an omitted obligation is fail/unresolved, never a hard-task success.
  Review expresses these gates in its existing check verdicts and clause coverage/satisfiable fields;
  no new scoring report is required. Unresolved essential evidence must not be waived as style.
- Tier 2 profiles: semantic difficulty, active discovery, state consequence, naturalness and goal
  coherence. Describe consequential residual choices and evidence-driven exploration, not calls,
  writes, check counts or state size. Goals must serve one real business purpose; unrelated chores
  and hidden user-known facts are not difficulty. Naturalness/coherence cannot be compensated by
  more levers. Material ambiguity/conflicting obligations belong to Tier 1, not a quality-only waiver.
  Routine execution with zero residual decisions remains useful and legitimate.
- Tier 3 corpus goals: vary actual decision mechanisms, evidence dependencies and constraint
  relationships within supported capabilities. Domain/name/number/wording changes alone are not new
  semantic coverage. Targets, Review reports, host-supported references, independent reviews and
  solver observations are distinct evidence levels. Valid IDs are not host semantic proof; empirical
  teacher/student difficulty stays unmeasured until separately calibrated with real solver evidence.
"""

OUTCOME_CHECK_GUIDANCE = """# Outcome-first semantic coverage
Start with the business outcome and all material obligations, then organize checks around independently
meaningful results and plausible wrong alternatives. Semantic dimensions are labels on those intents,
not quotas: one check may own several dimensions, and ordinary outcome correctness alone can be valid.
- Cover correct identity/relationships and complete affected sets, not just created rows or statuses.
  Equal-amount payments for different people need identity plus set coverage, not one check per row.
- Keep coupled budget/capacity/time constraints together: individually feasible assignments can be
  jointly wrong. Highest/lowest/priority requests need optimality, not only a value within bounds.
  An explicit minimum=1 and unbounded maximum must not degrade to merely covering today's headcount.
- Distinguish source correctness from faithful receiver transfer when each is a genuine obligation;
  join actual source identity, version and content. Capture effective time and real lineage, permit
  authorized recovery, and preserve only genuine still-valid commitments or explicit prohibitions.
- One core decision counts once across lookup/write/publish/mirror. Do not pad checks, split easy
  follow-through to dilute the core reward share, or relabel core work as preservation to game credit.
  Compare the partial-completion case where the core is wrong but easy ancillary results are right.
  Reward remains the existing unweighted subgoal fraction subject to constraints/collateral; splitting
  checks does NOT automatically conserve that fraction. Reorganize by business value or flag the
  limitation, never omit obligations or change the formula. Existing 5/7/2 authoring caps remain ceilings.
- During repair keep the original request's known facts, scope and obligations. Neither fewer checks
  nor a harder-looking task justifies weakening the request, hiding answers the user genuinely knows,
  creating inaccessible evidence, forcing a reference-only solution or adding unrelated work.
"""

CHECK_KINDS = ("subgoal", "constraint")
EVIDENCE_KINDS = ("state", "report", "preservation") # "report" loads legacy packets only
AUTHORED_EVIDENCE_KINDS = ("state", "preservation") # Graders read tool use and state, never the reply
MAX_INITIAL_CHECKS = 5 # Initial Design cap; leaves headroom for depth evolution up to MAX_CHECKS
MAX_CHECKS = 7 # Evolution ceiling (fits inside GradeGen MAX_SUBGOALS = 8)
# A prohibition a do-nothing attempt satisfies rewards no work; Oct 17 easy specs had 3 of 4
MAX_PRESERVATION_CHECKS = 2
MIN_LEVERS = 0
MAX_LEVERS = 4
# Levers describe residual solver decisions, not lookup friction or tool-enforced behavior.
DIFFICULTY_LEVERS = {
    "implicit_reference": "Resolve a genuinely ambiguous public reference using relationships or history; "
        "hiding a user-known ID or replacing a unique name with a riddle is not reasoning.",
    "action_compression": "Infer consequential intermediate decisions needed for an outcome from public "
        "facts; merely omitting an obvious procedure or executing more calls does not count.",
    "implicit_constraint": "Apply a discoverable public rule with one reasonable interpretation to a "
        "decision; never conceal a user-only preference, authorization or essential scope.",
    "latent_goal": "Recognize an authorized necessary consequence established by public facts; never "
        "invent hidden user needs or expand permission beyond the request.",
    "affected_set": "Decide membership from substantive public criteria, not a supplied list or a "
        "tool that selects every member automatically.",
    "differential_treatment": "Choose different justified handling for members based on public "
        "attributes; repeating the same action on more records does not count.",
    "derivation": "Derive a consequential value or choice from public policy, reference data or history; "
        "a value already supplied or computed by the tool is not a solver decision.",
    "reconciliation": "Resolve disagreeing or stale sources using a public authority rule, leaving "
        "a consequential choice to the solver rather than an automatic sync.",
    "ordering": "Resolve a consequential dependency or schedule from public facts; a dictated sequence "
        "or order enforced automatically by tools is not reasoning.",
    "prerequisite": "Diagnose and choose a supported prerequisite or recovery route from public "
        "evidence; following a tool's prescribed next action alone does not count.",
    "history": "Use an earlier turn's actual artifact or commitment to resolve a current decision "
        "(never in the first phase); retrieving or copying history alone does not count.",
}
TASK_FAMILIES = {
    "routine_execution": "Carry out a clear authorized state change; zero reasoning levers is valid.",
    "adjudication": "Apply public criteria to decide an eligible outcome or treatment.",
    "reconciliation": "Resolve inconsistent records against public authority and record the outcome.",
    "diagnosis_recovery": "Diagnose a supported failure and carry out an authorized recovery.",
    "planning_allocation": "Choose and record a feasible plan or allocation under public constraints.",
    "transformation": "Transform public source content into a supported state artifact with verifiable fidelity.",
}
REQUEST_STYLES = {
    "short_request": "A concise direct request with the essential user-known facts.",
    "problem_report": "An observed problem and the outcome the user wants.",
    "brief": "A compact work brief with relevant context and constraints.",
    "forwarded_message": "An attributed message with the user's actual instruction and authority.",
    "structured_data": "User-supplied structured facts with a clear requested outcome.",
    "follow_up": "A continuation grounded in the committed conversation, not invented history.",
    "checklist": "An appropriate list of desired outcomes, not a dictated tool procedure.",
}
OPENING_REQUEST_STYLES = tuple(style for style in REQUEST_STYLES if style != "follow_up")
SITUATION_ARCHETYPES = {
    "constrained_selection": "Choose the best eligible resource, route, crew, slot, or candidate from competing options under multiple public rules and tie-breakers.",
    "policy_triage": "Evaluate a batch of heterogeneous pending cases, applications, or claims and apply different approved/rejected/held treatments under public policy.",
    "anomaly_investigation": "A compliance, audit, metric, or reconciliation check surfaced an unexplained discrepancy or failure; diagnose the root cause across records and remediate only genuinely affected items.",
    "cross_desk_coordination": "Evidence or decisions on one desk drive coordinated updates, matching, or handoffs across two or more ecosystem environments.",
    "exception_amendment": "A mid-stream outage, revocation, cancellation, or rule change requires revising active commitments cleanly without breaking valid dependents.",
    "structured_intake": "Structured external records, statements, or tables must be classified, cross-checked against system authority, and selectively recorded (not blindly copied).",
}


def phase_quality_target(plan: dict | None, turn_index: int) -> dict:
    """Return the phase-appropriate advisory target without mutating plan.json.

    Opening phases never receive `follow_up` (there is no prior conversation); later phases
    rotate to `followup_presentation` when reserved so adjacent turns vary voice and format.
    """
    raw = (plan or {}).get("quality_target")
    if not isinstance(raw, dict):
        return {}
    target = dict(raw)
    followup = target.pop("followup_presentation", None)
    if turn_index > 0 and isinstance(followup, str) and followup in REQUEST_STYLES:
        target["presentation"] = followup
    elif turn_index == 0 and target.get("presentation") == "follow_up":
        target["presentation"] = "short_request"
    return target
REQUEST_LEVERS = ("implicit_reference", "action_compression", "implicit_constraint", "latent_goal")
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


def parse_task_spec(
    value, *, authoring: bool = False, max_preservation: int = MAX_PRESERVATION_CHECKS, max_checks: int = MAX_CHECKS,
) -> TaskSpec:
    """Validate the one Design artifact; Propose cannot amend it. Size bounds apply when authoring."""
    raw = json_payload(value)
    allowed_spec = _SPEC_FIELDS if authoring else _SPEC_FIELDS | _LEGACY_SPEC_FIELDS
    if not isinstance(raw, dict) or not _SPEC_FIELDS <= set(raw) <= allowed_spec:
        raise ModelOutputValidationError(
            f"Design spec must contain exactly {sorted(_SPEC_FIELDS)}."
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
                f"{check_id}.evidence_kind must be one of {list(AUTHORED_EVIDENCE_KINDS)}: the final reply "
                "is not graded; reject required communication rather than silently replacing it with stored state."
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


def quotes_request(quote: str, request: str) -> bool:
    """Whether `quote` is a span of `request`, or ordered spans joined by an ellipsis; whitespace and case are free."""
    haystack, start = " ".join(request.split()).casefold(), 0
    segments = [" ".join(part.split()).casefold() for part in _ELLIPSIS.split(quote)]
    segments = [part for part in segments if part]
    for part in segments:
        found = haystack.find(part, start)
        if found < 0:
            return False
        start = found + len(part)
    return bool(segments)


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
            entry["binding"] = validate_binding(item["binding"], request, tools=tools, authoring=authoring)
        result[check.id] = entry
    if unquoted:
        # Every offender at once: a single retry must be able to fix them all
        raise ModelOutputValidationError(
            "task_description must quote task.request (ignoring whitespace and letter case; '...' may "
            "join separate spans in order). These are not spans of the request: " + "; ".join(unquoted)
            + ". Copy each span exactly, reword the request so it contains it, or give a basis instead."
        )
    return result


def check_phrase(item: dict) -> str:
    """One check's grounding as graders read it: the request quote, else its public basis."""
    if item.get("task_description"):
        return item["task_description"]
    return f"(implied, not stated in the request) {item['basis']}"


def parse_proposal(value, *, design: TaskSpec, tool_names: set[str], max_steps: int,
                   require_bindings: bool = False) -> dict:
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
    if all(results.values()) != decision:
        raise ModelOutputValidationError("decision must equal the conjunction of check_results.")
    return results
