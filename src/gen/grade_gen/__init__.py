from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from agents import Agent

from src.gen import Gen, GenConfig
from src.gen.grade_gen.instructions import (
    get_grade_audit_agent_instructions,
    get_grade_implement_agent_instructions,
    get_spec_audit_agent_instructions,
    get_spec_design_agent_instructions,
)
from src.gen.grade_gen.grade import (
    GradeFCN,
    GradeReport,
    GradeSpec,
    bind_grade_spec,
    compile_grade_fcn,
    validate_grade_implementation,
    validate_grade_spec,
)
from src.gen.grade_gen.prompts import (
    GRADE_AUDIT_AGENT_USER_PROMPT,
    GRADE_AUDIT_TAG,
    GRADE_FUNCTION_TAG,
    GRADE_IMPLEMENT_AGENT_USER_PROMPT,
    GRADE_IMPLEMENT_REVISE_PROMPT,
    SPEC_AUDIT_AGENT_USER_PROMPT,
    SPEC_AUDIT_TAG,
    SPEC_DESIGN_AGENT_USER_PROMPT,
    SPEC_DESIGN_REVISE_PROMPT,
    SPEC_DESIGN_TAG,
)
from src.gen.grade_gen.state import (
    IMPLEMENTATION_FINDING_KINDS,
    evaluate_heldout,
    evaluate_trials,
    implementation_feedback,
    last_payload,
    parse_audit,
    parse_grade_spec,
    render_attempts,
    render_json,
    render_mismatch_rationales,
    render_outcomes,
    trial_key,
    validate_audit_scope,
    validate_context,
)
from src.utils.decorator import retry
from src.utils.parser import strip_code_fences


