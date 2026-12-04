"""Review the bound QueryGen task before accepting its reference trajectory."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from src.gen.evidence import FINAL_REPLY, last_payload, normalize_trajectory
from src.gen.task_contract import TaskSpec, quotes_request, render_design_brief
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import json_error_context, strip_code_fences, truncate

from .prompts import REVIEW_AGENT_PROMPT, REVIEW_AGENT_USER_PROMPT, REVIEW_TAG
from .query import Task, render_turns
from .value_grounding import grouped_value_targets, value_grounding_feedback, value_source_catalog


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
    previous: list | None = None # Blocking findings on the candidate this one repairs
    preserved_check_ids: list[str] | None = None


def request_sentences(request: str) -> list[str]:
    """The request split into sentences and list items; Review maps each one to its checks."""
    parts = []
    for line in request.splitlines():
        line = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", line).strip()
        parts.extend(part.strip() for part in re.split(r"(?<=[。！？；])\s*|(?<=[.!?;])\s+(?=[A-Z0-9\"'(])", line) if part.strip())
    return [part for part in parts if any(char.isalnum() for char in part)]


def _per_check_unbound_summary(evidence: dict) -> dict[str, list[str]]:
    return {check_id: sorted((entry.get("binding") or {}).get("unbound_fields") or {})
            for check_id, entry in evidence.items()}


def get_review_agent_instructions(context, agent) -> str:
    del agent
    ctx = context.context
    return f"""{REVIEW_AGENT_PROMPT}

# Public Tools
{ctx.tools}

# Query
{ctx.query}

# Numbered Request Sentences
{chr(10).join(f"{index}. {sentence}" for index, sentence in enumerate(request_sentences(ctx.query), 1))}

# Previous Review Findings (this candidate repairs them)
{json.dumps(getattr(ctx, "previous", None), ensure_ascii=False) if getattr(ctx, "previous", None) else "None: first review of this Design."}

# Committed Conversation
{ctx.history}

# Design
{render_design_brief(ctx.spec)}

# Inherited Checks With Host-Preserved Bindings
{json.dumps(ctx.preserved_check_ids or [])}

# Per-Check Unbound Fields Summary
{json.dumps(_per_check_unbound_summary(ctx.evidence), ensure_ascii=False, indent=2)}

# Goal-to-Task Evidence
{json.dumps(ctx.evidence, ensure_ascii=False, separators=(",", ":"))}

# Assertion-Local Source Catalog (cite handle strings; legacy local zero-based indexes also accepted)
{json.dumps(value_source_catalog(ctx.evidence, ctx.preserved_check_ids or []), ensure_ascii=False)}

# Frozen Value Cells Requiring Public Selection Grounds
{json.dumps(grouped_value_targets(ctx.evidence, ctx.preserved_check_ids or []), ensure_ascii=False)}

# Resolved Opening Sources (not candidate-written readback)
{json.dumps(ctx.source_facts or {}, ensure_ascii=False, separators=(",", ":"))}

