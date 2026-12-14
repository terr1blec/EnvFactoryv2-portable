"""TestBench - the build and test operator's run console for Arborline Software's Trellis repository."""

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


OPERATOR = "b.okafor"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
INITIAL_INSTANT = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
DISPLAY_TZ = timezone(timedelta(hours=-4))
OUTPUT_LINE_CAP = 4000

CONCLUSIONS = [
    "success",
    "failure",
    "cancelled",
    "timed_out",
    "action_required",
    "neutral",
    "skipped",
]
RUN_STATUSES = ["queued", "in_progress", "completed"]
VOID_REASON_CODES = [
    "wrong_revision",
    "wrong_workflow",
    "duplicate_dispatch",
    "environment_fault",
    "operator_stop",
]
BLOCKING_REASONS = [
    "no_handoff",
    "no_run_for_revision",
    "no_completed_run",
    "run_failed",
    "run_cancelled",
    "run_timed_out",
    "run_voided",
    "not_full_suite",
    "output_missing",
    "revision_not_current_head",
]
PULL_REQUEST_STATES = ["open", "closed", "merged"]
EVENT_NAMES = [
    "handoff_recorded",
    "handoff_head_moved",
    "handoff_corrected",
    "run_dispatched",
    "run_completed",
    "run_cancelled",
    "run_rerun_created",
    "run_voided",
]
EXIT_CODE_MEANINGS = [
    {"code": 0, "meaning": "all tests passed"},
    {"code": 1, "meaning": "one or more test failures (Jest)"},
    {"code": 124, "meaning": "killed by the workflow timeout"},
    {"code": 130, "meaning": "interrupted (SIGINT)"},
    {"code": 137, "meaning": "killed, commonly OOM"},
    {"code": "2-5", "meaning": "runner or tooling fault, recorded as failure with the code kept"},
]


# ---------------------------------------------------------------------------
# time helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _fmt_instant(value: datetime) -> str:
    return value.astimezone(DISPLAY_TZ).isoformat()


def _instant_key(value: Optional[str]) -> datetime:
    parsed = _parse_instant(value)
    if parsed is None:
        return datetime(1, 1, 1, tzinfo=timezone.utc)
    return parsed


def _count_output_lines(text: str) -> int:
    if not text:
        return 0
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    return len(lines)


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class TestProject(BaseModel):
    project_code: str = Field(default="trellis", description="Stable code of the tested project.")
    name: str = Field(default="Trellis", description="Human name of the application.")
    repository_full_name: str = Field(default="arborline/trellis", description="Owner/name of the repository.")
    owner: str = Field(default="Arborline Software", description="Owning organisation.")
    default_branch: str = Field(default="main", description="Default branch; informational, runs bind to a SHA.")
    client_library: str = Field(default="trellis-client", description="Versioned client library.")
    runtime: str = Field(default="Node.js 20.11", description="Runtime the runner image provides.")
    package_manager: str = Field(default="npm", description="Package manager used by the workflow command.")
    runner_label: str = Field(default="ubuntu-latest", description="Runner image label copied onto every run.")
    timezone: str = Field(default="America/Detroit", description="Display time zone for instants.")


class WorkflowDefinition(BaseModel):
    workflow_id: int = Field(description="Stable integer workflow id.")
    name: str = Field(description="Display name.")
    path: str = Field(description="Workflow file path in the repository.")
    event: Literal["pull_request"] = Field(default="pull_request", description="Trigger event.")
    command: str = Field(description="Exact shell the runner executes.")
    suite_ids: List[str] = Field(default_factory=list, description="Ordered suite references executed.")
    required_for_release: bool = Field(default=False, description="Only the full suite is release evidence.")
    timeout_minutes: int = Field(default=30, description="Wall-clock limit the runner enforces.")
    state: Literal["active", "disabled"] = Field(default="active", description="A disabled workflow cannot be dispatched.")


class TestSuite(BaseModel):
    suite_id: str = Field(description="Stable suite id.")
    name: str = Field(description="Display name.")
    path_pattern: str = Field(description="Source path the suite covers.")
    test_count: int = Field(default=0, description="Number of tests in the suite.")
    component: str = Field(default="", description="Product component under test.")
    covers_month_end_export: bool = Field(default=False, description="True for the month-end roster export suite.")


class HeadHistoryEntry(BaseModel):
    revision: str = Field(description="Head revision recorded at this point.")
    previous_head_revision: Optional[str] = Field(default=None, description="Head revision it replaced.")
    change_kind: Literal["initial", "head_move", "head_correction"] = Field(description="Why the head changed.")
    reason: str = Field(default="", description="Short reason for the change.")
    recorded_at: str = Field(description="Console instant the change was recorded.")


class HandoffCorrection(BaseModel):
    field: str = Field(description="Mirror field that was repaired.")
    previous_value: Optional[Union[int, str]] = Field(default=None, description="Value before the correction.")
    current_value: Optional[Union[int, str]] = Field(default=None, description="Value after the correction.")
    reason: str = Field(default="", description="Why the field was corrected.")
    corrected_at: str = Field(description="Console instant of the correction.")


class PullRequestHandoff(BaseModel):
    pull_request_number: int = Field(description="Case key from RepoBench.")
    title: str = Field(default="", description="Pull request title as reported by RepoBench.")
    head_branch: str = Field(default="", description="Head branch name.")
    head_revision: str = Field(description="Current head commit SHA; the only revision dispatch accepts.")
    base_revision: str = Field(description="Base commit SHA.")
    author: str = Field(default="", description="Pull request author; carried for reference only.")
    issue_number: int = Field(description="Issue reference carried from IssueDesk.")
    documentation_version: str = Field(default="", description="DocsLibrary version the maintainer cited.")
    documentation_note: Optional[str] = Field(default=None, description="Optional note about the documentation read.")
    pull_request_state: Literal["open", "closed", "merged"] = Field(default="open", description="Mirrored pull request state.")
    head_history: List[HeadHistoryEntry] = Field(default_factory=list, description="Ordered head changes; earlier heads are kept.")
    correction_history: List[HandoffCorrection] = Field(default_factory=list, description="Ordered repairs of mirrored fields.")
    recorded_at: str = Field(description="Console instant the mirror was last written.")
    recorded_by: str = Field(default=OPERATOR, description="Operator who recorded the mirror.")
    observed_at: str = Field(description="Instant the operator observed RepoBench's readback.")


class FailingTest(BaseModel):
    suite: str = Field(default="", description="Suite display name.")
    name: str = Field(default="", description="Testcase name.")
    message: str = Field(default="", description="Assertion message.")


class TestRun(BaseModel):
    run_id: str = Field(description="Opaque stable run id.")
    run_number: int = Field(default=1, description="Monotonic run number per repository.")
    run_attempt: int = Field(default=1, description="Attempt counter; 1 on a fresh dispatch.")
    rerun_of_run_id: Optional[str] = Field(default=None, description="Predecessor run id for a rerun.")
    project_code: str = Field(default="trellis", description="Always 'trellis'.")
    workflow_id: int = Field(description="Workflow exercised by this run.")
    workflow_name: str = Field(default="", description="Workflow display name.")
    workflow_required_for_release: bool = Field(default=False, description="Snapshot of the workflow's release flag.")
    event: Literal["pull_request"] = Field(default="pull_request", description="Always 'pull_request'.")
    revision: str = Field(description="40-hex SHA actually exercised; never re-keyed.")
    ref: str = Field(default="", description="'refs/pull/{n}/head'.")
    pull_request_number: int = Field(description="Handoff key the run was dispatched against.")
    head_branch: str = Field(default="", description="Head branch copied from the handoff.")
    issue_number: int = Field(description="Issue reference copied from the handoff.")
    documentation_version: str = Field(default="", description="Documentation version copied from the handoff.")
    status: Literal["queued", "in_progress", "completed"] = Field(default="in_progress", description="Run status.")
    conclusion: Optional[Literal["success", "failure", "cancelled", "timed_out", "action_required", "neutral", "skipped"]] = Field(
        default=None, description="Terminal conclusion, null until completed."
    )
    exit_status: Optional[int] = Field(default=None, description="Exit code of the test command.")
    passed_count: Optional[int] = Field(default=None, description="Reporter pass count.")
    failed_count: Optional[int] = Field(default=None, description="Reporter failure count.")
    skipped_count: Optional[int] = Field(default=None, description="Reporter skip count.")
    total_count: Optional[int] = Field(default=None, description="Derived passed + failed + skipped.")
    failing_tests: List[FailingTest] = Field(default_factory=list, description="Ordered failing test entries.")
    output_text: str = Field(default="", description="Stored captured stdout/stderr.")
    output_line_count: Optional[int] = Field(default=None, description="Derived line count of output_text.")
    output_truncated: bool = Field(default=False, description="True when older lines were dropped by the 4000-line cap.")
    started_at: str = Field(description="Runner start instant.")
    completed_at: Optional[str] = Field(default=None, description="Terminal instant, null while in progress.")
    duration_ms: Optional[int] = Field(default=None, description="Derived completed_at - started_at.")
    runner_label: str = Field(default="ubuntu-latest", description="Runner image label.")
    requested_by: str = Field(default=OPERATOR, description="Operator who dispatched or reran.")
    recorded_at: str = Field(description="Console instant the record was created.")
    standing: Literal["valid", "voided"] = Field(default="valid", description="A voided run never counts as coverage.")
    void_reason_code: Optional[Literal["wrong_revision", "wrong_workflow", "duplicate_dispatch", "environment_fault", "operator_stop"]] = Field(
        default=None, description="Closed void reason code."
    )
    void_note: Optional[str] = Field(default=None, description="Operator explanation stored with the void.")
    voided_at: Optional[str] = Field(default=None, description="Console instant of the void.")
    voided_by: Optional[str] = Field(default=None, description="Operator who voided the run.")


