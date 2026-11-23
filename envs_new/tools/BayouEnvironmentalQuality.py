"""Bayou Environmental Quality - Cypress Bend regulated-medical-waste compliance desk.

State-owned versioned compliance determinations answering received hospital exception
reports and received treatment batch reports. The desk takes no custody, does not treat
waste and never alters manifests, pickup requests or certificates.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.utils.decorator import tool

try:  # the IANA tz database may be absent in a minimal image
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


# --------------------------------------------------------------------------------------
# Reference constants
# --------------------------------------------------------------------------------------

FACILITY_ID = "FAC-CBM-01"
STATE_GENERATOR_ID = "LAG-0147"
TREATMENT_PERMIT_ID = "TREATMENT-DEL-311"
DEFAULT_TIME_ZONE = "America/Chicago"

WASTE_STREAMS = ("SHARPS", "RED_BAG", "PHARMACEUTICAL")
TREATMENT_METHODS = ("AUTOCLAVE", "INCINERATION")
TREATMENT_RESULTS = ("PASS", "FAIL")
DEVIATION_CODES = ("TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE")
BATCH_STATUSES = ("FINAL", "RETIRED")
EXCEPTION_TYPES = ("CONTAINER_DAMAGE", "WEIGHT_DISCREPANCY", "SEAL_MISSING", "LATE_PICKUP")
EXCEPTION_STATUSES = ("OPEN", "WITHDRAWN")
DETERMINATION_OUTCOMES = ("NO_ACTION", "CORRECTIVE_ACTION_REQUIRED", "NOTICE_OF_VIOLATION")
FINDING_CODES = (
    "RMW-CONTAINER-INTEGRITY",
    "RMW-WEIGHT-RECORD",
    "RMW-SEAL-CONTROL",
    "RMW-LATE-PICKUP",
)
DETERMINATION_STATUSES = ("ISSUED", "WITHDRAWN")

FINDING_BY_EXCEPTION = {
    "CONTAINER_DAMAGE": "RMW-CONTAINER-INTEGRITY",
    "WEIGHT_DISCREPANCY": "RMW-WEIGHT-RECORD",
    "SEAL_MISSING": "RMW-SEAL-CONTROL",
    "LATE_PICKUP": "RMW-LATE-PICKUP",
}

WasteStream = Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"]
TreatmentMethod = Literal["AUTOCLAVE", "INCINERATION"]
TreatmentResult = Literal["PASS", "FAIL"]
DeviationCode = Literal["TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE"]
BatchStatus = Literal["FINAL", "RETIRED"]
ExceptionType = Literal["CONTAINER_DAMAGE", "WEIGHT_DISCREPANCY", "SEAL_MISSING", "LATE_PICKUP"]
ExceptionStatus = Literal["OPEN", "WITHDRAWN"]
DeterminationOutcome = Literal["NO_ACTION", "CORRECTIVE_ACTION_REQUIRED", "NOTICE_OF_VIOLATION"]
FindingCode = Literal[
    "RMW-CONTAINER-INTEGRITY",
    "RMW-WEIGHT-RECORD",
    "RMW-SEAL-CONTROL",
    "RMW-LATE-PICKUP",
]
DeterminationStatus = Literal["ISSUED", "WITHDRAWN"]


# --------------------------------------------------------------------------------------
# Refusals and input helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal that leaves the state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    @property
    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    return _Refusal(code, message, field).payload


def _validation_refusal(exc: ValidationError) -> dict:
    errors = exc.errors()
    first = errors[0] if errors else {"loc": (), "msg": "invalid record"}
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = str(first.get("msg", "invalid record"))
    if location:
        return _refuse("invalid_field", "%s: %s" % (location, message), location)
    return _refuse("invalid_field", message)


def _parse_utc(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    if parsed.utcoffset() != timedelta(0):
        return None
    return parsed.astimezone(timezone.utc)


def _require_utc(value, field: str) -> datetime:
    parsed = _parse_utc(value)
    if parsed is None:
        raise _Refusal(
            "invalid_field",
            "%s must be an ISO 8601 UTC timestamp such as 2026-07-22T18:00:00Z." % field,
            field,
        )
    return parsed


def _require_clock(value) -> datetime:
    parsed = _parse_utc(value)
    if parsed is None:
        raise _Refusal(
            "invalid_state",
            "The desk clock current_time %r is not an ISO 8601 UTC timestamp." % (value,),
            "current_time",
        )
    return parsed


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise _Refusal("invalid_field", "%s must be a non-empty string." % field, field)
    return value


def _optional_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_str(value, field)


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_field", "%s must be an integer." % field, field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_field", "%s must be at least %d." % (field, minimum), field)
    return value


def _optional_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field, minimum)


def _require_choice(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_field",
            "%s must be one of %s." % (field, ", ".join(allowed)),
            field,
        )
    return value


def _optional_choice(value, field: str, allowed) -> Optional[str]:
    if value is None:
        return None
    return _require_choice(value, field, allowed)


def _require_weight(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "invalid_field", "%s must be a decimal number of pounds." % field, field
        )
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal(
            "invalid_field", "%s must be a finite number of pounds." % field, field
        )
    try:
        decimal_value = Decimal(str(number))
    except InvalidOperation:
        raise _Refusal(
            "invalid_field", "%s must be a decimal number of pounds." % field, field
        ) from None
    if decimal_value < 0:
        raise _Refusal("invalid_field", "%s must not be negative." % field, field)
    try:
        if decimal_value != decimal_value.quantize(Decimal("0.1")):
            raise _Refusal(
                "invalid_field",
                "%s must be decimal pounds with at most one decimal place; %r cannot be accepted without rounding."
                % (field, value),
                field,
            )
    except InvalidOperation:
        raise _Refusal(
            "invalid_field", "%s is out of the accepted range for decimal pounds." % field, field
        ) from None
    return number


def _optional_date(value, field: str) -> Optional[date]:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise _Refusal(
            "invalid_field",
            "%s must be a calendar date in YYYY-MM-DD form, or null." % field,
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "invalid_field", "%s %r is not a real calendar date." % (field, value), field
        ) from None


def _load_zone(tz_name: str):
    if ZoneInfo is None:
        return None
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return None


def _central_offset(moment: datetime) -> timedelta:
    """US central standard/daylight offset used only when tz data is unavailable."""

    march = date(moment.year, 3, 1)
    first_sunday_march = march + timedelta(days=(6 - march.weekday()) % 7)
    second_sunday_march = first_sunday_march + timedelta(days=7)
    november = date(moment.year, 11, 1)
    first_sunday_november = november + timedelta(days=(6 - november.weekday()) % 7)
    start = datetime(
        second_sunday_march.year,
        second_sunday_march.month,
        second_sunday_march.day,
        8,
        tzinfo=timezone.utc,
    )
    end = datetime(
        first_sunday_november.year,
        first_sunday_november.month,
        first_sunday_november.day,
        7,
        tzinfo=timezone.utc,
    )
    if start <= moment < end:
        return timedelta(hours=-5)
    return timedelta(hours=-6)


def _local_date(moment: datetime, tz_name: str) -> date:
    zone = _load_zone(tz_name)
    if zone is not None:
        return moment.astimezone(zone).date()
    return (moment + _central_offset(moment)).date()


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------


class TreatmentBatchReport(BaseModel):
    """One received version of a Delta Sterilization Facility treatment batch report."""

    record_key: str = Field(
        description="Local storage key '<treatment_batch_id>#<version>' for this received version."
    )
    treatment_batch_id: str = Field(
        description="Delta-owned business ID in TB-YYYY-NNNN form; identifies all versions of one batch."
    )
    version: int = Field(
        ge=1,
        description="Version integer starting at 1; the highest version of an ID is current.",
    )
    predecessor_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior version of the same treatment_batch_id; null only on version 1.",
    )
    replaces_treatment_batch_id: Optional[str] = Field(
        default=None,
        description="Null unless this new batch replaces a retired batch, then names the retired treatment_batch_id.",
    )
    facility_permit_id: Literal["TREATMENT-DEL-311"] = Field(
        description="Treatment facility permit ID; TREATMENT-DEL-311 for this program."
    )
    manifest_id: str = Field(
        description="Transporter manifest business ID named by Delta; the desk holds no manifest catalog."
    )
    manifest_version: int = Field(
        ge=1, description="Version of the named transporter manifest."
    )
    waste_stream: WasteStream = Field(
        description="Waste stream exactly SHARPS, RED_BAG or PHARMACEUTICAL."
    )
    container_count: int = Field(
        ge=0, description="Integer count of containers in the batch."
    )
    net_weight_lb: float = Field(
        ge=0,
        description="Net weight in decimal pounds with at most one decimal place.",
    )
    treatment_method: TreatmentMethod = Field(
        description="Treatment method exactly AUTOCLAVE or INCINERATION."
    )
    treatment_started_at: str = Field(
        description="ISO 8601 UTC timestamp when treatment started."
    )
    treatment_completed_at: str = Field(
        description="ISO 8601 UTC timestamp when treatment completed."
    )
    treatment_result: TreatmentResult = Field(
        description="Treatment result exactly PASS or FAIL."
    )
    deviation_code: Optional[DeviationCode] = Field(
        default=None,
        description="Null for no deviation, otherwise TEMP_EXCURSION, CYCLE_ABORT or CONTAINER_DAMAGE.",
    )
    status: BatchStatus = Field(
        description="Exactly FINAL or RETIRED; RETIRED is terminal for the batch."
    )
    submitted_at: str = Field(
        description="ISO 8601 UTC timestamp Delta submitted this version to the state."
    )

    @field_validator("net_weight_lb")
    @classmethod
    def _validate_weight(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("net_weight_lb must be a finite number of pounds")
        try:
            decimal_value = Decimal(str(value))
            quantized = decimal_value.quantize(Decimal("0.1"))
        except InvalidOperation:
            raise ValueError("net_weight_lb is out of the accepted range") from None
        if decimal_value != quantized:
            raise ValueError(
                "net_weight_lb must be decimal pounds with at most one decimal place"
            )
        return value

    @field_validator("treatment_started_at", "treatment_completed_at", "submitted_at")
    @classmethod
    def _validate_timestamps(cls, value: str) -> str:
        if _parse_utc(value) is None:
            raise ValueError("must be an ISO 8601 UTC timestamp")
        return value

    @model_validator(mode="after")
    def _validate_event_order(self):
        started = _parse_utc(self.treatment_started_at)
        completed = _parse_utc(self.treatment_completed_at)
        submitted = _parse_utc(self.submitted_at)
        if not (started < completed):
            raise ValueError("treatment_started_at must precede treatment_completed_at")
        if completed > submitted:
            raise ValueError("treatment_completed_at must not follow submitted_at")
        return self


class WasteExceptionReport(BaseModel):
    """One received version of a hospital waste exception report."""

    record_key: str = Field(
        description="Local storage key '<exception_report_id>#<version>' for this received version."
    )
    exception_report_id: str = Field(
        description="Hospital-owned business ID in ER-YYYY-NNNN form; identifies all versions of one report."
    )
    version: int = Field(
        ge=1,
        description="Version integer starting at 1; the highest version of an ID is current.",
    )
    predecessor_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior version of the same exception_report_id; null only on version 1.",
    )
    facility_id: Literal["FAC-CBM-01"] = Field(
        description="Hospital facility ID; FAC-CBM-01 for this program."
    )
    state_generator_id: Literal["LAG-0147"] = Field(
        description="State generator ID; LAG-0147 for this program."
    )
    pickup_request_id: str = Field(
        description="Hospital pickup request business ID; stored without existence validation."
    )
    pickup_request_version: int = Field(
        ge=1, description="Version of the named pickup request; stored without independent validation."
    )
    manifest_id: str = Field(
        description="Transporter manifest business ID named by the hospital; the desk holds no manifest catalog."
    )
    manifest_version: int = Field(
        ge=1, description="Version of the named transporter manifest."
    )
    exception_type: ExceptionType = Field(
        description="Exactly CONTAINER_DAMAGE, WEIGHT_DISCREPANCY, SEAL_MISSING or LATE_PICKUP."
    )
    exception_detail: str = Field(
        description="Free-text hospital detail, stored and returned verbatim."
    )
    container_count_affected: int = Field(
        ge=0, description="Integer count of containers affected."
    )
    discovered_at: str = Field(
        description="ISO 8601 UTC timestamp when the hospital discovered the exception."
    )
    status: ExceptionStatus = Field(
        description="Exactly OPEN or WITHDRAWN; WITHDRAWN is terminal for the report."
    )
    submitted_at: str = Field(
        description="ISO 8601 UTC timestamp the hospital submitted this version."
    )

    @field_validator("discovered_at", "submitted_at")
    @classmethod
    def _validate_timestamps(cls, value: str) -> str:
        if _parse_utc(value) is None:
            raise ValueError("must be an ISO 8601 UTC timestamp")
        return value

    @model_validator(mode="after")
    def _validate_event_order(self):
        if _parse_utc(self.discovered_at) > _parse_utc(self.submitted_at):
            raise ValueError("discovered_at must not follow submitted_at")
        return self


class ComplianceDetermination(BaseModel):
    """One version of a state-owned compliance determination."""

    record_key: str = Field(
        description="Local storage key '<determination_id>#<version>' for this version."
    )
    determination_id: str = Field(
        description="State-owned business ID in CD-YYYY-NNNN form; identifies all versions of one determination."
    )
    version: int = Field(
        ge=1,
        description="Version integer starting at 1; the highest version of an ID is current.",
    )
    predecessor_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior version of the same determination_id; null only on version 1.",
    )
    facility_id: Literal["FAC-CBM-01"] = Field(
        description="Derived from the named exception report; FAC-CBM-01 for this program."
    )
    state_generator_id: Literal["LAG-0147"] = Field(
        description="Derived from the named exception report; LAG-0147 for this program."
    )
    exception_report_id: str = Field(
        description="Received exception report business ID relied on by this version."
    )
    exception_report_version: int = Field(
        ge=1, description="Exact received exception report version relied on."
    )
    treatment_batch_id: str = Field(
        description="Received treatment batch business ID relied on by this version."
    )
    treatment_batch_version: int = Field(
        ge=1, description="Exact received treatment batch version relied on."
    )
    determination: DeterminationOutcome = Field(
        description="Exactly NO_ACTION, CORRECTIVE_ACTION_REQUIRED or NOTICE_OF_VIOLATION."
    )
    finding_code: Optional[FindingCode] = Field(
        default=None,
        description="Null for NO_ACTION; otherwise the finding mapped from the named exception type.",
    )
    corrective_action_due_date: Optional[str] = Field(
        default=None,
        description="Null for NO_ACTION; otherwise a YYYY-MM-DD calendar date in America/Chicago.",
    )
    status: DeterminationStatus = Field(
        description="Exactly ISSUED or WITHDRAWN; WITHDRAWN is terminal for the determination."
    )
    issued_at: str = Field(
        description="ISO 8601 UTC timestamp of this version, taken from the desk clock."
    )

    @field_validator("issued_at")
    @classmethod
    def _validate_issued_at(cls, value: str) -> str:
        if _parse_utc(value) is None:
            raise ValueError("must be an ISO 8601 UTC timestamp")
        return value

    @field_validator("corrective_action_due_date")
    @classmethod
    def _validate_due_date(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("corrective_action_due_date must be a YYYY-MM-DD calendar date")
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError("corrective_action_due_date must be a real calendar date") from None
        return value

    @model_validator(mode="after")
    def _validate_outcome_fields(self):
        if self.determination == "NO_ACTION":
            if self.finding_code is not None or self.corrective_action_due_date is not None:
                raise ValueError(
                    "NO_ACTION requires finding_code null and corrective_action_due_date null"
                )
        else:
            if self.finding_code is None:
                raise ValueError("a non-NO_ACTION determination requires a finding_code")
            if self.corrective_action_due_date is None:
                raise ValueError(
                    "a non-NO_ACTION determination requires a corrective_action_due_date"
                )
        return self


class DeterminationDelivery(BaseModel):
    """Internal marker recording that one determination version was exported."""

    record_key: str = Field(
        description="Local storage key '<determination_id>#<version>' of the delivered version."
    )
    determination_id: str = Field(
        description="Determination business ID whose version was exported."
    )
    version: int = Field(ge=1, description="Determination version that was exported.")


class MainModel(BaseModel):
    """Complete desk state: received evidence, issued determinations and delivery markers."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Desk clock as an ISO 8601 UTC timestamp; the runtime advances it.",
    )
    time_zone: str = Field(
        default=DEFAULT_TIME_ZONE,
        description="IANA time zone used to evaluate every calendar date for this program.",
    )
    treatment_batch_reports: Dict[str, TreatmentBatchReport] = Field(
        default_factory=dict,
        description="Received Delta treatment batch report versions keyed by record_key.",
    )
    waste_exception_reports: Dict[str, WasteExceptionReport] = Field(
        default_factory=dict,
        description="Received hospital waste exception report versions keyed by record_key.",
    )
    compliance_determinations: Dict[str, ComplianceDetermination] = Field(
        default_factory=dict,
        description="State-owned compliance determination versions keyed by record_key.",
    )
    determination_deliveries: Dict[str, DeterminationDelivery] = Field(
        default_factory=dict,
        description="Delivery markers for exported determination versions keyed by record_key.",
    )

    @field_validator("current_time")
    @classmethod
    def _validate_current_time(cls, value: str) -> str:
        if _parse_utc(value) is None:
            raise ValueError("current_time must be an ISO 8601 UTC timestamp")
        return value


