"""Larkspur Family Practice — clinic-side prescription and renewal-response console.

The console owns the prescriber half of the LarkspurRxNetwork loop: it authors and
versions prescriptions for its own pseudonymous patients and answers Larkspur
Community Pharmacy renewal requests with versioned renewal decisions.  It never
dispenses, adjudicates benefits, orders stock or arranges delivery.
"""

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

try:  # pragma: no cover - zoneinfo ships with modern CPython
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------

LOCAL_TIME_ZONE = "America/Indiana/Indianapolis"
PRESCRIBER_ID = "PRS-2207"
PHARMACY_ID = "PHM-014"
OPENING_TIME = "2026-08-03T13:00:00+00:00"

QUANTITY_UNITS = ("tablet", "capsule", "ml", "gram", "patch", "vial")
PRESCRIPTION_STATUSES = ("ACTIVE", "CANCELLED")
PRIORITIES = ("ROUTINE", "URGENT")
RENEWAL_REASONS = (
    "NO_REFILLS_REMAINING",
    "CLARIFY_DIRECTIONS",
    "DOSE_CHANGE_REQUEST",
    "LOST_PRESCRIPTION",
)
REQUEST_STATUSES = ("OPEN", "CANCELLED")
DECISION_OUTCOMES = ("APPROVED", "DENIED", "CHANGE_REQUIRED")

TS_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
_DATE_RE = re.compile(DATE_PATTERN)


# ---------------------------------------------------------------------------
# Small helpers (pure)
# ---------------------------------------------------------------------------


