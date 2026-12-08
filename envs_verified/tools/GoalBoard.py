"""GoalBoard: the Elmridge Running Club runner's goal-and-summary desk."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


LOCAL_TZ_NAME = "America/New_York"
WINDOW_LENGTH_CAP_DAYS = 92
GOAL_KINDS = ("finish_under_time", "complete_event", "weekly_volume_target")
GOAL_STATUSES = ("current", "superseded")
SUMMARY_STATUSES = ("issued", "superseded", "withdrawn")
SHARE_STATUSES = ("current", "superseded", "withdrawn")
SUPERSESSION_REASON_CODES = (
    "goal_changed",
    "entry_corrected",
    "entry_voided",
    "entry_added",
    "summary_reissued",
)
SUMMARY_WITHDRAWAL_REASON_CODES = ("window_mistyped", "goal_mistyped", "other_mistake")
SHARE_WITHDRAWAL_REASON_CODES = ("recipient_mistyped", "premature_share", "other_mistake")
TRANSCRIPTION_REASON_CODES = (
    "distance_mistyped",
    "duration_mistyped",
    "date_mistyped",
    "effort_mistyped",
    "workout_type_mistyped",
    "void_state_mistyped",
    "other_transcription_error",
)
EVENT_KINDS = (
    "goal_set",
    "entry_recorded",
    "entry_corrected",
    "summary_issued",
    "summary_superseded",
    "summary_withdrawn",
    "share_created",
    "share_withdrawn",
)
UNITS = {
    "distance_km": "kilometres",
    "duration_minutes": "whole minutes",
    "pace_min_per_km": "minutes per kilometre",
    "perceived_effort": "Borg CR-10 1-10",
}

GOAL_PREFIX = "ERC-GOAL-"
SUMMARY_PREFIX = "ERC-SUM-"
SHARE_PREFIX = "ERC-SHARE-"


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None,
                 detail: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.detail = detail

    def payload(self) -> dict:
        body = {"code": self.code, "message": self.message, "field": self.field}
        if self.detail is not None:
            body["detail"] = self.detail
        return {"error": body}


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _as_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string.", field)
    return value


def _as_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer.", field)
    return value


def _as_number(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a number.", field)
    if not math.isfinite(float(value)):
        raise _Refusal("invalid_argument", f"{field} must be a finite number.", field)
    return Decimal(str(value))


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_argument", f"{field} must be a boolean.", field)
    return value


def _as_date(value, field: str) -> date:
    text = _as_str(value, field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    if parsed.isoformat() != text:
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    return parsed


def _parse_finish_time(value, field: str) -> tuple:
    text = _as_str(value, field).strip()
    parts = text.split(":")
    if len(parts) not in (2, 3) or not all(part.isdigit() for part in parts):
        raise _Refusal("invalid_target_finish_time", f"{field} must be HH:MM:SS or MM:SS and greater than zero.", field)
    numbers = [int(part) for part in parts]
    if len(numbers) == 2:
        # MM:SS running notation: the minutes component carries the whole elapsed time, so
        # 60 or more is a legitimate sub-hour target (62:00 means 1:02:00); only the seconds
        # component of a two-part value must stay below 60.
        if numbers[1] > 59:
            raise _Refusal("invalid_target_finish_time", f"{field} seconds must be below 60.", field)
        total = numbers[0] * 60 + numbers[1]
    else:
        hours, minutes, seconds = numbers
        if minutes > 59 or seconds > 59:
            raise _Refusal("invalid_target_finish_time", f"{field} minutes and seconds must be below 60.", field)
        total = hours * 3600 + minutes * 60 + seconds
    if total <= 0:
        raise _Refusal("invalid_target_finish_time", f"{field} must be greater than zero.", field)
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}", total


def _pace_display(value: Decimal) -> str:
    minutes = int(value)
    seconds = int((value - Decimal(minutes)) * 60 + Decimal("0.5"))
    if seconds >= 60:
        minutes += 1
        seconds -= 60
    return f"{minutes}:{seconds:02d}"


def _money_free_round(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class RunnerProfile(BaseModel):
    member_reference: str = Field(description="Shared handoff key, e.g. ERC-M-0042.")
    display_name: str = Field(description="Runner display name, Priya.")
    timezone: str = Field(description="IANA zone used for every date and timestamp here.")
    coach_reference: str = Field(description="Only coach reference accepted by share_summary.")


class GoalVersion(BaseModel):
    goal_reference: str = Field(description="Unique goal version reference, e.g. ERC-GOAL-0001.")
    goal_version: int = Field(description="1-based ordinal of this goal.")
    member_reference: str = Field(description="Runner this goal belongs to.")
    goal_kind: Literal["finish_under_time", "complete_event", "weekly_volume_target"] = Field(description="Local closed catalog.")
    target_event_reference: str = Field(description="EventCalendar event reference, recorded as supplied.")
    target_event_name: str = Field(description="Event name as supplied.")
    target_event_date: str = Field(description="Local event date, YYYY-MM-DD.")
    target_finish_time: str = Field(description="Normalized HH:MM:SS target finish.")
    target_finish_seconds: int = Field(description="Target finish in whole seconds, greater than zero.")
    planned_weekly_distance_km: Optional[float] = Field(default=None, description="Planned weekly distance in kilometres, or null.")
    planned_sessions_per_week: Optional[int] = Field(default=None, description="Planned sessions per week, or null.")
    effective_from: str = Field(description="Local date the goal takes effect.")
    goal_note: Optional[str] = Field(default=None, description="Runner note about the goal.")
    status: Literal["current", "superseded"] = Field(default="current", description="current for the newest goal version.")
    recorded_at: str = Field(description="Local timestamp with offset when written.")
    superseded_at: Optional[str] = Field(default=None, description="Local timestamp when replaced.")
    superseded_reason_code: Optional[Literal["goal_changed"]] = Field(default=None, description="goal_changed when superseded.")


class TranscriptionCorrection(BaseModel):
    record_revision: int = Field(description="Record revision whose values were replaced.")
    workout_date: str = Field(description="Prior workout date.")
    workout_type: str = Field(description="Prior workout type.")
    distance_km: float = Field(description="Prior distance in kilometres.")
    duration_minutes: int = Field(description="Prior duration in minutes.")
    perceived_effort: int = Field(description="Prior perceived effort.")
    voided: bool = Field(description="Prior void state.")
    reason_code: str = Field(description="Transcription reason code.")
    reason_note: str = Field(description="Runner explanation.")
    corrected_at: str = Field(description="Local timestamp of the correction.")


class RecordedWorkoutEntry(BaseModel):
    record_key: str = Field(description="Row key: runner_log_entry_id@source_entry_revision.")
    runner_log_entry_id: str = Field(description="RunnerLog entry identifier, recorded as supplied.")
    source_entry_revision: int = Field(description="RunnerLog revision number for that entry.")
    record_revision: int = Field(description="GoalBoard transcription revision, starting at 1.")
    member_reference: str = Field(description="Runner this entry belongs to.")
    workout_date: str = Field(description="Local workout date, YYYY-MM-DD.")
    workout_type: str = Field(description="Pass-through RunnerLog workout-type token.")
    distance_km: float = Field(description="Distance in kilometres.")
    duration_minutes: int = Field(description="Duration in whole minutes.")
    perceived_effort: int = Field(description="Borg CR-10 perceived effort 1-10.")
    voided: bool = Field(description="RunnerLog void state at this revision.")
    status: Literal["current", "superseded"] = Field(default="current", description="current for the highest source revision.")
    recorded_at: str = Field(description="Local timestamp with offset when recorded here.")
    transcription_history: List[TranscriptionCorrection] = Field(default_factory=list, description="Prior values replaced by a transcription correction.")


class WeekBucket(BaseModel):
    week_start: str = Field(description="First local date of the clipped Monday-Sunday week.")
    week_end: str = Field(description="Last local date of the clipped week.")
    is_partial_week: bool = Field(description="True when the window clips the ISO week.")
    distance_km: float = Field(description="Distance in kilometres in this bucket.")
    session_count: int = Field(description="Counted sessions in this bucket.")
    plan_variance_km: Optional[float] = Field(default=None, description="Full weeks only: distance minus planned weekly distance.")


class PinnedEntry(BaseModel):
    runner_log_entry_id: str = Field(description="RunnerLog entry identifier.")
    source_entry_revision: int = Field(description="Exact source revision used.")
    workout_date: str = Field(description="Workout date.")
    distance_km: float = Field(description="Distance in kilometres.")
    duration_minutes: int = Field(description="Duration in minutes.")


class ProgressSummaryVersion(BaseModel):
    summary_reference: str = Field(description="Shared handoff key CoachDesk cites, e.g. ERC-SUM-0001.")
    version_number: int = Field(description="1-based ordinal per runner.")
    member_reference: str = Field(description="Runner whose entries are summarised.")
    goal_reference: str = Field(description="Goal version this summary was built under.")
    goal_version: int = Field(description="That goal's version number.")
    window_start: str = Field(description="First local date of the window, inclusive.")
    window_end: str = Field(description="Last local date of the window, inclusive.")
    week_buckets: List[WeekBucket] = Field(default_factory=list, description="Monday-Sunday ISO weeks clipped to the window.")
    total_distance_km: float = Field(description="Total counted distance in kilometres, 2 decimals.")
    session_count: int = Field(description="Counted sessions in the window.")
    distance_bearing_session_count: int = Field(description="Counted sessions with distance above zero.")
    average_pace_min_per_km: Optional[float] = Field(default=None, description="Total duration divided by total distance, 2 decimals; null at zero distance.")
    average_pace_display: Optional[str] = Field(default=None, description="m:ss per kilometre rendering.")
    longest_run_km: Optional[float] = Field(default=None, description="Longest counted run in kilometres.")
    sessions_by_workout_type: Dict[str, int] = Field(default_factory=dict, description="Pass-through workout type to session count.")
    voided_entry_count: int = Field(description="Voided entries in the window, excluded from every metric.")
    pinned_entries: List[PinnedEntry] = Field(default_factory=list, description="Exact source basis used.")
    runner_note: Optional[str] = Field(default=None, description="Note shown to the coach.")
    status: Literal["issued", "superseded", "withdrawn"] = Field(description="issued while it is the planning basis.")
    issued_at: str = Field(description="Local timestamp with offset of issue.")
    superseded_at: Optional[str] = Field(default=None, description="Local timestamp when superseded.")
    superseded_reason_code: Optional[Literal["goal_changed", "entry_corrected", "entry_voided", "entry_added", "summary_reissued"]] = Field(default=None, description="Why the version stopped being the planning basis.")
    superseded_by_summary_reference: Optional[str] = Field(default=None, description="Reference of the replacing version.")
    withdrawn_at: Optional[str] = Field(default=None, description="Local timestamp when withdrawn.")
    withdrawn_reason_code: Optional[Literal["window_mistyped", "goal_mistyped", "other_mistake"]] = Field(default=None, description="Why the runner retired it.")


class SummaryShare(BaseModel):
    share_reference: str = Field(description="Shared handoff key the coach retrieves by.")
    member_reference: str = Field(description="The sharing runner.")
    summary_reference: str = Field(description="The one immutable version this share points at.")
    version_number: int = Field(description="That version's number.")
    shared_with_coach_reference: str = Field(description="Recipient coach reference.")
    shared_at: str = Field(description="Local timestamp with offset of the share.")
    share_note: Optional[str] = Field(default=None, description="Optional note shown to the coach.")
    status: Literal["current", "superseded", "withdrawn"] = Field(description="current while its version is the planning basis.")
    withdrawn_at: Optional[str] = Field(default=None, description="Local timestamp when withdrawn.")
    withdrawn_reason_code: Optional[Literal["recipient_mistyped", "premature_share", "other_mistake", "version_withdrawn"]] = Field(default=None, description="Why the share was withdrawn.")


class SummaryEvent(BaseModel):
    event_seq: int = Field(description="Insertion order.")
    event_kind: Literal["goal_set", "entry_recorded", "entry_corrected", "summary_issued", "summary_superseded", "summary_withdrawn", "share_created", "share_withdrawn"] = Field(description="Kind of activity.")
    subject_reference: str = Field(description="Goal, entry, summary or share reference acted on.")
    occurred_at: str = Field(description="Local timestamp with offset from the environment clock.")
    reason_code: Optional[str] = Field(default=None, description="Catalog reason code when one applies.")
    note: Optional[str] = Field(default=None, description="Short human-readable detail.")


def _default_profile() -> RunnerProfile:
    return RunnerProfile(
        member_reference="ERC-M-0042",
        display_name="Priya",
        timezone=LOCAL_TZ_NAME,
        coach_reference="ERC-COACH-01",
    )


def _default_goals() -> Dict[str, GoalVersion]:
    goal = GoalVersion(
        goal_reference="ERC-GOAL-0001",
        goal_version=1,
        member_reference="ERC-M-0042",
        goal_kind="finish_under_time",
        target_event_reference="ERC-EVT-HARVEST10K",
        target_event_name="Elmridge Harvest 10K",
        target_event_date="2026-10-04",
        target_finish_time="00:55:00",
        target_finish_seconds=3300,
        planned_weekly_distance_km=30.0,
        planned_sessions_per_week=4,
        effective_from="2026-06-15",
        goal_note="Sub-55 at the Harvest 10K.",
        status="current",
        recorded_at="2026-06-15T08:30:00-04:00",
    )
    return {goal.goal_reference: goal}


class GoalBoardState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Clock instant; every timestamp derives from it.")
    profile: RunnerProfile = Field(default_factory=_default_profile, description="The single signed-in runner.")
    goal_versions: Dict[str, GoalVersion] = Field(default_factory=_default_goals, description="Goal versions keyed by goal_reference.")
    recorded_entries: Dict[str, RecordedWorkoutEntry] = Field(default_factory=dict, description="Recorded RunnerLog revisions keyed by record_key.")
    summary_versions: Dict[str, ProgressSummaryVersion] = Field(default_factory=dict, description="Summary versions keyed by summary_reference.")
    shares: Dict[str, SummaryShare] = Field(default_factory=dict, description="Summary shares keyed by share_reference.")
    events: List[SummaryEvent] = Field(default_factory=list, description="Append-only audit trail.")
    goal_seq: int = Field(default=1, description="Last issued goal version number.")
    summary_seq: int = Field(default=0, description="Last issued summary version number.")
    share_seq: int = Field(default=0, description="Last issued share number.")
    event_seq: int = Field(default=0, description="Last written audit event sequence.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits on GoalBoard state."""
    profile = after.get("profile") or {}
    member = profile.get("member_reference")
    if not member:
        raise ValueError("profile.member_reference: the runner profile must declare the member reference every record carries.")
    goals = after.get("goal_versions") or {}
    entries = after.get("recorded_entries") or {}
    summaries = after.get("summary_versions") or {}
    shares = after.get("shares") or {}

    current_goals = sorted(g.get("goal_reference", "?") for g in goals.values() if g.get("status") == "current")
    if len(current_goals) > 1:
        raise ValueError(
            "goal_versions: at most one goal version may have status 'current'; found "
            + ", ".join(current_goals)
            + ". Keep the newest version current and mark the others 'superseded' with reason 'goal_changed'."
        )
    ordinals: Dict[int, str] = {}
    for ref, goal in goals.items():
        if goal.get("goal_reference") != ref:
            raise ValueError(f"goal_versions.{ref}.goal_reference: the row key must equal goal_reference '{goal.get('goal_reference')}'.")
        if goal.get("member_reference") != member:
            raise ValueError(f"goal_versions.{ref}.member_reference: must be '{member}'.")
        version = goal.get("goal_version")
        if version in ordinals:
            raise ValueError(f"goal_versions.{ref}.goal_version: duplicate ordinal {version} already used by {ordinals[version]}; ordinals must be unique.")
        ordinals[version] = ref
        if goal.get("status") == "superseded" and not goal.get("superseded_reason_code"):
            raise ValueError(f"goal_versions.{ref}.superseded_reason_code: a superseded goal needs reason 'goal_changed'.")

    current_records: Dict[str, int] = {}
    for key, entry in entries.items():
        if entry.get("record_key") != key:
            raise ValueError(f"recorded_entries.{key}.record_key: the row key must equal record_key '{entry.get('record_key')}'.")
        if entry.get("member_reference") != member:
            raise ValueError(f"recorded_entries.{key}.member_reference: must be '{member}'.")
        if entry.get("status") == "current":
            entry_id = entry.get("runner_log_entry_id")
            if entry_id in current_records:
                raise ValueError(
                    f"recorded_entries.{key}.status: {entry_id} already has a current record at source revision "
                    f"{current_records[entry_id]}; only the highest source_entry_revision may be current."
                )
            current_records[entry_id] = entry.get("source_entry_revision")

    issued = sorted(s.get("summary_reference", "?") for s in summaries.values() if s.get("status") == "issued")
    if len(issued) > 1:
        raise ValueError(
            "summary_versions: at most one version may have status 'issued'; found "
            + ", ".join(issued)
            + ". Supersede the older version with reason 'summary_reissued' before issuing a new one."
        )
    versions: Dict[int, str] = {}
    for ref, summary in summaries.items():
        if summary.get("summary_reference") != ref:
            raise ValueError(f"summary_versions.{ref}.summary_reference: the row key must equal summary_reference '{summary.get('summary_reference')}'.")
        if summary.get("member_reference") != member:
            raise ValueError(f"summary_versions.{ref}.member_reference: must be '{member}'.")
        if summary.get("goal_reference") not in goals:
            raise ValueError(
                f"summary_versions.{ref}.goal_reference: '{summary.get('goal_reference')}' is not a goal version on this desk; cite an existing goal_reference."
            )
        version = summary.get("version_number")
        if version in versions:
            raise ValueError(f"summary_versions.{ref}.version_number: duplicate version_number {version} already used by {versions[version]}.")
        versions[version] = ref
        for pin in summary.get("pinned_entries") or []:
            pin_key = f"{pin.get('runner_log_entry_id')}@{pin.get('source_entry_revision')}"
            if pin_key not in entries:
                raise ValueError(
                    f"summary_versions.{ref}.pinned_entries: pinned source revision {pin_key} is missing from recorded_entries; keep every pinned entry readable."
                )

    for ref, share in shares.items():
        if share.get("share_reference") != ref:
            raise ValueError(f"shares.{ref}.share_reference: the row key must equal share_reference '{share.get('share_reference')}'.")
        summary = summaries.get(share.get("summary_reference"))
        if summary is None:
            raise ValueError(f"shares.{ref}.summary_reference: '{share.get('summary_reference')}' is not a summary version on this desk.")
        if summary.get("version_number") != share.get("version_number"):
            raise ValueError(
                f"shares.{ref}.version_number: {share.get('version_number')} does not match summary "
                f"{share.get('summary_reference')} version {summary.get('version_number')}."
            )
        if share.get("status") == "current" and summary.get("status") != "issued":
            raise ValueError(
                f"shares.{ref}.status: a share of summary {share.get('summary_reference')} cannot be current while that version is '{summary.get('status')}'."
            )

    before_goals = before.get("goal_versions") or {}
    for ref, goal in goals.items():
        prior = before_goals.get(ref)
        if not prior:
            continue
        if prior.get("status") == "superseded" and goal.get("status") != "superseded":
            raise ValueError(f"goal_versions.{ref}.status: a superseded goal version stays superseded; it cannot return to 'current'.")
        for field in ("goal_version", "goal_reference", "recorded_at"):
            if prior.get(field) != goal.get(field):
                raise ValueError(f"goal_versions.{ref}.{field}: committed value '{prior.get(field)}' cannot be rewritten.")
    before_summaries = before.get("summary_versions") or {}
    for ref, summary in summaries.items():
        prior = before_summaries.get(ref)
        if not prior:
            continue
        if prior.get("status") in ("superseded", "withdrawn") and summary.get("status") != prior.get("status"):
            raise ValueError(
                f"summary_versions.{ref}.status: an already {prior.get('status')} version stays {prior.get('status')}; issue a new version instead."
            )
        for field in ("summary_reference", "version_number", "issued_at", "window_start", "window_end", "pinned_entries"):
            if prior.get(field) != summary.get(field):
                raise ValueError(f"summary_versions.{ref}.{field}: committed summary history cannot be rewritten.")
    before_entries = before.get("recorded_entries") or {}
    for key, entry in entries.items():
        prior = before_entries.get(key)
        if not prior:
            continue
        for field in ("runner_log_entry_id", "source_entry_revision", "recorded_at"):
            if prior.get(field) != entry.get(field):
                raise ValueError(f"recorded_entries.{key}.{field}: committed value '{prior.get(field)}' cannot be rewritten.")
        if len(entry.get("transcription_history") or []) < len(prior.get("transcription_history") or []):
            raise ValueError(f"recorded_entries.{key}.transcription_history: the history is append-only; keep the earlier values.")
    before_shares = before.get("shares") or {}
    for ref, share in shares.items():
        prior = before_shares.get(ref)
        if prior and prior.get("status") == "withdrawn" and share.get("status") != "withdrawn":
            raise ValueError(f"shares.{ref}.status: a withdrawn share stays withdrawn.")


