"""NotebookReview - dated materials-review records for the Amberline notebook.

Materials review desk of the fictional Halcyon Coatings Lab, 214 Sycamore Street,
Bloomington, Indiana, USA.  The desk pins one exact NotebookDigest revision and one
exact NotebookParams parameter snapshot per compression point, re-verifies live
parameter readbacks against that pin for MATCH/MISMATCH, records the confirmation
decision, and keeps superseded or withdrawn records readable as terminal history.
It never edits the journal, the formulation register or the failure library.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata may be absent on a bare host
    from zoneinfo import ZoneInfo

    _PROJECT_TZ: timezone = ZoneInfo("America/Indiana/Indianapolis")  # type: ignore[assignment]
except Exception:  # pragma: no cover
    _PROJECT_TZ = timezone(timedelta(hours=-4))  # type: ignore[assignment]

PROJECT_CODE = "PRJ-AMBER"
OPENED_BY = "Dr. Miriam Ostrow"
CAP_CHARACTERS = 2500
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
ZONE_LABEL = "America/Indiana/Indianapolis"

PARAMETER_KEYS = [
    {"key": "pigment_load_pct", "fixed_unit": "percent by mass", "meaning": "pigment loading, percent by mass"},
    {"key": "dispersant_dosage_phr", "fixed_unit": "parts per hundred resin", "meaning": "dispersant dosage, parts per hundred resin"},
    {"key": "cure_temp_c", "fixed_unit": "degrees Celsius", "meaning": "cure temperature, degrees Celsius"},
    {"key": "cure_min", "fixed_unit": "minutes", "meaning": "cure duration, minutes"},
    {"key": "gloss_60", "fixed_unit": "gloss units", "meaning": "60-degree gloss, gloss units"},
]
PARAMETER_KEY_ORDER = [row["key"] for row in PARAMETER_KEYS]

REVIEW_STATES = ("OPEN", "CONFIRMED", "MISMATCHED", "SUPERSEDED", "WITHDRAWN")
FORMULATION_STATES = ("ACTIVE", "SUPERSEDED", "WITHDRAWN")
DIFFERENCE_KINDS = (
    "formulation_code_changed",
    "formulation_state_changed",
    "effective_date_changed",
    "parameter_missing",
    "parameter_added",
    "parameter_value_changed",
    "parameter_unit_changed",
    "lesson_ref_missing",
    "lesson_not_retrievable",
)


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class ParameterKeyCatalogue(BaseModel):
    """Static shared reference: one closed parameter key with its fixed unit."""

    key: str
    fixed_unit: str
    meaning: str


class ParameterEntry(BaseModel):
    """One keyed formulation parameter value, stored with its verbatim unit."""

    key: str
    value: Union[int, float]
    unit: str


class CitedLessonRef(BaseModel):
    """A NotebookLessons reference cited by the compressed journal entry."""

    lesson_ref: str
    retrievable: bool


class PinnedParameterSnapshot(BaseModel):
    """Immutable copy of the NotebookParams readback captured at opening."""

    formulation_code: str
    formulation_state: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
    parameter_effective_date: str
    parameters: List[ParameterEntry] = Field(default_factory=list)
    pinned_at: str


class DigestRevisionPin(BaseModel):
    """Immutable pin to one exact NotebookDigest revision and its capacity."""

    revision: int = Field(ge=1)
    used_characters: int = Field(ge=0)
    remaining_characters: int = Field(ge=0)
    cap_characters: int = Field(default=CAP_CHARACTERS, ge=1)
    pinned_at: str


class VerificationDifference(BaseModel):
    """One enumerated divergence between the pinned snapshot and a live readback."""

    kind: Literal[
        "formulation_code_changed",
        "formulation_state_changed",
        "effective_date_changed",
        "parameter_missing",
        "parameter_added",
        "parameter_value_changed",
        "parameter_unit_changed",
        "lesson_ref_missing",
        "lesson_not_retrievable",
    ]
    key: Optional[str] = None
    lesson_ref: Optional[str] = None
    pinned: Optional[Union[str, Dict[str, Optional[Union[str, float, int, bool]]]]] = None
    live: Optional[Union[str, Dict[str, Optional[Union[str, float, int, bool]]]]] = None


class LiveReadback(BaseModel):
    """The operator's fresh peer readback that was compared against the pin."""

    formulation_code: str
    formulation_state: str
    parameter_effective_date: str
    parameters: List[ParameterEntry] = Field(default_factory=list)
    cited_lesson_refs: List[CitedLessonRef] = Field(default_factory=list)


class VerificationAttempt(BaseModel):
    """One append-only re-verification result."""

    attempt_number: int
    verified_at: str
    result: Literal["MATCH", "MISMATCH"]
    differences: List[VerificationDifference] = Field(default_factory=list)
    live_readback: LiveReadback


class LatestVerification(BaseModel):
    """Compact copy of the newest attempt; the only verdict that governs the record."""

    attempt_number: int
    verified_at: str
    result: Literal["MATCH", "MISMATCH"]
    differences: List[VerificationDifference] = Field(default_factory=list)


class ReviewRecord(BaseModel):
    """The dated materials-review record for one compression point."""

    review_id: str
    project_code: str
    compression_point_date: str
    state: Literal["OPEN", "CONFIRMED", "MISMATCHED", "SUPERSEDED", "WITHDRAWN"]
    opened_at: str
    opened_by: str = OPENED_BY
    pinned_parameter_snapshot: PinnedParameterSnapshot
    pinned_digest_revision: Optional[DigestRevisionPin] = None
    cited_lesson_refs: List[CitedLessonRef] = Field(default_factory=list)
    verification_attempts: List[VerificationAttempt] = Field(default_factory=list)
    latest_verification: Optional[LatestVerification] = None
    confirmed_at: Optional[str] = None
    confirmation_lapsed_at: Optional[str] = None
    superseded_by: Optional[str] = None
    superseded_reason: Optional[str] = None
    superseded_at: Optional[str] = None
    withdrawn_reason: Optional[str] = None
    withdrawn_at: Optional[str] = None


