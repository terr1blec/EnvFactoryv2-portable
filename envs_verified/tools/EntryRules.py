"""EntryRules - the VisaOffice rules analyst's versioned registry of Portugal short-stay Schengen entry rules."""

import functools
import hashlib
import json
import math
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool

ANALYST = "rules.analyst"
TIME_ZONE = "Europe/London"
OFFICE_HOURS = "09:00-17:30 local"
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
DEFAULT_LINE_PAGE_SIZE = 50
MAX_LINE_PAGE_SIZE = 100

TRAVEL_PURPOSES = [
    "tourism",
    "family_visit",
    "business",
    "study_short",
    "medical_treatment",
    "official_delegation",
    "airport_transit",
]
PASSPORT_TYPES = ["ordinary", "diplomatic", "service", "emergency"]
REQUIREMENT_CATEGORIES = [
    "travel_document",
    "application_form_photo",
    "biometrics",
    "insurance",
    "accommodation",
    "means_of_subsistence",
    "purpose_evidence",
    "applicant_circumstances",
    "return_intent",
    "minor_consent",
]
RULE_SET_STATUSES = ["active", "retired"]
RULE_VERSION_STATUSES = ["published", "superseded", "withdrawn"]
RESOLUTION_REFUSAL_CODES = [
    "no_rule_set_for_scope",
    "rule_set_retired",
    "ambiguous_rule_set",
    "no_effective_version",
    "travel_window_not_covered",
]
CHANGE_REASON_CODES = [
    "new_rule_set",
    "consulate_checklist_update",
    "threshold_change",
    "evidence_list_change",
    "window_extension",
    "fee_change",
    "citation_correction",
    "scheduled_rule_change",
]
WITHDRAWAL_REASON_CODES = [
    "wrong_threshold",
    "wrong_window",
    "wrong_effective_dates",
    "wrong_citation",
    "published_in_error",
    "superseded_by_corrective_version",
]
RETIREMENT_REASON_CODES = [
    "scope_registered_in_error",
    "nationality_no_longer_visa_required",
    "consulate_no_longer_accepts_applications",
    "superseded_by_rule_change",
]
EVENT_TYPES = [
    "rule_set_created",
    "rule_set_corrected",
    "rule_set_retired",
    "draft_staged",
    "draft_updated",
    "draft_discarded",
    "version_published",
    "version_superseded",
    "version_withdrawn",
]
FEE_AGE_BANDS = ["age_18_plus", "age_6_12", "age_under_6"]
OBLIGATIONS = ["mandatory", "conditional"]
APPLIES_TO = ["all", "age_under_18", "age_18_plus", "conditional"]

REQUIREMENT_CODE_CATALOGUE = [
    {
        "code": "TRAVEL_DOCUMENT",
        "category": "travel_document",
        "baseline_thresholds": [
            {"key": "min_validity_months_after_departure", "value": 3, "unit": "months"},
            {"key": "max_document_age_years", "value": 10, "unit": "years"},
        ],
    },
    {"code": "APPLICATION_FORM_PHOTO", "category": "application_form_photo", "baseline_thresholds": []},
    {"code": "BIOMETRICS", "category": "biometrics", "baseline_thresholds": []},
    {
        "code": "TRAVEL_MEDICAL_INSURANCE",
        "category": "insurance",
        "baseline_thresholds": [{"key": "min_insurance_cover_eur", "value": 30000, "unit": "EUR"}],
    },
    {"code": "ACCOMMODATION_PROOF", "category": "accommodation", "baseline_thresholds": []},
    {
        "code": "MEANS_OF_SUBSISTENCE",
        "category": "means_of_subsistence",
        "baseline_thresholds": [
            {"key": "min_means_eur_per_day", "value": 75, "unit": "EUR"},
            {"key": "min_means_eur_total", "value": 300, "unit": "EUR"},
        ],
    },
    {"code": "TRAVEL_ITINERARY_RETURN", "category": "return_intent", "baseline_thresholds": []},
    {"code": "PURPOSE_EVIDENCE", "category": "purpose_evidence", "baseline_thresholds": []},
    {"code": "EMPLOYMENT_OR_STUDY_STATUS", "category": "applicant_circumstances", "baseline_thresholds": []},
    {"code": "MINOR_PARENTAL_CONSENT", "category": "minor_consent", "baseline_thresholds": []},
]
REQUIREMENT_CODE_CATEGORY = {entry["code"]: entry["category"] for entry in REQUIREMENT_CODE_CATALOGUE}

PURPOSE_ABBREV = {
    "tourism": "TOU",
    "family_visit": "FAM",
    "business": "BUS",
    "study_short": "STU",
    "medical_treatment": "MED",
    "official_delegation": "OFF",
    "airport_transit": "TRA",
}
PASSPORT_ABBREV = {"ordinary": "ORD", "diplomatic": "DIP", "service": "SER", "emergency": "EME"}

DESTINATIONS = [
    {
        "destination_country": "PT",
        "destination_authority": "Portuguese Ministry of Foreign Affairs / Consulate General in London",
    }
]
COVERED_NATIONALITIES = ["IND", "NGA", "CHN"]
FEE_BAND_BASELINE = [
    {"age_band": "age_18_plus", "amount_eur": 90},
    {"age_band": "age_6_12", "amount_eur": 45},
    {"age_band": "age_under_6", "amount_eur": 0},
]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ALPHA2_RE = re.compile(r"^[A-Z]{2}$")
_ALPHA3_RE = re.compile(r"^[A-Z]{3}$")


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise _Refusal(code, message, field)


def _as_str(value: object, field: str, allow_blank: bool = True) -> str:
    if not isinstance(value, str):
        _refuse("invalid_input", f"{field} must be a string", field)
    if not allow_blank and not value.strip():
        _refuse("invalid_input", f"{field} must not be blank", field)
    return value


def _as_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("invalid_input", f"{field} must be an integer", field)
    return value


def _as_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        _refuse("invalid_input", f"{field} must be a boolean", field)
    return value