@dataclass
class GradeGenConfig(GenConfig):
    """Configuration for the spec-first grade-function pipeline."""

    # Model configuration
    spec_design_model: str = "deepseek"
    spec_audit_model: str = "deepseek"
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
    grounded_facts: str = "" # State facts a mutation's trap turns on, rendered as the Judge saw them
    initial_state: Dict[str, dict] = field(default_factory=dict)
    evidence_schema: str = ""
    trials: List[dict] = field(default_factory=list)
    calibration_indices: List[int] = field(default_factory=list)
    heldout_indices: List[int] = field(default_factory=list)

    grade_spec: GradeSpec | None = None
    grade_fcn: str = ""
    spec_revision: int = 0
    grade_reports: Dict[str, GradeReport] = field(default_factory=dict)
    spec_feedback: Dict[str, Any] = field(default_factory=dict)
    grade_feedback: Dict[str, Any] = field(default_factory=dict)
    validation_findings: List[dict] = field(default_factory=list)

    consistency: Optional[float] = None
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
        self.spec_design_model = self._load_model(self.config.spec_design_model, replay_reasoning=False)
        self.spec_audit_model = self._load_model(self.config.spec_audit_model, replay_reasoning=False)
        self.grade_implement_model = self._load_model(self.config.grade_implement_model, replay_reasoning=False)
        self.grade_audit_model = self._load_model(self.config.grade_audit_model, replay_reasoning=False)

    def load_agents(self) -> None:
        """Load and initialize agents using OpenAI Agent SDK."""
        self.spec_design_agent = Agent(
            name="SpecDesignAgent",
            model=self.spec_design_model,
            model_settings=self.model_settings,
            instructions=get_spec_design_agent_instructions,
        )
        self.spec_audit_agent = Agent(
            name="SpecAuditAgent",
            model=self.spec_audit_model,
            model_settings=self.non_think_model_settings,
            instructions=get_spec_audit_agent_instructions,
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
        """Session key per agent and task run, revision-scoped for the code stages."""
        base = f"{agent.name}:{context.run_id}" if context.run_id else agent.name
        if agent is self.grade_implement_agent or agent is self.grade_audit_agent:
            return f"{base}:spec{context.spec_revision}"
        return base

    @retry("spec_design_agent")
    async def _design_spec(
        self,
        context: GradeGenContext,
        *,
        sub_id: str,
        feedback: Optional[dict] = None,
    ) -> GradeSpec:
        """Design the GradeSpec, or revise it against structured audit feedback."""
        def build_prompt() -> str:
            if feedback is None:
                return SPEC_DESIGN_AGENT_USER_PROMPT
            return SPEC_DESIGN_REVISE_PROMPT.format(
                feedback=render_json(feedback.get("feedback", [])),
            )

        output_json = await self._run_stage(
            self.spec_design_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(SPEC_DESIGN_TAG,), build_prompt=build_prompt,
        )
        return parse_grade_spec(output_json[SPEC_DESIGN_TAG])

    @retry("spec_audit_agent")
    async def _audit_spec(
        self,
        context: GradeGenContext,
        *,
        sub_id: str,
    ) -> dict:
        """Independently audit the proposed GradeSpec before code generation."""
        def build_prompt() -> str:
            return SPEC_AUDIT_AGENT_USER_PROMPT.format(
                grade_spec=render_json(asdict(context.grade_spec)),
            )

        output_json = await self._run_stage(
            self.spec_audit_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(SPEC_AUDIT_TAG,), build_prompt=build_prompt,
        )
        return parse_audit(output_json[SPEC_AUDIT_TAG], SPEC_AUDIT_TAG)

    @retry("grade_implement_agent")
    async def _implement_grade(
        self,
        context: GradeGenContext,
        *,
        sub_id: str,
        feedback: Optional[dict] = None,
    ) -> str:
        """Implement the GradeSpec, or revise it against confirmed defects."""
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
            )

        output_json = await self._run_stage(
            self.grade_audit_agent, id=context.id, sub_id=sub_id, context=context,
            tags=(GRADE_AUDIT_TAG,), build_prompt=build_prompt,
        )
        review = parse_audit(output_json[GRADE_AUDIT_TAG], GRADE_AUDIT_TAG)
        validate_audit_scope(context, review)
        return review

    @staticmethod
    def _calibration_still_separates(context: GradeGenContext, disputed: set) -> bool:
        """Whether both Judge outcomes survive among the calibration trials the audit did not dispute."""
        outcomes = {
            bool(context.trials[index].get("judge_decision"))
            for index in context.calibration_indices
            if trial_key(context.trials[index], index) not in disputed
        }
        return outcomes == {True, False}

    async def gen(self, context: GradeGenContext, **overrides) -> str:
        """Design, audit, implement, and validate one trustworthy grade function."""
        self._replace_config(**overrides)
        context.config = self.config
        context.trustworthy = False
        try:
            return await self._generate(context)
        finally:
            tag = f"run_{str(context.run_id).replace(':', '-')}" if context.run_id else ""
            await self.dump_log(context.id, *((tag,) if tag else ()))

    async def _generate(self, context: GradeGenContext) -> str:
        """Run the design / audit / implement loop; `gen` persists the agent log."""
        validate_context(context)

        # The GradeSpec is settled by static review alone; calibration never reopens it
        context.grade_spec = await self._design_spec(
            context, sub_id=self._agent_sub_id(context, self.spec_design_agent),
        )
        design_repairs = 0
        while True:
            validate_grade_spec(context.grade_spec)
            context.spec_feedback = await self._audit_spec(
                context, sub_id=self._agent_sub_id(context, self.spec_audit_agent),
            )
            if context.spec_feedback["accepted"]:
                break
            self.logger.logger.info(
                "⚠️ GradeSpec rejected: %d feedback items", len(context.spec_feedback["feedback"]),
            )
            if design_repairs >= self.config.max_repairs:
                raise ValueError("SpecAuditAgent rejected GradeSpec after repair budget")
            context.grade_spec = await self._design_spec(
                context,
                sub_id=self._agent_sub_id(context, self.spec_design_agent),
                feedback=context.spec_feedback,
            )
            design_repairs += 1
            context.spec_revision += 1

        self.logger.logger.info(
            "✅ GradeSpec accepted | %d constraints | %d subgoals",
            len(context.grade_spec.constraints), len(context.grade_spec.subgoals),
        )
        context.grade_fcn = await self._implement_grade(
            context, sub_id=self._agent_sub_id(context, self.grade_implement_agent),
        )
        implementation_repairs = 0
        previous_findings: set = set()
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
                # The audit found no defect, so a surviving mismatch is one fallible Judge
                # reading; drop those trials while the rest still separate both outcomes.
                disputed = {
                    finding["trial_id"] for finding in context.validation_findings
                    if finding["kind"] == "calibration_mismatch"
                }
                if disputed:
                    if not self._calibration_still_separates(context, disputed):
                        self.logger.logger.info(
                            "❌ Calibration mismatch with a defect-free implementation: %s",
                            sorted(disputed),
                        )
                        raise ValueError(
                            "Calibration conflicts with a defect-free implementation"
                        )
                    self.logger.logger.info(
                        "⚖️ Defect-free implementation contradicts the Judge on %s; "
                        "grading on the remaining trials", sorted(disputed),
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
                    "✅ Grade function accepted | consistency %s | separation %s",
                    _metric(context.consistency),
                    _metric(context.separation),
                )
                return context.grade_fcn

            # An audit that repeats its findings verbatim is not converging; more rounds will not fix it
            findings = {item["check_id"] for item in context.grade_feedback["feedback"]}
            if not implementation_blocking and findings and findings == previous_findings:
                raise ValueError(
                    f"GradeAuditAgent repeated the same findings on {sorted(findings)} without repair"
                )
            previous_findings = findings if not implementation_blocking else set()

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
