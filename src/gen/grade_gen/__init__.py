from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Awaitable, Callable, Dict, List, Optional

from agents import Agent

from src.gen import Gen, GenConfig
from src.gen.task_contract import TaskSpec
from src.gen.grade_gen.bindings import bound_evidence
from src.gen.grade_gen.instructions import (
    get_audit_agent_instructions,
    get_grade_agent_instructions,
)
from src.gen.grade_gen.grade import (
    GradeFCN,
    GradeReport,
    GradeSpec,
    bind_grade_spec,
    compile_grade_fcn,
    grade_spec_from_contract,
    implementation_digest,
    implementation_source,
    validate_grade_implementation,
)
from src.gen.grade_gen.prompts import (
    AUDIT_AGENT_USER_PROMPT,
    AUDIT_TAG,
    GRADE_FUNCTION_TAG,
    GRADE_AGENT_USER_PROMPT,
    GRADE_REVISE_PROMPT,
)
from src.gen.grade_gen.state import (
    BLOCKING_KINDS,
    MAX_AUDIT_CASES,
    MIN_NEGATIVE_CASES,
    GRADE_EVIDENCE_LIMIT,
    MISMATCH_DIFF_LIMIT,
    audit_cases_used,
    audited,
    verified_negative_count,
    development_trials,
    diagnostic_probes,
    diagnostic_binding,
    current_diagnostic_facts,
    evaluate_trials,
    executable_contract_findings,
    implementation_feedback,
    noop_trial,
    parse_audit,
    parse_audit_contract_finding,
    parse_diagnostic_dispositions,
    pending_diagnostics,
    ownership_disputes,
    parse_json_object,
    priority_hazards,
    record_contract_finding,
    record_ownership_diagnosis,
    record_observation_diagnosis,
    record_diagnostic_dispositions,
    render_attempts,
    render_changed_records,
    render_exercised_dimensions,
    render_json,
    render_observation_focus,
    render_mismatch_rationales,
    render_outcomes,
    request_correct_route_gaps,
    truncate_value,
    uncovered_checks,
    unwrap_payload,
    validate_audit_labels,
    validate_context,
    validate_contrast_unique,
)
from src.utils.decorator import provider_failure_kind, retry


@dataclass
class GradeGenConfig(GenConfig):
    """Configuration for the contract-first grade-function pipeline."""

    agent_names = ("grade", "audit")

    # Pipeline configuration
    max_repairs: int = 3

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.max_repairs < 0:
            raise ValueError("max_repairs must be non-negative.")


@dataclass
class GradeGenContext:
    """Context during grade-function generation for one task."""

    id: str
    run_id: str = ""

    query: str = ""
    spec: Optional[TaskSpec] = None
    evidence: Dict[str, dict] = field(default_factory=dict)
    history: str = ""
    phase_scope: str = ""
    initial_state: Dict[str, dict] = field(default_factory=dict)
    evidence_schema: str = ""
    trials: List[dict] = field(default_factory=list)
    noop_check_results: Dict[str, bool] = field(default_factory=dict)
    noop_evidence: str = ""
    input_identity: Dict[str, object] = field(default_factory=dict)
    audit_trials: List[dict] = field(default_factory=list)
    audit_budget: int = MAX_AUDIT_CASES # grows by the checks Contrast left without a near-miss
    audit_rejections: List[dict] = field(default_factory=list) # executed cases without usable labels
    retained_trials: List[dict] = field(default_factory=list) # executed witnesses with unadmitted check vectors
    collateral_seed: Dict[str, Dict[str, Dict[str, List[str]]]] = field(default_factory=dict) # records the envs change on open
    # QueryGen supplies the existing disposable public execution / replay / Judge path.
    audit_case_runner: Optional[Callable[[dict, str], Awaitable[dict]]] = None
    reference_plan: List[dict] = field(default_factory=list) # public call IDs and result dependencies
    public_tool_names: List[str] = field(default_factory=list)
    env_refused_checks: List[str] = field(default_factory=list)

    grade_spec: GradeSpec | None = None
    grade_fcn: str = ""
    grade_reports: Dict[str, GradeReport] = field(default_factory=dict)
    review: Dict[str, object] = field(default_factory=dict)
    grade_feedback: Dict[str, object] = field(default_factory=dict)
    validation_findings: List[dict] = field(default_factory=list)
    quality_profile: Dict[str, object] = field(default_factory=dict)
    diagnostic_coverage: Dict[str, object] = field(default_factory=dict)
    diagnostics: List[dict] = field(default_factory=list)

    trustworthy: bool = False


