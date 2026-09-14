from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from agents import Agent

from src.gen import Gen, GenConfig
from src.gen.task_contract import DesignNote
from src.gen.grade_gen.instructions import (
    get_contract_review_agent_instructions,
    get_grade_audit_agent_instructions,
    get_grade_implement_agent_instructions,
)
from src.gen.grade_gen.grade import (
    GradeFCN,
    GradeReport,
    GradeSpec,
    bind_grade_spec,
    compile_grade_fcn,
    grade_spec_from_contract,
    validate_grade_implementation,
)
from src.gen.grade_gen.prompts import (
    CONTRACT_REVIEW_AGENT_USER_PROMPT,
    CONTRACT_REVIEW_TAG,
    GRADE_AUDIT_AGENT_USER_PROMPT,
    GRADE_AUDIT_TAG,
    GRADE_FUNCTION_TAG,
    GRADE_IMPLEMENT_AGENT_USER_PROMPT,
    GRADE_IMPLEMENT_REVISE_PROMPT,
)
from src.gen.grade_gen.state import (
    IMPLEMENTATION_FINDING_KINDS,
    evaluate_audit_challenges,
    evaluate_heldout,
    evaluate_trials,
    implementation_feedback,
    last_payload,
    parse_audit,
    render_attempts,
    render_challenge_base,
    render_json,
    render_mismatch_rationales,
    render_outcomes,
    validate_audit_scope,
    validate_context,
)
from src.utils.decorator import retry
from src.utils.parser import strip_code_fences


@dataclass
class GradeGenConfig(GenConfig):
    """Configuration for the contract-first grade-function pipeline."""

    # Model configuration
    contract_review_model: str = "deepseek"
    grade_implement_model: str = "deepseek"
    grade_audit_model: str = "deepseek"

    # Pipeline configuration
    max_retries: int = 2
    max_repairs: int = 2

    def __post_init__(self) -> None:
        super().__post_init__()
        repair_limits = (self.max_retries, self.max_repairs)
        if any(limit < 0 for limit in repair_limits):
            raise ValueError("GradeGen retry and repair limits must be non-negative")


@dataclass
class GradeGenContext:
    """Context during grade-function generation for one task."""

    config: GradeGenConfig
    id: str
    run_id: str = ""

    query: str = ""
    design_note: Optional[DesignNote] = None
    decision_sketch: Dict[str, Any] = field(default_factory=dict)
    history: str = ""
    phase_scope: str = ""
    initial_state: Dict[str, dict] = field(default_factory=dict)
    evidence_schema: str = ""
    trials: List[dict] = field(default_factory=list)
    calibration_indices: List[int] = field(default_factory=list)
    heldout_indices: List[int] = field(default_factory=list)
    noop_check_results: Dict[str, bool] = field(default_factory=dict)
    input_identity: Dict[str, object] = field(default_factory=dict)

    grade_spec: GradeSpec | None = None
    grade_fcn: str = ""
    grade_reports: Dict[str, GradeReport] = field(default_factory=dict)
    contract_review: Dict[str, Any] = field(default_factory=dict)
    grade_feedback: Dict[str, Any] = field(default_factory=dict)
    validation_findings: List[dict] = field(default_factory=list)
    challenge_reports: Dict[str, dict] = field(default_factory=dict)

    separation: Optional[float] = None
    trustworthy: bool = False


def _metric(value: Optional[float]) -> str:
    """Render an optional metric for log lines."""
    return "N/A" if value is None else f"{value:.2f}"


