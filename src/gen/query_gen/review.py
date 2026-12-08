"""Review the bound QueryGen task before accepting its reference trajectory."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from src.gen.evidence import last_payload
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory
from src.gen.task_contract import REQUEST_STYLES, TASK_FAMILIES, TaskSpec, quotes_request, render_design_brief
from src.gen.task_quality import validate_check_semantics
from src.tools.tool_documentation import render_tools
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import json_error_context, strip_code_fences, truncate
from src.utils.hashing import sha256_text

from .query import Task, render_turns
from .prompts import REVIEW_AGENT_PROMPT, REVIEW_AGENT_USER_PROMPT, REVIEW_TAG


@dataclass
class ReviewContext:
    id: str
    query: str
    spec: TaskSpec
    evidence: dict
    executed_calls: list
    history: str
    tools: str
    source_facts: dict | None = None
    previous: list | None = None # Earlier same-Design findings to recheck, not inherited verdicts
    preserved_check_ids: list[str] | None = None
    caller_choices: dict | None = None
    original_request: str = ""
    parent: dict | None = None # Explicit evolution parent, never a preceding repair candidate
    persona: str = ""
    scenario: str = ""
    reference_records: str = ""
    reference_dialogue: str = ""
    binding_repair: bool = False
    active_envs: list[str] | None = None


def _quality_claims(items: dict) -> dict:
    """Compact classifications, not another copy of the decision/evidence prose."""
    quality = items["quality"]
    return {
        "family": quality["family"], "presentation": quality["presentation"],
        "choices": {item["id"]: item["kind"] for item in quality["choices"]},
        "levers": {item["lever"]: item["choice_id"] for item in items["levers"]},
        **({"check_semantics": {item["check_id"]: item["dimensions"] for item in quality["check_semantics"]}}
           if "check_semantics" in quality else {}),
    }


class _LeakCitationError(ModelOutputValidationError):
    def __init__(self, message: str, claims: dict):
        super().__init__(message)
        self.claims = claims


def request_sentences(request: str) -> list[str]:
    """The request split into sentences and list items; Review maps each one to its checks."""
    parts = []
    for line in request.splitlines():
        line = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", line).strip()
        parts.extend(part.strip() for part in re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9\"'(])", line) if part.strip())
    # A single-token structured field or checklist reference may carry material scope.
    return parts


def request_spans(request: str, source: str = "request") -> dict[str, dict]:
    """Address existing numbered sentences in canonical decoded text; never normalize quote bytes."""
    spans, cursor = {}, 0
    digest = sha256_text(request)
    for index, sentence in enumerate(request_sentences(request), 1):
        start = request.index(sentence, cursor)
        cursor = start + len(sentence)
        spans[f"{source}:{digest}:{index}"] = {"start": start, "end": cursor, "quote": request[start:cursor]}
    return spans


def _span_quote(value: object, text: str, source: str) -> str:
    """Resolve only host-enumerated addresses for this exact source; stale/foreign IDs fail closed."""
    if not isinstance(value, dict) or set(value) != {"span_id"} or not isinstance(value["span_id"], str):
        raise ModelOutputValidationError("A source address needs exactly a span_id string.")
    span = request_spans(text, source).get(value["span_id"])
    if span is None:
        raise ModelOutputValidationError("Unknown, stale or foreign source span_id; select an address from this packet.")
    return span["quote"]


def _render_request_spans(request: str, source: str) -> str:
    return "\n".join(
        f"{index}. [{span_id}] {item['quote']}"
        for index, (span_id, item) in enumerate(request_spans(request, source).items(), 1)
    )


def immutable_reply_obligations(task: Task, public_input: str) -> list[str]:
    """Return Review-declared reply duties authenticated in the immutable phase input."""
    if not public_input:
        return []
    items = task.construction.get("judges", {}).get("review", {}).get("items", {})
    sentences = request_sentences(task.query)
    return list(dict.fromkeys(
        sentences[clause["sentence"] - 1]
        for clause in items.get("clauses", [])
        if "reply" in clause["evidence_modes"]
        and quotes_request(sentences[clause["sentence"] - 1], public_input)
    ))


def _render_citation_inventory(evidence: dict, source_facts: dict) -> str:
    """Supply only preserved projections that are not enumerated in their frozen binding."""
    lines = []
    for check_id, entry in sorted(evidence.items()):
        for assertion in entry.get("binding", {}).get("assertions", []):
            if assertion["op"] != "unchanged":
                continue  # Literal and event projections are already complete in the binding below.
            fields = next((fact["fields"] for fact in source_facts.get(check_id, [])
                           if fact.get("kind") == "stored_shape" and fact["assertion_id"] == assertion["id"]), [])
            compared = [field for field in fields if field not in assertion["ignore_fields"]]
            lines.append(f"- {check_id} / {assertion['id']}: fields={json.dumps(compared, ensure_ascii=False)}")
    return "\n".join(lines) or "None."


def get_review_agent_instructions(context, agent) -> str:
    del agent
    ctx = context.context
    repair_note = (
        "\n# Mode: Binding-Only Contract Repair (request and reference are frozen)\n"
        "This candidate repairs ONLY evidence bindings after a GradeGen contract finding; "
        "task.query, reference_reply, and tool_calls are already accepted and immutable. "
        "Audit whether the repaired bindings faithfully cover every clause, scope, join, and material field; "
        "do NOT raise speculative intent_drift, naturalness, or lever_leak objections against the unchanged request.\n"
        if getattr(ctx, "binding_repair", False) else ""
    )
    return f"""{REVIEW_AGENT_PROMPT}