# Executed Reference Calls
{json.dumps(ctx.executed_calls, ensure_ascii=False, separators=(",", ":"))}"""


def query_writing_feedback(value: object, request: str) -> list[dict]:
    """Validate model judgments and route defects, without inferring semantics from wording."""
    if not isinstance(value, dict) or set(value) != {"decisions", "omissions"}:
        raise ModelOutputValidationError("Review.query_writing needs exactly decisions and omissions lists.")
    schemas = {
        "decisions": {"judgment": {"solver_conclusion", "user_decision"}},
        "omissions": {
            "basis": {"ordinary_business_default", "public_fact", "hidden_rule", "unsupported"},
            "required_information": {"query_and_public", "missing"},
        },
    }
    feedback = []
    for category, judgments in schemas.items():
        items = value[category]
        if not isinstance(items, list):
            raise ModelOutputValidationError(f"Review.query_writing.{category} must be a list.")
        for index, item in enumerate(items):
            location = f"Review.query_writing.{category}[{index}]"
            if not isinstance(item, dict) or set(item) != {"quote", "reason", *judgments}:
                raise ModelOutputValidationError(
                    f"{location} needs exactly quote, reason and {', '.join(judgments)}."
                )
            if not all(isinstance(item[key], str) and item[key].strip() for key in item):
                raise ModelOutputValidationError(f"{location} fields must be nonempty strings.")
            for key, allowed in judgments.items():
                if item[key] not in allowed:
                    raise ModelOutputValidationError(f"{location}.{key} must be one of {sorted(allowed)}.")
            if item["quote"] not in request:
                raise ModelOutputValidationError(f"{location}.quote must be an exact span of the request.")
            if category == "decisions":
                if item["judgment"] == "user_decision":
                    continue
                problem = "The model identifies a premature solver conclusion"
                suggestion = (
                    "Rewrite the request to express the user's goal without supplying the business decision "
                    "the solver must derive from public evidence. Preserve genuine user-set choices."
                )
            else:
                if (item["basis"] in {"ordinary_business_default", "public_fact"}
                        and item["required_information"] == "query_and_public"):
                    continue
                problem = (
                    "The model identifies an unsupported omission "
                    f"(basis={item['basis']}, required_information={item['required_information']})"
                )
                suggestion = (
                    "Restore the needed preservation constraint or make its basis publicly discoverable. "
                    "Only ordinary business defaults or public facts may justify omissions, never hidden rules. "
                    "Keep all required task information in the query plus publicly discoverable evidence."
                )
            feedback.append({
                "check_id": "task", "owner": "propose", "category": category,
                "quote": item["quote"], "problem": f"{problem} at {item['quote']!r}: {item['reason']}",
                "suggestion": suggestion,
            })
    return feedback


def _unbound_citation_errors(check_id: str, problem: str, summary: dict[str, list[str]]) -> list[str]:
    from src.gen.grade_gen.bindings import _waived_matches

    # Match direct affirmative statements, not proposed additions, negations or
    # incidental paths elsewhere in the finding. An explicit owner must be this check.
    owner = rf"(?-i:{re.escape(check_id)})"
    verb = r"(?:declares|lists|waives|marks|sets|includes|contains)"
    field = r"([A-Za-z_]\w*(?:\.(?:\w+|\*)){2,})"
    subject = rf"(?:{owner}\.(?:binding\.)?)?unbound_fields"
    start = r"(?:^|(?<=[.;:!?,])\s+|\b(?:but|yet|and|because)\s+)(?:(?:the|its)\s+)?"
    finding = problem.strip().translate(str.maketrans("", "", "`'\""))
    claimed = re.findall(start + rf"{subject}\s+{verb}\s+{field}", finding, re.I)
    claimed.extend(re.findall(start + rf"{owner}\s+{verb}\s+{field}\s+in\s+unbound_fields\b", finding, re.I))
    errors = []
    for path in dict.fromkeys(claimed):
        owners = [key for key, fields in summary.items() if any(_waived_matches(path, f) for f in fields)]
        if check_id not in owners:
            errors.append(f"{check_id}.unbound_fields does not declare {path}; actually contains "
                          f"{summary.get(check_id, [])}."
                          + (f" Declared by: {', '.join(sorted(owners))}." if owners else ""))
    return errors


def parse_review(value: object, spec, request: str, evidence: dict, *, require_query_writing: bool = False,
                 require_reply_obligations: bool = False, require_value_grounding: bool = False,
                 preserved_check_ids=()) -> dict:
    """Validate frozen assertion ownership and derive blocking Review feedback."""
    value = last_payload(value)
    if isinstance(value, str):
        raw = value.strip()
        if raw.startswith("<![CDATA[") and raw.endswith("]]>"):
            raw = raw[len("<![CDATA["):-len("]]>")].strip()
        raw = strip_code_fences(raw)
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            truncated = (exc.pos >= max(len(raw) - 20, 0) or raw.count("{") > raw.count("}")
                         or raw.count("[") > raw.count("]"))
            hint = (' Your previous output appears truncated before closing the JSON; group identical rows with '
                    '"rows": "all" and keep each reason to one concise sentence so the full <review> JSON completes.')
            raise ModelOutputValidationError(
                f"Review must contain valid JSON: {exc.msg} at {json_error_context(raw, exc)}." + (hint if truncated else "")
            ) from exc
    required = {"checks", "levers", "clauses"}
    assert isinstance(value, dict) and required <= set(value) <= required | {"query_writing", "value_grounding"}, (
        "Review needs checks, levers, clauses and optionally query_writing and value_grounding."
    )
    if require_value_grounding and "value_grounding" not in value:
        raise ModelOutputValidationError("New reviews require structured Review.value_grounding judgments.")
    grounding_feedback = (
        value_grounding_feedback(value["value_grounding"], evidence, preserved_check_ids)
        if "value_grounding" in value else []
    )
    if require_query_writing and "query_writing" not in value:
        raise ModelOutputValidationError("New reviews require structured Review.query_writing judgments.")
    writing_feedback = query_writing_feedback(value["query_writing"], request) if "query_writing" in value else []
    checks, levers, clauses = value["checks"], value["levers"], value["clauses"]
    assert isinstance(checks, list) and all(
        isinstance(item, dict) and set(item) == {"check_id", "verdict", "problem"} for item in checks
    ), "Review.checks items need exactly check_id, verdict and problem."
    assert [item["check_id"] for item in checks] == [check.id for check in spec.checks], (
        f"Review.checks must list every check once, in order: {[check.id for check in spec.checks]}."
    )
    assert isinstance(levers, list) and all(
        isinstance(item, dict) and set(item) == {"lever", "leak"} and isinstance(item["leak"], str)
        for item in levers
    ), "Review.levers items need exactly lever and a string leak."
    expected = [lever["lever"] for lever in spec.levers]
    assert [item["lever"] for item in levers] == expected, (
        f"Review.levers must list every Design lever once, in order: {expected}."
    )
    sentences = request_sentences(request)
    check_ids = {check.id for check in spec.checks}
    assert isinstance(clauses, list) and all(
        isinstance(item, dict)
        and set(item) in ({"sentence", "kind", "assertions", "mandatory_fields", "answer_fields",
                           "why", "problem", "violation"},
                          {"sentence", "kind", "assertions", "mandatory_fields", "answer_fields",
                           "reply_obligations", "why", "problem", "violation"})
        and type(item["sentence"]) is int
        and isinstance(item["kind"], str) and item["kind"] in {"obligation", "prohibition", "context"}
        and isinstance(item["assertions"], dict) and set(item["assertions"]) <= check_ids
        and isinstance(item["mandatory_fields"], dict)
        and isinstance(item["answer_fields"], dict) and set(item["answer_fields"]) <= check_ids
        and all(isinstance(item[key], str) for key in ("why", "problem", "violation"))
        for item in clauses
    ), ("Review.clauses items need exactly sentence, kind (obligation, prohibition or context), "
        "assertions (Design check to frozen assertion to compared fields), mandatory_fields "
        "(Env.collection.field to [check, assertion, field] or []), answer_fields (Design check to "
        "frozen row assertion to the fields the sentence asks to be told, or {}), why, problem and violation.")
    assert [item["sentence"] for item in clauses] == list(range(1, len(sentences) + 1)), (
        f"Review.clauses must list every numbered request sentence once, in order: 1 to {len(sentences)}."
    )
    for item in clauses:
        location = f"Review.clauses[{item['sentence']}].reply_obligations"
        if "reply_obligations" not in item:
            if require_reply_obligations:
                raise ModelOutputValidationError(f"New reviews require {location}; use [] for action-only clauses.")
            continue
        inventory = item["reply_obligations"]
        if not isinstance(inventory, list):
            raise ModelOutputValidationError(f"{location} must be a list.")
        for obligation in inventory:
            if (not isinstance(obligation, dict) or set(obligation) != {"quote", "coverage"}
                    or not isinstance(obligation["quote"], str) or not obligation["quote"].strip()
                    or not isinstance(obligation["coverage"], str)
                    or obligation["coverage"] not in {"facts", "unsupported"}):
                raise ModelOutputValidationError(
                    f"{location} items need exactly nonempty quote and coverage facts or unsupported."
                )
            if not quotes_request(obligation["quote"], sentences[item["sentence"] - 1]):
                raise ModelOutputValidationError(f"{location}.quote must quote its own request sentence.")
    feedback, unquoted, review_format_errors = writing_feedback + grounding_feedback, [], []
    from src.gen.grade_gen.bindings import answer_field_problems, clause_binding_problems
    coverage_problems = [
        clause_binding_problems(item["assertions"], item["mandatory_fields"], evidence)
        + answer_field_problems(item["answer_fields"], evidence)
        for item in clauses
    ]
    unbound_summary = _per_check_unbound_summary(evidence)
    for item in checks:
        assert isinstance(item["verdict"], str) and item["verdict"] in {"ok", "propose", "design"}, (
            "Review verdict must be ok, propose or design."
        )
        assert isinstance(item["problem"], str) and bool(item["problem"].strip()) == (item["verdict"] != "ok"), (
            f"Review.checks.{item['check_id']}: a defect needs a problem and ok needs an empty one."
        )
        if item["verdict"] != "ok":
            review_format_errors.extend(_unbound_citation_errors(item["check_id"], item["problem"], unbound_summary))
            feedback.append({
                "check_id": item["check_id"], "owner": item["verdict"], "problem": item["problem"],
                "suggestion": "Make the request or a cited public basis state this condition."
                if item["verdict"] == "propose" else (
                    "Redesign the unsupported outcome using available evidence while preserving the user's goal. "
                    "Do not weaken a required obligation or substitute a text proxy."
                ),
            })
    for lever, item in zip(spec.levers, levers):
        if not item["leak"].strip():
            continue
        if not quotes_request(item["leak"], request):
            unquoted.append(f"levers.{item['lever']}.leak {item['leak'][:200]!r}")
            continue
        feedback.append({
            "check_id": "task", "owner": "propose", "lever": item["lever"],
            "problem": f"The request undoes the {item['lever']} lever ({lever['realization']}) "
                       f"by stating: {item['leak']!r}",
            "suggestion": "Reword those words so the solver must still discover or derive this; keep the user's goal.",
        })
    for item, binding_problems in zip(clauses, coverage_problems):
        sentence = sentences[item["sentence"] - 1]
        for obligation in item.get("reply_obligations", []):
            if obligation["coverage"] == "unsupported":
                feedback.append({
                    "check_id": ",".join(item["assertions"]) or "task", "owner": "design",
                    "problem": f"Unsupported reply delivery boundary for {obligation['quote']!r}: "
                               "binding.answer_facts supports only typed identifiers, statuses, numbers/units, reason codes, amounts and instants; "
                               "state coverage does not establish delivery of this requested result.",
                    "suggestion": "Redesign around independently checkable delivery without losing the requested "
                                  "deliverable. Do not remove the user request, weaken state assertions, or "
                                  "substitute a status/text proxy for explanation or reasons.",
                })
            elif not any(fields for linked in item["answer_fields"].values() for fields in linked.values()):
                binding_problems.append(
                    f"Reply obligation {obligation['quote']!r} has no answer_fields coverage; "
                    "freeze the requested typed facts in binding.answer_facts."
                )
        # Citation/format mistakes by Review itself (e.g. naming fields absent from frozen
        # projections) must retry ReviewAgent instead of rejecting a valid Propose candidate.
        format_issues = [p for p in binding_problems if p.startswith(("Review ", "Review."))]
        contract_problems = [p for p in binding_problems if not p.startswith(("Review ", "Review."))]
        if format_issues:
            review_format_errors.extend(f"Clause {item['sentence']}: {p}" for p in format_issues)
        # Only unrelated, unselected final records receive this host protection.
        host_covered = (item["kind"] == "prohibition" and not item["assertions"]
                        and not item["mandatory_fields"] and bool(item["why"].strip())
                        and not item["problem"].strip() and not item["violation"].strip())
        ungraded = item["kind"] != "context" and not item["assertions"] and not host_covered
        unexplained = not item["why"].strip()
        if not (ungraded or unexplained or contract_problems or item["problem"].strip() or item["violation"].strip()):
            continue
        feedback.append({
            "check_id": ",".join(item["assertions"]) or "task", "owner": "propose",
            "problem": f"Request sentence {sentence!r} is "
                       + ("graded by no check" if ungraded else
                          "not explained by its frozen assertions" if unexplained else "only partly graded")
                       + (f": {item['problem'].strip()}" if item["problem"].strip() else ".")
                       + (" " + " ".join(contract_problems) if contract_problems else "")
                       + (f" A solver could {item['violation'].strip()} and still pass every check."
                          if item["violation"].strip() else ""),
            "suggestion": (
                "Add or widen an assertion of an existing check so a solver who ignores this sentence "
                "fails (rows_equal over the whole scope for 'only'/'no other'). If it is essentially "
                "unobservable, return to Design; do not delete a legitimate obligation merely to pass Review."
            ),
        })
    requested_answers = {
        (check_id, assertion_id, field)
        for clause in clauses
        for check_id, assertions in clause["answer_fields"].items()
        for assertion_id, fields in assertions.items()
        for field in fields
    }
    for check_id, entry in evidence.items():
        for fact in entry.get("binding", {}).get("answer_facts", []):
            extra = [field for field in fact["fields"]
                     if (check_id, fact["assertion"], field) not in requested_answers]
            if extra:
                feedback.append({
                    "check_id": check_id, "owner": "propose",
                    "problem": f"Answer facts {check_id}/{fact['assertion']} require unrequested reply fields {extra}.",
                    "suggestion": "Remove unrequested fields from answer_facts without weakening the state assertion. "
                                  "Use a keyless singleton for an unkeyed summary, or report unsupported delivery "
                                  "when row association itself is not requested.",
                })
    if review_format_errors:
        raise ModelOutputValidationError(
            "Fix these Review citation errors using exact check IDs, frozen assertion IDs and field names: "
            + " ".join(review_format_errors)
        )
    if unquoted:
        raise ModelOutputValidationError(
            "Each leak quote must be an exact span of the request. These are not: "
            + "; ".join(unquoted) + "."
        )
    return {"accepted": not feedback, "feedback": feedback, "items": value}


def executed_calls(task: Task, max_len: int) -> list[dict]:
    """Pair each reference call ID with its resolved arguments and recorded result."""
    events = [
        event for event in normalize_trajectory(task.reference.trajectory)
        if event["name"] != FINAL_REPLY
    ]
    return [
        {
            "id": step["id"], "tool": step["tool"], "arguments": event["arguments"],
            "result": truncate(str(event["result"]), max_len),
        }
        for step, event in zip(task.construction["tool_calls"], events)
    ]


def previous_findings(context, task: Task) -> list:
    """Blocking Review findings on the latest earlier candidate of the same Design, which this one repairs."""
    earlier = getattr(getattr(context, "current_turn", None), "tasks", None) or []
    for item in reversed([candidate for candidate in earlier if candidate is not task]):
        review_result = (item.construction.get("judges") or {}).get("review") or {}
        if item.spec == task.spec and review_result.get("feedback"):
            return [finding["problem"] for finding in review_result["feedback"]]
        if item.spec != task.spec:
            break
    return []


@retry("review_agent", fresh_session=True)
async def review(gen, context, task: Task, *, sub_id: str) -> dict:
    """Inspect the frozen task contract and route any defect to its owner."""
    from src.tools.schema_version import task_schema_exporter_version
    exporter_version = task_schema_exporter_version(task)
    active = gen._active_envs(context)
    from src.gen.grade_gen.bindings import resolved_binding_sources
    entries = task.construction["evidence"]
    review_context = ReviewContext(
        id=context.id,
        query=task.query,
        spec=task.spec,
        evidence=entries,
        source_facts=resolved_binding_sources(entries, context.current_turn.init_state) if any(
            "binding" in entry for entry in entries.values()) else {},
        executed_calls=executed_calls(task, gen.config.max_evidence_item_chars),
        history=render_turns(context.turns),
        # Outcomes, state and phase scope belong to Backward; Review owns clause field coverage and asks.
        tools=render_tools(gen.tool_manager.filter_tools(active, exporter_version=exporter_version),
                           mode="md", exporter_version=exporter_version),
        previous=previous_findings(context, task),
        preserved_check_ids=task.construction.get("evolution", {}).get("preserved_check_ids", []),
    )
    result = await gen._run_stage(
        gen.review_agent,
        id=context.id,
        sub_id=sub_id,
        context=review_context,
        tags=(REVIEW_TAG,),
        build_prompt=lambda: REVIEW_AGENT_USER_PROMPT,
    )
    return parse_review(result[REVIEW_TAG], task.spec, task.query, entries,
                        require_query_writing=True, require_reply_obligations=True, require_value_grounding=True,
                        preserved_check_ids=review_context.preserved_check_ids or [])
