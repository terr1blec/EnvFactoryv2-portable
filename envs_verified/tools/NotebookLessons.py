"""NotebookLessons - failure-retrieval desk for Halcyon Coatings Lab's Amberline notebook."""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - depends on the platform tz database
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/Indiana/Indianapolis")
except Exception:  # pragma: no cover
    LOCAL_TZ = timezone(timedelta(hours=-4))

PROJECT_CODE = "PRJ-AMBER"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

ParameterKey = Literal[
    "pigment_load_pct",
    "dispersant_dosage_phr",
    "cure_temp_c",
    "cure_min",
    "gloss_60",
]
FailureCategoryCode = Literal["ORANGE_PEEL", "CRACKING", "BLUSH", "SETTLING", "HAZE"]
FormulationCode = Literal["FORM-AMBER-A", "FORM-AMBER-B"]
RetentionState = Literal["RETAINED", "RETIRED", "SUPERSEDED"]
EvidenceKind = Literal["LAB_REPORT", "PANEL_PHOTOS", "TEST_LOG", "SUPPLIER_COA"]
TrialOutcome = Literal["PASSED", "FAILED"]

PARAMETER_KEYS: List[str] = [
    "pigment_load_pct",
    "dispersant_dosage_phr",
    "cure_temp_c",
    "cure_min",
    "gloss_60",
]
UNIT_BY_KEY: Dict[str, str] = {
    "pigment_load_pct": "percent by mass",
    "dispersant_dosage_phr": "parts per hundred resin",
    "cure_temp_c": "degrees Celsius",
    "cure_min": "minutes",
    "gloss_60": "gloss units",
}
PARAMETER_KEY_NOTES: Dict[str, str] = {
    "pigment_load_pct": "Pigment loading in percent by mass of the mill base.",
    "dispersant_dosage_phr": "Dispersant dosage in parts per hundred resin solids.",
    "cure_temp_c": "Oven cure temperature in degrees Celsius.",
    "cure_min": "Cure hold time in minutes.",
    "gloss_60": "Specular gloss at 60 degrees in gloss units (ASTM D523).",
}
FORMULATION_CODES: List[str] = ["FORM-AMBER-A", "FORM-AMBER-B"]
EVIDENCE_KINDS: List[str] = ["LAB_REPORT", "PANEL_PHOTOS", "TEST_LOG", "SUPPLIER_COA"]
RETENTION_STATES: List[str] = ["RETAINED", "RETIRED", "SUPERSEDED"]
TRIAL_CODE_PATTERN = re.compile(r"^TRL-(\d{4})-([A-Z])$")

FAILURE_CATEGORIES: List[Dict[str, Union[str, int]]] = [
    {
        "code": "ORANGE_PEEL",
        "label": "Orange peel",
        "definition": "Flow and levelling texture defect with citrus-skin dimpling in the cured film.",
        "detection_basis": "ASTM E430 distinctness-of-image and visual flow rating",
        "display_order": 1,
    },
    {
        "code": "CRACKING",
        "label": "Cracking",
        "definition": "Fracture or checking of the dried film, rated by degree and size.",
        "detection_basis": "ISO 4628-4 designation of quantity and size of cracks",
        "display_order": 2,
    },
    {
        "code": "BLUSH",
        "label": "Blush",
        "definition": "Whitening of the film caused by moisture condensing during cure.",
        "detection_basis": "ASTM D16 terminology and visual inspection after cure",
        "display_order": 3,
    },
    {
        "code": "SETTLING",
        "label": "Settling",
        "definition": "Hard pigment settling in the package during storage.",
        "detection_basis": "ASTM D1849 package stability assessment",
        "display_order": 4,
    },
    {
        "code": "HAZE",
        "label": "Haze",
        "definition": "Loss of film clarity measured as reflection haze.",
        "detection_basis": "ASTM D4039 reflection haze at 20 degrees",
        "display_order": 5,
    },
]
CATEGORY_CODES: List[str] = [str(row["code"]) for row in FAILURE_CATEGORIES]


# ---------------------------------------------------------------------------
# Calendar / text helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: object) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("current_time must be an ISO-8601 instant string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"current_time {value!r} is not an ISO-8601 instant: {exc}") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _local_date(instant: str) -> date:
    return _parse_instant(instant).astimezone(LOCAL_TZ).date()


def _parse_civil_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date string, got {type(value).__name__}")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date, got {value!r}") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a zero-padded YYYY-MM-DD calendar date, got {value!r}")
    return parsed


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string, got {type(value).__name__}")
    if not value.strip():
        raise ValueError(f"{field} must not be empty or blank")
    return value