# Active Environments (exhaustive; a named destination need not be available)
{json.dumps(ctx.active_envs or [], ensure_ascii=False)}

# Public Tools
{ctx.tools}

# Request Setting (context for naturalness, not additional obligations)
Persona: {ctx.persona or "Unspecified"}
Scenario: {ctx.scenario or "Unspecified"}
{repair_note}
# Query
{ctx.query}

# Original Request Within This Design (material intent is immutable during repair)
{ctx.original_request if ctx.original_request and ctx.original_request != ctx.query else 'Identical to Query; request spans below also belong to the original.'}
{('# Original Request Span Index (addresses only; raw text above is authoritative)' + chr(10) + _render_request_spans(ctx.original_request, 'original_request')) if ctx.original_request and ctx.original_request != ctx.query else ''}

# Evolution Parent (absent for ordinary construction; repairs are not parents)
{json.dumps(ctx.parent, ensure_ascii=False, separators=(",", ":")) if ctx.parent else "None"}

# Numbered Request Sentences
Optional authenticated quote addresses are in brackets. Select the whole span_id, never count offsets.
{_render_request_spans(ctx.query, 'request')}

# Earlier Review Findings Within This Design (recheck together against current evidence, not inherited verdicts)
{json.dumps(getattr(ctx, "previous", None), ensure_ascii=False) if getattr(ctx, "previous", None) else "None: first review of this Design."}

# Committed Conversation
{ctx.history}

# Design
{render_design_brief(ctx.spec)}

# Design Scope Accounting (private quality provenance, never public authority)
{ctx.spec.rationale}

# Inherited Checks With Host-Preserved Bindings
{json.dumps(ctx.preserved_check_ids or [])}

# Frozen Bindings and Citation Vocabulary
Copy check IDs, assertion IDs and compared fields from these bindings. The preserved-field supplement
below supplies only unchanged projections; it is not another authority. Raw stored columns absent
from a projection are not valid compared-field citations.
{json.dumps(ctx.evidence, ensure_ascii=False, separators=(",", ":"))}

# Preserved-Field Citation Supplement
{_render_citation_inventory(ctx.evidence, ctx.source_facts or {})}

# Captured Caller-Controlled Values (observations, not additional obligations)
{json.dumps(ctx.caller_choices or {}, ensure_ascii=False, separators=(",", ":"))}

# Resolved Opening Sources (not candidate-written readback)
{json.dumps(ctx.source_facts or {}, ensure_ascii=False, separators=(",", ":"))}

# Executed Reference Calls (IDs are null if the captured sequence differs from the plan)
{json.dumps(ctx.executed_calls, ensure_ascii=False, separators=(",", ":"))}

# Captured Reference Dialogue (actual message order, not tool-result visibility)
{ctx.reference_dialogue}

