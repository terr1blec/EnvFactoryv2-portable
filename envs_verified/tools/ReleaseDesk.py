"""ReleaseDesk: the Trellis 2.4.0 release coordinator's desk at Arborline Software."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is stdlib on 3.9+
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]


SHA_RE = re.compile(r"^[0-9a-f]{40}$")
ISSUE_RE = re.compile(r"^#[0-9]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SECTION_RE = re.compile(r"^#{2,3}[ \t]+(.+?)[ \t]*$")

CATALOG_VERDICTS: List[str] = ["approve", "request_changes", "comment"]
CATALOG_RUN_CONCLUSIONS: List[str] = [
    "success",
    "failure",
    "cancelled",
    "timed_out",
    "neutral",
    "skipped",
    "action_required",
    "stale",
    "startup_failure",
]
CATALOG_BLOCKING: List[str] = [
    "no_standing_approve",
    "approve_names_other_revision",
    "changes_requested_on_revision",
    "verdict_dismissed",
    "no_passing_run",
    "run_names_other_revision",
    "run_failed",
    "head_moved",
    "candidate_not_assembled",
]
CATALOG_DEFERRAL: List[str] = [
    "evidence_not_covering_head_revision",
    "failing_test_run",
    "approval_missing_or_dismissed",
    "approval_superseded",
    "target_date_slipped",
    "scope_change",
]
CATALOG_WITHDRAWAL: List[str] = [
    "superseded_by_version",
    "regression_found",
    "evidence_invalid",
    "version_pulled",
]
CATALOG_SUPERSEDE: List[str] = [
    "followup_commit",
    "second_report_fix",
    "rebase",
    "force_push",
]
CATALOG_SECTIONS: List[str] = [
    "Added",
    "Changed",
    "Deprecated",
    "Removed",
    "Fixed",
    "Security",
]
CATALOG_SUBJECT_TYPES: List[str] = [
    "review_verdict",
    "test_run",
    "candidate",
    "notes",
    "release",
]

EventFields = Dict[str, Union[str, int, bool, List[str], None]]


def _error(code: str, message: str, field: Optional[str] = None, **extra: Union[str, int, bool, List[str], None]) -> dict:
    payload: Dict[str, Union[str, int, bool, List[str], None]] = {
        "code": code,
        "message": message,
    }
    if field is not None:
        payload["field"] = field
    for key, value in extra.items():
        payload[key] = value
    return {"error": payload}


def _is_sha(value: str) -> bool:
    return isinstance(value, str) and SHA_RE.match(value) is not None


def _is_issue_ref(value: str) -> bool:
    return isinstance(value, str) and ISSUE_RE.match(value) is not None


def _parse_instant(value: str, field: str = "timestamp") -> datetime:
    """Parse an ISO 8601 instant into an aware datetime (naive input is read as UTC)."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO 8601 instant such as 2026-07-20T15:02:00Z")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} must be an ISO 8601 instant such as 2026-07-20T15:02:00Z")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _check_calendar_date(value: str, field: str) -> str:
    if not isinstance(value, str) or DATE_RE.match(value) is None:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date, e.g. 2026-07-24")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a real calendar date, e.g. 2026-07-24")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date, e.g. 2026-07-24")
    return value


def _check_body(body: str) -> Optional[str]:
    if not isinstance(body, str) or not body.strip():
        return "body must be a non-empty Markdown string"
    headings = 0
    for line in body.splitlines():
        match = SECTION_RE.match(line.strip())
        if match is None:
            continue
        name = match.group(1).strip()
        if name not in CATALOG_SECTIONS:
            return "body section headings must be one of " + ", ".join(CATALOG_SECTIONS)
        headings += 1
    if headings == 0:
        return "body must use at least one section heading such as '## Fixed'"
    return None


def _check_issue_list(fixed_issues: List[str]) -> Optional[str]:
    if not isinstance(fixed_issues, list):
        return "fixed_issues must be a list of issue references such as ['#412']"
    seen: List[str] = []
    for ref in fixed_issues:
        if not _is_issue_ref(ref):
            return "issue references must look like #412"
        if ref in seen:
            return f"issue reference {ref} is listed twice"
        seen.append(ref)
    return None


class ReleasePlan(BaseModel):
    application: str = Field(default="Trellis", description="Application the release ships.")
    version: str = Field(default="2.4.0", description="Primary planned version.")
    tag_name: str = Field(default="v2.4.0", description="Tag the primary published release carries.")
    planned_release_date: str = Field(default="2026-07-24", description="Target America/Detroit calendar date; descriptive only.")
    default_branch: str = Field(default="main", description="Branch the fix work merges into.")
    previous_version: str = Field(default="2.3.1", description="Released version the reported defect affects.")
    client_library: str = Field(default="trellis-client", description="Versioned client library documented per release.")
    followup_version: str = Field(default="2.4.1", description="Follow-up PATCH version, creatable once 2.4.0 is published or withdrawn.")
    followup_tag_name: str = Field(default="v2.4.1", description="Tag the follow-up release carries.")


class VerdictRef(BaseModel):
    record_id: str
    review_id: str
    reviewer: str
    pull_request_number: int
    submitted_at: str


class CoverageRunRef(BaseModel):
    record_id: str
    run_id: str
    workflow: str
    exit_status: int
    conclusion: str
    passed_count: int
    failed_count: int
    skipped_count: int
    completed_at: str


class PinnedRun(BaseModel):
    record_id: str
    run_id: str
    workflow: str
    exit_status: int
    conclusion: str
    passed_count: int
    failed_count: int
    skipped_count: int
    failing_tests: List[str] = Field(default_factory=list)
    output_text: str
    completed_at: str


class RevisionCoverage(BaseModel):
    version: str
    revision: str
    head_revision: Optional[str] = None
    candidate_id: Optional[str] = None
    candidate_state: Optional[str] = None
    approve_verdict: Optional[VerdictRef] = None
    passing_run: Optional[CoverageRunRef] = None
    approve_revision: Optional[str] = None
    passing_run_revision: Optional[str] = None
    covered: bool = False
    blocking_reasons: List[str] = Field(default_factory=list)


class ReviewVerdictRecord(BaseModel):
    record_id: str
    pull_request_number: int
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    verdict: Literal["approve", "request_changes", "comment"]
    reviewer: str
    pull_request_author: str
    submitted_at: str
    review_id: str
    standing: bool = True
    retired_reason: Optional[str] = None
    retired_at: Optional[str] = None
    recorded_at: str
    recorded_by: str


class TestRunRecord(BaseModel):
    record_id: str
    run_id: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    workflow: str
    exit_status: int
    conclusion: Literal[
        "success",
        "failure",
        "cancelled",
        "timed_out",
        "neutral",
        "skipped",
        "action_required",
        "stale",
        "startup_failure",
    ]
    passed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    failing_tests: List[str] = Field(default_factory=list)
    output_text: str
    started_at: str
    completed_at: str
    recorded_at: str
    recorded_by: str


class ReleaseCandidate(BaseModel):
    candidate_id: str
    version: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    head_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    planned_release_date: str
    state: Literal["assembled", "deferred", "superseded", "published"]
    approve_verdict_record_id: Optional[str] = None
    test_run_record_id: Optional[str] = None
    notes_number: Optional[int] = None
    state_reason_code: Optional[str] = None
    state_note: Optional[str] = None
    state_changed_at: str
    created_at: str
    created_by: str
    published_release_id: Optional[str] = None


class NotesCorrection(BaseModel):
    at: str
    reason: Optional[str] = None
    previous_title: str
    previous_body: str
    previous_fixed_issues: List[str] = Field(default_factory=list)


class ReleaseNotesVersion(BaseModel):
    notes_number: int = Field(ge=1)
    version: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    title: str
    body: str
    fixed_issues: List[str] = Field(default_factory=list)
    state: Literal["draft", "published", "withdrawn", "discarded"] = "draft"
    created_at: str
    updated_at: str
    published_at: Optional[str] = None
    discarded_at: Optional[str] = None
    discard_reason: Optional[str] = None
    corrections: List[NotesCorrection] = Field(default_factory=list)


class Release(BaseModel):
    release_id: str
    version: str
    tag_name: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    name: str
    body: str
    notes_number: int
    fixed_issues: List[str] = Field(default_factory=list)
    approve_verdict: VerdictRef
    test_run: PinnedRun
    published_at: str
    state: Literal["published", "withdrawn"] = "published"
    withdrawal_reason_code: Optional[str] = None
    withdrawal_note: Optional[str] = None
    withdrawn_at: Optional[str] = None
    superseded_by_version: Optional[str] = None


class ReleaseEvent(BaseModel):
    event_id: int = Field(ge=1)
    subject_type: Literal["review_verdict", "test_run", "candidate", "notes", "release"]
    subject_id: str
    event: str
    at: str
    actor: str
    reason: Optional[str] = None
    previous: Optional[EventFields] = None
    current: Optional[EventFields] = None


