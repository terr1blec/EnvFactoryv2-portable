"""CareFacts - Ridgeway Community Clinic keyed allergy and medication fact console.

The clinical data steward's console for fictional patient Nora Whitfield's spring 2026
follow-up episode. It owns keyed allergy and medication facts with effective dates and an
append-only version chain, serving the current keyed view separately from the full
amendment, withdrawal and reinstatement history. All content is fictional record
transcription; no clinical advice, interaction check or dose judgement is produced.
"""

import hashlib
import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


STEWARD = "Ridgeway clinical data steward"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"
STATE_VALUES = ("Active", "Amended", "Withdrawn")
CURRENT_STATES = ("Active", "Amended")
CATEGORY_VALUES = ("medication", "allergy")

# ---------------------------------------------------------------------------
# small pure helpers (never touch state)
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _parse_instant(value: str) -> Tuple[datetime, bool]:
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.strip()
    if not text:
        raise ValueError("instant must not be blank")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return parsed, parsed.tzinfo is not None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def _local_dst_bounds(year: int) -> Tuple[datetime, datetime]:
    return (
        datetime.combine(_nth_sunday(year, 3, 2), time(2, 0)),
        datetime.combine(_nth_sunday(year, 11, 1), time(2, 0)),
    )


def _local_to_utc(local_dt: datetime) -> datetime:
    naive = local_dt.replace(tzinfo=None)
    start, end = _local_dst_bounds(naive.year)
    offset = 7 if start <= naive < end else 8
    return naive.replace(tzinfo=timezone.utc) + timedelta(hours=offset)


def _pacific_date_of(utc_dt: datetime) -> date:
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=timezone.utc)
    utc_dt = utc_dt.astimezone(timezone.utc)
    start, end = _local_dst_bounds(utc_dt.year)
    start_utc = start.replace(tzinfo=timezone.utc) + timedelta(hours=8)
    end_utc = end.replace(tzinfo=timezone.utc) + timedelta(hours=7)
    offset = 7 if start_utc <= utc_dt < end_utc else 8
    return (utc_dt - timedelta(hours=offset)).date()


def _instant_utc(value: str) -> datetime:
    parsed, aware = _parse_instant(value)
    if aware:
        return parsed.astimezone(timezone.utc)
    return _local_to_utc(parsed)


def _iso_z(utc_dt: datetime) -> str:
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=timezone.utc)
    utc_dt = utc_dt.astimezone(timezone.utc)
    stamp = utc_dt.strftime("%Y-%m-%dT%H:%M:%S")
    if utc_dt.microsecond:
        stamp = stamp + ".%06d" % utc_dt.microsecond
    return stamp + "Z"


def _require_iso_date_text(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("must be a YYYY-MM-DD calendar date string")
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("must be a YYYY-MM-DD calendar date (%s)" % exc)
    if parsed.isoformat() != text:
        raise ValueError("must be a zero-padded YYYY-MM-DD calendar date")
    return text


def _num(value: Optional[float]):
    if value is None:
        return None
    whole = int(value)
    return whole if float(whole) == value else value


def _snapshot_line(version: "FactVersion") -> str:
    return "%s | %s | %s as of %s" % (
        version.key_label,
        version.value_text,
        version.state,
        version.effective_date,
    )


def _fingerprint(utc_dt: datetime, rows: List[dict]) -> str:
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=timezone.utc)
    compact = utc_dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S") + "Z"
    basis = "|".join("%s:%s" % (row["key_label"], row["record_version"]) for row in rows)
    digest = hashlib.sha256(("%s|%s" % (compact, basis)).encode("utf-8")).hexdigest()[:8]
    return "sfp-%s-%d-%s" % (compact, len(rows), digest)


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class PatientEpisode(BaseModel):
    """The fixed shared chart identity; seeded once and never created or edited."""

    patient_name: str = Field(description="Patient display name, 'Nora Whitfield'.")
    episode_label: str = Field(description="Episode label, 'spring 2026 follow-up'.")
    period_start: str = Field(description="Episode start date, 2026-03-01.")
    period_end: str = Field(description="Episode end date, 2026-07-15.")
    clinic: str = Field(description="Fictional clinic display name.")
    locality: str = Field(description="Clinic locality, 'Portland, Oregon, USA'.")
    time_zone: str = Field(description="Clinic time zone, America/Los_Angeles.")

    @field_validator("period_start", "period_end")
    @classmethod
    def _dates(cls, value: str) -> str:
        return _require_iso_date_text(value)


class KeyedFact(BaseModel):
    """One keyed allergy or medication fact for the episode (newest-version pointer)."""

    key_label: str = Field(description="Canonical business key, unique per episode.")
    category: Literal["medication", "allergy"] = Field(description="Fact category.")
    record_version: int = Field(ge=1, description="Version number of the newest FactVersion.")
    latest_state: Literal["Active", "Amended", "Withdrawn"] = Field(
        description="State of the newest FactVersion."
    )
    latest_effective_date: str = Field(description="Effective date of the newest version.")


class FactVersion(BaseModel):
    """Immutable recorded version of a keyed fact; never edited, never removed."""

    version_id: str = Field(description="Storage key: '<key_label>#<version>'.")
    key_label: str = Field(description="Canonical business key this version belongs to.")
    version: int = Field(ge=1, description="Positive, monotonic per key.")
    state: Literal["Active", "Amended", "Withdrawn"] = Field(description="Entry state.")
    value_text: str = Field(description="Transcribed value line.")
    dose_value: Optional[float] = Field(default=None, gt=0, description="Quantified dose.")
    dose_unit: Optional[str] = Field(default=None, description="Unit exactly as supplied.")
    effective_date: str = Field(description="Date the value/state took effect (YYYY-MM-DD).")
    asserted_at: str = Field(description="Instant the version was recorded.")
    asserted_by: str = Field(description="Steward attribution.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediate predecessor version in the key chain."
    )
    note: Optional[str] = Field(default=None, description="Short transcription note.")
    evidence_reference: str = Field(description="Supplied fictional source line transcribed.")

    @field_validator("effective_date")
    @classmethod
    def _date(cls, value: str) -> str:
        return _require_iso_date_text(value)

    @field_validator("asserted_at")
    @classmethod
    def _instant(cls, value: str) -> str:
        try:
            _parse_instant(value)
        except ValueError as exc:
            raise ValueError("must be an ISO-8601 instant (%s)" % exc)
        return value

    @field_validator("version_id")
    @classmethod
    def _version_id(cls, value: str) -> str:
        if "#" not in value:
            raise ValueError("version_id must be '<key_label>#<version>'")
        return value