class GradeGen(Gen):
    """Generate and audit one task-specific grade function."""

    def __init__(self, config: GradeGenConfig):
        super().__init__(config)

    def load_models(self) -> None:
        """Load models and settings through litellm interface."""
        self.contract_review_model = self._load_model(
            self.config.contract_review_model, replay_reasoning=False,
        )
        self.grade_implement_model = self._load_model(self.config.grade_implement_model, replay_reasoning=False)
        self.grade_audit_model = self._load_model(self.config.grade_audit_model, replay_reasoning=False)

    def load_agents(self) -> None:
        """Load and initialize agents using OpenAI Agent SDK."""
        self.contract_review_agent = Agent(
            name="ContractReviewAgent",
            model=self.contract_review_model,
            model_settings=self.non_think_model_settings,
            instructions=get_contract_review_agent_instructions,
        )
        self.grade_implement_agent = Agent(
            name="GradeImplementAgent",
            model=self.grade_implement_model,
            model_settings=self.model_settings,
            instructions=get_grade_implement_agent_instructions,
        )
        self.grade_audit_agent = Agent(
            name="GradeAuditAgent",
            model=self.grade_audit_model,
            model_settings=self.non_think_model_settings,
            instructions=get_grade_audit_agent_instructions,
        )

    def _agent_sub_id(self, context: GradeGenContext, agent: Agent) -> str:
        """Session key per agent and task run."""
        return f"{agent.name}:{context.run_id}" if context.run_id else agent.name

    @retry("contract_review_agent")
    async def review_contract(
        self,
        context: GradeGenContext,
        *,
        sub_id: Optional[str] = None,
    ) -> dict:
        """Independently review the authoritative contract before execution evidence exists."""
        if context.design_note is None:
            raise ValueError("Contract review requires a design note.")
        output_json = await self._run_stage(
            self.contract_review_agent,
            id=context.id,
            sub_id=sub_id or self._agent_sub_id(context, self.contract_review_agent),
            context=context,
            tags=(CONTRACT_REVIEW_TAG,),
            build_prompt=lambda: CONTRACT_REVIEW_AGENT_USER_PROMPT,
        )
        review = parse_audit(output_json[CONTRACT_REVIEW_TAG], CONTRACT_REVIEW_TAG)
        validate_audit_scope(context, review, tag=CONTRACT_REVIEW_TAG)
        context.contract_review = review
        return review

    @retry("grade_implement_agent")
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
                return GRADE_IMPLEMENT_AGENT_USER_PROMPT.format(
                    attempts=render_attempts(context),
                )
            return GRADE_IMPLEMENT_REVISE_PROMPT.format(
                feedback=render_json(feedback.get("feedback", [])),
            )

        output_json = await self._run_stage(
            self.grade_implement_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(GRADE_FUNCTION_TAG,), build_prompt=build_prompt,
        )
        raw = str(last_payload(output_json[GRADE_FUNCTION_TAG])).strip()
        if raw.startswith("<![CDATA[") and raw.endswith("]]>"):
            raw = raw[len("<![CDATA["):-len("]]>")].strip()
        implementation = strip_code_fences(raw)
        try:
            return bind_grade_spec(context.grade_spec, implementation)
        except SyntaxError as exc:
            raise AssertionError(
                f"Your <{GRADE_FUNCTION_TAG}> module must be valid Python: {exc}."
            ) from exc

    @retry("grade_audit_agent")
    async def _audit_grade(
        self,
        context: GradeGenContext,
        grade_fcn: GradeFCN,
        *,
        sub_id: str,
    ) -> dict:
        """Audit the implementation in one accept-or-reject verdict."""
        def build_prompt() -> str:
            return GRADE_AUDIT_AGENT_USER_PROMPT.format(
                implementation=context.grade_fcn,
                outcomes=render_outcomes(context, grade_fcn),
                findings=render_json(context.validation_findings),
                disputes=render_mismatch_rationales(context),
                challenge_base=render_challenge_base(context),
            )

        output_json = await self._run_stage(
            self.grade_audit_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(GRADE_AUDIT_TAG,), build_prompt=build_prompt,
        )
        check_ids = [check.id for check in context.design_note.checks]
        predicate_ids_by_check = {
            check.id: [predicate.id for predicate in check.predicates]
            for check in context.design_note.checks
        }
        review = parse_audit(
            output_json[GRADE_AUDIT_TAG],
            GRADE_AUDIT_TAG,
            check_ids=check_ids,
            predicate_ids_by_check=predicate_ids_by_check,
        )
        validate_audit_scope(context, review)
        return review

    async def gen(self, context: GradeGenContext, **overrides) -> str:
        """Compile and qualify a grader against the frozen outcome contract."""
        self._replace_config(**overrides)
        context.config = self.config
        context.trustworthy = False
        try:
            return await self._generate(context)
        finally:
            tag = f"run_{str(context.run_id).replace(':', '-')}" if context.run_id else ""
            await self.dump_log(context.id, *((tag,) if tag else ()))

    async def _generate(self, context: GradeGenContext) -> str:
        """Review the contract, then implement, test, and audit; `gen` persists logs."""
        validate_context(context)

        if not context.contract_review.get("accepted"):
            review = await self.review_contract(context)
            if not review["accepted"]:
                raise ValueError("ContractReviewAgent rejected the outcome contract")

        context.grade_spec = grade_spec_from_contract(context.design_note)
        self.logger.logger.info(
            "✅ Outcome contract accepted | %d constraints | %d subgoals",
            len(context.grade_spec.constraints), len(context.grade_spec.subgoals),
        )
        context.grade_fcn = await self._implement_grade(
            context, sub_id=self._agent_sub_id(context, self.grade_implement_agent),
        )
        implementation_repairs = 0
        while True:
            # Compile, freeze-check, and score the calibration trials
            grade_fcn = None
            context.validation_findings = []
            try:
                grade_fcn = compile_grade_fcn(
                    context.grade_fcn, execution_timeout=10.0,
                )
            except Exception as exc:
                context.validation_findings = [
                    {"kind": "compile_error", "problem": f"{type(exc).__name__}: {exc}"}
                ]
            if grade_fcn is not None:
                try:
                    validate_grade_implementation(context.grade_spec, grade_fcn)
                except Exception as exc:
                    context.validation_findings = [
                        {"kind": "contract_error", "problem": f"{type(exc).__name__}: {exc}"}
                    ]
            if grade_fcn is not None and not context.validation_findings:
                try:
                    evaluate_trials(context, grade_fcn)
                except Exception as exc:
                    raise RuntimeError(
                        f"GradeGen trial evaluation infrastructure failure: {exc}"
                    ) from exc

            implementation_blocking = [
                finding for finding in context.validation_findings
                if finding["kind"] in IMPLEMENTATION_FINDING_KINDS
            ]
            if implementation_blocking:
                self.logger.logger.info(
                    "⚠️ Implementation findings block the audit: %s",
                    sorted({finding["kind"] for finding in implementation_blocking}),
                )
                context.grade_feedback = implementation_feedback(implementation_blocking)
            else:
                context.grade_feedback = await self._audit_grade(
                    context, grade_fcn, sub_id=self._agent_sub_id(context, self.grade_audit_agent),
                )

            if context.grade_feedback["accepted"]:
                challenge_findings = evaluate_audit_challenges(
                    context,
                    grade_fcn,
                    context.grade_feedback,
                )
                if challenge_findings:
                    context.validation_findings.extend(challenge_findings)
                    if any(
                        finding["kind"] == "challenge_not_isolated"
                        for finding in challenge_findings
                    ):
                        # Fail qualification without rewriting code to accommodate
                        # an unproven challenge. No additional retry policy here.
                        raise ValueError(
                            "Executable challenge isolation is unverified; "
                            "correct the audit challenge before repairing the grader"
                        )
                    context.grade_feedback = implementation_feedback(challenge_findings)
                    if implementation_repairs >= self.config.max_repairs:
                        raise ValueError(
                            "Grade implementation failed executable predicate challenges"
                        )
                    self.logger.logger.info(
                        "➡️ Repair implementation after executable challenges (%d/%d)",
                        implementation_repairs + 1,
                        self.config.max_repairs,
                    )
                    context.grade_fcn = await self._implement_grade(
                        context,
                        sub_id=self._agent_sub_id(context, self.grade_implement_agent),
                        feedback=context.grade_feedback,
                    )
                    implementation_repairs += 1
                    continue
                # Agreement is a trust gate, not something static approval can waive.
                disputed = {
                    finding["trial_id"] for finding in context.validation_findings
                    if finding["kind"] in {"calibration_mismatch", "check_mismatch"}
                }
                if disputed:
                    raise ValueError(
                        f"Unresolved calibration disagreement on {sorted(disputed)}"
                    )
                # Heldout trials are scored once, after acceptance, to stay unbiased
                heldout_findings = evaluate_heldout(context, grade_fcn)
                if heldout_findings:
                    self.logger.logger.info(
                        "❌ Heldout validation failed: %s",
                        sorted({finding["trial_id"] for finding in heldout_findings}),
                    )
                    raise ValueError("Grade function failed heldout validation")
                context.trustworthy = True
                self.logger.logger.info(
                    "✅ Grade function accepted | separation %s",
                    _metric(context.separation),
                )
                return context.grade_fcn

            if implementation_repairs >= self.config.max_repairs:
                raise ValueError(
                    "Grade implementation rejected after repair budget"
                )
            self.logger.logger.info(
                "➡️ Repair implementation (%d/%d)",
                implementation_repairs + 1, self.config.max_repairs,
            )
            context.grade_fcn = await self._implement_grade(
                context,
                sub_id=self._agent_sub_id(context, self.grade_implement_agent),
                feedback=context.grade_feedback,
            )
            implementation_repairs += 1