class ReleaseDeskState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Operator clock (America/Detroit, UTC-4 on 20 July 2026).")
    time_zone: str = Field(default="America/Detroit", description="Scope time zone named by the workflow.")
    operator_login: str = Field(default="release-coordinator", description="Signed-in release coordinator.")
    operator_name: str = Field(default="Arborline release coordinator", description="Display name of the signed-in coordinator.")
    release_plan: ReleasePlan = Field(default_factory=ReleasePlan)
    verdict_seq: int = Field(default=0, ge=0)
    run_seq: int = Field(default=0, ge=0)
    candidate_seq: int = Field(default=0, ge=0)
    notes_seq: int = Field(default=0, ge=0)
    release_seq: int = Field(default=0, ge=0)
    event_seq: int = Field(default=0, ge=0)
    review_verdicts: Dict[str, ReviewVerdictRecord] = Field(default_factory=dict)
    test_runs: Dict[str, TestRunRecord] = Field(default_factory=dict)
    candidates: Dict[str, ReleaseCandidate] = Field(default_factory=dict)
    notes_versions: Dict[str, ReleaseNotesVersion] = Field(default_factory=dict)
    releases: Dict[str, Release] = Field(default_factory=dict)
    events: Dict[str, ReleaseEvent] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/review_verdicts", "/test_runs", "/candidates", "/notes_versions", "/releases"],
    "advance": ["/review_verdicts", "/test_runs"],
    "protected": [
        "/release_plan",
        "/current_time",
        "/time_zone",
        "/operator_login",
        "/operator_name",
        "/events",
        "/verdict_seq",
        "/run_seq",
        "/candidate_seq",
        "/notes_seq",
        "/release_seq",
        "/event_seq",
    ],
    "collections": {
        "/review_verdicts": {"key": "record_id", "counter": "/verdict_seq", "counter_prefix": "rv_"},
        "/test_runs": {"key": "record_id", "counter": "/run_seq", "counter_prefix": "tr_"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants a Seed or Advance edit may not break."""
    verdicts = after.get("review_verdicts") or {}
    runs = after.get("test_runs") or {}
    candidates = after.get("candidates") or {}
    notes = after.get("notes_versions") or {}
    releases = after.get("releases") or {}

    for cand_id, cand in candidates.items():
        approve_id = cand.get("approve_verdict_record_id")
        if approve_id is not None:
            verdict = verdicts.get(approve_id)
            if verdict is None:
                raise ValueError(f"candidate {cand_id} field approve_verdict_record_id: no review verdict {approve_id}")
            if verdict.get("revision") != cand.get("revision"):
                raise ValueError(
                    f"candidate {cand_id} field revision: pinned approve {approve_id} names {verdict.get('revision')}, "
                    f"expected {cand.get('revision')}"
                )
        run_id = cand.get("test_run_record_id")
        if run_id is not None:
            run = runs.get(run_id)
            if run is None:
                raise ValueError(f"candidate {cand_id} field test_run_record_id: no test run {run_id}")
            if run.get("revision") != cand.get("revision"):
                raise ValueError(
                    f"candidate {cand_id} field revision: pinned run {run_id} names {run.get('revision')}, "
                    f"expected {cand.get('revision')}"
                )
        published_id = cand.get("published_release_id")
        if published_id is not None and published_id not in releases:
            raise ValueError(f"candidate {cand_id} field published_release_id: no release {published_id}")

    for release_id, release in releases.items():
        key = str(release.get("notes_number"))
        note = notes.get(key)
        if note is None:
            raise ValueError(f"release {release_id} field notes_number: no notes version {key}")
        if note.get("revision") != release.get("revision"):
            raise ValueError(
                f"release {release_id} field revision: notes version {key} names {note.get('revision')}, "
                f"expected {release.get('revision')}"
            )
        if note.get("version") != release.get("version"):
            raise ValueError(f"release {release_id} field version: notes version {key} is for {note.get('version')}")

    for release_id, old in (before.get("releases") or {}).items():
        new = releases.get(release_id)
        if new is None:
            raise ValueError(f"release {release_id}: a committed release record cannot be removed")
        for field_name in ("version", "tag_name", "revision", "notes_number", "published_at"):
            if new.get(field_name) != old.get(field_name):
                raise ValueError(
                    f"release {release_id} field {field_name}: committed value {old.get(field_name)!r} cannot change "
                    f"to {new.get(field_name)!r}"
                )
        if old.get("state") == "withdrawn" and new.get("state") != "withdrawn":
            raise ValueError(f"release {release_id} field state: a withdrawn release cannot return to {new.get('state')!r}")

    for verdict_id, old in (before.get("review_verdicts") or {}).items():
        new = verdicts.get(verdict_id)
        if new is None:
            raise ValueError(f"review verdict {verdict_id}: a recorded verdict cannot be removed")
        if old.get("standing") is False and new.get("standing") is True:
            raise ValueError(f"review verdict {verdict_id} field standing: a retired verdict cannot return to standing")
        if old.get("revision") != new.get("revision"):
            raise ValueError(
                f"review verdict {verdict_id} field revision: recorded value {old.get('revision')} cannot change to "
                f"{new.get('revision')}; retire it and record the corrected review"
            )

    for cand_id, old in (before.get("candidates") or {}).items():
        new = candidates.get(cand_id)
        if new is None:
            raise ValueError(f"candidate {cand_id}: a recorded candidate cannot be removed")
        if old.get("state") == "published" and new.get("state") != "published":
            raise ValueError(f"candidate {cand_id} field state: a published candidate cannot become {new.get('state')!r}")


class ReleaseDesk:
    """The Trellis release coordinator's desk."""

    def __init__(self, config: dict):
        self.config = ReleaseDeskState(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _local_iso(self, moment: datetime) -> str:
        if ZoneInfo is not None:
            try:
                return moment.astimezone(ZoneInfo(self.config.time_zone)).isoformat()
            except Exception:  # pragma: no cover - no tzdata available
                pass
        # last resort when the platform has no tz database
        return moment.astimezone(timezone(timedelta(hours=-4))).isoformat()

    def _add_event(
        self,
        subject_type: Literal["review_verdict", "test_run", "candidate", "notes", "release"],
        subject_id: str,
        event: str,
        reason: Optional[str] = None,
        previous: Optional[EventFields] = None,
        current: Optional[EventFields] = None,
    ) -> ReleaseEvent:
        event_id = self._alloc_event_id()
        record = ReleaseEvent(
            event_id=event_id,
            subject_type=subject_type,
            subject_id=subject_id,
            event=event,
            at=self._now(),
            actor=self.config.operator_login,
            reason=reason,
            previous=previous,
            current=current,
        )
        self.config.events[str(event_id)] = record
        return record

    def _alloc_event_id(self) -> int:
        number = self.config.event_seq
        while True:
            number += 1
            if str(number) not in self.config.events:
                self.config.event_seq = number
                return number

    def _alloc_verdict_id(self) -> str:
        number = self.config.verdict_seq
        while True:
            number += 1
            record_id = f"rv_{number}"
            if record_id not in self.config.review_verdicts:
                self.config.verdict_seq = number
                return record_id

    def _alloc_run_id(self) -> str:
        number = self.config.run_seq
        while True:
            number += 1
            record_id = f"tr_{number}"
            if record_id not in self.config.test_runs:
                self.config.run_seq = number
                return record_id

    def _alloc_candidate_id(self) -> str:
        number = self.config.candidate_seq
        while True:
            number += 1
            candidate_id = f"cand_{number}"
            if candidate_id not in self.config.candidates:
                self.config.candidate_seq = number
                return candidate_id

    def _alloc_release_id(self) -> str:
        number = self.config.release_seq
        while True:
            number += 1
            release_id = f"rel_{number}"
            if release_id not in self.config.releases:
                self.config.release_seq = number
                return release_id

    def _alloc_notes_number(self) -> int:
        number = self.config.notes_seq
        while True:
            number += 1
            if str(number) not in self.config.notes_versions:
                self.config.notes_seq = number
                return number

    def _verdict_key(self, verdict: ReviewVerdictRecord) -> Tuple[datetime, datetime, str]:
        return (_parse_instant(verdict.submitted_at), _parse_instant(verdict.recorded_at), verdict.record_id)

    def _run_key(self, run: TestRunRecord) -> Tuple[datetime, datetime, str]:
        return (_parse_instant(run.completed_at), _parse_instant(run.recorded_at), run.record_id)

    def _latest_verdict_for(self, revision: str) -> Optional[ReviewVerdictRecord]:
        records = [v for v in self.config.review_verdicts.values() if v.revision == revision]
        if not records:
            return None
        records.sort(key=self._verdict_key)
        return records[-1]

    def _governing_run(self, revision: str) -> Optional[TestRunRecord]:
        records = [r for r in self.config.test_runs.values() if r.revision == revision]
        if not records:
            return None
        records.sort(key=self._run_key)
        return records[-1]

    def _candidate_for_version(self, version: str) -> Optional[ReleaseCandidate]:
        found = [c for c in self.config.candidates.values() if c.version == version]
        if not found:
            return None
        found.sort(key=lambda c: c.candidate_id)
        return found[0]

    def _primary_closed(self, candidate: ReleaseCandidate) -> bool:
        """True once the primary candidate is published or its release is withdrawn."""
        if candidate.state == "published":
            return True
        return any(
            release.version == candidate.version and release.state == "withdrawn"
            for release in self.config.releases.values()
        )

    def _notes_for(self, notes_number: int) -> Optional[ReleaseNotesVersion]:
        return self.config.notes_versions.get(str(notes_number))

    def _build_coverage(self, revision: str, version: str, include_candidate: bool = True) -> RevisionCoverage:
        coverage = RevisionCoverage(version=version, revision=revision)
        reasons: List[str] = []

        latest_approve: Optional[ReviewVerdictRecord] = None
        latest_changes: Optional[ReviewVerdictRecord] = None
        for verdict in self.config.review_verdicts.values():
            if verdict.revision != revision or not verdict.standing:
                continue
            if verdict.verdict == "approve":
                if latest_approve is None or self._verdict_key(verdict) > self._verdict_key(latest_approve):
                    latest_approve = verdict
            elif verdict.verdict == "request_changes":
                if latest_changes is None or self._verdict_key(verdict) > self._verdict_key(latest_changes):
                    latest_changes = verdict

        changes_win = latest_changes is not None and (
            latest_approve is None or self._verdict_key(latest_changes) > self._verdict_key(latest_approve)
        )
        if changes_win:
            reasons.append("changes_requested_on_revision")
        elif latest_approve is not None:
            coverage.approve_verdict = VerdictRef(
                record_id=latest_approve.record_id,
                review_id=latest_approve.review_id,
                reviewer=latest_approve.reviewer,
                pull_request_number=latest_approve.pull_request_number,
                submitted_at=latest_approve.submitted_at,
            )
        else:
            reasons.append("no_standing_approve")
            latest_any = self._latest_verdict_for(revision)
            if (
                latest_any is not None
                and latest_any.verdict == "approve"
                and not latest_any.standing
                and latest_any.retired_reason == "dismissed"
            ):
                reasons.append("verdict_dismissed")

        other_approves = [
            v for v in self.config.review_verdicts.values() if v.standing and v.verdict == "approve" and v.revision != revision
        ]
        if other_approves:
            other_approves.sort(key=self._verdict_key)
            coverage.approve_revision = other_approves[-1].revision
            if coverage.approve_verdict is None:
                reasons.append("approve_names_other_revision")

        run = self._governing_run(revision)
        if run is None:
            reasons.append("no_passing_run")
        elif run.exit_status == 0 and run.conclusion == "success":
            coverage.passing_run = CoverageRunRef(
                record_id=run.record_id,
                run_id=run.run_id,
                workflow=run.workflow,
                exit_status=run.exit_status,
                conclusion=run.conclusion,
                passed_count=run.passed_count,
                failed_count=run.failed_count,
                skipped_count=run.skipped_count,
                completed_at=run.completed_at,
            )
        else:
            reasons.append("run_failed")

        other_runs = [
            r
            for r in self.config.test_runs.values()
            if r.revision != revision and r.exit_status == 0 and r.conclusion == "success"
        ]
        if other_runs:
            other_runs.sort(key=self._run_key)
            coverage.passing_run_revision = other_runs[-1].revision
            if coverage.passing_run is None:
                reasons.append("run_names_other_revision")

        candidate = self._candidate_for_version(version)
        if candidate is not None:
            coverage.candidate_id = candidate.candidate_id
            coverage.candidate_state = candidate.state
            coverage.head_revision = candidate.head_revision
            if include_candidate:
                if candidate.revision != candidate.head_revision:
                    reasons.append("head_moved")
                if candidate.state != "assembled":
                    reasons.append("candidate_not_assembled")

        coverage.blocking_reasons = [reason for reason in CATALOG_BLOCKING if reason in reasons]
        coverage.covered = not coverage.blocking_reasons
        return coverage

    def _pin(self, candidate: ReleaseCandidate, coverage: RevisionCoverage) -> None:
        candidate.approve_verdict_record_id = coverage.approve_verdict.record_id if coverage.approve_verdict else None
        candidate.test_run_record_id = coverage.passing_run.record_id if coverage.passing_run else None

    def _refresh_notes_revision(self, candidate: ReleaseCandidate, revision: str) -> None:
        if candidate.notes_number is None:
            return
        notes = self._notes_for(candidate.notes_number)
        if notes is not None and notes.state == "draft":
            notes.revision = revision
            notes.updated_at = self._now()

    def _notes_public(self, notes: ReleaseNotesVersion) -> dict:
        payload = notes.model_dump()
        release = None
        for record in self.config.releases.values():
            if record.notes_number == notes.notes_number and record.version == notes.version:
                release = record
                break
        payload["release_id"] = release.release_id if release is not None else None
        return payload

    def _candidate_events(self, candidate_id: str) -> List[dict]:
        rows = [e for e in self.config.events.values() if e.subject_type == "candidate" and e.subject_id == candidate_id]
        rows.sort(key=lambda e: e.event_id)
        return [row.model_dump() for row in rows]

    # === TOOLS ===

    @tool
    def get_release_reference_data(self) -> dict:
        """Read the Trellis 2.4.0 release plan, closed catalogs, operator and local clock.

        Returns:
            The release plan (version 2.4.0, tag v2.4.0, planned date 2026-07-24, branch main,
            previous version 2.3.1), every closed catalog a write validates against, the signed-in
            coordinator, and the current instant in America/Detroit.
        """
        plan = self.config.release_plan
        return {
            "release_plan": plan.model_dump(),
            "catalogs": {
                "versions": [plan.version, plan.followup_version],
                "verdicts": list(CATALOG_VERDICTS),
                "run_conclusions": list(CATALOG_RUN_CONCLUSIONS),
                "coverage_blocking_reasons": list(CATALOG_BLOCKING),
                "deferral_reason_codes": list(CATALOG_DEFERRAL),
                "withdrawal_reason_codes": list(CATALOG_WITHDRAWAL),
                "superseding_reason_codes": list(CATALOG_SUPERSEDE),
                "notes_sections": list(CATALOG_SECTIONS),
                "issue_reference_pattern": "^#[0-9]+$",
            },
            "operator": {
                "login": self.config.operator_login,
                "name": self.config.operator_name,
            },
            "current_time": self._now(),
            "current_time_local": self._local_iso(self._now_dt()),
            "time_zone": self.config.time_zone,
        }

    @tool
    def list_review_verdicts(
        self,
        pull_request_number: Optional[int] = None,
        revision: Optional[str] = None,
        standing: Optional[bool] = None,
    ) -> dict:
        """List recorded ReviewGate verdicts, newest submitted first.

        Args:
            pull_request_number: Only verdicts submitted on this pull request, e.g. 118.
            revision: Only verdicts naming exactly this 40-character lowercase hex commit SHA.
            standing: True for verdicts that still cover their revision, False for retired ones.

        Returns:
            {verdicts: [...], count} with each record's revision, verdict, reviewer, standing flag
            and retirement fields; an empty list when nothing matches.
        """
        if pull_request_number is not None and (
            isinstance(pull_request_number, bool) or not isinstance(pull_request_number, int)
        ):
            return _error("invalid_argument", "pull_request_number must be an integer", "pull_request_number")
        if revision is not None and not _is_sha(revision):
            return _error(
                "invalid_revision", "revision must be a 40-character lowercase hex commit SHA", "revision"
            )
        if standing is not None and not isinstance(standing, bool):
            return _error("invalid_argument", "standing must be true or false", "standing")

        records = list(self.config.review_verdicts.values())
        if pull_request_number is not None:
            records = [r for r in records if r.pull_request_number == pull_request_number]
        if revision is not None:
            records = [r for r in records if r.revision == revision]
        if standing is not None:
            records = [r for r in records if r.standing == standing]
        records.sort(key=self._verdict_key, reverse=True)
        return {"verdicts": [r.model_dump() for r in records], "count": len(records)}

    @tool
    def record_review_verdict(
        self,
        pull_request_number: int,
        revision: str,
        verdict: Literal["approve", "request_changes", "comment"],
        reviewer: str,
        pull_request_author: str,
        submitted_at: str,
        review_id: str,
    ) -> dict:
        """Record the ReviewGate verdict the coordinator read back for one pull request revision.

        Only a standing approve naming an exact 40-hex revision authorizes that revision; a later
        verdict on the same pull request naming a different revision retires the earlier one.

        Args:
            pull_request_number: RepoBench pull request the review was submitted on, e.g. 118.
            revision: Full 40-character lowercase hex commit SHA the review's commit_id named.
            verdict: One of approve, request_changes, comment.
            reviewer: Reviewer login; must differ from pull_request_author for an approve.
            pull_request_author: Author login of the pull request.
            submitted_at: ISO 8601 instant, e.g. 2026-07-20T15:02:00Z; not later than now.
            review_id: Opaque ReviewGate review id; re-recording it identically is a no-op.

        Returns:
            {verdict: {...}, retired: [record ids]} with the stored record id, standing flag and the
            verdicts retired as superseded_by_review.
        """
        if isinstance(pull_request_number, bool) or not isinstance(pull_request_number, int):
            return _error("invalid_argument", "pull_request_number must be an integer", "pull_request_number")
        if not isinstance(revision, str) or not _is_sha(revision):
            return _error(
                "invalid_revision", "revision must be a 40-character lowercase hex commit SHA", "revision"
            )
        if not isinstance(verdict, str) or verdict not in CATALOG_VERDICTS:
            return _error(
                "invalid_verdict", "verdict must be one of " + ", ".join(CATALOG_VERDICTS), "verdict"
            )
        for name, value in (("reviewer", reviewer), ("pull_request_author", pull_request_author)):
            if not isinstance(value, str) or not value.strip():
                return _error("invalid_argument", f"{name} must be a non-empty login string", name)
        if not isinstance(review_id, str) or not review_id.strip():
            return _error("invalid_argument", "review_id must be a non-empty string", "review_id")
        try:
            submitted = _parse_instant(submitted_at, "submitted_at")
        except ValueError as exc:
            return _error("invalid_timestamp", str(exc), "submitted_at")
        if submitted > self._now_dt():
            return _error(
                "future_timestamp", "submitted_at cannot be later than the current time", "submitted_at"
            )
        if verdict == "approve" and reviewer.strip() == pull_request_author.strip():
            return _error("self_approval", "reviewer cannot approve their own pull request", "reviewer")

        for existing in self.config.review_verdicts.values():
            if existing.review_id != review_id:
                continue
            same = (
                existing.pull_request_number == pull_request_number
                and existing.revision == revision
                and existing.verdict == verdict
                and existing.reviewer == reviewer
                and existing.pull_request_author == pull_request_author
                and _parse_instant(existing.submitted_at) == submitted
            )
            if same:
                return {"verdict": existing.model_dump(), "retired": []}
            return _error(
                "review_id_conflict",
                f"review {review_id} is already recorded for revision {existing.revision}; retire that record and "
                "record the corrected review instead",
                "review_id",
                recorded_revision=existing.revision,
            )

        now = self._now()
        retired: List[str] = []
        for existing in self.config.review_verdicts.values():
            if not existing.standing:
                continue
            if existing.pull_request_number != pull_request_number:
                continue
            if existing.revision == revision:
                continue
            existing.standing = False
            existing.retired_reason = "superseded_by_review"
            existing.retired_at = now
            retired.append(existing.record_id)
            self._add_event(
                "review_verdict",
                existing.record_id,
                "retired",
                reason="superseded_by_review",
                previous={"standing": True, "revision": existing.revision},
                current={"standing": False, "retired_reason": "superseded_by_review"},
            )

        record = ReviewVerdictRecord(
            record_id=self._alloc_verdict_id(),
            pull_request_number=pull_request_number,
            revision=revision,
            verdict=verdict,
            reviewer=reviewer,
            pull_request_author=pull_request_author,
            submitted_at=submitted_at,
            review_id=review_id,
            standing=True,
            recorded_at=now,
            recorded_by=self.config.operator_login,
        )
        self.config.review_verdicts[record.record_id] = record
        self._add_event(
            "review_verdict",
            record.record_id,
            "recorded",
            reason=verdict,
            current={"revision": revision, "verdict": verdict, "standing": True},
        )
        return {"verdict": record.model_dump(), "retired": retired}

    @tool
    def retire_review_verdict(
        self,
        record_id: str,
        reason_code: Literal["dismissed", "withdrawn_by_operator"],
        note: Optional[str] = None,
    ) -> dict:
        """Retire a recorded verdict so it stops authorizing its revision.

        Use dismissed when the reviewer or upstream dismissed the approval, and
        withdrawn_by_operator when the coordinator mis-keyed the readback and will record it again.

        Args:
            record_id: Review verdict record id, e.g. "rv_1", from list_review_verdicts.
            reason_code: One of dismissed, withdrawn_by_operator.
            note: Short operator note stored as the event reason.

        Returns:
            {verdict: {...}} with standing false and the retirement reason and instant; an already
            retired record is returned unchanged.
        """
        if not isinstance(record_id, str) or not record_id.strip():
            return _error("invalid_argument", "record_id must be a non-empty string", "record_id")
        if reason_code not in ("dismissed", "withdrawn_by_operator"):
            return _error(
                "invalid_reason_code",
                "reason_code must be dismissed or withdrawn_by_operator",
                "reason_code",
            )
        record = self.config.review_verdicts.get(record_id)
        if record is None:
            return _error("unknown_verdict", "no review verdict record with that id", "record_id")
        if not record.standing:
            return {"verdict": record.model_dump()}
        record.standing = False
        record.retired_reason = reason_code
        record.retired_at = self._now()
        self._add_event(
            "review_verdict",
            record.record_id,
            "retired",
            reason=note if isinstance(note, str) and note.strip() else reason_code,
            previous={"standing": True},
            current={"standing": False, "retired_reason": reason_code},
        )
        return {"verdict": record.model_dump()}

    @tool
    def list_test_runs(self, revision: Optional[str] = None, conclusion: Optional[str] = None) -> dict:
        """List recorded TestBench runs, latest completed first.

        Args:
            revision: Only runs naming exactly this 40-character lowercase hex commit SHA.
            conclusion: Only runs with this conclusion: success, failure, cancelled, timed_out,
                neutral, skipped, action_required, stale or startup_failure.

        Returns:
            {runs: [...], count} with each run's record id, revision, counts, failing tests, full
            output and timestamps; an empty list when nothing matches.
        """
        if revision is not None and not _is_sha(revision):
            return _error(
                "invalid_revision", "revision must be a 40-character lowercase hex commit SHA", "revision"
            )
        if conclusion is not None and conclusion not in CATALOG_RUN_CONCLUSIONS:
            return _error(
                "invalid_conclusion",
                "conclusion must be one of " + ", ".join(CATALOG_RUN_CONCLUSIONS),
                "conclusion",
            )
        records = list(self.config.test_runs.values())
        if revision is not None:
            records = [r for r in records if r.revision == revision]
        if conclusion is not None:
            records = [r for r in records if r.conclusion == conclusion]
        records.sort(key=self._run_key, reverse=True)
        return {"runs": [r.model_dump() for r in records], "count": len(records)}

    @tool
    def record_test_run(
        self,
        run_id: str,
        revision: str,
        workflow: str,
        exit_status: int,
        conclusion: Literal[
            "success",
            "failure",
            "cancelled",
            "timed_out",
            "neutral",
            "skipped",
            "action_required",
            "stale",
            "startup_failure",
        ],
        passed_count: int,
        failed_count: int,
        skipped_count: int,
        failing_tests: List[str],
        output_text: str,
        started_at: str,
        completed_at: str,
    ) -> dict:
        """Record the TestBench run the coordinator read back, keyed to the revision it exercised.

        A run covers exactly its own revision; re-recording the same run_id replaces the standing
        record in place (prior values kept in the event timeline) so a mis-keyed readback is fixed
        without inventing a second run.

        Args:
            run_id: Opaque TestBench run id, e.g. "run-118-1"; re-recording it corrects the record.
            revision: Full 40-character lowercase hex commit SHA the run's head_sha named.
            workflow: Workflow that produced the run, e.g. "ci".
            exit_status: Process exit status; 0 means pass.
            conclusion: success, failure, cancelled, timed_out, neutral, skipped, action_required,
                stale or startup_failure.
            passed_count: Tests that passed, e.g. 412.
            failed_count: Tests that failed; must equal the length of failing_tests and be 0 when
                exit_status is 0.
            skipped_count: Tests skipped, e.g. 3.
            failing_tests: Test identifiers that failed; empty on a passing run.
            output_text: Full captured stdout/stderr, not a summary; must be non-empty.
            started_at: ISO 8601 instant the run started, not later than completed_at.
            completed_at: ISO 8601 instant the run finished, not later than the current time.

        Returns:
            {run: {...}, corrected: bool} with the stored record id, revision, counts, failing tests,
            output and timestamps.
        """
        if not isinstance(run_id, str) or not run_id.strip():
            return _error("invalid_argument", "run_id must be a non-empty string", "run_id")
        if not isinstance(revision, str) or not _is_sha(revision):
            return _error(
                "invalid_revision", "revision must be a 40-character lowercase hex commit SHA", "revision"
            )
        if not isinstance(workflow, str) or not workflow.strip():
            return _error("invalid_argument", "workflow must be a non-empty string", "workflow")
        if conclusion not in CATALOG_RUN_CONCLUSIONS:
            return _error(
                "invalid_conclusion",
                "conclusion must be one of " + ", ".join(CATALOG_RUN_CONCLUSIONS),
                "conclusion",
            )
        for name, value in (
            ("exit_status", exit_status),
            ("passed_count", passed_count),
            ("failed_count", failed_count),
            ("skipped_count", skipped_count),
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                return _error("invalid_argument", f"{name} must be an integer", name)
            if name != "exit_status" and value < 0:
                return _error("invalid_argument", f"{name} cannot be negative", name)
        if not isinstance(failing_tests, list) or any(not isinstance(t, str) for t in failing_tests):
            return _error(
                "invalid_argument", "failing_tests must be a list of test identifier strings", "failing_tests"
            )
        if not isinstance(output_text, str) or not output_text.strip():
            return _error("output_required", "output_text must be the captured run output, not empty", "output_text")
        try:
            started = _parse_instant(started_at, "started_at")
            completed = _parse_instant(completed_at, "completed_at")
        except ValueError as exc:
            return _error("invalid_timestamp", str(exc), "completed_at")
        if started > completed:
            return _error("invalid_timestamp", "started_at cannot be later than completed_at", "started_at")
        if completed > self._now_dt():
            return _error(
                "future_timestamp", "completed_at cannot be later than the current time", "completed_at"
            )
        if failed_count != len(failing_tests):
            return _error(
                "counts_inconsistent",
                "failed_count must equal the number of failing_tests",
                "failed_count",
                failing_test_count=len(failing_tests),
            )
        if exit_status == 0 and (failed_count > 0 or failing_tests):
            return _error(
                "counts_inconsistent",
                "a passing run must report failed_count 0 and no failing tests",
                "failed_count",
            )
        if conclusion == "success" and (failed_count > 0 or failing_tests):
            return _error(
                "counts_inconsistent",
                "a success conclusion must report failed_count 0 and no failing tests",
                "failed_count",
            )

        now = self._now()
        existing = None
        for record in self.config.test_runs.values():
            if record.run_id == run_id:
                existing = record
                break

        if existing is None:
            record = TestRunRecord(
                record_id=self._alloc_run_id(),
                run_id=run_id,
                revision=revision,
                workflow=workflow,
                exit_status=exit_status,
                conclusion=conclusion,
                passed_count=passed_count,
                failed_count=failed_count,
                skipped_count=skipped_count,
                failing_tests=list(failing_tests),
                output_text=output_text,
                started_at=started_at,
                completed_at=completed_at,
                recorded_at=now,
                recorded_by=self.config.operator_login,
            )
            self.config.test_runs[record.record_id] = record
            self._add_event(
                "test_run",
                record.record_id,
                "recorded",
                reason=run_id,
                current={"revision": revision, "conclusion": conclusion, "exit_status": exit_status},
            )
            return {"run": record.model_dump(), "corrected": False}

        previous: EventFields = {
            "revision": existing.revision,
            "exit_status": existing.exit_status,
            "conclusion": existing.conclusion,
            "passed_count": existing.passed_count,
            "failed_count": existing.failed_count,
            "skipped_count": existing.skipped_count,
            "failing_tests": list(existing.failing_tests),
        }
        existing.revision = revision
        existing.workflow = workflow
        existing.exit_status = exit_status
        existing.conclusion = conclusion
        existing.passed_count = passed_count
        existing.failed_count = failed_count
        existing.skipped_count = skipped_count
        existing.failing_tests = list(failing_tests)
        existing.output_text = output_text
        existing.started_at = started_at
        existing.completed_at = completed_at
        existing.recorded_at = now
        existing.recorded_by = self.config.operator_login
        self._add_event(
            "test_run",
            existing.record_id,
            "corrected",
            reason=f"run {run_id} re-recorded from the TestBench readback",
            previous=previous,
            current={
                "revision": existing.revision,
                "exit_status": existing.exit_status,
                "conclusion": existing.conclusion,
                "passed_count": existing.passed_count,
                "failed_count": existing.failed_count,
                "skipped_count": existing.skipped_count,
            },
        )
        return {"run": existing.model_dump(), "corrected": True}

    @tool
    def check_revision_coverage(self, revision: str, version: str = "2.4.0") -> dict:
        """Judge whether one revision is covered by a standing approve plus a passing run.

        Consult this before assembling, before reopening and before publishing: a revision is
        covered only when a standing approve names it, the governing run on it passed, and (with a
        candidate for the selected version) it is still that candidate's recorded head revision.

        Args:
            revision: Full 40-character lowercase hex commit SHA to judge.
            version: Plan version whose candidate context is judged: "2.4.0" (default) or "2.4.1"
                once the follow-up candidate exists.

        Returns:
            {coverage: {...}} with the governing approve and passing run, the differing revisions,
            the covered flag and the ordered blocking_reasons.
        """
        if not isinstance(revision, str) or not _is_sha(revision):
            return _error(
                "invalid_revision", "revision must be a 40-character lowercase hex commit SHA", "revision"
            )
        plan = self.config.release_plan
        versions = [plan.version, plan.followup_version]
        if not isinstance(version, str) or version not in versions:
            return _error(
                "unknown_version",
                "version must be one of " + ", ".join(versions) + " from the release plan",
                "version",
            )
        coverage = self._build_coverage(revision, version, include_candidate=True)
        return {"coverage": coverage.model_dump()}

    @tool
    def create_release_candidate(
        self,
        version: str,
        revision: str,
        planned_release_date: str,
    ) -> dict:
        """Assemble a plan version's candidate from one revision whose approval and test run name it.

        The gate is evaluated at call time: a standing approve and a passing run must both name the
        revision. Publishing before the planned date is allowed; the date is descriptive. The
        follow-up version becomes creatable only after the primary candidate is published or its
        release withdrawn, so defer and correct stay reachable after the publish branch is consumed.

        Args:
            version: "2.4.0" (primary) or "2.4.1" (follow-up, only after 2.4.0 is published or
                withdrawn).
            revision: Full 40-character lowercase hex SHA the approve and the passing run both name.
            planned_release_date: Target YYYY-MM-DD calendar date, normally 2026-07-24.

        Returns:
            {candidate: {...}, coverage: {...}} with the candidate id, state assembled and the pinned
            approve verdict and test run record ids.
        """
        plan = self.config.release_plan
        versions = [plan.version, plan.followup_version]
        if not isinstance(version, str) or version not in versions:
            return _error(
                "unknown_version",
                "version must be one of " + ", ".join(versions) + " from the release plan",
                "version",
            )
        if version == plan.followup_version:
            primary = self._candidate_for_version(plan.version)
            if primary is None or not self._primary_closed(primary):
                return _error(
                    "followup_not_open",
                    f"{plan.followup_version} becomes creatable only after the {plan.version} candidate is "
                    "published or withdrawn",
                    "version",
                    primary_candidate_state=primary.state if primary is not None else None,
                )
        existing = self._candidate_for_version(version)
        if existing is not None:
            return _error(
                "candidate_exists",
                f"candidate {existing.candidate_id} already exists for {plan.version} in state {existing.state}",
                "version",
                candidate_id=existing.candidate_id,
                candidate_state=existing.state,
            )
        if not isinstance(revision, str) or not _is_sha(revision):
            return _error(
                "invalid_revision", "revision must be a 40-character lowercase hex commit SHA", "revision"
            )
        try:
            planned = _check_calendar_date(planned_release_date, "planned_release_date")
        except ValueError as exc:
            return _error("invalid_date", str(exc), "planned_release_date")

        coverage = self._build_coverage(revision, version, include_candidate=False)
        if not coverage.covered:
            code = coverage.blocking_reasons[0]
            return _error(
                code,
                "the approval and passing run do not both cover this revision",
                "revision",
                revision=revision,
                approve_revision=coverage.approve_revision,
                passing_run_revision=coverage.passing_run_revision,
                blocking_reasons=coverage.blocking_reasons,
            )

        now = self._now()
        candidate = ReleaseCandidate(
            candidate_id=self._alloc_candidate_id(),
            version=version,
            revision=revision,
            head_revision=revision,
            planned_release_date=planned,
            state="assembled",
            notes_number=None,
            state_changed_at=now,
            created_at=now,
            created_by=self.config.operator_login,
        )
        self._pin(candidate, coverage)
        self.config.candidates[candidate.candidate_id] = candidate
        self._add_event(
            "candidate",
            candidate.candidate_id,
            "assembled",
            reason=None,
            current={"state": "assembled", "revision": revision},
        )
        return {
            "candidate": candidate.model_dump(),
            "coverage": {
                "revision": revision,
                "covered": coverage.covered,
                "blocking_reasons": coverage.blocking_reasons,
            },
        }

    @tool
    def list_release_candidates(self, state: Optional[str] = None, version: Optional[str] = None) -> dict:
        """List release candidates, newest created first.

        Args:
            state: Only candidates in this state: assembled, deferred, superseded or published.
            version: Only candidates for this plan version: "2.4.0" or "2.4.1".

        Returns:
            {candidates: [...], count} with each candidate's revision, head revision, pinned evidence
            record ids, notes number and state; an empty list when no candidate exists yet.
        """
        if state is not None and state not in ("assembled", "deferred", "superseded", "published"):
            return _error(
                "invalid_state",
                "state must be assembled, deferred, superseded or published",
                "state",
            )
        plan = self.config.release_plan
        if version is not None and version not in (plan.version, plan.followup_version):
            return _error(
                "unknown_version",
                "version must be one of " + ", ".join([plan.version, plan.followup_version]),
                "version",
            )
        records = list(self.config.candidates.values())
        if state is not None:
            records = [c for c in records if c.state == state]
        if version is not None:
            records = [c for c in records if c.version == version]
        records.sort(key=lambda c: (_parse_instant(c.created_at), c.candidate_id), reverse=True)
        return {"candidates": [c.model_dump() for c in records], "count": len(records)}

    @tool
    def get_release_candidate(self, candidate_id: str) -> dict:
        """Read one candidate with its pinned evidence, live notes draft and freshly recomputed coverage.

        Args:
            candidate_id: Candidate id, e.g. "cand_1", from create_release_candidate or
                list_release_candidates.

        Returns:
            {candidate, approve_verdict, test_run, notes_draft, coverage, events}: the candidate, its
            pinned verdict and run expanded, the live draft (null when none), current coverage and its
            event timeline oldest first.
        """
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            return _error("invalid_argument", "candidate_id must be a non-empty string", "candidate_id")
        candidate = self.config.candidates.get(candidate_id)
        if candidate is None:
            return _error("unknown_candidate", "no release candidate with that id", "candidate_id")
        verdict = None
        if candidate.approve_verdict_record_id is not None:
            record = self.config.review_verdicts.get(candidate.approve_verdict_record_id)
            if record is not None:
                verdict = record.model_dump()
        run = None
        if candidate.test_run_record_id is not None:
            record_run = self.config.test_runs.get(candidate.test_run_record_id)
            if record_run is not None:
                run = record_run.model_dump()
        notes = None
        if candidate.notes_number is not None:
            notes_record = self._notes_for(candidate.notes_number)
            if notes_record is not None and notes_record.state != "discarded":
                notes = self._notes_public(notes_record)
        coverage = self._build_coverage(candidate.revision, candidate.version, include_candidate=True)
        return {
            "candidate": candidate.model_dump(),
            "approve_verdict": verdict,
            "test_run": run,
            "notes_draft": notes,
            "coverage": coverage.model_dump(),
            "events": self._candidate_events(candidate.candidate_id),
        }

    @tool
    def correct_release_candidate(
        self,
        candidate_id: str,
        reason: str,
        revision: Optional[str] = None,
        planned_release_date: Optional[str] = None,
    ) -> dict:
        """Correct a mis-keyed candidate revision or planned date and re-run the coverage gate.

        Prior values are kept in the event timeline. If the resulting revision is not covered by a
        standing approve plus a passing run, the candidate becomes deferred rather than assembled.

        Args:
            candidate_id: Candidate to correct, e.g. "cand_1".
            reason: Why the correction is needed; stored as the event reason and in state_note when
                the correction defers the candidate.
            revision: Corrected full 40-character lowercase hex SHA; omit to keep the stored one.
            planned_release_date: Corrected YYYY-MM-DD calendar date; omit to keep the stored one.

        Returns:
            {candidate, coverage, previous}: the corrected candidate, the coverage recomputed for its
            revision, and the values it replaced.
        """
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            return _error("invalid_argument", "candidate_id must be a non-empty string", "candidate_id")
        candidate = self.config.candidates.get(candidate_id)
        if candidate is None:
            return _error("unknown_candidate", "no release candidate with that id", "candidate_id")
        if candidate.state == "published":
            return _error(
                "already_published",
                "a published candidate cannot be corrected; withdraw the release instead",
                "candidate_id",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_argument", "reason must explain the correction", "reason")

        # Validate the whole request before the first write so a refusal leaves state untouched.
        new_revision = candidate.revision
        new_planned = candidate.planned_release_date
        if revision is not None:
            if not isinstance(revision, str) or not _is_sha(revision):
                return _error(
                    "invalid_revision", "revision must be a 40-character lowercase hex commit SHA", "revision"
                )
            new_revision = revision
        if planned_release_date is not None:
            try:
                new_planned = _check_calendar_date(planned_release_date, "planned_release_date")
            except ValueError as exc:
                return _error("invalid_date", str(exc), "planned_release_date")
        if new_revision == candidate.revision and new_planned == candidate.planned_release_date:
            return _error(
                "no_change",
                "supply a revision or planned_release_date that differs from the stored value",
                "revision",
            )

        previous: EventFields = {}
        if new_revision != candidate.revision:
            previous["revision"] = candidate.revision
            candidate.revision = new_revision
        if new_planned != candidate.planned_release_date:
            previous["planned_release_date"] = candidate.planned_release_date
            candidate.planned_release_date = new_planned

        coverage = self._build_coverage(candidate.revision, candidate.version, include_candidate=False)
        now = self._now()
        candidate.state_changed_at = now
        if coverage.covered and candidate.revision == candidate.head_revision:
            candidate.state = "assembled"
            candidate.state_reason_code = None
            candidate.state_note = None
            self._pin(candidate, coverage)
            self._refresh_notes_revision(candidate, candidate.revision)
            event_name = "corrected"
        else:
            candidate.state = "deferred"
            if candidate.revision != candidate.head_revision:
                candidate.state_reason_code = "evidence_not_covering_head_revision"
            else:
                candidate.state_reason_code = "evidence_not_covering_revision"
            candidate.state_note = reason
            self._pin(candidate, coverage)
            self._refresh_notes_revision(candidate, candidate.revision)
            event_name = "corrected"
        self._add_event(
            "candidate",
            candidate.candidate_id,
            event_name,
            reason=reason,
            previous=previous,
            current={"state": candidate.state, "revision": candidate.revision},
        )
        return {
            "candidate": candidate.model_dump(),
            "coverage": coverage.model_dump(),
            "previous": previous,
        }

    @tool
    def record_superseding_revision(
        self,
        candidate_id: str,
        new_revision: str,
        reason_code: Literal["followup_commit", "second_report_fix", "rebase", "force_push"],
        note: Optional[str] = None,
    ) -> dict:
        """Record that the fix branch head moved past the approved revision, superseding the candidate.

        The candidate becomes superseded and publishes nothing; the earlier approval and run stay
        readable as history. Fresh evidence on the new head plus reopen_release_candidate is the only
        way back.

        Args:
            candidate_id: Candidate whose branch head moved, e.g. "cand_1".
            new_revision: New branch or pull request head as a full 40-character lowercase hex SHA.
            reason_code: One of followup_commit, second_report_fix, rebase, force_push.
            note: Short operator note stored as state_note and event reason.

        Returns:
            {candidate, coverage}: the superseded candidate and the coverage recomputed for the new
            head revision.
        """
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            return _error("invalid_argument", "candidate_id must be a non-empty string", "candidate_id")
        candidate = self.config.candidates.get(candidate_id)
        if candidate is None:
            return _error("unknown_candidate", "no release candidate with that id", "candidate_id")
        if candidate.state == "published":
            return _error(
                "already_published",
                "a published candidate cannot be superseded; withdraw the release instead",
                "candidate_id",
            )
        if not isinstance(new_revision, str) or not _is_sha(new_revision):
            return _error(
                "invalid_revision", "new_revision must be a 40-character lowercase hex commit SHA", "new_revision"
            )
        if reason_code not in CATALOG_SUPERSEDE:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of " + ", ".join(CATALOG_SUPERSEDE),
                "reason_code",
            )
        if new_revision == candidate.head_revision:
            return _error(
                "revision_unchanged", "new_revision equals the recorded head revision", "new_revision"
            )

        previous: EventFields = {
            "head_revision": candidate.head_revision,
            "state": candidate.state,
            "revision": candidate.revision,
        }
        candidate.head_revision = new_revision
        candidate.state = "superseded"
        candidate.state_reason_code = reason_code
        candidate.state_note = note if isinstance(note, str) and note.strip() else None
        candidate.state_changed_at = self._now()
        self._add_event(
            "candidate",
            candidate.candidate_id,
            "superseded",
            reason=reason_code,
            previous=previous,
            current={"state": "superseded", "head_revision": new_revision},
        )
        coverage = self._build_coverage(new_revision, candidate.version, include_candidate=True)
        return {"candidate": candidate.model_dump(), "coverage": coverage.model_dump()}

    @tool
    def defer_release(
        self,
        candidate_id: str,
        reason_code: Literal[
            "evidence_not_covering_head_revision",
            "failing_test_run",
            "approval_missing_or_dismissed",
            "approval_superseded",
            "target_date_slipped",
            "scope_change",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Hold 2.4.0 back so nothing is published while evidence is missing or failing.

        Publishes nothing; every recorded verdict, run and the notes draft stay readable for a later
        reopen_release_candidate.

        Args:
            candidate_id: Candidate to hold back, e.g. "cand_1".
            reason_code: One of evidence_not_covering_head_revision, failing_test_run,
                approval_missing_or_dismissed, approval_superseded, target_date_slipped, scope_change.
            note: Short operator note explaining the hold, stored as state_note.

        Returns:
            {candidate, coverage}: the deferred candidate and the current blocking reasons for its
            revision.
        """
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            return _error("invalid_argument", "candidate_id must be a non-empty string", "candidate_id")
        candidate = self.config.candidates.get(candidate_id)
        if candidate is None:
            return _error("unknown_candidate", "no release candidate with that id", "candidate_id")
        if candidate.state == "published":
            return _error(
                "already_published",
                "a published release cannot be deferred; withdraw it instead",
                "candidate_id",
            )
        if candidate.state == "superseded":
            return _error(
                "superseded_candidate",
                "a superseded candidate is already held back; use reopen_release_candidate once fresh evidence covers the head",
                "candidate_id",
            )
        if reason_code not in CATALOG_DEFERRAL:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of " + ", ".join(CATALOG_DEFERRAL),
                "reason_code",
            )
        previous: EventFields = {"state": candidate.state, "state_reason_code": candidate.state_reason_code}
        candidate.state = "deferred"
        candidate.state_reason_code = reason_code
        candidate.state_note = note if isinstance(note, str) and note.strip() else None
        candidate.state_changed_at = self._now()
        self._add_event(
            "candidate",
            candidate.candidate_id,
            "deferred",
            reason=reason_code,
            previous=previous,
            current={"state": "deferred", "state_reason_code": reason_code},
        )
        coverage = self._build_coverage(candidate.revision, candidate.version, include_candidate=True)
        return {"candidate": candidate.model_dump(), "coverage": coverage.model_dump()}

    @tool
    def reopen_release_candidate(self, candidate_id: str, reason: str) -> dict:
        """Return a deferred or superseded candidate to assembled once fresh evidence covers its head.

        Coverage is recomputed on the recorded head revision; when it is not covered the candidate
        stays deferred and the blocking reasons are returned instead.

        Args:
            candidate_id: Deferred or superseded candidate to reopen, e.g. "cand_1".
            reason: Why the candidate is being reopened; stored as the event reason.

        Returns:
            {candidate, coverage, reopened}: the candidate, coverage of its head revision and whether
            it returned to assembled.
        """
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            return _error("invalid_argument", "candidate_id must be a non-empty string", "candidate_id")
        candidate = self.config.candidates.get(candidate_id)
        if candidate is None:
            return _error("unknown_candidate", "no release candidate with that id", "candidate_id")
        if candidate.state == "published":
            return _error(
                "already_published", "candidate is already published", "candidate_id"
            )
        if candidate.state == "assembled":
            return _error("not_reopenable", "candidate is already assembled", "candidate_id")
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_argument", "reason must explain the reopen", "reason")

        coverage = self._build_coverage(candidate.head_revision, candidate.version, include_candidate=False)
        previous: EventFields = {"state": candidate.state, "revision": candidate.revision}
        now = self._now()
        candidate.state_changed_at = now
        if coverage.covered:
            candidate.state = "assembled"
            candidate.revision = candidate.head_revision
            candidate.state_reason_code = None
            candidate.state_note = None
            self._pin(candidate, coverage)
            self._refresh_notes_revision(candidate, candidate.revision)
            reopened = True
            event_name = "reopened"
        else:
            candidate.state = "deferred"
            candidate.state_reason_code = "evidence_not_covering_head_revision"
            candidate.state_note = reason
            reopened = False
            event_name = "reopen_refused"
        self._add_event(
            "candidate",
            candidate.candidate_id,
            event_name,
            reason=reason,
            previous=previous,
            current={
                "state": candidate.state,
                "revision": candidate.revision,
                "blocking_reasons": coverage.blocking_reasons,
            },
        )
        return {
            "candidate": candidate.model_dump(),
            "coverage": coverage.model_dump(),
            "reopened": reopened,
        }

    @tool
    def create_release_notes_draft(
        self,
        version: str,
        title: str,
        body: str,
        fixed_issues: List[str],
    ) -> dict:
        """Create the numbered notes draft for a plan version naming the issues it fixes.

        The draft is invisible to every published read until publish_release; the number is
        allocated monotonically and is never reused, even after a discard.

        Args:
            version: "2.4.0" or "2.4.1", a plan version that already has a candidate.
            title: Notes title, e.g. "Trellis 2.4.0".
            body: Markdown body using Added, Changed, Deprecated, Removed, Fixed or Security sections,
                e.g. "## Fixed\n* Month-end shift roster export no longer returns an empty CSV (#412)".
            fixed_issues: Issue references in the shared '#nnn' form, e.g. ["#412"]; at least one is
                required before publishing.

        Returns:
            {notes: {...}} with the allocated notes_number, the candidate revision, state draft and an
            empty corrections list.
        """
        plan = self.config.release_plan
        versions = [plan.version, plan.followup_version]
        if not isinstance(version, str) or version not in versions:
            return _error(
                "unknown_version",
                "version must be one of " + ", ".join(versions) + " from the release plan",
                "version",
            )
        candidate = self._candidate_for_version(version)
        if candidate is None:
            return _error(
                "no_candidate",
                f"assemble the {version} release candidate before writing its notes",
                "version",
            )
        if candidate.notes_number is not None:
            existing = self._notes_for(candidate.notes_number)
            if existing is not None and existing.state == "draft":
                return _error(
                    "live_draft_exists",
                    f"notes version {existing.notes_number} is already the live draft; update or discard it first",
                    "version",
                    notes_number=existing.notes_number,
                )
        if not isinstance(title, str) or not title.strip():
            return _error("invalid_argument", "title must be a non-empty string", "title")
        body_problem = _check_body(body)
        if body_problem is not None:
            return _error("invalid_body", body_problem, "body")
        issue_problem = _check_issue_list(fixed_issues)
        if issue_problem is not None:
            return _error("invalid_issue_reference", issue_problem, "fixed_issues")

        now = self._now()
        notes = ReleaseNotesVersion(
            notes_number=self._alloc_notes_number(),
            version=version,
            revision=candidate.revision,
            title=title,
            body=body,
            fixed_issues=list(fixed_issues),
            state="draft",
            created_at=now,
            updated_at=now,
        )
        self.config.notes_versions[str(notes.notes_number)] = notes
        candidate.notes_number = notes.notes_number
        self._add_event(
            "notes",
            str(notes.notes_number),
            "created",
            reason=None,
            current={"state": "draft", "revision": notes.revision, "fixed_issues": list(notes.fixed_issues)},
        )
        return {"notes": self._notes_public(notes)}

    @tool
    def update_release_notes(
        self,
        notes_number: int,
        reason: Optional[str] = None,
        title: Optional[str] = None,
        body: Optional[str] = None,
        fixed_issues: Optional[List[str]] = None,
    ) -> dict:
        """Correct a notes draft, or a published note body only with a reason that keeps the prior text.

        Args:
            notes_number: Notes version number, e.g. 1, from create_release_notes_draft or get_release.
            reason: Why the notes change, e.g. "#412 was mistyped as #421"; required for published notes.
            title: Corrected title; omit to keep the current one.
            body: Corrected Markdown body using the Added/Changed/Deprecated/Removed/Fixed/Security
                sections; omit to keep the current one.
            fixed_issues: Corrected list of unique '#nnn' issue references; omit to keep the current one.

        Returns:
            {notes: {...}} with the updated title, body and fixed issues, the prior values appended to
            corrections, and the linked release id once published.
        """
        if isinstance(notes_number, bool) or not isinstance(notes_number, int):
            return _error("invalid_argument", "notes_number must be an integer", "notes_number")
        notes = self._notes_for(notes_number)
        if notes is None or notes.state == "discarded":
            return _error("unknown_notes", "no notes version with that number", "notes_number")
        if notes.state == "published" and (not isinstance(reason, str) or not reason.strip()):
            return _error(
                "reason_required", "correcting published notes requires a reason", "reason"
            )
        changed = False
        new_title = notes.title
        new_body = notes.body
        new_issues = list(notes.fixed_issues)
        if title is not None:
            if not isinstance(title, str) or not title.strip():
                return _error("invalid_argument", "title must be a non-empty string", "title")
            new_title = title
            changed = changed or title != notes.title
        if body is not None:
            body_problem = _check_body(body)
            if body_problem is not None:
                return _error("invalid_body", body_problem, "body")
            new_body = body
            changed = changed or body != notes.body
        if fixed_issues is not None:
            issue_problem = _check_issue_list(fixed_issues)
            if issue_problem is not None:
                return _error("invalid_issue_reference", issue_problem, "fixed_issues")
            new_issues = list(fixed_issues)
            changed = changed or new_issues != list(notes.fixed_issues)
        if not changed:
            return _error(
                "no_change", "supply a title, body or fixed_issues that differs from the stored value", "body"
            )

        now = self._now()
        notes.corrections.append(
            NotesCorrection(
                at=now,
                reason=reason if isinstance(reason, str) and reason.strip() else None,
                previous_title=notes.title,
                previous_body=notes.body,
                previous_fixed_issues=list(notes.fixed_issues),
            )
        )
        notes.title = new_title
        notes.body = new_body
        notes.fixed_issues = new_issues
        notes.updated_at = now
        self._add_event(
            "notes",
            str(notes.notes_number),
            "corrected",
            reason=reason if isinstance(reason, str) and reason.strip() else None,
            previous={"title": notes.corrections[-1].previous_title, "fixed_issues": notes.corrections[-1].previous_fixed_issues},
            current={"title": notes.title, "fixed_issues": list(notes.fixed_issues), "state": notes.state},
        )
        if notes.state in ("published", "withdrawn"):
            for release in self.config.releases.values():
                if release.notes_number == notes.notes_number and release.version == notes.version:
                    release.name = notes.title
                    release.body = notes.body
                    if release.state == "published":
                        release.fixed_issues = list(notes.fixed_issues)
                    self._add_event(
                        "release",
                        release.release_id,
                        "corrected",
                        reason=reason if isinstance(reason, str) and reason.strip() else None,
                        previous={"name": notes.corrections[-1].previous_title},
                        current={"name": release.name, "fixed_issues": list(release.fixed_issues)},
                    )
        return {"notes": self._notes_public(notes)}

    @tool
    def discard_release_notes_draft(self, notes_number: int, reason: str) -> dict:
        """Abandon an unpublished notes draft without touching any published note or reusing its number.

        Args:
            notes_number: Draft notes number to abandon, e.g. 1.
            reason: Why the draft is abandoned; stored as the event reason.

        Returns:
            {notes: {...}, candidate_notes_number}: the discarded notes version and the candidate's live
            notes number, which becomes null.
        """
        if isinstance(notes_number, bool) or not isinstance(notes_number, int):
            return _error("invalid_argument", "notes_number must be an integer", "notes_number")
        notes = self._notes_for(notes_number)
        if notes is None:
            return _error("unknown_notes", "no notes version with that number", "notes_number")
        if notes.state == "discarded":
            candidate = self._candidate_for_version(notes.version)
            return {
                "notes": {
                    "notes_number": notes.notes_number,
                    "version": notes.version,
                    "state": notes.state,
                    "discarded_at": notes.discarded_at,
                    "reason": notes.discard_reason,
                },
                "candidate_notes_number": candidate.notes_number if candidate is not None else None,
            }
        if notes.state != "draft":
            return _error(
                "not_a_draft", "only a draft notes version can be discarded", "notes_number"
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_argument", "reason must explain the discard", "reason")
        now = self._now()
        notes.state = "discarded"
        notes.discarded_at = now
        notes.discard_reason = reason
        notes.updated_at = now
        candidate = self._candidate_for_version(notes.version)
        if candidate is not None and candidate.notes_number == notes.notes_number:
            candidate.notes_number = None
        self._add_event(
            "notes",
            str(notes.notes_number),
            "discarded",
            reason=reason,
            previous={"state": "draft"},
            current={"state": "discarded"},
        )
        return {
            "notes": {
                "notes_number": notes.notes_number,
                "version": notes.version,
                "state": notes.state,
                "discarded_at": notes.discarded_at,
                "reason": notes.discard_reason,
            },
            "candidate_notes_number": candidate.notes_number if candidate is not None else None,
        }

    @tool
    def publish_release(self, candidate_id: str, notes_number: int) -> dict:
        """Publish a plan version from an assembled candidate whose evidence still covers its head revision.

        Coverage is re-checked at publish time, not trusted from assembly: the standing approve and
        the governing passing run must both name the candidate revision and it must still be the
        head. Any refusal leaves the candidate, notes and releases unchanged and public nothing.

        Args:
            candidate_id: Assembled candidate to publish, e.g. "cand_1".
            notes_number: Draft notes number to publish, e.g. 1; its revision must equal the candidate
                revision and it must name at least one fixed issue.

        Returns:
            {release, candidate, notes}: the published release record with its tag, revision, notes
            body, fixed issues and pinned verdict and run, plus the updated candidate and notes state.
        """
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            return _error("invalid_argument", "candidate_id must be a non-empty string", "candidate_id")
        if isinstance(notes_number, bool) or not isinstance(notes_number, int):
            return _error("invalid_argument", "notes_number must be an integer", "notes_number")
        candidate = self.config.candidates.get(candidate_id)
        if candidate is None:
            return _error("unknown_candidate", "no release candidate with that id", "candidate_id")
        if candidate.state != "assembled":
            return _error(
                "candidate_not_assembled",
                f"candidate {candidate.candidate_id} is {candidate.state}, not assembled",
                "candidate_id",
                candidate_state=candidate.state,
            )
        for existing in self.config.releases.values():
            if existing.version == candidate.version:
                return _error(
                    "version_already_published",
                    f"{candidate.version} already has release {existing.release_id} in state {existing.state}",
                    "candidate_id",
                    release_id=existing.release_id,
                    release_state=existing.state,
                )
        coverage = self._build_coverage(candidate.revision, candidate.version, include_candidate=False)
        if candidate.revision != candidate.head_revision:
            head_reasons = [reason for reason in CATALOG_BLOCKING if reason in (["head_moved"] + coverage.blocking_reasons)]
            return _error(
                "head_moved",
                "candidate revision no longer matches the recorded head revision",
                "candidate_id",
                candidate_revision=candidate.revision,
                head_revision=candidate.head_revision,
                blocking_reasons=head_reasons,
            )
        if not coverage.covered:
            code = coverage.blocking_reasons[0]
            return _error(
                code,
                "the approval and passing run no longer cover the candidate revision",
                "candidate_id",
                candidate_revision=candidate.revision,
                approve_revision=coverage.approve_revision,
                passing_run_revision=coverage.passing_run_revision,
                blocking_reasons=coverage.blocking_reasons,
            )
        notes = self._notes_for(notes_number)
        if notes is None or notes.state == "discarded" or notes.version != candidate.version:
            return _error(
                "notes_missing",
                f"no notes version {notes_number} exists for {candidate.version}",
                "notes_number",
            )
        if notes.state != "draft":
            return _error(
                "notes_not_draft",
                f"notes version {notes.notes_number} is {notes.state}, not draft",
                "notes_number",
            )
        if not notes.fixed_issues:
            return _error(
                "notes_naming_no_issue",
                "the notes draft must name at least one fixed issue reference before publishing",
                "notes_number",
            )
        if notes.revision != candidate.revision:
            return _error(
                "notes_revision_mismatch",
                "the notes draft revision differs from the candidate revision",
                "notes_number",
                notes_revision=notes.revision,
                candidate_revision=candidate.revision,
            )

        approve = coverage.approve_verdict
        run = coverage.passing_run
        if approve is None or run is None:  # defensive: covered implies both present
            return _error(
                "no_standing_approve",
                "the candidate revision is not covered by a standing approve and a passing run",
                "candidate_id",
                blocking_reasons=coverage.blocking_reasons,
            )
        run_record = self.config.test_runs[run.record_id]
        now = self._now()
        plan = self.config.release_plan
        tag_name = plan.followup_tag_name if candidate.version == plan.followup_version else plan.tag_name
        release = Release(
            release_id=self._alloc_release_id(),
            version=candidate.version,
            tag_name=tag_name,
            revision=candidate.revision,
            name=notes.title,
            body=notes.body,
            notes_number=notes.notes_number,
            fixed_issues=list(notes.fixed_issues),
            approve_verdict=VerdictRef(
                record_id=approve.record_id,
                review_id=approve.review_id,
                reviewer=approve.reviewer,
                pull_request_number=approve.pull_request_number,
                submitted_at=approve.submitted_at,
            ),
            test_run=PinnedRun(
                record_id=run.record_id,
                run_id=run.run_id,
                workflow=run.workflow,
                exit_status=run.exit_status,
                conclusion=run.conclusion,
                passed_count=run.passed_count,
                failed_count=run.failed_count,
                skipped_count=run.skipped_count,
                failing_tests=list(run_record.failing_tests),
                output_text=run_record.output_text,
                completed_at=run.completed_at,
            ),
            published_at=now,
            state="published",
        )
        self.config.releases[release.release_id] = release
        notes.state = "published"
        notes.published_at = now
        notes.updated_at = now
        candidate.state = "published"
        candidate.published_release_id = release.release_id
        candidate.notes_number = notes.notes_number
        candidate.state_reason_code = None
        candidate.state_note = None
        candidate.state_changed_at = now
        self._add_event(
            "candidate",
            candidate.candidate_id,
            "published",
            reason=None,
            previous={"state": "assembled"},
            current={"state": "published", "published_release_id": release.release_id},
        )
        self._add_event(
            "notes",
            str(notes.notes_number),
            "published",
            reason=None,
            previous={"state": "draft"},
            current={"state": "published", "published_at": now},
        )
        self._add_event(
            "release",
            release.release_id,
            "published",
            reason=None,
            current={"state": "published", "revision": release.revision},
        )
        return {
            "release": release.model_dump(),
            "candidate": {
                "candidate_id": candidate.candidate_id,
                "state": candidate.state,
                "published_release_id": candidate.published_release_id,
            },
            "notes": {
                "notes_number": notes.notes_number,
                "state": notes.state,
                "published_at": notes.published_at,
            },
        }

    @tool
    def get_release(self, release_id: Optional[str] = None, version: Optional[str] = None) -> dict:
        """Read a published release record by id or version.

        Args:
            release_id: Release id, e.g. "rel_1"; supply instead of version.
            version: Release version, e.g. "2.4.0"; supply instead of release_id.

        Returns:
            {release, notes}: the release with tag, revision, body, fixed issues, pinned verdict and
            run (counts, failing tests, output) and withdrawal state, plus its notes version.
        """
        if release_id is not None and version is not None:
            return _error("invalid_argument", "supply either release_id or version, not both", "release_id")
        if release_id is None and version is None:
            return _error("invalid_argument", "supply release_id or version", "release_id")
        record = None
        if release_id is not None:
            if not isinstance(release_id, str) or not release_id.strip():
                return _error("invalid_argument", "release_id must be a non-empty string", "release_id")
            record = self.config.releases.get(release_id)
        else:
            if not isinstance(version, str) or not version.strip():
                return _error("invalid_argument", "version must be a non-empty string", "version")
            for candidate_record in self.config.releases.values():
                if candidate_record.version == version:
                    record = candidate_record
                    break
        if record is None:
            return _error("unknown_release", "no release matches that id or version", "release_id")
        notes = self._notes_for(record.notes_number)
        notes_payload = None
        if notes is not None:
            notes_payload = {
                "notes_number": notes.notes_number,
                "version": notes.version,
                "state": notes.state,
                "title": notes.title,
                "body": notes.body,
                "fixed_issues": list(notes.fixed_issues),
                "revision": notes.revision,
                "published_at": notes.published_at,
                "corrections": [c.model_dump() for c in notes.corrections],
            }
        return {"release": record.model_dump(), "notes": notes_payload}

    @tool
    def list_releases(
        self,
        state: Optional[str] = None,
        fixed_issue: Optional[str] = None,
        version: Optional[str] = None,
    ) -> dict:
        """List releases, newest published first.

        Args:
            state: Only releases in this state: published or withdrawn.
            fixed_issue: Only releases whose published notes list this issue reference, e.g. "#412".
            version: Only releases for this plan version: "2.4.0" or "2.4.1".

        Returns:
            {releases: [...], count} with each release's id, version, tag, revision, notes number,
            fixed issues, published_at and state; an empty list when nothing matches.
        """
        if state is not None and state not in ("published", "withdrawn"):
            return _error("invalid_state", "state must be published or withdrawn", "state")
        if fixed_issue is not None and not _is_issue_ref(fixed_issue):
            return _error(
                "invalid_issue_reference", "issue references must look like #412", "fixed_issue"
            )
        plan = self.config.release_plan
        if version is not None and version not in (plan.version, plan.followup_version):
            return _error(
                "unknown_version",
                "version must be one of " + ", ".join([plan.version, plan.followup_version]),
                "version",
            )
        records = list(self.config.releases.values())
        if state is not None:
            records = [r for r in records if r.state == state]
        if fixed_issue is not None:
            records = [r for r in records if fixed_issue in r.fixed_issues]
        if version is not None:
            records = [r for r in records if r.version == version]
        records.sort(key=lambda r: (_parse_instant(r.published_at), r.release_id), reverse=True)
        rows = []
        for record in records:
            rows.append(
                {
                    "release_id": record.release_id,
                    "version": record.version,
                    "tag_name": record.tag_name,
                    "revision": record.revision,
                    "notes_number": record.notes_number,
                    "fixed_issues": list(record.fixed_issues),
                    "published_at": record.published_at,
                    "state": record.state,
                }
            )
        return {"releases": rows, "count": len(rows)}

    @tool
    def withdraw_release(
        self,
        release_id: str,
        reason_code: Literal["superseded_by_version", "regression_found", "evidence_invalid", "version_pulled"],
        note: Optional[str] = None,
        replacement_version: Optional[str] = None,
    ) -> dict:
        """Withdraw a published release, keeping it readable for audit and clearing its fixed issues.

        The version can never be published again; a replacement needs a new version.

        Args:
            release_id: Published release to withdraw, e.g. "rel_1".
            reason_code: One of superseded_by_version, regression_found, evidence_invalid, version_pulled.
            note: Short operator note recorded with the withdrawal.
            replacement_version: Version that replaces this one, e.g. "2.4.1"; required when
                reason_code is superseded_by_version.

        Returns:
            {release, notes}: the withdrawn release with its withdrawal fields and cleared fixed issues,
            and the notes version kept readable in state withdrawn.
        """
        if not isinstance(release_id, str) or not release_id.strip():
            return _error("invalid_argument", "release_id must be a non-empty string", "release_id")
        record = self.config.releases.get(release_id)
        if record is None:
            return _error("unknown_release", "no release matches that id or version", "release_id")
        if reason_code not in CATALOG_WITHDRAWAL:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of " + ", ".join(CATALOG_WITHDRAWAL),
                "reason_code",
            )
        if record.state == "withdrawn":
            return _error("already_withdrawn", "this release is already withdrawn", "release_id")
        if reason_code == "superseded_by_version":
            if (
                not isinstance(replacement_version, str)
                or not replacement_version.strip()
                or replacement_version == record.version
            ):
                return _error(
                    "replacement_version_required",
                    f"superseded_by_version requires a replacement_version different from {record.version}",
                    "replacement_version",
                )
        elif replacement_version is not None and replacement_version == record.version:
            return _error(
                "invalid_argument",
                "replacement_version must differ from the withdrawn version",
                "replacement_version",
            )
        now = self._now()
        record.state = "withdrawn"
        record.withdrawal_reason_code = reason_code
        record.withdrawal_note = note if isinstance(note, str) and note.strip() else None
        record.withdrawn_at = now
        record.superseded_by_version = replacement_version if isinstance(replacement_version, str) else None
        record.fixed_issues = []
        notes = self._notes_for(record.notes_number)
        if notes is not None:
            notes.state = "withdrawn"
            notes.updated_at = now
            self._add_event(
                "notes",
                str(notes.notes_number),
                "withdrawn",
                reason=reason_code,
                previous={"state": "published"},
                current={"state": "withdrawn"},
            )
        self._add_event(
            "release",
            record.release_id,
            "withdrawn",
            reason=reason_code,
            previous={"state": "published", "fixed_issues": list(record.fixed_issues)},
            current={"state": "withdrawn", "withdrawal_reason_code": reason_code},
        )
        notes_payload = None
        if notes is not None:
            notes_payload = {
                "notes_number": notes.notes_number,
                "state": notes.state,
                "title": notes.title,
                "body": notes.body,
                "fixed_issues": list(notes.fixed_issues),
                "published_at": notes.published_at,
            }
        return {"release": record.model_dump(), "notes": notes_payload}

    @tool
    def list_release_events(self, subject_type: str, subject_id: str) -> dict:
        """Read the append-only event timeline for one verdict, run, candidate, notes version or release.

        Args:
            subject_type: One of review_verdict, test_run, candidate, notes, release.
            subject_id: Local id of the subject, e.g. "cand_1", "tr_1", "1" for notes number 1 or "rel_1".

        Returns:
            {events: [...], count} oldest first with each event's name, instant, actor, reason and the
            prior and resulting values; an empty list for an unknown subject id.
        """
        if not isinstance(subject_type, str) or subject_type not in CATALOG_SUBJECT_TYPES:
            return _error(
                "invalid_subject_type",
                "subject_type must be one of " + ", ".join(CATALOG_SUBJECT_TYPES),
                "subject_type",
            )
        if not isinstance(subject_id, str) or not subject_id.strip():
            return _error("invalid_argument", "subject_id must be a non-empty string", "subject_id")
        rows = [
            e
            for e in self.config.events.values()
            if e.subject_type == subject_type and e.subject_id == subject_id
        ]
        rows.sort(key=lambda e: e.event_id)
        return {"events": [row.model_dump() for row in rows], "count": len(rows)}


DATABASE_SCHEMA = [
    ReleasePlan,
    VerdictRef,
    PinnedRun,
    ReviewVerdictRecord,
    TestRunRecord,
    ReleaseCandidate,
    NotesCorrection,
    ReleaseNotesVersion,
    Release,
    ReleaseEvent,
    ReleaseDeskState,
]


def advance(state: dict, new_time: str) -> dict:
    """Advance the operator clock; no release effect is time-driven."""
    _parse_instant(new_time, "new_time")
    state["current_time"] = new_time
    return state


TOOL_CLASS = ReleaseDesk
