from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from agents import Agent

from src.gen import Gen, GenConfig, cleanup_log_and_session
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
from src.gen.grade_gen.bindings import answer_fact_checks
from src.gen.grade_gen.state import (
    BLOCKING_KINDS,
    MAX_AUDIT_CASES,
    audit_count,
    audit_polarity_counts,
    audit_cases_used,
    audited,
    development_trials,
    diagnostic_probes,
    evaluate_trials,
    implementation_feedback,
    parse_audit,
    parse_audit_contract_finding,
    parse_json_object,
    priority_hazards,
    record_contract_finding,
    render_attempts,
    render_changed_records,
    render_json,
    render_mismatch_rationales,
    render_outcomes,
    request_correct_route_gaps,
    truncate_value,
    uncovered_checks,
    uncovered_variations,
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
    min_final_audit_cases: int = 1
    audit_mode: str = "always"  # "always" (legacy default), "risk_based", or "off"

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.max_repairs < 0:
            raise ValueError("max_repairs must be non-negative.")
        if type(self.min_final_audit_cases) is not int or not 1 <= self.min_final_audit_cases <= MAX_AUDIT_CASES:
            raise ValueError(f"min_final_audit_cases must be between 1 and {MAX_AUDIT_CASES}.")
        if self.min_final_audit_cases > 1 and self.audit_mode != 'always':
            raise ValueError('Multiple final audit cases require audit_mode=always.')
        if self.audit_mode not in ("always", "risk_based", "off"):
            raise ValueError("audit_mode must be one of 'always', 'risk_based', or 'off'.")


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
    collateral_seed: Dict[str, Dict[str, Dict[str, List[str]]]] = field(default_factory=dict) # records the envs change on open
    # QueryGen supplies the existing disposable public execution / replay / Judge path.
    audit_case_runner: Optional[Callable[[dict, str], Awaitable[dict]]] = None
    reference_plan: List[dict] = field(default_factory=list) # public call IDs and result dependencies
    public_tool_names: List[str] = field(default_factory=list)
    env_refused_checks: List[str] = field(default_factory=list)
    blind_collision: Dict[str, object] = field(default_factory=dict)

    grade_spec: GradeSpec | None = None
    grade_fcn: str = ""
    grade_reports: Dict[str, GradeReport] = field(default_factory=dict)
    review: Dict[str, object] = field(default_factory=dict)
    grade_feedback: Dict[str, object] = field(default_factory=dict)
    validation_findings: List[dict] = field(default_factory=list)
    audit_skipped_reason: str = ""

    trustworthy: bool = False
    label_adjudicator: Any = None
    adjudicated_trial_ids: set[str] = field(default_factory=set)
    confirmed_label_disputes: set[tuple[str, str]] = field(default_factory=set)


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
        self.grade_model = self._load_model(self.config.model_alias("grade"), replay_reasoning=False)
        self.audit_model = self._load_model(self.config.model_alias("audit"), replay_reasoning=False)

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
        attempts = [{"id": "noop", "final_state": context.initial_state}, *development_trials(context)]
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
        # The judged reference defines the work: every record it changes must be claimed by an observed row
        for trial in attempts:
            if trial.get("provenance") != "reference" or not _bound(context):
                continue
            collateral = reports[trial["id"]].collateral
            if collateral.get("passed") is not False:
                continue
            changes = collateral["evidence"]["unrequested_changes"]
            pointers = "; ".join("missing @record claim for " + render_json([c["env"], c["collection"], c["id"]])
                                 for c in changes)
            problem = (
                f"Reference preflight: {pointers}. Unclaimed effects: {render_json(changes)}. Return each changed record the "
                "check's scope covers with its \"@record\" (table() rows carry it; a row derived from several "
                "records lists all of them). If the frozen checks cover no such record, return unsupported_contract."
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
    ) -> None:
        """Execute public counterexamples and score independently judged target failures."""
        if context.audit_case_runner is None:
            raise ValueError("Executable audit requires a public contrast case runner.")
        remaining = context.audit_budget - audit_cases_used(context)
        uncovered_ids = uncovered_checks(context)
        minimum = getattr(getattr(self, "config", None), "min_final_audit_cases", 1)
        needed = minimum - audit_count(context)
        final_pass, final_fail = audit_polarity_counts(context)
        need_fail = minimum >= 2 and final_fail == 0
        need_pass = minimum >= 2 and final_pass == 0

        def build_prompt() -> str:
            ref_trial = next((t for t in context.trials if t.get("provenance") == "reference"), None)
            if needed <= 0 and not need_fail:
                required = ""
            elif need_fail and need_pass:
                required = (
                    f" Need {max(needed, 2)} more distinct admitted cases on this source. Target BOTH precision and recall: "
                    "include at least one wrong-value/missing-join negative (expect=\"fail\") AND at least one "
                    "supported alternate-route/self-correction/allowed_variation positive (expect=\"pass\") where legally reachable."
                )
            elif need_fail:
                required = (
                    f" Need {max(needed, 1)} more distinct admitted case(s) on this source, including a wrong-value or "
                    "missing-join negative (expect=\"fail\") to test precision."
                )
            elif need_pass:
                required = (
                    f" Need {max(needed, 1)} more distinct admitted case(s) on this source; prioritize a supported "
                    "alternate-route/recovery/allowed_variation positive (expect=\"pass\") to test recall "
                    "(use a distinct negative only if no second legal route exists)."
                )
            else:
                required = (
                    f" Need {needed} more distinct admitted cases on this source. Target separate risks; "
                    "prefer a wrong-value negative and a supported alternate-route positive where possible."
                )
            return AUDIT_AGENT_USER_PROMPT.format(
                implementation=implementation_source(context.grade_fcn),
                outcomes=render_outcomes(context, grade_fcn),
                rejections=render_json(context.audit_rejections),
                uncovered=render_json(uncovered_ids) if uncovered_ids else "None",
                diagnostics=diagnostic_probes(context, grade_fcn),
                hazards=priority_hazards(
                    context.spec, context.evidence,
                    ref_trial.get("trajectory") if ref_trial else None,
                    env_refused_checks=getattr(context, "env_refused_checks", None),
                ),
                attempts=render_attempts(context),
                remaining=remaining,
                reference_plan=render_json(context.reference_plan),
                required=required,
            )

        check_ids = [check.id for check in context.spec.checks]
        output_json = await self._run_stage(
            self.audit_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(AUDIT_TAG,), build_prompt=build_prompt, bare_json_tag=AUDIT_TAG,
        )
        payload = parse_json_object(output_json[AUDIT_TAG], f"<{AUDIT_TAG}>")
        finding = (
            parse_audit_contract_finding(payload, request=context.query)
            if "contract_finding" in payload else None
        )
        challenges = parse_audit(payload, check_ids=check_ids, remaining=remaining,
                                 plan=context.reference_plan, tools=set(context.public_tool_names),
                                 trials=development_trials(context),
                                 reply_graded_checks=answer_fact_checks(context.evidence))
        if finding:
            # Audit diagnoses a contract defect; it cannot change QueryGen's frozen semantics.
            record_contract_finding(context, finding)
            raise ValueError("Grade qualification needs QueryGen contract review: " + finding["problem"])
        # An empty answer would re-ask Audit forever while a check still lacks a negative
        assert challenges or (needed <= 0 and not need_fail and not uncovered_ids), (
            f"Checks {uncovered_ids} still lack a failing case: propose a \"fail\" case for each."
            if uncovered_ids else ("No case has tested this implementation yet: propose at least one."
                                   if not audited(context) else f"Need {max(needed, 1)} more distinct Audit case(s).")
        )
        # Every task with a subgoal has reachable negatives; never spend the entire
        # multi-case final audit allowance on positives-only without a single negative.
        if (need_fail and (needed <= 0 or len(challenges) >= needed)
                and challenges and all(ch["expect"] == "pass" for ch in challenges)):
            raise AssertionError(
                "Multi-case final audit requires at least one \"fail\" case testing precision; "
                "do not propose only \"pass\" cases."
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
                    if "judge_decision" in trial:
                        rejection["judge_decision"] = trial["judge_decision"]
                    if isinstance(trial.get("check_results"), dict):
                        rejection["check_results"] = trial["check_results"]
                    if trial.get("judge_evidence"):
                        rejection["judge_evidence"] = truncate_value(trial["judge_evidence"], 600)
                context.audit_rejections.append(rejection)
                # One replacement of an unexecutable final-source test, never a waiver of
                # executed attempts, failed labels, duplicates or replay divergence.
                from src.gen.grade_gen.contrast import ContrastCaseError
                if (isinstance(exc, ContrastCaseError) and exc.pre_judge_plan_error
                        and audit_count(context) < minimum
                        and audit_cases_used(context) >= context.audit_budget
                        and not any(item.get("replacement_granted")
                                    and item.get("audit_grade_fcn_sha256") == source_hash
                                    for item in context.audit_rejections)):
                    rejection["replacement_granted"] = True
                    context.audit_budget += 1
                continue
            # An admitted case is scored on its Judge labels; an unmet request surfaces as a contract gap
            context.audit_trials.append(trial)
        evaluate_trials(context, grade_fcn)

    async def gen(self, context: GradeGenContext) -> str:
        """Implement, audit, and qualify one trustworthy grade function."""
        context.trustworthy = False
        try:
            return await self._generate(context)
        finally:
            tag = f"run_{str(context.run_id).replace(':', '-')}" if context.run_id else ""
            await cleanup_log_and_session(self, context.id, *((tag,) if tag else ()), close=False)

    async def _generate(self, context: GradeGenContext) -> str:
        """Run the implement / audit / repair loop; `gen` persists the agent log."""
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
        if missing := uncovered_variations(context):
            self.logger.logger.info("ℹ️ Supported variation coverage remains advisory: %s", missing)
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

        implementation_repairs = 0
        minimum = getattr(self.config, 'min_final_audit_cases', 1)
        audit_cases_attached = len(context.audit_trials)
        polarity_topups: set[str] = set()

        def pending_findings() -> list[dict]:
            return [finding for finding in context.validation_findings
                    if finding["kind"] in BLOCKING_KINDS or finding["kind"] == "label_dispute"]

        def contract_gaps() -> list[dict]:
            return [finding for finding in context.validation_findings if finding["kind"] == "contract_gap"]

        def _audit_required() -> bool:
            mode = getattr(self.config, "audit_mode", "always")
            if mode == "off":
                return False
            if mode == "always":
                return True
            if uncovered_checks(context) or implementation_repairs > 0:
                return True
            for entry in (context.evidence or {}).values():
                binding = entry.get("binding") or {}
                if (binding.get("any_of") or binding.get("answer_facts")
                        or binding.get("unbound_fields") or binding.get("supported_variations")):
                    return True
                for branch in [binding.get("assertions", []), *binding.get("any_of", [])]:
                    for assertion in branch:
                        if not isinstance(assertion, dict):
                            continue
                        if (assertion.get("predicates") or assertion.get("op") == "rows_include"
                                or assertion.get("trajectory") is True):
                            return True
            bc = context.blind_collision or {}
            if bc.get("observability_warning") or bc.get("ambiguities"):
                return True
            return False

        while True:
            if (sha256_json(asdict(context.grade_spec)) != frozen_spec
                    or sha256_json(context.evidence) != frozen_evidence):
                raise ValueError("Reviewed bindings changed during implementation; rebind in QueryGen")
            # _implement_grade already proved the module compiles
            grade_fcn = compile_grade_fcn(context.grade_fcn, execution_timeout=10.0)
            try:
                evaluate_trials(context, grade_fcn)
            except Exception as exc:
                raise RuntimeError(f"GradeGen trial evaluation infrastructure failure: {exc}") from exc

            # Earlier cases stay regressions; the accepted source needs its own admitted Audit
            # unless risk-based audit determines Contrast coverage + 1-shot pass is low-risk.
            need_audit = _audit_required()
            missing_final_negative = lambda: minimum >= 2 and audit_polarity_counts(context)[1] == 0
            while (need_audit and not pending_findings() and not contract_gaps()
                   and (audit_count(context) < minimum or missing_final_negative() or uncovered_checks(context))):
                if audit_cases_used(context) >= context.audit_budget:
                    source_hash = implementation_digest(context.grade_fcn)
                    # Grant one bounded polarity top-up when a repaired source only had
                    # `minimum` slots (below MAX_AUDIT_CASES) and every admitted case judged True.
                    if (missing_final_negative() and minimum <= audit_count(context) < MAX_AUDIT_CASES
                            and not uncovered_checks(context) and source_hash not in polarity_topups):
                        polarity_topups.add(source_hash)
                        context.audit_budget += 1
                    else:
                        break
                audit_sub_id = self._agent_sub_id(context, self.audit_agent)
                self.context_manager.reset_session(context.id, audit_sub_id)
                self.context_manager.clear_prompt_contract(context.id, audit_sub_id)
                await self._audit_grade(context, grade_fcn, sub_id=audit_sub_id)

            if gaps := contract_gaps():
                # Checks cannot be added here: an unmet request clause goes back to the QueryGen contract
                context.trustworthy = False
                context.grade_feedback = {
                    "accepted": False,
                    "feedback": [{**gap, "kind": "contract_defect", "owner": "query_gen"} for gap in gaps],
                }
                raise ValueError("Grade qualification needs QueryGen contract review: " + gaps[0]["problem"])

            findings = pending_findings()
            if not findings:
                uncovered = uncovered_checks(context)
                if uncovered:
                    raise ValueError(f"Grade function lacks an executed negative for checks: {uncovered}")
                if need_audit and not audited(context):
                    raise ValueError("Grade function lacks an admitted Audit case for its final implementation")
                if need_audit and audit_count(context) < minimum:
                    raise ValueError(f"Grade function needs {minimum} admitted Audit cases for its final implementation")
                if need_audit and missing_final_negative():
                    raise ValueError("Grade function needs at least one admitted failing Audit case for its final implementation")
                if not need_audit and not audited(context):
                    context.audit_skipped_reason = (
                        "audit_mode_off" if getattr(self.config, "audit_mode", "always") == "off"
                        else "low_risk_full_contrast_coverage"
                    )
                    self.logger.logger.info(
                        "⏭️ AuditAgent skipped (%s); all %d trials passed 1-shot",
                        context.audit_skipped_reason, len(context.grade_reports) - 1,
                    )
                context.grade_feedback = {"accepted": True, "feedback": []}
                context.trustworthy = True
                self.logger.logger.info(
                    "✅ Grade function accepted over %d trials", len(context.grade_reports) - 1,
                )
                return context.grade_fcn

            definite = [finding for finding in findings if finding["kind"] in BLOCKING_KINDS]
            if not definite:
                if (context.label_adjudicator is not None
                        and all(f["kind"] == "label_dispute" for f in findings)
                        and any(f["trial_id"] not in context.adjudicated_trial_ids for f in findings)):
                    self.logger.logger.info(
                        "⚖️ Adjudicating %d non-target subgoal label dispute(s) with high-effort BackwardJudge",
                        len(findings),
                    )
                    outcome = await context.label_adjudicator(findings)
                    context.adjudicated_trial_ids.update(f["trial_id"] for f in findings)
                    if isinstance(outcome, dict) and (outcome.get("updated") or outcome.get("confirmed")):
                        continue
                context.grade_feedback = {
                    "accepted": False,
                    "feedback": [{**finding, "owner": "query_gen"} for finding in findings],
                }
                raise ValueError("Grade qualification needs QueryGen label adjudication for non-target subgoals")
            self.logger.logger.info(
                "⚠️ Visible findings need repair: %s", sorted({finding["kind"] for finding in definite}),
            )
            context.grade_feedback = implementation_feedback(definite)
            if implementation_repairs >= self.config.max_repairs:
                raise ValueError("Grade implementation rejected after repair budget")
            self.logger.logger.info(
                "➡️ Repair implementation (%d/%d)", implementation_repairs + 1, self.config.max_repairs,
            )
            context.grade_fcn = await self._implement_grade(
                context,
                sub_id=self._agent_sub_id(context, self.grade_agent),
                feedback=context.grade_feedback,
                audit_start=audit_cases_attached,
            )
            audit_cases_attached = len(context.audit_trials)
            implementation_repairs += 1
            # Each permitted repair needs a fresh Audit; max_repairs bounds the extra cases.
            context.audit_budget = max(context.audit_budget, audit_cases_used(context) + minimum)