# Captured Reference Outcome (omitted facts are unverified)
{ctx.reference_records}"""


def _clause_coverage(clause: dict, request: str, original: str) -> tuple[str, list[str]]:
    """Authenticate public exceptions and enforce whole-sentence evidence boundaries."""
    exceptions = clause["exceptions"]
    if isinstance(exceptions, list):
        for index, item in enumerate(exceptions):
            if isinstance(item, dict) and set(item) == {"source", "span_id"}:
                source = item["source"]
                if source not in ("request", "original_request"):
                    raise ModelOutputValidationError("Exception source must be request or original_request.")
                text = request if source == "request" else original
                exceptions[index] = {"source": source, "quote": _span_quote({"span_id": item["span_id"]}, text, source)}
    if not isinstance(exceptions, list) or not all(
        isinstance(item, dict) and set(item) == {"source", "quote"}
        and item["source"] in ("request", "original_request")
        and isinstance(item["quote"], str) and item["quote"].strip()
        for item in exceptions
    ):
        raise ModelOutputValidationError("Review.exceptions needs source (request/original_request) and exact quote.")
    for item in exceptions:
        authority = request if item["source"] == "request" else original
        if item["quote"] not in authority or item["quote"] not in original:
            raise ModelOutputValidationError(
                "Review exception quote is not authenticated by the frozen original public request. "
                "API necessity, private intent and a newly invented exception cannot override preservation."
            )
    if "context" in clause["evidence_modes"] and len(clause["evidence_modes"]) > 1:
        raise ModelOutputValidationError(
            "Review evidence_modes cannot mix context with outcome evidence. Context alone describes framing; "
            "use state/event/reply for required outcomes, retaining every conjunct and mandatory field. "
            "If required meaning is unobservable, keep coverage=unsupported and explain that gap."
        )
    coverage = clause["coverage"]
    problems = []
    if "reply" in clause["evidence_modes"]:
        coverage = "unsupported"
        problems.append("Communication is outside state-only rewards; stored facts cannot replace a requested reply.")
    if "context" in clause["evidence_modes"] and clause["kind"] != "context":
        coverage = "unsupported"
        problems.append("Required meaning has only context, not state/event evidence.")
    if clause["satisfiable"] != "yes":
        coverage = "unsupported"
        problems.append(f"Joint public satisfiability is {clause['satisfiable']}: {clause['why']}")
    return coverage, problems


def parse_review(value: object, spec, request: str, evidence: dict, *, original_request: str | None = None) -> dict:
    """Validate declared coverage and ownership; semantic entailment remains Review's judgment."""
    value = last_payload(value)
    if isinstance(value, str):
        raw = value.strip()
        if raw.startswith("<![CDATA[") and raw.endswith("]]>"):
            raw = raw[len("<![CDATA["):-len("]]>")].strip()
        raw = strip_code_fences(raw)
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ModelOutputValidationError(
                f"Review must contain valid JSON: {exc.msg} at {json_error_context(raw, exc)}."
            ) from exc
    assert isinstance(value, dict) and set(value) == {"checks", "levers", "clauses", "quality"}, (
        "Review must be a JSON object with exactly checks, levers, clauses and quality."
    )
    checks, levers, clauses, quality = (value[key] for key in ("checks", "levers", "clauses", "quality"))
    quality_text = {"family", "presentation", "naturalness", "intent_drift", "decision_delta", "goal_narrowing"}
    required_quality = quality_text | {"choices"}
    assert isinstance(quality, dict) and required_quality <= set(quality) <= required_quality | {"check_semantics"} and all(
        isinstance(quality[key], str) for key in quality_text
    ), ("Review.quality needs family, presentation, naturalness, intent_drift, decision_delta, goal_narrowing and choices; "
        "check_semantics is optional.")
    if "check_semantics" in quality:
        # This authenticates only IDs and annotation shape, never semantic coverage or difficulty.
        quality["check_semantics"] = validate_check_semantics(quality["check_semantics"], {check.id for check in spec.checks})
    choices = quality["choices"]
    assert isinstance(choices, list) and all(
        isinstance(item, dict) and set(item) == {"id", "kind", "decision", "evidence"}
        and all(isinstance(item[key], str) and item[key].strip() for key in item)
        and item["kind"] in {"consumer_selected", "tool_computed", "public_given"}
        for item in choices
    ), "Review.quality.choices needs id, kind (consumer_selected/tool_computed/public_given), decision and evidence."
    choice_by_id = {item["id"]: item for item in choices}
    assert len(choice_by_id) == len(choices), "Review choices must have unique IDs."
    decisions = [" ".join(item["decision"].casefold().split()) for item in choices]
    assert len(set(decisions)) == len(decisions), "One actual choice cannot be counted under multiple names."
    assert quality["family"] in TASK_FAMILIES, "Review.quality.family must name a supported task family."
    assert quality["presentation"] in REQUEST_STYLES, "Review.quality.presentation must name a supported request style."
    assert isinstance(checks, list) and all(
        isinstance(item, dict) and set(item) == {"check_id", "verdict", "problem"} for item in checks
    ), "Review.checks items need exactly check_id, verdict and problem."
    assert [item["check_id"] for item in checks] == [check.id for check in spec.checks], (
        f"Review.checks must list every check once, in order: {[check.id for check in spec.checks]}."
    )
    assert isinstance(levers, list) and all(
        isinstance(item, dict) and set(item) == {"lever", "leak", "choice_id"}
        and isinstance(item["lever"], str) and isinstance(item["choice_id"], str)
        and isinstance(item["leak"], (str, dict))
        for item in levers
    ), "Review.levers needs lever/choice_id strings and leak text or a span_id address."
    credited = set()
    for item in levers:
        if isinstance(item["leak"], dict):
            try:
                item["leak"] = _span_quote(item["leak"], request, "request")
            except ModelOutputValidationError as exc:
                raise _LeakCitationError(str(exc), _quality_claims(value)) from exc
        assert not (item["leak"].strip() and item["choice_id"]), (
            "Review.levers a leaked lever cannot also claim an evidenced residual decision."
        )
        if item["choice_id"]:
            choice = choice_by_id.get(item["choice_id"])
            assert choice and choice["kind"] == "consumer_selected", (
                "Only an actual consumer_selected choice can realize a lever, never a tool/public-given answer."
            )
            assert item["choice_id"] not in credited, "Do not credit multiple levers for one actual choice."
            credited.add(item["choice_id"])
    assert not quality["decision_delta"].strip() or (
        not quality["intent_drift"].strip() and not quality["goal_narrowing"].strip()
        and any(item["choice_id"] for item in levers)
    ), "Review.quality.decision_delta needs an evidenced residual lever and no material intent drift or goal narrowing."
    expected = [lever["lever"] for lever in spec.levers]
    assert [item["lever"] for item in levers] == expected, (
        f"Review.levers must list every Design lever once, in order: {expected}."
    )
    sentences = request_sentences(request)
    check_ids = {check.id for check in spec.checks}
    assert isinstance(clauses, list) and all(
        isinstance(item, dict)
        and set(item) == {"sentence", "kind", "coverage", "assertions", "mandatory_fields", "why", "problem", "violation",
                          "evidence_modes", "satisfiable", "exceptions"}
        and type(item["sentence"]) is int
        and isinstance(item["kind"], str) and item["kind"] in {"obligation", "prohibition", "context"}
        and isinstance(item["coverage"], str) and item["coverage"] in {"covered", "missing", "unsupported"}
        and isinstance(item["assertions"], dict) and set(item["assertions"]) <= check_ids
        and isinstance(item["mandatory_fields"], dict)
        and all(isinstance(item[key], str) for key in ("why", "problem", "violation"))
        and isinstance(item["evidence_modes"], list) and bool(item["evidence_modes"])
        and all(isinstance(mode, str) and mode in {"state", "event", "reply", "context"}
                for mode in item["evidence_modes"])
        and len(item["evidence_modes"]) == len(set(item["evidence_modes"]))
        and isinstance(item["satisfiable"], str) and item["satisfiable"] in {"yes", "no", "unknown"}
        for item in clauses
    ), ("Review.clauses items need exactly sentence, kind (obligation, prohibition or context), "
        "coverage (covered, missing or unsupported), assertions (Design check to frozen assertion to compared fields), "
        "mandatory_fields (Env.collection.field to [check, assertion, field] or []), evidence_modes (nonempty unique "
        "state/event/reply/context list), satisfiable (yes/no/unknown), exceptions, why, problem and violation.")
    assert [item["sentence"] for item in clauses] == list(range(1, len(sentences) + 1)), (
        f"Review.clauses must list every numbered request sentence once, in order: 1 to {len(sentences)}."
    )
    assert all(item["coverage"] == "covered" or item["why"].strip() or item["problem"].strip()
               for item in clauses), "Review missing/unsupported coverage needs a concrete explanation in why or problem."
    feedback, unquoted, review_format_errors = [], [], []
    clause_results = [_clause_coverage(item, request, original_request or request) for item in clauses]
    from src.gen.grade_gen.bindings import clause_binding_problems
    coverage_problems = [
        clause_binding_problems(item["assertions"], item["mandatory_fields"], evidence) for item in clauses
    ]
    for item in checks:
        assert isinstance(item["verdict"], str) and item["verdict"] in {"ok", "propose", "design"}, (
            "Review verdict must be ok, propose or design."
        )
        assert isinstance(item["problem"], str) and bool(item["problem"].strip()) == (item["verdict"] != "ok"), (
            f"Review.checks.{item['check_id']}: a defect needs a problem and ok needs an empty one."
        )
        if item["verdict"] != "ok":
            feedback.append({
                "check_id": item["check_id"], "owner": item["verdict"], "problem": item["problem"],
                **({"reason": "unsupported_contract"} if item["verdict"] == "design" else {}),
                "suggestion": "Repair bindings or public citations while preserving the original request's "
                              "scope, preferences, authorization and supported alternatives. Each check's own "
                              "comparisons must cover its whole intent without assuming another check passes. "
                              "Never invent a user preference or paste computed answers into the request to justify a binding."
                if item["verdict"] == "propose" else (
                    "Reject this unsupported contract or redesign its evidence without weakening the user's goal. "
                    "Do not waive required source meaning as optional/derived prose or substitute keyword/proximity predicates."
                ),
            })
    for lever, item in zip(spec.levers, levers):
        if not item["leak"].strip():
            continue
        if item["leak"] not in request:
            unquoted.append(f"levers.{item['lever']}.leak {item['leak'][:200]!r}")
            continue
        feedback.append({
            "check_id": "task", "owner": "propose", "lever": item["lever"], "reason": "lever_leak",
            "problem": f"The request undoes the {item['lever']} lever ({lever['realization']}) "
                       f"by stating: {item['leak']!r}",
            "suggestion": "Remove unnecessary procedural answers only if intent and essential user-known facts "
                          "remain intact. Otherwise retain the request and leave the lever unrealized.",
        })
    for item, binding_problems, (coverage, capability_problems) in zip(clauses, coverage_problems, clause_results):
        sentence = sentences[item["sentence"] - 1]
        # Citation/format mistakes by Review itself (e.g. naming fields absent from frozen
        # projections) must retry ReviewAgent instead of rejecting a valid Propose candidate.
        format_issues = [p for p in binding_problems if p.startswith(("Review ", "Review."))]
        contract_problems = [p for p in binding_problems if not p.startswith(("Review ", "Review."))]
        if format_issues:
            review_format_errors.extend(f"Clause {item['sentence']}: {p}" for p in format_issues)
        # Closed-world protection covers persisted changes, never intermediate events or communication.
        host_covered = (coverage == "covered" and item["kind"] == "prohibition"
                        and item["evidence_modes"] == ["state"]
                        and not item["assertions"] and not item["mandatory_fields"] and bool(item["why"].strip())
                        and not item["problem"].strip() and not item["violation"].strip())
        ungraded = item["kind"] != "context" and not item["assertions"] and not host_covered
        unexplained = not item["why"].strip()
        event_covered = any(
            assertion.get("trajectory") is True and bool(fields)
            for check_id, linked in item["assertions"].items()
            for assertion in evidence.get(check_id, {}).get("binding", {}).get("assertions", [])
            for assertion_id, fields in linked.items() if assertion["id"] == assertion_id
        )
        if coverage == "covered" and not event_covered and "event" in item["evidence_modes"]:
            coverage = "missing"
            capability_problems.append("Required event-time evidence has no cited trajectory comparison.")
        missing_ledger = item["kind"] == "obligation" and "state" in item["evidence_modes"] and not item["mandatory_fields"]
        if (missing_ledger and coverage == "covered" and item["assertions"]
                and not item["problem"].strip() and not item["violation"].strip()):
            review_format_errors.append(
                f"Clause {item['sentence']}: a stored-outcome obligation needs its material-field ledger. "
                "Cite existing frozen comparisons or list uncovered required fields with [] and a concrete "
                "problem; a missing Review ledger alone does not establish a candidate binding defect."
            )
        unsupported = coverage == "unsupported"
        if not (coverage != "covered" or ungraded or unexplained
                or contract_problems or capability_problems or item["problem"].strip() or item["violation"].strip()):
            continue
        feedback.append({
            "check_id": ",".join(item["assertions"]) or "task", "owner": "design" if unsupported else "propose",
            **({"reason": "unsupported_contract"} if unsupported else {}),
            "problem": f"Request sentence {sentence!r} is "
                       + (f"declared {coverage} in permitted evidence" if coverage != "covered" else
                          "graded by no check" if ungraded else
                          "not explained by its frozen assertions" if unexplained else "only partly graded")
                       + (f": {item['problem'].strip()}" if item["problem"].strip() else
                          f": {item['why'].strip()}" if coverage != "covered" else ".")
                       + (" " + " ".join(contract_problems) if contract_problems else "")
                       + (" " + " ".join(capability_problems) if capability_problems else "")
                       + (f" A solver could {item['violation'].strip()} and still pass every check."
                          if item["violation"].strip() else ""),
            "suggestion": (
                "Reject the unsupported contract; preserve the required meaning rather than waive it or add a text proxy."
                if unsupported else
                "Repair the existing assertion's subject/value/source/time/join scope or comparison to cover "
                "the whole authorized obligation and each owning check's intent independently, without excluding "
                "supported alternatives. Justify exact-set/order exclusions and each preservation predicate's "
                "opening truth independently of corrections; a no-op label is not proof. "
                "If Design is unsupported, reject explicitly; late binding repair cannot change it or the request."
            ),
        })
    for field in ("naturalness", "intent_drift"):
        if quality[field].strip():
            feedback.append({
                "check_id": "task", "owner": "propose", "reason": field,
                "problem": quality[field],
                "suggestion": (
                    "Use a suitable tone and format without changing material facts, scope, preferences, "
                    "authorization or supported alternatives."
                    if field == "naturalness" else
                    "Restore the original request's material intent within this Design. Fix bindings, "
                    "not user preferences; reject an unsupported Design rather than weaken the request."
                ),
            })
    if review_format_errors:
        raise ModelOutputValidationError(
            "Fix these Review clause citation errors using exact frozen assertion IDs and field names: "
            + " ".join(review_format_errors)
        )
    if unquoted:
        raise _LeakCitationError(
            "Each leak quote must be an exact span of the request. These are not: "
            + "; ".join(unquoted) + ".",
            _quality_claims(value),
        )
    return {"accepted": not feedback, "feedback": feedback, "items": value}