def _bound(context: GradeGenContext) -> bool:
    return bound_evidence(getattr(context, "evidence", None) or {})


def bind_implementation(context: GradeGenContext, implementation: str) -> str:
    """Bind the frozen spec; bound tasks also exempt what their envs change merely on opening."""
    return bind_grade_spec(context.grade_spec, implementation,
                           drift=context.collateral_seed if _bound(context) else None)


class GradeGen(Gen):
    """Generate and audit one task-specific grade function."""

    def __init__(self, config: GradeGenConfig):
        super().__init__(config)

    def load_models(self) -> None:
        """Load models and settings through litellm interface."""
        self.grade_model = self._load_model(self.config.model_alias("grade"))
        self.audit_model = self._load_model(self.config.model_alias("audit"))

    def load_agents(self) -> None:
        """Load and initialize agents using OpenAI Agent SDK."""
        self.grade_agent = Agent(
            name="GradeAgent",
            model=self.grade_model,
            model_settings=self.agent_model_settings("grade"),
            instructions=get_grade_agent_instructions,
        )
        self.audit_agent = Agent(
            name="AuditAgent",
            model=self.audit_model,
            model_settings=self.agent_model_settings("audit"),
            instructions=get_audit_agent_instructions,
        )

    def _agent_sub_id(self, context: GradeGenContext, agent: Agent) -> str:
        """Session key per agent and task run."""
        return f"{agent.name}:{context.run_id}" if context.run_id else agent.name

    @retry("grade_agent")
    async def _implement_grade(
        self,
        context: GradeGenContext,
        *,
        sub_id: str,
        feedback: Optional[dict] = None,
        audit_start: int = 0,
    ) -> str:
        """Implement the accepted outcome contract, or revise confirmed code defects."""
        revision = GRADE_REVISE_PROMPT.format(
            feedback=render_json(feedback.get("feedback", [])),
            disputes=render_mismatch_rationales(context),
        ) if feedback is not None else ""

        def full_prompt(source: str = "", defect: str = "") -> str:
            prompt = GRADE_AGENT_USER_PROMPT.format(
                changed_records=render_changed_records(context),
                attempts=render_attempts(context),
            )
            if source:
                prompt += "\n\n# Current Implementation\n" + source
            if revision:
                prompt += "\n\n" + revision
            if defect:
                prompt += "\n\n# Implementation Defect\n" + defect
            return prompt

        def retain_failed_module(source: str, defect: str) -> None:
            # Replace, rather than accumulate, failed modules in the restart contract.
            self.context_manager.clear_prompt_contract(context.id, sub_id)
            self.context_manager.remember_prompt_contract(context.id, sub_id, full_prompt(source, defect))

        prompt = self.context_manager.get_prompt_contract(context.id, sub_id)
        if prompt is None and feedback is None:
            prompt = full_prompt()
        elif prompt is None:
            # A continuation already has the module and earlier cases. An overflow restart
            # has neither: retain a complete repair contract without resending it every turn.
            restart_prompt = full_prompt(implementation_source(context.grade_fcn))
            self.context_manager.remember_prompt_contract(
                context.id, sub_id, restart_prompt,
            )
            if not await self.context_manager.get_session(context.id, sub_id).get_items(limit=1):
                prompt = restart_prompt
            else:
                prompt = revision
                if new_trials := context.audit_trials[audit_start:]:
                    prompt += "\n\n# New Audit Attempts\n" + render_attempts(context, trials=new_trials)

        output_json = await self._run_stage(
            self.grade_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(GRADE_FUNCTION_TAG,), build_prompt=lambda: prompt, bare_code_tag=GRADE_FUNCTION_TAG,
        )
        payload = output_json[GRADE_FUNCTION_TAG]
        if isinstance(payload, list) and payload:
            # Both Python and the unsupported JSON packet are complete outputs. An earlier
            # parsed diagnostic must not override a later corrected Python module.
            payload = payload[-1]
        implementation = unwrap_payload(payload)
        diagnostic = payload if isinstance(payload, dict) else None
        if diagnostic is None and implementation.startswith("{"):
            try:
                diagnostic = json.loads(implementation)
            except json.JSONDecodeError:
                pass
        if isinstance(diagnostic, dict) and "unsupported_contract" in diagnostic:
            assert set(diagnostic) == {"unsupported_contract"}, (
                "An unsupported contract needs only unsupported_contract with a quote and problem."
            )
            finding = parse_audit_contract_finding(
                {"contract_finding": diagnostic["unsupported_contract"]}, request=context.query,
            )
            record_contract_finding(context, finding)
            raise ValueError("Unsupported grade contract: " + finding["problem"])
        try:
            code = bind_implementation(context, implementation)
            grade_fcn = compile_grade_fcn(code, execution_timeout=10.0)
            validate_grade_implementation(context.grade_spec, grade_fcn)
        except Exception as exc:
            problem = f"Your <{GRADE_FUNCTION_TAG}> module is not a valid grader: {type(exc).__name__}: {exc}."
            retain_failed_module(implementation, problem)
            raise AssertionError(problem) from exc
        # A crash on visible evidence is an output defect: fix it in this session, not with a repair
        attempts = [noop_trial(context), *development_trials(context)]
        reports = {
            trial["id"]: grade_fcn.evaluate(
                trial.get("trajectory", []), context.initial_state, trial.get("final_state", {}))
            for trial in attempts
        }
        crashes = {key: report.error for key, report in reports.items() if report.error}
        if crashes:
            problem = f"Your module raises on visible attempts; fix these runtime errors: {render_json(crashes)}"
            retain_failed_module(implementation, problem)
            raise AssertionError(problem)
        context.grade_reports = reports
        if gaps := executable_contract_findings(context, attempts):
            context.grade_fcn = code
            context.validation_findings = gaps
            context.grade_feedback = {
                "accepted": False,
                "feedback": [{**gap, "kind": "contract_defect", "owner": "query_gen"} for gap in gaps],
            }
            raise ValueError("Grade qualification needs QueryGen contract review: " + gaps[0]["problem"])
        # The valid reference must fit the frozen field/lifecycle permissions on observed identities.
        reference = next((trial for trial in context.trials if trial.get("provenance") == "reference"), None)
        collateral = reports[reference["id"]].collateral if reference and _bound(context) else {}
        if collateral.get("passed") is False:
            problem = (
                "The reference has changes outside frozen mutation permissions or observed identities: "
                f"{render_json(collateral['evidence']['unrequested_changes'])}. Return the substantively checked "
                "records with their @record identities only where this binding's mutations authorize the "
                "actual changed fields/lifecycle. Claims never grant extra permission. If the reviewed "
                "binding omits a necessary supported effect, return unsupported_contract; do not claim unrelated rows."
            )
            retain_failed_module(implementation, problem)
            raise AssertionError(problem)
        return code

    @retry("audit_agent", fresh_session=True)
    async def _audit_grade(
        self,
        context: GradeGenContext,
        grade_fcn: GradeFCN,
        *,
        sub_id: str,
        diagnostic: bool = False,
    ) -> None:
        """Diagnose ownership, or execute public counterexamples on the current source."""
        if not diagnostic and context.audit_case_runner is None:
            raise ValueError("Executable audit requires a public contrast case runner.")
        remaining = max(0, context.audit_budget - audit_cases_used(context))
        uncovered_ids = uncovered_checks(context)
        retained = pending_diagnostics(context)
        if diagnostic:
            binding = diagnostic_binding(context.spec, context.evidence)
            retained = [entry for entry in retained if entry["binding_sha256"] == binding and not entry.get("diagnosis")
                        and entry["finding"].get("kind") != "observation_review"]

        def build_prompt() -> str:
            ref_trial = next((t for t in context.trials if t.get("provenance") == "reference"), None)
            discrepancies = []
            for entry in retained:
                facts = current_diagnostic_facts(context, entry)
                from src.gen.grade_gen.evidence import attempt_identity, semantic_public_facts
                from src.gen.grade_gen.state import render_fact_spans
                captured = next((case for case in development_trials(context)
                                 if attempt_identity(case) == entry["attempt_sha256"]), None)
                metadata = {key: value for key, value in entry.items() if key not in {"evidence", "resolutions"}}
                original = entry["evidence"]
                if entry.get("review_key"):
                    metadata = truncate_value(render_json(metadata), GRADE_EVIDENCE_LIMIT)
                    original = truncate_value(original, MISMATCH_DIFF_LIMIT)
                    facts = {key: truncate_value(value, GRADE_EVIDENCE_LIMIT if key == "assertions" else MISMATCH_DIFF_LIMIT)
                             for key, value in facts.items()}
                discrepancies.append(
                    f"## Diagnostic {entry['id']}\n{metadata if isinstance(metadata, str) else render_json(metadata)}\n"
                    f"Original evidence (exact text):\n{original}\n"
                    f"{render_fact_spans('diagnostic/' + entry['id'] + '/current', facts, source_sha256=implementation_digest(context.grade_fcn))}\n"
                    + (render_fact_spans('attempt/' + entry['attempt_sha256'], semantic_public_facts(captured))
                       if diagnostic and captured else "")
                )
            discrepancy_text = "\n\n".join(discrepancies) or "None"
            if not diagnostic:
                label_findings = [finding for finding in context.validation_findings
                                  if finding["kind"] == "label_dispute" and finding.get("check_id")]
                if label_findings:
                    discrepancy_text += (
                        "\n\n# Non-target per-check disagreements (not proven label errors)\n"
                        "Reconcile each intent with its frozen assertion and actual facts. An unrelated "
                        "obligation embedded in the binding needs a request-grounded contract_finding; "
                        "do not change labels or fabricate observations to make the vectors agree.\n"
                        + render_mismatch_rationales(context, findings=label_findings)
                    )
            if diagnostic:
                return ("# Ownership diagnosis (no execution or case credit)\n"
                        "Diagnose every supplied conflict; do not fit labels or propose challenges.\n"
                        "Return a quoted contract_finding, diagnosis.owner=unresolved with problem, or "
                        "diagnosis.owner=implementation with findings naming diagnostic_id, assertion_id, "
                        "source_quote, evidence_quote and explanation. For a possible label error grounded in "
                        "controlling public facts, unresolved may include adjudication=[{diagnostic_id, "
                        "request_quote, evidence_quote}]. Copy exact request and immutable attempt facts; "
                        "unknown authority stays unresolved without adjudication. Never rebind a truthful observer.\n"
                        f"# Original discrepancies\n{discrepancy_text}\n"
                        f"# Implementation\n{implementation_source(context.grade_fcn)}")
            neg_count = verified_negative_count(context)
            required_note = "" if audited(context) else " No case has tested this implementation yet: propose at least one."
            if neg_count < MIN_NEGATIVE_CASES:
                required_note += (
                    f" Only {neg_count} negative case(s) exist so far: include at least one distinct"
                    " 'fail' challenge testing another failure mode."
                )
            return AUDIT_AGENT_USER_PROMPT.format(
                implementation=implementation_source(context.grade_fcn),
                outcomes=render_outcomes(context, grade_fcn),
                rejections=render_json(context.audit_rejections),
                uncovered=render_json(uncovered_ids) if uncovered_ids else "None",
                discrepancies=discrepancy_text,
                observation=render_observation_focus(context),
                diagnostics=diagnostic_probes(context, grade_fcn),
                hazards=priority_hazards(
                    context.spec, context.evidence,
                    ref_trial.get("trajectory") if ref_trial else None,
                    env_refused_checks=getattr(context, "env_refused_checks", None),
                ),
                attempts=render_attempts(context),
                exercised=render_exercised_dimensions(ref_trial, development_trials(context)),
                remaining=remaining,
                reference_plan=render_json(context.reference_plan),
                required=required_note,
            )

        check_ids = [check.id for check in context.spec.checks]
        output_json = await self._run_stage(
            self.audit_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(AUDIT_TAG,), build_prompt=build_prompt, bare_json_tag=AUDIT_TAG,
        )
        payload = parse_json_object(output_json[AUDIT_TAG], f"<{AUDIT_TAG}>")
        reviews = [entry for entry in retained if entry["finding"].get("kind") == "observation_review"]
        if reviews and not diagnostic:
            assert "diagnosis" not in payload, (
                "Disposition every selected observation_review by diagnostic_id in diagnostic_dispositions."
            )
        finding = (
            parse_audit_contract_finding(payload, request=context.query, check_ids=None if diagnostic else check_ids)
            if "contract_finding" in payload else None
        )
        if diagnostic:
            if finding:
                record_contract_finding(context, finding)
                for entry in retained:
                    entry["diagnosis"] = {"owner": "contract", **finding}
                context.grade_feedback["feedback"] = [
                    {"kind": "contract_defect", "owner": "query_gen", "check_id": check_id, **finding}
                    for check_id in sorted({entry["check_id"] for entry in retained})
                ]
                raise ValueError("Grade qualification needs QueryGen contract review: " + finding["problem"])
            record_ownership_diagnosis(context, payload)
            return
        if finding:
            # Audit diagnoses a contract defect; it cannot change QueryGen's frozen semantics.
            record_contract_finding(context, finding)
            raise ValueError("Grade qualification needs QueryGen contract review: " + finding["problem"])
        if "diagnosis" in payload:
            record_observation_diagnosis(context, payload)
            return
        dispositions = parse_diagnostic_dispositions(context, payload)
        review_ids = {entry["id"] for entry in reviews}
        review_decisions = [item for item in dispositions if item["diagnostic_id"] in review_ids
                            and item.get("owner") in {"implementation", "contract", "unresolved"}]
        if review_decisions:
            assert not payload.get("challenges"), "Factual ownership decisions cannot execute challenges or earn case credit."
            record_diagnostic_dispositions(context, [item for item in dispositions if item["diagnostic_id"] in review_ids],
                                           audit_trials=[])
            return
        challenges = parse_audit(payload, check_ids=check_ids, remaining=remaining,
                                 plan=context.reference_plan, tools=set(context.public_tool_names))
        observation_pending = any(entry["finding"].get("kind") == "observer_source_mismatch" for entry in retained)
        assert challenges or not observation_pending, "Observer repair requires a new native final-source Audit case."
        audit_start = len(context.audit_trials)
        # Audit must execute a final-source case and fill actual negative coverage, not attest to hints.
        assert challenges or (audited(context) and not uncovered_ids), (
            f"Checks {uncovered_ids} still lack a failing case: propose a reachable negative."
            if uncovered_ids else "No case has tested this implementation yet: propose at least one."
        )
        source_hash = implementation_digest(context.grade_fcn)
        for challenge in challenges:
            used_ids = {trial["id"] for trial in development_trials(context)}
            used_ids.update(item.get("trial_id") for item in context.audit_rejections)
            case_index = audit_cases_used(context) + 1
            while f"audit_{case_index}" in used_ids:
                case_index += 1
            case_id, trial = f"audit_{case_index}", None
            try:
                trial = await context.audit_case_runner(challenge, case_id)
                trial.update(id=case_id, audit_instruction=challenge["instruction"], audit_expect=challenge["expect"],
                             audit_grade_fcn_sha256=source_hash)
                validate_audit_labels(trial, set(check_ids))
                validate_contrast_unique(trial, [*context.trials, *context.audit_trials])
            except ValueError as exc:
                from src.gen.grade_gen.contrast import ContrastCaseError
                if isinstance(exc, ContrastCaseError):
                    trial = exc.case
                    trial.update(id=case_id, audit_instruction=challenge["instruction"],
                                 audit_expect=challenge["expect"], audit_grade_fcn_sha256=source_hash)
                if provider_failure_kind(exc):
                    raise
                # Spend the budget; an invalid case is not evidence, but retain Judge rationale
                # when execution reached judging so AuditAgent can avoid repeating the same mistake.
                rejection = {
                    "kind": "audit_case_invalid", "trial_id": case_id,
                    "check_id": challenge["check_id"], "problem": str(exc),
                    "audit_grade_fcn_sha256": source_hash,
                }
                if isinstance(trial, dict):
                    rejection["case"] = deepcopy(trial)
                    if "judge_decision" in trial:
                        rejection["judge_decision"] = trial["judge_decision"]
                    if isinstance(trial.get("check_results"), dict):
                        rejection["check_results"] = trial["check_results"]
                    if trial.get("judge_evidence"):
                        rejection["judge_evidence"] = truncate_value(trial["judge_evidence"], 600)
                    if trial.get("replay_verified") is True:
                        from src.gen.grade_gen.evidence import attempt_identity, merge_repair_cases
                        existing = next((case for case in development_trials(context)
                                         if attempt_identity(case) == attempt_identity(trial)), None)
                        if existing is not None:
                            merged = merge_repair_cases([existing, trial])[0]
                            # Duplicate executions cannot erase a prior semantic disagreement.
                            for group in (context.trials, context.audit_trials, context.retained_trials):
                                for case in group:
                                    if case["id"] == existing["id"]:
                                        case.update(semantic_reviews=merged["semantic_reviews"],
                                                    semantic_resolutions=merged.get("semantic_resolutions", []),
                                                    semantic_disputed=merged["semantic_disputed"],
                                                    request_satisfied=merged["request_satisfied"])
                        else:
                            context.retained_trials.append(deepcopy(trial))
                context.audit_rejections.append(rejection)
                # One replacement of an unexecutable final-source test, never a waiver of
                # executed attempts, failed labels, duplicates or replay divergence.
                if (isinstance(exc, ContrastCaseError) and exc.pre_judge_plan_error
                        and not audited(context) and audit_cases_used(context) >= context.audit_budget
                        and not any(item.get("replacement_granted")
                                    and item.get("audit_grade_fcn_sha256") == source_hash
                                    for item in context.audit_rejections)):
                    rejection["replacement_granted"] = True
                    context.audit_budget += 1
                continue
            # An admitted case is scored on its Judge labels; an unmet request surfaces as a contract gap
            context.audit_trials.append(trial)
        evaluate_trials(context, grade_fcn)
        record_diagnostic_dispositions(
            context, dispositions, audit_trials=context.audit_trials[audit_start:] if observation_pending else None,
        )
        if audited(context) and any(entry["id"] in {item["diagnostic_id"] for item in dispositions}
                                    for entry in pending_diagnostics(context)):
            raise ValueError("Grade qualification lacks an evidenced final-source diagnostic disposition")

    async def gen(self, context: GradeGenContext) -> str:
        """Implement, audit, and qualify one trustworthy grade function."""
        context.trustworthy = False
        try:
            return await self._generate(context)
        finally:
            tag = f"run_{str(context.run_id).replace(':', '-')}" if context.run_id else ""
            await self.dump_log(context.id, *((tag,) if tag else ()))

    async def _generate(self, context: GradeGenContext) -> str:
        """Run the implement / audit / repair loop; `gen` persists the agent log."""
        from src.gen.grade_gen.state import evidence_quality_profile
        context.quality_profile = evidence_quality_profile(context)
        from src.gen.grade_gen.evidence import _semantic_verdict
        unresolved_labels = [case for case in development_trials(context) if _semantic_verdict(case) is None]
        if unresolved_labels:
            context.grade_feedback = {"accepted": False, "feedback": [
                {"kind": "label_dispute", "owner": "query_gen", "trial_id": case["id"],
                 "problem": "Immutable whole-request reviews disagree or lack a controlling verdict; bounded independent adjudication is required."}
                for case in unresolved_labels]}
        validate_context(context)
        # A check without a near-miss costs one Audit case, in place of Contrast's old rollout fallback
        context.audit_budget = MAX_AUDIT_CASES + len(uncovered_checks(context))

        context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
        if gaps := request_correct_route_gaps(context, development_trials(context)):
            context.trustworthy = False
            context.validation_findings = gaps
            context.grade_feedback = {
                "accepted": False,
                "feedback": [{**gap, "kind": "contract_defect", "owner": "query_gen"} for gap in gaps],
            }
            raise ValueError("Grade qualification needs QueryGen contract review: " + gaps[0]["problem"])
        from src.utils.hashing import sha256_json
        frozen_spec = sha256_json(asdict(context.grade_spec))
        frozen_evidence = sha256_json(context.evidence)
        self.logger.logger.info(
            "✅ Outcome contract accepted | %d constraints | %d subgoals",
            len(context.grade_spec.constraints), len(context.grade_spec.subgoals),
        )
        context.grade_fcn = await self._implement_grade(
            context, sub_id=self._agent_sub_id(context, self.grade_agent),
        )

        binding = diagnostic_binding(context.spec, context.evidence)
        if any(entry.get("binding_sha256") != binding for entry in pending_diagnostics(context)):
            # Prior audit cases were spent discovering a contract defect on an earlier binding;
            # guarantee at least one fresh final-source Audit slot for the repaired binding.
            context.audit_budget = max(context.audit_budget, audit_cases_used(context) + 1)
        # The one semantic round is charged even after context recreation, never per source.
        diagnostic_spent = any(entry.get("diagnostic_round") and entry.get("binding_sha256") == binding
                               for entry in context.diagnostics)
        repairs_used = int(diagnostic_spent)
        audit_cases_attached = len(context.audit_trials)

        async def audit(*, diagnostic: bool = False) -> None:
            sub_id = self._agent_sub_id(context, self.audit_agent)
            self.context_manager.reset_session(context.id, sub_id)
            self.context_manager.clear_prompt_contract(context.id, sub_id)
            await self._audit_grade(context, grade_fcn, sub_id=sub_id, diagnostic=diagnostic)

        while True:
            if (sha256_json(asdict(context.grade_spec)) != frozen_spec
                    or sha256_json(context.evidence) != frozen_evidence):
                raise ValueError("Reviewed bindings changed during implementation; rebind in QueryGen")
            grade_fcn = compile_grade_fcn(context.grade_fcn, execution_timeout=10.0)
            try:
                evaluate_trials(context, grade_fcn)
            except Exception as exc:
                raise RuntimeError(f"GradeGen trial evaluation infrastructure failure: {exc}") from exc

            gaps = [finding for finding in context.validation_findings if finding["kind"] == "contract_gap"]
            pending = pending_diagnostics(context)
            gaps.extend({"kind": "contract_gap", "check_id": entry["check_id"], **entry["diagnosis"]}
                        for entry in pending if entry.get("binding_sha256") == binding
                        and entry.get("diagnosis", {}).get("owner") == "contract")
            if gaps:
                context.grade_feedback = {
                    "accepted": False,
                    "feedback": [{**gap, "kind": "contract_defect", "owner": "query_gen"} for gap in gaps],
                }
                raise ValueError("Grade qualification needs QueryGen contract review: " + gaps[0]["problem"])

            findings = [finding for finding in context.validation_findings
                        if finding["kind"] in BLOCKING_KINDS or finding["kind"] == "label_dispute"]
            disputes = ownership_disputes(context)
            disputed_trials = {finding["trial_id"] for finding in disputes}
            definite = [finding for finding in findings if finding["kind"] in BLOCKING_KINDS
                        and finding not in disputes
                        and not (finding["kind"] == "hard_violation_leakage" and finding["trial_id"] in disputed_trials)]
            definite.extend({"kind": "implementation_diagnosis", "check_id": entry["check_id"],
                             "problem": entry["diagnosis"]["explanation"], "diagnosis": entry["diagnosis"],
                             "original_evidence": entry["evidence"]}
                            for entry in pending if entry["finding"].get("kind") == "observer_source_mismatch"
                            and entry.get("diagnosis", {}).get("owner") == "implementation"
                            and entry.get("diagnosis", {}).get("grade_fcn_sha256", entry["grade_fcn_sha256"]) == implementation_digest(context.grade_fcn))

            if not definite and pending:
                same_binding = [entry for entry in pending if entry["binding_sha256"] == binding]
                undiagnosed = [entry for entry in same_binding if not entry.get("diagnosis")
                               and entry["finding"].get("kind") != "observation_review"]
                if undiagnosed and not diagnostic_spent and repairs_used < self.config.max_repairs:
                    undiagnosed[0]["diagnostic_round"] = True
                    diagnostic_spent = True
                    repairs_used += 1
                    await audit(diagnostic=True)
                    continue
                disputed_checks = {(finding["trial_id"], finding.get("check_id")) for finding in disputes}
                from src.gen.grade_gen.state import corrected_diagnostic_label
                unresolved = [entry for entry in same_binding
                              if (entry["finding"].get("kind") != "observation_review" or entry.get("diagnosis"))
                              and (entry.get("diagnosis", {}).get("owner") != "implementation"
                                   or ((entry["trial_id"], entry["check_id"]) in disputed_checks
                                       and entry["diagnosis"]["source_quote"] not in implementation_source(context.grade_fcn)))
                              and not corrected_diagnostic_label(entry, development_trials(context), context.input_identity)]
                if unresolved:
                    context.grade_feedback = {"accepted": False, "feedback": [
                        {"kind": "ownership_unresolved", "owner": "unresolved", "diagnostic_id": entry["id"],
                         "trial_id": entry["trial_id"], "check_id": entry["check_id"],
                         "attempt_sha256": entry["attempt_sha256"],
                         "problem": entry.get("diagnosis", {}).get("problem", "Ownership remains unresolved: no applicable implementation diagnosis or diagnostic allowance remains."),
                         "evidence": entry["evidence"]} for entry in unresolved]}
                    raise ValueError("Grade qualification has unresolved ownership diagnostics")
                if disputes:
                    definite = [{"kind": "implementation_diagnosis", "check_id": entry["check_id"],
                                 "problem": entry["diagnosis"]["explanation"], "diagnosis": entry["diagnosis"],
                                 "original_evidence": entry["evidence"]}
                                for entry in same_binding if entry.get("diagnosis", {}).get("owner") == "implementation"
                                and (entry["trial_id"], entry["check_id"]) in disputed_checks]

            if definite:
                context.grade_feedback = implementation_feedback(definite)
                if repairs_used >= self.config.max_repairs:
                    raise ValueError("Grade implementation rejected after repair budget")
                repairs_used += 1
                context.grade_fcn = await self._implement_grade(
                    context, sub_id=self._agent_sub_id(context, self.grade_agent),
                    feedback=context.grade_feedback, audit_start=audit_cases_attached,
                )
                audit_cases_attached = len(context.audit_trials)
                # Only actual code repair reserves an executable final-source case.
                context.audit_budget = max(context.audit_budget, audit_cases_used(context) + 1)
                continue

            if findings:
                # A resolved non-target disagreement may expose an overcoupled binding, not a
                # bad label. Give the existing final-source Audit its opportunity to identify
                # that owner before handing off; unknown semantics/provenance still stop here.
                if (_bound(context) and not audited(context)
                        and audit_cases_used(context) < context.audit_budget
                        and all(finding["kind"] == "label_dispute" and finding.get("check_id")
                                and type(finding.get("expected")) is bool
                                and type(finding.get("actual")) is bool for finding in findings)):
                    await audit()
                    continue
                context.grade_feedback = {"accepted": False, "feedback": [
                    {**finding, "owner": "query_gen"} for finding in findings]}
                raise ValueError("Grade qualification needs QueryGen label adjudication for non-target subgoals")

            if ((audit_cases_used(context) < context.audit_budget or pending and audited(context))
                    and (pending or not audited(context) or uncovered_checks(context))):
                await audit()
                continue
            if pending:
                raise ValueError("Grade qualification lacks an evidenced final-source diagnostic disposition")
            if uncovered := uncovered_checks(context):
                raise ValueError(f"Grade function lacks an executed negative for checks: {uncovered}")
            if not audited(context):
                raise ValueError("Grade function lacks an admitted Audit case for its final implementation")
            context.grade_feedback = {"accepted": True, "feedback": []}
            context.trustworthy = True
            self.logger.logger.info("✅ Grade function accepted over %d trials", len(context.grade_reports) - 1)
            return context.grade_fcn