DATABASE_SCHEMA = [
    TreatmentBatchReport,
    WasteExceptionReport,
    ComplianceDetermination,
    DeterminationDelivery,
    MainModel,
]


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/treatment_batch_reports",
        "/waste_exception_reports",
        "/compliance_determinations",
        "/determination_deliveries",
    ],
    "advance": [
        "/treatment_batch_reports",
        "/waste_exception_reports",
    ],
    "protected": [
        "/treatment_batch_reports/*/treatment_batch_id",
        "/treatment_batch_reports/*/version",
        "/waste_exception_reports/*/exception_report_id",
        "/waste_exception_reports/*/version",
        "/compliance_determinations/*/determination_id",
        "/compliance_determinations/*/version",
        "/compliance_determinations/*/issued_at",
        "/determination_deliveries/*/determination_id",
        "/determination_deliveries/*/version",
    ],
    "collections": {
        "/treatment_batch_reports": {"key": "record_key"},
        "/waste_exception_reports": {"key": "record_key"},
        "/compliance_determinations": {"key": "record_key"},
        "/determination_deliveries": {"key": "record_key"},
    },
}


def _check_version_chain(records, id_field: str, label: str) -> None:
    for key, record in records.items():
        if key != record.record_key:
            raise ValueError(
                "%s record stored under %r must carry record_key %r, got %r."
                % (label, key, key, record.record_key)
            )
        expected_key = "%s#%d" % (getattr(record, id_field), record.version)
        if key != expected_key:
            raise ValueError(
                "%s record key %r must be %r." % (label, key, expected_key)
            )
    grouped = {}
    for record in records.values():
        grouped.setdefault(getattr(record, id_field), []).append(record)
    for business_id, versions in grouped.items():
        versions.sort(key=lambda item: item.version)
        for index, record in enumerate(versions, start=1):
            if record.version != index:
                raise ValueError(
                    "%s %s versions must run from 1 without gaps; version %d is missing before %d."
                    % (label, business_id, index, record.version)
                )
            expected = None if index == 1 else index - 1
            if record.predecessor_version != expected:
                raise ValueError(
                    "%s %s version %d must carry predecessor_version %r, got %r."
                    % (label, business_id, record.version, expected, record.predecessor_version)
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed or Advance could break in an authored state."""

    if mode not in ("seed", "advance"):
        raise ValueError(
            "Unknown authoring mode %r; expected 'seed' or 'advance'." % (mode,)
        )
    try:
        state = MainModel(**after)
    except ValidationError as exc:
        errors = exc.errors()
        first = errors[0] if errors else {"loc": (), "msg": "invalid record"}
        location = ".".join(str(part) for part in first.get("loc", ()))
        raise ValueError(
            "Authored state fails validation at %s: %s" % (location or "state", first.get("msg"))
        ) from None

    prior = None
    try:
        prior = MainModel(**before)
    except Exception:
        prior = None

    if mode == "advance" and prior is not None:
        if prior.compliance_determinations != state.compliance_determinations:
            raise ValueError(
                "Advance may not create or change compliance determinations; issue_compliance_determination "
                "and withdraw_compliance_determination own those operator outcomes."
            )
        if prior.determination_deliveries != state.determination_deliveries:
            raise ValueError(
                "Advance may not write determination delivery markers; export_compliance_determination owns delivery."
            )

    if prior is not None:
        for attribute, label in (
            ("treatment_batch_reports", "Treatment batch report"),
            ("waste_exception_reports", "Waste exception report"),
            ("compliance_determinations", "Compliance determination"),
        ):
            prior_records = getattr(prior, attribute)
            for key, record in prior_records.items():
                current = getattr(state, attribute).get(key)
                if current is None:
                    raise ValueError(
                        "%s %r was already received and cannot be removed or replaced; every received version stays readable."
                        % (label, key)
                    )
                if current.model_dump() != record.model_dump():
                    raise ValueError(
                        "%s %r is an already received version and cannot be edited in place; accepted change is a new version with the next version number."
                        % (label, key)
                    )

    _check_version_chain(
        state.treatment_batch_reports, "treatment_batch_id", "Treatment batch report"
    )
    _check_version_chain(
        state.waste_exception_reports, "exception_report_id", "Waste exception report"
    )
    _check_version_chain(
        state.compliance_determinations, "determination_id", "Compliance determination"
    )

    for record in state.treatment_batch_reports.values():
        first_version = state.treatment_batch_reports.get(
            "%s#1" % record.treatment_batch_id
        )
        if record.version == 1:
            if record.replaces_treatment_batch_id is not None:
                replaced = state.treatment_batch_reports.get(
                    "%s#1" % record.replaces_treatment_batch_id
                )
                if replaced is None:
                    raise ValueError(
                        "Treatment batch report %s version 1 replaces %s, which the state has not received; supply the retired batch or null."
                        % (
                            record.treatment_batch_id,
                            record.replaces_treatment_batch_id,
                        )
                    )
                if replaced.treatment_batch_id == record.treatment_batch_id:
                    raise ValueError(
                        "Treatment batch report %s version 1 cannot replace itself; name a different retired batch or null."
                        % (record.treatment_batch_id,)
                    )
        elif first_version is not None and (
            record.replaces_treatment_batch_id
            != first_version.replaces_treatment_batch_id
        ):
            raise ValueError(
                "Treatment batch report %s version %d must keep replaces_treatment_batch_id %r from version 1, not %r."
                % (
                    record.treatment_batch_id,
                    record.version,
                    first_version.replaces_treatment_batch_id,
                    record.replaces_treatment_batch_id,
                )
            )

    for record in state.compliance_determinations.values():
        key = "%s#%d" % (record.exception_report_id, record.exception_report_version)
        exception_report = state.waste_exception_reports.get(key)
        if record.status == "ISSUED" and exception_report is None:
            raise ValueError(
                "Compliance determination %s version %d cites exception report %s version %d, which the state has not received."
                % (
                    record.determination_id,
                    record.version,
                    record.exception_report_id,
                    record.exception_report_version,
                )
            )
        batch_key = "%s#%d" % (record.treatment_batch_id, record.treatment_batch_version)
        if record.status == "ISSUED" and batch_key not in state.treatment_batch_reports:
            raise ValueError(
                "Compliance determination %s version %d cites treatment batch %s version %d, which the state has not received."
                % (
                    record.determination_id,
                    record.version,
                    record.treatment_batch_id,
                    record.treatment_batch_version,
                )
            )
        if record.determination == "NO_ACTION":
            if record.finding_code is not None or record.corrective_action_due_date is not None:
                raise ValueError(
                    "Compliance determination %s version %d is NO_ACTION and must carry finding_code null and corrective_action_due_date null."
                    % (record.determination_id, record.version)
                )
        elif record.status == "ISSUED" and exception_report is not None:
            expected = FINDING_BY_EXCEPTION[exception_report.exception_type]
            if record.finding_code != expected:
                raise ValueError(
                    "Compliance determination %s version %d answers exception type %s and must carry finding_code %s, not %r; accepted value: %s."
                    % (
                        record.determination_id,
                        record.version,
                        exception_report.exception_type,
                        expected,
                        record.finding_code,
                        expected,
                    )
                )

    for marker in state.determination_deliveries.values():
        key = "%s#%d" % (marker.determination_id, marker.version)
        if key not in state.compliance_determinations:
            raise ValueError(
                "Determination delivery marker %r names a determination version the state does not hold."
                % marker.record_key
            )


# --------------------------------------------------------------------------------------
# Wire serializers
# --------------------------------------------------------------------------------------


def _batch_wire(record: TreatmentBatchReport) -> dict:
    return {
        "treatment_batch_id": record.treatment_batch_id,
        "version": record.version,
        "predecessor_version": record.predecessor_version,
        "replaces_treatment_batch_id": record.replaces_treatment_batch_id,
        "facility_permit_id": record.facility_permit_id,
        "manifest_id": record.manifest_id,
        "manifest_version": record.manifest_version,
        "waste_stream": record.waste_stream,
        "container_count": record.container_count,
        "net_weight_lb": record.net_weight_lb,
        "treatment_method": record.treatment_method,
        "treatment_started_at": record.treatment_started_at,
        "treatment_completed_at": record.treatment_completed_at,
        "treatment_result": record.treatment_result,
        "deviation_code": record.deviation_code,
        "status": record.status,
        "submitted_at": record.submitted_at,
    }


def _exception_wire(record: WasteExceptionReport) -> dict:
    return {
        "exception_report_id": record.exception_report_id,
        "version": record.version,
        "predecessor_version": record.predecessor_version,
        "facility_id": record.facility_id,
        "state_generator_id": record.state_generator_id,
        "pickup_request_id": record.pickup_request_id,
        "pickup_request_version": record.pickup_request_version,
        "manifest_id": record.manifest_id,
        "manifest_version": record.manifest_version,
        "exception_type": record.exception_type,
        "exception_detail": record.exception_detail,
        "container_count_affected": record.container_count_affected,
        "discovered_at": record.discovered_at,
        "status": record.status,
        "submitted_at": record.submitted_at,
    }


def _determination_wire(record: ComplianceDetermination) -> dict:
    return {
        "determination_id": record.determination_id,
        "version": record.version,
        "predecessor_version": record.predecessor_version,
        "facility_id": record.facility_id,
        "state_generator_id": record.state_generator_id,
        "exception_report_id": record.exception_report_id,
        "exception_report_version": record.exception_report_version,
        "treatment_batch_id": record.treatment_batch_id,
        "treatment_batch_version": record.treatment_batch_version,
        "determination": record.determination,
        "finding_code": record.finding_code,
        "corrective_action_due_date": record.corrective_action_due_date,
        "status": record.status,
        "issued_at": record.issued_at,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class BayouEnvironmentalQuality:
    """State environmental quality compliance desk for the Cypress Bend RMW program."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers -------------------------------------------------------------

    def _batch_versions(self, treatment_batch_id: str) -> List[TreatmentBatchReport]:
        versions = [
            record
            for record in self.config.treatment_batch_reports.values()
            if record.treatment_batch_id == treatment_batch_id
        ]
        versions.sort(key=lambda record: record.version)
        return versions

    def _exception_versions(self, exception_report_id: str) -> List[WasteExceptionReport]:
        versions = [
            record
            for record in self.config.waste_exception_reports.values()
            if record.exception_report_id == exception_report_id
        ]
        versions.sort(key=lambda record: record.version)
        return versions

    def _determination_versions(self, determination_id: str) -> List[ComplianceDetermination]:
        versions = [
            record
            for record in self.config.compliance_determinations.values()
            if record.determination_id == determination_id
        ]
        versions.sort(key=lambda record: record.version)
        return versions

    def _allocate_determination_id(self) -> str:
        used = {
            record.determination_id
            for record in self.config.compliance_determinations.values()
        }
        highest = 0
        for business_id in used:
            match = re.fullmatch(r"CD-2026-(\d+)", business_id)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate_number = highest + 1
        while "CD-2026-%04d" % candidate_number in used:
            candidate_number += 1
        return "CD-2026-%04d" % candidate_number

    def _evidence_current(self, record: ComplianceDetermination) -> bool:
        exception_versions = self._exception_versions(record.exception_report_id)
        if not exception_versions:
            return False
        exception_report = exception_versions[-1]
        if exception_report.version != record.exception_report_version:
            return False
        if exception_report.status != "OPEN":
            return False
        batch_versions = self._batch_versions(record.treatment_batch_id)
        if not batch_versions:
            return False
        batch = batch_versions[-1]
        if batch.version != record.treatment_batch_version:
            return False
        if batch.status != "FINAL":
            return False
        if batch.manifest_id != exception_report.manifest_id:
            return False
        if batch.manifest_version != exception_report.manifest_version:
            return False
        if exception_report.container_count_affected > batch.container_count:
            return False
        return True

    # -- inbound handoffs -------------------------------------------------------------

    @tool
    def import_treatment_batch_report(
        self,
        treatment_batch_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_treatment_batch_id: Optional[str],
        facility_permit_id: str,
        manifest_id: str,
        manifest_version: int,
        waste_stream: Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"],
        container_count: int,
        net_weight_lb: float,
        treatment_method: Literal["AUTOCLAVE", "INCINERATION"],
        treatment_started_at: str,
        treatment_completed_at: str,
        treatment_result: Literal["PASS", "FAIL"],
        deviation_code: Optional[
            Literal["TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE"]
        ],
        status: Literal["FINAL", "RETIRED"],
        submitted_at: str,
    ) -> dict:
        """Receive one version of Delta Sterilization Facility's treatment batch report.

        Takes the flat Delta-to-state wire. A first receipt must be version 1 with
        predecessor_version null; a later receipt must be the next version of that same
        treatment_batch_id and name the immediately prior version. An exact duplicate,
        an out-of-order version, or any version after a RETIRED batch is refused without
        writing, and a received version is never edited.

        Args:
            treatment_batch_id: Delta business ID in TB-YYYY-NNNN form.
            version: Version integer starting at 1.
            predecessor_version: Prior version of the same ID, or null on version 1.
            replaces_treatment_batch_id: Retired batch ID this new batch replaces, or null.
            facility_permit_id: Must be TREATMENT-DEL-311.
            manifest_id: Manifest business ID named by Delta, e.g. TM-2026-0032.
            manifest_version: Version of that manifest named by Delta.
            waste_stream: SHARPS, RED_BAG or PHARMACEUTICAL.
            container_count: Non-negative integer containers in the batch.
            net_weight_lb: Decimal pounds to one decimal place, e.g. 84.5.
            treatment_method: AUTOCLAVE or INCINERATION.
            treatment_started_at: ISO 8601 UTC treatment start.
            treatment_completed_at: ISO 8601 UTC treatment completion.
            treatment_result: PASS or FAIL.
            deviation_code: null, TEMP_EXCURSION, CYCLE_ABORT or CONTAINER_DAMAGE.
            status: FINAL or RETIRED.
            submitted_at: ISO 8601 UTC time Delta submitted this version.

        Returns:
            The stored report with all 17 wire keys, or an error envelope whose code is
            duplicate_import, version_conflict, invalid_field, invalid_state or not_found.
        """
        try:
            batch_id = _require_str(treatment_batch_id, "treatment_batch_id")
            batch_version = _require_int(version, "version", 1)
            predecessor = _optional_int(predecessor_version, "predecessor_version", 1)
            replaces = _optional_str(replaces_treatment_batch_id, "replaces_treatment_batch_id")
            permit = _require_str(facility_permit_id, "facility_permit_id")
            if permit != TREATMENT_PERMIT_ID:
                return _refuse(
                    "invalid_field",
                    "facility_permit_id must be %s for this program." % TREATMENT_PERMIT_ID,
                    "facility_permit_id",
                )
            manifest = _require_str(manifest_id, "manifest_id")
            manifest_number = _require_int(manifest_version, "manifest_version", 1)
            stream = _require_choice(waste_stream, "waste_stream", WASTE_STREAMS)
            containers = _require_int(container_count, "container_count", 0)
            weight = _require_weight(net_weight_lb, "net_weight_lb")
            method = _require_choice(treatment_method, "treatment_method", TREATMENT_METHODS)
            started = _require_utc(treatment_started_at, "treatment_started_at")
            completed = _require_utc(treatment_completed_at, "treatment_completed_at")
            outcome = _require_choice(treatment_result, "treatment_result", TREATMENT_RESULTS)
            deviation = _optional_choice(deviation_code, "deviation_code", DEVIATION_CODES)
            batch_status = _require_choice(status, "status", BATCH_STATUSES)
            submitted = _require_utc(submitted_at, "submitted_at")
            clock = _require_clock(self.config.current_time)

            if started >= completed:
                return _refuse(
                    "invalid_field",
                    "treatment_started_at %s must precede treatment_completed_at %s."
                    % (treatment_started_at, treatment_completed_at),
                    "treatment_completed_at",
                )
            if completed > submitted:
                return _refuse(
                    "invalid_field",
                    "treatment_completed_at %s must not follow submitted_at %s."
                    % (treatment_completed_at, submitted_at),
                    "treatment_completed_at",
                )
            if submitted > clock:
                return _refuse(
                    "invalid_field",
                    "submitted_at %s is after the desk clock %s."
                    % (submitted_at, self.config.current_time),
                    "submitted_at",
                )

            existing = self._batch_versions(batch_id)
            if existing:
                if any(record.version == batch_version for record in existing):
                    return _refuse(
                        "duplicate_import",
                        "Treatment batch report %s version %d has already been received."
                        % (batch_id, batch_version),
                        "treatment_batch_id",
                    )
                current = existing[-1]
                expected_next = current.version + 1
                if batch_version != expected_next:
                    return _refuse(
                        "version_conflict",
                        "Treatment batch report %s expects version %d next; version %d cannot be accepted."
                        % (batch_id, expected_next, batch_version),
                        "version",
                    )
                if predecessor != current.version:
                    return _refuse(
                        "version_conflict",
                        "Treatment batch report %s version %d must name predecessor_version %d."
                        % (batch_id, batch_version, current.version),
                        "predecessor_version",
                    )
                if current.status == "RETIRED":
                    return _refuse(
                        "invalid_state",
                        "Treatment batch report %s version %d is RETIRED; no later version can be received for this batch."
                        % (batch_id, current.version),
                        "treatment_batch_id",
                    )
                first_version = existing[0]
                if replaces != first_version.replaces_treatment_batch_id:
                    return _refuse(
                        "invalid_field",
                        "Treatment batch report %s version %d must keep replaces_treatment_batch_id %r from version 1."
                        % (batch_id, batch_version, first_version.replaces_treatment_batch_id),
                        "replaces_treatment_batch_id",
                    )
            else:
                if batch_version != 1:
                    return _refuse(
                        "version_conflict",
                        "First receipt of treatment batch report %s must be version 1, not %d."
                        % (batch_id, batch_version),
                        "version",
                    )
                if predecessor is not None:
                    return _refuse(
                        "version_conflict",
                        "Treatment batch report %s version 1 must carry predecessor_version null."
                        % batch_id,
                        "predecessor_version",
                    )
                if replaces is not None:
                    if replaces == batch_id:
                        return _refuse(
                            "invalid_field",
                            "replaces_treatment_batch_id must name a different retired batch, not %s."
                            % batch_id,
                            "replaces_treatment_batch_id",
                        )
                    replaced_versions = self._batch_versions(replaces)
                    if not replaced_versions:
                        return _refuse(
                            "not_found",
                            "replaces_treatment_batch_id names %s, which the state has not received."
                            % replaces,
                            "replaces_treatment_batch_id",
                        )
                    replaced_current = replaced_versions[-1]
                    if replaced_current.status != "RETIRED":
                        return _refuse(
                            "invalid_state",
                            "Treatment batch report %s version %d is %s; only a RETIRED batch can be replaced."
                            % (replaces, replaced_current.version, replaced_current.status),
                            "replaces_treatment_batch_id",
                        )
                    for other in self.config.treatment_batch_reports.values():
                        if other.replaces_treatment_batch_id == replaces:
                            return _refuse(
                                "invalid_state",
                                "Treatment batch report %s is already replaced by %s."
                                % (replaces, other.treatment_batch_id),
                                "replaces_treatment_batch_id",
                            )
                    if submitted < _parse_utc(replaced_current.submitted_at):
                        return _refuse(
                            "invalid_field",
                            "submitted_at %s precedes the replaced batch %s version %d submitted_at %s."
                            % (
                                submitted_at,
                                replaces,
                                replaced_current.version,
                                replaced_current.submitted_at,
                            ),
                            "submitted_at",
                        )

            record = TreatmentBatchReport(
                record_key="%s#%d" % (batch_id, batch_version),
                treatment_batch_id=batch_id,
                version=batch_version,
                predecessor_version=predecessor,
                replaces_treatment_batch_id=replaces,
                facility_permit_id=permit,
                manifest_id=manifest,
                manifest_version=manifest_number,
                waste_stream=stream,
                container_count=containers,
                net_weight_lb=weight,
                treatment_method=method,
                treatment_started_at=treatment_started_at,
                treatment_completed_at=treatment_completed_at,
                treatment_result=outcome,
                deviation_code=deviation,
                status=batch_status,
                submitted_at=submitted_at,
            )
            candidate = self.config.model_dump()
            candidate["treatment_batch_reports"][record.record_key] = record.model_dump()
            self.config = MainModel(**candidate)
            return _batch_wire(self.config.treatment_batch_reports[record.record_key])
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def import_waste_exception_report(
        self,
        exception_report_id: str,
        version: int,
        predecessor_version: Optional[int],
        facility_id: str,
        state_generator_id: str,
        pickup_request_id: str,
        pickup_request_version: int,
        manifest_id: str,
        manifest_version: int,
        exception_type: Literal[
            "CONTAINER_DAMAGE", "WEIGHT_DISCREPANCY", "SEAL_MISSING", "LATE_PICKUP"
        ],
        exception_detail: str,
        container_count_affected: int,
        discovered_at: str,
        status: Literal["OPEN", "WITHDRAWN"],
        submitted_at: str,
    ) -> dict:
        """Receive one version of Cypress Bend Medical Center's waste exception report.

        Takes the flat hospital-to-state wire. A first receipt must be version 1 with
        predecessor_version null; a later receipt must be the next version of that same
        exception_report_id and name the immediately prior version. Duplicates and any
        version after a WITHDRAWN report are refused without writing. Reports naming
        pickup requests or manifests the desk has never received are accepted, and no
        matching treatment batch is required at import.

        Args:
            exception_report_id: Hospital business ID in ER-YYYY-NNNN form.
            version: Version integer starting at 1.
            predecessor_version: Prior version of the same ID, or null on version 1.
            facility_id: Must be FAC-CBM-01.
            state_generator_id: Must be LAG-0147.
            pickup_request_id: Hospital pickup request ID, stored without validation.
            pickup_request_version: Version of that pickup request.
            manifest_id: Transporter manifest ID named by the hospital.
            manifest_version: Version of that manifest named by the hospital.
            exception_type: CONTAINER_DAMAGE, WEIGHT_DISCREPANCY, SEAL_MISSING or LATE_PICKUP.
            exception_detail: Free-text hospital detail, stored verbatim.
            container_count_affected: Non-negative integer containers affected.
            discovered_at: ISO 8601 UTC discovery time.
            status: OPEN or WITHDRAWN.
            submitted_at: ISO 8601 UTC time the hospital submitted this version.

        Returns:
            The stored report with all 15 wire keys, or an error envelope whose code is
            duplicate_import, version_conflict, invalid_field, invalid_state or not_found.
        """
        try:
            report_id = _require_str(exception_report_id, "exception_report_id")
            report_version = _require_int(version, "version", 1)
            predecessor = _optional_int(predecessor_version, "predecessor_version", 1)
            facility = _require_str(facility_id, "facility_id")
            if facility != FACILITY_ID:
                return _refuse(
                    "invalid_field",
                    "facility_id must be %s for this program." % FACILITY_ID,
                    "facility_id",
                )
            generator = _require_str(state_generator_id, "state_generator_id")
            if generator != STATE_GENERATOR_ID:
                return _refuse(
                    "invalid_field",
                    "state_generator_id must be %s for this program." % STATE_GENERATOR_ID,
                    "state_generator_id",
                )
            request_id = _require_str(pickup_request_id, "pickup_request_id")
            request_version = _require_int(
                pickup_request_version, "pickup_request_version", 1
            )
            manifest = _require_str(manifest_id, "manifest_id")
            manifest_number = _require_int(manifest_version, "manifest_version", 1)
            kind = _require_choice(exception_type, "exception_type", EXCEPTION_TYPES)
            detail = _require_str(exception_detail, "exception_detail")
            affected = _require_int(container_count_affected, "container_count_affected", 0)
            discovered = _require_utc(discovered_at, "discovered_at")
            report_status = _require_choice(status, "status", EXCEPTION_STATUSES)
            submitted = _require_utc(submitted_at, "submitted_at")
            clock = _require_clock(self.config.current_time)

            if discovered > submitted:
                return _refuse(
                    "invalid_field",
                    "discovered_at %s must not follow submitted_at %s."
                    % (discovered_at, submitted_at),
                    "discovered_at",
                )
            if submitted > clock:
                return _refuse(
                    "invalid_field",
                    "submitted_at %s is after the desk clock %s."
                    % (submitted_at, self.config.current_time),
                    "submitted_at",
                )

            existing = self._exception_versions(report_id)
            if existing:
                if any(record.version == report_version for record in existing):
                    return _refuse(
                        "duplicate_import",
                        "Waste exception report %s version %d has already been received."
                        % (report_id, report_version),
                        "exception_report_id",
                    )
                current = existing[-1]
                expected_next = current.version + 1
                if report_version != expected_next:
                    return _refuse(
                        "version_conflict",
                        "Waste exception report %s expects version %d next; version %d cannot be accepted."
                        % (report_id, expected_next, report_version),
                        "version",
                    )
                if predecessor != current.version:
                    return _refuse(
                        "version_conflict",
                        "Waste exception report %s version %d must name predecessor_version %d."
                        % (report_id, report_version, current.version),
                        "predecessor_version",
                    )
                if current.status == "WITHDRAWN":
                    return _refuse(
                        "invalid_state",
                        "Waste exception report %s version %d is WITHDRAWN; no later version can be received for this report."
                        % (report_id, current.version),
                        "exception_report_id",
                    )
            else:
                if report_version != 1:
                    return _refuse(
                        "version_conflict",
                        "First receipt of waste exception report %s must be version 1, not %d."
                        % (report_id, report_version),
                        "version",
                    )
                if predecessor is not None:
                    return _refuse(
                        "version_conflict",
                        "Waste exception report %s version 1 must carry predecessor_version null."
                        % report_id,
                        "predecessor_version",
                    )

            record = WasteExceptionReport(
                record_key="%s#%d" % (report_id, report_version),
                exception_report_id=report_id,
                version=report_version,
                predecessor_version=predecessor,
                facility_id=facility,
                state_generator_id=generator,
                pickup_request_id=request_id,
                pickup_request_version=request_version,
                manifest_id=manifest,
                manifest_version=manifest_number,
                exception_type=kind,
                exception_detail=detail,
                container_count_affected=affected,
                discovered_at=discovered_at,
                status=report_status,
                submitted_at=submitted_at,
            )
            candidate = self.config.model_dump()
            candidate["waste_exception_reports"][record.record_key] = record.model_dump()
            self.config = MainModel(**candidate)
            return _exception_wire(
                self.config.waste_exception_reports[record.record_key]
            )
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _validation_refusal(exc)

    # -- determinations ---------------------------------------------------------------

    @tool
    def issue_compliance_determination(
        self,
        exception_report_id: str,
        exception_report_version: int,
        treatment_batch_id: str,
        treatment_batch_version: int,
        determination: Literal[
            "NO_ACTION", "CORRECTIVE_ACTION_REQUIRED", "NOTICE_OF_VIOLATION"
        ],
        finding_code: Optional[
            Literal[
                "RMW-CONTAINER-INTEGRITY",
                "RMW-WEIGHT-RECORD",
                "RMW-SEAL-CONTROL",
                "RMW-LATE-PICKUP",
            ]
        ],
        corrective_action_due_date: Optional[str],
        determination_id: Optional[str] = None,
    ) -> dict:
        """Issue an ISSUED compliance determination as version 1 or the next version.

        The named exception-report version must be the current received version and OPEN,
        and the named treatment batch version must be the current received version and
        FINAL; both must name the same manifest_id and manifest_version, and the
        exception's container_count_affected must not exceed the batch container_count.
        The hospital exception wire carries no waste_stream, so the relied-on treatment
        batch supplies the stream. NO_ACTION requires both detail fields null; any other
        outcome requires the finding mapped from the exception type and a due date
        strictly after the America/Chicago local date of issued_at. issued_at is the desk
        clock. A WITHDRAWN determination is terminal and needs a new determination_id.
        The new version stays undelivered until export_compliance_determination.

        Args:
            exception_report_id: Received exception report ID from
                list_waste_exception_reports.
            exception_report_version: Exact received version relied on; must be current.
            treatment_batch_id: Received treatment batch ID from
                list_treatment_batch_reports.
            treatment_batch_version: Exact received version relied on; must be current.
            determination: NO_ACTION, CORRECTIVE_ACTION_REQUIRED or NOTICE_OF_VIOLATION.
            finding_code: null for NO_ACTION, otherwise the finding mapped from the
                exception type (e.g. RMW-CONTAINER-INTEGRITY for CONTAINER_DAMAGE).
            corrective_action_due_date: null for NO_ACTION, otherwise YYYY-MM-DD in
                America/Chicago, later than the local date of issued_at.
            determination_id: Existing ID to correct; omit to allocate CD-2026-NNNN.

        Returns:
            The new determination wire (14 keys) on success, or an error envelope whose
            code is not_found, stale_version, invalid_state, invalid_combination or
            invalid_field. Nothing is written on refusal.
        """
        try:
            report_id = _require_str(exception_report_id, "exception_report_id")
            report_version = _require_int(exception_report_version, "exception_report_version", 1)
            batch_id = _require_str(treatment_batch_id, "treatment_batch_id")
            batch_version = _require_int(treatment_batch_version, "treatment_batch_version", 1)
            outcome = _require_choice(determination, "determination", DETERMINATION_OUTCOMES)
            finding = _optional_choice(finding_code, "finding_code", FINDING_CODES)
            due = _optional_date(corrective_action_due_date, "corrective_action_due_date")
            existing_determination_id = _optional_str(determination_id, "determination_id")
            issued_at = _require_clock(self.config.current_time)

            report_versions = self._exception_versions(report_id)
            if not report_versions or report_version > report_versions[-1].version:
                return _refuse(
                    "not_found",
                    "Waste exception report %s version %d has not been received."
                    % (report_id, report_version),
                    "exception_report_version",
                )
            report = report_versions[report_version - 1]
            if report_versions[-1].version != report_version:
                return _refuse(
                    "stale_version",
                    "Waste exception report %s version %d is superseded by version %d; cite the current version."
                    % (report_id, report_version, report_versions[-1].version),
                    "exception_report_version",
                )
            if report.status != "OPEN":
                return _refuse(
                    "invalid_state",
                    "Waste exception report %s version %d is %s; only an OPEN exception report supports a determination."
                    % (report_id, report_version, report.status),
                    "exception_report_version",
                )

            batch_versions = self._batch_versions(batch_id)
            if not batch_versions or batch_version > batch_versions[-1].version:
                return _refuse(
                    "not_found",
                    "Treatment batch report %s version %d has not been received."
                    % (batch_id, batch_version),
                    "treatment_batch_version",
                )
            batch = batch_versions[batch_version - 1]
            if batch_versions[-1].version != batch_version:
                return _refuse(
                    "stale_version",
                    "Treatment batch report %s version %d is superseded by version %d; cite the current version."
                    % (batch_id, batch_version, batch_versions[-1].version),
                    "treatment_batch_version",
                )
            if batch.status != "FINAL":
                return _refuse(
                    "invalid_state",
                    "Treatment batch report %s version %d is %s; only a FINAL batch supports a determination."
                    % (batch_id, batch_version, batch.status),
                    "treatment_batch_version",
                )

            if batch.manifest_id != report.manifest_id or batch.manifest_version != report.manifest_version:
                return _refuse(
                    "invalid_combination",
                    "Waste exception report %s names manifest %s version %d but treatment batch %s names manifest %s version %d; cite the batch that treated the same manifest version."
                    % (
                        report_id,
                        report.manifest_id,
                        report.manifest_version,
                        batch_id,
                        batch.manifest_id,
                        batch.manifest_version,
                    ),
                    "treatment_batch_id",
                )
            if report.container_count_affected > batch.container_count:
                return _refuse(
                    "invalid_combination",
                    "Waste exception report %s affects %d containers but treatment batch %s reports only %d; the affected count cannot exceed the batch container count."
                    % (
                        report_id,
                        report.container_count_affected,
                        batch_id,
                        batch.container_count,
                    ),
                    "exception_report_id",
                )

            if outcome == "NO_ACTION":
                if finding is not None or due is not None:
                    return _refuse(
                        "invalid_combination",
                        "NO_ACTION requires finding_code null and corrective_action_due_date null.",
                        "finding_code" if finding is not None else "corrective_action_due_date",
                    )
            else:
                expected_finding = FINDING_BY_EXCEPTION[report.exception_type]
                if finding != expected_finding:
                    return _refuse(
                        "invalid_combination",
                        "Exception type %s maps to finding_code %s; accepted value: %s."
                        % (report.exception_type, expected_finding, expected_finding),
                        "finding_code",
                    )
                if due is None:
                    return _refuse(
                        "invalid_combination",
                        "%s requires a corrective_action_due_date later than the America/Chicago local date of %s."
                        % (outcome, self.config.current_time),
                        "corrective_action_due_date",
                    )

            latest_evidence = max(
                _parse_utc(report.submitted_at),
                _parse_utc(report.discovered_at),
                _parse_utc(batch.submitted_at),
                _parse_utc(batch.treatment_started_at),
                _parse_utc(batch.treatment_completed_at),
            )
            if issued_at < latest_evidence:
                return _refuse(
                    "invalid_state",
                    "issued_at %s precedes the evidence it relies on (%s); advance the desk clock before issuing."
                    % (self.config.current_time, latest_evidence.isoformat()),
                    "issued_at",
                )
            if due is not None:
                local_issue_date = _local_date(issued_at, self.config.time_zone)
                if due <= local_issue_date:
                    return _refuse(
                        "invalid_combination",
                        "corrective_action_due_date %s must be strictly after the %s local date of issued_at (%s); accepted values start at %s."
                        % (
                            corrective_action_due_date,
                            self.config.time_zone,
                            local_issue_date.isoformat(),
                            (local_issue_date + timedelta(days=1)).isoformat(),
                        ),
                        "corrective_action_due_date",
                    )

            if existing_determination_id is None:
                new_id = self._allocate_determination_id()
                new_version = 1
                predecessor = None
            else:
                determination_versions = self._determination_versions(existing_determination_id)
                if not determination_versions:
                    return _refuse(
                        "not_found",
                        "Compliance determination %s has not been issued." % existing_determination_id,
                        "determination_id",
                    )
                current = determination_versions[-1]
                if current.status == "WITHDRAWN":
                    return _refuse(
                        "invalid_state",
                        "Compliance determination %s version %d is WITHDRAWN and terminal; a new matter requires a new determination_id."
                        % (existing_determination_id, current.version),
                        "determination_id",
                    )
                new_id = existing_determination_id
                new_version = current.version + 1
                predecessor = current.version

            record = ComplianceDetermination(
                record_key="%s#%d" % (new_id, new_version),
                determination_id=new_id,
                version=new_version,
                predecessor_version=predecessor,
                facility_id=report.facility_id,
                state_generator_id=report.state_generator_id,
                exception_report_id=report_id,
                exception_report_version=report_version,
                treatment_batch_id=batch_id,
                treatment_batch_version=batch_version,
                determination=outcome,
                finding_code=finding,
                corrective_action_due_date=corrective_action_due_date,
                status="ISSUED",
                issued_at=self.config.current_time,
            )
            candidate = self.config.model_dump()
            candidate["compliance_determinations"][record.record_key] = record.model_dump()
            self.config = MainModel(**candidate)
            return _determination_wire(
                self.config.compliance_determinations[record.record_key]
            )
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def withdraw_compliance_determination(self, determination_id: str) -> dict:
        """Withdraw the current determination version as a new WITHDRAWN version.

        Requires an existing determination whose current highest version is ISSUED. The
        new version copies the facility, generator, relied-on exception and batch
        versions, outcome, finding and due date unchanged, and stamps issued_at from the
        desk clock. Current peer report state and the due-date rule are not revalidated,
        so withdrawal stays possible after peer amendments, retirement or withdrawal.
        WITHDRAWN is terminal for that determination_id. The new version stays
        undelivered until export_compliance_determination.

        Args:
            determination_id: Existing determination business ID from
                list_compliance_determinations.

        Returns:
            The new WITHDRAWN determination wire (14 keys), or an error envelope whose
            code is not_found or invalid_state. Nothing is written on refusal.
        """
        try:
            det_id = _require_str(determination_id, "determination_id")
            versions = self._determination_versions(det_id)
            if not versions:
                return _refuse(
                    "not_found",
                    "Compliance determination %s has not been issued." % det_id,
                    "determination_id",
                )
            current = versions[-1]
            if current.status == "WITHDRAWN":
                return _refuse(
                    "invalid_state",
                    "Compliance determination %s version %d is already WITHDRAWN and terminal; a new matter requires a new determination_id."
                    % (det_id, current.version),
                    "determination_id",
                )
            record = ComplianceDetermination(
                record_key="%s#%d" % (det_id, current.version + 1),
                determination_id=det_id,
                version=current.version + 1,
                predecessor_version=current.version,
                facility_id=current.facility_id,
                state_generator_id=current.state_generator_id,
                exception_report_id=current.exception_report_id,
                exception_report_version=current.exception_report_version,
                treatment_batch_id=current.treatment_batch_id,
                treatment_batch_version=current.treatment_batch_version,
                determination=current.determination,
                finding_code=current.finding_code,
                corrective_action_due_date=current.corrective_action_due_date,
                status="WITHDRAWN",
                issued_at=self.config.current_time,
            )
            candidate = self.config.model_dump()
            candidate["compliance_determinations"][record.record_key] = record.model_dump()
            self.config = MainModel(**candidate)
            return _determination_wire(
                self.config.compliance_determinations[record.record_key]
            )
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _validation_refusal(exc)

    @tool
    def export_compliance_determination(self, determination_id: str, version: int) -> dict:
        """Export one determination version to Cypress Bend Medical Center.

        This is the only delivery path for a determination. The requested version must
        be the current highest version for that determination_id; superseded versions are
        refused and can never be revived. The first export of a current version records a
        delivery marker and returns the exact state-to-hospital wire; exporting the same
        current version again returns the identical wire without a second delivery.

        Args:
            determination_id: Determination business ID from issue_compliance_determination,
                withdraw_compliance_determination or list_compliance_determinations.
            version: Determination version to export; must be the current highest version.

        Returns:
            The flat determination wire (14 keys, ISSUED or WITHDRAWN), or an error
            envelope whose code is not_found (unknown ID or version) or stale_version
            (version superseded by a later one).
        """
        try:
            det_id = _require_str(determination_id, "determination_id")
            requested_version = _require_int(version, "version", 1)
            versions = self._determination_versions(det_id)
            if not versions:
                return _refuse(
                    "not_found",
                    "Compliance determination %s has not been issued." % det_id,
                    "determination_id",
                )
            record = next(
                (item for item in versions if item.version == requested_version), None
            )
            if record is None:
                return _refuse(
                    "not_found",
                    "Compliance determination %s version %d does not exist."
                    % (det_id, requested_version),
                    "version",
                )
            current = versions[-1]
            if current.version != requested_version:
                return _refuse(
                    "stale_version",
                    "Compliance determination %s version %d is superseded by version %d; only the current version can be exported."
                    % (det_id, requested_version, current.version),
                    "version",
                )
            marker_key = "%s#%d" % (det_id, requested_version)
            if marker_key in self.config.determination_deliveries:
                return _determination_wire(record)
            marker = DeterminationDelivery(
                record_key=marker_key,
                determination_id=det_id,
                version=requested_version,
            )
            candidate = self.config.model_dump()
            candidate["determination_deliveries"][marker_key] = marker.model_dump()
            self.config = MainModel(**candidate)
            return _determination_wire(
                self.config.compliance_determinations[marker_key]
            )
        except _Refusal as refusal:
            return refusal.payload
        except ValidationError as exc:
            return _validation_refusal(exc)

    # -- readback ---------------------------------------------------------------------

    @tool
    def list_treatment_batch_reports(
        self,
        treatment_batch_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received treatment batch report versions with every wire value.

        Read-only audit surface ordered by treatment_batch_id then version. Filter by
        treatment batch ID or by the manifest the batch treated; current_only keeps only
        the highest version per treatment_batch_id. No state is changed.

        Args:
            treatment_batch_id: Optional batch ID; returns all versions of that batch.
            manifest_id: Optional manifest ID; returns versions naming that manifest.
            current_only: True to keep only the highest version per treatment_batch_id.
            limit: Page size 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items (flat 17-key wire objects), total matching versions before pagination,
            limit and offset.
        """
        try:
            batch_filter = _optional_str(treatment_batch_id, "treatment_batch_id")
            manifest_filter = _optional_str(manifest_id, "manifest_id")
            if not isinstance(current_only, bool):
                return _refuse(
                    "invalid_field", "current_only must be a boolean.", "current_only"
                )
            page_limit = _require_int(limit, "limit", 1)
            if page_limit > 200:
                return _refuse("invalid_field", "limit must be at most 200.", "limit")
            page_offset = _require_int(offset, "offset", 0)

            rows = list(self.config.treatment_batch_reports.values())
            if batch_filter is not None:
                rows = [row for row in rows if row.treatment_batch_id == batch_filter]
            if manifest_filter is not None:
                rows = [row for row in rows if row.manifest_id == manifest_filter]
            if current_only:
                latest = {}
                for row in rows:
                    kept = latest.get(row.treatment_batch_id)
                    if kept is None or row.version > kept.version:
                        latest[row.treatment_batch_id] = row
                rows = list(latest.values())
            rows.sort(key=lambda row: (row.treatment_batch_id, row.version))
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            return {
                "items": [_batch_wire(row) for row in page],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_waste_exception_reports(
        self,
        exception_report_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "WITHDRAWN"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received waste exception report versions with every wire value.

        Read-only audit surface ordered by exception_report_id then version. Filter by
        report ID, by the named manifest, or by status; current_only keeps only the
        highest version per exception_report_id. No state is changed.

        Args:
            exception_report_id: Optional report ID; returns all versions of that report.
            manifest_id: Optional manifest ID; returns versions naming that manifest.
            status: Optional OPEN or WITHDRAWN filter.
            current_only: True to keep only the highest version per exception_report_id.
            limit: Page size 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items (flat 15-key wire objects), total matching versions before pagination,
            limit and offset.
        """
        try:
            report_filter = _optional_str(exception_report_id, "exception_report_id")
            manifest_filter = _optional_str(manifest_id, "manifest_id")
            status_filter = _optional_choice(status, "status", EXCEPTION_STATUSES)
            if not isinstance(current_only, bool):
                return _refuse(
                    "invalid_field", "current_only must be a boolean.", "current_only"
                )
            page_limit = _require_int(limit, "limit", 1)
            if page_limit > 200:
                return _refuse("invalid_field", "limit must be at most 200.", "limit")
            page_offset = _require_int(offset, "offset", 0)

            rows = list(self.config.waste_exception_reports.values())
            if report_filter is not None:
                rows = [row for row in rows if row.exception_report_id == report_filter]
            if manifest_filter is not None:
                rows = [row for row in rows if row.manifest_id == manifest_filter]
            if status_filter is not None:
                rows = [row for row in rows if row.status == status_filter]
            if current_only:
                latest = {}
                for row in rows:
                    kept = latest.get(row.exception_report_id)
                    if kept is None or row.version > kept.version:
                        latest[row.exception_report_id] = row
                rows = list(latest.values())
            rows.sort(key=lambda row: (row.exception_report_id, row.version))
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            return {
                "items": [_exception_wire(row) for row in page],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_compliance_determinations(
        self,
        determination_id: Optional[str] = None,
        facility_id: Optional[str] = None,
        status: Optional[Literal["ISSUED", "WITHDRAWN"]] = None,
        exception_report_id: Optional[str] = None,
        treatment_batch_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List determination versions with wire values, evidence_current and exported.

        Read-only audit surface ordered by determination_id then version, with optional
        ID, facility, status, exception-report and treatment-batch filters and
        current_only to keep the highest version per determination_id. evidence_current
        is computed at read time from the received reports; exported reports whether that
        version was delivered. No state is changed.

        Args:
            determination_id: Optional determination ID; returns all its versions.
            facility_id: Optional facility ID filter; FAC-CBM-01 for this program.
            status: Optional ISSUED or WITHDRAWN filter.
            exception_report_id: Optional filter on the named exception report ID.
            treatment_batch_id: Optional filter on the named treatment batch ID.
            current_only: True to keep only the highest version per determination_id.
            limit: Page size 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items of {determination: flat 14-key wire, evidence_current: bool, exported:
            bool}, total matching versions before pagination, limit and offset.
        """
        try:
            det_filter = _optional_str(determination_id, "determination_id")
            facility_filter = _optional_str(facility_id, "facility_id")
            status_filter = _optional_choice(status, "status", DETERMINATION_STATUSES)
            report_filter = _optional_str(exception_report_id, "exception_report_id")
            batch_filter = _optional_str(treatment_batch_id, "treatment_batch_id")
            if not isinstance(current_only, bool):
                return _refuse(
                    "invalid_field", "current_only must be a boolean.", "current_only"
                )
            page_limit = _require_int(limit, "limit", 1)
            if page_limit > 200:
                return _refuse("invalid_field", "limit must be at most 200.", "limit")
            page_offset = _require_int(offset, "offset", 0)

            rows = list(self.config.compliance_determinations.values())
            if det_filter is not None:
                rows = [row for row in rows if row.determination_id == det_filter]
            if facility_filter is not None:
                rows = [row for row in rows if row.facility_id == facility_filter]
            if status_filter is not None:
                rows = [row for row in rows if row.status == status_filter]
            if report_filter is not None:
                rows = [row for row in rows if row.exception_report_id == report_filter]
            if batch_filter is not None:
                rows = [row for row in rows if row.treatment_batch_id == batch_filter]
            if current_only:
                latest = {}
                for row in rows:
                    kept = latest.get(row.determination_id)
                    if kept is None or row.version > kept.version:
                        latest[row.determination_id] = row
                rows = list(latest.values())
            rows.sort(key=lambda row: (row.determination_id, row.version))
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            items = [
                {
                    "determination": _determination_wire(row),
                    "evidence_current": self._evidence_current(row),
                    "exported": row.record_key in self.config.determination_deliveries,
                }
                for row in page
            ]
            return {
                "items": items,
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.payload


TOOL_CLASS = BayouEnvironmentalQuality
