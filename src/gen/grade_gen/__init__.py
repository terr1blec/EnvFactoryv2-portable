from __future__ import annotations

import json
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
    audit_cases_used,
    audited,
    collateral_allowlist,
    development_trials,
    evaluate_trials,
    implementation_feedback,
    parse_audit,
    parse_audit_contract_finding,
    parse_json_object,
    render_attempts,
    render_json,
    render_mismatch_rationales,
    render_outcomes,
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

    # Model configuration
    grade_model: str = "deepseek"
    audit_model: str = "deepseek"
    contrast_model: str = "deepseek"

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
    collateral_seed: Dict[str, Dict[str, Dict[str, List[str]]]] = field(default_factory=dict) # fields the envs change on open
    # QueryGen supplies the existing disposable public execution / replay / Judge path.
    audit_case_runner: Optional[Callable[[dict, str], Awaitable[dict]]] = None

    grade_spec: GradeSpec | None = None
    grade_fcn: str = ""
    grade_reports: Dict[str, GradeReport] = field(default_factory=dict)
    review: Dict[str, object] = field(default_factory=dict)
    grade_feedback: Dict[str, object] = field(default_factory=dict)
    validation_findings: List[dict] = field(default_factory=list)

    trustworthy: bool = False


def _bound(context: GradeGenContext) -> bool:
    return bound_evidence(getattr(context, "evidence", None) or {})


def bind_with_allowlist(context: GradeGenContext, implementation: str) -> str:
    """Bind the frozen spec, with the current collateral allowlist for bound tasks."""
    if not _bound(context):
        return bind_grade_spec(context.grade_spec, implementation)
    return bind_grade_spec(context.grade_spec, implementation, allowed=collateral_allowlist(context))


def refresh_allowlist(context: GradeGenContext) -> None:
    """Rebind a bound grader so its allowlist covers every case judged so far; unbound ones are unchanged."""
    if _bound(context):
        context.grade_fcn = bind_with_allowlist(context, implementation_source(context.grade_fcn))