class MainModel(BaseModel):
    """Complete state of the NotebookReview desk."""

    current_time: str = OPENING_INSTANT
    review_seq: int = 0
    parameter_keys: Dict[str, ParameterKeyCatalogue] = Field(
        default_factory=lambda: {row["key"]: ParameterKeyCatalogue(**row) for row in PARAMETER_KEYS}
    )
    reviews: Dict[str, ReviewRecord] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    ParameterKeyCatalogue,
    ParameterEntry,
    CitedLessonRef,
    PinnedParameterSnapshot,
    DigestRevisionPin,
    VerificationDifference,
    LiveReadback,
    VerificationAttempt,
    LatestVerification,
    ReviewRecord,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/parameter_keys"],
    "advance": [],
    "protected": ["/reviews", "/review_seq", "/current_time"],
    "collections": {
        "/reviews": {
            "key": "review_id",
            "counter": "/review_seq",
            "counter_prefix": "RVW-",
            "counter_offset": 0,
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the review desk state.

    Keeps pinned evidence immutable, keeps terminal history self-consistent and
    keeps the shared parameter-key catalogue closed.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance'; got {mode!r}.")

    keys = after.get("parameter_keys") or {}
    if sorted(keys) != sorted(PARAMETER_KEY_ORDER):
        raise ValueError(
            "parameter_keys must hold exactly "
            + ", ".join(PARAMETER_KEY_ORDER)
            + f"; got {', '.join(sorted(keys)) or 'nothing'}."
        )
    for key in PARAMETER_KEY_ORDER:
        row = keys.get(key) or {}
        expected = next(entry["fixed_unit"] for entry in PARAMETER_KEYS if entry["key"] == key)
        if row.get("fixed_unit") != expected:
            raise ValueError(
                f"parameter_keys['{key}'].fixed_unit must stay {expected!r}; got {row.get('fixed_unit')!r}."
            )

    reviews = after.get("reviews") or {}
    previous = before.get("reviews") or {}
    for review_id, row in reviews.items():
        if not isinstance(row, dict):
            raise ValueError(f"reviews['{review_id}'] must be an object; got {type(row).__name__}.")
        if row.get("review_id") != review_id:
            raise ValueError(
                f"reviews['{review_id}'].review_id is {row.get('review_id')!r}; it must equal its key '{review_id}'."
            )
        state = row.get("state")
        if state not in REVIEW_STATES:
            raise ValueError(f"reviews['{review_id}'].state {state!r} must be one of {', '.join(REVIEW_STATES)}.")
        if state == "SUPERSEDED":
            successor = row.get("superseded_by")
            if not successor or not row.get("superseded_at") or not row.get("superseded_reason"):
                raise ValueError(
                    f"reviews['{review_id}'] is SUPERSEDED and needs superseded_by, superseded_at and "
                    "superseded_reason recorded by supersede_review."
                )
            if successor not in reviews:
                raise ValueError(
                    f"reviews['{review_id}'].superseded_by {successor!r} does not name a review record in this state."
                )
        if state == "WITHDRAWN" and (not row.get("withdrawn_at") or not row.get("withdrawn_reason")):
            raise ValueError(
                f"reviews['{review_id}'] is WITHDRAWN and needs withdrawn_at and withdrawn_reason recorded by withdraw_review."
            )
        snapshot = row.get("pinned_parameter_snapshot") or {}
        pinned_keys = [entry.get("key") for entry in snapshot.get("parameters") or []]
        if sorted(pinned_keys) != sorted(PARAMETER_KEY_ORDER):
            raise ValueError(
                f"reviews['{review_id}'].pinned_parameter_snapshot.parameters must carry exactly "
                + ", ".join(PARAMETER_KEY_ORDER)
                + f"; got {', '.join(str(k) for k in pinned_keys) or 'nothing'}."
            )
        pin = row.get("pinned_digest_revision")
        if pin is not None:
            used = pin.get("used_characters", 0)
            remaining = pin.get("remaining_characters", 0)
            if used + remaining != pin.get("cap_characters", CAP_CHARACTERS):
                raise ValueError(
                    f"reviews['{review_id}'].pinned_digest_revision used {used} + remaining {remaining} "
                    f"must equal cap {CAP_CHARACTERS}."
                )
        attempts = row.get("verification_attempts") or []
        for index, attempt in enumerate(attempts, start=1):
            if attempt.get("attempt_number") != index:
                raise ValueError(
                    f"reviews['{review_id}'].verification_attempts[{index - 1}].attempt_number is "
                    f"{attempt.get('attempt_number')!r}; attempts must number 1..n in order."
                )
        latest = row.get("latest_verification")
        if attempts:
            if not latest or latest.get("attempt_number") != attempts[-1].get("attempt_number"):
                raise ValueError(
                    f"reviews['{review_id}'].latest_verification must copy attempt "
                    f"{attempts[-1].get('attempt_number')} (the newest attempt)."
                )
            if state == "CONFIRMED" and latest.get("result") != "MATCH":
                raise ValueError(
                    f"reviews['{review_id}'] is CONFIRMED but its newest verification is "
                    f"{latest.get('result')!r}; a CONFIRMED record requires a newest MATCH."
                )
        elif state == "CONFIRMED":
            raise ValueError(
                f"reviews['{review_id}'] is CONFIRMED without any verification attempt; "
                "confirm_review requires a newest MATCH attempt."
            )
        lesson_refs = [ref.get("lesson_ref") for ref in row.get("cited_lesson_refs") or []]
        if len(lesson_refs) != len(set(lesson_refs)):
            raise ValueError(f"reviews['{review_id}'].cited_lesson_refs repeats a lesson_ref.")

    for review_id in previous:
        if review_id not in reviews:
            raise ValueError(
                f"reviews['{review_id}'] is an existing review record and cannot be removed; "
                "retire it with withdraw_review or supersede_review instead."
            )
        old = previous[review_id] or {}
        new = reviews[review_id] or {}
        for field in (
            "opened_at",
            "opened_by",
            "project_code",
            "compression_point_date",
            "pinned_parameter_snapshot",
            "pinned_digest_revision",
        ):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"reviews['{review_id}'].{field} is pinned evidence and cannot be rewritten by {mode}; "
                    "open a fresh record instead."
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class NotebookReview:
    """Dated materials-review records for the fictional Halcyon Coatings Lab."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        error: Dict[str, Union[str, bool]] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"success": False, "error": error}

    @staticmethod
    def _is_number(value: object) -> bool:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if isinstance(value, float) and not math.isfinite(value):
            return False
        return True

    def _local_now_dt(self) -> datetime:
        return self._parse_instant(self.config.current_time).astimezone(_PROJECT_TZ)

    def _now_local(self) -> str:
        return self._local_now_dt().isoformat(timespec="seconds")

    @staticmethod
    def _parse_instant(value: str) -> datetime:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _parse_calendar_date(self, value: object, field: str):
        if not isinstance(value, str):
            return None, self._err("invalid_date", f"{field} must be a YYYY-MM-DD string.", field)
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return None, self._err(
                "invalid_date",
                f"{field} {value!r} is not a real calendar date written as YYYY-MM-DD.",
                field,
            )
        if parsed.isoformat() != value:
            return None, self._err(
                "invalid_date",
                f"{field} must be written exactly as YYYY-MM-DD (for example {parsed.isoformat()}); got {value!r}.",
                field,
            )
        return parsed, None

    def _require_project(self, project_code: object):
        if not isinstance(project_code, str) or not project_code.strip():
            return self._err("invalid_project_code", "project_code must be a non-empty string.", "project_code")
        if project_code != PROJECT_CODE:
            return self._err(
                "unsupported_project",
                f"Only project {PROJECT_CODE} (Amberline color-swatch family) is supported by this desk.",
                "project_code",
            )
        return None

    def _lookup(self, review_id: object):
        if not isinstance(review_id, str) or not review_id.strip():
            return None, self._err(
                "invalid_review_id", "review_id must be a non-empty string such as RVW-0001.", "review_id"
            )
        record = self.config.reviews.get(review_id)
        if record is None:
            return None, self._err("review_not_found", f"No review record with id {review_id} exists.", "review_id")
        return record, None

    def _validate_parameters(self, parameters: object, field: str):
        """Strict validation for open_review: five catalogue keys, verbatim units."""
        if not isinstance(parameters, list):
            return None, self._err(
                "invalid_parameters", f"{field} must be a list of objects with key, value and unit.", field
            )
        values: Dict[str, ParameterEntry] = {}
        for row in parameters:
            if not isinstance(row, dict):
                return None, self._err(
                    "invalid_parameters", f"Each {field} entry must be an object with key, value and unit.", field
                )
            missing = [name for name in ("key", "value", "unit") if name not in row]
            if missing:
                return None, self._err(
                    "invalid_parameters", f"Each {field} entry needs key, value and unit; missing {missing[0]!r}.", field
                )
            extra = [name for name in row if name not in ("key", "value", "unit")]
            if extra:
                return None, self._err(
                    "invalid_parameters",
                    f"{field} entry {row.get('key')!r} carries unknown field {extra[0]!r}; only key, value and unit are accepted.",
                    field,
                )
            key = row.get("key")
            unit = row.get("unit")
            if not isinstance(key, str) or not key.strip():
                return None, self._err("invalid_parameters", f"Each {field} entry needs a non-empty string key.", field)
            if not isinstance(unit, str):
                return None, self._err("invalid_parameters", f"Unit for {key} must be a string.", field)
            if not self._is_number(row.get("value")):
                return None, self._err(
                    "invalid_parameter_value",
                    f"Value for {key} must be a finite JSON number; got {row.get('value')!r}.",
                    field,
                )
            catalogue = self.config.parameter_keys.get(key)
            if catalogue is None:
                return None, self._err(
                    "unknown_parameter_key",
                    f"Unknown parameter key {key!r}; accepted keys are {', '.join(PARAMETER_KEY_ORDER)}.",
                    field,
                )
            if unit != catalogue.fixed_unit:
                return None, self._err(
                    "wrong_parameter_unit",
                    f"Unit for {key} must be {catalogue.fixed_unit!r}; got {unit!r}.",
                    field,
                )
            if key in values:
                return None, self._err(
                    "duplicate_parameter_key", f"Parameter key {key} appears more than once in {field}.", field
                )
            values[key] = ParameterEntry(key=key, value=row["value"], unit=unit)
        absent = [key for key in PARAMETER_KEY_ORDER if key not in values]
        if absent:
            return None, self._err(
                "missing_parameter_key",
                f"{field} must carry all five catalogue keys; missing {', '.join(absent)}.",
                field,
            )
        return [values[key] for key in PARAMETER_KEY_ORDER], None

    def _validate_live_parameters(self, parameters: object, field: str):
        """Live readback values: compared, not rejected, when keys or units drift."""
        if not isinstance(parameters, list):
            return None, self._err(
                "invalid_parameters", f"{field} must be a list of objects with key, value and unit.", field
            )
        entries: List[ParameterEntry] = []
        seen: List[str] = []
        for row in parameters:
            if not isinstance(row, dict):
                return None, self._err(
                    "invalid_parameters", f"Each {field} entry must be an object with key, value and unit.", field
                )
            missing = [name for name in ("key", "value", "unit") if name not in row]
            if missing:
                return None, self._err(
                    "invalid_parameters", f"Each {field} entry needs key, value and unit; missing {missing[0]!r}.", field
                )
            extra = [name for name in row if name not in ("key", "value", "unit")]
            if extra:
                return None, self._err(
                    "invalid_parameters",
                    f"{field} entry {row.get('key')!r} carries unknown field {extra[0]!r}; only key, value and unit are accepted.",
                    field,
                )
            key = row.get("key")
            unit = row.get("unit")
            if not isinstance(key, str) or not key.strip():
                return None, self._err("invalid_parameters", f"Each {field} entry needs a non-empty string key.", field)
            if not isinstance(unit, str):
                return None, self._err("invalid_parameters", f"Unit for {key} must be a string.", field)
            if not self._is_number(row.get("value")):
                return None, self._err(
                    "invalid_parameter_value",
                    f"Value for {key} must be a finite JSON number; got {row.get('value')!r}.",
                    field,
                )
            if key in seen:
                return None, self._err(
                    "duplicate_parameter_key", f"Parameter key {key} appears more than once in {field}.", field
                )
            seen.append(key)
            entries.append(ParameterEntry(key=key, value=row["value"], unit=unit))
        return entries, None

    def _validate_lesson_refs(self, refs: object, field: str):
        if not isinstance(refs, list):
            return None, self._err(
                "invalid_lesson_refs", f"{field} must be a list of objects with lesson_ref and retrievable.", field
            )
        out: List[CitedLessonRef] = []
        seen: List[str] = []
        for row in refs:
            if not isinstance(row, dict):
                return None, self._err(
                    "invalid_lesson_refs",
                    f"Each {field} entry must be an object with lesson_ref and retrievable.",
                    field,
                )
            missing = [name for name in ("lesson_ref", "retrievable") if name not in row]
            if missing:
                return None, self._err(
                    "invalid_lesson_refs",
                    f"Each {field} entry needs lesson_ref and retrievable; missing {missing[0]!r}.",
                    field,
                )
            extra = [name for name in row if name not in ("lesson_ref", "retrievable")]
            if extra:
                return None, self._err(
                    "invalid_lesson_refs",
                    f"{field} entry {row.get('lesson_ref')!r} carries unknown field {extra[0]!r}; only lesson_ref and retrievable are accepted.",
                    field,
                )
            lesson_ref = row.get("lesson_ref")
            retrievable = row.get("retrievable")
            if not isinstance(lesson_ref, str) or not lesson_ref.strip():
                return None, self._err(
                    "invalid_lesson_refs", f"Each {field} entry needs a non-empty string lesson_ref.", field
                )
            if not isinstance(retrievable, bool):
                return None, self._err(
                    "invalid_lesson_refs",
                    f"retrievable for {lesson_ref} must be true or false; got {retrievable!r}.",
                    field,
                )
            if lesson_ref in seen:
                return None, self._err(
                    "duplicate_lesson_ref", f"Lesson reference {lesson_ref} appears more than once in {field}.", field
                )
            seen.append(lesson_ref)
            out.append(CitedLessonRef(lesson_ref=lesson_ref, retrievable=retrievable))
        return out, None

    def _compare_snapshot(
        self,
        pinned: PinnedParameterSnapshot,
        pinned_refs: List[CitedLessonRef],
        live_code: str,
        live_state: str,
        live_date: str,
        live_params: List[ParameterEntry],
        live_refs: List[CitedLessonRef],
    ) -> List[VerificationDifference]:
        differences: List[VerificationDifference] = []
        if live_code != pinned.formulation_code:
            differences.append(
                VerificationDifference(
                    kind="formulation_code_changed", pinned=pinned.formulation_code, live=live_code
                )
            )
        if live_state != pinned.formulation_state:
            differences.append(
                VerificationDifference(
                    kind="formulation_state_changed", pinned=pinned.formulation_state, live=live_state
                )
            )
        if live_date != pinned.parameter_effective_date:
            differences.append(
                VerificationDifference(
                    kind="effective_date_changed", pinned=pinned.parameter_effective_date, live=live_date
                )
            )
        pinned_map = {entry.key: entry for entry in pinned.parameters}
        live_map = {entry.key: entry for entry in live_params}
        for pin in pinned.parameters:
            live = live_map.get(pin.key)
            if live is None:
                differences.append(
                    VerificationDifference(
                        kind="parameter_missing",
                        key=pin.key,
                        pinned={"value": pin.value, "unit": pin.unit},
                    )
                )
                continue
            if live.unit != pin.unit:
                differences.append(
                    VerificationDifference(
                        kind="parameter_unit_changed",
                        key=pin.key,
                        pinned={"value": pin.value, "unit": pin.unit},
                        live={"value": live.value, "unit": live.unit},
                    )
                )
            elif live.value != pin.value:
                differences.append(
                    VerificationDifference(
                        kind="parameter_value_changed",
                        key=pin.key,
                        pinned={"value": pin.value, "unit": pin.unit},
                        live={"value": live.value, "unit": live.unit},
                    )
                )
        for live in live_params:
            if live.key not in pinned_map:
                differences.append(
                    VerificationDifference(
                        kind="parameter_added",
                        key=live.key,
                        live={"value": live.value, "unit": live.unit},
                    )
                )
        live_ref_map = {ref.lesson_ref: ref for ref in live_refs}
        for pin_ref in pinned_refs:
            live_ref = live_ref_map.get(pin_ref.lesson_ref)
            if live_ref is None:
                differences.append(
                    VerificationDifference(
                        kind="lesson_ref_missing",
                        lesson_ref=pin_ref.lesson_ref,
                        pinned={"lesson_ref": pin_ref.lesson_ref, "retrievable": pin_ref.retrievable},
                    )
                )
            elif not live_ref.retrievable:
                differences.append(
                    VerificationDifference(
                        kind="lesson_not_retrievable",
                        lesson_ref=pin_ref.lesson_ref,
                        pinned={"lesson_ref": pin_ref.lesson_ref, "retrievable": pin_ref.retrievable},
                        live={"lesson_ref": live_ref.lesson_ref, "retrievable": False},
                    )
                )
        return differences

    def _next_review_id(self) -> str:
        seq = self.config.review_seq
        while True:
            seq += 1
            candidate = f"RVW-{seq:04d}"
            if candidate not in self.config.reviews:
                return candidate

    def _install(self, record: ReviewRecord) -> dict:
        payload = record.model_dump()
        try:
            validated = ReviewRecord.model_validate(payload)
        except Exception as exc:  # pragma: no cover - defensive
            return self._err("invalid_record", f"The review record could not be validated: {exc}.")
        self.config.reviews[validated.review_id] = validated
        return validated.model_dump()

    def _rewrite(self, record: ReviewRecord, changes: dict) -> dict:
        payload = record.model_dump()
        payload.update(changes)
        try:
            validated = ReviewRecord.model_validate(payload)
        except Exception as exc:  # pragma: no cover - defensive
            return self._err("invalid_record", f"The review record could not be validated: {exc}.")
        self.config.reviews[validated.review_id] = validated
        return validated.model_dump()

    def _summary_row(self, record: ReviewRecord) -> dict:
        pin = record.pinned_digest_revision
        latest = record.latest_verification
        return {
            "review_id": record.review_id,
            "project_code": record.project_code,
            "compression_point_date": record.compression_point_date,
            "state": record.state,
            "opened_at": record.opened_at,
            "confirmed_at": record.confirmed_at,
            "pinned_revision": pin.revision if pin else None,
            "pinned_used_characters": pin.used_characters if pin else None,
            "pinned_remaining_characters": pin.remaining_characters if pin else None,
            "latest_verification_result": latest.result if latest else None,
            "superseded_by": record.superseded_by,
        }

    # --- public tools ---

    @tool
    def open_review(
        self,
        project_code: str,
        compression_point_date: str,
        formulation_code: str,
        formulation_state: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"],
        parameter_effective_date: str,
        parameters: List[Dict[str, Union[str, int, float, bool]]],
        cited_lesson_refs: List[Dict[str, Union[str, bool]]],
    ) -> dict:
        """Open the dated review record for one Amberline notebook compression point.

        Captures the NotebookParams readback (formulation code, observed formulation
        state, amendment effective date and all five keyed values with their fixed
        units) and the NotebookLessons retrievability the chair observed, as the
        immutable baseline every later verification is compared against. Refused when
        an OPEN or CONFIRMED review already covers the same project and compression
        point, or when the point is later than today in America/Indiana/Indianapolis.

        Args:
            project_code: Shared case key; only "PRJ-AMBER" is supported.
            compression_point_date: Calendar date this review closes, YYYY-MM-DD, e.g.
                "2026-07-17"; must not be later than the current local date.
            formulation_code: Formulation code exactly as NotebookParams returned it,
                e.g. "FORM-AMBER-B".
            formulation_state: Formulation state exactly as NotebookParams returned it:
                ACTIVE, SUPERSEDED or WITHDRAWN.
            parameter_effective_date: Effective date YYYY-MM-DD of the dated amendment
                the values come from, e.g. "2026-06-11".
            parameters: Exactly five objects {key, value, unit}: pigment_load_pct with
                "percent by mass", dispersant_dosage_phr with "parts per hundred
                resin", cure_temp_c with "degrees Celsius", cure_min with "minutes",
                gloss_60 with "gloss units"; value is a number and the unit is verbatim.
            cited_lesson_refs: Objects {lesson_ref, retrievable} for each lesson the
                compressed entry cites, e.g. {"lesson_ref": "LSN-2604-B-01",
                "retrievable": true}; may be empty, no repeats.

        Returns:
            The complete OPEN review record: review_id such as RVW-0001, the pinned
            parameter snapshot, cited lesson refs, and null digest pin, attempts and
            decision. Pass review_id to pin_digest_revision next.
        """
        err = self._require_project(project_code)
        if err:
            return err
        point_date, err = self._parse_calendar_date(compression_point_date, "compression_point_date")
        if err:
            return err
        now_dt = self._local_now_dt()
        if point_date > now_dt.date():
            return self._err(
                "future_compression_point",
                f"compression_point_date {compression_point_date} is later than the current local date "
                f"{now_dt.date().isoformat()} in {ZONE_LABEL}; a future point cannot be reviewed yet.",
                "compression_point_date",
            )
        if not isinstance(formulation_code, str) or not formulation_code.strip():
            return self._err(
                "invalid_formulation_code",
                "formulation_code must be the non-empty code NotebookParams returned, e.g. 'FORM-AMBER-B'.",
                "formulation_code",
            )
        if formulation_state not in FORMULATION_STATES:
            return self._err(
                "invalid_formulation_state",
                f"formulation_state must be one of {', '.join(FORMULATION_STATES)} as NotebookParams reported it; "
                f"got {formulation_state!r}.",
                "formulation_state",
            )
        effective_date, err = self._parse_calendar_date(parameter_effective_date, "parameter_effective_date")
        if err:
            return err
        snapshot_parameters, err = self._validate_parameters(parameters, "parameters")
        if err:
            return err
        lesson_refs, err = self._validate_lesson_refs(cited_lesson_refs, "cited_lesson_refs")
        if err:
            return err
        for existing in self.config.reviews.values():
            if (
                existing.project_code == project_code
                and existing.compression_point_date == compression_point_date
                and existing.state in ("OPEN", "CONFIRMED")
            ):
                return self._err(
                    "duplicate_review_exists",
                    f"An {existing.state} review ({existing.review_id}) already exists for {project_code} at "
                    f"compression point {compression_point_date}.",
                    "compression_point_date",
                )
        stamp = now_dt.isoformat(timespec="seconds")
        review_id = self._next_review_id()
        record = ReviewRecord(
            review_id=review_id,
            project_code=project_code,
            compression_point_date=compression_point_date,
            state="OPEN",
            opened_at=stamp,
            opened_by=OPENED_BY,
            pinned_parameter_snapshot=PinnedParameterSnapshot(
                formulation_code=formulation_code,
                formulation_state=formulation_state,
                parameter_effective_date=effective_date.isoformat(),
                parameters=snapshot_parameters,
                pinned_at=stamp,
            ),
            cited_lesson_refs=lesson_refs,
        )
        result = self._install(record)
        if result.get("success") is False:
            return result
        self.config.review_seq = int(review_id.split("-")[1])
        return result

    @tool
    def pin_digest_revision(
        self,
        review_id: str,
        revision: int,
        used_characters: int,
        remaining_characters: int,
    ) -> dict:
        """Pin the one exact NotebookDigest revision and capacity figures this review confirms.

        The pin is immutable, so the record always names a specific revision instead of
        "latest" and a draft (which has no revision number) can never be confirmed. The
        2500-character cap itself belongs to NotebookDigest; the capacity figures here
        are a consistency guard only.

        Args:
            review_id: Target OPEN review record, e.g. "RVW-0001" from open_review or
                list_reviews.
            revision: NotebookDigest revision number being confirmed, a positive
                integer such as 15.
            used_characters: Unicode code points the coordinator measured as used in that
                revision, e.g. 2180.
            remaining_characters: Unicode code points the coordinator measured as
                remaining, e.g. 320; used_characters + remaining_characters must equal
                2500.

        Returns:
            The complete review record with pinned_digest_revision populated (revision,
            used, remaining, cap 2500, pinned_at); state stays OPEN. Verify the live
            parameters next.
        """
        record, err = self._lookup(review_id)
        if err:
            return err
        if record.state != "OPEN":
            return self._err(
                "review_not_open",
                f"Review {record.review_id} is {record.state}; only an OPEN record can take a digest revision pin.",
                "review_id",
            )
        if record.pinned_digest_revision is not None:
            return self._err(
                "already_pinned",
                f"Review {record.review_id} already pins revision {record.pinned_digest_revision.revision} and the pin "
                "is immutable; withdraw the record and open a fresh review to pin a different revision.",
                "review_id",
            )
        for name, value in (
            ("revision", revision),
            ("used_characters", used_characters),
            ("remaining_characters", remaining_characters),
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                return self._err("invalid_integer", f"{name} must be a JSON integer; got {value!r}.", name)
        if revision < 1:
            return self._err(
                "draft_revision",
                "revision must be a positive integer such as 15; a draft has no revision number and cannot be pinned.",
                "revision",
            )
        if used_characters < 0 or remaining_characters < 0:
            return self._err(
                "invalid_capacity",
                "used_characters and remaining_characters must be non-negative integers.",
                "used_characters",
            )
        if used_characters + remaining_characters != CAP_CHARACTERS:
            return self._err(
                "capacity_mismatch",
                f"used_characters {used_characters} plus remaining_characters {remaining_characters} does not equal "
                f"the fixed {CAP_CHARACTERS}-character cap.",
                "used_characters",
            )
        pin = DigestRevisionPin(
            revision=revision,
            used_characters=used_characters,
            remaining_characters=remaining_characters,
            cap_characters=CAP_CHARACTERS,
            pinned_at=self._now_local(),
        )
        return self._rewrite(record, {"pinned_digest_revision": pin.model_dump()})

    @tool
    def verify_review(
        self,
        review_id: str,
        formulation_code: str,
        formulation_state: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"],
        parameter_effective_date: str,
        parameters: List[Dict[str, Union[str, int, float, bool]]],
        cited_lesson_refs: List[Dict[str, Union[str, bool]]],
    ) -> dict:
        """Re-verify a fresh peer readback against the pinned snapshot and append the attempt.

        Compares the supplied NotebookParams readback and the current retrievability of
        every cited lesson reference with the pinned baseline by exact equality (no
        numeric tolerance) and appends one immutable attempt. An OPEN or CONFIRMED record
        whose newest attempt is MISMATCH moves to MISMATCHED; a CONFIRMED record also sets
        confirmation_lapsed_at and loses verified status. The pin, snapshot and every
        earlier attempt stay readable either way.

        Args:
            review_id: Review record to re-verify, e.g. "RVW-0001"; must be OPEN,
                CONFIRMED or MISMATCHED and already hold a digest revision pin.
            formulation_code: Formulation code in the fresh NotebookParams readback,
                e.g. "FORM-AMBER-B".
            formulation_state: Formulation state in the fresh readback: ACTIVE,
                SUPERSEDED or WITHDRAWN.
            parameter_effective_date: Effective date YYYY-MM-DD of the amendment the live
                values come from.
            parameters: Live values as {key, value, unit} objects for the five shared
                keys with their fixed units; a missing key, extra key or changed unit is
                reported as a difference, not rejected.
            cited_lesson_refs: Current retrievability per cited lesson as
                {lesson_ref, retrievable}; a pinned reference that is absent or not
                retrievable makes the verdict MISMATCH.

        Returns:
            The complete review record with the new attempt appended: result MATCH or
            MISMATCH, the difference list, and latest_verification. Confirm with
            confirm_review once the newest result is MATCH.
        """
        record, err = self._lookup(review_id)
        if err:
            return err
        if record.state in ("SUPERSEDED", "WITHDRAWN"):
            return self._err(
                "terminal_state",
                f"Review {record.review_id} is {record.state} and can no longer be verified.",
                "review_id",
            )
        if record.pinned_digest_revision is None:
            return self._err(
                "revision_not_pinned",
                f"Review {record.review_id} has no pinned NotebookDigest revision; call pin_digest_revision before verifying.",
                "review_id",
            )
        now_dt = self._local_now_dt()
        if now_dt < self._parse_instant(record.opened_at):
            return self._err(
                "clock_precedes_opening",
                f"The current clock {now_dt.isoformat(timespec='seconds')} precedes the opening of review "
                f"{record.review_id} at {record.opened_at}.",
                "review_id",
            )
        if not isinstance(formulation_code, str) or not formulation_code.strip():
            return self._err(
                "invalid_formulation_code",
                "formulation_code must be the non-empty code the live NotebookParams readback returned.",
                "formulation_code",
            )
        if formulation_state not in FORMULATION_STATES:
            return self._err(
                "invalid_formulation_state",
                f"formulation_state must be one of {', '.join(FORMULATION_STATES)}; got {formulation_state!r}.",
                "formulation_state",
            )
        live_date, err = self._parse_calendar_date(parameter_effective_date, "parameter_effective_date")
        if err:
            return err
        live_parameters, err = self._validate_live_parameters(parameters, "parameters")
        if err:
            return err
        live_refs, err = self._validate_lesson_refs(cited_lesson_refs, "cited_lesson_refs")
        if err:
            return err
        differences = self._compare_snapshot(
            record.pinned_parameter_snapshot,
            record.cited_lesson_refs,
            formulation_code,
            formulation_state,
            live_date.isoformat(),
            live_parameters,
            live_refs,
        )
        result = "MISMATCH" if differences else "MATCH"
        stamp = now_dt.isoformat(timespec="seconds")
        attempt = VerificationAttempt(
            attempt_number=len(record.verification_attempts) + 1,
            verified_at=stamp,
            result=result,
            differences=differences,
            live_readback=LiveReadback(
                formulation_code=formulation_code,
                formulation_state=formulation_state,
                parameter_effective_date=live_date.isoformat(),
                parameters=live_parameters,
                cited_lesson_refs=live_refs,
            ),
        )
        changes = {
            "verification_attempts": [item.model_dump() for item in record.verification_attempts]
            + [attempt.model_dump()],
            "latest_verification": LatestVerification(
                attempt_number=attempt.attempt_number,
                verified_at=stamp,
                result=result,
                differences=differences,
            ).model_dump(),
        }
        if result == "MISMATCH" and record.state in ("OPEN", "CONFIRMED"):
            changes["state"] = "MISMATCHED"
            if record.state == "CONFIRMED":
                changes["confirmation_lapsed_at"] = stamp
        return self._rewrite(record, changes)

    @tool
    def confirm_review(self, review_id: str) -> dict:
        """Record the chair's decision that this pinned revision and snapshot are approved.

        Confirmation is the only thing that makes the pinned NotebookDigest revision show
        as verified downstream, so it requires a pinned revision and a newest verification
        attempt of MATCH (which already covers every cited lesson still being retrievable).
        A draft can never reach this point because the pin needs a positive revision
        number.

        Args:
            review_id: Review record to confirm, e.g. "RVW-0001"; must be OPEN or
                MISMATCHED and hold a pinned revision with a newest MATCH attempt.

        Returns:
            The complete review record now in state CONFIRMED with confirmed_at set and
            confirmation_lapsed_at cleared; the pin, snapshot and attempts are unchanged.
        """
        record, err = self._lookup(review_id)
        if err:
            return err
        if record.state in ("SUPERSEDED", "WITHDRAWN"):
            return self._err(
                "terminal_state",
                f"Review {record.review_id} is {record.state} and can no longer be confirmed.",
                "review_id",
            )
        if record.state == "CONFIRMED":
            return self._err(
                "already_confirmed",
                f"Review {record.review_id} is already CONFIRMED at {record.confirmed_at}.",
                "review_id",
            )
        if record.pinned_digest_revision is None:
            return self._err(
                "revision_not_pinned",
                f"Review {record.review_id} has no pinned NotebookDigest revision to confirm.",
                "review_id",
            )
        now_dt = self._local_now_dt()
        if now_dt < self._parse_instant(record.opened_at):
            return self._err(
                "clock_precedes_opening",
                f"The current clock {now_dt.isoformat(timespec='seconds')} precedes the opening of review "
                f"{record.review_id} at {record.opened_at}.",
                "review_id",
            )
        latest = record.latest_verification
        if latest is None:
            return self._err(
                "verification_required",
                f"Review {record.review_id} has no verification attempt; call verify_review until the newest result is MATCH.",
                "review_id",
            )
        if latest.result != "MATCH":
            return self._err(
                "verdict_mismatch",
                f"The newest verification attempt on {record.review_id} is MISMATCH; re-verify against the current "
                "parameters before confirming.",
                "review_id",
            )
        return self._rewrite(
            record,
            {
                "state": "CONFIRMED",
                "confirmed_at": now_dt.isoformat(timespec="seconds"),
                "confirmation_lapsed_at": None,
            },
        )

    @tool
    def supersede_review(self, review_id: str, successor_review_id: str, reason: str) -> dict:
        """Retire an earlier decided review in favour of a confirmed replacement.

        The correction path once a record is CONFIRMED or MISMATCHED: a wrong compression
        point, pinned snapshot or pinned revision, or a recompressed journal after a
        MISMATCH, is corrected by this replacement rather than by editing pinned evidence.
        The successor must already be a CONFIRMED review of the same project, so a
        recompressed revision is confirmed before the stale record is retired.

        Args:
            review_id: Earlier review record being retired, e.g. "RVW-0001"; must be
                CONFIRMED or MISMATCHED (an OPEN record is withdrawn instead).
            successor_review_id: The replacement review record, e.g. "RVW-0002"; must
                differ from review_id, belong to PRJ-AMBER and be CONFIRMED.
            reason: Required non-blank explanation stored verbatim as superseded_reason,
                e.g. "Replace pin on revision 15 after cure_temp_c amendment 2026-07-20".

        Returns:
            The earlier review record in state SUPERSEDED with superseded_by,
            superseded_reason and superseded_at, its pin, snapshot and every earlier
            attempt still readable.
        """
        record, err = self._lookup(review_id)
        if err:
            return err
        if record.state in ("SUPERSEDED", "WITHDRAWN"):
            return self._err(
                "terminal_state",
                f"Review {record.review_id} is already {record.state} and cannot be superseded again.",
                "review_id",
            )
        if record.state == "OPEN":
            return self._err(
                "review_open",
                f"Review {record.review_id} is still OPEN; an undecided record is retired with withdraw_review.",
                "review_id",
            )
        if not isinstance(successor_review_id, str) or not successor_review_id.strip():
            return self._err(
                "invalid_successor",
                "successor_review_id must be the review_id of a CONFIRMED review, e.g. 'RVW-0002'.",
                "successor_review_id",
            )
        if successor_review_id == record.review_id:
            return self._err(
                "invalid_successor",
                "successor_review_id must differ from review_id; a record cannot replace itself.",
                "successor_review_id",
            )
        successor = self.config.reviews.get(successor_review_id)
        if successor is None:
            return self._err(
                "invalid_successor",
                f"No review record with id {successor_review_id} exists.",
                "successor_review_id",
            )
        if successor.project_code != record.project_code:
            return self._err(
                "invalid_successor",
                f"Successor {successor.review_id} belongs to project {successor.project_code}, not "
                f"{record.project_code}.",
                "successor_review_id",
            )
        if successor.state != "CONFIRMED":
            return self._err(
                "invalid_successor",
                f"Successor {successor.review_id} is {successor.state}, not CONFIRMED, and cannot replace "
                f"{record.review_id}.",
                "successor_review_id",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._err(
                "reason_required",
                "reason must be a non-blank explanation of why this review is superseded.",
                "reason",
            )
        return self._rewrite(
            record,
            {
                "state": "SUPERSEDED",
                "superseded_by": successor.review_id,
                "superseded_reason": reason,
                "superseded_at": self._now_local(),
            },
        )

    @tool
    def withdraw_review(self, review_id: str, reason: str) -> dict:
        """Retire an OPEN review opened against the wrong point or with a mistyped snapshot.

        Pinned evidence can never be edited, so a record carrying a wrong compression
        point, formulation code or parameter value is withdrawn rather than forced through
        verification. The record becomes terminal and readable, no longer blocks a fresh
        review for the same project and compression point, and its review_id is never
        reused.

        Args:
            review_id: OPEN review record to retire, e.g. "RVW-0001".
            reason: Required non-blank explanation stored verbatim as withdrawn_reason,
                e.g. "Snapshot typed against FORM-AMBER-A by mistake".

        Returns:
            The withdrawn review record with state WITHDRAWN, withdrawn_reason and
            withdrawn_at, its pinned snapshot still readable as history. Open a fresh
            record to correct the pin.
        """
        record, err = self._lookup(review_id)
        if err:
            return err
        if record.state in ("SUPERSEDED", "WITHDRAWN"):
            return self._err(
                "terminal_state",
                f"Review {record.review_id} is already {record.state} and cannot be withdrawn.",
                "review_id",
            )
        if record.state != "OPEN":
            return self._err(
                "review_not_open",
                f"Review {record.review_id} is {record.state}; a decided record is retired by supersede_review, "
                "not by withdrawal.",
                "review_id",
            )
        if not isinstance(reason, str) or not reason.strip():
            return self._err(
                "reason_required",
                "reason must be a non-blank explanation of why this review is withdrawn.",
                "reason",
            )
        return self._rewrite(
            record,
            {
                "state": "WITHDRAWN",
                "withdrawn_reason": reason,
                "withdrawn_at": self._now_local(),
            },
        )

    @tool
    def get_review(self, review_id: str) -> dict:
        """Read one review record in full, independent of any earlier conversation.

        Pure read: returns the complete record so a later session can see the pinned
        parameter snapshot, the pinned digest revision and capacity figures, every cited
        lesson reference, every verification attempt with its differences, the current
        state, the decision timestamps and the supersession or withdrawal fields.

        Args:
            review_id: Review record to read, e.g. "RVW-0001" from open_review or
                list_reviews.

        Returns:
            The full review record: state, pinned_parameter_snapshot,
            pinned_digest_revision, cited_lesson_refs, verification_attempts,
            latest_verification, confirmed_at, confirmation_lapsed_at and the
            superseded/withdrawn fields.
        """
        record, err = self._lookup(review_id)
        if err:
            return err
        return record.model_dump()

    @tool
    def list_reviews(
        self,
        project_code: str,
        state: Optional[
            Literal["OPEN", "CONFIRMED", "MISMATCHED", "SUPERSEDED", "WITHDRAWN"]
        ] = None,
    ) -> dict:
        """List a project's review records newest first so a record id can be found.

        Pure read: shows which revision is currently confirmed, which latest verdict
        governs each record and which earlier records were superseded, so an operator can
        pick the id to read, supersede or re-verify without knowing it in advance.

        Args:
            project_code: Shared case key to list; "PRJ-AMBER" is supported and any other
                code lists nothing.
            state: Optional lifecycle filter - OPEN, CONFIRMED, MISMATCHED, SUPERSEDED or
                WITHDRAWN; omit to list every state.

        Returns:
            {project_code, total, reviews}; each row carries review_id,
            compression_point_date, state, opened_at, confirmed_at, pinned revision and
            capacity figures, latest_verification_result and superseded_by.
        """
        if not isinstance(project_code, str) or not project_code.strip():
            return self._err("invalid_project_code", "project_code must be a non-empty string.", "project_code")
        if state is not None and state not in REVIEW_STATES:
            return self._err(
                "invalid_state_filter",
                f"state must be one of {', '.join(REVIEW_STATES)}; got {state!r}.",
                "state",
            )
        rows: List[ReviewRecord] = []
        if project_code == PROJECT_CODE:
            for record in self.config.reviews.values():
                if state is not None and record.state != state:
                    continue
                rows.append(record)
        rows.sort(key=lambda row: (self._parse_instant(row.opened_at), row.review_id), reverse=True)
        return {
            "project_code": project_code,
            "total": len(rows),
            "reviews": [self._summary_row(record) for record in rows],
        }


TOOL_CLASS = NotebookReview