def _as_number(value: object, field: str) -> Union[int, float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("invalid_input", f"{field} must be a number", field)
    if not math.isfinite(float(value)):
        _refuse("invalid_input", f"{field} must be a finite number", field)
    return value


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        _refuse("invalid_input", f"{field} must be a YYYY-MM-DD calendar date", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        _refuse("invalid_input", f"{field} is not a real calendar date", field)
    if parsed.isoformat() != value:
        _refuse("invalid_input", f"{field} must be a YYYY-MM-DD calendar date", field)
    return parsed


def _date_validator(value: str) -> str:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("must be a YYYY-MM-DD calendar date")
    if parsed.isoformat() != value:
        raise ValueError("must be a YYYY-MM-DD calendar date")
    return value


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        _refuse("invalid_input", f"{field} must be an RFC 3339 instant", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _refuse("invalid_input", f"{field} must be an RFC 3339 instant, e.g. 2026-07-20T14:00:00Z", field)
    if parsed.tzinfo is None:
        _refuse("invalid_input", f"{field} must include a UTC offset, e.g. 2026-07-20T14:00:00Z", field)
    return parsed.astimezone(timezone.utc)


def _last_sunday(year: int, month: int) -> date:
    if month == 12:
        following = date(year + 1, 1, 1)
    else:
        following = date(year, month + 1, 1)
    candidate = following - timedelta(days=1)
    while candidate.weekday() != 6:
        candidate -= timedelta(days=1)
    return candidate


def _london_offset(utc_moment: datetime) -> timedelta:
    year = utc_moment.year
    start = datetime.combine(_last_sunday(year, 3), dtime(1, 0), tzinfo=timezone.utc)
    end = datetime.combine(_last_sunday(year, 10), dtime(1, 0), tzinfo=timezone.utc)
    if start <= utc_moment < end:
        return timedelta(hours=1)
    return timedelta(0)


def _local_moment(instant: str) -> datetime:
    utc_moment = _parse_instant(instant, "instant")
    return (utc_moment + _london_offset(utc_moment)).replace(tzinfo=None)


def _local_date_of(instant: str) -> date:
    return _local_moment(instant).date()


def _local_instant(instant: str) -> str:
    utc_moment = _parse_instant(instant, "instant")
    offset = _london_offset(utc_moment)
    local = (utc_moment + offset).replace(tzinfo=None)
    suffix = "+01:00" if offset == timedelta(hours=1) else "+00:00"
    return local.isoformat() + suffix


_LINE_KEYS = (
    "line_no",
    "requirement_code",
    "label",
    "category",
    "obligation",
    "condition_text",
    "applies_to",
    "accepted_evidence",
    "thresholds",
    "source_reference",
    "notes",
)
_FEE_KEYS = ("age_band", "amount_eur", "exemption_note")
_CITATION_KEYS = ("source_document", "source_reference", "source_published_at", "retrieved_at")


def _canonical_content(src: dict) -> dict:
    lines = []
    for line in src.get("requirement_lines") or []:
        entry = {key: line.get(key) for key in _LINE_KEYS}
        entry["thresholds"] = [
            {"key": item.get("key"), "value": item.get("value"), "unit": item.get("unit")}
            for item in (line.get("thresholds") or [])
        ]
        lines.append(entry)
    return {
        "validity_window_start": src.get("validity_window_start"),
        "validity_window_end": src.get("validity_window_end"),
        "effective_from": src.get("effective_from"),
        "effective_to": src.get("effective_to"),
        "requirement_lines": lines,
        "max_stay_days": src.get("max_stay_days"),
        "reference_period_days": src.get("reference_period_days"),
        "lodging_window_earliest_days_before_departure": src.get(
            "lodging_window_earliest_days_before_departure"
        ),
        "lodging_window_latest_days_before_departure": src.get(
            "lodging_window_latest_days_before_departure"
        ),
        "consular_fee_schedule": [
            {key: band.get(key) for key in _FEE_KEYS} for band in (src.get("consular_fee_schedule") or [])
        ],
        "source_citations": [
            {key: citation.get(key) for key in _CITATION_KEYS}
            for citation in (src.get("source_citations") or [])
        ],
    }


def _content_digest(src: dict) -> str:
    blob = json.dumps(_canonical_content(src), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _version_key(rule_set_code: str, rule_version: int) -> str:
    return f"{rule_set_code}#{rule_version}"


def _page_params(page: object, page_size: object) -> "tuple[int, int]":
    resolved_page = 1 if page is None else _as_int(page, "page")
    resolved_size = DEFAULT_PAGE_SIZE if page_size is None else _as_int(page_size, "page_size")
    if resolved_page < 1:
        _refuse("invalid_input", "page must be 1 or greater", "page")
    if resolved_size < 1 or resolved_size > MAX_PAGE_SIZE:
        _refuse("invalid_input", f"page_size must be between 1 and {MAX_PAGE_SIZE}", "page_size")
    return resolved_page, resolved_size


def _line_page_params(line_page: object, line_page_size: object) -> "tuple[int, int]":
    resolved_page = 1 if line_page is None else _as_int(line_page, "line_page")
    resolved_size = DEFAULT_LINE_PAGE_SIZE if line_page_size is None else _as_int(line_page_size, "line_page_size")
    if resolved_page < 1:
        _refuse("invalid_input", "line_page must be 1 or greater", "line_page")
    if resolved_size < 1 or resolved_size > MAX_LINE_PAGE_SIZE:
        _refuse("invalid_input", f"line_page_size must be between 1 and {MAX_LINE_PAGE_SIZE}", "line_page_size")
    return resolved_page, resolved_size


def _paginate(items: List[dict], page: int, page_size: int) -> "tuple[List[dict], int]":
    total = len(items)
    start = (page - 1) * page_size
    return items[start:start + page_size], total


def _guarded(fn):
    """Turn a domain refusal into the shared error envelope without touching state."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return {"error": {"code": "invalid_input", "message": str(exc), "field": None}}

    return wrapper


class Threshold(BaseModel):
    key: str = Field(description="Threshold key, e.g. min_insurance_cover_eur.")
    value: Union[int, float] = Field(description="Numeric threshold value.")
    unit: str = Field(default="", description="Explicit unit such as EUR, months or years.")


class RequirementLine(BaseModel):
    line_no: int = Field(ge=1, description="1-based order inside the version.")
    requirement_code: Literal[
        "TRAVEL_DOCUMENT",
        "APPLICATION_FORM_PHOTO",
        "BIOMETRICS",
        "TRAVEL_MEDICAL_INSURANCE",
        "ACCOMMODATION_PROOF",
        "MEANS_OF_SUBSISTENCE",
        "TRAVEL_ITINERARY_RETURN",
        "PURPOSE_EVIDENCE",
        "EMPLOYMENT_OR_STUDY_STATUS",
        "MINOR_PARENTAL_CONSENT",
    ] = Field(description="Closed requirement code.")
    label: str = Field(description="Human-readable requirement label.")
    category: Literal[
        "travel_document",
        "application_form_photo",
        "biometrics",
        "insurance",
        "accommodation",
        "means_of_subsistence",
        "purpose_evidence",
        "applicant_circumstances",
        "return_intent",
        "minor_consent",
    ] = Field(description="Closed requirement category.")
    obligation: Literal["mandatory", "conditional"] = Field(description="Mandatory or conditional obligation.")
    condition_text: Optional[str] = Field(default=None, description="Condition wording when conditional.")
    applies_to: Literal["all", "age_under_18", "age_18_plus", "conditional"] = Field(
        description="Which applicants the line applies to."
    )
    accepted_evidence: List[str] = Field(default_factory=list, description="Evidence kinds the consulate accepts.")
    thresholds: List[Threshold] = Field(default_factory=list, description="Typed numeric constraints.")
    source_reference: str = Field(default="", description="Non-empty citation for the line.")
    notes: Optional[str] = Field(default=None, description="Optional curator note.")


class FeeBand(BaseModel):
    age_band: Literal["age_18_plus", "age_6_12", "age_under_6"] = Field(description="Closed age band.")
    amount_eur: Union[int, float] = Field(description="Consulate fee in EUR, never converted.")
    exemption_note: Optional[str] = Field(default=None, description="Exemption wording for the band.")


class SourceCitation(BaseModel):
    source_document: str = Field(description="Document or instrument cited.")
    source_reference: str = Field(description="Article or point cited.")
    source_published_at: Optional[str] = Field(default=None, description="Publication date of the source.")
    retrieved_at: Optional[str] = Field(default=None, description="Instant the analyst retrieved the source.")


class RuleSet(BaseModel):
    rule_set_code: str = Field(description="Stable local code such as PT-IND-TOU-ORD-GB.")
    destination_country: str = Field(pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 destination.")
    destination_authority: str = Field(description="Narrative destination authority name.")
    nationality: str = Field(pattern=r"^[A-Z]{3}$", description="ISO 3166-1 alpha-3 nationality.")
    passport_type: Literal["ordinary", "diplomatic", "service", "emergency"] = Field(description="Closed passport type.")
    travel_purpose: Literal[
        "tourism",
        "family_visit",
        "business",
        "study_short",
        "medical_treatment",
        "official_delegation",
        "airport_transit",
    ] = Field(description="Closed short-stay purpose.")
    residence_country: str = Field(pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 residence country.")
    status: Literal["active", "retired"] = Field(description="Active or retired.")
    current_version: Optional[int] = Field(default=None, description="Highest published version, or null.")
    description: Optional[str] = Field(default=None, description="Analyst description of the scope.")
    notes: Optional[str] = Field(default=None, description="Analyst notes.")
    created_at: str = Field(description="UTC instant the set was created.")
    updated_at: str = Field(description="UTC instant of the last correction or status change.")
    retired_at: Optional[str] = Field(default=None, description="UTC instant the set was retired, or null.")
    retirement_reason_code: Optional[
        Literal[
            "scope_registered_in_error",
            "nationality_no_longer_visa_required",
            "consulate_no_longer_accepts_applications",
            "superseded_by_rule_change",
        ]
    ] = Field(default=None, description="Closed retirement reason code.")
    retirement_note: Optional[str] = Field(default=None, description="Analyst note explaining retirement.")
    replacement_rule_set_code: Optional[str] = Field(default=None, description="Set that took over the scope, or null.")


class RuleVersion(BaseModel):
    rule_set_code: str = Field(description="Owning rule set code.")
    rule_version: int = Field(ge=1, description="Number assigned at publish.")
    status: Literal["published", "superseded", "withdrawn"] = Field(description="Version status.")
    validity_window_start: str = Field(description="Inclusive travel-window start date.")
    validity_window_end: str = Field(description="Inclusive travel-window end date.")
    effective_from: str = Field(description="Inclusive effective-from date.")
    effective_to: Optional[str] = Field(default=None, description="Inclusive effective-to date, or null.")
    requirement_lines: List[RequirementLine] = Field(description="Ordered requirement lines.")
    max_stay_days: int = Field(ge=0, description="Maximum short stay in days.")
    reference_period_days: int = Field(ge=0, description="Reference period in days.")
    lodging_window_earliest_days_before_departure: int = Field(ge=0, description="Earliest lodging point.")
    lodging_window_latest_days_before_departure: int = Field(ge=0, description="Latest lodging point.")
    consular_fee_schedule: List[FeeBand] = Field(description="Consulate EUR fee bands.")
    source_citations: List[SourceCitation] = Field(description="Authority citations for the content.")
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="SHA-256 of the canonical content.")
    published_at: str = Field(description="UTC instant the version was published.")
    published_by: str = Field(description="Analyst identity that published the version.")
    supersedes_version: Optional[int] = Field(default=None, description="Version this one superseded, or null.")
    superseded_by: Optional[int] = Field(default=None, description="Version that superseded this one, or null.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant the version was withdrawn, or null.")
    withdrawal_reason_code: Optional[
        Literal[
            "wrong_threshold",
            "wrong_window",
            "wrong_effective_dates",
            "wrong_citation",
            "published_in_error",
            "superseded_by_corrective_version",
        ]
    ] = Field(default=None, description="Closed withdrawal reason code.")
    withdrawal_note: Optional[str] = Field(default=None, description="Analyst note explaining the withdrawal.")
    replacement_version: Optional[int] = Field(default=None, description="Version named as the replacement, or null.")
    change_reason_code: Literal[
        "new_rule_set",
        "consulate_checklist_update",
        "threshold_change",
        "evidence_list_change",
        "window_extension",
        "fee_change",
        "citation_correction",
        "scheduled_rule_change",
    ] = Field(description="Closed change reason code.")
    change_note: Optional[str] = Field(default=None, description="Analyst note describing the change.")

    @field_validator("validity_window_start", "validity_window_end", "effective_from")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _date_validator(value)

    @field_validator("effective_to")
    @classmethod
    def _check_optional_date(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _date_validator(value)


class ValidationFinding(BaseModel):
    code: str = Field(description="Finding code such as missing_source_reference.")
    field: str = Field(description="Field the finding belongs to.")
    line_no: Optional[int] = Field(default=None, description="Requirement line number when applicable.")
    message: str = Field(description="Human-readable explanation of the finding.")


class RuleVersionDraft(BaseModel):
    draft_reference: str = Field(description="Generated draft reference such as DRF-0007.")
    rule_set_code: str = Field(description="Owning rule set code.")
    base_version: Optional[int] = Field(default=None, description="Version copied forward, or null.")
    validity_window_start: str = Field(description="Inclusive travel-window start date.")
    validity_window_end: str = Field(description="Inclusive travel-window end date.")
    effective_from: str = Field(description="Inclusive effective-from date.")
    effective_to: Optional[str] = Field(default=None, description="Inclusive effective-to date, or null.")
    requirement_lines: List[RequirementLine] = Field(description="Ordered requirement lines as they will publish.")
    max_stay_days: int = Field(ge=0, description="Maximum short stay in days.")
    reference_period_days: int = Field(ge=0, description="Reference period in days.")
    lodging_window_earliest_days_before_departure: int = Field(ge=0, description="Earliest lodging point.")
    lodging_window_latest_days_before_departure: int = Field(ge=0, description="Latest lodging point.")
    consular_fee_schedule: List[FeeBand] = Field(description="Consulate EUR fee bands.")
    source_citations: List[SourceCitation] = Field(description="Authority citations for the content.")
    validation_findings: List[ValidationFinding] = Field(description="Blocking findings recomputed on every write.")
    change_reason_code: Literal[
        "new_rule_set",
        "consulate_checklist_update",
        "threshold_change",
        "evidence_list_change",
        "window_extension",
        "fee_change",
        "citation_correction",
        "scheduled_rule_change",
    ] = Field(description="Closed change reason code.")
    change_note: Optional[str] = Field(default=None, description="Analyst note describing the intended change.")
    created_at: str = Field(description="UTC instant the draft was staged.")
    updated_at: str = Field(description="UTC instant of the last wholesale update.")
    staged_by: str = Field(description="Analyst identity that staged the draft.")

    @field_validator("validity_window_start", "validity_window_end", "effective_from")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _date_validator(value)

    @field_validator("effective_to")
    @classmethod
    def _check_optional_date(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _date_validator(value)


class RuleEvent(BaseModel):
    event_id: str = Field(description="Generated event identifier such as EVT-000123.")
    event_type: Literal[
        "rule_set_created",
        "rule_set_corrected",
        "rule_set_retired",
        "draft_staged",
        "draft_updated",
        "draft_discarded",
        "version_published",
        "version_superseded",
        "version_withdrawn",
    ] = Field(description="Closed event type.")
    rule_set_code: Optional[str] = Field(default=None, description="Set the event belongs to.")
    rule_version: Optional[int] = Field(default=None, description="Version involved, or null.")
    draft_reference: Optional[str] = Field(default=None, description="Draft involved, or null.")
    at: str = Field(description="UTC instant of the event.")
    local_time: str = Field(description="Same instant rendered in Europe/London local time.")
    actor: str = Field(description="Analyst identity that performed the action.")
    reason_code: Optional[str] = Field(default=None, description="Reason code supplied by the caller, or null.")
    note: Optional[str] = Field(default=None, description="Caller-supplied note, or null.")
    changed_fields: List[str] = Field(default_factory=list, description="Fields the action added or replaced.")


# ---------------------------------------------------------------------------
# Opening fixtures: three active rule sets, each with published version 1.
# ---------------------------------------------------------------------------

_OPENING_SPECS = [
    {
        "rule_set_code": "PT-IND-TOU-ORD-GB",
        "nationality": "IND",
        "travel_purpose": "tourism",
        "description": "Portugal short-stay tourism rules for Indian ordinary-passport holders resident in the UK.",
    },
    {
        "rule_set_code": "PT-NGA-FAM-ORD-GB",
        "nationality": "NGA",
        "travel_purpose": "family_visit",
        "description": "Portugal short-stay family-visit rules for Nigerian ordinary-passport holders resident in the UK.",
    },
    {
        "rule_set_code": "PT-CHN-BUS-ORD-GB",
        "nationality": "CHN",
        "travel_purpose": "business",
        "description": "Portugal short-stay business rules for Chinese ordinary-passport holders resident in the UK.",
    },
]

_OPENING_CREATED_AT = "2026-01-05T09:12:00Z"
_OPENING_PUBLISHED_AT = "2026-01-05T09:40:00Z"
_OPENING_RETRIEVED_AT = "2026-01-05T09:00:00Z"


def _baseline_lines() -> List[dict]:
    return [
        {
            "line_no": 1,
            "requirement_code": "TRAVEL_DOCUMENT",
            "label": "Passport valid 3 months beyond departure and issued within previous 10 years",
            "category": "travel_document",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["passport"],
            "thresholds": [
                {"key": "min_validity_months_after_departure", "value": 3, "unit": "months"},
                {"key": "max_document_age_years", "value": 10, "unit": "years"},
            ],
            "source_reference": "Schengen Borders Code Art. 6(1)(a)",
            "notes": None,
        },
        {
            "line_no": 2,
            "requirement_code": "APPLICATION_FORM_PHOTO",
            "label": "Completed and signed Schengen visa application form with photograph",
            "category": "application_form_photo",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["completed application form", "passport photograph"],
            "thresholds": [],
            "source_reference": "Visa Code Annex I",
            "notes": None,
        },
        {
            "line_no": 3,
            "requirement_code": "BIOMETRICS",
            "label": "Biometric data captured at the consulate or visa centre",
            "category": "biometrics",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["biometric appointment record"],
            "thresholds": [],
            "source_reference": "Visa Code Art. 13",
            "notes": None,
        },
        {
            "line_no": 4,
            "requirement_code": "TRAVEL_MEDICAL_INSURANCE",
            "label": "Travel medical insurance covering all Schengen states",
            "category": "insurance",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["insurance certificate"],
            "thresholds": [{"key": "min_insurance_cover_eur", "value": 30000, "unit": "EUR"}],
            "source_reference": "Visa Code Art. 15(2)",
            "notes": "Cover must include repatriation and emergency medical treatment.",
        },
        {
            "line_no": 5,
            "requirement_code": "ACCOMMODATION_PROOF",
            "label": "Proof of accommodation for the whole stay",
            "category": "accommodation",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["hotel booking", "host declaration (termo de responsabilidade)"],
            "thresholds": [],
            "source_reference": "Visa Code Annex II, point A",
            "notes": None,
        },
        {
            "line_no": 6,
            "requirement_code": "MEANS_OF_SUBSISTENCE",
            "label": "Sufficient means of subsistence for the stay",
            "category": "means_of_subsistence",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["bank statements", "employment income evidence"],
            "thresholds": [
                {"key": "min_means_eur_per_day", "value": 75, "unit": "EUR"},
                {"key": "min_means_eur_total", "value": 300, "unit": "EUR"},
            ],
            "source_reference": "Visa Code Art. 14(4); Portuguese national reference amount (curator-provided, unverified)",
            "notes": "Amounts are curator-provided and not a verified authority publication; EUR, never converted.",
        },
        {
            "line_no": 7,
            "requirement_code": "TRAVEL_ITINERARY_RETURN",
            "label": "Round-trip itinerary or return ticket",
            "category": "return_intent",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["return ticket", "travel itinerary"],
            "thresholds": [],
            "source_reference": "Visa Code Annex II, point A",
            "notes": None,
        },
        {
            "line_no": 8,
            "requirement_code": "PURPOSE_EVIDENCE",
            "label": "Evidence of the purpose of the short stay",
            "category": "purpose_evidence",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["tour booking", "invitation letter", "business invitation", "enrolment letter"],
            "thresholds": [],
            "source_reference": "Visa Code Annex II, point A",
            "notes": None,
        },
        {
            "line_no": 9,
            "requirement_code": "EMPLOYMENT_OR_STUDY_STATUS",
            "label": "Employer letter or proof of study status",
            "category": "applicant_circumstances",
            "obligation": "mandatory",
            "condition_text": None,
            "applies_to": "all",
            "accepted_evidence": ["employer letter", "proof of study"],
            "thresholds": [],
            "source_reference": "Visa Code Annex II, point D",
            "notes": None,
        },
        {
            "line_no": 10,
            "requirement_code": "MINOR_PARENTAL_CONSENT",
            "label": "Parental consent and birth certificate for a minor applicant",
            "category": "minor_consent",
            "obligation": "conditional",
            "condition_text": "applicant under 18",
            "applies_to": "age_under_18",
            "accepted_evidence": ["birth certificate", "parental consent form"],
            "thresholds": [],
            "source_reference": "Visa Code Annex II, point F",
            "notes": None,
        },
    ]


def _baseline_fees() -> List[dict]:
    return [
        {"age_band": "age_18_plus", "amount_eur": 90, "exemption_note": None},
        {"age_band": "age_6_12", "amount_eur": 45, "exemption_note": None},
        {
            "age_band": "age_under_6",
            "amount_eur": 0,
            "exemption_note": "No fee under 6 (Visa Code Art. 16(2))",
        },
    ]


def _baseline_citations() -> List[dict]:
    return [
        {
            "source_document": "Regulation (EC) No 810/2009 (Visa Code) as amended by Regulation (EU) 2019/1155",
            "source_reference": "Annex II point A; Art. 13; Art. 14(4); Art. 15(2); Art. 16(1)-(2)",
            "source_published_at": "2020-02-02",
            "retrieved_at": _OPENING_RETRIEVED_AT,
        },
        {
            "source_document": "Regulation (EU) 2016/399 (Schengen Borders Code)",
            "source_reference": "Art. 6(1)(a)",
            "source_published_at": "2016-03-23",
            "retrieved_at": _OPENING_RETRIEVED_AT,
        },
    ]


def _baseline_content() -> dict:
    return {
        "validity_window_start": "2026-01-01",
        "validity_window_end": "2026-12-31",
        "effective_from": "2026-01-01",
        "effective_to": None,
        "requirement_lines": _baseline_lines(),
        "max_stay_days": 90,
        "reference_period_days": 180,
        "lodging_window_earliest_days_before_departure": 180,
        "lodging_window_latest_days_before_departure": 15,
        "consular_fee_schedule": _baseline_fees(),
        "source_citations": _baseline_citations(),
    }


def _opening_rule_sets() -> Dict[str, RuleSet]:
    authority = DESTINATIONS[0]["destination_authority"]
    rows: Dict[str, RuleSet] = {}
    for spec in _OPENING_SPECS:
        rows[spec["rule_set_code"]] = RuleSet(
            rule_set_code=spec["rule_set_code"],
            destination_country="PT",
            destination_authority=authority,
            nationality=spec["nationality"],
            passport_type="ordinary",
            travel_purpose=spec["travel_purpose"],
            residence_country="GB",
            status="active",
            current_version=1,
            description=spec["description"],
            notes=None,
            created_at=_OPENING_CREATED_AT,
            updated_at=_OPENING_PUBLISHED_AT,
        )
    return rows


def _opening_rule_versions() -> Dict[str, RuleVersion]:
    rows: Dict[str, RuleVersion] = {}
    for spec in _OPENING_SPECS:
        content = _baseline_content()
        rows[_version_key(spec["rule_set_code"], 1)] = RuleVersion(
            rule_set_code=spec["rule_set_code"],
            rule_version=1,
            status="published",
            content_sha256=_content_digest(content),
            published_at=_OPENING_PUBLISHED_AT,
            published_by=ANALYST,
            supersedes_version=None,
            superseded_by=None,
            change_reason_code="new_rule_set",
            change_note=spec["description"],
            **content,
        )
    return rows


def _opening_rule_events() -> Dict[str, RuleEvent]:
    rows: Dict[str, RuleEvent] = {}
    seq = 0
    for spec in _OPENING_SPECS:
        seq += 1
        event_id = f"EVT-{seq:06d}"
        rows[event_id] = RuleEvent(
            event_id=event_id,
            event_type="rule_set_created",
            rule_set_code=spec["rule_set_code"],
            at=_OPENING_CREATED_AT,
            local_time=_local_instant(_OPENING_CREATED_AT),
            actor=ANALYST,
            reason_code=None,
            note="Rule set registered.",
            changed_fields=["rule_set_code", "scope"],
        )
        seq += 1
        event_id = f"EVT-{seq:06d}"
        rows[event_id] = RuleEvent(
            event_id=event_id,
            event_type="version_published",
            rule_set_code=spec["rule_set_code"],
            rule_version=1,
            draft_reference=None,
            at=_OPENING_PUBLISHED_AT,
            local_time=_local_instant(_OPENING_PUBLISHED_AT),
            actor=ANALYST,
            reason_code="new_rule_set",
            note="Initial publication.",
            changed_fields=["requirement_lines", "effective_from", "consular_fee_schedule"],
        )
    return rows


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current UTC instant owned by the runtime.")
    rule_sets: Dict[str, RuleSet] = Field(default_factory=_opening_rule_sets, description="Rule sets keyed by rule_set_code.")
    rule_versions: Dict[str, RuleVersion] = Field(
        default_factory=_opening_rule_versions, description="Immutable versions keyed by '<rule_set_code>#<rule_version>'."
    )
    rule_version_drafts: Dict[str, RuleVersionDraft] = Field(
        default_factory=dict, description="Open drafts keyed by draft_reference."
    )
    draft_dispositions: Dict[str, str] = Field(
        default_factory=dict, description="Consumed draft references mapped to published or discarded."
    )
    rule_events: Dict[str, RuleEvent] = Field(default_factory=_opening_rule_events, description="Append-only audit keyed by event_id.")
    draft_seq: int = Field(default=0, ge=0, description="Counter for draft references.")
    event_seq: int = Field(default=6, ge=0, description="Counter for audit event identifiers.")


AUTHORING_POLICY = {
    "seed": ["/rule_sets", "/rule_versions", "/rule_version_drafts", "/rule_events"],
    "advance": [],
    "protected": ["/current_time", "/draft_seq", "/event_seq", "/draft_dispositions"],
    "collections": {
        "/rule_sets": {"key": "rule_set_code"},
        "/rule_version_drafts": {"key": "draft_reference", "counter": "/draft_seq"},
        "/rule_events": {"key": "event_id", "counter": "/event_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed and Advance edits of the registry state."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be seed or advance")
    sets = after.get("rule_sets") or {}
    versions = after.get("rule_versions") or {}
    drafts = after.get("rule_version_drafts") or {}
    events = after.get("rule_events") or {}
    before_sets = before.get("rule_sets") or {}
    before_versions = before.get("rule_versions") or {}
    before_events = before.get("rule_events") or {}

    for code, row in sets.items():
        prior = before_sets.get(code)
        if prior:
            for field in (
                "destination_country",
                "nationality",
                "passport_type",
                "travel_purpose",
                "residence_country",
            ):
                if prior.get(field) != row.get(field):
                    raise ValueError(
                        f"rule set {code} field {field} is scope identity and cannot change from "
                        f"{prior.get(field)!r} to {row.get(field)!r}; retire the set and create a new one"
                    )
        if row.get("status") == "retired" and not row.get("retired_at"):
            raise ValueError(f"rule set {code} field retired_at must be set when status is retired")

    for key, row in versions.items():
        code = row.get("rule_set_code")
        if code not in sets:
            raise ValueError(f"rule version {key} field rule_set_code references unknown set {code!r}")
        digest = _content_digest(row)
        if digest != row.get("content_sha256"):
            raise ValueError(
                f"rule version {key} field content_sha256 is {row.get('content_sha256')!r} but the stored content "
                f"hashes to {digest!r}; publish a new version instead of rewriting published content"
            )
        prior = before_versions.get(key)
        if prior:
            for field in (
                "rule_set_code",
                "rule_version",
                "content_sha256",
                "published_at",
                "status",
                "validity_window_start",
                "validity_window_end",
                "effective_from",
                "effective_to",
            ):
                if prior.get(field) != row.get(field):
                    raise ValueError(
                        f"rule version {key} field {field} is committed history and cannot change from "
                        f"{prior.get(field)!r} to {row.get(field)!r}"
                    )

    for key, row in drafts.items():
        code = row.get("rule_set_code")
        if code not in sets:
            raise ValueError(f"draft {key} field rule_set_code references unknown set {code!r}")
        if sets[code].get("status") != "active":
            raise ValueError(f"draft {key} field rule_set_code references retired set {code!r}; drafts need an active set")

    for key, row in events.items():
        code = row.get("rule_set_code")
        if code is not None and code not in sets:
            raise ValueError(f"event {key} field rule_set_code references unknown set {code!r}")
        prior = before_events.get(key)
        if prior and prior != row:
            raise ValueError(f"event {key} is append-only and its field values cannot change")

    for code, row in sets.items():
        current = row.get("current_version")
        if current is not None and _version_key(code, current) not in versions:
            raise ValueError(
                f"rule set {code} field current_version {current} has no matching version row; "
                f"use null or an existing version of {code}"
            )


class EntryRules:
    """The VisaOffice destination entry-rule registry."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        moment = _parse_instant(self.config.current_time, "current_time")
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _alloc(self, counter_field: str, collection: Dict[str, object], prefix: str, width: int) -> str:
        seq = int(getattr(self.config, counter_field))
        while True:
            seq += 1
            candidate = f"{prefix}{seq:0{width}d}"
            if candidate not in collection:
                setattr(self.config, counter_field, seq)
                return candidate

    def _event(
        self,
        event_type: str,
        rule_set_code: Optional[str] = None,
        rule_version: Optional[int] = None,
        draft_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> str:
        event_id = self._alloc("event_seq", self.config.rule_events, "EVT-", 6)
        at = self._now()
        self.config.rule_events[event_id] = RuleEvent(
            event_id=event_id,
            event_type=event_type,
            rule_set_code=rule_set_code,
            rule_version=rule_version,
            draft_reference=draft_reference,
            at=at,
            local_time=_local_instant(at),
            actor=ANALYST,
            reason_code=reason_code,
            note=note,
            changed_fields=list(changed_fields or []),
        )
        return event_id

    def _set_row(self, rule_set_code: object) -> RuleSet:
        code = _as_str(rule_set_code, "rule_set_code", allow_blank=False)
        row = self.config.rule_sets.get(code)
        if row is None:
            _refuse("rule_set_not_found", f"no rule set with code {code}", "rule_set_code")
        return row

    def _version_row(self, rule_set_code: str, rule_version: object) -> RuleVersion:
        number = _as_int(rule_version, "rule_version")
        row = self.config.rule_versions.get(_version_key(rule_set_code, number))
        if row is None:
            _refuse(
                "version_not_found",
                f"rule set {rule_set_code} has no version {number}",
                "rule_version",
            )
        return row

    def _versions_of(self, rule_set_code: str) -> List[RuleVersion]:
        rows = [
            version
            for version in self.config.rule_versions.values()
            if version.rule_set_code == rule_set_code
        ]
        return sorted(rows, key=lambda version: version.rule_version)

    def _parse_lines(self, raw: object) -> List[dict]:
        if not isinstance(raw, list):
            _refuse("invalid_input", "requirement_lines must be an array of requirement line objects", "requirement_lines")
        parsed: List[dict] = []
        for index, item in enumerate(raw, start=1):
            if not isinstance(item, dict):
                _refuse("invalid_input", f"requirement_lines[{index}] must be an object", "requirement_lines")
            prefix = f"requirement_lines[{index}]"
            code = _as_str(item.get("requirement_code"), f"{prefix}.requirement_code", allow_blank=False)
            if code not in REQUIREMENT_CODE_CATEGORY:
                _refuse(
                    "invalid_input",
                    f"{prefix}.requirement_code {code!r} is not a known requirement code",
                    "requirement_lines",
                )
            label = _as_str(item.get("label"), f"{prefix}.label", allow_blank=False)
            category = item.get("category")
            if category is None:
                category = REQUIREMENT_CODE_CATEGORY[code]
            else:
                category = _as_str(category, f"{prefix}.category", allow_blank=False)
                if category not in REQUIREMENT_CATEGORIES:
                    _refuse("invalid_input", f"{prefix}.category {category!r} is not a known category", "requirement_lines")
            obligation = item.get("obligation")
            if obligation is None:
                obligation = "mandatory"
            obligation = _as_str(obligation, f"{prefix}.obligation", allow_blank=False)
            if obligation not in OBLIGATIONS:
                _refuse("invalid_input", f"{prefix}.obligation must be mandatory or conditional", "requirement_lines")
            condition_text = item.get("condition_text")
            if condition_text is not None:
                condition_text = _as_str(condition_text, f"{prefix}.condition_text")
            applies_to = item.get("applies_to")
            if applies_to is None:
                applies_to = "conditional" if obligation == "conditional" else "all"
            applies_to = _as_str(applies_to, f"{prefix}.applies_to", allow_blank=False)
            if applies_to not in APPLIES_TO:
                _refuse("invalid_input", f"{prefix}.applies_to {applies_to!r} is not allowed", "requirement_lines")
            evidence_raw = item.get("accepted_evidence")
            if evidence_raw is None:
                evidence: List[str] = []
            else:
                if not isinstance(evidence_raw, list):
                    _refuse("invalid_input", f"{prefix}.accepted_evidence must be an array of strings", "requirement_lines")
                evidence = []
                for position, kind in enumerate(evidence_raw, start=1):
                    evidence.append(_as_str(kind, f"{prefix}.accepted_evidence[{position}]"))
            thresholds_raw = item.get("thresholds")
            thresholds: List[dict] = []
            if thresholds_raw is not None:
                if not isinstance(thresholds_raw, list):
                    _refuse("invalid_input", f"{prefix}.thresholds must be an array of threshold objects", "requirement_lines")
                for position, threshold in enumerate(thresholds_raw, start=1):
                    if not isinstance(threshold, dict):
                        _refuse("invalid_input", f"{prefix}.thresholds[{position}] must be an object", "requirement_lines")
                    key = _as_str(threshold.get("key"), f"{prefix}.thresholds[{position}].key", allow_blank=False)
                    value = _as_number(threshold.get("value"), f"{prefix}.thresholds[{position}].value")
                    unit = threshold.get("unit")
                    unit = "" if unit is None else _as_str(unit, f"{prefix}.thresholds[{position}].unit")
                    thresholds.append({"key": key, "value": value, "unit": unit})
            source_reference = item.get("source_reference")
            source_reference = "" if source_reference is None else _as_str(source_reference, f"{prefix}.source_reference")
            notes = item.get("notes")
            if notes is not None:
                notes = _as_str(notes, f"{prefix}.notes")
            parsed.append(
                {
                    "line_no": index,
                    "requirement_code": code,
                    "label": label,
                    "category": category,
                    "obligation": obligation,
                    "condition_text": condition_text,
                    "applies_to": applies_to,
                    "accepted_evidence": evidence,
                    "thresholds": thresholds,
                    "source_reference": source_reference,
                    "notes": notes,
                }
            )
        for line in parsed:
            RequirementLine(**line)
        return parsed

    def _parse_fees(self, raw: object) -> List[dict]:
        if not isinstance(raw, list):
            _refuse("invalid_input", "consular_fee_schedule must be an array of fee band objects", "consular_fee_schedule")
        bands: List[dict] = []
        seen: List[str] = []
        for index, item in enumerate(raw, start=1):
            if not isinstance(item, dict):
                _refuse("invalid_input", f"consular_fee_schedule[{index}] must be an object", "consular_fee_schedule")
            band = _as_str(item.get("age_band"), f"consular_fee_schedule[{index}].age_band", allow_blank=False)
            if band not in FEE_AGE_BANDS:
                _refuse(
                    "invalid_input",
                    f"consular_fee_schedule[{index}].age_band {band!r} is not a known fee age band",
                    "consular_fee_schedule",
                )
            if band in seen:
                _refuse("invalid_input", f"consular_fee_schedule repeats age band {band}", "consular_fee_schedule")
            seen.append(band)
            amount = _as_number(item.get("amount_eur"), f"consular_fee_schedule[{index}].amount_eur")
            if amount < 0:
                _refuse("invalid_input", f"consular_fee_schedule[{index}].amount_eur must not be negative", "consular_fee_schedule")
            note = item.get("exemption_note")
            if note is not None:
                note = _as_str(note, f"consular_fee_schedule[{index}].exemption_note")
            bands.append({"age_band": band, "amount_eur": amount, "exemption_note": note})
        return bands

    def _parse_citations(self, raw: object) -> List[dict]:
        if not isinstance(raw, list):
            _refuse("invalid_input", "source_citations must be an array of citation objects", "source_citations")
        citations: List[dict] = []
        for index, item in enumerate(raw, start=1):
            if not isinstance(item, dict):
                _refuse("invalid_input", f"source_citations[{index}] must be an object", "source_citations")
            prefix = f"source_citations[{index}]"
            document = _as_str(item.get("source_document"), f"{prefix}.source_document", allow_blank=False)
            reference = _as_str(item.get("source_reference"), f"{prefix}.source_reference", allow_blank=False)
            published_at = item.get("source_published_at")
            if published_at is not None:
                published_at = _as_str(published_at, f"{prefix}.source_published_at")
                try:
                    _parse_date(published_at, f"{prefix}.source_published_at")
                except _Refusal:
                    _parse_instant(published_at, f"{prefix}.source_published_at")
            retrieved_at = item.get("retrieved_at")
            if retrieved_at is not None:
                retrieved_at = _as_str(retrieved_at, f"{prefix}.retrieved_at")
                _parse_instant(retrieved_at, f"{prefix}.retrieved_at")
            citations.append(
                {
                    "source_document": document,
                    "source_reference": reference,
                    "source_published_at": published_at,
                    "retrieved_at": retrieved_at,
                }
            )
        return citations

    def _validate_content(self, payload: dict) -> List[dict]:
        findings: List[dict] = []
        lines = payload.get("requirement_lines") or []
        if not lines:
            findings.append(
                {
                    "code": "empty_requirement_lines",
                    "field": "requirement_lines",
                    "line_no": None,
                    "message": "a version must carry at least one requirement line",
                }
            )
        seen: List[str] = []
        for line in lines:
            if not (line.get("source_reference") or "").strip():
                findings.append(
                    {
                        "code": "missing_source_reference",
                        "field": "requirement_lines",
                        "line_no": line["line_no"],
                        "message": f"requirement line {line['line_no']} ({line['requirement_code']}) has no source_reference",
                    }
                )
            for threshold in line.get("thresholds") or []:
                if not (threshold.get("unit") or "").strip():
                    findings.append(
                        {
                            "code": "threshold_without_unit",
                            "field": "requirement_lines",
                            "line_no": line["line_no"],
                            "message": (
                                f"requirement line {line['line_no']} ({line['requirement_code']}) threshold "
                                f"{threshold['key']} has no unit"
                            ),
                        }
                    )
            if line["requirement_code"] in seen:
                findings.append(
                    {
                        "code": "duplicate_requirement_code",
                        "field": "requirement_lines",
                        "line_no": line["line_no"],
                        "message": f"requirement line {line['line_no']} repeats requirement code {line['requirement_code']}",
                    }
                )
            seen.append(line["requirement_code"])
            if line["obligation"] == "conditional" and not (line.get("condition_text") or "").strip():
                findings.append(
                    {
                        "code": "line_applies_to_mismatch",
                        "field": "requirement_lines",
                        "line_no": line["line_no"],
                        "message": (
                            f"requirement line {line['line_no']} ({line['requirement_code']}) is conditional but has no "
                            "condition_text"
                        ),
                    }
                )
        if payload["validity_window_end"] < payload["validity_window_start"]:
            findings.append(
                {
                    "code": "window_end_before_start",
                    "field": "validity_window_end",
                    "line_no": None,
                    "message": (
                        f"validity_window_end {payload['validity_window_end']} precedes validity_window_start "
                        f"{payload['validity_window_start']}"
                    ),
                }
            )
        effective_to = payload.get("effective_to")
        if effective_to is not None and effective_to < payload["effective_from"]:
            findings.append(
                {
                    "code": "effective_to_before_effective_from",
                    "field": "effective_to",
                    "line_no": None,
                    "message": (
                        f"effective_to {effective_to} precedes effective_from {payload['effective_from']}"
                    ),
                }
            )
        bands = [band["age_band"] for band in payload.get("consular_fee_schedule") or []]
        missing = [band for band in FEE_AGE_BANDS if band not in bands]
        if missing:
            findings.append(
                {
                    "code": "fee_band_missing",
                    "field": "consular_fee_schedule",
                    "line_no": None,
                    "message": f"consular_fee_schedule is missing age band(s) {', '.join(missing)}",
                }
            )
        return findings

    def _set_payload(self, row: RuleSet) -> dict:
        return {
            "rule_set_code": row.rule_set_code,
            "destination_country": row.destination_country,
            "destination_authority": row.destination_authority,
            "nationality": row.nationality,
            "passport_type": row.passport_type,
            "travel_purpose": row.travel_purpose,
            "residence_country": row.residence_country,
            "status": row.status,
            "current_version": row.current_version,
            "description": row.description,
            "notes": row.notes,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "retired_at": row.retired_at,
            "retirement_reason_code": row.retirement_reason_code,
            "retirement_note": row.retirement_note,
            "replacement_rule_set_code": row.replacement_rule_set_code,
        }

    def _version_payload(
        self,
        version: RuleVersion,
        include_lines: bool = True,
        line_page: int = 1,
        line_page_size: int = DEFAULT_LINE_PAGE_SIZE,
    ) -> dict:
        data = {
            "rule_set_code": version.rule_set_code,
            "rule_version": version.rule_version,
            "status": version.status,
            "validity_window_start": version.validity_window_start,
            "validity_window_end": version.validity_window_end,
            "effective_from": version.effective_from,
            "effective_to": version.effective_to,
            "max_stay_days": version.max_stay_days,
            "reference_period_days": version.reference_period_days,
            "lodging_window_earliest_days_before_departure": version.lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": version.lodging_window_latest_days_before_departure,
            "consular_fee_schedule": [band.model_dump() for band in version.consular_fee_schedule],
            "source_citations": [citation.model_dump() for citation in version.source_citations],
            "content_sha256": version.content_sha256,
            "published_at": version.published_at,
            "published_by": version.published_by,
            "supersedes_version": version.supersedes_version,
            "superseded_by": version.superseded_by,
            "withdrawn_at": version.withdrawn_at,
            "withdrawal_reason_code": version.withdrawal_reason_code,
            "withdrawal_note": version.withdrawal_note,
            "replacement_version": version.replacement_version,
            "change_reason_code": version.change_reason_code,
            "change_note": version.change_note,
        }
        if include_lines:
            lines = [line.model_dump() for line in version.requirement_lines]
            page_items, total = _paginate(lines, line_page, line_page_size)
            data["requirement_lines"] = page_items
            data["line_page"] = line_page
            data["line_page_size"] = line_page_size
            data["line_total"] = total
        return data

    def _draft_payload(self, draft: RuleVersionDraft, include_lines: bool = False) -> dict:
        data = {
            "draft_reference": draft.draft_reference,
            "rule_set_code": draft.rule_set_code,
            "base_version": draft.base_version,
            "validity_window_start": draft.validity_window_start,
            "validity_window_end": draft.validity_window_end,
            "effective_from": draft.effective_from,
            "effective_to": draft.effective_to,
            "max_stay_days": draft.max_stay_days,
            "reference_period_days": draft.reference_period_days,
            "lodging_window_earliest_days_before_departure": draft.lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": draft.lodging_window_latest_days_before_departure,
            "requirement_line_count": len(draft.requirement_lines),
            "consular_fee_schedule": [band.model_dump() for band in draft.consular_fee_schedule],
            "source_citations": [citation.model_dump() for citation in draft.source_citations],
            "validation_findings": [finding.model_dump() for finding in draft.validation_findings],
            "publishable": not draft.validation_findings,
            "change_reason_code": draft.change_reason_code,
            "change_note": draft.change_note,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "staged_by": draft.staged_by,
        }
        if include_lines:
            data["requirement_lines"] = [line.model_dump() for line in draft.requirement_lines]
        return data

    def _effective_now(self, version: RuleVersion) -> bool:
        today = _local_date_of(self.config.current_time)
        start = date.fromisoformat(version.effective_from)
        end = date.fromisoformat(version.effective_to) if version.effective_to else None
        if version.status == "withdrawn":
            return False
        return start <= today and (end is None or today <= end)

    def _resolvable_now(self, row: RuleSet) -> bool:
        if row.status != "active" or row.current_version is None:
            return False
        return any(self._effective_now(version) for version in self._versions_of(row.rule_set_code))

    # TOOLS

    def _required_int(self, key: str, provided: dict, base: Optional[RuleVersion]) -> int:
        value = provided.get(key)
        if value is None and base is not None:
            return int(getattr(base, key))
        if value is None:
            _refuse("invalid_input", f"{key} is required when no base_version is supplied", key)
        number = _as_int(value, key)
        if number < 0:
            _refuse("invalid_input", f"{key} must be zero or greater", key)
        return number

    def _compose_content(
        self,
        rule_set_code: str,
        base_version: Optional[int],
        provided: dict,
        inherit_effective_to: bool,
    ) -> dict:
        base = None
        if base_version is not None:
            base = self._version_row(rule_set_code, base_version)

        def pick(key: str):
            value = provided.get(key)
            if value is not None:
                return value
            if base is not None:
                return getattr(base, key)
            return None

        start_raw = pick("validity_window_start")
        if start_raw is None:
            _refuse(
                "invalid_input",
                "validity_window_start is required when no base_version is supplied",
                "validity_window_start",
            )
        start = _parse_date(start_raw, "validity_window_start").isoformat()
        end_raw = pick("validity_window_end")
        if end_raw is None:
            _refuse(
                "invalid_input",
                "validity_window_end is required when no base_version is supplied",
                "validity_window_end",
            )
        end = _parse_date(end_raw, "validity_window_end").isoformat()
        from_raw = pick("effective_from")
        if from_raw is None:
            _refuse(
                "invalid_input",
                "effective_from is required when no base_version is supplied",
                "effective_from",
            )
        effective_from = _parse_date(from_raw, "effective_from").isoformat()
        if inherit_effective_to:
            to_raw = pick("effective_to")
        else:
            to_raw = provided.get("effective_to")
        effective_to = None if to_raw is None else _parse_date(to_raw, "effective_to").isoformat()

        lines_raw = provided.get("requirement_lines")
        if lines_raw is None:
            if base is None:
                _refuse(
                    "invalid_input",
                    "requirement_lines is required when no base_version is supplied",
                    "requirement_lines",
                )
            lines_raw = [line.model_dump() for line in base.requirement_lines]
        lines = self._parse_lines(lines_raw)

        fees_raw = provided.get("consular_fee_schedule")
        if fees_raw is None:
            if base is None:
                _refuse(
                    "invalid_input",
                    "consular_fee_schedule is required when no base_version is supplied",
                    "consular_fee_schedule",
                )
            fees_raw = [band.model_dump() for band in base.consular_fee_schedule]
        fees = self._parse_fees(fees_raw)

        citations_raw = provided.get("source_citations")
        if citations_raw is None:
            if base is None:
                _refuse(
                    "invalid_input",
                    "source_citations is required when no base_version is supplied",
                    "source_citations",
                )
            citations_raw = [citation.model_dump() for citation in base.source_citations]
        citations = self._parse_citations(citations_raw)

        return {
            "validity_window_start": start,
            "validity_window_end": end,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "requirement_lines": lines,
            "max_stay_days": self._required_int("max_stay_days", provided, base),
            "reference_period_days": self._required_int("reference_period_days", provided, base),
            "lodging_window_earliest_days_before_departure": self._required_int(
                "lodging_window_earliest_days_before_departure", provided, base
            ),
            "lodging_window_latest_days_before_departure": self._required_int(
                "lodging_window_latest_days_before_departure", provided, base
            ),
            "consular_fee_schedule": fees,
            "source_citations": citations,
        }

    def _reason_code(self, value: object, field: str, catalogue: List[str]) -> str:
        code = _as_str(value, field, allow_blank=False)
        if code not in catalogue:
            _refuse("invalid_input", f"{field} {code!r} is not a known reason code", field)
        return code

    @tool
    @_guarded
    def create_rule_set(
        self,
        destination_country: str,
        destination_authority: str,
        nationality: str,
        passport_type: str,
        travel_purpose: str,
        residence_country: str,
        description: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Register a new rule set scope and return its generated rule_set_code.

        Args:
            destination_country: ISO 3166-1 alpha-2 destination; PT is the registered destination.
                Immutable afterwards.
            destination_authority: Narrative authority name, e.g. Portuguese Ministry of Foreign
                Affairs / Consulate General in London; correctable later.
            nationality: ISO 3166-1 alpha-3 nationality; one nationality per set. Immutable.
            passport_type: ordinary, diplomatic, service or emergency. Immutable.
            travel_purpose: tourism, family_visit, business, study_short, medical_treatment,
                official_delegation or airport_transit. Immutable.
            residence_country: ISO 3166-1 alpha-2 country of legal residence and consular
                jurisdiction, e.g. GB. Immutable.
            description: Analyst description of the scope; correctable later.
            notes: Optional analyst notes; correctable later.

        Returns:
            The created set with status active, current_version null, timestamps taken from the
            registry clock, and the rule_set_code every version, draft and resolution call uses.
        """
        destination = _as_str(destination_country, "destination_country", allow_blank=False)
        if not _ALPHA2_RE.match(destination):
            _refuse("invalid_input", "destination_country must be an ISO 3166-1 alpha-2 code", "destination_country")
        registered = [item["destination_country"] for item in DESTINATIONS]
        if destination not in registered:
            _refuse(
                "invalid_input",
                f"destination_country {destination} is not a registered destination; registered: {', '.join(registered)}",
                "destination_country",
            )
        authority = _as_str(destination_authority, "destination_authority", allow_blank=False)
        if not authority.strip():
            _refuse("invalid_input", "destination_authority must not be blank", "destination_authority")
        nation = _as_str(nationality, "nationality", allow_blank=False)
        if not _ALPHA3_RE.match(nation):
            _refuse("invalid_input", "nationality must be an ISO 3166-1 alpha-3 code", "nationality")
        passport = _as_str(passport_type, "passport_type", allow_blank=False)
        if passport not in PASSPORT_TYPES:
            _refuse("invalid_input", f"passport_type {passport!r} is not a known passport type", "passport_type")
        purpose = _as_str(travel_purpose, "travel_purpose", allow_blank=False)
        if purpose not in TRAVEL_PURPOSES:
            _refuse("invalid_input", f"travel_purpose {purpose!r} is not a known purpose", "travel_purpose")
        residence = _as_str(residence_country, "residence_country", allow_blank=False)
        if not _ALPHA2_RE.match(residence):
            _refuse("invalid_input", "residence_country must be an ISO 3166-1 alpha-2 code", "residence_country")
        text_description = None if description is None else _as_str(description, "description")
        text_notes = None if notes is None else _as_str(notes, "notes")

        for row in self.config.rule_sets.values():
            if (
                row.status == "active"
                and row.destination_country == destination
                and row.nationality == nation
                and row.passport_type == passport
                and row.travel_purpose == purpose
                and row.residence_country == residence
            ):
                _refuse(
                    "duplicate_rule_scope",
                    f"an active rule set already exists for this scope: {row.rule_set_code}",
                    "nationality",
                )

        stem = f"{destination}-{nation}-{PURPOSE_ABBREV[purpose]}-{PASSPORT_ABBREV[passport]}-{residence}"
        code = stem
        suffix = 1
        while code in self.config.rule_sets:
            suffix += 1
            code = f"{stem}-{suffix}"

        at = self._now()
        new_row = RuleSet(
            rule_set_code=code,
            destination_country=destination,
            destination_authority=authority,
            nationality=nation,
            passport_type=passport,
            travel_purpose=purpose,
            residence_country=residence,
            status="active",
            current_version=None,
            description=text_description,
            notes=text_notes,
            created_at=at,
            updated_at=at,
        )
        self.config.rule_sets[code] = new_row
        self._event(
            "rule_set_created",
            rule_set_code=code,
            note=text_description,
            changed_fields=["rule_set_code", "destination_country", "nationality", "passport_type", "travel_purpose", "residence_country"],
        )
        return self._set_payload(new_row)

    @tool
    @_guarded
    def correct_rule_set(
        self,
        rule_set_code: str,
        destination_authority: Optional[str] = None,
        description: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Correct a rule set's descriptive wording without touching scope or any version.

        Args:
            rule_set_code: Set to correct.
            destination_authority: Replacement authority wording.
            description: Replacement analyst description.
            notes: Replacement analyst notes.

        Returns:
            The corrected set record with updated_at advanced and a changed_fields list naming the
            replaced fields. Omitted fields keep their previous value.
        """
        row = self._set_row(rule_set_code)
        if destination_authority is None and description is None and notes is None:
            _refuse(
                "invalid_input",
                "supply at least one of destination_authority, description or notes",
                "description",
            )
        updates: Dict[str, str] = {}
        if destination_authority is not None:
            value = _as_str(destination_authority, "destination_authority")
            if not value.strip():
                _refuse("invalid_input", "destination_authority must not be blank", "destination_authority")
            updates["destination_authority"] = value
        if description is not None:
            updates["description"] = _as_str(description, "description")
        if notes is not None:
            updates["notes"] = _as_str(notes, "notes")
        candidate = row.model_dump()
        candidate.update(updates)
        candidate["updated_at"] = self._now()
        updated = RuleSet(**candidate)
        self.config.rule_sets[row.rule_set_code] = updated
        self._event(
            "rule_set_corrected",
            rule_set_code=updated.rule_set_code,
            note=None,
            changed_fields=sorted(updates.keys()),
        )
        payload = self._set_payload(updated)
        payload["changed_fields"] = sorted(updates.keys())
        return payload

    @tool
    @_guarded
    def save_rule_version_draft(
        self,
        rule_set_code: str,
        change_reason_code: str,
        base_version: Optional[int] = None,
        validity_window_start: Optional[str] = None,
        validity_window_end: Optional[str] = None,
        effective_from: Optional[str] = None,
        effective_to: Optional[str] = None,
        requirement_lines: Optional[List[dict]] = None,
        max_stay_days: Optional[int] = None,
        reference_period_days: Optional[int] = None,
        lodging_window_earliest_days_before_departure: Optional[int] = None,
        lodging_window_latest_days_before_departure: Optional[int] = None,
        consular_fee_schedule: Optional[List[dict]] = None,
        source_citations: Optional[List[dict]] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Stage a candidate version for an active set and return its draft_reference and findings.

        Args:
            rule_set_code: Active rule set the draft belongs to.
            change_reason_code: new_rule_set, consulate_checklist_update, threshold_change,
                evidence_list_change, window_extension, fee_change, citation_correction or
                scheduled_rule_change.
            base_version: Published version whose omitted material fields are copied forward; omit
                to author from scratch, when every material field below is required.
            validity_window_start: Inclusive YYYY-MM-DD earliest intended departure covered.
            validity_window_end: Inclusive YYYY-MM-DD latest intended departure covered.
            effective_from: Inclusive YYYY-MM-DD from which the version becomes authoritative; may
                be in the future.
            effective_to: Inclusive YYYY-MM-DD after which it stops being authoritative; null copies
                the base value, or means open-ended when no base_version is supplied.
            requirement_lines: Ordered line objects with requirement_code, label, category,
                obligation, condition_text, applies_to, accepted_evidence, thresholds
                ({key, value, unit}) and source_reference; line_no is assigned from array order.
            max_stay_days: Maximum short stay in days; baseline 90.
            reference_period_days: Reference period in days for the stay limit; baseline 180.
            lodging_window_earliest_days_before_departure: Earliest lodging point; baseline 180.
            lodging_window_latest_days_before_departure: Latest lodging point; baseline 15.
            consular_fee_schedule: Fee band objects {age_band, amount_eur, exemption_note} in EUR.
            source_citations: Citation objects {source_document, source_reference,
                source_published_at, retrieved_at}.
            change_note: Analyst note describing the intended change.

        Returns:
            The staged draft with draft_reference, material fields, requirement_line_count,
            validation_findings, publishable, change_reason_code and timestamps. Nothing published
            changes and no version number is consumed.
        """
        row = self._set_row(rule_set_code)
        if row.status != "active":
            _refuse("rule_set_retired", "drafts cannot be staged for a retired rule set", "rule_set_code")
        reason = self._reason_code(change_reason_code, "change_reason_code", CHANGE_REASON_CODES)
        provided = {
            "validity_window_start": validity_window_start,
            "validity_window_end": validity_window_end,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "requirement_lines": requirement_lines,
            "max_stay_days": max_stay_days,
            "reference_period_days": reference_period_days,
            "lodging_window_earliest_days_before_departure": lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": lodging_window_latest_days_before_departure,
            "consular_fee_schedule": consular_fee_schedule,
            "source_citations": source_citations,
        }
        content = self._compose_content(row.rule_set_code, base_version, provided, inherit_effective_to=True)
        findings = self._validate_content(content)
        reference = self._alloc("draft_seq", self.config.rule_version_drafts, "DRF-", 4)
        at = self._now()
        draft = RuleVersionDraft(
            draft_reference=reference,
            rule_set_code=row.rule_set_code,
            base_version=None if base_version is None else _as_int(base_version, "base_version"),
            validation_findings=[ValidationFinding(**finding) for finding in findings],
            change_reason_code=reason,
            change_note=None if change_note is None else _as_str(change_note, "change_note"),
            created_at=at,
            updated_at=at,
            staged_by=ANALYST,
            **content,
        )
        self.config.rule_version_drafts[reference] = draft
        self._event(
            "draft_staged",
            rule_set_code=row.rule_set_code,
            draft_reference=reference,
            reason_code=reason,
            note=draft.change_note,
            changed_fields=["requirement_lines", "effective_from", "consular_fee_schedule"],
        )
        return self._draft_payload(draft)

    @tool
    @_guarded
    def get_reference_data(self) -> dict:
        """Return every closed catalogue, format and limit the registry enforces.

        Returns:
            A catalogue object listing travel purposes, passport types, requirement categories and
            codes with baseline thresholds, rule set and version statuses, resolution refusal codes,
            change, withdrawal and retirement reason codes, fee age bands, covered nationalities and
            destinations, the Europe/London time zone and office hours, date and instant formats,
            the sha256 digest algorithm and pagination limits. It returns no records or events.
        """
        return {
            "travel_purposes": list(TRAVEL_PURPOSES),
            "passport_types": list(PASSPORT_TYPES),
            "requirement_categories": list(REQUIREMENT_CATEGORIES),
            "requirement_codes": [
                {
                    "code": entry["code"],
                    "category": entry["category"],
                    "baseline_thresholds": [dict(item) for item in entry["baseline_thresholds"]],
                }
                for entry in REQUIREMENT_CODE_CATALOGUE
            ],
            "rule_set_statuses": list(RULE_SET_STATUSES),
            "rule_version_statuses": list(RULE_VERSION_STATUSES),
            "resolution_refusal_codes": list(RESOLUTION_REFUSAL_CODES),
            "change_reason_codes": list(CHANGE_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "retirement_reason_codes": list(RETIREMENT_REASON_CODES),
            "fee_age_bands": [dict(item) for item in FEE_BAND_BASELINE],
            "covered_nationalities": sorted(
                set(COVERED_NATIONALITIES) | {row.nationality for row in self.config.rule_sets.values()}
            ),
            "destinations": [dict(item) for item in DESTINATIONS],
            "time_zone": TIME_ZONE,
            "office_hours": OFFICE_HOURS,
            "formats": {
                "date": "YYYY-MM-DD",
                "instant": "RFC 3339 UTC e.g. 2026-07-20T14:00:00Z",
                "local_instant": "RFC 3339 with +01:00 offset e.g. 2026-07-20T15:00:00+01:00",
            },
            "digest_algorithm": "sha256",
            "pagination": {
                "default_page_size": DEFAULT_PAGE_SIZE,
                "max_page_size": MAX_PAGE_SIZE,
                "default_line_page_size": DEFAULT_LINE_PAGE_SIZE,
                "max_line_page_size": MAX_LINE_PAGE_SIZE,
            },
        }

    @tool
    @_guarded
    def list_rule_sets(
        self,
        destination_country: Optional[str] = None,
        nationality: Optional[str] = None,
        passport_type: Optional[str] = None,
        travel_purpose: Optional[str] = None,
        residence_country: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List curated rule sets by scope, status or free text with their current version.

        Args:
            destination_country: ISO 3166-1 alpha-2 destination filter, e.g. PT.
            nationality: ISO 3166-1 alpha-3 nationality filter, e.g. IND.
            passport_type: ordinary, diplomatic, service or emergency.
            travel_purpose: tourism, family_visit, business, study_short, medical_treatment,
                official_delegation or airport_transit.
            residence_country: ISO 3166-1 alpha-2 residence country filter, e.g. GB.
            status: active or retired.
            search: Case-insensitive text match over code, authority, description and notes.
            page: 1-based page number; default 1.
            page_size: Rows per page; default 20, maximum 100.

        Returns:
            An items list newest-created first, each with scope, status, current_version,
            version_counts and resolvable_now, plus page, page_size and total.
        """
        resolved_page, resolved_size = _page_params(page, page_size)
        rows = list(self.config.rule_sets.values())
        if destination_country is not None:
            code = _as_str(destination_country, "destination_country", allow_blank=False)
            if not _ALPHA2_RE.match(code):
                _refuse("invalid_input", "destination_country must be an ISO 3166-1 alpha-2 code", "destination_country")
            rows = [row for row in rows if row.destination_country == code]
        if nationality is not None:
            code = _as_str(nationality, "nationality", allow_blank=False)
            if not _ALPHA3_RE.match(code):
                _refuse("invalid_input", "nationality must be an ISO 3166-1 alpha-3 code", "nationality")
            rows = [row for row in rows if row.nationality == code]
        if passport_type is not None:
            value = _as_str(passport_type, "passport_type", allow_blank=False)
            if value not in PASSPORT_TYPES:
                _refuse("invalid_input", f"passport_type {value!r} is not a known passport type", "passport_type")
            rows = [row for row in rows if row.passport_type == value]
        if travel_purpose is not None:
            value = _as_str(travel_purpose, "travel_purpose", allow_blank=False)
            if value not in TRAVEL_PURPOSES:
                _refuse("invalid_input", f"travel_purpose {value!r} is not a known purpose", "travel_purpose")
            rows = [row for row in rows if row.travel_purpose == value]
        if residence_country is not None:
            code = _as_str(residence_country, "residence_country", allow_blank=False)
            if not _ALPHA2_RE.match(code):
                _refuse("invalid_input", "residence_country must be an ISO 3166-1 alpha-2 code", "residence_country")
            rows = [row for row in rows if row.residence_country == code]
        if status is not None:
            value = _as_str(status, "status", allow_blank=False)
            if value not in RULE_SET_STATUSES:
                _refuse("invalid_input", f"status {value!r} is not active or retired", "status")
            rows = [row for row in rows if row.status == value]
        if search is not None:
            needle = _as_str(search, "search").casefold()
            rows = [
                row
                for row in rows
                if needle in (row.rule_set_code or "").casefold()
                or needle in (row.destination_authority or "").casefold()
                or needle in (row.description or "").casefold()
                or needle in (row.notes or "").casefold()
            ]
        rows.sort(key=lambda row: (row.created_at, row.rule_set_code), reverse=True)
        items = []
        for row in rows:
            versions = self._versions_of(row.rule_set_code)
            items.append(
                {
                    "rule_set_code": row.rule_set_code,
                    "destination_country": row.destination_country,
                    "destination_authority": row.destination_authority,
                    "nationality": row.nationality,
                    "passport_type": row.passport_type,
                    "travel_purpose": row.travel_purpose,
                    "residence_country": row.residence_country,
                    "status": row.status,
                    "current_version": row.current_version,
                    "version_counts": {
                        "published": sum(1 for version in versions if version.status == "published"),
                        "superseded": sum(1 for version in versions if version.status == "superseded"),
                        "withdrawn": sum(1 for version in versions if version.status == "withdrawn"),
                    },
                    "resolvable_now": self._resolvable_now(row),
                    "created_at": row.created_at,
                    "updated_at": row.updated_at,
                }
            )
        page_items, total = _paginate(items, resolved_page, resolved_size)
        return {"items": page_items, "page": resolved_page, "page_size": resolved_size, "total": total}

    @tool
    @_guarded
    def get_rule_set(self, rule_set_code: str) -> dict:
        """Read one rule set's identity, descriptive fields and version history summary.

        Args:
            rule_set_code: Set code returned by create_rule_set or list_rule_sets, e.g. PT-IND-TOU-ORD-GB.

        Returns:
            The full set record with status, current_version, retirement details and a versions
            array ordered by rule_version ascending giving each status, windows, effective dates,
            published_at, supersession pointers and withdrawn_at.
        """
        row = self._set_row(rule_set_code)
        payload = self._set_payload(row)
        payload["versions"] = [
            {
                "rule_version": version.rule_version,
                "status": version.status,
                "validity_window_start": version.validity_window_start,
                "validity_window_end": version.validity_window_end,
                "effective_from": version.effective_from,
                "effective_to": version.effective_to,
                "published_at": version.published_at,
                "supersedes_version": version.supersedes_version,
                "superseded_by": version.superseded_by,
                "withdrawn_at": version.withdrawn_at,
            }
            for version in self._versions_of(row.rule_set_code)
        ]
        return payload

    @tool
    @_guarded
    def get_rule_version(
        self,
        rule_set_code: str,
        rule_version: Optional[int] = None,
        draft_reference: Optional[str] = None,
        include_lines: bool = True,
        line_page: int = 1,
        line_page_size: int = 50,
    ) -> dict:
        """Read one published, superseded or withdrawn version, or one staged draft's content.

        Args:
            rule_set_code: Owning rule set code.
            rule_version: Version number to read, e.g. 1; mutually exclusive with draft_reference.
            draft_reference: Staged draft to read instead, e.g. DRF-0001; mutually exclusive with
                rule_version.
            include_lines: Whether to include the paged requirement lines; default true.
            line_page: 1-based page of requirement lines; default 1.
            line_page_size: Requirement lines per page; default 50, maximum 100.

        Returns:
            The version's windows, effective dates, stay and lodging facts, EUR fee schedule,
            citations, content_sha256, status and supersession or withdrawal pointers, with paged
            requirement_lines, line_page, line_page_size and line_total.
        """
        row = self._set_row(rule_set_code)
        resolved_lines = _as_bool(include_lines, "include_lines")
        page_no, page_size = _line_page_params(line_page, line_page_size)
        if (rule_version is None) == (draft_reference is None):
            _refuse("invalid_input", "supply exactly one of rule_version or draft_reference", "rule_version")
        if draft_reference is not None:
            reference = _as_str(draft_reference, "draft_reference", allow_blank=False)
            draft = self.config.rule_version_drafts.get(reference)
            if draft is None or draft.rule_set_code != row.rule_set_code:
                _refuse("draft_not_found", f"no open draft with reference {reference} for set {row.rule_set_code}", "draft_reference")
            payload = self._draft_payload(draft, include_lines=False)
            payload["status"] = "draft"
            if resolved_lines:
                lines = [line.model_dump() for line in draft.requirement_lines]
                page_items, total = _paginate(lines, page_no, page_size)
                payload["requirement_lines"] = page_items
                payload["line_page"] = page_no
                payload["line_page_size"] = page_size
                payload["line_total"] = total
            return payload
        version = self._version_row(row.rule_set_code, rule_version)
        return self._version_payload(version, resolved_lines, page_no, page_size)

    @tool
    @_guarded
    def list_rule_versions(
        self,
        rule_set_code: str,
        status: Optional[str] = None,
        published_at_from: Optional[str] = None,
        published_at_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List a set's version history newest-first, including scheduled and withdrawn versions.

        Args:
            rule_set_code: Rule set whose versions to list.
            status: Filter by published, superseded or withdrawn.
            published_at_from: Inclusive lower bound on published_at as an RFC 3339 instant.
            published_at_to: Inclusive upper bound on published_at as an RFC 3339 instant.
            page: 1-based page number; default 1.
            page_size: Rows per page; default 20, maximum 100.

        Returns:
            An items list ordered by rule_version descending with windows, effective dates,
            supersession and withdrawal pointers, content_sha256 and effective_now, plus page,
            page_size and total.
        """
        row = self._set_row(rule_set_code)
        resolved_page, resolved_size = _page_params(page, page_size)
        rows = self._versions_of(row.rule_set_code)
        if status is not None:
            value = _as_str(status, "status", allow_blank=False)
            if value not in RULE_VERSION_STATUSES:
                _refuse("invalid_input", f"status {value!r} is not published, superseded or withdrawn", "status")
            rows = [version for version in rows if version.status == value]
        lower = None if published_at_from is None else _parse_instant(published_at_from, "published_at_from")
        upper = None if published_at_to is None else _parse_instant(published_at_to, "published_at_to")
        if lower is not None and upper is not None and upper < lower:
            _refuse("invalid_input", "published_at_to must not precede published_at_from", "published_at_to")
        if lower is not None:
            rows = [version for version in rows if _parse_instant(version.published_at, "published_at") >= lower]
        if upper is not None:
            rows = [version for version in rows if _parse_instant(version.published_at, "published_at") <= upper]
        rows.sort(key=lambda version: version.rule_version, reverse=True)
        items = [
            {
                "rule_version": version.rule_version,
                "status": version.status,
                "validity_window_start": version.validity_window_start,
                "validity_window_end": version.validity_window_end,
                "effective_from": version.effective_from,
                "effective_to": version.effective_to,
                "published_at": version.published_at,
                "supersedes_version": version.supersedes_version,
                "superseded_by": version.superseded_by,
                "withdrawn_at": version.withdrawn_at,
                "content_sha256": version.content_sha256,
                "effective_now": self._effective_now(version),
            }
            for version in rows
        ]
        page_items, total = _paginate(items, resolved_page, resolved_size)
        return {"items": page_items, "page": resolved_page, "page_size": resolved_size, "total": total}

    @tool
    @_guarded
    def list_rule_events(
        self,
        rule_set_code: Optional[str] = None,
        rule_version: Optional[int] = None,
        draft_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        at_from: Optional[str] = None,
        at_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List the append-only audit trail, newest first, filtered by set, version or instant.

        Args:
            rule_set_code: Filter to one rule set.
            rule_version: Filter to one version number.
            draft_reference: Filter to one draft reference.
            event_type: rule_set_created, rule_set_corrected, rule_set_retired, draft_staged,
                draft_updated, draft_discarded, version_published, version_superseded or
                version_withdrawn.
            at_from: Inclusive lower bound on the event instant as an RFC 3339 timestamp.
            at_to: Inclusive upper bound on the event instant as an RFC 3339 timestamp.
            page: 1-based page number; default 1.
            page_size: Rows per page; default 20, maximum 100.

        Returns:
            An items list ordered by at then event_id descending, each with event_id, event_type,
            set and version pointers, at, local_time, actor, reason_code, note and changed_fields,
            plus page, page_size and total.
        """
        resolved_page, resolved_size = _page_params(page, page_size)
        rows = list(self.config.rule_events.values())
        if rule_set_code is not None:
            code = _as_str(rule_set_code, "rule_set_code", allow_blank=False)
            rows = [event for event in rows if event.rule_set_code == code]
        if rule_version is not None:
            number = _as_int(rule_version, "rule_version")
            rows = [event for event in rows if event.rule_version == number]
        if draft_reference is not None:
            reference = _as_str(draft_reference, "draft_reference", allow_blank=False)
            rows = [event for event in rows if event.draft_reference == reference]
        if event_type is not None:
            value = _as_str(event_type, "event_type", allow_blank=False)
            if value not in EVENT_TYPES:
                _refuse("invalid_input", f"event_type {value!r} is not a known event type", "event_type")
            rows = [event for event in rows if event.event_type == value]
        lower = None if at_from is None else _parse_instant(at_from, "at_from")
        upper = None if at_to is None else _parse_instant(at_to, "at_to")
        if lower is not None and upper is not None and upper < lower:
            _refuse("invalid_input", "at_to must not precede at_from", "at_to")
        if lower is not None:
            rows = [event for event in rows if _parse_instant(event.at, "at") >= lower]
        if upper is not None:
            rows = [event for event in rows if _parse_instant(event.at, "at") <= upper]
        rows.sort(key=lambda event: (event.at, event.event_id), reverse=True)
        items = [event.model_dump() for event in rows]
        page_items, total = _paginate(items, resolved_page, resolved_size)
        return {"items": page_items, "page": resolved_page, "page_size": resolved_size, "total": total}

    @tool
    @_guarded
    def resolve_rule_version(
        self,
        destination_country: str,
        nationality: str,
        passport_type: str,
        travel_purpose: str,
        residence_country: str,
        intended_departure_date: str,
        intended_return_date: str,
        as_of: str,
    ) -> dict:
        """Resolve the single governing published rule version for an itinerary and lookup instant.

        Args:
            destination_country: ISO 3166-1 alpha-2 destination, e.g. PT.
            nationality: ISO 3166-1 alpha-3 nationality of the traveler, e.g. IND.
            passport_type: ordinary, diplomatic, service or emergency.
            travel_purpose: tourism, family_visit, business, study_short, medical_treatment,
                official_delegation or airport_transit.
            residence_country: ISO 3166-1 alpha-2 country of legal residence, e.g. GB.
            intended_departure_date: Planned departure as a YYYY-MM-DD Europe/London date; it must
                fall inside the version's validity window.
            intended_return_date: Planned return as a YYYY-MM-DD Europe/London date; it must not
                precede the departure date.
            as_of: Lookup instant as an RFC 3339 timestamp, e.g. 2026-07-20T14:00:00Z.

        Returns:
            A fact sheet with resolved true and the version identity, windows, effective dates,
            digest, ordered requirement_lines, stay limit, lodging window and EUR fee schedule; or
            resolved false with a refusal_code and refusal_detail. It states no eligibility verdict.
        """
        destination = _as_str(destination_country, "destination_country", allow_blank=False)
        if not _ALPHA2_RE.match(destination):
            _refuse("invalid_input", "destination_country must be an ISO 3166-1 alpha-2 code", "destination_country")
        nation = _as_str(nationality, "nationality", allow_blank=False)
        if not _ALPHA3_RE.match(nation):
            _refuse("invalid_input", "nationality must be an ISO 3166-1 alpha-3 code", "nationality")
        passport = _as_str(passport_type, "passport_type", allow_blank=False)
        if passport not in PASSPORT_TYPES:
            _refuse("invalid_input", f"passport_type {passport!r} is not a known passport type", "passport_type")
        purpose = _as_str(travel_purpose, "travel_purpose", allow_blank=False)
        if purpose not in TRAVEL_PURPOSES:
            _refuse("invalid_input", f"travel_purpose {purpose!r} is not a known purpose", "travel_purpose")
        residence = _as_str(residence_country, "residence_country", allow_blank=False)
        if not _ALPHA2_RE.match(residence):
            _refuse("invalid_input", "residence_country must be an ISO 3166-1 alpha-2 code", "residence_country")
        departure = _parse_date(intended_departure_date, "intended_departure_date")
        returning = _parse_date(intended_return_date, "intended_return_date")
        if returning < departure:
            _refuse(
                "invalid_input",
                "intended_return_date must not precede intended_departure_date",
                "intended_return_date",
            )
        lookup = _parse_instant(as_of, "as_of")
        as_of_text = lookup.strftime("%Y-%m-%dT%H:%M:%SZ")
        local_day = _local_date_of(as_of_text)

        def refusal(code: str, detail: str, rule_set_code: Optional[str] = None, version: Optional[RuleVersion] = None) -> dict:
            return {
                "resolved": False,
                "refusal_code": code,
                "refusal_detail": detail,
                "rule_set_code": rule_set_code,
                "rule_version": None if version is None else version.rule_version,
                "as_of": as_of_text,
                "as_of_local_date": local_day.isoformat(),
                "content_sha256": None if version is None else version.content_sha256,
                "requirement_lines": [],
            }

        matched = [
            row
            for row in self.config.rule_sets.values()
            if row.destination_country == destination
            and row.nationality == nation
            and row.passport_type == passport
            and row.travel_purpose == purpose
            and row.residence_country == residence
        ]
        active = [row for row in matched if row.status == "active"]
        if not matched:
            return refusal("no_rule_set_for_scope", "no rule set is registered for this scope")
        if not active:
            retired = sorted(matched, key=lambda row: row.rule_set_code)[0]
            return refusal(
                "rule_set_retired",
                f"the only rule set for this scope ({retired.rule_set_code}) is retired",
                retired.rule_set_code,
            )
        if len(active) > 1:
            codes = ", ".join(sorted(row.rule_set_code for row in active))
            return refusal("ambiguous_rule_set", f"more than one active rule set matches this scope: {codes}")
        row = active[0]
        eligible = [
            version
            for version in self._versions_of(row.rule_set_code)
            if version.status in ("published", "superseded")
            and date.fromisoformat(version.effective_from) <= local_day
            and (version.effective_to is None or local_day <= date.fromisoformat(version.effective_to))
        ]
        if not eligible:
            return refusal(
                "no_effective_version",
                f"rule set {row.rule_set_code} has no version effective on {local_day.isoformat()}",
                row.rule_set_code,
            )
        version = max(eligible, key=lambda item: item.rule_version)
        window_start = date.fromisoformat(version.validity_window_start)
        window_end = date.fromisoformat(version.validity_window_end)
        if not (window_start <= departure <= window_end):
            return refusal(
                "travel_window_not_covered",
                (
                    f"intended departure {departure.isoformat()} is outside validity window "
                    f"{version.validity_window_start}..{version.validity_window_end}"
                ),
                row.rule_set_code,
                version,
            )
        return {
            "resolved": True,
            "refusal_code": None,
            "refusal_detail": None,
            "rule_set_code": row.rule_set_code,
            "rule_version": version.rule_version,
            "version_status": version.status,
            "as_of": as_of_text,
            "as_of_local_date": local_day.isoformat(),
            "intended_departure_date": departure.isoformat(),
            "intended_return_date": returning.isoformat(),
            "validity_window_start": version.validity_window_start,
            "validity_window_end": version.validity_window_end,
            "effective_from": version.effective_from,
            "effective_to": version.effective_to,
            "content_sha256": version.content_sha256,
            "max_stay_days": version.max_stay_days,
            "reference_period_days": version.reference_period_days,
            "lodging_window_earliest_days_before_departure": version.lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": version.lodging_window_latest_days_before_departure,
            "consular_fee_schedule": [band.model_dump() for band in version.consular_fee_schedule],
            "requirement_lines": [line.model_dump() for line in version.requirement_lines],
            "source_citations": [citation.model_dump() for citation in version.source_citations],
        }

    @tool
    @_guarded
    def verify_rule_version_content(self, rule_set_code: str, rule_version: int) -> dict:
        """Recompute a version's content digest and report whether it still matches the stored one.

        Args:
            rule_set_code: Owning rule set code.
            rule_version: Version number to verify, e.g. 1.

        Returns:
            The stored and recomputed content_sha256 values with a matches flag and any differing
            field groups, plus status and verified_at. A mismatch is reported, not raised.
        """
        row = self._set_row(rule_set_code)
        version = self._version_row(row.rule_set_code, rule_version)
        recomputed = _content_digest(version.model_dump())
        differing: List[str] = []
        if recomputed != version.content_sha256:
            differing.append("content_sha256")
        return {
            "rule_set_code": version.rule_set_code,
            "rule_version": version.rule_version,
            "status": version.status,
            "stored_content_sha256": version.content_sha256,
            "recomputed_content_sha256": recomputed,
            "matches": recomputed == version.content_sha256,
            "differing_fields": differing,
            "verified_at": self._now(),
        }

    @tool
    @_guarded
    def update_rule_version_draft(
        self,
        draft_reference: str,
        validity_window_start: str,
        validity_window_end: str,
        effective_from: str,
        requirement_lines: List[dict],
        max_stay_days: int,
        reference_period_days: int,
        lodging_window_earliest_days_before_departure: int,
        lodging_window_latest_days_before_departure: int,
        consular_fee_schedule: List[dict],
        source_citations: List[dict],
        base_version: Optional[int] = None,
        effective_to: Optional[str] = None,
        change_reason_code: Optional[str] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Replace a staged draft's material content wholesale, leaving published versions untouched.

        Args:
            draft_reference: Draft to replace, e.g. DRF-0001.
            validity_window_start: Replacement inclusive YYYY-MM-DD start of covered departures.
            validity_window_end: Replacement inclusive YYYY-MM-DD end of covered departures.
            effective_from: Replacement inclusive YYYY-MM-DD effective-from date.
            requirement_lines: Complete replacement line array with requirement_code, label,
                category, obligation, condition_text, applies_to, accepted_evidence, thresholds
                ({key, value, unit}) and source_reference.
            max_stay_days: Replacement maximum short stay in days.
            reference_period_days: Replacement reference period in days.
            lodging_window_earliest_days_before_departure: Replacement earliest lodging point.
            lodging_window_latest_days_before_departure: Replacement latest lodging point.
            consular_fee_schedule: Complete replacement EUR fee band array.
            source_citations: Complete replacement citation array.
            base_version: Published version the draft should be based on; omit to keep the base.
            effective_to: Replacement inclusive effective-to date, or null for open-ended.
            change_reason_code: Replacement change reason; omit to keep the staged one.
            change_note: Replacement analyst note; omit to keep the staged one.

        Returns:
            The updated draft with recomputed validation_findings, publishable, updated_at and a
            changed_fields list naming the replaced fields. No version number is consumed.
        """
        reference = _as_str(draft_reference, "draft_reference", allow_blank=False)
        draft = self.config.rule_version_drafts.get(reference)
        if draft is None:
            disposition = self.config.draft_dispositions.get(reference)
            if disposition == "published":
                _refuse("draft_not_editable", f"draft {reference} was already published", "draft_reference")
            if disposition == "discarded":
                _refuse("draft_not_editable", f"draft {reference} was already discarded", "draft_reference")
            _refuse("draft_not_found", f"no open draft with reference {reference}", "draft_reference")
        row = self._set_row(draft.rule_set_code)
        if row.status != "active":
            _refuse("rule_set_retired", "drafts cannot be updated for a retired rule set", "draft_reference")
        resolved_base = draft.base_version if base_version is None else _as_int(base_version, "base_version")
        provided = {
            "validity_window_start": validity_window_start,
            "validity_window_end": validity_window_end,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "requirement_lines": requirement_lines,
            "max_stay_days": max_stay_days,
            "reference_period_days": reference_period_days,
            "lodging_window_earliest_days_before_departure": lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": lodging_window_latest_days_before_departure,
            "consular_fee_schedule": consular_fee_schedule,
            "source_citations": source_citations,
        }
        content = self._compose_content(row.rule_set_code, resolved_base, provided, inherit_effective_to=False)
        findings = self._validate_content(content)
        reason = draft.change_reason_code
        if change_reason_code is not None:
            reason = self._reason_code(change_reason_code, "change_reason_code", CHANGE_REASON_CODES)
        note = draft.change_note if change_note is None else _as_str(change_note, "change_note")
        candidate = draft.model_dump()
        candidate.update(content)
        candidate["base_version"] = resolved_base
        candidate["validation_findings"] = list(findings)
        candidate["change_reason_code"] = reason
        candidate["change_note"] = note
        candidate["updated_at"] = self._now()
        updated = RuleVersionDraft(**candidate)
        self.config.rule_version_drafts[reference] = updated
        changed = [
            "validity_window_start",
            "validity_window_end",
            "effective_from",
            "effective_to",
            "requirement_lines",
            "max_stay_days",
            "reference_period_days",
            "consular_fee_schedule",
            "source_citations",
        ]
        if change_reason_code is not None:
            changed.append("change_reason_code")
        if change_note is not None:
            changed.append("change_note")
        self._event(
            "draft_updated",
            rule_set_code=updated.rule_set_code,
            draft_reference=reference,
            reason_code=reason,
            note=note,
            changed_fields=changed,
        )
        payload = self._draft_payload(updated)
        payload["changed_fields"] = changed
        return payload

    @tool
    @_guarded
    def discard_rule_version_draft(self, draft_reference: str, reason_note: str) -> dict:
        """Abandon a staged draft without consuming a version number, leaving an audit event.

        Args:
            draft_reference: Draft to discard, e.g. DRF-0002.
            reason_note: Why the draft is abandoned; recorded on the draft_discarded event.

        Returns:
            The discarded draft_reference, its rule_set_code, status discarded, discarded_at,
            reason_note, version_number_consumed false and the appended event_id.
        """
        reference = _as_str(draft_reference, "draft_reference", allow_blank=False)
        note = _as_str(reason_note, "reason_note", allow_blank=False)
        if not note.strip():
            _refuse("invalid_input", "reason_note must not be blank", "reason_note")
        draft = self.config.rule_version_drafts.get(reference)
        if draft is None:
            _refuse("draft_not_found", f"no open draft with reference {reference}", "draft_reference")
        code = draft.rule_set_code
        at = self._now()
        del self.config.rule_version_drafts[reference]
        self.config.draft_dispositions[reference] = "discarded"
        event_id = self._event(
            "draft_discarded",
            rule_set_code=code,
            draft_reference=reference,
            reason_code=None,
            note=note,
            changed_fields=["draft_reference"],
        )
        return {
            "draft_reference": reference,
            "rule_set_code": code,
            "status": "discarded",
            "discarded_at": at,
            "reason_note": note,
            "version_number_consumed": False,
            "event_id": event_id,
        }

    def _change_summary(self, previous: Optional[RuleVersion], new_content: dict) -> dict:
        old_lines = {} if previous is None else {line.requirement_code: line for line in previous.requirement_lines}
        new_lines = {line["requirement_code"]: line for line in new_content["requirement_lines"]}
        added = [
            {"requirement_code": code, "label": new_lines[code]["label"]}
            for code in new_lines
            if code not in old_lines
        ]
        removed = [
            {"requirement_code": code, "label": old_lines[code].label}
            for code in old_lines
            if code not in new_lines
        ]
        changed_lines = []
        for code, line in new_lines.items():
            prior = old_lines.get(code)
            if prior is None:
                continue
            prior_thresholds = {item.key: item for item in prior.thresholds}
            new_thresholds = {item["key"]: item for item in line["thresholds"]}
            threshold_changes = []
            for key, item in new_thresholds.items():
                if key not in prior_thresholds:
                    threshold_changes.append(
                        {"key": key, "from": None, "to": item["value"], "unit": item["unit"]}
                    )
                elif prior_thresholds[key].value != item["value"]:
                    threshold_changes.append(
                        {"key": key, "from": prior_thresholds[key].value, "to": item["value"], "unit": item["unit"]}
                    )
            for key, item in prior_thresholds.items():
                if key not in new_thresholds:
                    threshold_changes.append({"key": key, "from": item.value, "to": None, "unit": item.unit})
            if (
                threshold_changes
                or prior.accepted_evidence != line["accepted_evidence"]
                or prior.source_reference != line["source_reference"]
            ):
                changed_lines.append({"requirement_code": code, "threshold_changes": threshold_changes})
        old_fees = {} if previous is None else {band.age_band: band.amount_eur for band in previous.consular_fee_schedule}
        new_fees = {band["age_band"]: band["amount_eur"] for band in new_content["consular_fee_schedule"]}
        window_changed = previous is None or (
            previous.validity_window_start != new_content["validity_window_start"]
            or previous.validity_window_end != new_content["validity_window_end"]
        )
        effective_changed = previous is None or (
            previous.effective_from != new_content["effective_from"]
            or previous.effective_to != new_content["effective_to"]
        )
        return {
            "compared_with_version": None if previous is None else previous.rule_version,
            "lines_added": added,
            "lines_removed": removed,
            "lines_changed": changed_lines,
            "validity_window_changed": window_changed,
            "effective_dates_changed": effective_changed,
            "fee_changed": old_fees != new_fees,
        }

    @tool
    @_guarded
    def publish_rule_version(self, draft_reference: str) -> dict:
        """Publish a validated draft as the set's next immutable numbered version.

        Args:
            draft_reference: Validated draft to publish, e.g. DRF-0001.

        Returns:
            The new rule_version, status, current_version, windows, effective dates, content_sha256,
            published_at, supersedes_version, effective_now, requirement_line_count, the EUR fee
            schedule and a change_summary against the superseded version.
        """
        reference = _as_str(draft_reference, "draft_reference", allow_blank=False)
        draft = self.config.rule_version_drafts.get(reference)
        if draft is None:
            _refuse("draft_not_found", f"no open draft with reference {reference}", "draft_reference")
        row = self._set_row(draft.rule_set_code)
        if row.status != "active":
            _refuse(
                "rule_set_retired",
                f"rule set {row.rule_set_code} is retired and cannot publish",
                "draft_reference",
            )
        if draft.validation_findings:
            return {
                "error": {
                    "code": "validation_failed",
                    "message": f"draft {reference} cannot be published while validation findings remain",
                    "field": "draft_reference",
                    "validation_findings": [finding.model_dump() for finding in draft.validation_findings],
                }
            }
        if draft.effective_to is not None and draft.effective_to < draft.effective_from:
            _refuse(
                "invalid_effective_period",
                f"effective_to {draft.effective_to} precedes effective_from {draft.effective_from}",
                "effective_to",
            )
        existing = self._versions_of(row.rule_set_code)
        next_number = max((version.rule_version for version in existing), default=0) + 1
        previous_current = None
        if row.current_version is not None:
            previous_current = self.config.rule_versions.get(_version_key(row.rule_set_code, row.current_version))
        content = {
            "validity_window_start": draft.validity_window_start,
            "validity_window_end": draft.validity_window_end,
            "effective_from": draft.effective_from,
            "effective_to": draft.effective_to,
            "requirement_lines": [line.model_dump() for line in draft.requirement_lines],
            "max_stay_days": draft.max_stay_days,
            "reference_period_days": draft.reference_period_days,
            "lodging_window_earliest_days_before_departure": draft.lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": draft.lodging_window_latest_days_before_departure,
            "consular_fee_schedule": [band.model_dump() for band in draft.consular_fee_schedule],
            "source_citations": [citation.model_dump() for citation in draft.source_citations],
        }
        at = self._now()
        version = RuleVersion(
            rule_set_code=row.rule_set_code,
            rule_version=next_number,
            status="published",
            content_sha256=_content_digest(content),
            published_at=at,
            published_by=ANALYST,
            supersedes_version=None if previous_current is None else previous_current.rule_version,
            superseded_by=None,
            change_reason_code=draft.change_reason_code,
            change_note=draft.change_note,
            **content,
        )
        set_candidate = row.model_dump()
        set_candidate["current_version"] = next_number
        set_candidate["updated_at"] = at
        set_updated = RuleSet(**set_candidate)
        prior_candidate = None
        if previous_current is not None:
            prior_data = previous_current.model_dump()
            prior_data["status"] = "superseded"
            prior_data["superseded_by"] = next_number
            prior_candidate = RuleVersion(**prior_data)

        self.config.rule_versions[_version_key(row.rule_set_code, next_number)] = version
        self.config.rule_sets[row.rule_set_code] = set_updated
        if prior_candidate is not None:
            self.config.rule_versions[_version_key(row.rule_set_code, prior_candidate.rule_version)] = prior_candidate
        del self.config.rule_version_drafts[reference]
        self.config.draft_dispositions[reference] = "published"
        self._event(
            "version_published",
            rule_set_code=row.rule_set_code,
            rule_version=next_number,
            draft_reference=reference,
            reason_code=draft.change_reason_code,
            note=draft.change_note,
            changed_fields=["requirement_lines", "effective_from", "consular_fee_schedule", "content_sha256"],
        )
        if prior_candidate is not None:
            self._event(
                "version_superseded",
                rule_set_code=row.rule_set_code,
                rule_version=prior_candidate.rule_version,
                draft_reference=reference,
                reason_code=draft.change_reason_code,
                note=f"superseded by version {next_number}",
                changed_fields=["status", "superseded_by"],
            )
        return {
            "rule_set_code": version.rule_set_code,
            "rule_version": version.rule_version,
            "status": version.status,
            "current_version": next_number,
            "validity_window_start": version.validity_window_start,
            "validity_window_end": version.validity_window_end,
            "effective_from": version.effective_from,
            "effective_to": version.effective_to,
            "content_sha256": version.content_sha256,
            "published_at": version.published_at,
            "published_by": version.published_by,
            "supersedes_version": version.supersedes_version,
            "effective_now": self._effective_now(version),
            "requirement_line_count": len(version.requirement_lines),
            "consular_fee_schedule": [band.model_dump() for band in version.consular_fee_schedule],
            "change_summary": self._change_summary(previous_current, content),
        }

    @tool
    @_guarded
    def withdraw_rule_version(
        self,
        rule_set_code: str,
        rule_version: int,
        withdrawal_reason_code: str,
        withdrawal_note: str,
        replacement_version: Optional[int] = None,
    ) -> dict:
        """Withdraw a wrong published version from citation without erasing its content.

        Args:
            rule_set_code: Owning rule set code.
            rule_version: Version number to withdraw.
            withdrawal_reason_code: wrong_threshold, wrong_window, wrong_effective_dates,
                wrong_citation, published_in_error or superseded_by_corrective_version.
            withdrawal_note: Required explanation of what was wrong and what will replace it.
            replacement_version: Optional existing non-withdrawn version of the same set named as
                the replacement.

        Returns:
            The withdrawn version identity, status withdrawn, withdrawn_at, reason, note, named
            replacement, the set's current_version (null when the current version was withdrawn),
            content_sha256 and still_readable true.
        """
        row = self._set_row(rule_set_code)
        version = self._version_row(row.rule_set_code, rule_version)
        reason = self._reason_code(withdrawal_reason_code, "withdrawal_reason_code", WITHDRAWAL_REASON_CODES)
        note = _as_str(withdrawal_note, "withdrawal_note", allow_blank=False)
        if not note.strip():
            _refuse("invalid_input", "withdrawal_note must not be blank", "withdrawal_note")
        if version.status == "withdrawn":
            _refuse(
                "version_already_withdrawn",
                f"version {version.rule_version} is already withdrawn",
                "rule_version",
            )
        replacement: Optional[int] = None
        if replacement_version is not None:
            replacement = _as_int(replacement_version, "replacement_version")
            target = self.config.rule_versions.get(_version_key(row.rule_set_code, replacement))
            if target is None or target.status == "withdrawn":
                _refuse(
                    "invalid_replacement_version",
                    (
                        f"replacement_version {replacement} is not an existing non-withdrawn version of "
                        f"{row.rule_set_code}"
                    ),
                    "replacement_version",
                )
        at = self._now()
        version_data = version.model_dump()
        version_data["status"] = "withdrawn"
        version_data["withdrawn_at"] = at
        version_data["withdrawal_reason_code"] = reason
        version_data["withdrawal_note"] = note
        version_data["replacement_version"] = replacement
        withdrawn = RuleVersion(**version_data)
        set_data = row.model_dump()
        if row.current_version == withdrawn.rule_version:
            set_data["current_version"] = None
        set_data["updated_at"] = at
        set_updated = RuleSet(**set_data)
        self.config.rule_versions[_version_key(row.rule_set_code, withdrawn.rule_version)] = withdrawn
        self.config.rule_sets[row.rule_set_code] = set_updated
        self._event(
            "version_withdrawn",
            rule_set_code=row.rule_set_code,
            rule_version=withdrawn.rule_version,
            reason_code=reason,
            note=note,
            changed_fields=["status", "withdrawn_at", "withdrawal_reason_code", "replacement_version"],
        )
        return {
            "rule_set_code": withdrawn.rule_set_code,
            "rule_version": withdrawn.rule_version,
            "status": withdrawn.status,
            "withdrawn_at": withdrawn.withdrawn_at,
            "withdrawal_reason_code": withdrawn.withdrawal_reason_code,
            "withdrawal_note": withdrawn.withdrawal_note,
            "replacement_version": withdrawn.replacement_version,
            "current_version": set_updated.current_version,
            "content_sha256": withdrawn.content_sha256,
            "still_readable": True,
        }

    @tool
    @_guarded
    def retire_rule_set(
        self,
        rule_set_code: str,
        retirement_reason_code: str,
        retirement_note: str,
        replacement_rule_set_code: Optional[str] = None,
    ) -> dict:
        """Retire a rule set while keeping every published version readable for citing cases.

        Args:
            rule_set_code: Set to retire.
            retirement_reason_code: scope_registered_in_error, nationality_no_longer_visa_required,
                consulate_no_longer_accepts_applications or superseded_by_rule_change.
            retirement_note: Required explanation of the retirement.
            replacement_rule_set_code: Optional active set of the same destination that takes over.

        Returns:
            The retired set code, status retired, retired_at, reason, note, replacement set,
            current_version, the discarded_drafts references and versions_still_readable numbers.
        """
        row = self._set_row(rule_set_code)
        reason = self._reason_code(retirement_reason_code, "retirement_reason_code", RETIREMENT_REASON_CODES)
        note = _as_str(retirement_note, "retirement_note", allow_blank=False)
        if not note.strip():
            _refuse("invalid_input", "retirement_note must not be blank", "retirement_note")
        if row.status == "retired":
            _refuse("rule_set_retired", f"rule set {row.rule_set_code} is already retired", "rule_set_code")
        replacement = None
        if replacement_rule_set_code is not None:
            replacement = _as_str(replacement_rule_set_code, "replacement_rule_set_code", allow_blank=False)
            target = self.config.rule_sets.get(replacement)
            if target is None or target.status != "active" or target.destination_country != row.destination_country:
                _refuse(
                    "invalid_replacement_set",
                    (
                        f"replacement_rule_set_code {replacement} is not an existing active set for destination "
                        f"{row.destination_country}"
                    ),
                    "replacement_rule_set_code",
                )
        at = self._now()
        set_data = row.model_dump()
        set_data["status"] = "retired"
        set_data["retired_at"] = at
        set_data["retirement_reason_code"] = reason
        set_data["retirement_note"] = note
        set_data["replacement_rule_set_code"] = replacement
        set_data["updated_at"] = at
        retired = RuleSet(**set_data)
        open_drafts = sorted(
            reference
            for reference, draft in self.config.rule_version_drafts.items()
            if draft.rule_set_code == row.rule_set_code
        )
        self.config.rule_sets[row.rule_set_code] = retired
        for reference in open_drafts:
            del self.config.rule_version_drafts[reference]
            self.config.draft_dispositions[reference] = "discarded"
            self._event(
                "draft_discarded",
                rule_set_code=row.rule_set_code,
                draft_reference=reference,
                reason_code=reason,
                note=f"discarded because rule set {row.rule_set_code} was retired",
                changed_fields=["draft_reference"],
            )
        self._event(
            "rule_set_retired",
            rule_set_code=row.rule_set_code,
            reason_code=reason,
            note=note,
            changed_fields=["status", "retired_at", "retirement_reason_code", "replacement_rule_set_code"],
        )
        return {
            "rule_set_code": retired.rule_set_code,
            "status": retired.status,
            "retired_at": retired.retired_at,
            "retirement_reason_code": retired.retirement_reason_code,
            "retirement_note": retired.retirement_note,
            "replacement_rule_set_code": retired.replacement_rule_set_code,
            "current_version": retired.current_version,
            "discarded_drafts": open_drafts,
            "versions_still_readable": [
                version.rule_version for version in self._versions_of(retired.rule_set_code)
            ],
        }


DATABASE_SCHEMA = [
    Threshold,
    RequirementLine,
    FeeBand,
    SourceCitation,
    RuleSet,
    RuleVersion,
    ValidationFinding,
    RuleVersionDraft,
    RuleEvent,
    MainModel,
]

TOOL_CLASS = EntryRules