class GradeGen(Gen):
    """Generate and audit one task-specific grade function."""

    def __init__(self, config: GradeGenConfig):
        super().__init__(config)

    def load_models(self) -> None:
        """Load models and settings through litellm interface."""
        self.grade_model = self._load_model(self.config.grade_model, replay_reasoning=False)
        self.audit_model = self._load_model(self.config.audit_model, replay_reasoning=False)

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
            prompt = GRADE_AGENT_USER_PROMPT.format(attempts=render_attempts(context))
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
            reason = diagnostic["unsupported_contract"]
            assert set(diagnostic) == {"unsupported_contract"} and isinstance(reason, str) and reason.strip(), (
                "An unsupported contract needs exactly one nonempty unsupported_contract explanation."
            )
            raise ValueError(f"Unsupported grade contract: {reason.strip()}")
        try:
            code = bind_with_allowlist(context, implementation)
            grade_fcn = compile_grade_fcn(code, execution_timeout=10.0)
            validate_grade_implementation(context.grade_spec, grade_fcn)
        except Exception as exc:
            problem = f"Your <{GRADE_FUNCTION_TAG}> module is not a valid grader: {type(exc).__name__}: {exc}."
            retain_failed_module(implementation, problem)
            raise AssertionError(problem) from exc
        # A crash on visible evidence is an output defect: fix it in this session, not with a repair
        attempts = [{"id": "noop", "final_state": context.initial_state}, *development_trials(context)]
        crashes = {
            trial["id"]: error for trial in attempts
            if (error := grade_fcn.evaluate(
                trial.get("trajectory", []), context.initial_state, trial.get("final_state", {})).error)
        }
        if crashes:
            problem = f"Your module raises on visible attempts; fix these runtime errors: {render_json(crashes)}"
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

        def build_prompt() -> str:
            uncovered = {check.id: check.mistake for check in context.spec.checks if check.id in uncovered_ids}
            return AUDIT_AGENT_USER_PROMPT.format(
                implementation=implementation_source(context.grade_fcn),
                outcomes=render_outcomes(context, grade_fcn),
                rejections=render_json(context.audit_rejections),
                uncovered=render_json(uncovered) if uncovered else "None",
                attempts=render_attempts(context),
                remaining=remaining,
                required="" if audited(context) else " No case has tested this implementation yet: propose at least one.",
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
        challenges = parse_audit(payload, check_ids=check_ids, remaining=remaining)
        if finding:
            # Audit diagnoses a contract defect; it cannot change QueryGen's frozen semantics.
            context.trustworthy = False
            context.validation_findings.append({"kind": "contract_defect", **finding})
            context.grade_feedback = {
                "accepted": False,
                "feedback": [{"kind": "contract_defect", "owner": "query_gen", **finding}],
            }
            raise ValueError("Grade qualification needs QueryGen contract review: " + finding["problem"])
        # An empty answer would re-ask Audit forever while a check still lacks a negative
        assert challenges or (audited(context) and not uncovered_ids), (
            f"Checks {uncovered_ids} still lack a failing case: propose a \"fail\" case for each."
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
                if provider_failure_kind(exc):
                    raise
                # Spend the budget; an invalid case is not evidence
                context.audit_rejections.append({
                    "kind": "audit_case_invalid", "trial_id": case_id,
                    "check_id": challenge["check_id"], "problem": str(exc),
                    "audit_grade_fcn_sha256": source_hash,
                })
                continue
            # An admitted case is scored on its Judge labels; an unmet request surfaces as a contract gap
            context.audit_trials.append(trial)
        if _bound(context):
            # The new cases may widen the allowlist; score them with the rebound grader
            refresh_allowlist(context)
            grade_fcn = compile_grade_fcn(context.grade_fcn, execution_timeout=10.0)
        evaluate_trials(context, grade_fcn)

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
        validate_context(context)
        # A check without a near-miss costs one Audit case, in place of Contrast's old rollout fallback
        context.audit_budget = MAX_AUDIT_CASES + len(uncovered_checks(context))

        context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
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
        audit_cases_attached = len(context.audit_trials)

        def pending_findings() -> list[dict]:
            return [finding for finding in context.validation_findings
                    if finding["kind"] in BLOCKING_KINDS or finding["kind"] == "label_dispute"]

        def contract_gaps() -> list[dict]:
            return [finding for finding in context.validation_findings if finding["kind"] == "contract_gap"]

        previous_blocking = None
        previous_results: dict = {}
        previous_errors: dict = {}
        while True:
            if (sha256_json(asdict(context.grade_spec)) != frozen_spec
                    or sha256_json(context.evidence) != frozen_evidence):
                raise ValueError("Reviewed bindings changed during implementation; rebind in QueryGen")
            # _implement_grade already proved the module compiles; the allowlist follows the judged cases
            refresh_allowlist(context)
            grade_fcn = compile_grade_fcn(context.grade_fcn, execution_timeout=10.0)
            try:
                evaluate_trials(context, grade_fcn)
            except Exception as exc:
                raise RuntimeError(f"GradeGen trial evaluation infrastructure failure: {exc}") from exc

            # Earlier cases stay regressions; the accepted source needs its own admitted Audit.
            # A known contract gap already ends qualification; do not spend Audit cases first
            while (not pending_findings() and not contract_gaps() and audit_cases_used(context) < context.audit_budget
                   and (not audited(context) or uncovered_checks(context))):
                audit_sub_id = self._agent_sub_id(context, self.audit_agent)
                self.context_manager.reset_session(context.id, audit_sub_id)
                self.context_manager.clear_prompt_contract(context.id, audit_sub_id)
                await self._audit_grade(context, grade_fcn, sub_id=audit_sub_id)
                if _bound(context):
                    grade_fcn = compile_grade_fcn(context.grade_fcn, execution_timeout=10.0)

            if gaps := contract_gaps():
                # Checks cannot be added here: an unmet request clause goes back to the QueryGen contract
                context.trustworthy = False
                context.grade_feedback = {
                    "accepted": False,
                    "feedback": [{**gap, "kind": "contract_defect", "owner": "query_gen"} for gap in gaps],
                }
                raise ValueError("Grade qualification needs QueryGen contract review: " + gaps[0]["problem"])

            for finding in context.validation_findings:
                key = (finding.get("trial_id"), finding.get("check_id"))
                if ("expected" in finding
                        and key in previous_results
                        and previous_results[key] == finding.get("expected")
                        and previous_results[key] != finding.get("actual")):
                    finding["regression"] = True
                if (finding["kind"] == "evaluation_error"
                        and finding.get("trial_id") in previous_errors
                        and not previous_errors[finding["trial_id"]]):
                    finding["regression"] = True

            findings = pending_findings()
            if not findings:
                uncovered = uncovered_checks(context)
                if uncovered:
                    raise ValueError(f"Grade function lacks an executed negative for checks: {uncovered}")
                if not audited(context):
                    raise ValueError("Grade function lacks an admitted Audit case for its final implementation")
                context.grade_feedback = {"accepted": True, "feedback": []}
                context.trustworthy = True
                self.logger.logger.info(
                    "✅ Grade function accepted over %d trials", len(context.grade_reports) - 1,
                )
                return context.grade_fcn

            definite = [finding for finding in findings if finding["kind"] in BLOCKING_KINDS]
            if not definite:
                context.grade_feedback = {
                    "accepted": False,
                    "feedback": [{**finding, "owner": "query_gen"} for finding in findings],
                }
                raise ValueError("Grade qualification needs QueryGen label adjudication for non-target subgoals")
            repairs = definite
            self.logger.logger.info(
                "⚠️ Visible findings need repair: %s", sorted({finding["kind"] for finding in repairs}),
            )
            context.grade_feedback = implementation_feedback(repairs)
            if implementation_repairs >= self.config.max_repairs:
                raise ValueError("Grade implementation rejected after repair budget")
            # A repair that leaves exactly the same definite disagreements is not converging
            signature = sorted(json.dumps([finding["kind"], finding.get("trial_id"), finding.get("check_id"),
                                           finding.get("expected")], default=str)
                               for finding in definite)
            if signature and signature == previous_blocking:
                raise ValueError("Grade implementation rejected: a repair left the same findings")
            previous_blocking = signature
            self.logger.logger.info(
                "➡️ Repair implementation (%d/%d)", implementation_repairs + 1, self.config.max_repairs,
            )
            # Include newly executed Audit cases in the baseline before changing the code.
            previous_results = {
                (trial_id, item["id"]): item["passed"]
                for trial_id, report in context.grade_reports.items()
                for item in [*report.constraints, *report.subgoals]
            }
            previous_errors = {trial_id: report.error for trial_id, report in context.grade_reports.items()}
            context.grade_fcn = await self._implement_grade(
                context,
                sub_id=self._agent_sub_id(context, self.grade_agent),
                feedback=context.grade_feedback,
                audit_start=audit_cases_attached,
            )
            audit_cases_attached = len(context.audit_trials)
            implementation_repairs += 1
            # Each permitted repair needs a fresh Audit; max_repairs bounds the extra cases.
            context.audit_budget = max(context.audit_budget, audit_cases_used(context) + 1)