def executed_calls(task: Task, max_len: int) -> list[dict]:
    """Retain every captured call; attach plan IDs only when the complete tool sequence agrees."""
    events = [
        event for event in normalize_trajectory(task.reference.trajectory)
        if event["name"] != FINAL_REPLY
    ]
    steps = task.construction["tool_calls"]
    aligned = len(steps) == len(events) and all(step["tool"] == event["name"] for step, event in zip(steps, events))
    return [
        {
            "id": steps[position]["id"] if aligned else None,
            "tool": event["name"], "arguments": event["arguments"],
            "position": position, "ok": event["ok"],
            "result": truncate(str(event["result"]), max_len),
        }
        for position, event in enumerate(events)
    ]


def _design_candidates(context, task: Task) -> list[Task]:
    """Earlier candidates with the persisted Design origin; never infer missing lineage."""
    origin = task.construction.get("design_origin")
    if type(origin) is not int:
        return []
    candidates = getattr(getattr(context, "current_turn", None), "tasks", None) or []
    position = next((index for index, candidate in enumerate(candidates) if candidate is task), len(candidates))
    return [candidate for candidate in candidates[:position]
            if candidate.construction.get("design_origin") == origin]


def previous_findings(context, task: Task) -> list:
    """Retain distinct findings across ordinary retries, no-op relabeling and binding repair."""
    return list(dict.fromkeys(
        finding["problem"]
        for candidate in _design_candidates(context, task)
        for finding in (((candidate.construction.get("judges") or {}).get("review") or {}).get("feedback") or [])
    ))