class _Refuse(Exception):
    """Internal control-flow exception carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message}}
        if field is not None:
            self.payload["error"]["field"] = field


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _require_optional_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be a string or null.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if not _is_int(value):
        raise _Refuse("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refuse(
            "INVALID_ARGUMENT",
            f"{field} must be greater than or equal to {minimum}.",
            field,
        )
    return value


def _require_optional_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field, minimum)


def _require_choice(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refuse(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}.",
            field,
        )
    return value


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refuse(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-08-03T14:10:00Z.",
            field,
        )
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refuse(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp such as 2026-08-03T14:10:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refuse(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC designator (Z) or an explicit offset.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refuse("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD format.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refuse("INVALID_DATE", f"{field} is not a real calendar date.", field)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _eastern_local(dt_utc: datetime) -> datetime:
    """US Eastern rules used only when the tz database is unavailable."""
    start = datetime.combine(_nth_sunday(dt_utc.year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(dt_utc.year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    offset = timedelta(hours=-4) if start <= dt_utc < end else timedelta(hours=-5)
    return dt_utc.astimezone(timezone(offset))


def _local_of(dt_utc: datetime, tz_name: str) -> datetime:
    if ZoneInfo is not None:
        try:
            return dt_utc.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
    return _eastern_local(dt_utc)


def _add_year(value: date) -> date:
    try:
        return value.replace(year=value.year + 1)
    except ValueError:
        return value.replace(year=value.year + 1, month=2, day=28)


def _authoring_ts(value, field: str) -> datetime:
    try:
        return _parse_ts(value, field)
    except _Refuse as exc:
        raise ValueError(exc.payload["error"]["message"])


def _authoring_date(value, field: str) -> date:
    try:
        return _parse_date(value, field)
    except _Refuse as exc:
        raise ValueError(exc.payload["error"]["message"])


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "record"
        parts.append(f"{loc}: {err.get('msg', 'invalid value')}")
    return "; ".join(parts)


def _rx_key(rx_id: str, version: int) -> str:
    return f"{rx_id}#{version}"


def _request_key(request_id: str, version: int) -> str:
    return f"{request_id}#{version}"


def _decision_key(request_id: str, request_version: int, decision_version: int) -> str:
    return f"{request_id}#{request_version}#{decision_version}"


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

QuantityUnit = Literal["tablet", "capsule", "ml", "gram", "patch", "vial"]
PrescriptionStatus = Literal["ACTIVE", "CANCELLED"]
Priority = Literal["ROUTINE", "URGENT"]
RenewalReason = Literal[
    "NO_REFILLS_REMAINING",
    "CLARIFY_DIRECTIONS",
    "DOSE_CHANGE_REQUEST",
    "LOST_PRESCRIPTION",
]
RequestStatus = Literal["OPEN", "CANCELLED"]
DecisionOutcome = Literal["APPROVED", "DENIED", "CHANGE_REQUIRED"]


class Patient(BaseModel):
    """Pseudonymous clinic patient roster row; no names or birth dates."""

    patient_id: str = Field(
        default="",
        description="Pseudonymous clinic patient identifier PT-###### used on every prescription and renewal match.",
    )


class Drug(BaseModel):
    """Clinic drug catalog row supplying NDC, display name and default unit."""

    drug_ndc: str = Field(
        default="",
        description="National Drug Code in labeler-product-package form, such as 00093-7180-56.",
    )
    drug_name: str = Field(
        default="",
        description="Catalog display name that every prescription for this NDC must repeat.",
    )
    quantity_unit: QuantityUnit = Field(
        default="tablet",
        description="Catalog quantity unit; one of tablet, capsule, ml, gram, patch, vial.",
    )


class DenialReason(BaseModel):
    """E-prescribing denial code and its plain-language meaning."""

    code: str = Field(default="", description="E-prescribing denial code such as AA or AD.")
    description: str = Field(default="", description="Plain-language meaning of the denial code.")


class Prescription(BaseModel):
    """One clinic-authored prescription version sent to Larkspur Community Pharmacy."""

    prescription_id: str = Field(
        default="",
        description="Business identifier RX-YYYY-NNNNNN, retained across every version.",
    )
    prescription_version: int = Field(
        default=1,
        ge=1,
        description="Version number starting at 1; each correction or cancellation increments by 1.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Prior prescription_version; null only for version 1.",
    )
    patient_id: str = Field(
        default="",
        description="Pseudonymous clinic patient roster ID PT-######.",
    )
    prescriber_id: Literal["PRS-2207"] = Field(
        default="PRS-2207",
        description="Always PRS-2207: this clinic may not sign for another prescriber.",
    )
    pharmacy_id: Literal["PHM-014"] = Field(
        default="PHM-014",
        description="Always PHM-014, the only addressee of clinic prescription handoffs.",
    )
    drug_ndc: str = Field(default="", description="NDC from the clinic drug catalog.")
    drug_name: str = Field(default="", description="Catalog drug name matching drug_ndc.")
    quantity: int = Field(default=1, ge=1, description="Positive integer count in quantity_unit.")
    quantity_unit: QuantityUnit = Field(
        default="tablet",
        description="One of tablet, capsule, ml, gram, patch, vial; must match the catalog row.",
    )
    directions: str = Field(default="", description="Free-text sig such as Take 1 tablet by mouth twice daily with meals.")
    refills_authorized: int = Field(default=0, ge=0, description="Integer greater than or equal to zero.")
    written_date: str = Field(
        default="2026-08-03",
        pattern=DATE_PATTERN,
        description="Local calendar date in America/Indiana/Indianapolis; never later than the current local date.",
    )
    status: PrescriptionStatus = Field(
        default="ACTIVE",
        description="ACTIVE or CANCELLED; a CANCELLED version is terminal.",
    )
    priority: Priority = Field(default="ROUTINE", description="ROUTINE or URGENT.")
    notes: Optional[str] = Field(default=None, description="Free-text note, or null for no note.")

    @model_validator(mode="after")
    def check_version_chain(self):
        if self.prescription_version == 1:
            if self.supersedes_version is not None:
                raise ValueError("prescription_version 1 must have supersedes_version null")
        elif self.supersedes_version != self.prescription_version - 1:
            raise ValueError("supersedes_version must equal prescription_version - 1 for versions above 1")
        return self


class RenewalRequest(BaseModel):
    """A pharmacy-owned renewal-request version stored verbatim after import."""

    renewal_request_id: str = Field(
        default="",
        description="Business identifier RR-YYYY-NNNNNN, retained across versions.",
    )
    renewal_request_version: int = Field(
        default=1,
        ge=1,
        description="Version number starting at 1; later versions increment by 1.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Prior renewal_request_version; null only for version 1.",
    )
    prescription_id: str = Field(default="", description="The clinic prescription business ID cited by the pharmacy.")
    prescription_version: int = Field(default=1, ge=1, description="The exact clinic prescription version cited by the pharmacy.")
    patient_id: str = Field(default="", description="Pseudonymous patient ID cited by the pharmacy.")
    pharmacy_id: str = Field(default="", description="Pharmacy business ID cited by the pharmacy.")
    prescriber_id: str = Field(default="", description="Prescriber business ID cited by the pharmacy.")
    reason: RenewalReason = Field(
        default="NO_REFILLS_REMAINING",
        description="One of NO_REFILLS_REMAINING, CLARIFY_DIRECTIONS, DOSE_CHANGE_REQUEST, LOST_PRESCRIPTION.",
    )
    requested_refills: int = Field(default=0, ge=0, description="Refills the pharmacy asked for; integer greater than or equal to zero.")
    requested_at: str = Field(
        default="",
        pattern=TS_PATTERN,
        description="ISO 8601 UTC timestamp when the pharmacy sent the request.",
    )
    status: RequestStatus = Field(
        default="OPEN",
        description="OPEN or CANCELLED; a CANCELLED request version is terminal and non-reviewable.",
    )
    notes: Optional[str] = Field(default=None, description="Free-text note, or null for no note.")

    @model_validator(mode="after")
    def check_version_chain(self):
        if self.renewal_request_version == 1:
            if self.supersedes_version is not None:
                raise ValueError("renewal_request_version 1 must have supersedes_version null")
        elif self.supersedes_version != self.renewal_request_version - 1:
            raise ValueError("supersedes_version must equal renewal_request_version - 1 for versions above 1")
        return self


class RenewalDecision(BaseModel):
    """A clinic-authored renewal decision version answering one request version."""

    renewal_request_id: str = Field(default="", description="The request business ID being answered.")
    renewal_request_version: int = Field(default=1, ge=1, description="The exact request version being answered.")
    decision_version: int = Field(default=1, ge=1, description="Version number starting at 1 per request version; corrections increment by 1.")
    supersedes_decision_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Prior decision_version; null only for decision version 1.",
    )
    prescription_id: str = Field(default="", description="Must equal the request's cited prescription_id.")
    prescription_version: int = Field(default=1, ge=1, description="Must equal the request's cited prescription_version and be current and ACTIVE.")
    patient_id: str = Field(default="", description="Must match the request and prescription patient.")
    pharmacy_id: Literal["PHM-014"] = Field(default="PHM-014", description="Always PHM-014 and must match the request.")
    prescriber_id: Literal["PRS-2207"] = Field(default="PRS-2207", description="Always PRS-2207 and must match the request.")
    decision: DecisionOutcome = Field(default="APPROVED", description="APPROVED, DENIED or CHANGE_REQUIRED.")
    authorized_refills: int = Field(default=0, ge=0, description="APPROVED: zero or more refills. DENIED or CHANGE_REQUIRED: 0.")
    expires_on: Optional[str] = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="APPROVED: local authorization end date later than the decision date and at most one year after it. Otherwise null.",
    )
    denial_reason: Optional[str] = Field(
        default=None,
        description="APPROVED: null. DENIED or CHANGE_REQUIRED: non-empty free text, optionally a denial code.",
    )
    decided_at: str = Field(default="", pattern=TS_PATTERN, description="ISO 8601 UTC decision timestamp.")

    @model_validator(mode="after")
    def check_payload_rules(self):
        if self.decision_version == 1:
            if self.supersedes_decision_version is not None:
                raise ValueError("decision_version 1 must have supersedes_decision_version null")
        elif self.supersedes_decision_version != self.decision_version - 1:
            raise ValueError("supersedes_decision_version must equal decision_version - 1 for versions above 1")
        if self.decision == "APPROVED":
            if self.expires_on is None:
                raise ValueError("an APPROVED decision requires expires_on")
            if self.denial_reason is not None:
                raise ValueError("denial_reason must be null when decision is APPROVED")
        else:
            if self.authorized_refills != 0:
                raise ValueError("authorized_refills must be 0 for DENIED and CHANGE_REQUIRED decisions")
            if self.expires_on is not None:
                raise ValueError("expires_on must be null for DENIED and CHANGE_REQUIRED decisions")
            if not self.denial_reason:
                raise ValueError("denial_reason is required for DENIED and CHANGE_REQUIRED decisions")
        return self


def _opening_patients() -> Dict[str, Patient]:
    rows = [
        Patient(patient_id="PT-008431"),
        Patient(patient_id="PT-008276"),
        Patient(patient_id="PT-008517"),
    ]
    return {row.patient_id: row for row in rows}


def _opening_drugs() -> Dict[str, Drug]:
    rows = [
        Drug(drug_ndc="00093-7180-56", drug_name="Metformin HCl 500 mg tablet", quantity_unit="tablet"),
        Drug(drug_ndc="00093-7181-56", drug_name="Metformin HCl 1000 mg tablet", quantity_unit="tablet"),
        Drug(drug_ndc="00185-0421-01", drug_name="Lisinopril 10 mg tablet", quantity_unit="tablet"),
    ]
    return {row.drug_ndc: row for row in rows}


def _opening_denial_reasons() -> Dict[str, DenialReason]:
    rows = [
        DenialReason(code="AA", description="Patient unknown to the provider"),
        DenialReason(code="AB", description="Patient never under provider's care"),
        DenialReason(code="AC", description="Patient no longer under provider's care"),
        DenialReason(code="AD", description="Refill requested too soon"),
        DenialReason(code="AE", description="Medication never prescribed for the patient"),
        DenialReason(code="AF", description="Patient should contact provider first"),
        DenialReason(code="AG", description="Fill or refill not appropriate"),
        DenialReason(code="AM", description="Patient needs appointment"),
        DenialReason(code="AN", description="Prescriber not associated with the practice or location"),
    ]
    return {row.code: row for row in rows}


def _opening_prescriptions() -> Dict[str, Prescription]:
    rows = [
        Prescription(
            prescription_id="RX-2026-004182",
            prescription_version=1,
            supersedes_version=None,
            patient_id="PT-008431",
            prescriber_id="PRS-2207",
            pharmacy_id="PHM-014",
            drug_ndc="00093-7180-56",
            drug_name="Metformin HCl 500 mg tablet",
            quantity=60,
            quantity_unit="tablet",
            directions="Take 1 tablet by mouth twice daily with meals",
            refills_authorized=2,
            written_date="2026-08-03",
            status="ACTIVE",
            priority="ROUTINE",
            notes=None,
        ),
        Prescription(
            prescription_id="RX-2026-004101",
            prescription_version=1,
            supersedes_version=None,
            patient_id="PT-008276",
            prescriber_id="PRS-2207",
            pharmacy_id="PHM-014",
            drug_ndc="00093-7180-56",
            drug_name="Metformin HCl 500 mg tablet",
            quantity=60,
            quantity_unit="tablet",
            directions="Take 1 tablet by mouth twice daily with meals",
            refills_authorized=2,
            written_date="2026-07-15",
            status="ACTIVE",
            priority="ROUTINE",
            notes=None,
        ),
        Prescription(
            prescription_id="RX-2026-004101",
            prescription_version=2,
            supersedes_version=1,
            patient_id="PT-008276",
            prescriber_id="PRS-2207",
            pharmacy_id="PHM-014",
            drug_ndc="00093-7180-56",
            drug_name="Metformin HCl 500 mg tablet",
            quantity=60,
            quantity_unit="tablet",
            directions="Take 1 tablet by mouth twice daily with meals",
            refills_authorized=0,
            written_date="2026-07-15",
            status="ACTIVE",
            priority="ROUTINE",
            notes=None,
        ),
    ]
    return {_rx_key(row.prescription_id, row.prescription_version): row for row in rows}


class LarkspurFamilyPracticeState(BaseModel):
    """Complete local state of the Larkspur Family Practice clinic console."""

    current_time: str = Field(
        default=OPENING_TIME,
        pattern=TS_PATTERN,
        description="Current instant in ISO 8601 UTC; the console's only clock.",
    )
    time_zone: str = Field(
        default=LOCAL_TIME_ZONE,
        description="IANA time zone used for every calendar date, fill date and written date.",
    )
    patients: Dict[str, Patient] = Field(
        default_factory=_opening_patients,
        description="Pseudonymous clinic patient roster keyed by patient_id.",
    )
    drugs: Dict[str, Drug] = Field(
        default_factory=_opening_drugs,
        description="Clinic drug catalog keyed by drug_ndc.",
    )
    denial_reasons: Dict[str, DenialReason] = Field(
        default_factory=_opening_denial_reasons,
        description="E-prescribing denial-code catalog keyed by code.",
    )
    prescriptions: Dict[str, Prescription] = Field(
        default_factory=_opening_prescriptions,
        description="Prescription versions keyed by '<prescription_id>#<prescription_version>'.",
    )
    renewal_requests: Dict[str, RenewalRequest] = Field(
        default_factory=dict,
        description="Imported renewal-request versions keyed by '<renewal_request_id>#<renewal_request_version>'.",
    )
    renewal_decisions: Dict[str, RenewalDecision] = Field(
        default_factory=dict,
        description="Emitted renewal-decision versions keyed by '<renewal_request_id>#<renewal_request_version>#<decision_version>'.",
    )


DATABASE_SCHEMA = [
    Patient,
    Drug,
    DenialReason,
    Prescription,
    RenewalRequest,
    RenewalDecision,
    LarkspurFamilyPracticeState,
]


AUTHORING_POLICY = {
    "seed": [
        "/patients",
        "/drugs",
        "/denial_reasons",
        "/prescriptions",
    ],
    "advance": [
        "/renewal_requests",
    ],
    "protected": [
        "/renewal_decisions",
        "/prescriptions/*/prescription_id",
        "/prescriptions/*/prescription_version",
        "/prescriptions/*/supersedes_version",
        "/renewal_requests/*/renewal_request_id",
        "/renewal_requests/*/renewal_request_version",
        "/renewal_requests/*/supersedes_version",
    ],
    "collections": {
        "/patients": {"key": "patient_id"},
        "/drugs": {"key": "drug_ndc"},
        "/denial_reasons": {"key": "code"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate clinic invariants for a seeded or advanced state; never mutates input."""
    patients = after.get("patients") or {}
    drugs = after.get("drugs") or {}
    prescriptions = after.get("prescriptions") or {}
    requests = after.get("renewal_requests") or {}
    decisions = after.get("renewal_decisions") or {}
    tz_name = after.get("time_zone") or LOCAL_TIME_ZONE
    now = _authoring_ts(after.get("current_time") or OPENING_TIME, "current_time")
    today = _local_of(now, tz_name).date()

    if mode == "advance":
        for field_name in ("prescriptions", "renewal_requests", "renewal_decisions"):
            prior_rows = before.get(field_name) or {}
            current_rows = after.get(field_name) or {}
            for key, row in prior_rows.items():
                if key not in current_rows:
                    raise ValueError(
                        f"{field_name}[{key}] was removed; committed records are immutable so send a new version instead."
                    )
                if current_rows[key] != row:
                    raise ValueError(
                        f"{field_name}[{key}] was modified in place; committed records are immutable so send a new version instead."
                    )

    rx_groups: Dict[str, List[dict]] = {}
    for key, row in prescriptions.items():
        rx_id = row.get("prescription_id") or ""
        expected_key = _rx_key(rx_id, row.get("prescription_version"))
        if expected_key != key:
            raise ValueError(
                f"prescriptions[{key}] must be stored under '<prescription_id>#<prescription_version>' (expected {expected_key})."
            )
        rx_groups.setdefault(rx_id, []).append(row)

    for rx_id, rows in rx_groups.items():
        rows.sort(key=lambda item: item.get("prescription_version") or 0)
        for index, row in enumerate(rows, start=1):
            version = row.get("prescription_version")
            if version != index:
                raise ValueError(
                    f"prescription {rx_id} is missing version {index}; versions must run 1..{len(rows)} without gaps."
                )
            expected_supersedes = None if index == 1 else index - 1
            if row.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"prescription {rx_id} version {version} supersedes_version must be {expected_supersedes}."
                )
            if row.get("status") == "CANCELLED" and index != len(rows):
                raise ValueError(
                    f"prescription {rx_id} version {version} is CANCELLED; a cancelled prescription is terminal, so no version after it may exist."
                )
            if row.get("patient_id") not in patients:
                raise ValueError(
                    f"prescription {rx_id} version {version} patient_id {row.get('patient_id')} is not on the clinic roster; use an existing patient_id or seed the roster row."
                )
            drug = drugs.get(row.get("drug_ndc"))
            if drug is None:
                raise ValueError(
                    f"prescription {rx_id} version {version} drug_ndc {row.get('drug_ndc')} is not in the drug catalog."
                )
            if drug.get("drug_name") != row.get("drug_name"):
                raise ValueError(
                    f"prescription {rx_id} version {version} drug_name must be {drug.get('drug_name')} for NDC {row.get('drug_ndc')}."
                )
            if drug.get("quantity_unit") != row.get("quantity_unit"):
                raise ValueError(
                    f"prescription {rx_id} version {version} quantity_unit must be {drug.get('quantity_unit')} for NDC {row.get('drug_ndc')}."
                )
            if row.get("prescriber_id") != PRESCRIBER_ID:
                raise ValueError(
                    f"prescription {rx_id} version {version} prescriber_id must be {PRESCRIBER_ID}."
                )
            if row.get("pharmacy_id") != PHARMACY_ID:
                raise ValueError(
                    f"prescription {rx_id} version {version} pharmacy_id must be {PHARMACY_ID}."
                )
            if (row.get("quantity") or 0) < 1:
                raise ValueError(f"prescription {rx_id} version {version} quantity must be at least 1.")
            if (row.get("refills_authorized") or 0) < 0:
                raise ValueError(
                    f"prescription {rx_id} version {version} refills_authorized must be zero or more."
                )
            written = _authoring_date(
                row.get("written_date"), f"prescription {rx_id} version {version} written_date"
            )
            if written > today:
                raise ValueError(
                    f"prescription {rx_id} version {version} written_date {row.get('written_date')} is after the current local date {today.isoformat()}."
                )

    request_groups: Dict[str, List[dict]] = {}
    for key, row in requests.items():
        request_id = row.get("renewal_request_id") or ""
        expected_key = _request_key(request_id, row.get("renewal_request_version"))
        if expected_key != key:
            raise ValueError(
                f"renewal_requests[{key}] must be stored under '<renewal_request_id>#<renewal_request_version>' (expected {expected_key})."
            )
        request_groups.setdefault(request_id, []).append(row)

    for request_id, rows in request_groups.items():
        rows.sort(key=lambda item: item.get("renewal_request_version") or 0)
        for index, row in enumerate(rows, start=1):
            version = row.get("renewal_request_version")
            if version != index:
                raise ValueError(
                    f"renewal request {request_id} is missing version {index}; versions must run 1..{len(rows)} without gaps."
                )
            expected_supersedes = None if index == 1 else index - 1
            if row.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"renewal request {request_id} version {version} supersedes_version must be {expected_supersedes}."
                )
            if row.get("status") not in REQUEST_STATUSES:
                raise ValueError(
                    f"renewal request {request_id} version {version} status must be one of {', '.join(REQUEST_STATUSES)}."
                )
            if row.get("reason") not in RENEWAL_REASONS:
                raise ValueError(
                    f"renewal request {request_id} version {version} reason must be one of {', '.join(RENEWAL_REASONS)}."
                )
            if (row.get("requested_refills") or 0) < 0:
                raise ValueError(
                    f"renewal request {request_id} version {version} requested_refills must be zero or more."
                )
            if (row.get("prescription_version") or 0) < 1:
                raise ValueError(
                    f"renewal request {request_id} version {version} prescription_version must be at least 1."
                )
            requested_at = _authoring_ts(
                row.get("requested_at"), f"renewal request {request_id} version {version} requested_at"
            )
            if requested_at > now:
                raise ValueError(
                    f"renewal request {request_id} version {version} requested_at {row.get('requested_at')} is after current_time {after.get('current_time')}."
                )
            if row.get("status") == "CANCELLED" and index != len(rows):
                raise ValueError(
                    f"renewal request {request_id} version {version} is CANCELLED; a cancelled request version is terminal, so no version after it may exist."
                )

    decision_groups: Dict[str, List[dict]] = {}
    for key, row in decisions.items():
        request_id = row.get("renewal_request_id") or ""
        request_version = row.get("renewal_request_version")
        expected_key = _decision_key(request_id, request_version, row.get("decision_version"))
        if expected_key != key:
            raise ValueError(
                f"renewal_decisions[{key}] must be stored under '<renewal_request_id>#<renewal_request_version>#<decision_version>' (expected {expected_key})."
            )
        decision_groups.setdefault(_request_key(request_id, request_version), []).append(row)

    for request_key, rows in decision_groups.items():
        rows.sort(key=lambda item: item.get("decision_version") or 0)
        for index, row in enumerate(rows, start=1):
            version = row.get("decision_version")
            if version != index:
                raise ValueError(
                    f"renewal decision {request_key} is missing decision_version {index}; versions must run 1..{len(rows)} without gaps."
                )
            expected_supersedes = None if index == 1 else index - 1
            if row.get("supersedes_decision_version") != expected_supersedes:
                raise ValueError(
                    f"renewal decision {request_key} version {version} supersedes_decision_version must be {expected_supersedes}."
                )
            if row.get("pharmacy_id") != PHARMACY_ID:
                raise ValueError(f"renewal decision {request_key} version {version} pharmacy_id must be {PHARMACY_ID}.")
            if row.get("prescriber_id") != PRESCRIBER_ID:
                raise ValueError(f"renewal decision {request_key} version {version} prescriber_id must be {PRESCRIBER_ID}.")
            decided_at = _authoring_ts(
                row.get("decided_at"), f"renewal decision {request_key} version {version} decided_at"
            )
            if decided_at > now:
                raise ValueError(
                    f"renewal decision {request_key} version {version} decided_at {row.get('decided_at')} is after current_time {after.get('current_time')}."
                )
            request = requests.get(request_key)
            if request is not None:
                requested_at = _authoring_ts(
                    request.get("requested_at"), f"renewal request {request_key} requested_at"
                )
                if decided_at < requested_at:
                    raise ValueError(
                        f"renewal decision {request_key} version {version} decided_at {row.get('decided_at')} is before the request's requested_at {request.get('requested_at')}."
                    )
            outcome = row.get("decision")
            if outcome == "APPROVED":
                if row.get("expires_on") in (None, ""):
                    raise ValueError(
                        f"renewal decision {request_key} version {version} is APPROVED but expires_on is missing; set a local date after the decision date."
                    )
                if row.get("denial_reason") is not None:
                    raise ValueError(
                        f"renewal decision {request_key} version {version} is APPROVED but denial_reason is set; use null or choose DENIED/CHANGE_REQUIRED."
                    )
                expires = _authoring_date(
                    row.get("expires_on"), f"renewal decision {request_key} version {version} expires_on"
                )
                local_decided = _local_of(decided_at, tz_name).date()
                if expires <= local_decided or expires > _add_year(local_decided):
                    raise ValueError(
                        f"renewal decision {request_key} version {version} expires_on {row.get('expires_on')} must be later than {local_decided.isoformat()} and no later than {_add_year(local_decided).isoformat()}."
                    )
            elif outcome in ("DENIED", "CHANGE_REQUIRED"):
                if (row.get("authorized_refills") or 0) != 0:
                    raise ValueError(
                        f"renewal decision {request_key} version {version} is {outcome} but authorized_refills is not 0."
                    )
                if row.get("expires_on") is not None:
                    raise ValueError(
                        f"renewal decision {request_key} version {version} is {outcome} but expires_on is set; use null."
                    )
                if not row.get("denial_reason"):
                    raise ValueError(
                        f"renewal decision {request_key} version {version} is {outcome} but denial_reason is empty; supply a non-empty reason."
                    )
            else:
                raise ValueError(
                    f"renewal decision {request_key} version {version} decision must be one of {', '.join(DECISION_OUTCOMES)}."
                )


