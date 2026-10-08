from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable, Dict, List, Optional

from agents import Agent

from src.gen import Gen, GenConfig
from src.gen.task_contract import TaskSpec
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
    implementation_source,
    validate_grade_implementation,
)
from src.gen.grade_gen.prompts import (
    AUDIT_AGENT_USER_PROMPT,
    AUDIT_TAG,
    GRADE_FUNCTION_TAG,
    GRADE_AGENT_USER_PROMPT,
    GRADE_REVISE_PROMPT,
    HELDOUT_ALTERNATIVE_INSTRUCTION,
)
from src.gen.grade_gen.state import (
    BLOCKING_KINDS,
    MAX_AUDIT_CASES,
    audit_cases_used,
    development_trials,
    evaluate_heldout,
    evaluate_trials,
    implementation_feedback,
    parse_audit,
    render_attempts,
    render_json,
    render_mismatch_rationales,
    render_outcomes,
    trial_key,
    uncovered_checks,
    unwrap_payload,
    validate_context,
    validate_contrast_labels,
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

    config: GradeGenConfig
    id: str
    run_id: str = ""

    query: str = ""
    spec: Optional[TaskSpec] = None
    evidence: Dict[str, dict] = field(default_factory=dict)
    tool_calls: List[dict] = field(default_factory=list)
    history: str = ""
    phase_scope: str = ""
    initial_state: Dict[str, dict] = field(default_factory=dict)
    evidence_schema: str = ""
    trials: List[dict] = field(default_factory=list)
    calibration_indices: List[int] = field(default_factory=list)
    heldout_indices: List[int] = field(default_factory=list)
    noop_check_results: Dict[str, bool] = field(default_factory=dict)
    noop_evidence: str = ""
    input_identity: Dict[str, object] = field(default_factory=dict)
    audit_trials: List[dict] = field(default_factory=list)
    audit_budget: int = MAX_AUDIT_CASES # grows by the checks Contrast left without a near-miss
    audit_rejections: List[dict] = field(default_factory=list) # executed cases without usable labels
    # QueryGen supplies the existing disposable public execution / replay / Judge path.
    audit_case_runner: Optional[Callable[[dict, str], Awaitable[dict]]] = None

    grade_spec: GradeSpec | None = None
    grade_fcn: str = ""
    grade_reports: Dict[str, GradeReport] = field(default_factory=dict)
    review: Dict[str, object] = field(default_factory=dict)
    grade_feedback: Dict[str, object] = field(default_factory=dict)
    validation_findings: List[dict] = field(default_factory=list)

    trustworthy: bool = False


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
    ) -> str:
        """Implement the accepted outcome contract, or revise confirmed code defects."""
        def build_prompt() -> str:
            if feedback is None:
                return GRADE_AGENT_USER_PROMPT.format(
                    attempts=render_attempts(context),
                )
            return GRADE_REVISE_PROMPT.format(
                feedback=render_json(feedback.get("feedback", [])),
                disputes=render_mismatch_rationales(context),
            )

        output_json = await self._run_stage(
            self.grade_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(GRADE_FUNCTION_TAG,), build_prompt=build_prompt,
        )
        implementation = unwrap_payload(output_json[GRADE_FUNCTION_TAG])
        try:
            code = bind_grade_spec(context.grade_spec, implementation)
            grade_fcn = compile_grade_fcn(code, execution_timeout=10.0)
            validate_grade_implementation(context.grade_spec, grade_fcn)
        except Exception as exc:
            raise AssertionError(
                f"Your <{GRADE_FUNCTION_TAG}> module is not a valid grader: {type(exc).__name__}: {exc}."
            ) from exc
        # A crash on visible evidence is an output defect: fix it in this session, not with a repair
        attempts = [{"id": "noop", "final_state": context.initial_state}, *development_trials(context)]
        crashes = {
            trial["id"]: error for trial in attempts
            if (error := grade_fcn.evaluate(
                trial.get("trajectory", []), context.initial_state, trial.get("final_state", {})).error)
        }
        assert not crashes, f"Your module raises on visible attempts; fix these runtime errors: {render_json(crashes)}"
        return code

    @retry("audit_agent", fresh_session=True)
    async def _audit_grade(
        self,
        context: GradeGenContext,
        grade_fcn: GradeFCN,
        *,
        sub_id: str,
    ) -> None:
        """Have Audit propose executable counterexamples; the host executes and scores them."""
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
            )

        check_ids = [check.id for check in context.spec.checks]
        output_json = await self._run_stage(
            self.audit_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(AUDIT_TAG,), build_prompt=build_prompt, bare_json_tag=AUDIT_TAG,
        )
        challenges = parse_audit(
            output_json[AUDIT_TAG], check_ids=check_ids, remaining=remaining,
        )
        # An empty answer would re-ask Audit forever while a check still lacks a negative
        assert challenges or (context.audit_trials and not uncovered_ids), (
            f"Checks {uncovered_ids} still lack a failing case: propose a \"fail\" case for each."
            if uncovered_ids else "No audit case has been admitted yet: propose at least one executable case."
        )
        for challenge in challenges:
            case_id = f"audit_{audit_cases_used(context) + 1}"
            try:
                trial = await context.audit_case_runner(challenge, case_id)
                trial.update(id=case_id, audit_instruction=challenge["instruction"], audit_expect=challenge["expect"])
                validate_contrast_labels(trial, set(check_ids))
                validate_contrast_unique(trial, [
                    *(context.trials[index] for index in context.calibration_indices),
                    *context.audit_trials,
                ])
            except ValueError as exc:
                if provider_failure_kind(exc):
                    raise
                # Spend the budget; an invalid case is not evidence
                context.audit_rejections.append({
                    "kind": "audit_case_invalid", "trial_id": case_id,
                    "check_id": challenge["check_id"], "problem": str(exc),
                })
                continue
            # An admitted case is scored on its Judge labels, whatever the challenge expected
            context.audit_trials.append(trial)
        evaluate_trials(context, grade_fcn)

    async def _refresh_heldout(self, context: GradeGenContext, failed: set) -> None:
        """Reveal failed heldout cases as development evidence and replace each with a fresh one."""
        check_ids = {check.id for check in context.spec.checks}
        for index in list(context.heldout_indices):
            trial = context.trials[index]
            key = trial_key(trial, index)
            if key not in failed:
                continue
            context.heldout_indices.remove(index)
            context.calibration_indices.append(index)
            trial["split"] = "development"
            if not trial.get("judge_decision"):
                continue # Only the heldout alternative is replaced; a negative stays development evidence
            case_id = f"{key}_fresh"
            for attempt in range(2):
                # A fresh case that fails to build is a construction failure: retry it once
                try:
                    case = await context.audit_case_runner(
                        {"check_id": sorted(check_ids)[0], "expect": "pass",
                         "instruction": HELDOUT_ALTERNATIVE_INSTRUCTION, "independent": True}, case_id)
                    validate_contrast_labels(case, check_ids)
                    validate_contrast_unique(case, development_trials(context))
                    if case.get("judge_decision") is not True:
                        raise ValueError(f"Fresh heldout case {case_id} did not keep its polarity.")
                    break
                except ValueError as exc:
                    if provider_failure_kind(exc) or attempt:
                        raise
                    self.logger.logger.info("⚠️ Fresh heldout case failed to build, retrying: %s", exc)
            case.update(id=case_id, split="heldout", target_check_ids=sorted(check_ids))
            context.trials.append(case)
            context.heldout_indices.append(len(context.trials) - 1)

    async def gen(self, context: GradeGenContext, **overrides) -> str:
        """Implement, audit, and qualify one trustworthy grade function."""
        self._replace_config(**overrides)
        context.config = self.config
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
        self.logger.logger.info(
            "✅ Outcome contract accepted | %d constraints | %d subgoals",
            len(context.grade_spec.constraints), len(context.grade_spec.subgoals),
        )
        context.grade_fcn = await self._implement_grade(
            context, sub_id=self._agent_sub_id(context, self.grade_agent),
        )

        def blocking() -> list[dict]:
            return [finding for finding in context.validation_findings if finding["kind"] in BLOCKING_KINDS]

        implementation_repairs = 0
        heldout_retested = False
        previous_results: dict = {}
        previous_errors: dict = {}
        while True:
            # _implement_grade already proved the module compiles and runs on visible evidence
            grade_fcn = compile_grade_fcn(context.grade_fcn, execution_timeout=10.0)
            try:
                evaluate_trials(context, grade_fcn)
            except Exception as exc:
                raise RuntimeError(f"GradeGen trial evaluation infrastructure failure: {exc}") from exc

            # Audit tests code that agrees with all visible evidence, again until a case is admitted
            # and every check has an executed negative
            audited = False
            while (not blocking() and audit_cases_used(context) < context.audit_budget
                   and not (audited and context.audit_trials and not uncovered_checks(context))):
                audit_sub_id = self._agent_sub_id(context, self.audit_agent)
                self.context_manager.reset_session(context.id, audit_sub_id)
                self.context_manager.clear_prompt_contract(context.id, audit_sub_id)
                await self._audit_grade(context, grade_fcn, sub_id=audit_sub_id)
                audited = True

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

            if not blocking():
                uncovered = uncovered_checks(context)
                if uncovered:
                    raise ValueError(f"Grade function lacks an executed negative for checks: {uncovered}")
                context.grade_feedback = {"accepted": True, "feedback": []}
                # Heldout trials are scored once, after visible agreement, to stay unbiased
                heldout_findings = evaluate_heldout(context, grade_fcn)
                if heldout_findings:
                    context.validation_findings.extend(heldout_findings)
                    failed = {finding["trial_id"] for finding in heldout_findings}
                    self.logger.logger.info("❌ Heldout validation failed: %s", sorted(failed))
                    if heldout_retested or context.audit_case_runner is None:
                        raise ValueError("Grade function failed heldout validation")
                    # One second chance: the failed cases become visible evidence, fresh unseen ones re-test
                    heldout_retested = True
                    await self._refresh_heldout(context, failed)
                    continue
                context.trustworthy = True
                self.logger.logger.info(
                    "✅ Grade function accepted over %d trials", len(context.grade_reports) - 1,
                )
                return context.grade_fcn

            self.logger.logger.info(
                "⚠️ Visible findings need repair: %s", sorted({finding["kind"] for finding in blocking()}),
            )
            context.grade_feedback = implementation_feedback(blocking())
            budget = self.config.max_repairs + heldout_retested
            if implementation_repairs >= budget:
                raise ValueError("Grade implementation rejected after repair budget")
            self.logger.logger.info("➡️ Repair implementation (%d/%d)", implementation_repairs + 1, budget)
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
            )
            implementation_repairs += 1