class TestRunEvent(BaseModel):
    event_id: str = Field(description="Opaque stable event id.")
    subject_type: Literal["handoff", "run"] = Field(description="Kind of subject.")
    subject_id: str = Field(description="pull_request_number as a string for handoffs, run_id for runs.")
    event: Literal[
        "handoff_recorded",
        "handoff_head_moved",
        "handoff_corrected",
        "run_dispatched",
        "run_completed",
        "run_cancelled",
        "run_rerun_created",
        "run_voided",
    ] = Field(description="Event name.")
    at: str = Field(description="Console instant of the event.")
    actor: str = Field(default=OPERATOR, description="Operator who caused the event.")
    reason: str = Field(default="", description="Short reason for the event.")
    previous_values: Dict[str, Optional[Union[int, str, bool]]] = Field(default_factory=dict, description="Replaced values.")
    current_values: Dict[str, Optional[Union[int, str, bool]]] = Field(default_factory=dict, description="New values.")


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------


def _default_project() -> TestProject:
    return TestProject()


def _default_workflows() -> Dict[str, WorkflowDefinition]:
    items = [
        WorkflowDefinition(
            workflow_id=159038,
            name="Full test suite",
            path=".github/workflows/ci.yml",
            event="pull_request",
            command="npm ci && npx jest --ci --runInBand --reporters=default --reporters=jest-junit",
            suite_ids=["roster-export", "shifts-api", "scheduling", "auth"],
            required_for_release=True,
            timeout_minutes=30,
            state="active",
        ),
        WorkflowDefinition(
            workflow_id=159041,
            name="Shift export suite",
            path=".github/workflows/export.yml",
            event="pull_request",
            command="npx jest --ci src/export",
            suite_ids=["roster-export"],
            required_for_release=False,
            timeout_minutes=15,
            state="active",
        ),
        WorkflowDefinition(
            workflow_id=159044,
            name="Lint and typecheck",
            path=".github/workflows/lint.yml",
            event="pull_request",
            command="npm run lint && npm run typecheck",
            suite_ids=[],
            required_for_release=False,
            timeout_minutes=10,
            state="active",
        ),
    ]
    return {str(item.workflow_id): item for item in items}


def _default_suites() -> Dict[str, TestSuite]:
    items = [
        TestSuite(
            suite_id="roster-export",
            name="Shift roster export",
            path_pattern="src/export",
            test_count=18,
            component="shift export",
            covers_month_end_export=True,
        ),
        TestSuite(
            suite_id="shifts-api",
            name="Shifts API",
            path_pattern="src/api/shifts",
            test_count=26,
            component="shifts API",
            covers_month_end_export=False,
        ),
        TestSuite(
            suite_id="scheduling",
            name="Scheduling",
            path_pattern="src/scheduling",
            test_count=31,
            component="scheduling",
            covers_month_end_export=False,
        ),
        TestSuite(
            suite_id="auth",
            name="Authentication",
            path_pattern="src/auth",
            test_count=12,
            component="authentication",
            covers_month_end_export=False,
        ),
    ]
    return {item.suite_id: item for item in items}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Console clock; the runtime advances it.")
    project: TestProject = Field(default_factory=_default_project, description="The single tested project.")
    workflows: Dict[str, WorkflowDefinition] = Field(default_factory=_default_workflows, description="Workflow catalogue keyed by workflow id.")
    suites: Dict[str, TestSuite] = Field(default_factory=_default_suites, description="Suite catalogue keyed by suite id.")
    handoffs: Dict[str, PullRequestHandoff] = Field(default_factory=dict, description="Mirrored pull request handovers keyed by pull request number.")
    runs: Dict[str, TestRun] = Field(default_factory=dict, description="Test runs keyed by run id.")
    events: Dict[str, TestRunEvent] = Field(default_factory=dict, description="Append-only event trail keyed by event id.")
    run_number_seq: int = Field(default=0, description="Last allocated run number.")
    run_id_seq: int = Field(default=0, description="Last allocated run id sequence.")
    event_id_seq: int = Field(default=0, description="Last allocated event id sequence.")