# ---------------------------------------------------------------------------
# opening fixtures (shared dated opening state, 2026-07-20T14:00:00Z)
# ---------------------------------------------------------------------------

_OPENING_EPISODE: Dict[str, str] = {
    "patient_name": "Nora Whitfield",
    "episode_label": "spring 2026 follow-up",
    "period_start": "2026-03-01",
    "period_end": "2026-07-15",
    "clinic": "Ridgeway Community Clinic",
    "locality": "Portland, Oregon, USA",
    "time_zone": "America/Los_Angeles",
}

_OPENING_FACTS: List[Dict[str, object]] = [
    {
        "key_label": "amlodipine",
        "category": "medication",
        "record_version": 2,
        "latest_state": "Amended",
        "latest_effective_date": "2026-06-10",
    },
    {
        "key_label": "metformin",
        "category": "medication",
        "record_version": 1,
        "latest_state": "Active",
        "latest_effective_date": "2026-02-12",
    },
    {
        "key_label": "omeprazole",
        "category": "medication",
        "record_version": 2,
        "latest_state": "Withdrawn",
        "latest_effective_date": "2026-07-02",
    },
    {
        "key_label": "penicillin allergy",
        "category": "allergy",
        "record_version": 2,
        "latest_state": "Amended",
        "latest_effective_date": "2026-07-08",
    },
]

_OPENING_VERSIONS: List[Dict[str, object]] = [
    {
        "version_id": "amlodipine#1",
        "key_label": "amlodipine",
        "version": 1,
        "state": "Active",
        "value_text": "5 mg by mouth once daily",
        "dose_value": 5.0,
        "dose_unit": "mg",
        "effective_date": "2026-03-04",
        "asserted_at": "2026-03-04T18:05:00Z",
        "asserted_by": STEWARD,
        "supersedes_version": None,
        "note": None,
        "evidence_reference": "March 2026 prescription record supplied 2026-03-04",
    },
    {
        "version_id": "amlodipine#2",
        "key_label": "amlodipine",
        "version": 2,
        "state": "Amended",
        "value_text": "10 mg by mouth once daily",
        "dose_value": 10.0,
        "dose_unit": "mg",
        "effective_date": "2026-06-10",
        "asserted_at": "2026-06-10T18:05:00Z",
        "asserted_by": STEWARD,
        "supersedes_version": 1,
        "note": "dose changed 5 mg -> 10 mg effective 2026-06-10",
        "evidence_reference": "June 2026 visit note supplied 2026-06-10",
    },
    {
        "version_id": "metformin#1",
        "key_label": "metformin",
        "version": 1,
        "state": "Active",
        "value_text": "500 mg by mouth twice daily",
        "dose_value": 500.0,
        "dose_unit": "mg",
        "effective_date": "2026-02-12",
        "asserted_at": "2026-02-12T17:40:00Z",
        "asserted_by": STEWARD,
        "supersedes_version": None,
        "note": None,
        "evidence_reference": "February 2026 prescription record supplied 2026-02-12",
    },
    {
        "version_id": "omeprazole#1",
        "key_label": "omeprazole",
        "version": 1,
        "state": "Active",
        "value_text": "20 mg by mouth once daily",
        "dose_value": 20.0,
        "dose_unit": "mg",
        "effective_date": "2026-03-04",
        "asserted_at": "2026-03-04T17:20:00Z",
        "asserted_by": STEWARD,
        "supersedes_version": None,
        "note": None,
        "evidence_reference": "March 2026 prescription record supplied 2026-03-04",
    },
    {
        "version_id": "omeprazole#2",
        "key_label": "omeprazole",
        "version": 2,
        "state": "Withdrawn",
        "value_text": "20 mg by mouth once daily",
        "dose_value": 20.0,
        "dose_unit": "mg",
        "effective_date": "2026-07-02",
        "asserted_at": "2026-07-02T19:02:00Z",
        "asserted_by": STEWARD,
        "supersedes_version": 1,
        "note": "withdrawn 2026-07-02 per supplied prescription record",
        "evidence_reference": "July 2026 prescription record supplied 2026-07-02",
    },
    {
        "version_id": "penicillin allergy#1",
        "key_label": "penicillin allergy",
        "version": 1,
        "state": "Active",
        "value_text": "Penicillin - hives reported after an amoxicillin dose.",
        "dose_value": None,
        "dose_unit": None,
        "effective_date": "2026-03-04",
        "asserted_at": "2026-03-04T16:10:00Z",
        "asserted_by": STEWARD,
        "supersedes_version": None,
        "note": None,
        "evidence_reference": "March 2026 allergy note supplied 2026-03-04",
    },
    {
        "version_id": "penicillin allergy#2",
        "key_label": "penicillin allergy",
        "version": 2,
        "state": "Amended",
        "value_text": "Penicillin - rash and hives reported after an oral dose.",
        "dose_value": None,
        "dose_unit": None,
        "effective_date": "2026-07-08",
        "asserted_at": "2026-07-08T16:40:00Z",
        "asserted_by": STEWARD,
        "supersedes_version": 1,
        "note": "wording revised 2026-07-08",
        "evidence_reference": "July 2026 allergy note supplied 2026-07-08",
    },
]


def _opening_facts() -> Dict[str, KeyedFact]:
    return {str(row["key_label"]): KeyedFact(**row) for row in _OPENING_FACTS}


def _opening_versions() -> Dict[str, FactVersion]:
    return {str(row["version_id"]): FactVersion(**row) for row in _OPENING_VERSIONS}


class MainModel(BaseModel):
    """Complete CareFacts state; a valid opening state is produced from an empty dict."""

    current_time: str = Field(
        default=INITIAL_TIME,
        description="Runtime-owned clock; every write is stamped with this instant.",
    )
    episode: PatientEpisode = Field(
        default_factory=lambda: PatientEpisode(**_OPENING_EPISODE),
        description="Fixed shared chart identity.",
    )
    facts: Dict[str, KeyedFact] = Field(
        default_factory=_opening_facts,
        description="Keyed facts, stored under each row's key_label.",
    )
    versions: Dict[str, FactVersion] = Field(
        default_factory=_opening_versions,
        description="Immutable fact versions, stored under each row's version_id.",
    )