# ---------------------------------------------------------------------------
# Wire serializers
# ---------------------------------------------------------------------------


def _prescription_wire(record: Prescription) -> dict:
    return {
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "supersedes_version": record.supersedes_version,
        "patient_id": record.patient_id,
        "prescriber_id": record.prescriber_id,
        "pharmacy_id": record.pharmacy_id,
        "drug_ndc": record.drug_ndc,
        "drug_name": record.drug_name,
        "quantity": record.quantity,
        "quantity_unit": record.quantity_unit,
        "directions": record.directions,
        "refills_authorized": record.refills_authorized,
        "written_date": record.written_date,
        "status": record.status,
        "priority": record.priority,
        "notes": record.notes,
    }


def _request_wire(record: RenewalRequest) -> dict:
    return {
        "renewal_request_id": record.renewal_request_id,
        "renewal_request_version": record.renewal_request_version,
        "supersedes_version": record.supersedes_version,
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "patient_id": record.patient_id,
        "pharmacy_id": record.pharmacy_id,
        "prescriber_id": record.prescriber_id,
        "reason": record.reason,
        "requested_refills": record.requested_refills,
        "requested_at": record.requested_at,
        "status": record.status,
        "notes": record.notes,
    }


def _decision_wire(record: RenewalDecision) -> dict:
    return {
        "renewal_request_id": record.renewal_request_id,
        "renewal_request_version": record.renewal_request_version,
        "decision_version": record.decision_version,
        "supersedes_decision_version": record.supersedes_decision_version,
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "patient_id": record.patient_id,
        "pharmacy_id": record.pharmacy_id,
        "prescriber_id": record.prescriber_id,
        "decision": record.decision,
        "authorized_refills": record.authorized_refills,
        "expires_on": record.expires_on,
        "denial_reason": record.denial_reason,
        "decided_at": record.decided_at,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class LarkspurFamilyPractice:
    """Prescription and renewal-response console for Larkspur Family Practice (PRS-2207)."""

    def __init__(self, config: dict):
        self.config = LarkspurFamilyPracticeState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _local_date(self, moment: datetime) -> date:
        return _local_of(moment, self.config.time_zone).date()

    def _current_prescription(self, prescription_id: str) -> Optional[Prescription]:
        rows = [p for p in self.config.prescriptions.values() if p.prescription_id == prescription_id]
        if not rows:
            return None
        return max(rows, key=lambda row: row.prescription_version)

    def _current_request(self, renewal_request_id: str) -> Optional[RenewalRequest]:
        rows = [
            r
            for r in self.config.renewal_requests.values()
            if r.renewal_request_id == renewal_request_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.renewal_request_version)

    def _current_decision(
        self, renewal_request_id: str, renewal_request_version: int
    ) -> Optional[RenewalDecision]:
        rows = [
            d
            for d in self.config.renewal_decisions.values()
            if d.renewal_request_id == renewal_request_id
            and d.renewal_request_version == renewal_request_version
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.decision_version)

    # -- producing / receiving tools ---------------------------------------

    @tool
    def export_prescription(
        self,
        prescription_id: str,
        prescription_version: int,
        supersedes_version: Optional[int],
        patient_id: str,
        prescriber_id: str,
        pharmacy_id: str,
        drug_ndc: str,
        drug_name: str,
        quantity: int,
        quantity_unit: Literal["tablet", "capsule", "ml", "gram", "patch", "vial"],
        directions: str,
        refills_authorized: int,
        written_date: str,
        status: Literal["ACTIVE", "CANCELLED"],
        priority: Literal["ROUTINE", "URGENT"],
        notes: Optional[str],
    ) -> dict:
        """Create and send one prescription version to Larkspur Community Pharmacy (PHM-014).

        Version 1 uses a new prescription_id with supersedes_version null and status ACTIVE;
        a correction or cancellation is the next consecutive version of an existing
        prescription_id naming the current highest version, and a CANCELLED version is
        terminal. The patient must be on the clinic roster, the drug name and quantity unit
        must match the catalog row for the NDC, quantity must be positive and written_date
        cannot be later than the current local date. Refusals write nothing.

        Args:
            prescription_id: Business identifier RX-YYYY-NNNNNN, reused by every version.
            prescription_version: 1 for a new prescription, otherwise current highest plus 1.
            supersedes_version: Null for version 1; the current highest version for later versions.
            patient_id: Pseudonymous patient ID from list_patients.
            prescriber_id: Must be PRS-2207.
            pharmacy_id: Must be PHM-014.
            drug_ndc: NDC from list_drugs, such as 00093-7180-56.
            drug_name: Must equal the catalog drug_name for drug_ndc.
            quantity: Positive integer count in quantity_unit.
            quantity_unit: One of tablet, capsule, ml, gram, patch, vial; must match the catalog row.
            directions: Free-text sig.
            refills_authorized: Integer greater than or equal to zero.
            written_date: Local calendar date YYYY-MM-DD, not after the current local date.
            status: ACTIVE or CANCELLED.
            priority: ROUTINE or URGENT.
            notes: Free-text note or null.

        Returns:
            The stored prescription wire object, or {"error": {...}} with a code, message and
            field when refused; nothing is stored on refusal.
        """
        try:
            rx_id = _require_str(prescription_id, "prescription_id")
            version = _require_int(prescription_version, "prescription_version", 1)
            supersedes = _require_optional_int(supersedes_version, "supersedes_version", 1)
            patient = _require_str(patient_id, "patient_id")
            prescriber = _require_str(prescriber_id, "prescriber_id")
            pharmacy = _require_str(pharmacy_id, "pharmacy_id")
            ndc = _require_str(drug_ndc, "drug_ndc")
            name = _require_str(drug_name, "drug_name")
            qty = _require_int(quantity, "quantity", 1)
            unit = _require_choice(quantity_unit, "quantity_unit", QUANTITY_UNITS)
            sig = _require_str(directions, "directions")
            refills = _require_int(refills_authorized, "refills_authorized", 0)
            written_raw = _require_str(written_date, "written_date")
            status_value = _require_choice(status, "status", PRESCRIPTION_STATUSES)
            priority_value = _require_choice(priority, "priority", PRIORITIES)
            note = _require_optional_str(notes, "notes")

            candidate = {
                "prescription_id": rx_id,
                "prescription_version": version,
                "supersedes_version": supersedes,
                "patient_id": patient,
                "prescriber_id": prescriber,
                "pharmacy_id": pharmacy,
                "drug_ndc": ndc,
                "drug_name": name,
                "quantity": qty,
                "quantity_unit": unit,
                "directions": sig,
                "refills_authorized": refills,
                "written_date": written_raw,
                "status": status_value,
                "priority": priority_value,
                "notes": note,
            }

            key = _rx_key(rx_id, version)
            existing = self.config.prescriptions.get(key)
            if existing is not None:
                if _prescription_wire(existing) == candidate:
                    raise _Refuse(
                        "DUPLICATE_PRESCRIPTION",
                        f"Prescription {rx_id} version {version} already exists with identical content.",
                        "prescription_version",
                    )
                raise _Refuse(
                    "VERSION_CONFLICT",
                    f"Prescription {rx_id} version {version} already exists with different content; send the next prescription_version instead.",
                    "prescription_version",
                )

            if patient not in self.config.patients:
                raise _Refuse(
                    "UNKNOWN_PATIENT",
                    f"patient_id {patient} is not on the clinic patient roster.",
                    "patient_id",
                )
            if prescriber != PRESCRIBER_ID:
                raise _Refuse(
                    "INVALID_PRESCRIBER",
                    f"prescriber_id must be {PRESCRIBER_ID} for prescriptions authored by this clinic.",
                    "prescriber_id",
                )
            if pharmacy != PHARMACY_ID:
                raise _Refuse(
                    "INVALID_PHARMACY",
                    f"pharmacy_id must be {PHARMACY_ID}, the only addressee of clinic prescription handoffs.",
                    "pharmacy_id",
                )
            drug = self.config.drugs.get(ndc)
            if drug is None:
                raise _Refuse(
                    "UNKNOWN_DRUG",
                    f"drug_ndc {ndc} is not in the clinic drug catalog.",
                    "drug_ndc",
                )
            if drug.drug_name != name:
                raise _Refuse(
                    "DRUG_NAME_MISMATCH",
                    f"drug_name for NDC {ndc} must be {drug.drug_name}.",
                    "drug_name",
                )
            if drug.quantity_unit != unit:
                raise _Refuse(
                    "UNIT_MISMATCH",
                    f"quantity_unit for NDC {ndc} must be {drug.quantity_unit}.",
                    "quantity_unit",
                )
            written = _parse_date(written_raw, "written_date")
            today = self._local_date(self._now())
            if written > today:
                raise _Refuse(
                    "WRITTEN_DATE_IN_FUTURE",
                    f"written_date {written_raw} is later than the current local date {today.isoformat()}.",
                    "written_date",
                )

            current = self._current_prescription(rx_id)
            if version == 1:
                if current is not None:
                    raise _Refuse(
                        "VERSION_CONFLICT",
                        f"prescription_id {rx_id} already exists at version {current.prescription_version}; send version {current.prescription_version + 1} to correct or cancel it.",
                        "prescription_id",
                    )
                if supersedes is not None:
                    raise _Refuse(
                        "VERSION_CONFLICT",
                        "prescription_version 1 must have supersedes_version null.",
                        "supersedes_version",
                    )
                if status_value != "ACTIVE":
                    raise _Refuse(
                        "INVALID_STATUS",
                        "prescription_version 1 must be ACTIVE; a new prescription cannot start as CANCELLED.",
                        "status",
                    )
            else:
                if current is None:
                    raise _Refuse(
                        "UNKNOWN_PRESCRIPTION",
                        f"prescription_id {rx_id} has no earlier version; send version 1 first.",
                        "prescription_id",
                    )
                if current.status == "CANCELLED":
                    raise _Refuse(
                        "PRESCRIPTION_TERMINAL",
                        f"prescription {rx_id} version {current.prescription_version} is CANCELLED; a cancelled prescription is terminal and accepts no later version.",
                        "prescription_id",
                    )
                if version != current.prescription_version + 1:
                    raise _Refuse(
                        "VERSION_CONFLICT",
                        f"prescription_version must be {current.prescription_version + 1}, the current highest version plus one.",
                        "prescription_version",
                    )
                if supersedes != current.prescription_version:
                    raise _Refuse(
                        "VERSION_CONFLICT",
                        f"supersedes_version must be {current.prescription_version}, the current highest version.",
                        "supersedes_version",
                    )

            try:
                record = Prescription(**candidate)
            except ValidationError as exc:
                raise _Refuse("INVALID_ARGUMENT", _validation_message(exc))

            response = _prescription_wire(record)
            self.config.prescriptions[key] = record
            return response
        except _Refuse as exc:
            return exc.payload

    @tool
    def import_renewal_request(
        self,
        renewal_request_id: str,
        renewal_request_version: int,
        supersedes_version: Optional[int],
        prescription_id: str,
        prescription_version: int,
        patient_id: str,
        pharmacy_id: str,
        prescriber_id: str,
        reason: Literal[
            "NO_REFILLS_REMAINING",
            "CLARIFY_DIRECTIONS",
            "DOSE_CHANGE_REQUEST",
            "LOST_PRESCRIPTION",
        ],
        requested_refills: int,
        requested_at: str,
        status: Literal["OPEN", "CANCELLED"],
        notes: Optional[str],
    ) -> dict:
        """Receive one Larkspur Community Pharmacy renewal-request version verbatim.

        Version 1 carries supersedes_version null; each later version is the current highest
        plus one and names it, and a CANCELLED version is terminal so no later version for the
        same renewal_request_id is accepted. requested_at must not be later than current_time.
        Cited prescription, patient, prescriber and pharmacy references are stored as sent and
        are only checked when a decision is exported.

        Args:
            renewal_request_id: Business identifier RR-YYYY-NNNNNN, retained across versions.
            renewal_request_version: 1 for a new request, otherwise current highest plus 1.
            supersedes_version: Null for version 1; the current highest version for later versions.
            prescription_id: Clinic prescription business ID cited by the pharmacy.
            prescription_version: Exact clinic prescription version cited by the pharmacy.
            patient_id: Pseudonymous patient ID cited by the pharmacy.
            pharmacy_id: Pharmacy business ID cited by the pharmacy.
            prescriber_id: Prescriber business ID cited by the pharmacy.
            reason: NO_REFILLS_REMAINING, CLARIFY_DIRECTIONS, DOSE_CHANGE_REQUEST or LOST_PRESCRIPTION.
            requested_refills: Refills the pharmacy asked for; zero or more.
            requested_at: ISO 8601 UTC timestamp of the pharmacy request.
            status: OPEN or CANCELLED.
            notes: Free-text note or null.

        Returns:
            The stored renewal-request wire object, or {"error": {...}} with a code, message and
            field when the version is a duplicate or breaks the version chain.
        """
        try:
            request_id = _require_str(renewal_request_id, "renewal_request_id")
            version = _require_int(renewal_request_version, "renewal_request_version", 1)
            supersedes = _require_optional_int(supersedes_version, "supersedes_version", 1)
            rx_id = _require_str(prescription_id, "prescription_id")
            rx_version = _require_int(prescription_version, "prescription_version", 1)
            patient = _require_str(patient_id, "patient_id")
            pharmacy = _require_str(pharmacy_id, "pharmacy_id")
            prescriber = _require_str(prescriber_id, "prescriber_id")
            reason_value = _require_choice(reason, "reason", RENEWAL_REASONS)
            refills = _require_int(requested_refills, "requested_refills", 0)
            requested_raw = _require_str(requested_at, "requested_at")
            requested_moment = _parse_ts(requested_raw, "requested_at")
            status_value = _require_choice(status, "status", REQUEST_STATUSES)
            note = _require_optional_str(notes, "notes")

            candidate = {
                "renewal_request_id": request_id,
                "renewal_request_version": version,
                "supersedes_version": supersedes,
                "prescription_id": rx_id,
                "prescription_version": rx_version,
                "patient_id": patient,
                "pharmacy_id": pharmacy,
                "prescriber_id": prescriber,
                "reason": reason_value,
                "requested_refills": refills,
                "requested_at": requested_raw,
                "status": status_value,
                "notes": note,
            }

            key = _request_key(request_id, version)
            existing = self.config.renewal_requests.get(key)
            if existing is not None:
                if _request_wire(existing) == candidate:
                    raise _Refuse(
                        "DUPLICATE_IMPORT",
                        f"Renewal request {request_id} version {version} already exists with identical content.",
                        "renewal_request_version",
                    )
                raise _Refuse(
                    "VERSION_CONFLICT",
                    f"Renewal request {request_id} version {version} already exists with different content; the pharmacy must send the next version.",
                    "renewal_request_version",
                )

            if requested_moment > self._now():
                raise _Refuse(
                    "INVALID_REQUESTED_AT",
                    f"requested_at {requested_raw} is later than current_time {self.config.current_time}.",
                    "requested_at",
                )

            current = self._current_request(request_id)
            if version == 1:
                if current is not None:
                    raise _Refuse(
                        "VERSION_CONFLICT",
                        f"renewal_request_id {request_id} already exists at version {current.renewal_request_version}; the pharmacy must send version {current.renewal_request_version + 1} instead.",
                        "renewal_request_id",
                    )
                if supersedes is not None:
                    raise _Refuse(
                        "VERSION_CONFLICT",
                        "renewal_request_version 1 must have supersedes_version null.",
                        "supersedes_version",
                    )
            else:
                if current is None:
                    raise _Refuse(
                        "UNKNOWN_RENEWAL_REQUEST",
                        f"renewal_request_id {request_id} has no earlier version; version 1 must be imported first.",
                        "renewal_request_id",
                    )
                if current.status == "CANCELLED":
                    raise _Refuse(
                        "REQUEST_TERMINAL",
                        f"renewal request {request_id} version {current.renewal_request_version} is CANCELLED; a cancelled request version is terminal and no later version is accepted.",
                        "renewal_request_id",
                    )
                if version != current.renewal_request_version + 1:
                    raise _Refuse(
                        "VERSION_CONFLICT",
                        f"renewal_request_version must be {current.renewal_request_version + 1}, the current highest version plus one.",
                        "renewal_request_version",
                    )
                if supersedes != current.renewal_request_version:
                    raise _Refuse(
                        "VERSION_CONFLICT",
                        f"supersedes_version must be {current.renewal_request_version}, the current highest version.",
                        "supersedes_version",
                    )

            try:
                record = RenewalRequest(**candidate)
            except ValidationError as exc:
                raise _Refuse("INVALID_ARGUMENT", _validation_message(exc))

            response = _request_wire(record)
            self.config.renewal_requests[key] = record
            return response
        except _Refuse as exc:
            return exc.payload

    @tool
    def export_renewal_decision(
        self,
        renewal_request_id: str,
        renewal_request_version: int,
        decision_version: int,
        supersedes_decision_version: Optional[int],
        prescription_id: str,
        prescription_version: int,
        patient_id: str,
        pharmacy_id: str,
        prescriber_id: str,
        decision: Literal["APPROVED", "DENIED", "CHANGE_REQUIRED"],
        authorized_refills: int,
        expires_on: Optional[str],
        denial_reason: Optional[str],
        decided_at: str,
    ) -> dict:
        """Answer one current OPEN renewal request with a versioned renewal decision.

        The cited prescription_id and prescription_version must equal the request's cited
        values and must still be the clinic's current ACTIVE version; patient, pharmacy
        PHM-014 and prescriber PRS-2207 must match, and the request version must be the
        current highest and OPEN. decided_at must fall between the request's requested_at
        (or the superseded decision's decided_at for a correction) and current_time.
        APPROVED needs authorized_refills and an expires_on later than the decision's local
        date and no later than one year after it; DENIED and CHANGE_REQUIRED need
        authorized_refills 0, expires_on null and a non-empty denial_reason.

        Args:
            renewal_request_id: Request business ID being answered.
            renewal_request_version: Current highest version of that request; must be OPEN.
            decision_version: 1 for the first decision on that request version, otherwise current highest plus 1.
            supersedes_decision_version: Null for decision_version 1; otherwise the prior decision_version.
            prescription_id: Must equal the request's cited prescription_id.
            prescription_version: Must equal the request's cited version and be current and ACTIVE.
            patient_id: Must match the request and the prescription.
            pharmacy_id: Must be PHM-014 and match the request.
            prescriber_id: Must be PRS-2207 and match the request.
            decision: APPROVED, DENIED or CHANGE_REQUIRED.
            authorized_refills: Zero or more for APPROVED; 0 for DENIED and CHANGE_REQUIRED.
            expires_on: APPROVED local date YYYY-MM-DD; null for DENIED and CHANGE_REQUIRED.
            denial_reason: Null for APPROVED; non-empty free text (optionally a code) otherwise.
            decided_at: ISO 8601 UTC decision timestamp.

        Returns:
            The stored renewal-decision wire object, or {"error": {...}} with a code, message
            and field when the request, prescription or payload is not answerable.
        """
        try:
            request_id = _require_str(renewal_request_id, "renewal_request_id")
            request_version = _require_int(renewal_request_version, "renewal_request_version", 1)
            version = _require_int(decision_version, "decision_version", 1)
            supersedes = _require_optional_int(
                supersedes_decision_version, "supersedes_decision_version", 1
            )
            rx_id = _require_str(prescription_id, "prescription_id")
            rx_version = _require_int(prescription_version, "prescription_version", 1)
            patient = _require_str(patient_id, "patient_id")
            pharmacy = _require_str(pharmacy_id, "pharmacy_id")
            prescriber = _require_str(prescriber_id, "prescriber_id")
            outcome = _require_choice(decision, "decision", DECISION_OUTCOMES)
            refills = _require_int(authorized_refills, "authorized_refills", 0)
            expires_raw = _require_optional_str(expires_on, "expires_on")
            denial = _require_optional_str(denial_reason, "denial_reason")
            decided_raw = _require_str(decided_at, "decided_at")
            decided_moment = _parse_ts(decided_raw, "decided_at")

            candidate = {
                "renewal_request_id": request_id,
                "renewal_request_version": request_version,
                "decision_version": version,
                "supersedes_decision_version": supersedes,
                "prescription_id": rx_id,
                "prescription_version": rx_version,
                "patient_id": patient,
                "pharmacy_id": pharmacy,
                "prescriber_id": prescriber,
                "decision": outcome,
                "authorized_refills": refills,
                "expires_on": expires_raw,
                "denial_reason": denial,
                "decided_at": decided_raw,
            }

            key = _decision_key(request_id, request_version, version)
            existing = self.config.renewal_decisions.get(key)
            if existing is not None:
                if _decision_wire(existing) == candidate:
                    raise _Refuse(
                        "DUPLICATE_DECISION",
                        f"Renewal decision {request_id} version {request_version} decision_version {version} already exists with identical content.",
                        "decision_version",
                    )
                raise _Refuse(
                    "DECISION_VERSION_CONFLICT",
                    f"Renewal decision {request_id} version {request_version} decision_version {version} already exists with different content; send the next decision_version instead.",
                    "decision_version",
                )

            request = self.config.renewal_requests.get(_request_key(request_id, request_version))
            if request is None:
                raise _Refuse(
                    "UNKNOWN_RENEWAL_REQUEST",
                    f"Renewal request {request_id} version {request_version} has not been imported.",
                    "renewal_request_version",
                )
            current_request = self._current_request(request_id)
            if (
                current_request is not None
                and current_request.renewal_request_version != request_version
            ):
                raise _Refuse(
                    "STALE_RENEWAL_REQUEST",
                    f"Renewal request {request_id} version {request_version} is superseded by version {current_request.renewal_request_version}; answer the current version.",
                    "renewal_request_version",
                )
            if request.status != "OPEN":
                raise _Refuse(
                    "REQUEST_CANCELLED",
                    f"Renewal request {request_id} version {request_version} is CANCELLED and is not reviewable.",
                    "renewal_request_version",
                )

            if rx_id != request.prescription_id or rx_version != request.prescription_version:
                raise _Refuse(
                    "IDENTITY_MISMATCH",
                    f"This request cites prescription {request.prescription_id} version {request.prescription_version}; a decision must cite that exact prescription version.",
                    "prescription_version",
                )
            if pharmacy != PHARMACY_ID or request.pharmacy_id != PHARMACY_ID:
                raise _Refuse(
                    "IDENTITY_MISMATCH",
                    f"pharmacy_id must be {PHARMACY_ID} and match the request's cited pharmacy {request.pharmacy_id}.",
                    "pharmacy_id",
                )
            if prescriber != PRESCRIBER_ID or request.prescriber_id != PRESCRIBER_ID:
                raise _Refuse(
                    "IDENTITY_MISMATCH",
                    f"prescriber_id must be {PRESCRIBER_ID} and match the request's cited prescriber {request.prescriber_id}.",
                    "prescriber_id",
                )
            if patient != request.patient_id:
                raise _Refuse(
                    "IDENTITY_MISMATCH",
                    f"patient_id must match the request's cited patient {request.patient_id}.",
                    "patient_id",
                )
            if patient not in self.config.patients:
                raise _Refuse(
                    "UNKNOWN_PATIENT",
                    f"patient_id {patient} is not on the clinic patient roster.",
                    "patient_id",
                )

            prescription = self.config.prescriptions.get(_rx_key(rx_id, rx_version))
            if prescription is None:
                raise _Refuse(
                    "UNKNOWN_PRESCRIPTION",
                    f"The clinic never issued prescription {rx_id} version {rx_version}.",
                    "prescription_version",
                )
            current_prescription = self._current_prescription(rx_id)
            if (
                current_prescription is not None
                and current_prescription.prescription_version != rx_version
            ):
                raise _Refuse(
                    "PRESCRIPTION_SUPERSEDED",
                    f"prescription {rx_id} version {rx_version} is superseded by version {current_prescription.prescription_version}; a decision on it would be inapplicable.",
                    "prescription_version",
                )
            if prescription.status != "ACTIVE":
                raise _Refuse(
                    "PRESCRIPTION_CANCELLED",
                    f"prescription {rx_id} version {rx_version} is CANCELLED and cannot support a renewal decision.",
                    "prescription_version",
                )
            if prescription.patient_id != patient:
                raise _Refuse(
                    "IDENTITY_MISMATCH",
                    f"prescription {rx_id} version {rx_version} belongs to patient {prescription.patient_id}, not {patient}.",
                    "patient_id",
                )

            current_decision = self._current_decision(request_id, request_version)
            if version == 1:
                if current_decision is not None:
                    raise _Refuse(
                        "DECISION_VERSION_CONFLICT",
                        f"A decision already exists for renewal request {request_id} version {request_version} at decision_version {current_decision.decision_version}; send decision_version {current_decision.decision_version + 1} to correct it.",
                        "decision_version",
                    )
                if supersedes is not None:
                    raise _Refuse(
                        "DECISION_VERSION_CONFLICT",
                        "decision_version 1 must have supersedes_decision_version null.",
                        "supersedes_decision_version",
                    )
            else:
                if current_decision is None:
                    raise _Refuse(
                        "UNKNOWN_DECISION",
                        f"No earlier decision exists for renewal request {request_id} version {request_version}; decision_version 1 must be sent first.",
                        "decision_version",
                    )
                if version != current_decision.decision_version + 1:
                    raise _Refuse(
                        "DECISION_VERSION_CONFLICT",
                        f"decision_version must be {current_decision.decision_version + 1}, the current highest version plus one.",
                        "decision_version",
                    )
                if supersedes != current_decision.decision_version:
                    raise _Refuse(
                        "DECISION_VERSION_CONFLICT",
                        f"supersedes_decision_version must be {current_decision.decision_version}.",
                        "supersedes_decision_version",
                    )

            now = self._now()
            if decided_moment > now:
                raise _Refuse(
                    "INVALID_DECIDED_AT",
                    f"decided_at {decided_raw} is later than current_time {self.config.current_time}.",
                    "decided_at",
                )
            requested_moment = _parse_ts(request.requested_at, "requested_at")
            if decided_moment < requested_moment:
                raise _Refuse(
                    "INVALID_DECIDED_AT",
                    f"decided_at {decided_raw} is earlier than the request's requested_at {request.requested_at}.",
                    "decided_at",
                )
            if current_decision is not None:
                prior_moment = _parse_ts(current_decision.decided_at, "decided_at")
                if decided_moment < prior_moment:
                    raise _Refuse(
                        "INVALID_DECIDED_AT",
                        f"decided_at {decided_raw} is earlier than the superseded decision's decided_at {current_decision.decided_at}.",
                        "decided_at",
                    )

            local_decided = self._local_date(decided_moment)
            if outcome == "APPROVED":
                if expires_raw is None:
                    raise _Refuse(
                        "INVALID_EXPIRES_ON",
                        "An APPROVED decision requires expires_on.",
                        "expires_on",
                    )
                if denial is not None:
                    raise _Refuse(
                        "INVALID_DENIAL_REASON",
                        "denial_reason must be null when decision is APPROVED.",
                        "denial_reason",
                    )
                expires = _parse_date(expires_raw, "expires_on")
                if expires <= local_decided:
                    raise _Refuse(
                        "INVALID_EXPIRES_ON",
                        f"expires_on {expires_raw} must be later than the local decision date {local_decided.isoformat()}.",
                        "expires_on",
                    )
                latest = _add_year(local_decided)
                if expires > latest:
                    raise _Refuse(
                        "INVALID_EXPIRES_ON",
                        f"expires_on {expires_raw} must be no more than one year after the local decision date {local_decided.isoformat()} (latest {latest.isoformat()}).",
                        "expires_on",
                    )
            else:
                if refills != 0:
                    raise _Refuse(
                        "INVALID_REFILLS",
                        f"authorized_refills must be 0 when decision is {outcome}.",
                        "authorized_refills",
                    )
                if expires_raw is not None:
                    raise _Refuse(
                        "INVALID_EXPIRES_ON",
                        f"expires_on must be null when decision is {outcome}.",
                        "expires_on",
                    )
                if denial is None or not denial.strip():
                    raise _Refuse(
                        "INVALID_DENIAL_REASON",
                        f"denial_reason is required when decision is {outcome}; use a code from list_denial_reasons, a description, or both.",
                        "denial_reason",
                    )

            try:
                record = RenewalDecision(**candidate)
            except ValidationError as exc:
                raise _Refuse("INVALID_ARGUMENT", _validation_message(exc))

            response = _decision_wire(record)
            self.config.renewal_decisions[key] = record
            return response
        except _Refuse as exc:
            return exc.payload

    # -- read tools ---------------------------------------------------------

    @tool
    def list_prescriptions(
        self,
        prescription_id: Optional[str] = None,
        prescription_version: Optional[int] = None,
        patient_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "CANCELLED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List clinic prescription versions with every wire field, including superseded and cancelled ones.

        Filters combine. current_only true keeps only the highest prescription_version per
        prescription_id among the matched rows. prescription_version requires prescription_id.

        Args:
            prescription_id: Filter to one prescription business ID.
            prescription_version: Requires prescription_id; filter to that exact version.
            patient_id: Filter by pseudonymous patient ID.
            status: Filter by ACTIVE or CANCELLED.
            current_only: When true, return only the highest version of each prescription_id.

        Returns:
            {"items": [...], "count": n} where each item is a prescription wire object ordered
            by prescription_id then version, or {"error": {...}} for an invalid filter.
        """
        try:
            if not isinstance(current_only, bool):
                raise _Refuse("INVALID_FILTER", "current_only must be a boolean.", "current_only")
            if prescription_id is not None and not isinstance(prescription_id, str):
                raise _Refuse("INVALID_FILTER", "prescription_id must be a string.", "prescription_id")
            if patient_id is not None and not isinstance(patient_id, str):
                raise _Refuse("INVALID_FILTER", "patient_id must be a string.", "patient_id")
            if status is not None and status not in PRESCRIPTION_STATUSES:
                raise _Refuse(
                    "INVALID_FILTER",
                    "status must be ACTIVE or CANCELLED.",
                    "status",
                )
            if prescription_version is not None:
                if not _is_int(prescription_version) or prescription_version < 1:
                    raise _Refuse(
                        "INVALID_FILTER",
                        "prescription_version must be an integer of at least 1.",
                        "prescription_version",
                    )
                if prescription_id is None:
                    raise _Refuse(
                        "INVALID_FILTER",
                        "prescription_version requires prescription_id.",
                        "prescription_id",
                    )

            rows: List[Prescription] = list(self.config.prescriptions.values())
            if prescription_id is not None:
                rows = [row for row in rows if row.prescription_id == prescription_id]
            if prescription_version is not None:
                rows = [row for row in rows if row.prescription_version == prescription_version]
            if patient_id is not None:
                rows = [row for row in rows if row.patient_id == patient_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            if current_only:
                highest: Dict[str, int] = {}
                for row in rows:
                    known = highest.get(row.prescription_id)
                    if known is None or row.prescription_version > known:
                        highest[row.prescription_id] = row.prescription_version
                rows = [row for row in rows if row.prescription_version == highest[row.prescription_id]]
            rows.sort(key=lambda row: (row.prescription_id, row.prescription_version))
            return {"items": [_prescription_wire(row) for row in rows], "count": len(rows)}
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_renewal_requests(
        self,
        renewal_request_id: Optional[str] = None,
        prescription_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "CANCELLED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported pharmacy renewal-request versions with every received wire field.

        Filters combine. current_only true keeps only the highest renewal_request_version per
        renewal_request_id among the matched rows. A CANCELLED current version is terminal and
        non-reviewable but stays readable.

        Args:
            renewal_request_id: Filter to one renewal request business ID.
            prescription_id: Filter by the cited prescription business ID.
            patient_id: Filter by the cited pseudonymous patient ID.
            status: Filter by OPEN or CANCELLED.
            current_only: When true, return only the highest version of each renewal_request_id.

        Returns:
            {"items": [...], "count": n} where each item is a renewal-request wire object ordered
            by renewal_request_id then version, or {"error": {...}} for an invalid filter.
        """
        try:
            if not isinstance(current_only, bool):
                raise _Refuse("INVALID_FILTER", "current_only must be a boolean.", "current_only")
            if renewal_request_id is not None and not isinstance(renewal_request_id, str):
                raise _Refuse(
                    "INVALID_FILTER", "renewal_request_id must be a string.", "renewal_request_id"
                )
            if prescription_id is not None and not isinstance(prescription_id, str):
                raise _Refuse("INVALID_FILTER", "prescription_id must be a string.", "prescription_id")
            if patient_id is not None and not isinstance(patient_id, str):
                raise _Refuse("INVALID_FILTER", "patient_id must be a string.", "patient_id")
            if status is not None and status not in REQUEST_STATUSES:
                raise _Refuse("INVALID_FILTER", "status must be OPEN or CANCELLED.", "status")

            rows: List[RenewalRequest] = list(self.config.renewal_requests.values())
            if renewal_request_id is not None:
                rows = [row for row in rows if row.renewal_request_id == renewal_request_id]
            if prescription_id is not None:
                rows = [row for row in rows if row.prescription_id == prescription_id]
            if patient_id is not None:
                rows = [row for row in rows if row.patient_id == patient_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            if current_only:
                highest: Dict[str, int] = {}
                for row in rows:
                    known = highest.get(row.renewal_request_id)
                    if known is None or row.renewal_request_version > known:
                        highest[row.renewal_request_id] = row.renewal_request_version
                rows = [
                    row
                    for row in rows
                    if row.renewal_request_version == highest[row.renewal_request_id]
                ]
            rows.sort(key=lambda row: (row.renewal_request_id, row.renewal_request_version))
            return {"items": [_request_wire(row) for row in rows], "count": len(rows)}
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_renewal_decisions(
        self,
        renewal_request_id: Optional[str] = None,
        renewal_request_version: Optional[int] = None,
        prescription_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List renewal-decision versions, including superseded corrections, with every wire field.

        Filters combine. current_only true keeps only the highest decision_version for each
        renewal_request_id plus renewal_request_version among the matched rows.
        renewal_request_version requires renewal_request_id. A decision stays readable after
        its cited prescription version is superseded or cancelled, though it then has no effect.

        Args:
            renewal_request_id: Filter by the answered request business ID.
            renewal_request_version: Requires renewal_request_id; filter to that exact request version.
            prescription_id: Filter by the cited prescription business ID.
            current_only: When true, return only the highest decision_version per request version.

        Returns:
            {"items": [...], "count": n} where each item is a renewal-decision wire object ordered
            by request, request version then decision version, or {"error": {...}} for an invalid filter.
        """
        try:
            if not isinstance(current_only, bool):
                raise _Refuse("INVALID_FILTER", "current_only must be a boolean.", "current_only")
            if renewal_request_id is not None and not isinstance(renewal_request_id, str):
                raise _Refuse(
                    "INVALID_FILTER", "renewal_request_id must be a string.", "renewal_request_id"
                )
            if prescription_id is not None and not isinstance(prescription_id, str):
                raise _Refuse("INVALID_FILTER", "prescription_id must be a string.", "prescription_id")
            if renewal_request_version is not None:
                if not _is_int(renewal_request_version) or renewal_request_version < 1:
                    raise _Refuse(
                        "INVALID_FILTER",
                        "renewal_request_version must be an integer of at least 1.",
                        "renewal_request_version",
                    )
                if renewal_request_id is None:
                    raise _Refuse(
                        "INVALID_FILTER",
                        "renewal_request_version requires renewal_request_id.",
                        "renewal_request_id",
                    )

            rows: List[RenewalDecision] = list(self.config.renewal_decisions.values())
            if renewal_request_id is not None:
                rows = [row for row in rows if row.renewal_request_id == renewal_request_id]
            if renewal_request_version is not None:
                rows = [
                    row for row in rows if row.renewal_request_version == renewal_request_version
                ]
            if prescription_id is not None:
                rows = [row for row in rows if row.prescription_id == prescription_id]
            if current_only:
                highest: Dict[str, int] = {}
                for row in rows:
                    group = _request_key(row.renewal_request_id, row.renewal_request_version)
                    known = highest.get(group)
                    if known is None or row.decision_version > known:
                        highest[group] = row.decision_version
                rows = [
                    row
                    for row in rows
                    if row.decision_version
                    == highest[_request_key(row.renewal_request_id, row.renewal_request_version)]
                ]
            rows.sort(
                key=lambda row: (
                    row.renewal_request_id,
                    row.renewal_request_version,
                    row.decision_version,
                )
            )
            return {"items": [_decision_wire(row) for row in rows], "count": len(rows)}
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_patients(self, patient_id: Optional[str] = None) -> dict:
        """List clinic pseudonymous patient IDs accepted by export_prescription.

        Args:
            patient_id: Filter to one pseudonymous patient ID.

        Returns:
            {"items": [{"patient_id": ...}], "count": n} ordered by patient_id, or
            {"error": {...}} when the filter is not a string.
        """
        try:
            if patient_id is not None and not isinstance(patient_id, str):
                raise _Refuse("INVALID_FILTER", "patient_id must be a string.", "patient_id")
            rows = list(self.config.patients.values())
            if patient_id is not None:
                rows = [row for row in rows if row.patient_id == patient_id]
            rows.sort(key=lambda row: row.patient_id)
            return {"items": [{"patient_id": row.patient_id} for row in rows], "count": len(rows)}
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_drugs(self, drug_ndc: Optional[str] = None) -> dict:
        """List clinic drug catalog rows supplying NDC, drug name and required quantity unit.

        Args:
            drug_ndc: Filter to one NDC, such as 00093-7180-56.

        Returns:
            {"items": [{"drug_ndc": ..., "drug_name": ..., "quantity_unit": ...}], "count": n}
            ordered by drug_ndc, or {"error": {...}} when the filter is not a string.
        """
        try:
            if drug_ndc is not None and not isinstance(drug_ndc, str):
                raise _Refuse("INVALID_FILTER", "drug_ndc must be a string.", "drug_ndc")
            rows = list(self.config.drugs.values())
            if drug_ndc is not None:
                rows = [row for row in rows if row.drug_ndc == drug_ndc]
            rows.sort(key=lambda row: row.drug_ndc)
            return {
                "items": [
                    {
                        "drug_ndc": row.drug_ndc,
                        "drug_name": row.drug_name,
                        "quantity_unit": row.quantity_unit,
                    }
                    for row in rows
                ],
                "count": len(rows),
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_denial_reasons(self, code: Optional[str] = None) -> dict:
        """List e-prescribing denial codes and descriptions usable in DENIED and CHANGE_REQUIRED decisions.

        Args:
            code: Filter to one denial code, such as AA or AD.

        Returns:
            {"items": [{"code": ..., "description": ...}], "count": n} ordered by code, or
            {"error": {...}} when the filter is not a string.
        """
        try:
            if code is not None and not isinstance(code, str):
                raise _Refuse("INVALID_FILTER", "code must be a string.", "code")
            rows = list(self.config.denial_reasons.values())
            if code is not None:
                rows = [row for row in rows if row.code == code]
            rows.sort(key=lambda row: row.code)
            return {
                "items": [{"code": row.code, "description": row.description} for row in rows],
                "count": len(rows),
            }
        except _Refuse as exc:
            return exc.payload


TOOL_CLASS = LarkspurFamilyPractice