DATABASE_SCHEMA = [
    TestProject,
    WorkflowDefinition,
    TestSuite,
    HeadHistoryEntry,
    HandoffCorrection,
    PullRequestHandoff,
    FailingTest,
    TestRun,
    TestRunEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/project", "/workflows", "/suites"],
    "advance": [],
    "protected": [],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants a Seed/Advance edit could break."""
    project = after.get("project") or {}
    if project.get("project_code") != "trellis":
        raise ValueError(
            "project.project_code must stay 'trellis'; every run records that project code. "
            "Use project_code 'trellis'."
        )
    suites = after.get("suites") or {}
    for key, suite in suites.items():
        if key != suite.get("suite_id"):
            raise ValueError(
                "suites[%r].suite_id is %r; the dictionary key must equal the suite_id so suite references resolve."
                % (key, suite.get("suite_id"))
            )
        if int(suite.get("test_count") or 0) < 0:
            raise ValueError(
                "suites[%r].test_count must be >= 0; received %r." % (key, suite.get("test_count"))
            )
    workflows = after.get("workflows") or {}
    release_workflows = 0
    for key, workflow in workflows.items():
        if key != str(workflow.get("workflow_id")):
            raise ValueError(
                "workflows[%r].workflow_id is %r; the dictionary key must equal str(workflow_id) so dispatch resolves it."
                % (key, workflow.get("workflow_id"))
            )
        missing = [sid for sid in (workflow.get("suite_ids") or []) if sid not in suites]
        if missing:
            raise ValueError(
                "workflows[%r].suite_ids references unknown suites %r; add them to /suites or use one of %r."
                % (key, missing, sorted(suites))
            )
        if workflow.get("state") not in ("active", "disabled"):
            raise ValueError(
                "workflows[%r].state must be 'active' or 'disabled'; received %r." % (key, workflow.get("state"))
            )
        if workflow.get("state") == "active" and workflow.get("required_for_release"):
            release_workflows += 1
    if release_workflows < 1:
        raise ValueError(
            "at least one active workflow with required_for_release true is required so a passing run can cover a revision; "
            "mark the full-suite workflow required_for_release true and active."
        )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class TestBench:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed if parsed is not None else INITIAL_INSTANT

    def _now_str(self) -> str:
        return _fmt_instant(self._now())

    def _next_run_id(self) -> str:
        while True:
            self.config.run_id_seq += 1
            candidate = "run_%010x" % self.config.run_id_seq
            if candidate not in self.config.runs:
                return candidate

    def _next_run_number(self) -> int:
        used = {run.run_number for run in self.config.runs.values()}
        while True:
            self.config.run_number_seq += 1
            if self.config.run_number_seq not in used:
                return self.config.run_number_seq

    def _next_event_id(self) -> str:
        while True:
            self.config.event_id_seq += 1
            candidate = "evt_%08x" % self.config.event_id_seq
            if candidate not in self.config.events:
                return candidate

    def _append_event(
        self,
        subject_type: str,
        subject_id: str,
        event: str,
        reason: str,
        previous_values: Optional[dict] = None,
        current_values: Optional[dict] = None,
        at: Optional[str] = None,
    ) -> None:
        event_id = self._next_event_id()
        self.config.events[event_id] = TestRunEvent(
            event_id=event_id,
            subject_type=subject_type,
            subject_id=subject_id,
            event=event,
            at=at or self._now_str(),
            actor=OPERATOR,
            reason=reason,
            previous_values=previous_values or {},
            current_values=current_values or {},
        )

    def _handoff(self, pull_request_number: int) -> Optional[PullRequestHandoff]:
        return self.config.handoffs.get(str(pull_request_number))

    def _workflow(self, workflow_id: int) -> Optional[WorkflowDefinition]:
        return self.config.workflows.get(str(workflow_id))

    def _release_workflow(self) -> Optional[WorkflowDefinition]:
        for workflow in self.config.workflows.values():
            if workflow.required_for_release and workflow.state == "active":
                return workflow
        for workflow in self.config.workflows.values():
            if workflow.required_for_release:
                return workflow
        return None

    def _covers(self, run: TestRun, handoff: Optional[PullRequestHandoff]) -> bool:
        if run.standing != "valid":
            return False
        if run.status != "completed" or run.conclusion != "success":
            return False
        if not run.workflow_required_for_release:
            return False
        if handoff is None or handoff.head_revision != run.revision:
            return False
        if not run.output_text:
            return False
        return True

    def _runs_for_revision(self, revision: str, pull_request_number: Optional[int] = None) -> List[TestRun]:
        runs = [run for run in self.config.runs.values() if run.revision == revision]
        if pull_request_number is not None:
            runs = [run for run in runs if run.pull_request_number == pull_request_number]
        runs.sort(key=lambda run: (_instant_key(run.started_at), run.run_number), reverse=True)
        return runs

    def _run_summary(self, run: TestRun) -> dict:
        handoff = self._handoff(run.pull_request_number)
        return {
            "run_id": run.run_id,
            "run_number": run.run_number,
            "run_attempt": run.run_attempt,
            "rerun_of_run_id": run.rerun_of_run_id,
            "revision": run.revision,
            "workflow_id": run.workflow_id,
            "workflow_name": run.workflow_name,
            "pull_request_number": run.pull_request_number,
            "issue_number": run.issue_number,
            "status": run.status,
            "conclusion": run.conclusion,
            "exit_status": run.exit_status,
            "passed_count": run.passed_count,
            "failed_count": run.failed_count,
            "skipped_count": run.skipped_count,
            "total_count": run.total_count,
            "standing": run.standing,
            "covers_release_suite": self._covers(run, handoff),
            "started_at": run.started_at,
            "completed_at": run.completed_at,
        }

    def _run_public(self, run: TestRun) -> dict:
        handoff = self._handoff(run.pull_request_number)
        return {
            "run_id": run.run_id,
            "run_number": run.run_number,
            "run_attempt": run.run_attempt,
            "rerun_of_run_id": run.rerun_of_run_id,
            "project_code": run.project_code,
            "workflow_id": run.workflow_id,
            "workflow_name": run.workflow_name,
            "workflow_required_for_release": run.workflow_required_for_release,
            "event": run.event,
            "revision": run.revision,
            "ref": run.ref,
            "pull_request_number": run.pull_request_number,
            "head_branch": run.head_branch,
            "issue_number": run.issue_number,
            "documentation_version": run.documentation_version,
            "status": run.status,
            "conclusion": run.conclusion,
            "exit_status": run.exit_status,
            "passed_count": run.passed_count,
            "failed_count": run.failed_count,
            "skipped_count": run.skipped_count,
            "total_count": run.total_count,
            "failing_tests": [test.model_dump() for test in run.failing_tests],
            "output_text": run.output_text,
            "output_line_count": run.output_line_count,
            "output_truncated": run.output_truncated,
            "started_at": run.started_at,
            "completed_at": run.completed_at,
            "duration_ms": run.duration_ms,
            "runner_label": run.runner_label,
            "requested_by": run.requested_by,
            "recorded_at": run.recorded_at,
            "standing": run.standing,
            "void_reason_code": run.void_reason_code,
            "void_note": run.void_note,
            "voided_at": run.voided_at,
            "voided_by": run.voided_by,
            "covers_release_suite": self._covers(run, handoff),
        }

    def _handoff_public(self, handoff: PullRequestHandoff) -> dict:
        return {
            "pull_request_number": handoff.pull_request_number,
            "title": handoff.title,
            "head_branch": handoff.head_branch,
            "head_revision": handoff.head_revision,
            "base_revision": handoff.base_revision,
            "author": handoff.author,
            "issue_number": handoff.issue_number,
            "documentation_version": handoff.documentation_version,
            "documentation_note": handoff.documentation_note,
            "pull_request_state": handoff.pull_request_state,
            "head_history": [entry.model_dump() for entry in handoff.head_history],
            "correction_history": [entry.model_dump() for entry in handoff.correction_history],
            "recorded_at": handoff.recorded_at,
            "recorded_by": handoff.recorded_by,
            "observed_at": handoff.observed_at,
        }

    def _paginate(
        self,
        rows: List[dict],
        page: Optional[int],
        per_page: Optional[int],
        default_per_page: int,
        max_per_page: int,
    ) -> Tuple[Optional[dict], Optional[dict]]:
        page_number = 1 if page is None else page
        page_size = default_per_page if per_page is None else per_page
        if not _is_int(page_number) or page_number < 1:
            return _err("invalid_parameter", "page must be an integer >= 1.", "page"), None
        if not _is_int(page_size) or page_size < 1 or page_size > max_per_page:
            return _err(
                "invalid_parameter",
                "per_page must be an integer between 1 and %d." % max_per_page,
                "per_page",
            ), None
        start = (page_number - 1) * page_size
        return None, {
            "items": rows[start : start + page_size],
            "page": page_number,
            "per_page": page_size,
            "total": len(rows),
        }

    # -- discovery ----------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Read the fixed catalogue every write validates against.

        Returns the tested project, the workflow catalogue (with required_for_release and
        timeout_minutes), the suites with counts, the accepted conclusions, run statuses,
        exit-code meanings, void reason codes, blocking reasons, pull request states, the
        signed-in operator and the console clock in America/Detroit. Callers take workflow_id
        values from here for dispatch_test_run and reason codes from here for void_test_run.

        Returns:
            dict: project, workflows, suites, conclusions, statuses, exit_codes,
            void_reason_codes, blocking_reasons, pull_request_states, run_id_format,
            operator and current_time.
        """
        return {
            "project": {
                "project_code": self.config.project.project_code,
                "name": self.config.project.name,
                "repository_full_name": self.config.project.repository_full_name,
                "owner": self.config.project.owner,
                "default_branch": self.config.project.default_branch,
                "runtime": self.config.project.runtime,
                "package_manager": self.config.project.package_manager,
                "runner_label": self.config.project.runner_label,
                "timezone": self.config.project.timezone,
            },
            "workflows": [
                workflow.model_dump()
                for workflow in sorted(self.config.workflows.values(), key=lambda item: item.workflow_id)
            ],
            "suites": [
                suite.model_dump() for suite in sorted(self.config.suites.values(), key=lambda item: item.suite_id)
            ],
            "conclusions": list(CONCLUSIONS),
            "statuses": list(RUN_STATUSES),
            "exit_codes": [dict(item) for item in EXIT_CODE_MEANINGS],
            "void_reason_codes": list(VOID_REASON_CODES),
            "blocking_reasons": list(BLOCKING_REASONS),
            "pull_request_states": list(PULL_REQUEST_STATES),
            "run_id_format": "run_<10 lowercase hex>",
            "operator": OPERATOR,
            "current_time": self._now_str(),
        }

    @tool
    def list_pull_request_handoffs(
        self,
        pull_request_number: Optional[int] = None,
        head_revision: Optional[str] = None,
        issue_number: Optional[int] = None,
        head_branch: Optional[str] = None,
        pull_request_state: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Find mirrored pull-request handovers and see whether a run already exists.

        All filters are optional and combined with AND; results are newest recorded_at first.
        Each row carries run_count, has_run and the latest run's conclusion and standing so the
        operator can pick the case to test.

        Args:
            pull_request_number: Exact pull request number to match.
            head_revision: 40-hex SHA matched against the mirror's current head_revision.
            issue_number: Issue reference to match, e.g. 412.
            head_branch: Exact head branch name.
            pull_request_state: One of 'open', 'closed', 'merged'.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, default 20, maximum 100.

        Returns:
            dict: items rows (mirror summary plus has_run, run_count, latest_run_id,
            latest_conclusion, latest_standing), plus page, per_page and total.
        """
        if pull_request_state is not None and pull_request_state not in PULL_REQUEST_STATES:
            return _err(
                "invalid_parameter",
                "pull_request_state must be one of open, closed, merged.",
                "pull_request_state",
            )
        if pull_request_number is not None and not _is_int(pull_request_number):
            return _err("invalid_parameter", "pull_request_number must be an integer.", "pull_request_number")
        if issue_number is not None and not _is_int(issue_number):
            return _err("invalid_parameter", "issue_number must be an integer.", "issue_number")
        rows = []
        for handoff in sorted(
            self.config.handoffs.values(), key=lambda item: (_instant_key(item.recorded_at), item.pull_request_number), reverse=True
        ):
            if pull_request_number is not None and handoff.pull_request_number != pull_request_number:
                continue
            if head_revision is not None and handoff.head_revision != head_revision:
                continue
            if issue_number is not None and handoff.issue_number != issue_number:
                continue
            if head_branch is not None and handoff.head_branch != head_branch:
                continue
            if pull_request_state is not None and handoff.pull_request_state != pull_request_state:
                continue
            runs = [
                run for run in self.config.runs.values() if run.pull_request_number == handoff.pull_request_number
            ]
            runs.sort(key=lambda run: (_instant_key(run.started_at), run.run_number), reverse=True)
            latest = runs[0] if runs else None
            rows.append(
                {
                    "pull_request_number": handoff.pull_request_number,
                    "title": handoff.title,
                    "head_branch": handoff.head_branch,
                    "head_revision": handoff.head_revision,
                    "base_revision": handoff.base_revision,
                    "issue_number": handoff.issue_number,
                    "documentation_version": handoff.documentation_version,
                    "pull_request_state": handoff.pull_request_state,
                    "recorded_at": handoff.recorded_at,
                    "has_run": latest is not None,
                    "run_count": len(runs),
                    "latest_run_id": latest.run_id if latest else None,
                    "latest_conclusion": latest.conclusion if latest else None,
                    "latest_standing": latest.standing if latest else None,
                }
            )
        error, envelope = self._paginate(rows, page, per_page, 20, 100)
        if error is not None:
            return error
        return envelope

    @tool
    def get_pull_request_handoff(self, pull_request_number: int) -> dict:
        """Read one mirrored handover in full, including the revision a run must exercise.

        Returns the mirror with head_history, correction_history, recorded_by, observed_at, a
        runs array of compact summaries newest first, and head_covered_by_passing_run derived
        exactly like check_revision_test_standing for the current head.

        Args:
            pull_request_number: Pull request number of the mirror to read, from
                list_pull_request_handoffs.

        Returns:
            dict: the full mirror plus head_covered_by_passing_run and runs summaries; an error
            with code handoff_not_found for an unknown number.
        """
        if not _is_int(pull_request_number):
            return _err("invalid_parameter", "pull_request_number must be an integer.", "pull_request_number")
        handoff = self._handoff(pull_request_number)
        if handoff is None:
            return _err(
                "handoff_not_found",
                "No pull request handoff is recorded for pull request %d." % pull_request_number,
                "pull_request_number",
            )
        payload = self._handoff_public(handoff)
        runs = [
            run for run in self.config.runs.values() if run.pull_request_number == handoff.pull_request_number
        ]
        runs.sort(key=lambda run: (_instant_key(run.started_at), run.run_number), reverse=True)
        payload["head_covered_by_passing_run"] = any(self._covers(run, handoff) for run in runs)
        payload["runs"] = [
            {
                "run_id": run.run_id,
                "revision": run.revision,
                "workflow_id": run.workflow_id,
                "run_attempt": run.run_attempt,
                "status": run.status,
                "conclusion": run.conclusion,
                "standing": run.standing,
                "covers_release_suite": self._covers(run, handoff),
                "completed_at": run.completed_at,
            }
            for run in runs
        ]
        return payload

    # -- handoff writes -----------------------------------------------------

    @tool
    def record_pull_request_handoff(
        self,
        pull_request_number: int,
        title: str,
        head_branch: str,
        head_revision: str,
        base_revision: str,
        author: str,
        issue_number: int,
        documentation_version: str,
        pull_request_state: str,
        documentation_note: Optional[str] = None,
        observed_at: Optional[str] = None,
    ) -> dict:
        """Mirror RepoBench's pull-request readback so a run can be keyed to its head revision.

        Creates the mirror for a new pull_request_number or updates it in place. Re-recording
        with a different head_revision is how a head move arrives: it appends to head_history,
        leaves every existing run untouched, and immediately stops earlier runs from being
        current-head coverage. The issue reference and cited documentation version are carried
        verbatim.

        Args:
            pull_request_number: Pull request number from RepoBench; the case key run writes use.
            title: Pull request title as reported by RepoBench.
            head_branch: Head branch name, e.g. 'fix/412-month-end-export'.
            head_revision: Current head SHA, 40 lowercase hex characters.
            base_revision: Base SHA, 40 lowercase hex characters; must differ from head_revision.
            author: Pull request author login; carried for reference only.
            issue_number: Issue reference carried from IssueDesk, e.g. 412.
            documentation_version: DocsLibrary version the maintainer cited, e.g. '2.4'.
            pull_request_state: One of 'open', 'closed', 'merged'.
            documentation_note: Optional short note about the documentation read.
            observed_at: ISO 8601 instant the readback was observed, with offset; defaults to
                the console clock and may not be later than it or before the opening instant.

        Returns:
            dict: the full mirror with head_moved and runs_on_previous_head; an error naming the
            offending field for a malformed SHA, equal head and base, missing issue_number or
            unknown pull_request_state.
        """
        if not _is_int(pull_request_number) or pull_request_number < 1:
            return _err(
                "invalid_parameter", "pull_request_number must be a positive integer.", "pull_request_number"
            )
        if not _is_int(issue_number) or issue_number < 1:
            return _err("invalid_parameter", "issue_number must be a positive integer.", "issue_number")
        for field_name, value in (
            ("title", title),
            ("head_branch", head_branch),
            ("author", author),
            ("documentation_version", documentation_version),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err(
                    "invalid_parameter",
                    "%s must be a non-empty string." % field_name,
                    field_name,
                )
        for field_name, value in (("head_revision", head_revision), ("base_revision", base_revision)):
            if not isinstance(value, str) or not SHA_RE.match(value):
                return _err(
                    "invalid_revision",
                    "%s must be a 40-character lowercase hexadecimal commit SHA." % field_name,
                    field_name,
                )
        if head_revision == base_revision:
            return _err(
                "invalid_revision",
                "head_revision and base_revision must differ; both were %s." % head_revision,
                "head_revision",
            )
        if not isinstance(pull_request_state, str) or pull_request_state not in PULL_REQUEST_STATES:
            return _err(
                "invalid_parameter",
                "pull_request_state must be one of open, closed, merged.",
                "pull_request_state",
            )
        if documentation_note is not None and not isinstance(documentation_note, str):
            return _err("invalid_parameter", "documentation_note must be a string or null.", "documentation_note")
        now = self._now()
        if observed_at is None:
            observed = now
        else:
            observed = _parse_instant(observed_at)
            if observed is None:
                return _err(
                    "invalid_observed_at",
                    "observed_at must be an ISO 8601 instant with an offset, e.g. 2026-07-20T11:18:00-04:00.",
                    "observed_at",
                )
            if observed > now:
                return _err(
                    "invalid_observed_at",
                    "observed_at may not be later than the console clock %s." % self._now_str(),
                    "observed_at",
                )
            if observed < INITIAL_INSTANT:
                return _err(
                    "invalid_observed_at",
                    "observed_at may not precede the opening instant 2026-07-20T14:00:00+00:00.",
                    "observed_at",
                )
        stamp = self._now_str()
        existing = self._handoff(pull_request_number)
        if existing is None:
            history = [
                HeadHistoryEntry(
                    revision=head_revision,
                    previous_head_revision=None,
                    change_kind="initial",
                    reason="initial mirror from RepoBench readback",
                    recorded_at=stamp,
                )
            ]
            candidate = PullRequestHandoff(
                pull_request_number=pull_request_number,
                title=title,
                head_branch=head_branch,
                head_revision=head_revision,
                base_revision=base_revision,
                author=author,
                issue_number=issue_number,
                documentation_version=documentation_version,
                documentation_note=documentation_note,
                pull_request_state=pull_request_state,
                head_history=history,
                correction_history=[],
                recorded_at=stamp,
                recorded_by=OPERATOR,
                observed_at=_fmt_instant(observed),
            )
            self.config.handoffs[str(pull_request_number)] = candidate
            self._append_event(
                "handoff",
                str(pull_request_number),
                "handoff_recorded",
                "initial mirror from RepoBench readback",
                {},
                {"head_revision": head_revision, "issue_number": issue_number},
                at=stamp,
            )
            payload = self._handoff_public(candidate)
            payload["head_moved"] = False
            payload["runs_on_previous_head"] = 0
            return payload

        previous_head = existing.head_revision
        moved = previous_head != head_revision
        history = list(existing.head_history)
        if moved:
            history.append(
                HeadHistoryEntry(
                    revision=head_revision,
                    previous_head_revision=previous_head,
                    change_kind="head_move",
                    reason="RepoBench reported a new head revision",
                    recorded_at=stamp,
                )
            )
        candidate = PullRequestHandoff(
            pull_request_number=pull_request_number,
            title=title,
            head_branch=head_branch,
            head_revision=head_revision,
            base_revision=base_revision,
            author=author,
            issue_number=issue_number,
            documentation_version=documentation_version,
            documentation_note=documentation_note,
            pull_request_state=pull_request_state,
            head_history=history,
            correction_history=list(existing.correction_history),
            recorded_at=stamp,
            recorded_by=OPERATOR,
            observed_at=_fmt_instant(observed),
        )
        runs_on_previous = len(
            [
                run
                for run in self.config.runs.values()
                if run.pull_request_number == pull_request_number
                and run.revision == previous_head
                and run.status == "completed"
            ]
        )
        self.config.handoffs[str(pull_request_number)] = candidate
        if moved:
            self._append_event(
                "handoff",
                str(pull_request_number),
                "handoff_head_moved",
                "RepoBench reported a new head revision",
                {"head_revision": previous_head},
                {"head_revision": head_revision},
                at=stamp,
            )
        else:
            self._append_event(
                "handoff",
                str(pull_request_number),
                "handoff_recorded",
                "mirror re-recorded from RepoBench readback",
                {"head_revision": previous_head},
                {"head_revision": head_revision},
                at=stamp,
            )
        payload = self._handoff_public(candidate)
        payload["head_moved"] = moved
        payload["runs_on_previous_head"] = runs_on_previous
        return payload

    @tool
    def correct_pull_request_handoff(
        self,
        pull_request_number: int,
        reason: str,
        issue_number: Optional[int] = None,
        documentation_version: Optional[str] = None,
        base_revision: Optional[str] = None,
        head_revision: Optional[str] = None,
        title: Optional[str] = None,
        pull_request_state: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed mirror with a reason, without touching any run.

        Only the supplied fields change; each change appends a correction_history entry and a
        handoff_corrected event so the replaced value stays readable. head_revision may only be
        corrected to a revision already present in this pull request's head_history — a genuine
        head move must arrive through record_pull_request_handoff.

        Args:
            pull_request_number: Mirror to repair, from list_pull_request_handoffs.
            reason: Why the mirror is being corrected; stored in history and the event trail.
            issue_number: Corrected issue reference from IssueDesk, e.g. 412.
            documentation_version: Corrected DocsLibrary version, e.g. '2.4'.
            base_revision: Corrected base SHA, 40 lowercase hex; must differ from the stored head.
            head_revision: Head SHA to restore; accepted only when already in head_history.
            title: Corrected pull request title.
            pull_request_state: Corrected state: 'open', 'closed' or 'merged'.

        Returns:
            dict: the corrected mirror with corrected_fields, runs_unchanged and recorded_at;
            an error naming the field for an unknown mirror, empty reason, malformed SHA or a
            forward head move.
        """
        if not _is_int(pull_request_number):
            return _err("invalid_parameter", "pull_request_number must be an integer.", "pull_request_number")
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_parameter", "reason must be a non-empty string.", "reason")
        existing = self._handoff(pull_request_number)
        if existing is None:
            return _err(
                "handoff_not_found",
                "No pull request handoff is recorded for pull request %d." % pull_request_number,
                "pull_request_number",
            )
        supplied = {
            "issue_number": issue_number,
            "documentation_version": documentation_version,
            "base_revision": base_revision,
            "head_revision": head_revision,
            "title": title,
            "pull_request_state": pull_request_state,
        }
        provided = {key: value for key, value in supplied.items() if value is not None}
        if not provided:
            return _err(
                "invalid_parameter",
                "Supply at least one field to correct: issue_number, documentation_version, base_revision, head_revision, title or pull_request_state.",
                None,
            )
        if "issue_number" in provided and (not _is_int(provided["issue_number"]) or provided["issue_number"] < 1):
            return _err("invalid_parameter", "issue_number must be a positive integer.", "issue_number")
        for field_name in ("documentation_version", "title"):
            if field_name in provided and (
                not isinstance(provided[field_name], str) or not provided[field_name].strip()
            ):
                return _err("invalid_parameter", "%s must be a non-empty string." % field_name, field_name)
        if "pull_request_state" in provided and provided["pull_request_state"] not in PULL_REQUEST_STATES:
            return _err(
                "invalid_parameter",
                "pull_request_state must be one of open, closed, merged.",
                "pull_request_state",
            )
        target_head = existing.head_revision
        if "head_revision" in provided:
            new_head = provided["head_revision"]
            if not isinstance(new_head, str) or not SHA_RE.match(new_head):
                return _err(
                    "invalid_revision",
                    "head_revision must be a 40-character lowercase hexadecimal commit SHA.",
                    "head_revision",
                )
            known = [entry.revision for entry in existing.head_history]
            if new_head != existing.head_revision and new_head not in known:
                return _err(
                    "head_correction_requires_recorded_revision",
                    "head_revision may only be corrected to a revision already in head_history; record the handoff again to move the head.",
                    "head_revision",
                )
            target_head = new_head
        target_base = existing.base_revision
        if "base_revision" in provided:
            new_base = provided["base_revision"]
            if not isinstance(new_base, str) or not SHA_RE.match(new_base):
                return _err(
                    "invalid_revision",
                    "base_revision must be a 40-character lowercase hexadecimal commit SHA.",
                    "base_revision",
                )
            target_base = new_base
        if target_head == target_base:
            return _err(
                "invalid_revision",
                "head_revision and base_revision must differ; both would be %s." % target_head,
                "base_revision",
            )
        stamp = self._now_str()
        history = list(existing.head_history)
        corrections = list(existing.correction_history)
        corrected_fields: List[str] = []
        pending_events = []
        for field_name in ("issue_number", "documentation_version", "base_revision", "head_revision", "title", "pull_request_state"):
            if field_name not in provided:
                continue
            previous_value = getattr(existing, field_name)
            current_value = provided[field_name]
            if previous_value == current_value:
                continue
            corrections.append(
                HandoffCorrection(
                    field=field_name,
                    previous_value=previous_value,
                    current_value=current_value,
                    reason=reason,
                    corrected_at=stamp,
                )
            )
            corrected_fields.append(field_name)
            pending_events.append((field_name, previous_value, current_value))
        if not corrected_fields:
            return _err(
                "no_change",
                "The supplied values already match the recorded mirror; supply a different value to correct.",
                None,
            )
        if "head_revision" in corrected_fields:
            history.append(
                HeadHistoryEntry(
                    revision=target_head,
                    previous_head_revision=existing.head_revision,
                    change_kind="head_correction",
                    reason=reason,
                    recorded_at=stamp,
                )
            )
        candidate = PullRequestHandoff(
            pull_request_number=existing.pull_request_number,
            title=provided.get("title", existing.title),
            head_branch=existing.head_branch,
            head_revision=target_head,
            base_revision=target_base,
            author=existing.author,
            issue_number=provided.get("issue_number", existing.issue_number),
            documentation_version=provided.get("documentation_version", existing.documentation_version),
            documentation_note=existing.documentation_note,
            pull_request_state=provided.get("pull_request_state", existing.pull_request_state),
            head_history=history,
            correction_history=corrections,
            recorded_at=stamp,
            recorded_by=OPERATOR,
            observed_at=existing.observed_at,
        )
        self.config.handoffs[str(pull_request_number)] = candidate
        for field_name, previous_value, current_value in pending_events:
            self._append_event(
                "handoff",
                str(pull_request_number),
                "handoff_corrected",
                reason,
                {field_name: previous_value},
                {field_name: current_value},
                at=stamp,
            )
        payload = self._handoff_public(candidate)
        payload["corrected_fields"] = corrected_fields
        payload["runs_unchanged"] = True
        return payload

    # -- run lifecycle ------------------------------------------------------

    def _resolve_workflow(self, workflow_id: Optional[int]) -> Tuple[Optional[WorkflowDefinition], Optional[dict]]:
        if workflow_id is None:
            workflow = self._release_workflow()
            if workflow is None:
                return None, _err(
                    "workflow_not_available",
                    "No workflow in the catalogue is marked required_for_release; read get_reference_data for the catalogue.",
                    "workflow_id",
                )
            return workflow, None
        if not _is_int(workflow_id):
            return None, _err("invalid_parameter", "workflow_id must be an integer.", "workflow_id")
        workflow = self._workflow(workflow_id)
        if workflow is None:
            return None, _err(
                "workflow_not_available",
                "No workflow %d exists in the catalogue; read get_reference_data for the available workflow_id values."
                % workflow_id,
                "workflow_id",
            )
        if workflow.state != "active":
            return None, _err(
                "workflow_not_available",
                "Workflow %d (%s) is disabled and cannot be dispatched." % (workflow.workflow_id, workflow.name),
                "workflow_id",
            )
        return workflow, None

    def _new_run(
        self,
        handoff: PullRequestHandoff,
        workflow: WorkflowDefinition,
        revision: str,
        started: datetime,
        run_attempt: int,
        rerun_of_run_id: Optional[str],
    ) -> TestRun:
        run_id = self._next_run_id()
        run_number = self._next_run_number()
        return TestRun(
            run_id=run_id,
            run_number=run_number,
            run_attempt=run_attempt,
            rerun_of_run_id=rerun_of_run_id,
            project_code=self.config.project.project_code,
            workflow_id=workflow.workflow_id,
            workflow_name=workflow.name,
            workflow_required_for_release=workflow.required_for_release,
            event="pull_request",
            revision=revision,
            ref="refs/pull/%d/head" % handoff.pull_request_number,
            pull_request_number=handoff.pull_request_number,
            head_branch=handoff.head_branch,
            issue_number=handoff.issue_number,
            documentation_version=handoff.documentation_version,
            status="in_progress",
            conclusion=None,
            exit_status=None,
            passed_count=None,
            failed_count=None,
            skipped_count=None,
            total_count=None,
            failing_tests=[],
            output_text="",
            output_line_count=None,
            output_truncated=False,
            started_at=_fmt_instant(started),
            completed_at=None,
            duration_ms=None,
            runner_label=self.config.project.runner_label,
            requested_by=OPERATOR,
            recorded_at=self._now_str(),
            standing="valid",
            void_reason_code=None,
            void_note=None,
            voided_at=None,
            voided_by=None,
        )

    def _start_instant(
        self, started_at: Optional[str], earliest: Optional[str]
    ) -> Tuple[Optional[datetime], Optional[dict]]:
        now = self._now()
        if started_at is None:
            return now, None
        started = _parse_instant(started_at)
        if started is None:
            return None, _err(
                "invalid_started_at",
                "started_at must be an ISO 8601 instant with an offset, e.g. 2026-07-20T11:40:00-04:00.",
                "started_at",
            )
        if started < INITIAL_INSTANT:
            return None, _err(
                "invalid_started_at",
                "started_at may not precede the opening instant 2026-07-20T14:00:00+00:00.",
                "started_at",
            )
        if started > now:
            return None, _err(
                "invalid_started_at",
                "started_at may not be later than the console clock %s." % self._now_str(),
                "started_at",
            )
        if earliest is not None and started < _instant_key(earliest):
            return None, _err(
                "invalid_started_at",
                "started_at %s precedes the required earliest instant %s."
                % (_fmt_instant(started), earliest),
                "started_at",
            )
        return started, None

    @tool
    def dispatch_test_run(
        self,
        pull_request_number: int,
        revision: str,
        workflow_id: Optional[int] = None,
        started_at: Optional[str] = None,
    ) -> dict:
        """Start one workflow run against the handoff's current head revision.

        Allocates the run_id and run_number that later reads and the release coordinator's
        intake key on, sets status in_progress with conclusion null, and copies the workflow,
        branch, issue reference and documentation version onto the record. Several runs on the
        same revision are allowed and all stay readable.

        Args:
            pull_request_number: Handoff key from list_pull_request_handoffs.
            revision: 40-hex head commit SHA to exercise; must equal the handoff's current
                head_revision exactly.
            workflow_id: Workflow to run from get_reference_data; defaults to the workflow marked
                required_for_release (159038 Full test suite).
            started_at: ISO 8601 instant the runner started, with offset; defaults to the console
                clock and may not precede the handoff recorded_at or the opening instant.

        Returns:
            dict: the new run record (run_id, run_number, revision, workflow, status, standing);
            an error naming current_head_revision when revision differs, or workflow_not_available
            for an unknown or disabled workflow.
        """
        if not _is_int(pull_request_number):
            return _err("invalid_parameter", "pull_request_number must be an integer.", "pull_request_number")
        handoff = self._handoff(pull_request_number)
        if handoff is None:
            return _err(
                "handoff_not_found",
                "No pull request handoff is recorded for pull request %d; record it first." % pull_request_number,
                "pull_request_number",
            )
        if not isinstance(revision, str) or not SHA_RE.match(revision):
            return _err(
                "invalid_revision",
                "revision must be a 40-character lowercase hexadecimal commit SHA.",
                "revision",
            )
        if revision != handoff.head_revision:
            return _err(
                "revision_not_handoff_head",
                "revision does not match the current head of pull request %d; current_head_revision is %s."
                % (pull_request_number, handoff.head_revision),
                "revision",
            )
        if handoff.pull_request_state != "open":
            return _err(
                "handoff_not_open",
                "Pull request %d is '%s'; only an open handoff can be tested."
                % (pull_request_number, handoff.pull_request_state),
                "pull_request_number",
            )
        workflow, error = self._resolve_workflow(workflow_id)
        if error is not None:
            return error
        started, error = self._start_instant(started_at, handoff.recorded_at)
        if error is not None:
            return error
        candidate = self._new_run(handoff, workflow, revision, started, 1, None)
        candidate = TestRun(**candidate.model_dump())
        self.config.runs[candidate.run_id] = candidate
        self._append_event(
            "run",
            candidate.run_id,
            "run_dispatched",
            "dispatched %s on %s" % (workflow.name, revision),
            {},
            {"status": "in_progress", "run_attempt": 1, "revision": revision},
            at=candidate.recorded_at,
        )
        return self._run_public(candidate)

    @tool
    def complete_test_run(
        self,
        run_id: str,
        conclusion: str,
        output_text: str,
        exit_status: Optional[int] = None,
        passed_count: Optional[int] = None,
        failed_count: Optional[int] = None,
        skipped_count: Optional[int] = None,
        failing_tests: Optional[List[dict]] = None,
        completed_at: Optional[str] = None,
    ) -> dict:
        """Record the runner's terminal facts for one in-progress run and freeze the record.

        Stores the exit status, conclusion, reporter counts, failing test names and full output,
        derives total_count, output_line_count and duration_ms, and sets status completed. After
        this call every field of the run is fixed; a mistaken binding is retired with
        void_test_run instead.

        Args:
            run_id: In-progress run from dispatch_test_run or rerun_test_run.
            conclusion: One of success, failure, timed_out, action_required, neutral, skipped;
                'cancelled' is refused here (use cancel_test_run).
            output_text: Full captured stdout/stderr; non-empty output is required for a run to
                cover a revision. Stored up to the last 4000 lines.
            exit_status: Exit code of the test command: 0, 1, 124, 130, 137 or 2-5; null only for
                timed_out without a code.
            passed_count: Passing test count from the JUnit reporter summary.
            failed_count: Failing test count; must be 0 for success and at least 1 for failure.
            skipped_count: Skipped test count; pass, fail and skip must be supplied together.
            failing_tests: Ordered list of {suite, name, message} objects; empty on success.
            completed_at: ISO 8601 instant the runner finished, with offset; defaults to the
                console clock and may not precede started_at or exceed it.

        Returns:
            dict: the frozen run record with counts, failing_tests, output_line_count,
            duration_ms and covers_release_suite; an error naming the inconsistent pair when the
            conclusion contradicts the counts or exit status.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("invalid_parameter", "run_id must be a non-empty string.", "run_id")
        run = self.config.runs.get(run_id)
        if run is None:
            return _err("run_not_found", "No test run is recorded with id %s." % run_id, "run_id")
        if run.standing == "voided":
            return _err(
                "run_voided",
                "Run %s is voided; dispatch a fresh run instead of completing it." % run_id,
                "run_id",
            )
        if run.status == "completed":
            return _err(
                "run_already_completed",
                "Run %s is already completed with conclusion %s; its record is frozen."
                % (run_id, run.conclusion),
                "run_id",
            )
        if not isinstance(conclusion, str) or conclusion not in CONCLUSIONS:
            return _err(
                "invalid_conclusion",
                "conclusion must be one of %s." % ", ".join(CONCLUSIONS),
                "conclusion",
            )
        if conclusion == "cancelled":
            return _err(
                "use_cancel_instead",
                "conclusion 'cancelled' is recorded with cancel_test_run, not complete_test_run.",
                "conclusion",
            )
        if not isinstance(output_text, str):
            return _err("invalid_parameter", "output_text must be a string.", "output_text")
        if exit_status is not None:
            if not _is_int(exit_status):
                return _err("invalid_parameter", "exit_status must be an integer or null.", "exit_status")
            if exit_status not in (0, 1, 2, 3, 4, 5, 124, 130, 137):
                return _err(
                    "invalid_exit_status",
                    "exit_status must be one of 0, 1, 2, 3, 4, 5, 124, 130, 137.",
                    "exit_status",
                )
        counts = (passed_count, failed_count, skipped_count)
        for field_name, value in zip(("passed_count", "failed_count", "skipped_count"), counts):
            if value is None:
                continue
            if not _is_int(value) or value < 0:
                return _err(
                    "invalid_parameter",
                    "%s must be an integer >= 0 or null." % field_name,
                    field_name,
                )
        provided_counts = [value for value in counts if value is not None]
        if provided_counts and len(provided_counts) != 3:
            return _err(
                "inconsistent_counts",
                "passed_count, failed_count and skipped_count must be supplied together or all be null.",
                "failed_count",
            )
        parsed_tests: List[FailingTest] = []
        if failing_tests is not None:
            if not isinstance(failing_tests, list):
                return _err(
                    "invalid_parameter",
                    "failing_tests must be a list of {suite, name, message} objects.",
                    "failing_tests",
                )
            for index, item in enumerate(failing_tests):
                if not isinstance(item, dict):
                    return _err(
                        "invalid_parameter",
                        "failing_tests[%d] must be an object with suite, name and message." % index,
                        "failing_tests",
                    )
                values = {}
                for key in ("suite", "name", "message"):
                    value = item.get(key, "")
                    if value is None:
                        value = ""
                    if not isinstance(value, str):
                        return _err(
                            "invalid_parameter",
                            "failing_tests[%d].%s must be a string." % (index, key),
                            "failing_tests",
                        )
                    values[key] = value
                parsed_tests.append(FailingTest(**values))
        named_failures = [test for test in parsed_tests if test.name.strip()]
        now = self._now()
        if completed_at is None:
            completed = now
        else:
            completed = _parse_instant(completed_at)
            if completed is None:
                return _err(
                    "invalid_completed_at",
                    "completed_at must be an ISO 8601 instant with an offset, e.g. 2026-07-20T11:52:00-04:00.",
                    "completed_at",
                )
            if completed > now:
                return _err(
                    "invalid_completed_at",
                    "completed_at may not be later than the console clock %s." % self._now_str(),
                    "completed_at",
                )
            if completed < _instant_key(run.started_at):
                return _err(
                    "invalid_completed_at",
                    "completed_at may not precede started_at %s." % run.started_at,
                    "completed_at",
                )
        duration_ms = int((completed - _instant_key(run.started_at)).total_seconds() * 1000)
        workflow = self._workflow(run.workflow_id)
        timeout_minutes = workflow.timeout_minutes if workflow is not None else 30
        failure_count = 0 if failed_count is None else failed_count
        pass_count = 0 if passed_count is None else passed_count
        if conclusion == "success":
            if exit_status != 0 or failure_count != 0 or parsed_tests:
                return _err(
                    "inconsistent_conclusion",
                    "conclusion 'success' requires exit_status 0, failed_count 0 and no failing tests; "
                    "received exit_status %s, failed_count %s and %d failing test entries."
                    % (exit_status, failed_count, len(parsed_tests)),
                    "conclusion",
                )
        elif conclusion == "failure":
            if exit_status is None or exit_status == 0:
                return _err(
                    "inconsistent_conclusion",
                    "conclusion 'failure' requires a non-zero exit_status; received exit_status %s."
                    % exit_status,
                    "conclusion",
                )
            if failure_count < 1 or not named_failures:
                return _err(
                    "inconsistent_conclusion",
                    "conclusion 'failure' requires failed_count >= 1 and at least one named failing test; "
                    "received failed_count %s and %d named failing tests."
                    % (failed_count, len(named_failures)),
                    "conclusion",
                )
        elif conclusion == "timed_out":
            if exit_status is not None and exit_status not in (124, 137):
                return _err(
                    "inconsistent_conclusion",
                    "conclusion 'timed_out' accepts exit_status 124, 137 or null; received %s." % exit_status,
                    "exit_status",
                )
            required_ms = timeout_minutes * 60 * 1000
            if duration_ms < required_ms:
                return _err(
                    "inconsistent_conclusion",
                    "conclusion 'timed_out' requires a duration of at least the workflow timeout (%d minutes = %d ms); "
                    "received duration_ms %d." % (timeout_minutes, required_ms, duration_ms),
                    "completed_at",
                )
        else:
            if failure_count != 0 or parsed_tests:
                return _err(
                    "inconsistent_conclusion",
                    "conclusion '%s' requires failed_count null or 0 and no failing test names; "
                    "received failed_count %s and %d failing test entries."
                    % (conclusion, failed_count, len(parsed_tests)),
                    "conclusion",
                )
            if exit_status == 0 and pass_count > 0:
                return _err(
                    "inconsistent_conclusion",
                    "conclusion '%s' with exit_status 0 and passed_count %d describes a pass; "
                    "record conclusion 'success' for a passing run." % (conclusion, pass_count),
                    "conclusion",
                )
        total_count = None if not provided_counts else (passed_count + failed_count + skipped_count)
        stored_output = output_text
        truncated = False
        line_count = _count_output_lines(stored_output)
        if line_count > OUTPUT_LINE_CAP:
            lines = stored_output.split("\n")
            if lines and lines[-1] == "":
                lines = lines[:-1]
            stored_output = "\n".join(lines[-OUTPUT_LINE_CAP:])
            truncated = True
            line_count = _count_output_lines(stored_output)
        candidate = TestRun(
            **run.model_dump(),
        )
        candidate.status = "completed"
        candidate.conclusion = conclusion
        candidate.exit_status = exit_status
        candidate.passed_count = passed_count
        candidate.failed_count = failed_count
        candidate.skipped_count = skipped_count
        candidate.total_count = total_count
        candidate.failing_tests = parsed_tests
        candidate.output_text = stored_output
        candidate.output_line_count = line_count
        candidate.output_truncated = truncated
        candidate.completed_at = _fmt_instant(completed)
        candidate.duration_ms = duration_ms
        candidate = TestRun(**candidate.model_dump())
        self.config.runs[run_id] = candidate
        self._append_event(
            "run",
            run_id,
            "run_completed",
            "runner reported conclusion %s" % conclusion,
            {"status": run.status, "conclusion": None},
            {
                "status": "completed",
                "conclusion": conclusion,
                "exit_status": exit_status,
                "total_count": total_count,
            },
            at=candidate.completed_at,
        )
        return self._run_public(candidate)

    @tool
    def cancel_test_run(
        self,
        run_id: str,
        reason: str,
        exit_status: Optional[int] = None,
    ) -> dict:
        """End a queued or in-progress run the operator stopped.

        Sets conclusion cancelled with null counts, keeps the record readable, and it can never
        cover a revision. Use this before voiding, or when a newer head made the run pointless.

        Args:
            run_id: In-progress run from dispatch_test_run or rerun_test_run.
            reason: Why the run is being stopped, e.g. 'branch head moved to a newer commit';
                stored on the event trail.
            exit_status: 130 when the runner recorded SIGINT, otherwise omit; any other value is
                refused.

        Returns:
            dict: the cancelled run record with conclusion, completed_at, duration_ms and
            covers_release_suite false; an error when the run is already completed or voided.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("invalid_parameter", "run_id must be a non-empty string.", "run_id")
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_parameter", "reason must be a non-empty string.", "reason")
        run = self.config.runs.get(run_id)
        if run is None:
            return _err("run_not_found", "No test run is recorded with id %s." % run_id, "run_id")
        if run.standing == "voided":
            return _err(
                "run_voided",
                "Run %s is voided; it cannot be cancelled." % run_id,
                "run_id",
            )
        if run.status == "completed":
            return _err(
                "run_already_completed",
                "Run %s is already completed with conclusion %s; void it with void_test_run instead of cancelling."
                % (run_id, run.conclusion),
                "run_id",
            )
        if exit_status is not None:
            if not _is_int(exit_status) or exit_status != 130:
                return _err(
                    "invalid_exit_status",
                    "exit_status may only be 130 (SIGINT) when cancelling a run, or omitted.",
                    "exit_status",
                )
        now = self._now()
        duration_ms = int((now - _instant_key(run.started_at)).total_seconds() * 1000)
        candidate = TestRun(**run.model_dump())
        candidate.status = "completed"
        candidate.conclusion = "cancelled"
        candidate.exit_status = exit_status
        candidate.passed_count = None
        candidate.failed_count = None
        candidate.skipped_count = None
        candidate.total_count = None
        candidate.failing_tests = []
        candidate.completed_at = _fmt_instant(now)
        candidate.duration_ms = duration_ms
        candidate = TestRun(**candidate.model_dump())
        self.config.runs[run_id] = candidate
        self._append_event(
            "run",
            run_id,
            "run_cancelled",
            reason,
            {"status": run.status, "conclusion": None},
            {"status": "completed", "conclusion": "cancelled"},
            at=candidate.completed_at,
        )
        return self._run_public(candidate)

    @tool
    def rerun_test_run(self, run_id: str, started_at: Optional[str] = None) -> dict:
        """Create a fresh attempt for a failed, cancelled, timed-out or voided run.

        Allocates a new run record on the same revision and workflow as the predecessor, with
        run_attempt incremented and rerun_of_run_id set; the predecessor is untouched and stays
        readable for comparison. Use dispatch_test_run instead when the head revision moved.

        Args:
            run_id: Completed failed, cancelled, timed-out, neutral or voided run to rerun.
            started_at: ISO 8601 instant for the new attempt, with offset; defaults to the console
                clock and may not precede the predecessor's completed_at or exceed the clock.

        Returns:
            dict: the new in-progress run record plus a predecessor summary (run_id, conclusion,
            standing, completed_at); an error for an in-progress predecessor, a passing one or a
            closed handoff.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("invalid_parameter", "run_id must be a non-empty string.", "run_id")
        predecessor = self.config.runs.get(run_id)
        if predecessor is None:
            return _err("run_not_found", "No test run is recorded with id %s." % run_id, "run_id")
        if predecessor.status != "completed":
            return _err(
                "run_in_progress",
                "Run %s is still %s; complete or cancel it before rerunning."
                % (run_id, predecessor.status),
                "run_id",
            )
        if predecessor.standing == "valid":
            if predecessor.conclusion == "success":
                return _err(
                    "predecessor_passed",
                    "Run %s concluded success; dispatch a fresh run if you need to test a newer revision."
                    % run_id,
                    "run_id",
                )
            if predecessor.conclusion not in ("failure", "timed_out", "cancelled", "neutral"):
                return _err(
                    "predecessor_not_rerunnable",
                    "Run %s concluded %s; only failure, timed_out, cancelled, neutral or voided runs can be rerun."
                    % (run_id, predecessor.conclusion),
                    "run_id",
                )
        handoff = self._handoff(predecessor.pull_request_number)
        if handoff is None:
            return _err(
                "handoff_not_found",
                "No pull request handoff is recorded for pull request %d." % predecessor.pull_request_number,
                "pull_request_number",
            )
        if handoff.pull_request_state != "open":
            return _err(
                "handoff_not_open",
                "Pull request %d is '%s'; only an open handoff can be rerun."
                % (handoff.pull_request_number, handoff.pull_request_state),
                "pull_request_number",
            )
        workflow = self._workflow(predecessor.workflow_id)
        if workflow is None:
            return _err(
                "workflow_not_available",
                "Workflow %d of run %s is no longer in the catalogue."
                % (predecessor.workflow_id, run_id),
                "run_id",
            )
        started, error = self._start_instant(started_at, predecessor.completed_at)
        if error is not None:
            return error
        candidate = self._new_run(
            handoff,
            workflow,
            predecessor.revision,
            started,
            predecessor.run_attempt + 1,
            predecessor.run_id,
        )
        candidate = TestRun(**candidate.model_dump())
        self.config.runs[candidate.run_id] = candidate
        self._append_event(
            "run",
            candidate.run_id,
            "run_rerun_created",
            "rerun of %s" % predecessor.run_id,
            {},
            {
                "status": "in_progress",
                "run_attempt": candidate.run_attempt,
                "rerun_of_run_id": predecessor.run_id,
            },
            at=candidate.recorded_at,
        )
        payload = self._run_public(candidate)
        payload["predecessor"] = {
            "run_id": predecessor.run_id,
            "conclusion": predecessor.conclusion,
            "standing": predecessor.standing,
            "completed_at": predecessor.completed_at,
        }
        return payload

    @tool
    def void_test_run(self, run_id: str, reason_code: str, note: str) -> dict:
        """Retire a completed run whose binding or provenance is wrong.

        Sets standing voided with a closed reason code, note, voided_at and voided_by. The
        binding, counts, failing tests and output stay readable but the run never counts as
        coverage again, including for the revision it exercised. Recovery is a new record from
        rerun_test_run or dispatch_test_run; a completed run is never re-keyed.

        Args:
            run_id: Completed run to retire, from get_test_run or list_test_runs.
            reason_code: One of wrong_revision, wrong_workflow, duplicate_dispatch,
                environment_fault, operator_stop.
            note: Operator's explanation of the fault; stored on the record and event trail.

        Returns:
            dict: the voided run record with standing, void_reason_code, void_note, voided_at,
            voided_by and covers_release_suite false; an error when the run is still in progress
            or already voided.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("invalid_parameter", "run_id must be a non-empty string.", "run_id")
        if not isinstance(reason_code, str) or reason_code not in VOID_REASON_CODES:
            return _err(
                "invalid_void_reason",
                "reason_code must be one of %s." % ", ".join(VOID_REASON_CODES),
                "reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _err("invalid_parameter", "note must be a non-empty string.", "note")
        run = self.config.runs.get(run_id)
        if run is None:
            return _err("run_not_found", "No test run is recorded with id %s." % run_id, "run_id")
        if run.status != "completed":
            return _err(
                "run_in_progress",
                "Run %s is still %s; cancel it before voiding." % (run_id, run.status),
                "run_id",
            )
        if run.standing == "voided":
            return _err(
                "run_already_voided",
                "Run %s is already voided with reason %s." % (run_id, run.void_reason_code),
                "run_id",
            )
        stamp = self._now_str()
        candidate = TestRun(**run.model_dump())
        candidate.standing = "voided"
        candidate.void_reason_code = reason_code
        candidate.void_note = note
        candidate.voided_at = stamp
        candidate.voided_by = OPERATOR
        candidate = TestRun(**candidate.model_dump())
        self.config.runs[run_id] = candidate
        self._append_event(
            "run",
            run_id,
            "run_voided",
            note,
            {"standing": "valid"},
            {"standing": "voided", "void_reason_code": reason_code},
            at=stamp,
        )
        return self._run_public(candidate)

    # -- readback and handoff -----------------------------------------------

    @tool
    def get_test_run(self, run_id: str) -> dict:
        """Full readback of one run, the reference the release coordinator's intake consumes.

        Returns the binding (revision, ref, workflow, pull request, issue reference and
        documentation version), lifecycle, exit status, counts, failing test names, captured
        output, timings, rerun lineage, standing and void reason, plus the derived
        covers_release_suite flag and this run's own event trail.

        Args:
            run_id: Run to read, from dispatch_test_run, list_test_runs or
                check_revision_test_standing.

        Returns:
            dict: the complete run record with failing_tests objects, output_text,
            output_line_count, covers_release_suite and events; an error with code run_not_found
            for an unknown id.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("invalid_parameter", "run_id must be a non-empty string.", "run_id")
        run = self.config.runs.get(run_id)
        if run is None:
            return _err("run_not_found", "No test run is recorded with id %s." % run_id, "run_id")
        payload = self._run_public(run)
        events = [event for event in self.config.events.values() if event.subject_type == "run" and event.subject_id == run_id]
        events.sort(key=lambda item: (_instant_key(item.at), item.event_id))
        payload["events"] = [
            {
                "event_id": event.event_id,
                "event": event.event,
                "at": event.at,
                "actor": event.actor,
                "reason": event.reason,
                "previous_values": dict(event.previous_values),
                "current_values": dict(event.current_values),
            }
            for event in events
        ]
        return payload

    @tool
    def list_test_runs(
        self,
        revision: Optional[str] = None,
        conclusion: Optional[str] = None,
        pull_request_number: Optional[int] = None,
        workflow_id: Optional[int] = None,
        standing: Optional[str] = None,
        status: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Discover runs by revision, conclusion, pull request, workflow, standing or status.

        All filters are optional and combined with AND; results are newest started_at first,
        then highest run_number. Use this to find the same run the release coordinator mirrors by
        revision and conclusion.

        Args:
            revision: 40-hex SHA matched against a run's exercised revision exactly.
            conclusion: One of success, failure, cancelled, timed_out, action_required, neutral,
                skipped.
            pull_request_number: Restrict to runs dispatched against this handoff.
            workflow_id: Restrict to runs of this workflow, e.g. 159038.
            standing: 'valid' or 'voided'.
            status: 'in_progress' or 'completed'.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, default 20, maximum 100.

        Returns:
            dict: items of compact run rows with counts, standing, covers_release_suite,
            started_at and completed_at, plus page, per_page and total; an empty items array when
            nothing matches.
        """
        if conclusion is not None and conclusion not in CONCLUSIONS:
            return _err(
                "invalid_parameter",
                "conclusion must be one of %s." % ", ".join(CONCLUSIONS),
                "conclusion",
            )
        if standing is not None and standing not in ("valid", "voided"):
            return _err("invalid_parameter", "standing must be one of valid, voided.", "standing")
        if status is not None and status not in RUN_STATUSES:
            return _err(
                "invalid_parameter",
                "status must be one of %s." % ", ".join(RUN_STATUSES),
                "status",
            )
        for field_name, value in (("pull_request_number", pull_request_number), ("workflow_id", workflow_id)):
            if value is not None and not _is_int(value):
                return _err("invalid_parameter", "%s must be an integer." % field_name, field_name)
        runs = list(self.config.runs.values())
        if revision is not None:
            runs = [run for run in runs if run.revision == revision]
        if conclusion is not None:
            runs = [run for run in runs if run.conclusion == conclusion]
        if pull_request_number is not None:
            runs = [run for run in runs if run.pull_request_number == pull_request_number]
        if workflow_id is not None:
            runs = [run for run in runs if run.workflow_id == workflow_id]
        if standing is not None:
            runs = [run for run in runs if run.standing == standing]
        if status is not None:
            runs = [run for run in runs if run.status == status]
        runs.sort(key=lambda run: (_instant_key(run.started_at), run.run_number), reverse=True)
        rows = [self._run_summary(run) for run in runs]
        error, envelope = self._paginate(rows, page, per_page, 20, 100)
        if error is not None:
            return error
        return envelope

    @tool
    def read_test_run_output(
        self,
        run_id: str,
        from_end: Optional[bool] = None,
        max_lines: Optional[int] = None,
    ) -> dict:
        """Bounded read of a run's captured log, echoing the run and total line count.

        Without from_end the read starts at line 1; with from_end true it returns the trailing
        lines. The response always reports the full output_line_count so a tail is never mistaken
        for the whole log.

        Args:
            run_id: Run whose log to read, from list_test_runs or get_test_run.
            from_end: When true return the trailing lines instead of the leading ones; defaults
                to false.
            max_lines: Maximum lines to return, default 200, between 1 and 2000.

        Returns:
            dict: run_id, revision, the selected lines, first_line_number, last_line_number,
            output_line_count, output_truncated and partial; an error with code
            output_not_available when the run has no captured output yet.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _err("invalid_parameter", "run_id must be a non-empty string.", "run_id")
        if from_end is not None and not isinstance(from_end, bool):
            return _err("invalid_parameter", "from_end must be true or false.", "from_end")
        limit = 200 if max_lines is None else max_lines
        if not _is_int(limit) or limit < 1 or limit > 2000:
            return _err(
                "invalid_parameter",
                "max_lines must be an integer between 1 and 2000.",
                "max_lines",
            )
        run = self.config.runs.get(run_id)
        if run is None:
            return _err("run_not_found", "No test run is recorded with id %s." % run_id, "run_id")
        if not run.output_text:
            return _err(
                "output_not_available",
                "Run %s has no captured output yet." % run_id,
                "run_id",
            )
        lines = run.output_text.split("\n")
        if lines and lines[-1] == "":
            lines = lines[:-1]
        total = len(lines)
        tail = bool(from_end)
        if tail:
            selected = lines[-limit:]
        else:
            selected = lines[:limit]
        first_number = (total - len(selected) + 1) if tail else 1
        last_number = first_number + len(selected) - 1 if selected else 0
        return {
            "run_id": run.run_id,
            "revision": run.revision,
            "from_end": tail,
            "max_lines": limit,
            "output_line_count": total,
            "output_truncated": run.output_truncated,
            "returned_line_count": len(selected),
            "first_line_number": first_number if selected else None,
            "last_line_number": last_number if selected else None,
            "partial": len(selected) < total,
            "lines": selected,
        }

    @tool
    def check_revision_test_standing(
        self, revision: str, pull_request_number: Optional[int] = None
    ) -> dict:
        """Report whether a revision is covered by a passing full-suite run on the current head.

        Pure recomputation that never mutates a run. A revision is covered only by a run that is
        standing valid, completed with conclusion success, on a workflow required for release,
        whose revision equals the handoff's current head, with non-empty captured output; the
        latest such run by completed_at is named passing_run_id. Confirm this before handing a
        run reference onward.

        Args:
            revision: 40-hex commit SHA to evaluate, e.g. the handoff's current head_revision.
            pull_request_number: Handoff to judge the revision against; omit for a revision-only
                standing.

        Returns:
            dict: revision, pull_request_number, is_current_head, current_head_revision, covered,
            passing_run_id, latest_run_id, run_count, ordered blocking_reasons and compact run
            summaries; an error for a malformed revision or an unknown pull request number.
        """
        if not isinstance(revision, str) or not SHA_RE.match(revision):
            return _err(
                "invalid_revision",
                "revision must be a 40-character lowercase hexadecimal commit SHA.",
                "revision",
            )
        handoff = None
        if pull_request_number is not None:
            if not _is_int(pull_request_number):
                return _err("invalid_parameter", "pull_request_number must be an integer.", "pull_request_number")
            handoff = self._handoff(pull_request_number)
            if handoff is None:
                return _err(
                    "handoff_not_found",
                    "No pull request handoff is recorded for pull request %d." % pull_request_number,
                    "pull_request_number",
                )
        else:
            candidates = sorted(
                [
                    item
                    for item in self.config.handoffs.values()
                    if item.head_revision == revision
                    or any(entry.revision == revision for entry in item.head_history)
                ],
                key=lambda item: item.pull_request_number,
            )
            if candidates:
                current = [item for item in candidates if item.head_revision == revision]
                handoff = current[0] if current else candidates[0]
        runs = self._runs_for_revision(revision, pull_request_number)
        reasons: List[str] = []
        passing_run_id = None
        covered = False
        if handoff is None:
            reasons.append("no_handoff")
        passing = [run for run in runs if self._covers(run, handoff)]
        if passing:
            passing.sort(key=lambda run: (_instant_key(run.completed_at), run.run_number), reverse=True)
            passing_run_id = passing[0].run_id
            covered = True
        else:
            completed_valid = [run for run in runs if run.standing == "valid" and run.status == "completed"]
            if not runs:
                reasons.append("no_run_for_revision")
            else:
                if not completed_valid:
                    reasons.append("no_completed_run")
                if any(run.conclusion == "failure" for run in completed_valid):
                    reasons.append("run_failed")
                if any(run.conclusion == "cancelled" for run in completed_valid):
                    reasons.append("run_cancelled")
                if any(run.conclusion == "timed_out" for run in completed_valid):
                    reasons.append("run_timed_out")
                if all(run.standing == "voided" for run in runs):
                    reasons.append("run_voided")
                successful = [run for run in completed_valid if run.conclusion == "success"]
                if successful:
                    full = [run for run in successful if run.workflow_required_for_release]
                    if not full:
                        reasons.append("not_full_suite")
                    elif not any(run.output_text for run in full):
                        reasons.append("output_missing")
            if handoff is not None and handoff.head_revision != revision:
                reasons.append("revision_not_current_head")
        ordered = [reason for reason in BLOCKING_REASONS if reason in reasons]
        latest = runs[0] if runs else None
        return {
            "revision": revision,
            "pull_request_number": handoff.pull_request_number if handoff is not None else pull_request_number,
            "is_current_head": bool(handoff is not None and handoff.head_revision == revision),
            "current_head_revision": handoff.head_revision if handoff is not None else None,
            "covered": covered,
            "passing_run_id": passing_run_id,
            "latest_run_id": latest.run_id if latest is not None else None,
            "run_count": len(runs),
            "blocking_reasons": ordered,
            "runs": [
                {
                    "run_id": run.run_id,
                    "workflow_id": run.workflow_id,
                    "workflow_name": run.workflow_name,
                    "run_attempt": run.run_attempt,
                    "status": run.status,
                    "conclusion": run.conclusion,
                    "exit_status": run.exit_status,
                    "passed_count": run.passed_count,
                    "failed_count": run.failed_count,
                    "skipped_count": run.skipped_count,
                    "standing": run.standing,
                    "covers_release_suite": self._covers(run, handoff),
                    "completed_at": run.completed_at,
                }
                for run in runs
            ],
        }

    @tool
    def list_test_run_events(
        self,
        subject_type: Optional[str] = None,
        subject_id: Optional[str] = None,
        event: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Read the append-only trail of dispatches, completions, reruns, voids and corrections.

        Rows are newest first and each carries previous_values and current_values so a replaced
        head, issue reference or standing stays visible.

        Args:
            subject_type: 'handoff' or 'run'.
            subject_id: pull_request_number as a string for handoffs, or a run_id such as
                'run_0000000001'.
            event: One of handoff_recorded, handoff_head_moved, handoff_corrected,
                run_dispatched, run_completed, run_cancelled, run_rerun_created, run_voided.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, default 50, maximum 200.

        Returns:
            dict: items of event rows with at, actor, reason, previous_values and current_values,
            plus page, per_page and total; an empty items array when nothing matches.
        """
        if subject_type is not None and subject_type not in ("handoff", "run"):
            return _err("invalid_parameter", "subject_type must be one of handoff, run.", "subject_type")
        if event is not None and event not in EVENT_NAMES:
            return _err(
                "invalid_parameter",
                "event must be one of %s." % ", ".join(EVENT_NAMES),
                "event",
            )
        if subject_id is not None and not isinstance(subject_id, str):
            return _err("invalid_parameter", "subject_id must be a string.", "subject_id")
        events = list(self.config.events.values())
        if subject_type is not None:
            events = [item for item in events if item.subject_type == subject_type]
        if subject_id is not None:
            events = [item for item in events if item.subject_id == subject_id]
        if event is not None:
            events = [item for item in events if item.event == event]
        events.sort(key=lambda item: (_instant_key(item.at), item.event_id), reverse=True)
        rows = [
            {
                "event_id": item.event_id,
                "subject_type": item.subject_type,
                "subject_id": item.subject_id,
                "event": item.event,
                "at": item.at,
                "actor": item.actor,
                "reason": item.reason,
                "previous_values": dict(item.previous_values),
                "current_values": dict(item.current_values),
            }
            for item in events
        ]
        error, envelope = self._paginate(rows, page, per_page, 50, 200)
        if error is not None:
            return error
        return envelope


TOOL_CLASS = TestBench