AUTHORING_POLICY = {
    "seed": ["/profile", "/goal_versions"],
    "advance": ["/recorded_entries"],
    "protected": [
        "/profile/member_reference",
        "/goal_versions/*/goal_reference",
        "/recorded_entries/*/record_key",
        "/recorded_entries/*/runner_log_entry_id",
        "/recorded_entries/*/source_entry_revision",
        "/summary_versions/*/summary_reference",
        "/shares/*/share_reference",
    ],
    "collections": {
        "/goal_versions": {
            "key": "goal_reference",
            "counter": "/goal_seq",
            "counter_prefix": "ERC-GOAL-",
            "counter_offset": 0,
        },
        "/recorded_entries": {"key": "record_key"},
        "/summary_versions": {
            "key": "summary_reference",
            "counter": "/summary_seq",
            "counter_prefix": "ERC-SUM-",
            "counter_offset": 0,
        },
        "/shares": {
            "key": "share_reference",
            "counter": "/share_seq",
            "counter_prefix": "ERC-SHARE-",
            "counter_offset": 0,
        },
    },
}


class GoalBoard:
    """The Elmridge Running Club runner's goal-and-summary desk."""

    def __init__(self, config: dict):
        self.config = GoalBoardState(**config)

    # ------------------------------------------------------------------ clock
    @staticmethod
    def _zone():
        if ZoneInfo is not None:
            try:
                return ZoneInfo(LOCAL_TZ_NAME)
            except Exception:
                pass
        return timezone(timedelta(hours=-4), "EDT")

    def _local_now(self, cfg: GoalBoardState) -> datetime:
        return _parse_instant(cfg.current_time).astimezone(self._zone())

    def _local_date(self, cfg: GoalBoardState) -> date:
        return self._local_now(cfg).date()

    def _stamp(self, cfg: GoalBoardState) -> str:
        return self._local_now(cfg).isoformat(timespec="seconds")

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _entry_key(entry_id: str, revision: int) -> str:
        return f"{entry_id}@{revision}"

    @staticmethod
    def _current_goal(cfg: GoalBoardState) -> Optional[GoalVersion]:
        found = [g for g in cfg.goal_versions.values() if g.status == "current"]
        found.sort(key=lambda g: g.goal_version, reverse=True)
        return found[0] if found else None

    @staticmethod
    def _current_record(cfg: GoalBoardState, entry_id: str) -> Optional[RecordedWorkoutEntry]:
        found = [e for e in cfg.recorded_entries.values() if e.runner_log_entry_id == entry_id and e.status == "current"]
        found.sort(key=lambda e: e.source_entry_revision, reverse=True)
        return found[0] if found else None

    @staticmethod
    def _next_reference(cfg: GoalBoardState, rows: Dict[str, object], counter_field: str, prefix: str) -> str:
        highest = 0
        for key in rows:
            if isinstance(key, str) and key.startswith(prefix):
                suffix = key[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        stored = getattr(cfg, counter_field)
        number = stored if stored > highest else highest + 1
        reference = f"{prefix}{number:04d}"
        while reference in rows:
            number += 1
            reference = f"{prefix}{number:04d}"
        setattr(cfg, counter_field, number)
        return reference

    @staticmethod
    def _add_event(cfg: GoalBoardState, kind: str, subject: str, occurred_at: str,
                   reason: Optional[str], note: Optional[str]) -> None:
        cfg.event_seq += 1
        cfg.events.append(SummaryEvent(
            event_seq=cfg.event_seq,
            event_kind=kind,
            subject_reference=subject,
            occurred_at=occurred_at,
            reason_code=reason,
            note=note,
        ))

    def _supersede_standing_summary(self, cfg: GoalBoardState, reason: str, note: str) -> Optional[str]:
        stamp = self._stamp(cfg)
        superseded: Optional[str] = None
        for summary in cfg.summary_versions.values():
            if summary.status != "issued":
                continue
            summary.status = "superseded"
            summary.superseded_at = stamp
            summary.superseded_reason_code = reason
            summary.superseded_by_summary_reference = None
            superseded = summary.summary_reference
            for share in cfg.shares.values():
                if share.summary_reference == summary.summary_reference and share.status == "current":
                    share.status = "superseded"
            self._add_event(cfg, "summary_superseded", summary.summary_reference, stamp, reason, note)
        return superseded

    def _counted_entries(self, cfg: GoalBoardState, window_start: str, window_end: str) -> tuple:
        rows = [
            entry for entry in cfg.recorded_entries.values()
            if entry.member_reference == cfg.profile.member_reference
            and entry.status == "current"
            and window_start <= entry.workout_date <= window_end
        ]
        rows.sort(key=lambda entry: (entry.workout_date, entry.runner_log_entry_id))
        counted = [entry for entry in rows if not entry.voided]
        voided = [entry for entry in rows if entry.voided]
        return counted, voided

    def _compute_metrics(self, cfg: GoalBoardState, window_start: date, window_end: date,
                         goal: Optional[GoalVersion]) -> dict:
        counted, voided = self._counted_entries(cfg, window_start.isoformat(), window_end.isoformat())
        plan: Optional[Decimal] = None
        if goal is not None and goal.planned_weekly_distance_km is not None:
            plan = Decimal(str(goal.planned_weekly_distance_km))

        dated = [(date.fromisoformat(entry.workout_date), entry) for entry in counted]
        buckets: List[WeekBucket] = []
        cursor = window_start
        while cursor <= window_end:
            monday = cursor - timedelta(days=cursor.weekday())
            sunday = monday + timedelta(days=6)
            bucket_start = cursor
            bucket_end = min(window_end, sunday)
            in_bucket = [entry for (day, entry) in dated if bucket_start <= day <= bucket_end]
            distance = sum((Decimal(str(entry.distance_km)) for entry in in_bucket), Decimal("0"))
            partial = bucket_start != monday or bucket_end != sunday
            variance = None
            if plan is not None and not partial:
                variance = _money_free_round(distance - plan)
            buckets.append(WeekBucket(
                week_start=bucket_start.isoformat(),
                week_end=bucket_end.isoformat(),
                is_partial_week=partial,
                distance_km=_money_free_round(distance),
                session_count=len(in_bucket),
                plan_variance_km=variance,
            ))
            cursor = bucket_end + timedelta(days=1)

        total_distance = sum((Decimal(str(entry.distance_km)) for entry in counted), Decimal("0"))
        bearing = [entry for entry in counted if entry.distance_km > 0]
        bearing_distance = sum((Decimal(str(entry.distance_km)) for entry in bearing), Decimal("0"))
        bearing_duration = sum(entry.duration_minutes for entry in bearing)
        pace = None
        display = None
        if bearing_distance > 0:
            exact_pace = Decimal(bearing_duration) / bearing_distance
            pace = _money_free_round(exact_pace)
            display = _pace_display(exact_pace)
        longest = None
        if bearing:
            longest = _money_free_round(max(Decimal(str(entry.distance_km)) for entry in bearing))
        counts: Dict[str, int] = {}
        for entry in counted:
            counts[entry.workout_type] = counts.get(entry.workout_type, 0) + 1
        pinned = [
            PinnedEntry(
                runner_log_entry_id=entry.runner_log_entry_id,
                source_entry_revision=entry.source_entry_revision,
                workout_date=entry.workout_date,
                distance_km=entry.distance_km,
                duration_minutes=entry.duration_minutes,
            )
            for entry in counted
        ]
        return {
            "week_buckets": buckets,
            "total_distance_km": _money_free_round(total_distance),
            "session_count": len(counted),
            "distance_bearing_session_count": len(bearing),
            "average_pace_min_per_km": pace,
            "average_pace_display": display,
            "longest_run_km": longest,
            "sessions_by_workout_type": dict(sorted(counts.items())),
            "voided_entry_count": len(voided),
            "pinned_entries": pinned,
        }

    @staticmethod
    def _metrics_payload(metrics: dict) -> dict:
        payload = dict(metrics)
        payload["week_buckets"] = [bucket.model_dump() for bucket in metrics["week_buckets"]]
        payload["pinned_entries"] = [pin.model_dump() for pin in metrics["pinned_entries"]]
        return payload

    @staticmethod
    def _entry_payload(entry: RecordedWorkoutEntry) -> dict:
        return {
            "runner_log_entry_id": entry.runner_log_entry_id,
            "source_entry_revision": entry.source_entry_revision,
            "record_revision": entry.record_revision,
            "workout_date": entry.workout_date,
            "workout_type": entry.workout_type,
            "distance_km": entry.distance_km,
            "duration_minutes": entry.duration_minutes,
            "perceived_effort": entry.perceived_effort,
            "voided": entry.voided,
            "status": entry.status,
            "recorded_at": entry.recorded_at,
            "transcription_history": [item.model_dump() for item in entry.transcription_history],
        }

    @staticmethod
    def _share_row(share: SummaryShare) -> dict:
        return {
            "share_reference": share.share_reference,
            "summary_reference": share.summary_reference,
            "version_number": share.version_number,
            "shared_with_coach_reference": share.shared_with_coach_reference,
            "shared_at": share.shared_at,
            "share_note": share.share_note,
            "status": share.status,
            "withdrawn_at": share.withdrawn_at,
            "withdrawn_reason_code": share.withdrawn_reason_code,
        }

    @staticmethod
    def _summary_row(summary: ProgressSummaryVersion) -> dict:
        return {
            "summary_reference": summary.summary_reference,
            "version_number": summary.version_number,
            "goal_reference": summary.goal_reference,
            "goal_version": summary.goal_version,
            "window_start": summary.window_start,
            "window_end": summary.window_end,
            "total_distance_km": summary.total_distance_km,
            "session_count": summary.session_count,
            "average_pace_min_per_km": summary.average_pace_min_per_km,
            "status": summary.status,
            "issued_at": summary.issued_at,
            "superseded_at": summary.superseded_at,
            "superseded_reason_code": summary.superseded_reason_code,
            "superseded_by_summary_reference": summary.superseded_by_summary_reference,
            "withdrawn_at": summary.withdrawn_at,
            "withdrawn_reason_code": summary.withdrawn_reason_code,
        }

    @staticmethod
    def _paging(limit, offset, default_limit: int, max_limit: int) -> tuple:
        if limit is None:
            limit = default_limit
        limit = _as_int(limit, "limit")
        if offset is None:
            offset = 0
        offset = _as_int(offset, "offset")
        if limit < 1:
            raise _Refusal("invalid_paging", "limit must be at least 1.", "limit")
        if offset < 0:
            raise _Refusal("invalid_paging", "offset must be zero or greater.", "offset")
        return min(limit, max_limit), offset

    # ------------------------------------------------------------- reference
    @tool
    def get_reference_data(self) -> dict:
        """Return GoalBoard's closed catalogs, units, week rule, timezone and current local date.

        Read-only reference data needed to call every other GoalBoard tool. Workout types are
        RunnerLog-owned pass-through tokens and are deliberately not listed here.

        Returns:
            Dict with goal_kinds, summary_statuses, share_statuses, supersession_reason_codes,
            withdrawal reason codes, transcription_reason_codes, event_kinds, units, week_start,
            timezone, window_length_cap_days and current_local_date.
        """
        try:
            return {
                "goal_kinds": list(GOAL_KINDS),
                "goal_statuses": list(GOAL_STATUSES),
                "summary_statuses": list(SUMMARY_STATUSES),
                "share_statuses": list(SHARE_STATUSES),
                "supersession_reason_codes": list(SUPERSESSION_REASON_CODES),
                "summary_withdrawal_reason_codes": list(SUMMARY_WITHDRAWAL_REASON_CODES),
                "share_withdrawal_reason_codes": list(SHARE_WITHDRAWAL_REASON_CODES),
                "transcription_reason_codes": list(TRANSCRIPTION_REASON_CODES),
                "event_kinds": list(EVENT_KINDS),
                "units": dict(UNITS),
                "week_start": "Monday",
                "timezone": LOCAL_TZ_NAME,
                "window_length_cap_days": WINDOW_LENGTH_CAP_DAYS,
                "current_local_date": self._local_date(self.config).isoformat(),
            }
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover
            return {"error": {"code": "internal_error", "message": f"Reference data unavailable: {exc}", "field": None}}

    @tool
    def get_runner_profile(self) -> dict:
        """Identify the signed-in runner whose goal, entries and summaries this desk holds.

        Returns the member reference used by every other member, the display name, the local
        timezone and the coach reference accepted by share_summary. Membership status and
        communication consent belong to MemberRoster and are not returned.

        Returns:
            Dict with member_reference, display_name, timezone and coach_reference.
        """
        profile = self.config.profile
        return {
            "member_reference": profile.member_reference,
            "display_name": profile.display_name,
            "timezone": profile.timezone,
            "coach_reference": profile.coach_reference,
        }

    # ------------------------------------------------------------------ goals
    def _install(self, cfg: GoalBoardState) -> None:
        GoalBoardState.model_validate(cfg.model_dump())
        self.config = cfg

    @staticmethod
    def _goal_payload(goal: GoalVersion) -> dict:
        return {
            "goal_reference": goal.goal_reference,
            "goal_version": goal.goal_version,
            "goal_kind": goal.goal_kind,
            "target_event_reference": goal.target_event_reference,
            "target_event_name": goal.target_event_name,
            "target_event_date": goal.target_event_date,
            "target_finish_time": goal.target_finish_time,
            "target_finish_seconds": goal.target_finish_seconds,
            "planned_weekly_distance_km": goal.planned_weekly_distance_km,
            "planned_sessions_per_week": goal.planned_sessions_per_week,
            "effective_from": goal.effective_from,
            "goal_note": goal.goal_note,
            "status": goal.status,
            "recorded_at": goal.recorded_at,
            "superseded_at": goal.superseded_at,
            "superseded_reason_code": goal.superseded_reason_code,
        }

    @tool
    def get_current_goal(self) -> dict:
        """Return the goal version that a newly issued progress summary would cite.

        Read-only. The plan attributes returned are the baseline the coach compares recent
        weekly distance against. When no current goal exists, issuing a summary is blocked.

        Returns:
            Dict with goal_reference, goal_version, goal_kind, target_event_reference,
            target_event_name, target_event_date, target_finish_time, target_finish_seconds,
            planned_weekly_distance_km, planned_sessions_per_week, effective_from, goal_note,
            status and recorded_at; otherwise an error object with code goal_not_found.
        """
        try:
            goal = self._current_goal(self.config)
            if goal is None:
                raise _Refusal(
                    "goal_not_found",
                    "No current goal exists; set one with set_goal before issuing a summary.",
                )
            payload = self._goal_payload(goal)
            payload.pop("superseded_at", None)
            payload.pop("superseded_reason_code", None)
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_goal_versions(self, status: Optional[str] = None, limit: Optional[int] = None,
                           offset: Optional[int] = None) -> dict:
        """List the runner's goal versions with their status and supersession reason.

        Read-only, ordered by goal_version ascending, so the runner can see which goal each
        summary version was built under and why an earlier goal stopped applying.

        Args:
            status: Optional filter, 'current' or 'superseded'; omit for every version.
            limit: Maximum rows, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            Dict with items (goal_reference, goal_version, goal_kind, target event fields,
            plan attributes, effective_from, status, superseded_at, superseded_reason_code)
            plus total, limit and offset.
        """
        try:
            if status is not None:
                status = _as_str(status, "status")
                if status not in GOAL_STATUSES:
                    raise _Refusal("invalid_status", "status must be current or superseded.", "status")
            size, start = self._paging(limit, offset, 20, 100)
            rows = sorted(self.config.goal_versions.values(), key=lambda g: g.goal_version)
            if status is not None:
                rows = [goal for goal in rows if goal.status == status]
            page = rows[start:start + size]
            return {
                "items": [self._goal_payload(goal) for goal in page],
                "total": len(rows),
                "limit": size,
                "offset": start,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def set_goal(self, goal_kind: str, target_event_reference: str, target_event_name: str,
                 target_event_date: str, target_finish_time: str, effective_from: str,
                 expected_goal_version: int,
                 planned_weekly_distance_km: Optional[float] = None,
                 planned_sessions_per_week: Optional[int] = None,
                 goal_note: Optional[str] = None) -> dict:
        """Set or replace the runner's personal goal and retire the standing progress summary.

        Creates goal version N+1 as current, marks version N superseded with reason
        goal_changed, and supersedes any issued summary version (reason goal_changed) plus its
        shares, so the coach cannot plan on figures tied to the old goal. The event reference
        and date are recorded exactly as supplied; GoalBoard does not verify the schedule.

        Args:
            goal_kind: One of finish_under_time, complete_event, weekly_volume_target.
            target_event_reference: EventCalendar event reference, copied from the schedule.
            target_event_name: Event name as it appears on the schedule.
            target_event_date: Local event date, YYYY-MM-DD; not before effective_from or today.
            target_finish_time: Target finish as HH:MM:SS or MM:SS, greater than zero.
            effective_from: Local date the goal takes effect, YYYY-MM-DD; not after today.
            expected_goal_version: The goal_version believed current, from get_current_goal
                (use 0 when no goal exists yet); a stale value is refused.
            planned_weekly_distance_km: Optional planned weekly distance in kilometres (> 0).
            planned_sessions_per_week: Optional planned sessions per week (>= 1).
            goal_note: Optional runner note about the goal.

        Returns:
            The new goal version with status current, recorded_at, superseded_goal_reference
            and superseded_summary_reference; otherwise an error object and no state change.
        """
        try:
            goal_kind = _as_str(goal_kind, "goal_kind")
            if goal_kind not in GOAL_KINDS:
                raise _Refusal("invalid_goal_kind", "goal_kind must be one of " + ", ".join(GOAL_KINDS) + ".", "goal_kind")
            target_event_reference = _as_str(target_event_reference, "target_event_reference")
            if not target_event_reference.strip():
                raise _Refusal("invalid_target_event_reference", "target_event_reference must not be blank.", "target_event_reference")
            target_event_name = _as_str(target_event_name, "target_event_name")
            event_date = _as_date(target_event_date, "target_event_date")
            effective = _as_date(effective_from, "effective_from")
            finish_text, finish_seconds = _parse_finish_time(target_finish_time, "target_finish_time")
            expected = _as_int(expected_goal_version, "expected_goal_version")
            if expected < 0:
                raise _Refusal("invalid_expected_goal_version", "expected_goal_version must be zero or greater.", "expected_goal_version")
            plan_distance: Optional[Decimal] = None
            if planned_weekly_distance_km is not None:
                plan_distance = _as_number(planned_weekly_distance_km, "planned_weekly_distance_km")
                if plan_distance <= 0:
                    raise _Refusal("invalid_plan_distance", "planned_weekly_distance_km must be greater than 0.", "planned_weekly_distance_km")
            plan_sessions: Optional[int] = None
            if planned_sessions_per_week is not None:
                plan_sessions = _as_int(planned_sessions_per_week, "planned_sessions_per_week")
                if plan_sessions < 1:
                    raise _Refusal("invalid_plan_sessions", "planned_sessions_per_week must be at least 1.", "planned_sessions_per_week")
            note: Optional[str] = None
            if goal_note is not None:
                note = _as_str(goal_note, "goal_note")

            today = self._local_date(self.config)
            if event_date < effective:
                raise _Refusal("invalid_target_event_date", "target_event_date must be on or after effective_from.", "target_event_date")
            if event_date < today:
                raise _Refusal("invalid_target_event_date", "target_event_date must not be earlier than the current local date " + today.isoformat() + ".", "target_event_date")
            if effective > today:
                raise _Refusal("invalid_effective_from", "effective_from must not be after the current local date " + today.isoformat() + ".", "effective_from")

            cfg = self.config.model_copy(deep=True)
            current = self._current_goal(cfg)
            current_version = current.goal_version if current else 0
            if expected != current_version:
                raise _Refusal(
                    "stale_goal_version",
                    f"expected_goal_version {expected} is not current; the current goal version is {current_version}.",
                    "expected_goal_version",
                    {"current_goal": self._goal_payload(current) if current else None},
                )

            stamp = self._stamp(cfg)
            superseded_goal: Optional[str] = None
            if current is not None:
                current.status = "superseded"
                current.superseded_at = stamp
                current.superseded_reason_code = "goal_changed"
                superseded_goal = current.goal_reference

            reference = self._next_reference(cfg, cfg.goal_versions, "goal_seq", GOAL_PREFIX)
            goal = GoalVersion(
                goal_reference=reference,
                goal_version=current_version + 1,
                member_reference=cfg.profile.member_reference,
                goal_kind=goal_kind,
                target_event_reference=target_event_reference,
                target_event_name=target_event_name,
                target_event_date=event_date.isoformat(),
                target_finish_time=finish_text,
                target_finish_seconds=finish_seconds,
                planned_weekly_distance_km=float(plan_distance) if plan_distance is not None else None,
                planned_sessions_per_week=plan_sessions,
                effective_from=effective.isoformat(),
                goal_note=note,
                status="current",
                recorded_at=stamp,
            )
            cfg.goal_versions[reference] = goal
            superseded_summary = self._supersede_standing_summary(
                cfg, "goal_changed",
                f"Goal {reference} replaced the goal the standing summary cited; the coach must read the current summary version.",
            )
            self._add_event(cfg, "goal_set", reference, stamp, "goal_changed",
                            f"Goal version {goal.goal_version} recorded" + (f"; superseded {superseded_goal}." if superseded_goal else "."))
            self._install(cfg)
            payload = self._goal_payload(goal)
            payload["superseded_goal_reference"] = superseded_goal
            payload["superseded_summary_reference"] = superseded_summary
            return payload
        except _Refusal as exc:
            return exc.payload()

    # --------------------------------------------------------------- entries
    @staticmethod
    def _standing_summary(cfg: GoalBoardState) -> Optional[ProgressSummaryVersion]:
        rows = [s for s in cfg.summary_versions.values() if s.status == "issued"]
        rows.sort(key=lambda s: s.version_number)
        return rows[-1] if rows else None

    @staticmethod
    def _pins(summary: ProgressSummaryVersion, entry_id: str, revision: int) -> bool:
        return any(
            pin.runner_log_entry_id == entry_id and pin.source_entry_revision == revision
            for pin in summary.pinned_entries
        )

    def _supersede_for_basis_change(self, cfg: GoalBoardState, reason: str, note: str,
                                    dates: List[str],
                                    pinned: Optional[tuple] = None) -> Optional[str]:
        summary = self._standing_summary(cfg)
        if summary is None:
            return None
        relevant = False
        for day in dates:
            if summary.window_start <= day <= summary.window_end:
                relevant = True
                break
        if pinned is not None and self._pins(summary, pinned[0], pinned[1]):
            relevant = True
        if not relevant:
            return None
        stamp = self._stamp(cfg)
        summary.status = "superseded"
        summary.superseded_at = stamp
        summary.superseded_reason_code = reason
        summary.superseded_by_summary_reference = None
        for share in cfg.shares.values():
            if share.summary_reference == summary.summary_reference and share.status == "current":
                share.status = "superseded"
        self._add_event(cfg, "summary_superseded", summary.summary_reference, stamp, reason, note)
        return summary.summary_reference

    @staticmethod
    def _validate_entry_values(workout_date: str, workout_type: str, distance_km,
                               duration_minutes, perceived_effort, today: date) -> tuple:
        day = _as_date(workout_date, "workout_date")
        if day > today:
            raise _Refusal("invalid_workout_date", "workout_date must not be later than the current local date " + today.isoformat() + ".", "workout_date")
        kind = _as_str(workout_type, "workout_type")
        if not kind.strip():
            raise _Refusal("invalid_workout_type", "workout_type must not be blank.", "workout_type")
        distance = _as_number(distance_km, "distance_km")
        if distance < 0:
            raise _Refusal("invalid_distance", "distance_km must be zero or greater.", "distance_km")
        duration = _as_int(duration_minutes, "duration_minutes")
        if duration < 1:
            raise _Refusal("invalid_duration", "duration_minutes must be at least 1.", "duration_minutes")
        effort = _as_int(perceived_effort, "perceived_effort")
        if effort < 1 or effort > 10:
            raise _Refusal("invalid_perceived_effort", "perceived_effort must be between 1 and 10 (Borg CR-10).", "perceived_effort")
        return day, kind, float(distance), duration, effort

    @tool
    def record_entry_revision(self, runner_log_entry_id: str, source_entry_revision: int,
                              workout_date: str, workout_type: str, distance_km: float,
                              duration_minutes: int, perceived_effort: int, voided: bool) -> dict:
        """Record one RunnerLog entry revision as the upstream fact a summary is computed from.

        A higher source_entry_revision for the same entry supersedes the earlier recorded
        revision, so only the highest revision per entry counts. If a currently issued summary
        covers this entry's date or pins the entry, that summary becomes superseded (reason
        entry_added, entry_corrected or entry_voided) and its shares stop being current.
        Repeating the same entry and source revision with identical values writes nothing.

        Args:
            runner_log_entry_id: RunnerLog's entry identifier, copied from RunnerLog, e.g.
                RL-2026-0712-01.
            source_entry_revision: RunnerLog revision number for that entry (>= 1).
            workout_date: Local workout date, YYYY-MM-DD; not after the current local date.
            workout_type: RunnerLog workout-type token, passed through unchanged.
            distance_km: Distance in kilometres (>= 0); use 0 for a session without distance.
            duration_minutes: Duration in whole minutes (>= 1).
            perceived_effort: Borg CR-10 perceived effort, 1-10.
            voided: RunnerLog void state at this revision; true contributes nothing to a summary.

        Returns:
            The stored record (runner_log_entry_id, source_entry_revision, record_revision,
            values, status, recorded_at), superseded_record, superseded_summary_reference and
            idempotent_replay; otherwise an error object and no state change.
        """
        try:
            entry_id = _as_str(runner_log_entry_id, "runner_log_entry_id")
            if not entry_id.strip():
                raise _Refusal("invalid_runner_log_entry_id", "runner_log_entry_id must not be blank.", "runner_log_entry_id")
            revision = _as_int(source_entry_revision, "source_entry_revision")
            if revision < 1:
                raise _Refusal("invalid_source_entry_revision", "source_entry_revision must be at least 1.", "source_entry_revision")
            void_flag = _as_bool(voided, "voided")
            today = self._local_date(self.config)
            day, kind, distance, duration, effort = self._validate_entry_values(
                workout_date, workout_type, distance_km, duration_minutes, perceived_effort, today
            )

            key = self._entry_key(entry_id, revision)
            existing = self.config.recorded_entries.get(key)
            if existing is not None:
                same = (
                    existing.workout_date == day.isoformat()
                    and existing.workout_type == kind
                    and existing.distance_km == distance
                    and existing.duration_minutes == duration
                    and existing.perceived_effort == effort
                    and existing.voided == void_flag
                )
                if same:
                    payload = self._entry_payload(existing)
                    payload["superseded_record"] = None
                    payload["superseded_summary_reference"] = None
                    payload["idempotent_replay"] = True
                    return payload
                raise _Refusal(
                    "revision_conflict",
                    f"A different record already exists for {entry_id} at source revision {revision}; "
                    "use correct_recorded_entry to fix a local transcription error.",
                    "source_entry_revision",
                    {"stored_record": self._entry_payload(existing)},
                )

            prior = self._current_record(self.config, entry_id)
            if prior is not None and revision <= prior.source_entry_revision:
                raise _Refusal(
                    "revision_not_advanced",
                    f"source_entry_revision {revision} is not above the highest recorded revision "
                    f"{prior.source_entry_revision} for {entry_id}.",
                    "source_entry_revision",
                    {"stored_record": self._entry_payload(prior)},
                )

            cfg = self.config.model_copy(deep=True)
            stamp = self._stamp(cfg)
            superseded_record: Optional[str] = None
            changed = True
            if prior is not None:
                changed = not (
                    prior.workout_date == day.isoformat()
                    and prior.workout_type == kind
                    and prior.distance_km == distance
                    and prior.duration_minutes == duration
                    and prior.perceived_effort == effort
                    and prior.voided == void_flag
                )
                current_prior = self._current_record(cfg, entry_id)
                if current_prior is not None:
                    current_prior.status = "superseded"
                    superseded_record = current_prior.record_key

            entry = RecordedWorkoutEntry(
                record_key=key,
                runner_log_entry_id=entry_id,
                source_entry_revision=revision,
                record_revision=1,
                member_reference=cfg.profile.member_reference,
                workout_date=day.isoformat(),
                workout_type=kind,
                distance_km=distance,
                duration_minutes=duration,
                perceived_effort=effort,
                voided=void_flag,
                status="current",
                recorded_at=stamp,
            )
            cfg.recorded_entries[key] = entry

            superseded_summary = None
            if changed:
                if void_flag:
                    reason = "entry_voided"
                elif prior is None:
                    reason = "entry_added"
                else:
                    reason = "entry_corrected"
                superseded_summary = self._supersede_for_basis_change(
                    cfg, reason,
                    f"Entry {entry_id} source revision {revision} changed its contribution; the standing summary is no longer the planning basis.",
                    [day.isoformat()],
                    (entry_id, revision),
                )
            self._add_event(cfg, "entry_recorded", entry_id, stamp, None,
                            f"Source revision {revision} recorded ({day.isoformat()}, {kind}, {distance} km).")
            self._install(cfg)
            payload = self._entry_payload(entry)
            payload["superseded_record"] = superseded_record
            payload["superseded_summary_reference"] = superseded_summary
            payload["idempotent_replay"] = False
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def correct_recorded_entry(self, runner_log_entry_id: str, expected_record_revision: int,
                               reason_code: str, reason_note: str,
                               workout_date: Optional[str] = None,
                               workout_type: Optional[str] = None,
                               distance_km: Optional[float] = None,
                               duration_minutes: Optional[int] = None,
                               perceived_effort: Optional[int] = None,
                               voided: Optional[bool] = None) -> dict:
        """Repair a local transcription mistake in an already recorded entry.

        The prior values are appended to transcription_history with the reason, the corrected
        values replace them and record_revision increments. The source entry id and source
        revision never change; a genuine RunnerLog correction arrives as a new source revision
        through record_entry_revision. Any standing summary pinned to this record, or covering
        its old or new date, becomes superseded (entry_corrected, or entry_voided when the
        correction voids the entry).

        Args:
            runner_log_entry_id: The RunnerLog entry whose local transcription is wrong.
            expected_record_revision: The record_revision being corrected, from
                list_recorded_entries or the previous write; stale values are refused.
            reason_code: One of distance_mistyped, duration_mistyped, date_mistyped,
                effort_mistyped, workout_type_mistyped, void_state_mistyped,
                other_transcription_error.
            reason_note: Short explanation of the mistake, kept in transcription_history.
            workout_date: Corrected local date, YYYY-MM-DD; omit to keep the stored value.
            workout_type: Corrected pass-through workout-type token; omit to keep the stored value.
            distance_km: Corrected distance in kilometres (>= 0); omit to keep the stored value.
            duration_minutes: Corrected duration in whole minutes (>= 1); omit to keep.
            perceived_effort: Corrected Borg CR-10 effort, 1-10; omit to keep.
            voided: Corrected void state; omit to keep the stored value.

        Returns:
            The amended record with record_revision, full transcription_history and
            superseded_summary_reference; otherwise an error object and no state change.
        """
        try:
            entry_id = _as_str(runner_log_entry_id, "runner_log_entry_id")
            expected = _as_int(expected_record_revision, "expected_record_revision")
            reason = _as_str(reason_code, "reason_code")
            if reason not in TRANSCRIPTION_REASON_CODES:
                raise _Refusal("invalid_reason_code", "reason_code must be one of " + ", ".join(TRANSCRIPTION_REASON_CODES) + ".", "reason_code")
            note = _as_str(reason_note, "reason_note")
            if not note.strip():
                raise _Refusal("invalid_reason_note", "reason_note must not be blank.", "reason_note")

            today = self._local_date(self.config)
            stored = self._current_record(self.config, entry_id)
            if stored is None:
                raise _Refusal("entry_not_found", f"No current recorded entry matches runner_log_entry_id {entry_id}.", "runner_log_entry_id")
            new_date = stored.workout_date if workout_date is None else workout_date
            new_type = stored.workout_type if workout_type is None else workout_type
            new_distance = stored.distance_km if distance_km is None else distance_km
            new_duration = stored.duration_minutes if duration_minutes is None else duration_minutes
            new_effort = stored.perceived_effort if perceived_effort is None else perceived_effort
            new_voided = stored.voided if voided is None else _as_bool(voided, "voided")
            day, kind, distance, duration, effort = self._validate_entry_values(
                new_date, new_type, new_distance, new_duration, new_effort, today
            )
            if expected != stored.record_revision:
                raise _Refusal(
                    "stale_record_revision",
                    f"expected_record_revision {expected} is not current; the stored record revision is {stored.record_revision}.",
                    "expected_record_revision",
                    {"stored_record": self._entry_payload(stored)},
                )

            cfg = self.config.model_copy(deep=True)
            stamp = self._stamp(cfg)
            target = self._current_record(cfg, entry_id)
            if target is None:  # pragma: no cover
                raise _Refusal("entry_not_found", f"No current recorded entry matches runner_log_entry_id {entry_id}.", "runner_log_entry_id")
            target.transcription_history.append(TranscriptionCorrection(
                record_revision=target.record_revision,
                workout_date=target.workout_date,
                workout_type=target.workout_type,
                distance_km=target.distance_km,
                duration_minutes=target.duration_minutes,
                perceived_effort=target.perceived_effort,
                voided=target.voided,
                reason_code=reason,
                reason_note=note,
                corrected_at=stamp,
            ))
            target.record_revision += 1
            target.workout_date = day.isoformat()
            target.workout_type = kind
            target.distance_km = distance
            target.duration_minutes = duration
            target.perceived_effort = effort
            target.voided = new_voided

            supersede_reason = "entry_voided" if new_voided else "entry_corrected"
            superseded_summary = self._supersede_for_basis_change(
                cfg, supersede_reason,
                f"Recorded entry {entry_id} was corrected locally (record revision {target.record_revision}); the standing summary is no longer the planning basis.",
                [stored.workout_date, day.isoformat()],
                (entry_id, target.source_entry_revision),
            )
            self._add_event(cfg, "entry_corrected", entry_id, stamp, reason,
                            f"Transcription corrected to record revision {target.record_revision}.")
            self._install(cfg)
            payload = self._entry_payload(target)
            payload["superseded_summary_reference"] = superseded_summary
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_recorded_entries(self, window_start: Optional[str] = None,
                              window_end: Optional[str] = None,
                              include_superseded: Optional[bool] = None,
                              include_voided: Optional[bool] = None,
                              limit: Optional[int] = None,
                              offset: Optional[int] = None) -> dict:
        """List the RunnerLog revisions this desk holds for a date window.

        Read-only, ordered by workout date then entry id, so the runner can verify the basis
        before issuing a summary. Superseded source revisions and voided entries are available
        on request; the current revision of each entry is always the one summaries count.

        Args:
            window_start: First local date to include, inclusive, YYYY-MM-DD; omit for none.
            window_end: Last local date to include, inclusive, YYYY-MM-DD; omit for none.
            include_superseded: Include earlier source revisions; default false.
            include_voided: Include voided entries; default true.
            limit: Maximum rows, default 50, maximum 200.
            offset: Rows to skip, default 0.

        Returns:
            Dict with items (entry id, source and record revision, values, status, recorded_at,
            transcription_history) plus total, limit and offset.
        """
        try:
            start_date: Optional[date] = None
            end_date: Optional[date] = None
            if window_start is not None:
                start_date = _as_date(window_start, "window_start")
            if window_end is not None:
                end_date = _as_date(window_end, "window_end")
            if start_date is not None and end_date is not None and start_date > end_date:
                raise _Refusal("invalid_window", "window_start must be on or before window_end.", "window_start")
            superseded_flag = False if include_superseded is None else _as_bool(include_superseded, "include_superseded")
            voided_flag = True if include_voided is None else _as_bool(include_voided, "include_voided")
            size, skip = self._paging(limit, offset, 50, 200)
            rows = list(self.config.recorded_entries.values())
            if not superseded_flag:
                rows = [entry for entry in rows if entry.status == "current"]
            if not voided_flag:
                rows = [entry for entry in rows if not entry.voided]
            if start_date is not None:
                rows = [entry for entry in rows if entry.workout_date >= start_date.isoformat()]
            if end_date is not None:
                rows = [entry for entry in rows if entry.workout_date <= end_date.isoformat()]
            rows.sort(key=lambda entry: (entry.workout_date, entry.runner_log_entry_id, entry.source_entry_revision))
            page = rows[skip:skip + size]
            return {
                "items": [self._entry_payload(entry) for entry in page],
                "total": len(rows),
                "limit": size,
                "offset": skip,
            }
        except _Refusal as exc:
            return exc.payload()

    # -------------------------------------------------------------- summaries
    @staticmethod
    def _window(window_start, window_end) -> tuple:
        start = _as_date(window_start, "window_start")
        end = _as_date(window_end, "window_end")
        if start > end:
            raise _Refusal("invalid_window", "window_start must be on or before window_end.", "window_start")
        return start, end

    def _window_warnings(self, start: date, end: date, today: date, counted: int) -> List[str]:
        warnings: List[str] = []
        if end > today:
            warnings.append(f"window_end {end.isoformat()} is after the current local date {today.isoformat()}; issue_summary will refuse.")
        if (end - start).days + 1 > WINDOW_LENGTH_CAP_DAYS:
            warnings.append(f"window is longer than the {WINDOW_LENGTH_CAP_DAYS}-day cap; issue_summary will refuse.")
        if counted == 0:
            warnings.append("no counted entries fall inside this window; issue_summary will refuse.")
        if self._current_goal(self.config) is None:
            warnings.append("no current goal exists; issue_summary will refuse until set_goal records one.")
        return warnings

    @staticmethod
    def _summary_payload(summary: ProgressSummaryVersion) -> dict:
        return {
            "summary_reference": summary.summary_reference,
            "version_number": summary.version_number,
            "member_reference": summary.member_reference,
            "goal_reference": summary.goal_reference,
            "goal_version": summary.goal_version,
            "window_start": summary.window_start,
            "window_end": summary.window_end,
            "week_buckets": [bucket.model_dump() for bucket in summary.week_buckets],
            "total_distance_km": summary.total_distance_km,
            "session_count": summary.session_count,
            "distance_bearing_session_count": summary.distance_bearing_session_count,
            "average_pace_min_per_km": summary.average_pace_min_per_km,
            "average_pace_display": summary.average_pace_display,
            "longest_run_km": summary.longest_run_km,
            "sessions_by_workout_type": dict(summary.sessions_by_workout_type),
            "voided_entry_count": summary.voided_entry_count,
            "pinned_entries": [pin.model_dump() for pin in summary.pinned_entries],
            "runner_note": summary.runner_note,
            "status": summary.status,
            "issued_at": summary.issued_at,
            "superseded_at": summary.superseded_at,
            "superseded_reason_code": summary.superseded_reason_code,
            "superseded_by_summary_reference": summary.superseded_by_summary_reference,
            "withdrawn_at": summary.withdrawn_at,
            "withdrawn_reason_code": summary.withdrawn_reason_code,
        }

    @tool
    def preview_summary(self, window_start: str, window_end: str) -> dict:
        """Compute a window's progress metrics without persisting anything.

        Applies exactly the rules issue_summary uses: counted entries are the current revision
        of each entry with voided false whose workout date lies inside the inclusive window;
        weeks are Monday-Sunday ISO weeks clipped to the window and partial weeks are flagged;
        average pace is total duration divided by total distance over distance-bearing entries,
        to 2 decimals, null at zero distance. Nothing is written.

        Args:
            window_start: First local date of the window, inclusive, YYYY-MM-DD.
            window_end: Last local date of the window, inclusive, YYYY-MM-DD.

        Returns:
            Dict with the goal cited, week_buckets, total_distance_km, session_count,
            distance_bearing_session_count, average pace fields, longest_run_km,
            sessions_by_workout_type, voided_entry_count, pinned_entries and
            window_guard_warnings that would block issue_summary.
        """
        try:
            start, end = self._window(window_start, window_end)
            goal = self._current_goal(self.config)
            metrics = self._compute_metrics(self.config, start, end, goal)
            today = self._local_date(self.config)
            payload = self._metrics_payload(metrics)
            payload.update({
                "window_start": start.isoformat(),
                "window_end": end.isoformat(),
                "goal_reference": goal.goal_reference if goal else None,
                "goal_version": goal.goal_version if goal else None,
                "window_guard_warnings": self._window_warnings(start, end, today, metrics["session_count"]),
            })
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def issue_summary(self, window_start: str, window_end: str,
                      runner_note: Optional[str] = None) -> dict:
        """Issue an immutable numbered progress summary for a window.

        Pins the exact RunnerLog revisions counted, assigns the next summary reference and
        version number, and supersedes the previously issued version with reason
        summary_reissued while its shares stop being current. The new reference is written into
        the superseded_by_summary_reference of the version it replaces, including a version
        already retired by a basis change (entry correction, void, added entry or new goal), so
        every earlier reference links forward to its replacement. The goal cited is the current
        goal at issue time.

        Args:
            window_start: First local date of the window, inclusive, YYYY-MM-DD; typically
                2026-07-01 for the 1-19 July summary.
            window_end: Last local date of the window, inclusive, YYYY-MM-DD; not after the
                current local date.
            runner_note: Optional note shown to the coach with this version.

        Returns:
            The issued version with summary_reference, version_number, goal cited, window,
            week_buckets, metrics, pinned_entries, status, issued_at and
            superseded_summary_reference (the version this issue replaced); otherwise an error
            object and no state change.
        """
        try:
            start, end = self._window(window_start, window_end)
            note: Optional[str] = None
            if runner_note is not None:
                note = _as_str(runner_note, "runner_note")
            today = self._local_date(self.config)
            if end > today:
                raise _Refusal("window_in_future", f"window_end {end.isoformat()} is after the current local date {today.isoformat()}; no future-window summary may be issued.", "window_end")
            if (end - start).days + 1 > WINDOW_LENGTH_CAP_DAYS:
                raise _Refusal("window_too_long", f"The window exceeds the {WINDOW_LENGTH_CAP_DAYS}-day cap.", "window_start")
            goal = self._current_goal(self.config)
            if goal is None:
                raise _Refusal("goal_not_found", "No current goal exists; set one with set_goal before issuing a summary.")
            metrics = self._compute_metrics(self.config, start, end, goal)
            if metrics["session_count"] == 0:
                raise _Refusal(
                    "empty_window",
                    f"No counted entries fall inside {start.isoformat()} to {end.isoformat()}; record entries with record_entry_revision first.",
                    "window_start",
                )

            cfg = self.config.model_copy(deep=True)
            stamp = self._stamp(cfg)
            previous = self._standing_summary(cfg)
            reference = self._next_reference(cfg, cfg.summary_versions, "summary_seq", SUMMARY_PREFIX)
            version_number = 1
            if cfg.summary_versions:
                version_number = max(s.version_number for s in cfg.summary_versions.values()) + 1
            if previous is not None:
                previous.status = "superseded"
                previous.superseded_at = stamp
                if previous.superseded_reason_code is None:
                    previous.superseded_reason_code = "summary_reissued"
                previous.superseded_by_summary_reference = reference
                for share in cfg.shares.values():
                    if share.summary_reference == previous.summary_reference and share.status == "current":
                        share.status = "superseded"
                self._add_event(cfg, "summary_superseded", previous.summary_reference, stamp,
                                previous.superseded_reason_code,
                                f"Superseded by {reference}; the coach must read the current version.")

            # A version superseded earlier by a basis change (entry_corrected, entry_voided,
            # entry_added or goal_changed) still awaits the reference of its replacement. This
            # issue is that replacement, so resolve the dangling forward link on the most recent
            # such version instead of leaving it null.
            pending = [
                summary for summary in cfg.summary_versions.values()
                if summary.status == "superseded"
                and summary.superseded_by_summary_reference is None
            ]
            replaced_reference = previous.summary_reference if previous is not None else None
            if pending:
                pending.sort(key=lambda summary: summary.version_number)
                awaiting = pending[-1]
                awaiting.superseded_by_summary_reference = reference
                if replaced_reference is None:
                    replaced_reference = awaiting.summary_reference
                self._add_event(cfg, "summary_superseded", awaiting.summary_reference, stamp,
                                awaiting.superseded_reason_code,
                                f"Replacement {reference} issued; the coach must read the current version.")

            summary = ProgressSummaryVersion(
                summary_reference=reference,
                version_number=version_number,
                member_reference=cfg.profile.member_reference,
                goal_reference=goal.goal_reference,
                goal_version=goal.goal_version,
                window_start=start.isoformat(),
                window_end=end.isoformat(),
                week_buckets=metrics["week_buckets"],
                total_distance_km=metrics["total_distance_km"],
                session_count=metrics["session_count"],
                distance_bearing_session_count=metrics["distance_bearing_session_count"],
                average_pace_min_per_km=metrics["average_pace_min_per_km"],
                average_pace_display=metrics["average_pace_display"],
                longest_run_km=metrics["longest_run_km"],
                sessions_by_workout_type=metrics["sessions_by_workout_type"],
                voided_entry_count=metrics["voided_entry_count"],
                pinned_entries=metrics["pinned_entries"],
                runner_note=note,
                status="issued",
                issued_at=stamp,
            )
            cfg.summary_versions[reference] = summary
            self._add_event(cfg, "summary_issued", reference, stamp, None,
                            f"Version {version_number} issued for {start.isoformat()} to {end.isoformat()} citing goal {goal.goal_reference}.")
            self._install(cfg)
            payload = self._summary_payload(summary)
            payload["superseded_summary_reference"] = replaced_reference
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_summary_version(self, summary_reference: str) -> dict:
        """Read one summary version by its reference, including superseded and withdrawn ones.

        Read-only. Shows what the version pinned and whether it is still the planning basis, so
        the runner can confirm the reference she shared with the coach.

        Args:
            summary_reference: The summary version reference, e.g. ERC-SUM-0001, from
                issue_summary or list_summary_versions.

        Returns:
            The full version payload (goal cited, window, week_buckets, metrics,
            pinned_entries, status, supersession and withdrawal fields) plus is_current;
            otherwise an error object with code summary_not_found.
        """
        try:
            reference = _as_str(summary_reference, "summary_reference")
            summary = self.config.summary_versions.get(reference)
            if summary is None:
                raise _Refusal("summary_not_found", f"No summary version matches reference {reference}.", "summary_reference")
            payload = self._summary_payload(summary)
            payload["is_current"] = summary.status == "issued"
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_summary_versions(self, status: Optional[str] = None,
                              window_start: Optional[str] = None,
                              window_end: Optional[str] = None,
                              limit: Optional[int] = None,
                              offset: Optional[int] = None) -> dict:
        """List the runner's summary versions, newest version number first.

        Read-only. The window bounds filter by overlap: a version is returned when its own
        window overlaps the requested dates, so the runner can find the current version and the
        reference of an earlier one.

        Args:
            status: Optional filter, issued, superseded or withdrawn.
            window_start: Optional overlap lower bound, YYYY-MM-DD.
            window_end: Optional overlap upper bound, YYYY-MM-DD.
            limit: Maximum rows, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            Dict with items (summary_reference, version_number, goal cited, window, totals,
            status and supersession/withdrawal links) plus total, limit and offset.
        """
        try:
            if status is not None:
                status = _as_str(status, "status")
                if status not in SUMMARY_STATUSES:
                    raise _Refusal("invalid_status", "status must be issued, superseded or withdrawn.", "status")
            lower = _as_date(window_start, "window_start") if window_start is not None else None
            upper = _as_date(window_end, "window_end") if window_end is not None else None
            if lower is not None and upper is not None and lower > upper:
                raise _Refusal("invalid_window", "window_start must be on or before window_end.", "window_start")
            size, skip = self._paging(limit, offset, 20, 100)
            rows = sorted(self.config.summary_versions.values(), key=lambda s: s.version_number, reverse=True)
            if status is not None:
                rows = [summary for summary in rows if summary.status == status]
            if lower is not None:
                rows = [summary for summary in rows if summary.window_end >= lower.isoformat()]
            if upper is not None:
                rows = [summary for summary in rows if summary.window_start <= upper.isoformat()]
            page = rows[skip:skip + size]
            return {
                "items": [self._summary_row(summary) for summary in page],
                "total": len(rows),
                "limit": size,
                "offset": skip,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def withdraw_summary(self, summary_reference: str, reason_code: str, reason_note: str) -> dict:
        """Retire an issued summary version issued on the wrong window or under the wrong goal.

        The version becomes withdrawn, keeps every metric and pinned source revision readable
        for audit, and can no longer be shared. Every share pointing at it becomes withdrawn
        with reason version_withdrawn. A superseded version cannot be withdrawn; issue a new
        version instead.

        Args:
            summary_reference: The issued version to retire, e.g. ERC-SUM-0001.
            reason_code: One of window_mistyped, goal_mistyped, other_mistake.
            reason_note: Short explanation kept with the withdrawal.

        Returns:
            The version's reference, version_number, status withdrawn, withdrawal fields and
            withdrawn_share_references; otherwise an error object and no state change.
        """
        try:
            reference = _as_str(summary_reference, "summary_reference")
            reason = _as_str(reason_code, "reason_code")
            if reason not in SUMMARY_WITHDRAWAL_REASON_CODES:
                raise _Refusal("invalid_reason_code", "reason_code must be one of " + ", ".join(SUMMARY_WITHDRAWAL_REASON_CODES) + ".", "reason_code")
            note = _as_str(reason_note, "reason_note")
            if not note.strip():
                raise _Refusal("invalid_reason_note", "reason_note must not be blank.", "reason_note")
            summary = self.config.summary_versions.get(reference)
            if summary is None:
                raise _Refusal("summary_not_found", f"No summary version matches reference {reference}.", "summary_reference")
            if summary.status == "withdrawn":
                raise _Refusal("summary_already_withdrawn", f"{reference} is already withdrawn.", "summary_reference")
            if summary.status == "superseded":
                raise _Refusal("summary_superseded", f"{reference} is superseded, not issued; issue a new version instead of withdrawing it.", "summary_reference")

            cfg = self.config.model_copy(deep=True)
            stamp = self._stamp(cfg)
            target = cfg.summary_versions[reference]
            target.status = "withdrawn"
            target.withdrawn_at = stamp
            target.withdrawn_reason_code = reason
            withdrawn_shares: List[str] = []
            for share in cfg.shares.values():
                if share.summary_reference == reference and share.status != "withdrawn":
                    share.status = "withdrawn"
                    share.withdrawn_at = stamp
                    share.withdrawn_reason_code = "version_withdrawn"
                    withdrawn_shares.append(share.share_reference)
            self._add_event(cfg, "summary_withdrawn", reference, stamp, reason, note)
            self._install(cfg)
            return {
                "summary_reference": target.summary_reference,
                "version_number": target.version_number,
                "status": target.status,
                "is_current": False,
                "withdrawn_at": target.withdrawn_at,
                "withdrawn_reason_code": target.withdrawn_reason_code,
                "superseded_at": target.superseded_at,
                "superseded_reason_code": target.superseded_reason_code,
                "superseded_by_summary_reference": target.superseded_by_summary_reference,
                "withdrawn_share_references": withdrawn_shares,
            }
        except _Refusal as exc:
            return exc.payload()

    # ----------------------------------------------------------------- shares
    @tool
    def share_summary(self, summary_reference: str, shared_with_coach_reference: str,
                      share_note: Optional[str] = None) -> dict:
        """Share one exact issued summary version with the runner's coach.

        Only the runner's current issued version can be shared, and the recipient must be the
        coach reference on her profile. The share is fixed to that one immutable version: it
        never re-points to a newer version, so the coach always retrieves what was sent.

        Args:
            summary_reference: The issued version to share, e.g. ERC-SUM-0001.
            shared_with_coach_reference: Recipient coach reference; must equal the profile's
                coach_reference from get_runner_profile.
            share_note: Optional note shown to the coach with the share.

        Returns:
            Dict with share_reference (the key the coach retrieves by), summary_reference,
            version_number, member_reference, shared_with_coach_reference, shared_at,
            share_note and status; otherwise an error object and no state change.
        """
        try:
            reference = _as_str(summary_reference, "summary_reference")
            coach = _as_str(shared_with_coach_reference, "shared_with_coach_reference")
            note: Optional[str] = None
            if share_note is not None:
                note = _as_str(share_note, "share_note")
            if coach != self.config.profile.coach_reference:
                raise _Refusal(
                    "invalid_recipient",
                    f"shared_with_coach_reference must equal the profile coach_reference {self.config.profile.coach_reference}.",
                    "shared_with_coach_reference",
                )
            summary = self.config.summary_versions.get(reference)
            if summary is None:
                raise _Refusal("summary_not_found", f"No summary version matches reference {reference}.", "summary_reference")
            if summary.status != "issued":
                raise _Refusal(
                    "summary_not_shareable",
                    f"{reference} is {summary.status}; share the current issued version instead.",
                    "summary_reference",
                )
            standing = self._standing_summary(self.config)
            if standing is None or standing.summary_reference != reference:
                raise _Refusal("summary_not_shareable", f"{reference} is not the current planning basis; share the current issued version instead.", "summary_reference")

            cfg = self.config.model_copy(deep=True)
            stamp = self._stamp(cfg)
            share_reference = self._next_reference(cfg, cfg.shares, "share_seq", SHARE_PREFIX)
            share = SummaryShare(
                share_reference=share_reference,
                member_reference=cfg.profile.member_reference,
                summary_reference=summary.summary_reference,
                version_number=summary.version_number,
                shared_with_coach_reference=coach,
                shared_at=stamp,
                share_note=note,
                status="current",
            )
            cfg.shares[share_reference] = share
            self._add_event(cfg, "share_created", share_reference, stamp, None,
                            f"Summary {summary.summary_reference} version {summary.version_number} shared with {coach}.")
            self._install(cfg)
            payload = self._share_row(share)
            payload["member_reference"] = share.member_reference
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_shared_summary(self, share_reference: str) -> dict:
        """Read a share exactly as the coach receives it, including whether it is current.

        Read-only. Resolves the share reference to the one immutable version it named, with the
        goal it cited, the window, weekly buckets, metrics, pinned source revisions and runner
        note. A superseded or withdrawn share stays readable; is_current is true only while both
        the share and its version are current, and superseded_by_summary_reference points at the
        replacement once a newer version has been issued.

        Args:
            share_reference: The share reference the coach was given, e.g. ERC-SHARE-0001.

        Returns:
            Dict with share_reference, share_status, summary_reference, version_number,
            is_current, recipient, shared_at, share_note, the goal and event it cites, window,
            week_buckets, metrics, pinned_entries, runner_note and
            superseded_by_summary_reference; otherwise an error object.
        """
        try:
            reference = _as_str(share_reference, "share_reference")
            share = self.config.shares.get(reference)
            if share is None:
                raise _Refusal("share_not_found", f"No share matches reference {reference}.", "share_reference")
            summary = self.config.summary_versions.get(share.summary_reference)
            if summary is None:  # pragma: no cover
                raise _Refusal("summary_not_found", f"Share {reference} points at missing summary {share.summary_reference}.", "share_reference")
            goal = self.config.goal_versions.get(summary.goal_reference)
            return {
                "share_reference": share.share_reference,
                "share_status": share.status,
                "summary_reference": share.summary_reference,
                "version_number": share.version_number,
                "is_current": share.status == "current" and summary.status == "issued",
                "member_reference": share.member_reference,
                "shared_with_coach_reference": share.shared_with_coach_reference,
                "shared_at": share.shared_at,
                "share_note": share.share_note,
                "goal_reference": summary.goal_reference,
                "goal_version": summary.goal_version,
                "target_event_reference": goal.target_event_reference if goal else None,
                "target_event_name": goal.target_event_name if goal else None,
                "target_event_date": goal.target_event_date if goal else None,
                "window_start": summary.window_start,
                "window_end": summary.window_end,
                "week_buckets": [bucket.model_dump() for bucket in summary.week_buckets],
                "total_distance_km": summary.total_distance_km,
                "session_count": summary.session_count,
                "distance_bearing_session_count": summary.distance_bearing_session_count,
                "average_pace_min_per_km": summary.average_pace_min_per_km,
                "average_pace_display": summary.average_pace_display,
                "longest_run_km": summary.longest_run_km,
                "sessions_by_workout_type": dict(summary.sessions_by_workout_type),
                "voided_entry_count": summary.voided_entry_count,
                "pinned_entries": [pin.model_dump() for pin in summary.pinned_entries],
                "runner_note": summary.runner_note,
                "summary_status": summary.status,
                "superseded_by_summary_reference": summary.superseded_by_summary_reference,
                "withdrawn_at": share.withdrawn_at,
                "withdrawn_reason_code": share.withdrawn_reason_code,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def withdraw_share(self, share_reference: str, reason_code: str, reason_note: str) -> dict:
        """Withdraw a share sent to the wrong recipient or shared prematurely.

        The share becomes withdrawn and stops being current for the coach; the summary version
        itself is untouched and stays shareable again while it remains the planning basis.

        Args:
            share_reference: The share to withdraw, from share_summary or list_shares.
            reason_code: One of recipient_mistyped, premature_share, other_mistake.
            reason_note: Short explanation kept with the withdrawal.

        Returns:
            Dict with share_reference, summary_reference, version_number, status withdrawn,
            withdrawn_at, withdrawn_reason_code and the version's summary_status; otherwise an
            error object and no state change.
        """
        try:
            reference = _as_str(share_reference, "share_reference")
            reason = _as_str(reason_code, "reason_code")
            if reason not in SHARE_WITHDRAWAL_REASON_CODES:
                raise _Refusal("invalid_reason_code", "reason_code must be one of " + ", ".join(SHARE_WITHDRAWAL_REASON_CODES) + ".", "reason_code")
            note = _as_str(reason_note, "reason_note")
            if not note.strip():
                raise _Refusal("invalid_reason_note", "reason_note must not be blank.", "reason_note")
            share = self.config.shares.get(reference)
            if share is None:
                raise _Refusal("share_not_found", f"No share matches reference {reference}.", "share_reference")
            if share.status == "withdrawn":
                raise _Refusal("share_already_withdrawn", f"{reference} is already withdrawn.", "share_reference")

            cfg = self.config.model_copy(deep=True)
            stamp = self._stamp(cfg)
            target = cfg.shares[reference]
            target.status = "withdrawn"
            target.withdrawn_at = stamp
            target.withdrawn_reason_code = reason
            summary = cfg.summary_versions.get(target.summary_reference)
            self._add_event(cfg, "share_withdrawn", reference, stamp, reason, note)
            self._install(cfg)
            return {
                "share_reference": target.share_reference,
                "summary_reference": target.summary_reference,
                "version_number": target.version_number,
                "status": target.status,
                "withdrawn_at": target.withdrawn_at,
                "withdrawn_reason_code": target.withdrawn_reason_code,
                "summary_status": summary.status if summary else None,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_shares(self, status: Optional[str] = None, summary_reference: Optional[str] = None,
                    limit: Optional[int] = None, offset: Optional[int] = None) -> dict:
        """List the shares the runner has created, most recent first.

        Read-only, so the runner can find a share reference to inspect or withdraw.

        Args:
            status: Optional filter, current, superseded or withdrawn.
            summary_reference: Optional filter to the shares of one summary version.
            limit: Maximum rows, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            Dict with items (share_reference, summary_reference, version_number, recipient,
            shared_at, share_note, status, withdrawal fields) plus total, limit and offset.
        """
        try:
            if status is not None:
                status = _as_str(status, "status")
                if status not in SHARE_STATUSES:
                    raise _Refusal("invalid_status", "status must be current, superseded or withdrawn.", "status")
            summary_filter: Optional[str] = None
            if summary_reference is not None:
                summary_filter = _as_str(summary_reference, "summary_reference")
            size, skip = self._paging(limit, offset, 20, 100)
            rows = list(self.config.shares.values())
            if status is not None:
                rows = [share for share in rows if share.status == status]
            if summary_filter is not None:
                rows = [share for share in rows if share.summary_reference == summary_filter]
            rows.sort(key=lambda share: (share.shared_at, share.share_reference), reverse=True)
            page = rows[skip:skip + size]
            return {
                "items": [self._share_row(share) for share in page],
                "total": len(rows),
                "limit": size,
                "offset": skip,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_summary_events(self, event_kind: Optional[str] = None,
                            subject_reference: Optional[str] = None,
                            limit: Optional[int] = None, offset: Optional[int] = None) -> dict:
        """Show the append-only activity trail, newest event first.

        Read-only. Lets the runner see why a summary version stopped being the planning basis
        and what replaced it. Events are internal audit records, not a handoff payload.

        Args:
            event_kind: Optional filter, e.g. summary_superseded or share_created; see
                get_reference_data for the full catalog of activity kinds.
            subject_reference: Optional filter to one goal, entry, summary or share reference.
            limit: Maximum rows, default 50, maximum 200.
            offset: Rows to skip, default 0.

        Returns:
            Dict with items (event_kind, subject_reference, occurred_at, reason_code, note)
            plus total, limit and offset.
        """
        try:
            kind: Optional[str] = None
            if event_kind is not None:
                kind = _as_str(event_kind, "event_kind")
                if kind not in EVENT_KINDS:
                    raise _Refusal("invalid_event_kind", "event_kind is not in the catalog; call get_reference_data for supported kinds.", "event_kind")
            subject: Optional[str] = None
            if subject_reference is not None:
                subject = _as_str(subject_reference, "subject_reference")
            size, skip = self._paging(limit, offset, 50, 200)
            rows = list(self.config.events)
            if kind is not None:
                rows = [event for event in rows if event.event_kind == kind]
            if subject is not None:
                rows = [event for event in rows if event.subject_reference == subject]
            rows.sort(key=lambda event: (event.occurred_at, event.event_seq), reverse=True)
            page = rows[skip:skip + size]
            return {
                "items": [
                    {
                        "event_kind": event.event_kind,
                        "subject_reference": event.subject_reference,
                        "occurred_at": event.occurred_at,
                        "reason_code": event.reason_code,
                        "note": event.note,
                    }
                    for event in page
                ],
                "total": len(rows),
                "limit": size,
                "offset": skip,
            }
        except _Refusal as exc:
            return exc.payload()


DATABASE_SCHEMA = [
    RunnerProfile,
    GoalVersion,
    TranscriptionCorrection,
    RecordedWorkoutEntry,
    WeekBucket,
    PinnedEntry,
    ProgressSummaryVersion,
    SummaryShare,
    SummaryEvent,
    GoalBoardState,
]

TOOL_CLASS = GoalBoard