def original_request(context, task: Task) -> str:
    """First authored request, retained across output retries, no-op relabeling and saved repairs."""
    original = task.construction.get("original_request") or task.query
    for candidate in reversed(_design_candidates(context, task)):
        request = candidate.construction.get("original_request") or candidate.query
        if request:
            original = request
    return original


def _evolution_parent(context, task: Task, max_len: int) -> dict | None:
    parent_index = task.construction.get("evolution", {}).get("parent")
    if type(parent_index) is not int:
        return None
    candidates = getattr(getattr(context, "current_turn", None), "tasks", None) or []
    parent = next((candidate for candidate in candidates
                   if candidate is not task and candidate.candidate_index == parent_index), None)
    if parent is None or parent.spec is None or parent.reference is None:
        return None
    return {"request": parent.query, "spec": asdict(parent.spec),
            "executed_calls": executed_calls(parent, max_len),
            "review": parent.construction.get("judges", {}).get("review", {}).get("items", {})}


@retry("review_agent", fresh_session=True)
async def review(gen, context, task: Task, *, sub_id: str) -> dict:
    """Inspect the frozen task contract and route any defect to its owner."""
    active = gen._active_envs(context)
    from src.gen.grade_gen.bindings import reference_choices, resolved_binding_sources
    from .execute import _render_backward_records, _render_candidate_dialogue
    entries = task.construction["evidence"]
    review_context = ReviewContext(
        id=context.id,
        query=task.query,
        persona=getattr(context, "persona", ""),
        scenario=getattr(getattr(context, "current_scenario", None), "narrative", ""),
        original_request=original_request(context, task),
        parent=_evolution_parent(context, task, gen.config.max_evidence_item_chars),
        spec=task.spec,
        evidence=entries,
        source_facts=resolved_binding_sources(entries, context.current_turn.init_state) if any(
            "binding" in entry for entry in entries.values()) else {},
        executed_calls=executed_calls(task, gen.config.max_evidence_item_chars),
        reference_records=_render_backward_records(context.current_turn.init_state, task.reference.final_state),
        reference_dialogue=_render_candidate_dialogue(task.reference.trajectory),
        history=render_turns(context.turns),
        # Review compares the binding's claimed effect with the retained execution; no replay or label authority.
        tools=render_tools(gen.tool_manager.filter_tools(active), mode="md"),
        previous=previous_findings(context, task),
        preserved_check_ids=task.construction.get("evolution", {}).get("preserved_check_ids", []),
        caller_choices=reference_choices(context.current_turn.init_state,
                                         task.reference.final_state, task.reference.trajectory),
        binding_repair=bool(task.construction.get("contract_repair")),
        active_envs=list(active),
    )
    result = await gen._run_stage(
        gen.review_agent,
        id=context.id,
        sub_id=sub_id,
        context=review_context,
        tags=(REVIEW_TAG,),
        build_prompt=lambda: REVIEW_AGENT_USER_PROMPT,
    )
    try:
        parsed = parse_review(result[REVIEW_TAG], task.spec, task.query, entries,
                              original_request=review_context.original_request)
    except _LeakCitationError as exc:
        claims = task.construction.setdefault("_review_quote_claims", exc.claims)
        raise ModelOutputValidationError(
            f"{exc}\nCorrect the citations, not the unchanged task's quality classifications: "
            + json.dumps(claims, ensure_ascii=False)
        ) from exc
    claims = task.construction.get("_review_quote_claims")
    if claims is not None and _quality_claims(parsed["items"]) != claims:
        raise ModelOutputValidationError(
            "Citation repair cannot change quality classifications or realize new levers. Retain: "
            + json.dumps(claims, ensure_ascii=False)
        )
    if review_context.parent is None and parsed["items"]["quality"]["decision_delta"].strip():
        raise ModelOutputValidationError("Review.quality.decision_delta must be empty without an explicit evolution parent.")
    task.construction.pop("_review_quote_claims", None)
    return parsed