def _optional_text(value: Optional[str], field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_text(value, field)


def _build_evidence_item(
    evidence_ref: object, kind: object, dated_on: object, description: object, now_local: date
) -> Dict[str, str]:
    ref = _require_text(evidence_ref, "evidence_ref")
    if kind not in EVIDENCE_KINDS:
        raise ValueError(f"evidence kind {kind!r} is not one of {EVIDENCE_KINDS}")
    when = _parse_civil_date(dated_on, "dated_on")
    if when > now_local:
        raise ValueError(
            f"evidence {ref!r} has dated_on {when.isoformat()}, after the current local date "
            f"{now_local.isoformat()}; evidence references cannot be future-dated"
        )
    desc = _require_text(description, "description")
    return {"evidence_ref": ref, "kind": str(kind), "dated_on": str(dated_on), "description": desc}


def _normalise_evidence_items(
    items: Optional[List[Dict[str, str]]], now_local: date
) -> List[Dict[str, str]]:
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValueError("evidence_refs must be an array of evidence objects")
    allowed = ["evidence_ref", "kind", "dated_on", "description"]
    normalised: List[Dict[str, str]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(
                f"evidence_refs[{index}] must be an object with evidence_ref, kind, dated_on and description"
            )
        extra = [key for key in item if key not in allowed]
        if extra:
            raise ValueError(f"evidence_refs[{index}] carries unexpected field(s) {extra}; expected exactly {allowed}")
        missing = [key for key in allowed if key not in item]
        if missing:
            raise ValueError(f"evidence_refs[{index}] is missing {missing}; expected exactly {allowed}")
        normalised.append(
            _build_evidence_item(item["evidence_ref"], item["kind"], item["dated_on"], item["description"], now_local)
        )
    codes = [item["evidence_ref"] for item in normalised]
    repeats = sorted({code for code in codes if codes.count(code) > 1})
    if repeats:
        raise ValueError(f"evidence_refs repeats evidence_ref {repeats}; each evidence reference on a lesson must be unique")
    return normalised


def _validate_evidence_payload(entries: object, now_local: date) -> None:
    """Validate stored or submitted evidence entries (extra stored fields are tolerated)."""
    if entries is None:
        return
    if not isinstance(entries, list):
        raise ValueError("evidence_refs must be an array of evidence objects")
    codes: List[str] = []
    for index, item in enumerate(entries):
        if not isinstance(item, dict):
            raise ValueError(
                f"evidence_refs[{index}] must be an object with evidence_ref, kind, dated_on and description"
            )
        missing = [key for key in ("evidence_ref", "kind", "dated_on", "description") if key not in item]
        if missing:
            raise ValueError(f"evidence_refs[{index}] is missing {missing}")
        built = _build_evidence_item(
            item["evidence_ref"], item["kind"], item["dated_on"], item["description"], now_local
        )
        codes.append(built["evidence_ref"])
    repeats = sorted({code for code in codes if codes.count(code) > 1})
    if repeats:
        raise ValueError(f"evidence_refs repeats evidence_ref {repeats}; each evidence reference on a lesson must be unique")


def _validate_snapshot_payload(snapshot: object, trial: dict, failed_on: date, now_local: date) -> None:
    if not isinstance(snapshot, dict):
        raise ValueError("parameter_snapshot must be an object with formulation_code, parameter_effective_date, values and capture_source")
    formulation = snapshot.get("formulation_code")
    if formulation != trial.get("formulation_code"):
        raise ValueError(
            f"parameter_snapshot.formulation_code {formulation!r} must match the trial's formulation_code "
            f"{trial.get('formulation_code')!r}"
        )
    effective = _parse_civil_date(snapshot.get("parameter_effective_date"), "parameter_snapshot.parameter_effective_date")
    if effective > failed_on:
        raise ValueError(
            f"parameter_snapshot.parameter_effective_date {effective.isoformat()} is later than failed_on_date "
            f"{failed_on.isoformat()}; the capture must be the parameter set in force at failure"
        )
    if effective > now_local:
        raise ValueError(
            f"parameter_snapshot.parameter_effective_date {effective.isoformat()} is after the current local date "
            f"{now_local.isoformat()}"
        )
    _require_text(snapshot.get("capture_source"), "parameter_snapshot.capture_source")
    values = snapshot.get("values")
    if not isinstance(values, list):
        raise ValueError("parameter_snapshot.values must be an array of {key, value, unit} objects")
    seen: List[str] = []
    for index, item in enumerate(values):
        if not isinstance(item, dict):
            raise ValueError(f"parameter_snapshot.values[{index}] must be an object with key, value and unit")
        extra = [key for key in item if key not in ("key", "value", "unit")]
        if extra:
            raise ValueError(
                f"parameter_snapshot.values[{index}] carries unexpected field(s) {extra}; expected exactly ['key', 'value', 'unit']"
            )
        missing = [key for key in ("key", "value", "unit") if key not in item]
        if missing:
            raise ValueError(
                f"parameter_snapshot.values[{index}] is missing {missing}; expected exactly ['key', 'value', 'unit']"
            )
        key = item["key"]
        if key not in UNIT_BY_KEY:
            raise ValueError(
                f"parameter_snapshot.values[{index}].key {key!r} is not one of {PARAMETER_KEYS}"
            )
        if key in seen:
            raise ValueError(f"parameter_snapshot.values repeats key {key!r}; each shared key may appear once")
        unit = item["unit"]
        if unit != UNIT_BY_KEY[key]:
            raise ValueError(
                f"parameter_snapshot.values[{index}].unit {unit!r} does not match the fixed unit "
                f"{UNIT_BY_KEY[key]!r} for key {key!r}"
            )
        raw = item["value"]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"parameter_snapshot.values[{index}].value must be a JSON number, got {type(raw).__name__}")
        number = float(raw)
        if not math.isfinite(number):
            raise ValueError(f"parameter_snapshot.values[{index}].value must be finite")
        if number < 0:
            raise ValueError(f"parameter_snapshot.values[{index}].value must be zero or positive")
        seen.append(str(key))
    missing_keys = [key for key in PARAMETER_KEYS if key not in seen]
    if missing_keys:
        raise ValueError(
            f"parameter_snapshot.values is missing {missing_keys}; exactly the five shared keys {PARAMETER_KEYS} "
            "with their fixed units are required"
        )


def _validate_lesson_payload(
    *,
    trial: dict,
    failure_category: object,
    failed_on_date: object,
    observation: object,
    evidence_refs: List[Dict[str, str]],
    snapshot: object,
    now_local: date,
) -> None:
    trial_code = trial.get("trial_code")
    if trial.get("outcome") != "FAILED":
        raise ValueError(
            f"trial {trial_code!r} has outcome {trial.get('outcome')!r}; a lesson can only be recorded against a FAILED trial"
        )
    if failure_category not in CATEGORY_CODES:
        raise ValueError(f"failure_category {failure_category!r} is not in the shared catalogue {CATEGORY_CODES}")
    failed_on = _parse_civil_date(failed_on_date, "failed_on_date")
    trial_date = _parse_civil_date(trial.get("trial_date"), "trial_date")
    if failed_on < trial_date:
        raise ValueError(
            f"failed_on_date {failed_on.isoformat()} precedes the run date {trial_date.isoformat()} of trial "
            f"{trial_code!r}; a failure is observed on or after the trial run"
        )
    if failed_on > now_local:
        raise ValueError(
            f"failed_on_date {failed_on.isoformat()} is after the current local date {now_local.isoformat()}"
        )
    _require_text(observation, "observation")
    _validate_snapshot_payload(snapshot, trial, failed_on, now_local)
    _validate_evidence_payload(evidence_refs, now_local)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class ParameterValue(BaseModel):
    key: ParameterKey = Field(description="One of the five shared parameter keys.")
    value: Union[int, float] = Field(description="Captured numeric value in the key's fixed unit.")
    unit: str = Field(description="Fixed verbatim unit string for the key.")

    @field_validator("value", mode="before")
    @classmethod
    def _numeric(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"parameter value must be a JSON number, got {type(value).__name__}")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("parameter value must be a finite number")
        if number < 0:
            raise ValueError("parameter value must be zero or positive")
        return value


class CapturedParameterSnapshot(BaseModel):
    formulation_code: FormulationCode = Field(description="Formulation line the capture belongs to.")
    parameter_effective_date: str = Field(description="Civil date of the parameter set carried at the bench.")
    values: List[ParameterValue] = Field(default_factory=list, description="The five shared key/value/unit entries.")
    capture_source: str = Field(description="How the bench copy was obtained.")
    captured_at: str = Field(description="Instant the capture was transcribed into the lesson.")

    @field_validator("parameter_effective_date")
    @classmethod
    def _date_shape(cls, value: str) -> str:
        _parse_civil_date(value, "parameter_effective_date")
        return value

    @field_validator("capture_source", mode="before")
    @classmethod
    def _source(cls, value: object) -> str:
        return _require_text(value, "capture_source")


class EvidenceReference(BaseModel):
    evidence_ref: str = Field(description="Local evidence identifier, unique within its lesson.")
    kind: EvidenceKind = Field(description="LAB_REPORT, PANEL_PHOTOS, TEST_LOG or SUPPLIER_COA.")
    dated_on: str = Field(description="Civil date the evidence itself carries.")
    description: str = Field(description="What the evidence shows.")
    recorded_at: str = Field(description="Instant the reference was attached.")

    @field_validator("dated_on")
    @classmethod
    def _date_shape(cls, value: str) -> str:
        _parse_civil_date(value, "dated_on")
        return value

    @field_validator("evidence_ref", "description", mode="before")
    @classmethod
    def _text(cls, value: object) -> str:
        return _require_text(value, "evidence field")


class FailureTrial(BaseModel):
    trial_code: str = Field(description="Notebook trial identifier TRL-YYMM-X.")
    project_code: Literal["PRJ-AMBER"] = Field(default=PROJECT_CODE, description="Notebook project code.")
    formulation_code: FormulationCode = Field(description="Formulation line in force at the run.")
    trial_date: str = Field(description="Civil run date in America/Indiana/Indianapolis.")
    test_method: str = Field(description="Standard method and rating scheme used at the bench.")
    panel_ref: str = Field(description="Substrate/panel identifier.")
    operator_initials: str = Field(description="Bench operator initials.")
    outcome: TrialOutcome = Field(description="PASSED or FAILED as recorded at the bench.")
    recorded_at: str = Field(description="Instant the trial record was registered.")

    @field_validator("trial_date")
    @classmethod
    def _date_shape(cls, value: str) -> str:
        _parse_civil_date(value, "trial_date")
        return value

    @field_validator("trial_code", "test_method", "panel_ref", "operator_initials", mode="before")
    @classmethod
    def _text(cls, value: object) -> str:
        return _require_text(value, "trial field")


class FailureLesson(BaseModel):
    lesson_code: str = Field(description="Durable lesson identifier LSN-YYMM-X-NN.")
    project_code: Literal["PRJ-AMBER"] = Field(default=PROJECT_CODE, description="Notebook project code.")
    trial_code: str = Field(description="Trial that produced the failure.")
    failure_category: FailureCategoryCode = Field(description="Closed defect category of the observation.")
    failed_on_date: str = Field(description="Civil date the failure was observed.")
    observation: str = Field(description="What was seen, where, and how severe.")
    root_cause_note: Optional[str] = Field(default=None, description="Root-cause note; null when not recorded.")
    corrective_note: Optional[str] = Field(default=None, description="Corrective note; null when not recorded.")
    evidence_refs: List[EvidenceReference] = Field(default_factory=list, description="Dated evidence attached to the lesson.")
    parameter_snapshot: CapturedParameterSnapshot = Field(description="Bench capture of the parameters in force.")
    retention_state: RetentionState = Field(default="RETAINED", description="RETAINED, RETIRED or SUPERSEDED.")
    recorded_at: str = Field(description="Instant the lesson was recorded.")
    supersedes_lesson_code: Optional[str] = Field(default=None, description="Lesson this correction replaces.")
    superseded_by_lesson_code: Optional[str] = Field(default=None, description="Correction that replaced this lesson.")

    @field_validator("failed_on_date")
    @classmethod
    def _date_shape(cls, value: str) -> str:
        _parse_civil_date(value, "failed_on_date")
        return value

    @field_validator("lesson_code", "trial_code", "observation", mode="before")
    @classmethod
    def _text(cls, value: object) -> str:
        return _require_text(value, "lesson field")


class LessonStateChange(BaseModel):
    lesson_code: str = Field(description="Lesson whose retention or correction changed.")
    from_state: RetentionState = Field(description="State before the change.")
    to_state: RetentionState = Field(description="State after the change.")
    effective_date: str = Field(description="Civil date the change takes effect.")
    recorded_at: str = Field(description="Instant the change was recorded.")
    reason: str = Field(description="Why the change was made.")
    replacement_lesson_code: Optional[str] = Field(default=None, description="Replacement lesson when superseded.")

    @field_validator("effective_date")
    @classmethod
    def _date_shape(cls, value: str) -> str:
        _parse_civil_date(value, "effective_date")
        return value

    @field_validator("lesson_code", "reason", mode="before")
    @classmethod
    def _text(cls, value: object) -> str:
        return _require_text(value, "state change field")


# ---------------------------------------------------------------------------
# Opening fixtures (dated, aligned with the shared opening instant)
# ---------------------------------------------------------------------------


def _opening_trials() -> Dict[str, FailureTrial]:
    rows = [
        (
            "TRL-2603-A",
            "FORM-AMBER-A",
            "2026-03-02",
            "ASTM D523 60-degree gloss plus visual flow rating per ASTM E430; flow rating 8 of 10",
            "PNL-2603-A-07",
            "RQ",
            "PASSED",
        ),
        (
            "TRL-2604-B",
            "FORM-AMBER-A",
            "2026-04-17",
            "ASTM E430 distinctness-of-image with visual orange-peel rating; flow rating 3 of 10",
            "PNL-2604-B-12",
            "RQ",
            "FAILED",
        ),
        (
            "TRL-2606-C",
            "FORM-AMBER-B",
            "2026-06-09",
            "ISO 4628-4 cracking designation plus ASTM D523 60-degree gloss",
            "PNL-2606-C-03",
            "RQ",
            "FAILED",
        ),
        (
            "TRL-2607-D",
            "FORM-AMBER-B",
            "2026-07-17",
            "ASTM D523 gloss and ASTM D4039 reflection haze; no defect observed",
            "PNL-2607-D-05",
            "RQ",
            "PASSED",
        ),
    ]
    return {
        code: FailureTrial(
            trial_code=code,
            formulation_code=formulation,
            trial_date=trial_date,
            test_method=test_method,
            panel_ref=panel_ref,
            operator_initials=initials,
            outcome=outcome,
            recorded_at=OPENING_INSTANT,
        )
        for code, formulation, trial_date, test_method, panel_ref, initials, outcome in rows
    }


def _snapshot(
    formulation: str, effective_date: str, capture_source: str, values: List[tuple]
) -> CapturedParameterSnapshot:
    return CapturedParameterSnapshot(
        formulation_code=formulation,
        parameter_effective_date=effective_date,
        capture_source=capture_source,
        captured_at=OPENING_INSTANT,
        values=[ParameterValue(key=key, value=value, unit=UNIT_BY_KEY[key]) for key, value in values],
    )


def _opening_lessons() -> Dict[str, FailureLesson]:
    peel = FailureLesson(
        lesson_code="LSN-2604-B-01",
        trial_code="TRL-2604-B",
        failure_category="ORANGE_PEEL",
        failed_on_date="2026-04-19",
        observation=(
            "Citrus-skin dimpling across the upper third of panel PNL-2604-B-12; visual flow rating 3 of 10 "
            "against ASTM E430."
        ),
        root_cause_note=(
            "Solvent balance in the FORM-AMBER-A line released too quickly at 130 degrees Celsius, so the film "
            "skinned before it could level."
        ),
        corrective_note=(
            "Raise the cure temperature and slow the reducer in the successor line; re-rate flow on every panel."
        ),
        evidence_refs=[
            EvidenceReference(
                evidence_ref="EVD-2604-B-LAB-01",
                kind="LAB_REPORT",
                dated_on="2026-04-19",
                description="Lab report: orange-peel flow rating 3 of 10 on panel PNL-2604-B-12.",
                recorded_at=OPENING_INSTANT,
            ),
            EvidenceReference(
                evidence_ref="EVD-2604-B-PHO-01",
                kind="PANEL_PHOTOS",
                dated_on="2026-04-19",
                description="Panel photographs of the dimpled flow texture, upper half of PNL-2604-B-12.",
                recorded_at=OPENING_INSTANT,
            ),
        ],
        parameter_snapshot=_snapshot(
            "FORM-AMBER-A",
            "2026-03-02",
            "printed run card capture (simulator-local fixture for the FORM-AMBER-A line; this desk never reads the parameter register)",
            [
                ("pigment_load_pct", 16.0),
                ("dispersant_dosage_phr", 0.9),
                ("cure_temp_c", 130),
                ("cure_min", 20),
                ("gloss_60", 58),
            ],
        ),
        retention_state="RETAINED",
        recorded_at=OPENING_INSTANT,
    )
    cracking = FailureLesson(
        lesson_code="LSN-2606-C-01",
        trial_code="TRL-2606-C",
        failure_category="CRACKING",
        failed_on_date="2026-06-11",
        observation=(
            "Fine cracking, ISO 4628-4 designation 3, distributed evenly over panel PNL-2606-C-03 after the "
            "24-hour cure hold."
        ),
        root_cause_note=(
            "Film build above 60 micrometres with a 25-minute hold at 145 degrees Celsius; internal stress during "
            "cure opened the film."
        ),
        corrective_note="Hold film build to 50 micrometres and extend flash-off before the cure ramp.",
        evidence_refs=[
            EvidenceReference(
                evidence_ref="EVD-2606-C-LAB-01",
                kind="LAB_REPORT",
                dated_on="2026-06-11",
                description="Lab report: fine cracking, ISO 4628-4 designation 3, on panel PNL-2606-C-03.",
                recorded_at=OPENING_INSTANT,
            )
        ],
        parameter_snapshot=_snapshot(
            "FORM-AMBER-B",
            "2026-06-11",
            "chemist readback transcribed 2026-06-11 onto the run card",
            [
                ("pigment_load_pct", 18.5),
                ("dispersant_dosage_phr", 1.2),
                ("cure_temp_c", 145),
                ("cure_min", 25),
                ("gloss_60", 62),
            ],
        ),
        retention_state="RETAINED",
        recorded_at=OPENING_INSTANT,
    )
    return {lesson.lesson_code: lesson for lesson in (peel, cracking)}


class NotebookLessonsState(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Current instant, owned by the runtime.")
    trials: Dict[str, FailureTrial] = Field(
        default_factory=_opening_trials, description="Trials keyed by trial_code."
    )
    lessons: Dict[str, FailureLesson] = Field(
        default_factory=_opening_lessons, description="Failure lessons keyed by lesson_code."
    )
    lesson_state_changes: List[LessonStateChange] = Field(
        default_factory=list, description="Dated retention and supersession history."
    )

    @field_validator("current_time")
    @classmethod
    def _instant(cls, value: str) -> str:
        return _parse_instant(value).isoformat()

    @model_validator(mode="after")
    def _keys_match_identifiers(self) -> "NotebookLessonsState":
        for key, trial in self.trials.items():
            if trial.trial_code != key:
                raise ValueError(
                    f"trials[{key!r}] holds trial_code {trial.trial_code!r}; the dictionary key must equal the record's trial_code"
                )
        for key, lesson in self.lessons.items():
            if lesson.lesson_code != key:
                raise ValueError(
                    f"lessons[{key!r}] holds lesson_code {lesson.lesson_code!r}; the dictionary key must equal the record's lesson_code"
                )
        return self


# ---------------------------------------------------------------------------
# Authoring hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/trials", "/lessons", "/lesson_state_changes"],
    "advance": [],
    "protected": [
        "/current_time",
        "/trials/*/trial_code",
        "/lessons/*/lesson_code",
        "/lessons/*/parameter_snapshot",
    ],
    "collections": {
        "/trials": {"key": "trial_code"},
        "/lessons": {"key": "lesson_code"},
    },
}

LESSON_IMMUTABLE_FIELDS = [
    "trial_code",
    "failure_category",
    "failed_on_date",
    "observation",
    "root_cause_note",
    "corrective_note",
    "evidence_refs",
    "parameter_snapshot",
    "recorded_at",
    "supersedes_lesson_code",
]
TRIAL_IMMUTABLE_WITH_LESSON = [
    "formulation_code",
    "trial_date",
    "test_method",
    "panel_ref",
    "operator_initials",
    "outcome",
    "recorded_at",
]


def _trial_has_lessons(lessons: dict, trial_code: str) -> bool:
    return any(lesson.get("trial_code") == trial_code for lesson in lessons.values())


def _effective_floor(lesson: FailureLesson, rows: List[LessonStateChange]) -> date:
    floor = _local_date(lesson.recorded_at)
    for row in rows:
        if row.lesson_code == lesson.lesson_code:
            moment = date.fromisoformat(row.effective_date)
            if moment > floor:
                floor = moment
    return floor


def _canonical_content(
    *,
    trial_code: object,
    failure_category: object,
    failed_on_date: object,
    observation: object,
    root_cause_note: object,
    corrective_note: object,
    evidence_refs: List[dict],
    snapshot: dict,
) -> str:
    payload = {
        "trial_code": trial_code,
        "failure_category": failure_category,
        "failed_on_date": failed_on_date,
        "observation": observation,
        "root_cause_note": root_cause_note,
        "corrective_note": corrective_note,
        "evidence_refs": sorted(
            [
                {
                    "evidence_ref": item.get("evidence_ref"),
                    "kind": item.get("kind"),
                    "dated_on": item.get("dated_on"),
                    "description": item.get("description"),
                }
                for item in evidence_refs
            ],
            key=lambda entry: str(entry["evidence_ref"]),
        ),
        "parameter_snapshot": {
            "formulation_code": snapshot.get("formulation_code"),
            "parameter_effective_date": snapshot.get("parameter_effective_date"),
            "capture_source": snapshot.get("capture_source"),
            "values": sorted(
                [
                    {"key": value.get("key"), "value": value.get("value"), "unit": value.get("unit")}
                    for value in (snapshot.get("values") or [])
                ],
                key=lambda entry: str(entry["key"]),
            ),
        },
    }
    return json.dumps(payload, sort_keys=True)


def _canonical_from_lesson(lesson: FailureLesson) -> str:
    return _canonical_content(
        trial_code=lesson.trial_code,
        failure_category=lesson.failure_category,
        failed_on_date=lesson.failed_on_date,
        observation=lesson.observation,
        root_cause_note=lesson.root_cause_note,
        corrective_note=lesson.corrective_note,
        evidence_refs=[entry.model_dump() for entry in lesson.evidence_refs],
        snapshot=lesson.parameter_snapshot.model_dump(),
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain guard for Seed/Advance authoring of the failure library."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"authoring mode {mode!r} is not supported; expected 'seed' or 'advance'")
    now_local = _local_date(after.get("current_time") or before.get("current_time") or OPENING_INSTANT)
    trials_before = before.get("trials") or {}
    trials_after = after.get("trials") or {}
    lessons_before = before.get("lessons") or {}
    lessons_after = after.get("lessons") or {}
    changes_before = before.get("lesson_state_changes") or []
    changes_after = after.get("lesson_state_changes") or []

    for code in trials_before:
        if code not in trials_after:
            raise ValueError(
                f"trial {code!r} cannot be removed from /trials; trials are retained source evidence"
            )
    for code in lessons_before:
        if code not in lessons_after:
            raise ValueError(
                f"lesson {code!r} cannot be removed from /lessons; retire it through "
                "change_lesson_retention instead of deleting retained knowledge"
            )
    for row in changes_before:
        if row not in changes_after:
            raise ValueError(
                f"lesson_state_changes row for lesson {row.get('lesson_code')!r} effective "
                f"{row.get('effective_date')!r} cannot be rewritten or removed; history is append-only"
            )

    for code, previous in trials_before.items():
        current = trials_after[code]
        if _trial_has_lessons(lessons_after, code) or _trial_has_lessons(lessons_before, code):
            for field in TRIAL_IMMUTABLE_WITH_LESSON:
                if previous.get(field) != current.get(field):
                    raise ValueError(
                        f"trial {code!r} field {field!r} is immutable once a lesson is attached: kept "
                        f"{previous.get(field)!r}, got {current.get(field)!r}; register the corrected trial under a "
                        "new trial_code and supersede the lesson against it"
                    )

    new_rows = [row for row in changes_after if row not in changes_before]
    for code, previous in lessons_before.items():
        current = lessons_after[code]
        for field in LESSON_IMMUTABLE_FIELDS:
            if previous.get(field) != current.get(field):
                raise ValueError(
                    f"lesson {code!r} field {field!r} is immutable: kept {previous.get(field)!r}, got "
                    f"{current.get(field)!r}; correct it with supersede_lesson, which keeps this lesson readable"
                )
        if previous.get("retention_state") != current.get("retention_state"):
            recorded = any(
                row.get("lesson_code") == code and row.get("to_state") == current.get("retention_state")
                for row in new_rows
            )
            if not recorded:
                raise ValueError(
                    f"lesson {code!r} field 'retention_state' cannot change from {previous.get('retention_state')!r} "
                    f"to {current.get('retention_state')!r} without a dated lesson_state_changes row recording that "
                    "transition through change_lesson_retention"
                )
        if previous.get("superseded_by_lesson_code") != current.get("superseded_by_lesson_code"):
            recorded = any(
                row.get("lesson_code") == code and row.get("to_state") == "SUPERSEDED" for row in new_rows
            )
            if not recorded:
                raise ValueError(
                    f"lesson {code!r} field 'superseded_by_lesson_code' cannot change to "
                    f"{current.get('superseded_by_lesson_code')!r} without a dated SUPERSEDED state row from "
                    "supersede_lesson"
                )

    for code in sorted(lessons_after):
        lesson = lessons_after[code]
        trial = trials_after.get(lesson.get("trial_code"))
        if trial is None:
            raise ValueError(
                f"lesson {code!r} cites unknown trial {lesson.get('trial_code')!r}; registered trials are "
                f"{sorted(trials_after)}"
            )
        _validate_lesson_payload(
            trial=trial,
            failure_category=lesson.get("failure_category"),
            failed_on_date=lesson.get("failed_on_date"),
            observation=lesson.get("observation"),
            evidence_refs=lesson.get("evidence_refs") or [],
            snapshot=lesson.get("parameter_snapshot"),
            now_local=now_local,
        )
        if code not in lessons_before and lesson.get("retention_state") != "RETAINED":
            raise ValueError(
                f"new lesson {code!r} must start RETAINED, got {lesson.get('retention_state')!r}; retire it later "
                "with a dated change_lesson_retention call"
            )
        target = lesson.get("superseded_by_lesson_code")
        if target is not None:
            if target not in lessons_after:
                raise ValueError(
                    f"lesson {code!r} field 'superseded_by_lesson_code' names unknown lesson {target!r}; known codes "
                    f"are {sorted(lessons_after)}"
                )
            if lessons_after[target].get("supersedes_lesson_code") != code:
                raise ValueError(
                    f"lesson {code!r} and lesson {target!r} disagree on the correction link; {target!r} must carry "
                    f"supersedes_lesson_code {code!r}"
                )
            if lesson.get("retention_state") != "SUPERSEDED":
                raise ValueError(
                    f"lesson {code!r} field 'retention_state' must be 'SUPERSEDED' when superseded_by_lesson_code is "
                    f"{target!r}, got {lesson.get('retention_state')!r}"
                )
        source = lesson.get("supersedes_lesson_code")
        if source is not None:
            if source not in lessons_after:
                raise ValueError(
                    f"lesson {code!r} field 'supersedes_lesson_code' names unknown lesson {source!r}; known codes are "
                    f"{sorted(lessons_after)}"
                )
            if lessons_after[source].get("superseded_by_lesson_code") != code:
                raise ValueError(
                    f"lesson {code!r} and lesson {source!r} disagree on the correction link; {source!r} must carry "
                    f"superseded_by_lesson_code {code!r}"
                )

    live: Dict[tuple, str] = {}
    for code in sorted(lessons_after):
        lesson = lessons_after[code]
        if lesson.get("retention_state") in ("RETAINED", "RETIRED"):
            pair = (lesson.get("trial_code"), lesson.get("failure_category"))
            if pair in live:
                raise ValueError(
                    f"lessons {live[pair]!r} and {code!r} are both live for trial {pair[0]!r} category {pair[1]!r}; "
                    "only one RETAINED or RETIRED lesson may exist per trial and category - retire one or correct it "
                    "with supersede_lesson"
                )
            live[pair] = code


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class NotebookLessons:
    """Failure-retrieval desk for the Amberline materials notebook (project PRJ-AMBER)."""

    def __init__(self, config: dict):
        self.config = NotebookLessonsState(**config)

    # -- internals ---------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> date:
        return _local_date(self.config.current_time)

    def _working(self) -> NotebookLessonsState:
        return self.config.model_copy(deep=True)

    def _failed(self, code: str, message: str) -> dict:
        return {"success": False, "error": {"code": code, "message": message}}

    def _trial_public(self, trial: Optional[FailureTrial]) -> Optional[dict]:
        if trial is None:
            return None
        attached = sorted(
            code for code, lesson in self.config.lessons.items() if lesson.trial_code == trial.trial_code
        )
        return {
            "trial_code": trial.trial_code,
            "project_code": trial.project_code,
            "formulation_code": trial.formulation_code,
            "trial_date": trial.trial_date,
            "test_method": trial.test_method,
            "panel_ref": trial.panel_ref,
            "operator_initials": trial.operator_initials,
            "outcome": trial.outcome,
            "recorded_at": trial.recorded_at,
            "lesson_codes": attached,
            "lesson_count": len(attached),
        }

    def _state_change_public(self, row: LessonStateChange) -> dict:
        return {
            "lesson_code": row.lesson_code,
            "from_state": row.from_state,
            "to_state": row.to_state,
            "effective_date": row.effective_date,
            "recorded_at": row.recorded_at,
            "reason": row.reason,
            "replacement_lesson_code": row.replacement_lesson_code,
        }

    def _snapshot_public(self, snapshot: CapturedParameterSnapshot) -> dict:
        values = {entry.key: entry for entry in snapshot.values}
        return {
            "formulation_code": snapshot.formulation_code,
            "parameter_effective_date": snapshot.parameter_effective_date,
            "capture_source": snapshot.capture_source,
            "captured_at": snapshot.captured_at,
            "values": [
                {"key": key, "value": values[key].value, "unit": values[key].unit}
                for key in PARAMETER_KEYS
                if key in values
            ],
        }

    def _lesson_public(self, lesson: FailureLesson) -> dict:
        history = [
            self._state_change_public(row)
            for row in self.config.lesson_state_changes
            if row.lesson_code == lesson.lesson_code
        ]
        history.sort(key=lambda row: (row["effective_date"], row["recorded_at"], row["to_state"]))
        return {
            "lesson_code": lesson.lesson_code,
            "project_code": lesson.project_code,
            "trial_code": lesson.trial_code,
            "trial": self._trial_public(self.config.trials.get(lesson.trial_code)),
            "failure_category": lesson.failure_category,
            "failed_on_date": lesson.failed_on_date,
            "retention_state": lesson.retention_state,
            "citable": lesson.retention_state == "RETAINED",
            "observation": lesson.observation,
            "root_cause_note": lesson.root_cause_note,
            "corrective_note": lesson.corrective_note,
            "evidence_refs": [
                {
                    "evidence_ref": entry.evidence_ref,
                    "kind": entry.kind,
                    "dated_on": entry.dated_on,
                    "description": entry.description,
                    "recorded_at": entry.recorded_at,
                }
                for entry in lesson.evidence_refs
            ],
            "parameter_snapshot": self._snapshot_public(lesson.parameter_snapshot),
            "recorded_at": lesson.recorded_at,
            "supersedes_lesson_code": lesson.supersedes_lesson_code,
            "superseded_by_lesson_code": lesson.superseded_by_lesson_code,
            "retention_history": history,
        }

    def _next_lesson_code(self, lessons: Dict[str, FailureLesson], trial_code: str) -> str:
        match = TRIAL_CODE_PATTERN.match(trial_code)
        if match is None:
            raise ValueError(
                f"trial_code {trial_code!r} does not have the notebook shape TRL-YYMM-X, so no lesson code can be "
                "derived from it"
            )
        prefix = f"LSN-{match.group(1)}-{match.group(2)}-"
        highest = 0
        for code in lessons:
            if not code.startswith(prefix):
                continue
            suffix = code[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
        candidate = highest + 1
        while f"{prefix}{candidate:02d}" in lessons:
            candidate += 1
        return f"{prefix}{candidate:02d}"

    def _assert_pair_available(
        self,
        lessons: Dict[str, FailureLesson],
        trial_code: str,
        failure_category: str,
        ignore: Optional[str] = None,
    ) -> None:
        for code in sorted(lessons):
            lesson = lessons[code]
            if code == ignore:
                continue
            if (
                lesson.trial_code == trial_code
                and lesson.failure_category == failure_category
                and lesson.retention_state in ("RETAINED", "RETIRED")
            ):
                raise ValueError(
                    f"lesson {code!r} already holds the live {failure_category} lesson for trial {trial_code!r} "
                    f"({lesson.retention_state}); correct that lesson with supersede_lesson instead of recording a "
                    "second live lesson for the same trial and category"
                )

    def _today_text(self) -> str:
        return self._today().isoformat()

    # -- public tools ------------------------------------------------------
    @tool
    def search_lessons(
        self,
        failure_category: Optional[List[Literal["ORANGE_PEEL", "CRACKING", "BLUSH", "SETTLING", "HAZE"]]] = None,
        trial_code: Optional[str] = None,
        formulation_code: Optional[Literal["FORM-AMBER-A", "FORM-AMBER-B"]] = None,
        from_date: Optional[str] = None,
        until_date: Optional[str] = None,
        include_retired: bool = False,
        lesson_code: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """Search retained failure lessons, or read one lesson back by its exact code.

        Each result carries its trial, its dated evidence references and the five-key parameter snapshot
        captured at failure, so a journal can cite the lesson instead of restating the trial narrative.
        RETIRED lessons stay readable and SUPERSEDED lessons show their correction link. The date window
        compares failed_on_date inclusively on both ends. Read-only: no state is written.

        Args:
            failure_category: Optional array of defect codes to match, e.g. ["ORANGE_PEEL", "CRACKING"].
            trial_code: Optional exact trial code, e.g. TRL-2604-B; unknown codes are refused.
            formulation_code: Optional FORM-AMBER-A / FORM-AMBER-B filter on the trial's line.
            from_date: Optional inclusive earliest failed_on_date, YYYY-MM-DD.
            until_date: Optional inclusive latest failed_on_date, YYYY-MM-DD.
            include_retired: When true also returns RETIRED and SUPERSEDED lessons; default false returns RETAINED only.
            lesson_code: Optional exact lesson code such as LSN-2604-B-01; returns that single lesson in any retention state.
            limit: Maximum lessons returned, 1-200, default 25; order is failed_on_date descending then lesson_code.

        Returns:
            {"success": true, "total_matched", "returned", "has_more", "lessons": [...]} where each lesson lists trial_code, failure_category, failed_on_date, retention_state, citable, evidence_refs, parameter_snapshot and retention_history.
        """
        try:
            if not isinstance(include_retired, bool):
                raise ValueError("include_retired must be true or false")
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise ValueError("limit must be an integer between 1 and 200")
            if limit < 1 or limit > 200:
                raise ValueError(f"limit {limit} is out of range; choose 1 to 200")
            categories: Optional[List[str]] = None
            if failure_category is not None:
                if not isinstance(failure_category, list):
                    raise ValueError(f"failure_category must be an array of codes from {CATEGORY_CODES}")
                unknown = [code for code in failure_category if code not in CATEGORY_CODES]
                if unknown:
                    raise ValueError(f"failure_category {unknown} is not in the shared catalogue {CATEGORY_CODES}")
                categories = [str(code) for code in failure_category]
            window_from = None if from_date is None else _parse_civil_date(from_date, "from_date")
            window_until = None if until_date is None else _parse_civil_date(until_date, "until_date")
            if window_from is not None and window_until is not None and window_from > window_until:
                raise ValueError(
                    f"from_date {window_from.isoformat()} is later than until_date {window_until.isoformat()}; the "
                    "window is inclusive and must not be inverted"
                )
            if trial_code is not None:
                _require_text(trial_code, "trial_code")
                if trial_code not in self.config.trials:
                    raise ValueError(
                        f"trial_code {trial_code!r} is unknown; registered codes are {sorted(self.config.trials)}"
                    )
            if formulation_code is not None and formulation_code not in FORMULATION_CODES:
                raise ValueError(f"formulation_code {formulation_code!r} is not one of {FORMULATION_CODES}")
            if lesson_code is not None:
                _require_text(lesson_code, "lesson_code")
                lesson = self.config.lessons.get(lesson_code)
                if lesson is None:
                    raise ValueError(
                        f"lesson_code {lesson_code!r} is unknown; search by category and window, or list_trials, to "
                        "discover the registered lesson codes"
                    )
                return {
                    "success": True,
                    "total_matched": 1,
                    "returned": 1,
                    "has_more": False,
                    "lessons": [self._lesson_public(lesson)],
                }
            chosen: List[FailureLesson] = []
            for code in sorted(self.config.lessons):
                lesson = self.config.lessons[code]
                trial = self.config.trials.get(lesson.trial_code)
                if not include_retired and lesson.retention_state != "RETAINED":
                    continue
                if categories is not None and lesson.failure_category not in categories:
                    continue
                if trial_code is not None and lesson.trial_code != trial_code:
                    continue
                if formulation_code is not None and (trial is None or trial.formulation_code != formulation_code):
                    continue
                failed = date.fromisoformat(lesson.failed_on_date)
                if window_from is not None and failed < window_from:
                    continue
                if window_until is not None and failed > window_until:
                    continue
                chosen.append(lesson)
            chosen.sort(key=lambda row: (-date.fromisoformat(row.failed_on_date).toordinal(), row.lesson_code))
            page = chosen[:limit]
            return {
                "success": True,
                "total_matched": len(chosen),
                "returned": len(page),
                "has_more": len(chosen) > len(page),
                "lessons": [self._lesson_public(lesson) for lesson in page],
            }
        except ValueError as exc:
            return self._failed("INVALID_SEARCH", str(exc))

    @tool
    def list_failure_categories(self) -> dict:
        """List the closed defect catalogue, the shared parameter keys and the retention vocabulary.

        Read-only reference read: use the returned codes for search_lessons and record_lesson, and the
        returned key/unit pairs when assembling a parameter snapshot. Nothing is written.

        Returns:
            {"success": true, "failure_categories": [...], "parameter_keys": [...], "evidence_kinds": [...], "retention_states": [...]}; each category carries code, label, definition, detection_basis and display_order.
        """
        retention_notes = {
            "RETAINED": "Citable current truth; returned by default search.",
            "RETIRED": "Readable but not citable; excluded from default search, never expires, reinstatable.",
            "SUPERSEDED": "Readable history replaced by a correction lesson; terminal.",
        }
        return {
            "success": True,
            "failure_categories": [dict(row) for row in FAILURE_CATEGORIES],
            "parameter_keys": [
                {"key": key, "unit": UNIT_BY_KEY[key], "description": PARAMETER_KEY_NOTES[key]}
                for key in PARAMETER_KEYS
            ],
            "evidence_kinds": list(EVIDENCE_KINDS),
            "retention_states": [
                {"state": state, "citable": state == "RETAINED", "description": retention_notes[state]}
                for state in RETENTION_STATES
            ],
        }

    @tool
    def list_trials(
        self,
        trial_code: Optional[str] = None,
        formulation_code: Optional[Literal["FORM-AMBER-A", "FORM-AMBER-B"]] = None,
        outcome: Optional[Literal["PASSED", "FAILED"]] = None,
        from_date: Optional[str] = None,
        until_date: Optional[str] = None,
    ) -> dict:
        """List registered Amberline trials with their outcome and attached lesson codes.

        Read-only: discover which trials exist before recording a lesson, and confirm that a passed trial
        carries no lessons. The date window compares trial_date inclusively. Nothing is written.

        Args:
            trial_code: Optional exact trial code to narrow the list.
            formulation_code: Optional FORM-AMBER-A / FORM-AMBER-B filter.
            outcome: Optional PASSED or FAILED filter.
            from_date: Optional inclusive earliest trial_date, YYYY-MM-DD.
            until_date: Optional inclusive latest trial_date, YYYY-MM-DD.

        Returns:
            {"success": true, "total", "trials": [...]} ordered by trial_date descending then trial_code; each trial lists formulation_code, trial_date, test_method, panel_ref, operator_initials, outcome and lesson_codes.
        """
        try:
            window_from = None if from_date is None else _parse_civil_date(from_date, "from_date")
            window_until = None if until_date is None else _parse_civil_date(until_date, "until_date")
            if window_from is not None and window_until is not None and window_from > window_until:
                raise ValueError(
                    f"from_date {window_from.isoformat()} is later than until_date {window_until.isoformat()}; the "
                    "window is inclusive and must not be inverted"
                )
            if trial_code is not None:
                _require_text(trial_code, "trial_code")
            if formulation_code is not None and formulation_code not in FORMULATION_CODES:
                raise ValueError(f"formulation_code {formulation_code!r} is not one of {FORMULATION_CODES}")
            if outcome is not None and outcome not in ("PASSED", "FAILED"):
                raise ValueError(f"outcome {outcome!r} is not PASSED or FAILED")
            rows: List[FailureTrial] = []
            for code in sorted(self.config.trials):
                trial = self.config.trials[code]
                if trial_code is not None and trial.trial_code != trial_code:
                    continue
                if formulation_code is not None and trial.formulation_code != formulation_code:
                    continue
                if outcome is not None and trial.outcome != outcome:
                    continue
                run = date.fromisoformat(trial.trial_date)
                if window_from is not None and run < window_from:
                    continue
                if window_until is not None and run > window_until:
                    continue
                rows.append(trial)
            rows.sort(key=lambda trial: (-date.fromisoformat(trial.trial_date).toordinal(), trial.trial_code))
            return {
                "success": True,
                "total": len(rows),
                "trials": [self._trial_public(trial) for trial in rows],
            }
        except ValueError as exc:
            return self._failed("INVALID_TRIAL_QUERY", str(exc))

    @tool
    def register_trial(
        self,
        trial_code: str,
        formulation_code: Literal["FORM-AMBER-A", "FORM-AMBER-B"],
        trial_date: str,
        test_method: str,
        panel_ref: str,
        operator_initials: str,
        outcome: Literal["PASSED", "FAILED"],
    ) -> dict:
        """Register one Amberline trial; only a FAILED trial can later carry a lesson.

        Writes one trial record for project PRJ-AMBER. The trial code stays immutable once a lesson is
        attached, so a mistaken code is corrected with correct_trial before the first lesson exists.

        Args:
            trial_code: Notebook trial identifier TRL-YYMM-X, e.g. TRL-2607-E; must not already exist.
            formulation_code: Formulation line run, FORM-AMBER-A or FORM-AMBER-B.
            trial_date: Civil run date YYYY-MM-DD, America/Indiana/Indianapolis, not after the current local date.
            test_method: Standard method and rating scheme used, e.g. "ISO 4628-4 cracking designation".
            panel_ref: Substrate/panel identifier, e.g. PNL-2607-E-01.
            operator_initials: Bench operator initials, e.g. RQ.
            outcome: PASSED or FAILED.

        Returns:
            {"success": true, "trial": {...}} with trial_code, formulation_code, trial_date, outcome and an empty lesson_codes list ready for record_lesson.
        """
        try:
            _require_text(trial_code, "trial_code")
            if TRIAL_CODE_PATTERN.match(trial_code) is None:
                raise ValueError(
                    f"trial_code {trial_code!r} must have the notebook shape TRL-YYMM-X, for example TRL-2607-E"
                )
            if formulation_code not in FORMULATION_CODES:
                raise ValueError(f"formulation_code {formulation_code!r} is not one of {FORMULATION_CODES}")
            run_date = _parse_civil_date(trial_date, "trial_date")
            if run_date > self._today():
                raise ValueError(
                    f"trial_date {run_date.isoformat()} is after the current local date {self._today_text()}; "
                    "trials cannot be future-dated"
                )
            _require_text(test_method, "test_method")
            _require_text(panel_ref, "panel_ref")
            _require_text(operator_initials, "operator_initials")
            if outcome not in ("PASSED", "FAILED"):
                raise ValueError(f"outcome {outcome!r} is not PASSED or FAILED")
            if trial_code in self.config.trials:
                raise ValueError(
                    f"trial {trial_code!r} already exists with outcome "
                    f"{self.config.trials[trial_code].outcome}; use correct_trial to amend a trial that has no lesson "
                    "or register a different trial_code"
                )
            working = self._working()
            working.trials[trial_code] = FailureTrial(
                trial_code=trial_code,
                formulation_code=formulation_code,
                trial_date=trial_date,
                test_method=test_method,
                panel_ref=panel_ref,
                operator_initials=operator_initials,
                outcome=outcome,
                recorded_at=self._now(),
            )
            NotebookLessonsState(**working.model_dump())
        except ValueError as exc:
            return self._failed("INVALID_TRIAL", str(exc))
        self.config = working
        return {"success": True, "trial": self._trial_public(self.config.trials[trial_code])}

    @tool
    def correct_trial(
        self,
        trial_code: str,
        new_trial_code: Optional[str] = None,
        formulation_code: Optional[Literal["FORM-AMBER-A", "FORM-AMBER-B"]] = None,
        trial_date: Optional[str] = None,
        test_method: Optional[str] = None,
        panel_ref: Optional[str] = None,
        operator_initials: Optional[str] = None,
        outcome: Optional[Literal["PASSED", "FAILED"]] = None,
    ) -> dict:
        """Correct an unlessonned trial record, optionally replacing its trial_code.

        Available only while no lesson of any retention state cites the trial; afterwards the trial is
        immutable source evidence and the recovery path is supersede_lesson against a newly registered trial
        code. Supplied fields replace stored values, omitted fields are kept, and a replaced trial_code is
        freed for reuse. Nothing is written unless every rule passes.

        Args:
            trial_code: Existing trial code to correct.
            new_trial_code: Optional replacement TRL-YYMM-X code; the old code is freed for reuse.
            formulation_code: Optional corrected formulation line.
            trial_date: Optional corrected civil run date YYYY-MM-DD, not after the current local date.
            test_method: Optional corrected method description.
            panel_ref: Optional corrected panel identifier.
            operator_initials: Optional corrected operator initials.
            outcome: Optional corrected PASSED or FAILED.

        Returns:
            {"success": true, "previous_trial_code", "trial": {...}} with the corrected record and its lesson_codes, which stay empty because only unlessonned trials can be corrected.
        """
        working = None
        final_code = trial_code
        try:
            _require_text(trial_code, "trial_code")
            original = self.config.trials.get(trial_code)
            if original is None:
                raise ValueError(
                    f"trial_code {trial_code!r} is unknown; registered codes are {sorted(self.config.trials)}"
                )
            attached = sorted(
                code for code, lesson in self.config.lessons.items() if lesson.trial_code == trial_code
            )
            if attached:
                raise ValueError(
                    f"trial {trial_code!r} already carries lesson(s) {attached}, so it is immutable source evidence; "
                    "register the corrected trial under a new trial_code and correct the lesson with supersede_lesson"
                )
            final_code = trial_code if new_trial_code is None else _require_text(new_trial_code, "new_trial_code")
            if TRIAL_CODE_PATTERN.match(final_code) is None:
                raise ValueError(
                    f"trial_code {final_code!r} must have the notebook shape TRL-YYMM-X, for example TRL-2607-E"
                )
            final_formulation = original.formulation_code if formulation_code is None else formulation_code
            if final_formulation not in FORMULATION_CODES:
                raise ValueError(f"formulation_code {final_formulation!r} is not one of {FORMULATION_CODES}")
            final_date = original.trial_date if trial_date is None else trial_date
            run_date = _parse_civil_date(final_date, "trial_date")
            if run_date > self._today():
                raise ValueError(
                    f"trial_date {run_date.isoformat()} is after the current local date {self._today_text()}; "
                    "trials cannot be future-dated"
                )
            final_method = original.test_method if test_method is None else _require_text(test_method, "test_method")
            final_panel = original.panel_ref if panel_ref is None else _require_text(panel_ref, "panel_ref")
            final_initials = (
                original.operator_initials
                if operator_initials is None
                else _require_text(operator_initials, "operator_initials")
            )
            final_outcome = original.outcome if outcome is None else outcome
            if final_outcome not in ("PASSED", "FAILED"):
                raise ValueError(f"outcome {final_outcome!r} is not PASSED or FAILED")
            unchanged = (
                final_code == trial_code
                and final_formulation == original.formulation_code
                and final_date == original.trial_date
                and final_method == original.test_method
                and final_panel == original.panel_ref
                and final_initials == original.operator_initials
                and final_outcome == original.outcome
            )
            if unchanged:
                raise ValueError(
                    f"correct_trial for {trial_code!r} supplies no change; pass at least one corrected field "
                    "(new_trial_code, formulation_code, trial_date, test_method, panel_ref, operator_initials, outcome)"
                )
            working = self._working()
            del working.trials[trial_code]
            if final_code in working.trials:
                raise ValueError(
                    f"trial_code {final_code!r} is already used by another trial; choose a free TRL-YYMM-X code"
                )
            working.trials[final_code] = FailureTrial(
                trial_code=final_code,
                project_code=original.project_code,
                formulation_code=final_formulation,
                trial_date=final_date,
                test_method=final_method,
                panel_ref=final_panel,
                operator_initials=final_initials,
                outcome=final_outcome,
                recorded_at=original.recorded_at,
            )
            NotebookLessonsState(**working.model_dump())
        except ValueError as exc:
            return self._failed("INVALID_TRIAL_CORRECTION", str(exc))
        self.config = working
        return {
            "success": True,
            "previous_trial_code": trial_code,
            "trial": self._trial_public(self.config.trials[final_code]),
        }

    @tool
    def record_lesson(
        self,
        trial_code: str,
        failure_category: Literal["ORANGE_PEEL", "CRACKING", "BLUSH", "SETTLING", "HAZE"],
        failed_on_date: str,
        observation: str,
        parameter_effective_date: str,
        capture_source: str,
        parameter_values: List[Dict[str, Union[str, int, float]]],
        root_cause_note: Optional[str] = None,
        corrective_note: Optional[str] = None,
        evidence_refs: Optional[List[Dict[str, str]]] = None,
        snapshot_formulation_code: Optional[str] = None,
    ) -> dict:
        """Record one immutable RETAINED lesson against an existing FAILED trial.

        Writes a new lesson with the next LSN sequence, its dated evidence references and the five-key
        parameter snapshot captured at the bench (bench evidence only, never a live register read). One live
        lesson per trial and category is allowed. Every rule is checked before anything is stored, so a
        refused call leaves the library byte-identical.

        Args:
            trial_code: Registered FAILED trial, e.g. TRL-2606-C.
            failure_category: ORANGE_PEEL, CRACKING, BLUSH, SETTLING or HAZE.
            failed_on_date: Civil observation date YYYY-MM-DD, on or after the trial date and not in the future.
            observation: What was seen, where on the panel, and how severe.
            parameter_effective_date: Civil date YYYY-MM-DD of the parameter set carried at the bench; not after failed_on_date.
            capture_source: How the capture was obtained, e.g. "printed run card".
            parameter_values: Array of exactly five {key, value, unit} objects using pigment_load_pct, dispersant_dosage_phr, cure_temp_c, cure_min, gloss_60 with their fixed units.
            root_cause_note: Optional root-cause note.
            corrective_note: Optional corrective note.
            evidence_refs: Optional array of {evidence_ref, kind, dated_on, description}; kind is LAB_REPORT, PANEL_PHOTOS, TEST_LOG or SUPPLIER_COA and dated_on cannot be in the future.
            snapshot_formulation_code: Optional formulation line for the capture; when given it must match the trial's line.

        Returns:
            {"success": true, "lesson": {...}} with the new lesson_code, retention_state RETAINED, citable true, its evidence_refs, parameter_snapshot and empty retention_history.
        """
        code = ""
        working = None
        try:
            _require_text(trial_code, "trial_code")
            trial = self.config.trials.get(trial_code)
            if trial is None:
                raise ValueError(
                    f"trial_code {trial_code!r} is unknown; register_trial it first - registered codes are "
                    f"{sorted(self.config.trials)}"
                )
            trial_dict = trial.model_dump()
            if snapshot_formulation_code is not None:
                _require_text(snapshot_formulation_code, "snapshot_formulation_code")
            snapshot = {
                "formulation_code": (
                    trial_dict["formulation_code"]
                    if snapshot_formulation_code is None
                    else snapshot_formulation_code
                ),
                "parameter_effective_date": parameter_effective_date,
                "capture_source": capture_source,
                "values": parameter_values,
            }
            refs = _normalise_evidence_items(evidence_refs, self._today())
            _validate_lesson_payload(
                trial=trial_dict,
                failure_category=failure_category,
                failed_on_date=failed_on_date,
                observation=observation,
                evidence_refs=refs,
                snapshot=snapshot,
                now_local=self._today(),
            )
            root = _optional_text(root_cause_note, "root_cause_note")
            corrective = _optional_text(corrective_note, "corrective_note")
            working = self._working()
            self._assert_pair_available(working.lessons, trial_code, failure_category)
            code = self._next_lesson_code(working.lessons, trial_code)
            working.lessons[code] = FailureLesson(
                lesson_code=code,
                trial_code=trial_code,
                failure_category=failure_category,
                failed_on_date=failed_on_date,
                observation=observation,
                root_cause_note=root,
                corrective_note=corrective,
                evidence_refs=[EvidenceReference(recorded_at=self._now(), **item) for item in refs],
                parameter_snapshot=CapturedParameterSnapshot(captured_at=self._now(), **snapshot),
                retention_state="RETAINED",
                recorded_at=self._now(),
            )
            NotebookLessonsState(**working.model_dump())
        except ValueError as exc:
            return self._failed("INVALID_LESSON", str(exc))
        self.config = working
        return {"success": True, "lesson": self._lesson_public(self.config.lessons[code])}

    @tool
    def add_evidence(
        self,
        lesson_code: str,
        evidence_ref: str,
        kind: Literal["LAB_REPORT", "PANEL_PHOTOS", "TEST_LOG", "SUPPLIER_COA"],
        dated_on: str,
        description: str,
    ) -> dict:
        """Append one dated evidence reference to a RETAINED lesson.

        Late evidence (an arriving lab report or photo set) is added here; existing references are never
        rewritten, and a wrong lesson is corrected only through supersede_lesson. Refused for RETIRED or
        SUPERSEDED lessons, duplicate reference identifiers and future dates.

        Args:
            lesson_code: Exact lesson to extend, e.g. LSN-2604-B-01; must exist and be RETAINED.
            evidence_ref: New local evidence identifier, unique within this lesson, e.g. EVD-2607-D-LAB-01.
            kind: LAB_REPORT, PANEL_PHOTOS, TEST_LOG or SUPPLIER_COA.
            dated_on: Civil date the evidence itself carries, YYYY-MM-DD, not after the current local date.
            description: What the evidence shows and which panel it covers.

        Returns:
            {"success": true, "lesson": {...}} with the lesson's full evidence_refs list including the new reference, unchanged snapshot and current retention_state.
        """
        working = None
        try:
            _require_text(lesson_code, "lesson_code")
            lesson = self.config.lessons.get(lesson_code)
            if lesson is None:
                raise ValueError(
                    f"lesson_code {lesson_code!r} is unknown; search_lessons by category and window to find the "
                    "registered codes"
                )
            if lesson.retention_state == "SUPERSEDED":
                raise ValueError(
                    f"lesson {lesson_code!r} is SUPERSEDED and its correction chain is terminal; add the evidence "
                    f"to {lesson.superseded_by_lesson_code!r} instead"
                )
            if lesson.retention_state != "RETAINED":
                raise ValueError(
                    f"lesson {lesson_code!r} is RETIRED; reinstate it with change_lesson_retention before adding "
                    "evidence"
                )
            item = _build_evidence_item(evidence_ref, kind, dated_on, description, self._today())
            if any(entry.evidence_ref == item["evidence_ref"] for entry in lesson.evidence_refs):
                raise ValueError(
                    f"lesson {lesson_code!r} already carries evidence_ref {item['evidence_ref']!r}; choose a new "
                    "reference identifier (existing: "
                    f"{sorted(entry.evidence_ref for entry in lesson.evidence_refs)})"
                )
            working = self._working()
            working.lessons[lesson_code].evidence_refs.append(
                EvidenceReference(recorded_at=self._now(), **item)
            )
            NotebookLessonsState(**working.model_dump())
        except ValueError as exc:
            return self._failed("INVALID_EVIDENCE", str(exc))
        self.config = working
        return {"success": True, "lesson": self._lesson_public(self.config.lessons[lesson_code])}

    @tool
    def change_lesson_retention(
        self,
        lesson_code: str,
        target_state: Literal["RETAINED", "RETIRED"],
        effective_date: str,
        reason: str,
    ) -> dict:
        """Retire or reinstate one lesson with a dated state change; content never changes.

        Writes one dated LessonStateChange and moves the lesson's current retention truth. A RETIRED lesson
        stays fully readable through its exact lesson_code but drops out of default search and is not citable;
        reinstating it restores citability with the same evidence and snapshot. Nothing expires with age.
        A SUPERSEDED lesson is terminal and cannot be moved.

        Args:
            lesson_code: Exact lesson code, e.g. LSN-2606-C-01.
            target_state: RETAINED to reinstate or RETIRED to withdraw citability; must differ from the current state.
            effective_date: Civil date YYYY-MM-DD, not before the lesson's recorded local date or its latest state change, and not after the current local date.
            reason: Why the state is changing; required and recorded in the history.

        Returns:
            {"success": true, "lesson": {...}, "state_change": {...}} with the new retention_state, citable flag and the full dated retention_history including the new row.
        """
        working = None
        try:
            _require_text(lesson_code, "lesson_code")
            lesson = self.config.lessons.get(lesson_code)
            if lesson is None:
                raise ValueError(
                    f"lesson_code {lesson_code!r} is unknown; search_lessons with include_retired to find the "
                    "registered codes"
                )
            if target_state not in ("RETAINED", "RETIRED"):
                raise ValueError(
                    f"target_state {target_state!r} is not supported; use RETAINED or RETIRED (SUPERSEDED comes from "
                    "supersede_lesson)"
                )
            if lesson.retention_state == "SUPERSEDED":
                raise ValueError(
                    f"lesson {lesson_code!r} is SUPERSEDED by {lesson.superseded_by_lesson_code!r}; a correction "
                    "chain is terminal, so the current lesson to retire or reinstate is the replacement code"
                )
            if lesson.retention_state == target_state:
                raise ValueError(
                    f"lesson {lesson_code!r} is already {target_state}; no state change would be recorded"
                )
            note = _require_text(reason, "reason")
            effective = _parse_civil_date(effective_date, "effective_date")
            if effective > self._today():
                raise ValueError(
                    f"effective_date {effective.isoformat()} is after the current local date {self._today_text()}; "
                    "state changes cannot be future-dated"
                )
            floor = _effective_floor(lesson, self.config.lesson_state_changes)
            if effective < floor:
                raise ValueError(
                    f"effective_date {effective.isoformat()} precedes {floor.isoformat()}, the lesson's recorded "
                    "local date or latest state change; state changes advance monotonically"
                )
            working = self._working()
            moving = working.lessons[lesson_code]
            previous_state = moving.retention_state
            moving.retention_state = target_state
            row = LessonStateChange(
                lesson_code=lesson_code,
                from_state=previous_state,
                to_state=target_state,
                effective_date=effective_date,
                recorded_at=self._now(),
                reason=note,
                replacement_lesson_code=None,
            )
            working.lesson_state_changes.append(row)
            NotebookLessonsState(**working.model_dump())
        except ValueError as exc:
            return self._failed("INVALID_RETENTION_CHANGE", str(exc))
        self.config = working
        return {
            "success": True,
            "lesson": self._lesson_public(self.config.lessons[lesson_code]),
            "state_change": self._state_change_public(row),
        }

    @tool
    def supersede_lesson(
        self,
        lesson_code: str,
        reason: str,
        trial_code: str,
        failure_category: Literal["ORANGE_PEEL", "CRACKING", "BLUSH", "SETTLING", "HAZE"],
        failed_on_date: str,
        observation: str,
        parameter_effective_date: str,
        capture_source: str,
        parameter_values: List[Dict[str, Union[str, int, float]]],
        root_cause_note: Optional[str] = None,
        corrective_note: Optional[str] = None,
        evidence_refs: Optional[List[Dict[str, str]]] = None,
        snapshot_formulation_code: Optional[str] = None,
    ) -> dict:
        """Replace a mistaken lesson with a corrected RETAINED lesson, keeping the old one readable.

        Use this for a wrong trial code, category, failure date, evidence set or captured snapshot. The old
        lesson becomes SUPERSEDED with a dated state row and a superseded_by_lesson_code link, keeps its text,
        evidence and snapshot, and is terminal; the corrected lesson is the next LSN sequence, starts RETAINED
        and cites the old code in supersedes_lesson_code. The corrected content must differ in at least one
        field. Nothing is written unless every rule passes.

        Args:
            lesson_code: Lesson being corrected, e.g. LSN-2604-B-01; must exist and not already be superseded.
            reason: Why the correction is needed; required and recorded in the dated state history.
            trial_code: Trial the corrected lesson cites; must be registered, FAILED, and at or before failed_on_date.
            failure_category: ORANGE_PEEL, CRACKING, BLUSH, SETTLING or HAZE.
            failed_on_date: Corrected civil observation date YYYY-MM-DD, not in the future.
            observation: Corrected observation text.
            parameter_effective_date: Civil date YYYY-MM-DD of the captured parameter set; not after failed_on_date.
            capture_source: How the corrected capture was obtained.
            parameter_values: Exactly five {key, value, unit} objects with the shared keys and fixed units.
            root_cause_note: Optional corrected root-cause note.
            corrective_note: Optional corrected corrective note.
            evidence_refs: Optional corrected array of {evidence_ref, kind, dated_on, description}.
            snapshot_formulation_code: Optional formulation line for the capture; must match the corrected trial's line.

        Returns:
            {"success": true, "superseded_lesson": {...}, "lesson": {...}, "state_change": {...}} with the old code now SUPERSEDED and the new citable lesson_code for the journal to cite.
        """
        new_code = ""
        working = None
        try:
            _require_text(lesson_code, "lesson_code")
            original = self.config.lessons.get(lesson_code)
            if original is None:
                raise ValueError(
                    f"lesson_code {lesson_code!r} is unknown; search_lessons with include_retired to find the "
                    "registered codes"
                )
            if original.retention_state == "SUPERSEDED" or original.superseded_by_lesson_code is not None:
                raise ValueError(
                    f"lesson {lesson_code!r} is already SUPERSEDED by {original.superseded_by_lesson_code!r}; a "
                    "correction chain is terminal, so correct the live replacement lesson instead"
                )
            note = _require_text(reason, "reason")
            _require_text(trial_code, "trial_code")
            trial = self.config.trials.get(trial_code)
            if trial is None:
                raise ValueError(
                    f"trial_code {trial_code!r} is unknown; register_trial it first - registered codes are "
                    f"{sorted(self.config.trials)}"
                )
            trial_dict = trial.model_dump()
            if snapshot_formulation_code is not None:
                _require_text(snapshot_formulation_code, "snapshot_formulation_code")
            snapshot = {
                "formulation_code": (
                    trial_dict["formulation_code"]
                    if snapshot_formulation_code is None
                    else snapshot_formulation_code
                ),
                "parameter_effective_date": parameter_effective_date,
                "capture_source": capture_source,
                "values": parameter_values,
            }
            refs = _normalise_evidence_items(evidence_refs, self._today())
            _validate_lesson_payload(
                trial=trial_dict,
                failure_category=failure_category,
                failed_on_date=failed_on_date,
                observation=observation,
                evidence_refs=refs,
                snapshot=snapshot,
                now_local=self._today(),
            )
            root = _optional_text(root_cause_note, "root_cause_note")
            corrective = _optional_text(corrective_note, "corrective_note")
            corrected = _canonical_content(
                trial_code=trial_code,
                failure_category=failure_category,
                failed_on_date=failed_on_date,
                observation=observation,
                root_cause_note=root,
                corrective_note=corrective,
                evidence_refs=refs,
                snapshot=snapshot,
            )
            if corrected == _canonical_from_lesson(original):
                raise ValueError(
                    f"corrected content for lesson {lesson_code!r} matches the stored record field for field; "
                    "supersede_lesson needs at least one corrected field (trial_code, failure_category, "
                    "failed_on_date, observation, notes, evidence_refs or parameter_snapshot)"
                )
            working = self._working()
            self._assert_pair_available(working.lessons, trial_code, failure_category, ignore=lesson_code)
            new_code = self._next_lesson_code(working.lessons, trial_code)
            working.lessons[new_code] = FailureLesson(
                lesson_code=new_code,
                trial_code=trial_code,
                failure_category=failure_category,
                failed_on_date=failed_on_date,
                observation=observation,
                root_cause_note=root,
                corrective_note=corrective,
                evidence_refs=[EvidenceReference(recorded_at=self._now(), **item) for item in refs],
                parameter_snapshot=CapturedParameterSnapshot(captured_at=self._now(), **snapshot),
                retention_state="RETAINED",
                recorded_at=self._now(),
                supersedes_lesson_code=lesson_code,
            )
            old = working.lessons[lesson_code]
            previous_state = old.retention_state
            old.retention_state = "SUPERSEDED"
            old.superseded_by_lesson_code = new_code
            row = LessonStateChange(
                lesson_code=lesson_code,
                from_state=previous_state,
                to_state="SUPERSEDED",
                effective_date=self._today_text(),
                recorded_at=self._now(),
                reason=note,
                replacement_lesson_code=new_code,
            )
            working.lesson_state_changes.append(row)
            NotebookLessonsState(**working.model_dump())
        except ValueError as exc:
            return self._failed("INVALID_SUPERSESSION", str(exc))
        self.config = working
        return {
            "success": True,
            "superseded_lesson": self._lesson_public(self.config.lessons[lesson_code]),
            "lesson": self._lesson_public(self.config.lessons[new_code]),
            "state_change": self._state_change_public(row),
        }


DATABASE_SCHEMA = [
    ParameterValue,
    CapturedParameterSnapshot,
    EvidenceReference,
    FailureTrial,
    FailureLesson,
    LessonStateChange,
    NotebookLessonsState,
]

TOOL_CLASS = NotebookLessons