# ---------------------------------------------------------------------------
# authoring policy and domain validation hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/facts", "/versions"],
    "advance": [],
    "protected": ["/current_time", "/episode"],
    "collections": {
        "/facts": {"key": "key_label"},
        "/versions": {"key": "version_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: fixed identity, sound version chains."""
    if not isinstance(after, dict):
        raise ValueError("state must be a JSON object")
    before_episode = before.get("episode") or {}
    episode = after.get("episode") or {}
    if not isinstance(episode, dict):
        raise ValueError("episode must be a JSON object carrying the fixed chart identity")
    for field_name in (
        "patient_name",
        "episode_label",
        "period_start",
        "period_end",
        "clinic",
        "locality",
        "time_zone",
    ):
        value = episode.get(field_name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("episode field '%s' must be a non-blank string" % field_name)
    if mode != "seed" and episode != before_episode:
        raise ValueError(
            "episode is protected: only the seeded patient 'Nora Whitfield' episode "
            "'spring 2026 follow-up' identity is accepted"
        )
    try:
        period_start = date.fromisoformat(episode["period_start"])
        period_end = date.fromisoformat(episode["period_end"])
    except ValueError as exc:
        raise ValueError("episode period dates must be YYYY-MM-DD: %s" % exc)
    if period_start > period_end:
        raise ValueError(
            "episode period_start %s is after period_end %s"
            % (episode["period_start"], episode["period_end"])
        )
    clock = after.get("current_time")
    if not isinstance(clock, str):
        raise ValueError("current_time must be an ISO-8601 instant string")
    try:
        today = _pacific_date_of(_instant_utc(clock)).isoformat()
    except ValueError as exc:
        raise ValueError("current_time must be an ISO-8601 instant: %s" % exc)

    facts = after.get("facts")
    versions = after.get("versions")
    if not isinstance(facts, dict) or not isinstance(versions, dict):
        raise ValueError("/facts and /versions must be JSON objects keyed by key_label and version_id")

    folded: Dict[str, str] = {}
    for label, fact_row in facts.items():
        if not isinstance(fact_row, dict):
            raise ValueError("fact '%s' must be a JSON object" % label)
        if fact_row.get("key_label") != label:
            raise ValueError(
                "fact stored under '/facts/%s' must carry key_label '%s', not %r"
                % (label, label, fact_row.get("key_label"))
            )
        key = str(label).strip().casefold()
        if key in folded:
            raise ValueError(
                "key labels '%s' and '%s' collide after trimming and case-folding; one label per fact"
                % (folded[key], label)
            )
        folded[key] = str(label)
        category = fact_row.get("category")
        if category not in CATEGORY_VALUES:
            raise ValueError(
                "fact '%s' category %r must be one of %s"
                % (label, category, ", ".join(CATEGORY_VALUES))
            )
        total = fact_row.get("record_version")
        if isinstance(total, bool) or not isinstance(total, int) or total < 1:
            raise ValueError("fact '%s' record_version must be a positive integer" % label)
        previous_date = None
        last_row = None
        for number in range(1, total + 1):
            version_id = "%s#%d" % (label, number)
            version_row = versions.get(version_id)
            if not isinstance(version_row, dict):
                raise ValueError(
                    "fact '%s' declares record_version %d but version %d ('%s') is missing from /versions"
                    % (label, total, number, version_id)
                )
            last_row = version_row
            if version_row.get("version_id") != version_id:
                raise ValueError("version '%s' must carry version_id '%s'" % (version_id, version_id))
            if version_row.get("key_label") != label:
                raise ValueError("version '%s' must carry key_label '%s'" % (version_id, label))
            if version_row.get("version") != number:
                raise ValueError("version '%s' must carry version %d" % (version_id, number))
            state = version_row.get("state")
            if state not in STATE_VALUES:
                raise ValueError(
                    "version '%s' state %r must be one of %s"
                    % (version_id, state, ", ".join(STATE_VALUES))
                )
            try:
                effective = _require_iso_date_text(version_row.get("effective_date") or "")
            except ValueError as exc:
                raise ValueError("version '%s' effective_date is invalid: %s" % (version_id, exc))
            if effective > today:
                raise ValueError(
                    "version '%s' effective_date %s is later than the Pacific date %s of current_time"
                    % (version_id, effective, today)
                )
            if previous_date is not None and effective < previous_date:
                raise ValueError(
                    "version '%s' effective_date %s is earlier than its predecessor's %s"
                    % (version_id, effective, previous_date)
                )
            previous_date = effective
            expected_previous = None if number == 1 else number - 1
            if version_row.get("supersedes_version") != expected_previous:
                raise ValueError(
                    "version '%s' supersedes_version must be %r"
                    % (version_id, expected_previous)
                )
            value_text = version_row.get("value_text")
            if not isinstance(value_text, str) or not value_text.strip():
                raise ValueError("version '%s' value_text must be a non-blank string" % version_id)
            evidence = version_row.get("evidence_reference")
            if not isinstance(evidence, str) or not evidence.strip():
                raise ValueError(
                    "version '%s' evidence_reference must name the supplied fictional source line"
                    % version_id
                )
            dose_value = version_row.get("dose_value")
            dose_unit = version_row.get("dose_unit")
            if category == "allergy":
                if dose_value is not None or dose_unit is not None:
                    raise ValueError(
                        "allergy fact '%s' version %d must not carry dose_value/dose_unit"
                        % (label, number)
                    )
            else:
                if (dose_value is None) != (dose_unit is None):
                    raise ValueError(
                        "medication fact '%s' version %d must carry dose_value and dose_unit together"
                        % (label, number)
                    )
                if dose_value is not None:
                    if (
                        isinstance(dose_value, bool)
                        or not isinstance(dose_value, (int, float))
                        or not math.isfinite(float(dose_value))
                        or float(dose_value) <= 0
                    ):
                        raise ValueError(
                            "medication fact '%s' version %d dose_value must be a finite number greater than zero"
                            % (label, number)
                        )
        if last_row.get("state") != fact_row.get("latest_state"):
            raise ValueError(
                "fact '%s' latest_state %r must match its newest version's state %r"
                % (label, fact_row.get("latest_state"), last_row.get("state"))
            )
        if last_row.get("effective_date") != fact_row.get("latest_effective_date"):
            raise ValueError(
                "fact '%s' latest_effective_date %r must match its newest version's date %r"
                % (label, fact_row.get("latest_effective_date"), last_row.get("effective_date"))
            )

    for version_id, version_row in versions.items():
        if not isinstance(version_row, dict):
            raise ValueError("version '%s' must be a JSON object" % version_id)
        label = version_row.get("key_label")
        if label not in facts:
            raise ValueError(
                "version '%s' belongs to key '%s' which is missing from /facts" % (version_id, label)
            )
        if version_id != "%s#%s" % (label, version_row.get("version")):
            raise ValueError(
                "version stored under '/versions/%s' must be keyed as '%s#%s'"
                % (version_id, label, version_row.get("version"))
            )

    if mode != "seed":
        for version_id, version_row in (before.get("versions") or {}).items():
            if versions.get(version_id) != version_row:
                raise ValueError(
                    "committed fact version '%s' is append-only history and cannot be rewritten; "
                    "add a new version instead" % version_id
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class CareFacts:
    """CareFacts clinical data steward console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock -------------------------------------------------------------
    def _clock_utc(self) -> datetime:
        return _instant_utc(self.config.current_time)

    def _as_of_out(self) -> str:
        return _iso_z(self._clock_utc())

    def _today(self) -> date:
        return _pacific_date_of(self._clock_utc())

    # -- argument checks ---------------------------------------------------
    def _require_text(self, value, field: str, strip: bool = False):
        if not isinstance(value, str):
            return None, _error("invalid_request", "%s must be a string." % field, field)
        if not value.strip():
            return None, _error("invalid_request", "%s must not be blank." % field, field)
        return (value.strip() if strip else value), None

    def _require_int(self, value, field: str):
        if isinstance(value, bool) or not isinstance(value, int):
            return None, _error("invalid_request", "%s must be a JSON integer." % field, field)
        return value, None

    def _require_choice(self, value, field: str, allowed: Tuple[str, ...]):
        if not isinstance(value, str) or value.strip() not in allowed:
            return None, _error(
                "invalid_request", "%s must be one of %s." % (field, ", ".join(allowed)), field
            )
        return value.strip(), None

    def _effective_date_arg(self, value, latest: Optional[str]):
        if not isinstance(value, str):
            return None, _error(
                "invalid_request", "effective_date must be a YYYY-MM-DD calendar date string.",
                "effective_date",
            )
        text = value.strip()
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            return None, _error(
                "invalid_request",
                "effective_date must be a zero-padded YYYY-MM-DD calendar date, e.g. 2026-07-02.",
                "effective_date",
            )
        if parsed.isoformat() != text:
            return None, _error(
                "invalid_request",
                "effective_date must be a zero-padded YYYY-MM-DD calendar date, e.g. 2026-07-02.",
                "effective_date",
            )
        today = self._today()
        if parsed > today:
            return None, _error(
                "business_rule",
                "effective_date %s is later than the Pacific date %s of the operator's current "
                "time %s; record only dates that have already occurred."
                % (text, today.isoformat(), self._as_of_out()),
                "effective_date",
            )
        if latest is not None and parsed < date.fromisoformat(latest):
            return None, _error(
                "business_rule",
                "effective_date %s is earlier than this key's latest effective date %s; every "
                "version must be dated on or after its predecessor." % (text, latest),
                "effective_date",
            )
        return text, None

    def _dose_pair(self, category: str, dose_value, dose_unit, fallback):
        supplied = dose_value is not None or dose_unit is not None
        if not supplied:
            if category == "allergy":
                return None, None, None
            return fallback[0], fallback[1], None
        if category == "allergy":
            return None, None, _error(
                "invalid_request",
                "dose_value/dose_unit do not apply to an allergy fact; allergy values are recorded "
                "as value_text only.",
                "dose_value",
            )
        if not isinstance(dose_unit, str) or not dose_unit.strip():
            return None, None, _error(
                "invalid_request",
                "dose_value and dose_unit must be supplied together; give the unit exactly as "
                "written on the supplied record, e.g. 'mg'.",
                "dose_unit",
            )
        if dose_value is None:
            return None, None, _error(
                "invalid_request",
                "dose_unit was supplied without dose_value; supply both or neither.",
                "dose_value",
            )
        if isinstance(dose_value, bool) or not isinstance(dose_value, (int, float)):
            return None, None, _error(
                "invalid_request", "dose_value must be a JSON number greater than zero.", "dose_value"
            )
        numeric = float(dose_value)
        if not math.isfinite(numeric) or numeric <= 0:
            return None, None, _error(
                "invalid_request",
                "dose_value must be a finite number greater than zero; a dose is never converted "
                "between units here.",
                "dose_value",
            )
        return numeric, dose_unit, None

    # -- lookups -----------------------------------------------------------
    def _resolve(self, patient_name, episode_label):
        episode = self.config.episode
        name, err = self._require_text(patient_name, "patient_name")
        if err:
            return None, err
        label, err = self._require_text(episode_label, "episode_label")
        if err:
            return None, err
        if name.strip().casefold() != episode.patient_name.strip().casefold():
            return None, _error(
                "not_found",
                "No chart matches patient '%s'; the only chart on file is patient '%s' with "
                "episode '%s'. Nothing was written."
                % (name.strip(), episode.patient_name, episode.episode_label),
                "patient_name",
            )
        if label.strip().casefold() != episode.episode_label.strip().casefold():
            return None, _error(
                "not_found",
                "No episode '%s' is on file for patient '%s'; use the exact episode label '%s'. "
                "Nothing was written."
                % (label.strip(), episode.patient_name, episode.episode_label),
                "episode_label",
            )
        return episode, None

    def _labels_hint(self) -> str:
        labels = sorted(fact.key_label for fact in self.config.facts.values())
        if not labels:
            return "none"
        return ", ".join("'%s'" % label for label in labels)

    def _find_fact(self, key_label: str) -> Optional[KeyedFact]:
        folded = key_label.strip().casefold()
        for fact in self.config.facts.values():
            if fact.key_label.strip().casefold() == folded:
                return fact
        return None

    def _versions_of(self, key_label: str) -> List[FactVersion]:
        rows = [row for row in self.config.versions.values() if row.key_label == key_label]
        return sorted(rows, key=lambda row: row.version)

    def _latest_version(self, fact: KeyedFact) -> Optional[FactVersion]:
        chain = self._versions_of(fact.key_label)
        return chain[-1] if chain else None

    def _version_at(self, key_label: str, day: date) -> Optional[FactVersion]:
        chosen = None
        for row in self._versions_of(key_label):
            if date.fromisoformat(row.effective_date) <= day:
                chosen = row
        return chosen

    def _current_rows(self, day: date) -> List[Tuple[KeyedFact, FactVersion]]:
        rows: List[Tuple[KeyedFact, FactVersion]] = []
        for fact in sorted(self.config.facts.values(), key=lambda row: row.key_label):
            version = self._version_at(fact.key_label, day)
            if version is not None and version.state in CURRENT_STATES:
                rows.append((fact, version))
        return rows

    def _fact_row(self, fact: KeyedFact, version: FactVersion) -> dict:
        return {
            "key_label": version.key_label,
            "category": fact.category,
            "value_text": version.value_text,
            "dose_value": _num(version.dose_value),
            "dose_unit": version.dose_unit,
            "state": version.state,
            "effective_date": version.effective_date,
            "record_version": version.version,
            "snapshot_line": _snapshot_line(version),
        }

    def _history_versions(self, fact: KeyedFact) -> List[dict]:
        today = self._today()
        rows = []
        for version in self._versions_of(fact.key_label):
            rows.append(
                {
                    "version": version.version,
                    "state": version.state,
                    "value_text": version.value_text,
                    "dose_value": _num(version.dose_value),
                    "dose_unit": version.dose_unit,
                    "effective_date": version.effective_date,
                    "asserted_at": version.asserted_at,
                    "asserted_by": version.asserted_by,
                    "supersedes_version": version.supersedes_version,
                    "note": version.note,
                    "evidence_reference": version.evidence_reference,
                    "is_current": bool(
                        version.version == fact.record_version
                        and version.state in CURRENT_STATES
                        and date.fromisoformat(version.effective_date) <= today
                    ),
                }
            )
        return rows

    # -- writes ------------------------------------------------------------
    def _build_version(
        self,
        fact: KeyedFact,
        state: str,
        value_text: str,
        dose_value,
        dose_unit,
        effective_date: str,
        note,
        evidence_reference: str,
    ) -> Tuple[FactVersion, KeyedFact]:
        number = fact.record_version + 1
        version = FactVersion(
            version_id="%s#%d" % (fact.key_label, number),
            key_label=fact.key_label,
            version=number,
            state=state,
            value_text=value_text,
            dose_value=dose_value,
            dose_unit=dose_unit,
            effective_date=effective_date,
            asserted_at=self._as_of_out(),
            asserted_by=STEWARD,
            supersedes_version=fact.record_version,
            note=note,
            evidence_reference=evidence_reference,
        )
        updated = fact.model_copy(
            update={
                "record_version": number,
                "latest_state": state,
                "latest_effective_date": effective_date,
            }
        )
        return version, updated

    def _install(self, fact: KeyedFact, version: FactVersion) -> None:
        candidate = self.config.model_copy(deep=True)
        candidate.facts[fact.key_label] = fact
        candidate.versions[version.version_id] = version
        self.config = MainModel(**candidate.model_dump())

    # ==== public tools (added below) ====

    @tool
    def find_episode(self, patient_name: str, episode_label: str) -> dict:
        """Resolve the chart identity and list every keyed allergy/medication label on file.

        Read-only. The patient display name and episode label are matched case-insensitively
        after trimming against the single seeded fictional chart; a mismatch is refused with
        not_found and creates nothing. No values, history or clinical interpretation are
        returned here.

        Args:
            patient_name: Patient display name as it appears on the chart, e.g. 'Nora Whitfield'.
            episode_label: Episode label, e.g. 'spring 2026 follow-up'.

        Returns:
            dict: episode identity (patient_name, episode_label, period_start, period_end,
            clinic, locality, time_zone), the read clock as_of, current_key_labels that a current
            read would return, and a keys directory of every label ever recorded with category,
            latest_state, latest_effective_date and latest_record_version. Quote
            latest_record_version as expected_record_version when writing.
        """
        episode, err = self._resolve(patient_name, episode_label)
        if err:
            return err
        today = self._today()
        current_labels = sorted(
            fact.key_label for fact, _version in self._current_rows(today)
        )
        directory = [
            {
                "key_label": fact.key_label,
                "category": fact.category,
                "latest_state": fact.latest_state,
                "latest_effective_date": fact.latest_effective_date,
                "latest_record_version": fact.record_version,
            }
            for fact in sorted(self.config.facts.values(), key=lambda row: row.key_label)
        ]
        return {
            "success": True,
            "episode": episode.model_dump(),
            "as_of": self._as_of_out(),
            "current_key_labels": current_labels,
            "keys": directory,
        }

    @tool
    def read_current_facts(
        self,
        patient_name: str,
        episode_label: str,
        as_of: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Return the current keyed allergy and medication facts for the chart as of an instant.

        Read-only. Per key only the newest version effective on or before the Pacific calendar
        date of as_of is considered, and it is returned only while its state is Active or
        Amended: superseded versions and every Withdrawn key (omeprazole from 2026-07-02) are
        omitted and remain in read_fact_history. These rows and snapshot_line strings are what
        the operator carries to CareFollowup line reconciliation and CareDigest conformance,
        matched on key_label plus effective_date. No advice or dose judgement is given.

        Args:
            patient_name: Patient display name, e.g. 'Nora Whitfield'.
            episode_label: Episode label, e.g. 'spring 2026 follow-up'.
            as_of: Optional ISO-8601 instant to replay the chart at; defaults to the operator's
                current time. A value without an offset is read as clinic local time. It may not
                be later than the current time.

        Returns:
            dict: episode header, as_of, total, snapshot_fingerprint and facts[] (sorted by
            key_label) carrying key_label, category, value_text, dose_value, dose_unit, state,
            effective_date, record_version and snapshot_line.
        """
        episode, err = self._resolve(patient_name, episode_label)
        if err:
            return err
        clock = self._clock_utc()
        if as_of is None:
            instant = clock
        else:
            if not isinstance(as_of, str):
                return _error("invalid_request", "as_of must be an ISO-8601 instant string.", "as_of")
            try:
                instant = _instant_utc(as_of)
            except ValueError as exc:
                return _error(
                    "invalid_request",
                    "as_of is not a usable ISO-8601 instant (%s); use an instant such as "
                    "2026-05-31T23:59:59Z." % exc,
                    "as_of",
                )
        if instant > clock:
            return _error(
                "business_rule",
                "as_of %s is later than the operator's current time %s; read the chart at or "
                "before the current instant." % (_iso_z(instant), _iso_z(clock)),
                "as_of",
            )
        day = _pacific_date_of(instant)
        rows = [self._fact_row(fact, version) for fact, version in self._current_rows(day)]
        return {
            "success": True,
            "episode": {
                "patient_name": episode.patient_name,
                "episode_label": episode.episode_label,
                "period_start": episode.period_start,
                "period_end": episode.period_end,
                "time_zone": episode.time_zone,
            },
            "as_of": _iso_z(instant),
            "total": len(rows),
            "snapshot_fingerprint": _fingerprint(instant, rows),
            "facts": rows,
        }

    @tool
    def read_fact_history(
        self, patient_name: str, episode_label: str, key_label: Optional[str] = None
    ) -> dict:
        """Return the ordered, immutable version chains of keyed facts, including withdrawn rows.

        Read-only, and keeps history distinct from current truth: superseded values, withdrawal
        versions and the earlier 5 mg amlodipine and prior penicillin wording are returned with
        is_current false. Omitting key_label returns every chain; supplying one returns that
        chain. An unknown label is refused with not_found naming the canonical labels. Nothing
        is written.

        Args:
            patient_name: Patient display name, e.g. 'Nora Whitfield'.
            episode_label: Episode label, e.g. 'spring 2026 follow-up'.
            key_label: Optional canonical label to read, e.g. 'amlodipine' or 'penicillin
                allergy'; matched case-insensitively after trimming, with no wildcard.

        Returns:
            dict: for one key, key_label, category, latest_state, latest_record_version,
            total_versions and versions[] (state, value_text, dose_value, dose_unit,
            effective_date, asserted_at, asserted_by, supersedes_version, note,
            evidence_reference, is_current). Without key_label, as_of, total_keys and chains[].
        """
        episode, err = self._resolve(patient_name, episode_label)
        if err:
            return err
        if key_label is not None:
            label, err = self._require_text(key_label, "key_label")
            if err:
                return err
            fact = self._find_fact(label)
            if fact is None:
                return _error(
                    "not_found",
                    "No key '%s' is on file for this episode; the canonical labels are %s. "
                    "Nothing was written." % (label.strip(), self._labels_hint()),
                    "key_label",
                )
            versions = self._history_versions(fact)
            return {
                "success": True,
                "episode": {
                    "patient_name": episode.patient_name,
                    "episode_label": episode.episode_label,
                },
                "key_label": fact.key_label,
                "category": fact.category,
                "latest_state": fact.latest_state,
                "latest_record_version": fact.record_version,
                "total_versions": len(versions),
                "versions": versions,
            }
        chains = []
        for fact in sorted(self.config.facts.values(), key=lambda row: row.key_label):
            versions = self._history_versions(fact)
            chains.append(
                {
                    "key_label": fact.key_label,
                    "category": fact.category,
                    "latest_state": fact.latest_state,
                    "latest_record_version": fact.record_version,
                    "total_versions": len(versions),
                    "versions": versions,
                }
            )
        return {
            "success": True,
            "episode": {
                "patient_name": episode.patient_name,
                "episode_label": episode.episode_label,
            },
            "as_of": self._as_of_out(),
            "total_keys": len(chains),
            "chains": chains,
        }

    def _note_arg(self, note):
        if note is None:
            return None, None
        if not isinstance(note, str):
            return None, _error("invalid_request", "note must be a string when supplied.", "note")
        if not note.strip():
            return None, _error("invalid_request", "note must not be blank when supplied.", "note")
        return note, None

    @tool
    def record_fact(
        self,
        patient_name: str,
        episode_label: str,
        key_label: str,
        category: Literal["medication", "allergy"],
        value_text: str,
        effective_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        evidence_reference: str,
        dose_value: Optional[float] = None,
        dose_unit: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Create a new keyed fact for the episode as version 1 in state Active.

        Transcribes one supplied fictional allergy or medication line that has no key yet. The
        label must be unused in every state (a Withdrawn label returns only through
        reinstate_fact). Medication facts may carry a positive dose_value with the dose_unit
        exactly as supplied; allergy facts carry neither. The key appears immediately in
        read_current_facts. Values are recorded, never assessed or converted.

        Args:
            patient_name: Patient display name, e.g. 'Nora Whitfield'.
            episode_label: Episode label, e.g. 'spring 2026 follow-up'.
            key_label: New canonical business key, unique per episode after trimming and
                case-folding, e.g. 'potassium chloride'.
            category: 'medication' or 'allergy'; fixed for the life of the key.
            value_text: Transcribed value line, e.g. '500 mg by mouth twice daily'.
            effective_date: Pacific calendar date the value took effect, YYYY-MM-DD, no later
                than the Pacific date of the current time.
            evidence_reference: Supplied fictional source line transcribed, e.g. 'June 2026
                visit note supplied 2026-06-10'.
            dose_value: Optional dose greater than zero, medication facts only.
            dose_unit: Unit exactly as supplied, e.g. 'mg'; required with dose_value.
            note: Optional short transcription note with no clinical interpretation.

        Returns:
            dict: key_label, category, record_version, state, effective_date, value_text,
            dose_value, dose_unit, supersedes_version, asserted_at and snapshot_line, the exact
            line to carry downstream.
        """
        episode, err = self._resolve(patient_name, episode_label)
        if err:
            return err
        label, err = self._require_text(key_label, "key_label", strip=True)
        if err:
            return err
        category_value, err = self._require_choice(category, "category", CATEGORY_VALUES)
        if err:
            return err
        value, err = self._require_text(value_text, "value_text")
        if err:
            return err
        evidence, err = self._require_text(evidence_reference, "evidence_reference")
        if err:
            return err
        note_value, err = self._note_arg(note)
        if err:
            return err
        existing = self._find_fact(label)
        if existing is not None:
            if existing.latest_state == "Withdrawn":
                return _error(
                    "conflict",
                    "Key '%s' already exists for this episode with latest state Withdrawn "
                    "effective %s; use reinstate_fact with a later effective date instead of "
                    "creating a second chain. Nothing was written."
                    % (existing.key_label, existing.latest_effective_date),
                    "key_label",
                )
            return _error(
                "conflict",
                "Key '%s' already exists for this episode with latest state %s and "
                "record_version %d; use amend_fact to change it. Nothing was written."
                % (existing.key_label, existing.latest_state, existing.record_version),
                "key_label",
            )
        effective, err = self._effective_date_arg(effective_date, None)
        if err:
            return err
        dose, unit, err = self._dose_pair(category_value, dose_value, dose_unit, (None, None))
        if err:
            return err
        fact = KeyedFact(
            key_label=label,
            category=category_value,
            record_version=1,
            latest_state="Active",
            latest_effective_date=effective,
        )
        version = FactVersion(
            version_id="%s#1" % label,
            key_label=label,
            version=1,
            state="Active",
            value_text=value,
            dose_value=dose,
            dose_unit=unit,
            effective_date=effective,
            asserted_at=self._as_of_out(),
            asserted_by=STEWARD,
            supersedes_version=None,
            note=note_value,
            evidence_reference=evidence,
        )
        if version.version_id in self.config.versions:
            return _error(
                "conflict",
                "Version slot '%s' is already occupied in the append-only history for this "
                "episode; nothing was written. Read find_episode for the label that owns it."
                % version.version_id,
                "key_label",
            )
        self._install(fact, version)
        return {
            "success": True,
            "key_label": fact.key_label,
            "category": fact.category,
            "record_version": version.version,
            "state": version.state,
            "effective_date": version.effective_date,
            "value_text": version.value_text,
            "dose_value": _num(version.dose_value),
            "dose_unit": version.dose_unit,
            "supersedes_version": version.supersedes_version,
            "asserted_at": version.asserted_at,
            "snapshot_line": _snapshot_line(version),
        }

    @tool
    def amend_fact(
        self,
        patient_name: str,
        episode_label: str,
        key_label: str,
        value_text: str,
        effective_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        evidence_reference: str,
        expected_record_version: int,
        dose_value: Optional[float] = None,
        dose_unit: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Append an amended version of an existing keyed fact with a new value and effective date.

        The superseded value stays readable in history and the key stays in the current view with
        state Amended. Nothing is written unless every precondition passes: the key exists, its
        newest version is Active or Amended, expected_record_version equals its record_version,
        the effective date is on or after its predecessor's and no later than today, and the dose
        fits the category. Omitted dose fields retain the newest recorded pair. No assessment or
        unit conversion is performed.

        Args:
            patient_name: Patient display name, e.g. 'Nora Whitfield'.
            episode_label: Episode label, e.g. 'spring 2026 follow-up'.
            key_label: Canonical label to amend, from find_episode, e.g. 'amlodipine'.
            value_text: Corrected transcribed value line, e.g. '10 mg by mouth once daily'.
            effective_date: Pacific calendar date the amendment took effect, YYYY-MM-DD.
            evidence_reference: Supplied fictional source line for the new value.
            expected_record_version: record_version observed for this key; a mismatch refuses.
            dose_value: Optional new dose greater than zero for medication facts.
            dose_unit: Unit exactly as supplied, e.g. 'mg'; required with dose_value.
            note: Optional short note such as 'corrects version 2 effective date'.

        Returns:
            dict: key_label, category, record_version, state, effective_date, value_text,
            dose_value, dose_unit, supersedes_version, asserted_at and snapshot_line for the new
            version, verifiable without a second call chain.
        """
        episode, err = self._resolve(patient_name, episode_label)
        if err:
            return err
        label, err = self._require_text(key_label, "key_label")
        if err:
            return err
        fact = self._find_fact(label)
        if fact is None:
            return _error(
                "not_found",
                "No key '%s' is on file for this episode; the canonical labels are %s. Nothing "
                "was written." % (label.strip(), self._labels_hint()),
                "key_label",
            )
        expected, err = self._require_int(expected_record_version, "expected_record_version")
        if err:
            return err
        if expected != fact.record_version:
            return _error(
                "conflict",
                "expected_record_version %d does not match current record_version %d for key "
                "'%s'; nothing was written. Re-read find_episode or read_fact_history and retry "
                "against the current chain." % (expected, fact.record_version, fact.key_label),
                "expected_record_version",
            )
        latest = self._latest_version(fact)
        if fact.latest_state == "Withdrawn" or latest is None:
            return _error(
                "business_rule",
                "Key '%s' is currently Withdrawn effective %s, so it cannot be amended; use "
                "reinstate_fact with an effective date on or after that withdrawal date. Nothing "
                "was written." % (fact.key_label, fact.latest_effective_date),
                "key_label",
            )
        value, err = self._require_text(value_text, "value_text")
        if err:
            return err
        evidence, err = self._require_text(evidence_reference, "evidence_reference")
        if err:
            return err
        note_value, err = self._note_arg(note)
        if err:
            return err
        effective, err = self._effective_date_arg(effective_date, latest.effective_date)
        if err:
            return err
        dose, unit, err = self._dose_pair(
            fact.category, dose_value, dose_unit, (latest.dose_value, latest.dose_unit)
        )
        if err:
            return err
        version, updated = self._build_version(
            fact,
            "Amended",
            value,
            dose,
            unit,
            effective,
            note_value,
            evidence,
        )
        self._install(updated, version)
        return {
            "success": True,
            "key_label": updated.key_label,
            "category": updated.category,
            "record_version": version.version,
            "state": version.state,
            "effective_date": version.effective_date,
            "value_text": version.value_text,
            "dose_value": _num(version.dose_value),
            "dose_unit": version.dose_unit,
            "supersedes_version": version.supersedes_version,
            "asserted_at": version.asserted_at,
            "snapshot_line": _snapshot_line(version),
        }

    @tool
    def withdraw_fact(
        self,
        patient_name: str,
        episode_label: str,
        key_label: str,
        effective_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        evidence_reference: str,
        expected_record_version: int,
        note: Optional[str] = None,
    ) -> dict:
        """Append a withdrawal version so a keyed fact leaves current retrieval from its date.

        The withdrawal copies the newest value and dose into a new version with state Withdrawn;
        from that date the label is excluded from read_current_facts and from every as-of read at
        or after it, while read_fact_history keeps both the earlier Active value and the
        Withdrawn version. An already Withdrawn key is refused; use reinstate_fact. Nothing is
        written on refusal.

        Args:
            patient_name: Patient display name, e.g. 'Nora Whitfield'.
            episode_label: Episode label, e.g. 'spring 2026 follow-up'.
            key_label: Canonical label being withdrawn, e.g. 'omeprazole'.
            effective_date: Pacific calendar date the withdrawal took effect, YYYY-MM-DD, on or
                after the key's latest effective date and no later than today.
            evidence_reference: Supplied fictional source line supporting the withdrawal.
            expected_record_version: record_version observed for this key; a mismatch refuses.
            note: Optional short reason, e.g. 'withdrawn 2026-07-02 per supplied prescription
                record'.

        Returns:
            dict: key_label, category, record_version, state 'Withdrawn', effective_date,
            value_text, dose_value, dose_unit, supersedes_version, asserted_at,
            in_current_view false and withdrawal_line.
        """
        episode, err = self._resolve(patient_name, episode_label)
        if err:
            return err
        label, err = self._require_text(key_label, "key_label")
        if err:
            return err
        fact = self._find_fact(label)
        if fact is None:
            return _error(
                "not_found",
                "No key '%s' is on file for this episode; the canonical labels are %s. Nothing "
                "was written." % (label.strip(), self._labels_hint()),
                "key_label",
            )
        expected, err = self._require_int(expected_record_version, "expected_record_version")
        if err:
            return err
        if expected != fact.record_version:
            return _error(
                "conflict",
                "expected_record_version %d does not match current record_version %d for key "
                "'%s'; nothing was written. Re-read find_episode and retry against the current "
                "chain." % (expected, fact.record_version, fact.key_label),
                "expected_record_version",
            )
        latest = self._latest_version(fact)
        if fact.latest_state == "Withdrawn" or latest is None:
            return _error(
                "business_rule",
                "Key '%s' is already Withdrawn effective %s; use reinstate_fact with a later "
                "effective date instead of withdrawing twice. Nothing was written."
                % (fact.key_label, fact.latest_effective_date),
                "key_label",
            )
        evidence, err = self._require_text(evidence_reference, "evidence_reference")
        if err:
            return err
        note_value, err = self._note_arg(note)
        if err:
            return err
        effective, err = self._effective_date_arg(effective_date, latest.effective_date)
        if err:
            return err
        version, updated = self._build_version(
            fact,
            "Withdrawn",
            latest.value_text,
            latest.dose_value,
            latest.dose_unit,
            effective,
            note_value,
            evidence,
        )
        self._install(updated, version)
        visible = self._version_at(updated.key_label, self._today())
        return {
            "success": True,
            "key_label": updated.key_label,
            "category": updated.category,
            "record_version": version.version,
            "state": version.state,
            "effective_date": version.effective_date,
            "value_text": version.value_text,
            "dose_value": _num(version.dose_value),
            "dose_unit": version.dose_unit,
            "supersedes_version": version.supersedes_version,
            "asserted_at": version.asserted_at,
            "in_current_view": bool(visible is not None and visible.state in CURRENT_STATES),
            "withdrawal_line": _snapshot_line(version),
        }

    @tool
    def reinstate_fact(
        self,
        patient_name: str,
        episode_label: str,
        key_label: str,
        effective_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        evidence_reference: str,
        expected_record_version: int,
        value_text: Optional[str] = None,
        dose_value: Optional[float] = None,
        dose_unit: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Bring a currently Withdrawn key back into the current view with a later effective date.

        The restored value is the most recent version before the withdrawal, overridden by any
        supplied value_text or dose. The state is derived, never supplied: Active when the
        restored value and dose equal the pre-withdrawal ones, Amended when they differ. History
        keeps both the withdrawal and the reinstatement dates. A key that is not currently
        Withdrawn is refused (use amend_fact), and nothing is written on refusal.

        Args:
            patient_name: Patient display name, e.g. 'Nora Whitfield'.
            episode_label: Episode label, e.g. 'spring 2026 follow-up'.
            key_label: Canonical label of the Withdrawn key, e.g. 'omeprazole'.
            effective_date: Pacific calendar date the reinstatement took effect, YYYY-MM-DD, on
                or after the withdrawal date and no later than today.
            evidence_reference: Supplied fictional source line supporting the reinstatement.
            expected_record_version: record_version of the withdrawal version; a mismatch refuses.
            value_text: Optional reinstated value line; omit to restore the pre-withdrawal one.
            dose_value: Optional reinstated dose greater than zero for medication facts.
            dose_unit: Unit exactly as supplied, e.g. 'mg'; required with dose_value.
            note: Optional short note such as 'reinstated 2026-07-14 per supplied prescription
                record'.

        Returns:
            dict: key_label, category, record_version, state (Active or Amended), effective_date,
            value_text, dose_value, dose_unit, supersedes_version, asserted_at and snapshot_line
            for the reinstated version.
        """
        episode, err = self._resolve(patient_name, episode_label)
        if err:
            return err
        label, err = self._require_text(key_label, "key_label")
        if err:
            return err
        fact = self._find_fact(label)
        if fact is None:
            return _error(
                "not_found",
                "No key '%s' is on file for this episode; the canonical labels are %s. A key "
                "that was never recorded is created with record_fact. Nothing was written."
                % (label.strip(), self._labels_hint()),
                "key_label",
            )
        expected, err = self._require_int(expected_record_version, "expected_record_version")
        if err:
            return err
        if expected != fact.record_version:
            return _error(
                "conflict",
                "expected_record_version %d does not match current record_version %d for key "
                "'%s'; nothing was written. Re-read find_episode and retry against the current "
                "chain." % (expected, fact.record_version, fact.key_label),
                "expected_record_version",
            )
        latest = self._latest_version(fact)
        if fact.latest_state != "Withdrawn" or latest is None:
            return _error(
                "business_rule",
                "Key '%s' is currently %s with record_version %d, not Withdrawn; use amend_fact "
                "to change its value. Nothing was written."
                % (fact.key_label, fact.latest_state, fact.record_version),
                "key_label",
            )
        evidence, err = self._require_text(evidence_reference, "evidence_reference")
        if err:
            return err
        note_value, err = self._note_arg(note)
        if err:
            return err
        previous = None
        for row in self._versions_of(fact.key_label):
            if row.version < latest.version and row.state in CURRENT_STATES:
                previous = row
        base_value = previous.value_text if previous is not None else latest.value_text
        base_dose = (
            (previous.dose_value, previous.dose_unit)
            if previous is not None
            else (latest.dose_value, latest.dose_unit)
        )
        if value_text is None:
            value = base_value
        else:
            value, err = self._require_text(value_text, "value_text")
            if err:
                return err
        effective, err = self._effective_date_arg(effective_date, latest.effective_date)
        if err:
            return err
        dose, unit, err = self._dose_pair(fact.category, dose_value, dose_unit, base_dose)
        if err:
            return err
        unchanged = value == base_value and _num(dose) == _num(base_dose[0]) and unit == base_dose[1]
        state = "Active" if unchanged else "Amended"
        version, updated = self._build_version(
            fact, state, value, dose, unit, effective, note_value, evidence
        )
        self._install(updated, version)
        return {
            "success": True,
            "key_label": updated.key_label,
            "category": updated.category,
            "record_version": version.version,
            "state": version.state,
            "effective_date": version.effective_date,
            "value_text": version.value_text,
            "dose_value": _num(version.dose_value),
            "dose_unit": version.dose_unit,
            "supersedes_version": version.supersedes_version,
            "asserted_at": version.asserted_at,
            "snapshot_line": _snapshot_line(version),
        }


DATABASE_SCHEMA = [PatientEpisode, KeyedFact, FactVersion, MainModel]
TOOL_CLASS = CareFacts
