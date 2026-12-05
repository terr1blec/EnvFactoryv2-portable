"""CedarCountyShowVet — 2026 Cedar County Fair show veterinarian's inspection console.

Receives fair-board health inspection requests, records on-site examination
evidence, and exports versioned health clearances to CedarCountyFairBoard.
"""

import json
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo always present on supported runtimes
    from zoneinfo import ZoneInfo

    CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    CHICAGO_TZ = timezone(timedelta(hours=-5))

INITIAL_TIME = "2026-07-20T13:00:00+00:00"
FAIR_ID = "FAIR-2026-CEDAR"
SITE_ID = "SITE-CEDAR-FAIRGROUNDS"

SPECIES_CODES = ["BEEF", "SWINE", "SHEEP", "GOAT"]
LOCATION_CODES = ["BARN-C", "LOADING-DOCK"]
REQUEST_STATUSES = ["REQUESTED", "CANCELLED"]
CLEARANCE_STATUSES = ["CLEARED", "HOLD", "REJECTED", "WITHDRAWN"]
REASON_CODES = [
    "RESPIRATORY_SIGNS",
    "LAMENESS",
    "FEVER",
    "ABSCESS",
    "RINGWORM",
    "EXTERNAL_PARASITES",
    "IDENTIFICATION_MISMATCH",
    "WITHDRAWAL_PERIOD_ACTIVE",
    "OTHER",
]

SpeciesCode = Literal["BEEF", "SWINE", "SHEEP", "GOAT"]
LocationCode = Literal["BARN-C", "LOADING-DOCK"]
RequestStatus = Literal["REQUESTED", "CANCELLED"]
ClearanceStatus = Literal["CLEARED", "HOLD", "REJECTED", "WITHDRAWN"]

DateTimeText = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

WIRE_RECEIPT_FIELDS = [
    "inspection_request_id",
    "fair_id",
    "roster_id",
    "roster_version",
    "animal_id",
    "exhibitor_id",
    "species",
    "arrival_location",
    "requested_inspection_at",
    "request_status",
    "cancellation_reason",
    "requested_at",
]

WIRE_CLEARANCE_FIELDS = [
    "clearance_id",
    "version",
    "supersedes_version",
    "inspection_request_id",
    "fair_id",
    "animal_id",
    "inspection_status",
    "reason_code",
    "inspected_at",
    "valid_through",
    "veterinarian_license_id",
    "withdrawal_reason",
]

IDENTITY_FIELDS = [
    "fair_id",
    "roster_id",
    "roster_version",
    "animal_id",
    "exhibitor_id",
    "species",
]


class _Refusal(Exception):
    """Controlled refusal returning the console's native error envelope."""

    def __init__(self, error: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload = {"error": error, "message": message, "field": field}


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timezone-aware instant.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timezone-aware instant such as 2026-07-21T14:18:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.tzinfo.utcoffset(parsed) is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must include a UTC offset or Z designator.",
            field,
        )
    return parsed


def _dt_or_min(value: str) -> datetime:
    try:
        return _parse_instant(value, "timestamp")
    except _Refusal:
        return datetime.min.replace(tzinfo=timezone.utc)


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer.", field)
    if value < minimum:
        raise _Refusal(
            "invalid_argument", f"{field} must be an integer >= {minimum}.", field
        )
    return value


# ---------------------------------------------------------------------------
# Reference models
# ---------------------------------------------------------------------------


class Fair(BaseModel):
    fair_id: str = Field(
        default=FAIR_ID,
        description="Exact fair identifier; only FAIR-2026-CEDAR is accepted.",
    )
    name: str = Field(default="Cedar County Fair 2026", description="Fair display name.")
    start_date: str = Field(
        default="2026-07-21", description="First fair date, evaluated in America/Chicago."
    )
    end_date: str = Field(
        default="2026-07-25", description="Last fair date, evaluated in America/Chicago."
    )
    time_zone: str = Field(
        default="America/Chicago",
        description="IANA time zone used for every fair-date window.",
    )


class Site(BaseModel):
    site_id: str = Field(
        default=SITE_ID, description="Exact site identifier SITE-CEDAR-FAIRGROUNDS."
    )
    name: str = Field(
        default="Cedar County Fairgrounds", description="Fairgrounds display name."
    )
    city: str = Field(default="Hartington", description="Site city.")
    state: str = Field(default="NE", description="Site state abbreviation.")
    country: str = Field(default="US", description="Site country code.")


class Location(BaseModel):
    location_id: str = Field(
        default="", description="Exact location identifier used on requests and examinations."
    )
    name: str = Field(default="", description="Location display name.")


class Species(BaseModel):
    species_code: str = Field(
        default="", description="Exact species code: BEEF, SWINE, SHEEP or GOAT."
    )
    name: str = Field(default="", description="Species display name.")


class VeterinarianLicense(BaseModel):
    license_id: str = Field(
        default="", description="Exact licence identifier carried on every exported clearance."
    )
    veterinarian_name: str = Field(default="", description="Licensed veterinarian name.")
    state: str = Field(default="NE", description="Issuing state abbreviation.")
    expires_at: str = Field(
        default="", description="Licence expiry instant; must be later than current_time."
    )
    active: bool = Field(
        default=True, description="Whether the licence may authorise examinations and exports."
    )


class ReasonCode(BaseModel):
    code: str = Field(default="", description="Exact uppercase reason code.")
    label: str = Field(default="", description="Human-readable label for the code.")


# ---------------------------------------------------------------------------
# Console records
# ---------------------------------------------------------------------------


class HealthInspectionRequestReceipt(BaseModel):
    inspection_request_id: str = Field(
        description="Immutable request business identifier from the fair-board wire."
    )
    receipt_key: str = Field(
        description="Local storage key of this receipt, inspection_request_id and receipt_sequence."
    )
    receipt_sequence: int = Field(
        ge=1, description="Local 1-based receipt order; the highest sequence is current."
    )
    received_at: str = Field(description="Local import instant (current_time at import).")
    fair_id: str = Field(description="Received fair identifier; must be FAIR-2026-CEDAR.")
    roster_id: str = Field(
        description="Received roster assertion; preserved verbatim and not verified here."
    )
    roster_version: int = Field(
        ge=1, description="Received roster version assertion; preserved verbatim."
    )
    animal_id: str = Field(description="Animal named by the request.")
    exhibitor_id: str = Field(description="Exhibitor named by the request.")
    species: SpeciesCode = Field(description="Species enum carried on the wire.")
    arrival_location: LocationCode = Field(
        description="Reference location where the animal awaits inspection."
    )
    requested_inspection_at: str = Field(
        description="Scheduled inspection instant as received."
    )
    request_status: RequestStatus = Field(description="REQUESTED or CANCELLED wire status.")
    cancellation_reason: Optional[str] = Field(
        default=None, description="Null when REQUESTED; non-empty when CANCELLED."
    )
    requested_at: str = Field(description="Instant the fair board sent the wire.")


class Examination(BaseModel):
    examination_id: str = Field(description="Generated local identifier EXAM-2026-NNNN.")
    inspection_request_id: str = Field(description="Request examined.")
    animal_id: str = Field(description="Derived from the request; never re-keyed by a caller.")
    examined_at: str = Field(description="Actual examination instant as recorded.")
    exam_location: LocationCode = Field(description="Reference location of the examination.")
    species_observed: SpeciesCode = Field(description="Species observed during the examination.")
    findings: str = Field(description="Free-text examination findings.")
    reason_codes: List[str] = Field(
        default_factory=list, description="Local reason codes recorded at examination."
    )
    examiner_license_id: str = Field(
        description="Active unexpired licence that authorised the examination."
    )
    voided_at: Optional[str] = Field(
        default=None, description="Null while live; current_time when voided."
    )
    void_reason: Optional[str] = Field(
        default=None, description="Null while live; non-empty reason after voiding."
    )


class HealthClearanceVersion(BaseModel):
    clearance_id: str = Field(description="Business identifier shared by all versions.")
    version_key: str = Field(
        description="Local storage key of this version, clearance_id and version."
    )
    version: int = Field(ge=1, description="1-based version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1, otherwise the immediate predecessor."
    )
    inspection_request_id: str = Field(description="Request this clearance covers.")
    fair_id: str = Field(description="Fair identifier derived from the request.")
    animal_id: str = Field(description="Animal identifier derived from the request.")
    inspection_status: ClearanceStatus = Field(
        description="CLEARED, HOLD, REJECTED or WITHDRAWN."
    )
    reason_code: Optional[str] = Field(
        default=None,
        description="Null when CLEARED; known code for HOLD and REJECTED; null or known for WITHDRAWN.",
    )
    inspected_at: str = Field(
        description="Latest supporting live examination instant, or the predecessor's on WITHDRAWN."
    )
    valid_through: Optional[str] = Field(
        default=None,
        description="Present for CLEARED and HOLD; null for REJECTED and WITHDRAWN.",
    )
    veterinarian_license_id: str = Field(
        description="Active unexpired licence derived at export."
    )
    withdrawal_reason: Optional[str] = Field(
        default=None, description="Null unless WITHDRAWN; non-empty on WITHDRAWN."
    )
    exported_at: str = Field(description="Local export instant; stays outside the wire.")
    source_examination_ids: List[str] = Field(
        default_factory=list,
        description="Local examination identifiers supporting this version.",
    )


# ---------------------------------------------------------------------------
# Reference fixtures
# ---------------------------------------------------------------------------


def _default_site() -> Site:
    return Site(
        site_id=SITE_ID,
        name="Cedar County Fairgrounds",
        city="Hartington",
        state="NE",
        country="US",
    )


def _default_locations() -> Dict[str, Location]:
    return {
        "BARN-C": Location(location_id="BARN-C", name="Beef Barn C"),
        "LOADING-DOCK": Location(
            location_id="LOADING-DOCK", name="Fairgrounds Livestock Loading Dock"
        ),
    }


def _default_species() -> Dict[str, Species]:
    return {
        "BEEF": Species(species_code="BEEF", name="Beef cattle"),
        "SWINE": Species(species_code="SWINE", name="Swine"),
        "SHEEP": Species(species_code="SHEEP", name="Sheep"),
        "GOAT": Species(species_code="GOAT", name="Meat goat"),
    }


def _default_licenses() -> Dict[str, VeterinarianLicense]:
    return {
        "NE-VET-4481": VeterinarianLicense(
            license_id="NE-VET-4481",
            veterinarian_name="Dr. Elena Vasquez",
            state="NE",
            expires_at="2026-12-31T23:59:59-06:00",
            active=True,
        )
    }


def _default_reason_codes() -> Dict[str, ReasonCode]:
    labels = {
        "RESPIRATORY_SIGNS": "Respiratory signs",
        "LAMENESS": "Lameness",
        "FEVER": "Fever",
        "ABSCESS": "Abscess",
        "RINGWORM": "Ringworm",
        "EXTERNAL_PARASITES": "External parasites",
        "IDENTIFICATION_MISMATCH": "Identification mismatch",
        "WITHDRAWAL_PERIOD_ACTIVE": "Withdrawal period active",
        "OTHER": "Other",
    }
    return {code: ReasonCode(code=code, label=labels[code]) for code in REASON_CODES}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------


class CedarCountyShowVetState(BaseModel):
    current_time: str = Field(
        default=INITIAL_TIME,
        description="Console clock; the runtime advances it and tools read it.",
    )
    fair: Fair = Field(
        default_factory=Fair, description="Shared fair reference row."
    )
    site: Site = Field(
        default_factory=_default_site, description="Shared fairgrounds reference row."
    )
    locations: Dict[str, Location] = Field(
        default_factory=_default_locations,
        description="Reference locations keyed by location_id.",
    )
    species: Dict[str, Species] = Field(
        default_factory=_default_species,
        description="Reference species keyed by species_code.",
    )
    veterinarian_licenses: Dict[str, VeterinarianLicense] = Field(
        default_factory=_default_licenses,
        description="Local licence register keyed by license_id.",
    )
    reason_codes: Dict[str, ReasonCode] = Field(
        default_factory=_default_reason_codes,
        description="Local reason code catalogue keyed by code.",
    )
    inspection_requests: Dict[str, HealthInspectionRequestReceipt] = Field(
        default_factory=dict,
        description="Received inspection request wires keyed by receipt_key.",
    )
    examinations: Dict[str, Examination] = Field(
        default_factory=dict, description="Local examination evidence keyed by examination_id."
    )
    health_clearances: Dict[str, HealthClearanceVersion] = Field(
        default_factory=dict,
        description="Exported clearance versions keyed by version_key.",
    )
    receipt_seq: int = Field(
        default=0, description="Last issued inspection-request receipt sequence."
    )
    examination_seq: int = Field(
        default=0, description="Last issued examination number."
    )


AUTHORING_POLICY = {
    "seed": [
        "/fair",
        "/site",
        "/locations",
        "/species",
        "/veterinarian_licenses",
        "/reason_codes",
        "/inspection_requests",
        "/examinations",
        "/health_clearances",
    ],
    "advance": [
        "/inspection_requests",
    ],
    "protected": [
        "/inspection_requests/*/inspection_request_id",
        "/inspection_requests/*/receipt_key",
        "/inspection_requests/*/receipt_sequence",
        "/inspection_requests/*/received_at",
        "/inspection_requests/*/fair_id",
        "/inspection_requests/*/roster_id",
        "/inspection_requests/*/roster_version",
        "/inspection_requests/*/animal_id",
        "/inspection_requests/*/exhibitor_id",
        "/inspection_requests/*/species",
        "/inspection_requests/*/arrival_location",
        "/inspection_requests/*/requested_inspection_at",
        "/inspection_requests/*/requested_at",
        "/examinations/*/examination_id",
        "/examinations/*/inspection_request_id",
        "/examinations/*/animal_id",
        "/examinations/*/examiner_license_id",
        "/health_clearances/*/clearance_id",
        "/health_clearances/*/version_key",
        "/health_clearances/*/version",
        "/health_clearances/*/supersedes_version",
        "/health_clearances/*/inspection_request_id",
        "/health_clearances/*/fair_id",
        "/health_clearances/*/animal_id",
        "/health_clearances/*/exported_at",
        "/locations/*/location_id",
        "/species/*/species_code",
        "/veterinarian_licenses/*/license_id",
        "/reason_codes/*/code",
    ],
    "collections": {
        "/examinations": {
            "key": "examination_id",
            "counter": "/examination_seq",
            "counter_prefix": "EXAM-2026-",
            "counter_offset": 0,
        },
    },
}


def _non_empty_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate console invariants for Seed/Advance authored states (pure)."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}.")
    state = after or {}

    fair = state.get("fair") or {}
    if fair.get("fair_id") != FAIR_ID:
        raise ValueError(
            f"/fair/fair_id must be {FAIR_ID!r}, got {fair.get('fair_id')!r}."
        )

    species_rows = state.get("species") or {}
    reason_rows = state.get("reason_codes") or {}
    location_rows = state.get("locations") or {}
    species_keys = set(species_rows)
    reason_keys = set(reason_rows)
    location_keys = set(location_rows)
    for key, row in species_rows.items():
        if (row or {}).get("species_code") != key:
            raise ValueError(
                f"/species/{key}/species_code must equal the collection key {key!r}, got {(row or {}).get('species_code')!r}."
            )
        if key not in SPECIES_CODES:
            raise ValueError(
                f"/species/{key}/species_code must be one of {SPECIES_CODES}, got {key!r}."
            )
    for key, row in reason_rows.items():
        if (row or {}).get("code") != key:
            raise ValueError(
                f"/reason_codes/{key}/code must equal the collection key {key!r}, got {(row or {}).get('code')!r}."
            )
    for key, row in location_rows.items():
        if (row or {}).get("location_id") != key:
            raise ValueError(
                f"/locations/{key}/location_id must equal the collection key {key!r}, got {(row or {}).get('location_id')!r}."
            )

    receipts = state.get("inspection_requests") or {}
    by_request: Dict[str, List[dict]] = {}
    for key in sorted(receipts):
        row = receipts[key] or {}
        request_id = row.get("inspection_request_id")
        if not _non_empty_text(request_id):
            raise ValueError(
                f"/inspection_requests/{key}/inspection_request_id must be a non-empty string, got {request_id!r}."
            )
        if row.get("receipt_key") != key:
            raise ValueError(
                f"/inspection_requests/{key}/receipt_key must equal the collection key {key!r}, got {row.get('receipt_key')!r}."
            )
        if row.get("fair_id") != FAIR_ID:
            raise ValueError(
                f"/inspection_requests/{key}/fair_id must be {FAIR_ID!r}, got {row.get('fair_id')!r}."
            )
        if row.get("species") not in species_keys:
            raise ValueError(
                f"/inspection_requests/{key}/species must be one of {sorted(species_keys)}, got {row.get('species')!r}."
            )
        if row.get("arrival_location") not in location_keys:
            raise ValueError(
                f"/inspection_requests/{key}/arrival_location must be one of {sorted(location_keys)}, got {row.get('arrival_location')!r}."
            )
        status = row.get("request_status")
        if status not in REQUEST_STATUSES:
            raise ValueError(
                f"/inspection_requests/{key}/request_status must be one of {REQUEST_STATUSES}, got {status!r}."
            )
        reason = row.get("cancellation_reason")
        if status == "REQUESTED" and reason is not None:
            raise ValueError(
                f"/inspection_requests/{key}/cancellation_reason must be null when request_status is REQUESTED."
            )
        if status == "CANCELLED" and not _non_empty_text(reason):
            raise ValueError(
                f"/inspection_requests/{key}/cancellation_reason must be a non-empty string when request_status is CANCELLED."
            )
        by_request.setdefault(request_id, []).append(row)

    current_receipts: Dict[str, dict] = {}
    for request_id in sorted(by_request):
        rows = by_request[request_id]
        rows.sort(key=lambda r: r.get("receipt_sequence") or 0)
        sequences = [r.get("receipt_sequence") for r in rows]
        if any(isinstance(s, bool) or not isinstance(s, int) or s < 1 for s in sequences):
            raise ValueError(
                f"inspection_request_id {request_id!r} receipt_sequence values {sequences} must be integers >= 1."
            )
        if len(set(sequences)) != len(sequences):
            raise ValueError(
                f"inspection_request_id {request_id!r} has duplicate receipt_sequence values {sequences}."
            )
        if len(rows) > 2:
            raise ValueError(
                f"inspection_request_id {request_id!r} has {len(rows)} receipts; at most one REQUESTED and one CANCELLED receipt are allowed."
            )
        if rows[0].get("request_status") != "REQUESTED":
            raise ValueError(
                f"inspection_request_id {request_id!r} receipt_sequence {sequences[0]} must be the REQUESTED receipt."
            )
        if len(rows) == 2:
            if rows[1].get("request_status") != "CANCELLED":
                raise ValueError(
                    f"inspection_request_id {request_id!r} receipt_sequence {sequences[1]} must be the CANCELLED receipt."
                )
            for field in IDENTITY_FIELDS:
                if rows[0].get(field) != rows[1].get(field):
                    raise ValueError(
                        f"inspection_request_id {request_id!r} cancellation receipt changes {field} from {rows[0].get(field)!r} to {rows[1].get(field)!r}; both receipts must name the same request."
                    )
        current_receipts[request_id] = rows[-1]

    exams = state.get("examinations") or {}
    for key in sorted(exams):
        row = exams[key] or {}
        if row.get("examination_id") != key:
            raise ValueError(
                f"/examinations/{key}/examination_id must equal the collection key {key!r}, got {row.get('examination_id')!r}."
            )
        request_id = row.get("inspection_request_id")
        request = current_receipts.get(request_id)
        if request is None:
            raise ValueError(
                f"/examinations/{key}/inspection_request_id {request_id!r} has no received inspection request."
            )
        if row.get("animal_id") != request.get("animal_id"):
            raise ValueError(
                f"/examinations/{key}/animal_id must equal the request animal_id {request.get('animal_id')!r} for inspection_request_id {request_id!r}, got {row.get('animal_id')!r}."
            )
        if row.get("exam_location") not in location_keys:
            raise ValueError(
                f"/examinations/{key}/exam_location must be one of {sorted(location_keys)}, got {row.get('exam_location')!r}."
            )
        if row.get("species_observed") not in species_keys:
            raise ValueError(
                f"/examinations/{key}/species_observed must be one of {sorted(species_keys)}, got {row.get('species_observed')!r}."
            )
        for code in row.get("reason_codes") or []:
            if code not in reason_keys:
                raise ValueError(
                    f"/examinations/{key}/reason_codes contains unknown code {code!r}; known codes are {sorted(reason_keys)}."
                )
        voided_at = row.get("voided_at")
        void_reason = row.get("void_reason")
        if (voided_at is None) != (void_reason is None):
            raise ValueError(
                f"/examinations/{key} must have voided_at and void_reason both null or both set, got {voided_at!r} and {void_reason!r}."
            )
        if voided_at is not None and not _non_empty_text(void_reason):
            raise ValueError(
                f"/examinations/{key}/void_reason must be a non-empty string once the examination is voided."
            )

    clearances = state.get("health_clearances") or {}
    by_clearance: Dict[str, List[dict]] = {}
    for key in sorted(clearances):
        row = clearances[key] or {}
        clearance_id = row.get("clearance_id")
        if not _non_empty_text(clearance_id):
            raise ValueError(
                f"/health_clearances/{key}/clearance_id must be a non-empty string, got {clearance_id!r}."
            )
        if row.get("version_key") != key:
            raise ValueError(
                f"/health_clearances/{key}/version_key must equal the collection key {key!r}, got {row.get('version_key')!r}."
            )
        by_clearance.setdefault(clearance_id, []).append(row)

    active: Dict[str, str] = {}
    for clearance_id in sorted(by_clearance):
        rows = by_clearance[clearance_id]
        rows.sort(key=lambda r: r.get("version") or 0)
        versions = [r.get("version") for r in rows]
        if versions != list(range(1, len(rows) + 1)):
            raise ValueError(
                f"clearance_id {clearance_id!r} versions must be 1..{len(rows)} in order, got {versions}."
            )
        request_ids = {r.get("inspection_request_id") for r in rows}
        if len(request_ids) != 1:
            raise ValueError(
                f"clearance_id {clearance_id!r} versions cite different inspection_request_id values {sorted(request_ids)}; a clearance cannot migrate between requests."
            )
        request_id = rows[0].get("inspection_request_id")
        request = current_receipts.get(request_id)
        if request is None:
            raise ValueError(
                f"clearance_id {clearance_id!r} cites inspection_request_id {request_id!r} with no received request."
            )
        for row in rows:
            version = row.get("version")
            expected_supersedes = None if version == 1 else version - 1
            if row.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"clearance_id {clearance_id!r} version {version} supersedes_version must be {expected_supersedes!r}, got {row.get('supersedes_version')!r}."
                )
            if row.get("fair_id") != request.get("fair_id"):
                raise ValueError(
                    f"clearance_id {clearance_id!r} version {version} fair_id must equal the request fair_id {request.get('fair_id')!r}, got {row.get('fair_id')!r}."
                )
            if row.get("animal_id") != request.get("animal_id"):
                raise ValueError(
                    f"clearance_id {clearance_id!r} version {version} animal_id must equal the request animal_id {request.get('animal_id')!r}, got {row.get('animal_id')!r}."
                )
            status = row.get("inspection_status")
            if status not in CLEARANCE_STATUSES:
                raise ValueError(
                    f"clearance_id {clearance_id!r} version {version} inspection_status must be one of {CLEARANCE_STATUSES}, got {status!r}."
                )
            reason = row.get("reason_code")
            if reason is not None and reason not in reason_keys:
                raise ValueError(
                    f"clearance_id {clearance_id!r} version {version} reason_code {reason!r} is not a known code; known codes are {sorted(reason_keys)}."
                )
            valid_through = row.get("valid_through")
            withdrawal = row.get("withdrawal_reason")
            if status == "CLEARED":
                if reason is not None:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} reason_code must be null when inspection_status is CLEARED."
                    )
                if not _non_empty_text(valid_through):
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} valid_through must be set when inspection_status is CLEARED."
                    )
                if withdrawal is not None:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} withdrawal_reason must be null when inspection_status is CLEARED."
                    )
            elif status == "HOLD":
                if reason is None:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} reason_code is required when inspection_status is HOLD."
                    )
                if not _non_empty_text(valid_through):
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} valid_through must be set when inspection_status is HOLD."
                    )
                if withdrawal is not None:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} withdrawal_reason must be null when inspection_status is HOLD."
                    )
            elif status == "REJECTED":
                if reason is None:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} reason_code is required when inspection_status is REJECTED."
                    )
                if valid_through is not None:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} valid_through must be null when inspection_status is REJECTED."
                    )
                if withdrawal is not None:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} withdrawal_reason must be null when inspection_status is REJECTED."
                    )
            else:
                if valid_through is not None:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} valid_through must be null when inspection_status is WITHDRAWN."
                    )
                if not _non_empty_text(withdrawal):
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} withdrawal_reason is required when inspection_status is WITHDRAWN."
                    )
                if (
                    request.get("request_status") == "CANCELLED"
                    and withdrawal != request.get("cancellation_reason")
                ):
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} withdrawal_reason must equal the request cancellation_reason {request.get('cancellation_reason')!r} because inspection_request_id {request_id!r} was cancelled."
                    )
            for examination_id in row.get("source_examination_ids") or []:
                if examination_id not in exams:
                    raise ValueError(
                        f"clearance_id {clearance_id!r} version {version} cites unknown examination_id {examination_id!r}."
                    )
        for row in rows[:-1]:
            if row.get("inspection_status") in ("REJECTED", "WITHDRAWN"):
                raise ValueError(
                    f"clearance_id {clearance_id!r} version {row.get('version')} is terminal ({row.get('inspection_status')}); no later version may exist."
                )
        current = rows[-1]
        if current.get("inspection_status") in ("CLEARED", "HOLD"):
            if request_id in active:
                raise ValueError(
                    f"inspection_request_id {request_id!r} has two current non-terminal clearances {active[request_id]!r} and {clearance_id!r}; only one may be current."
                )
            active[request_id] = clearance_id


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CedarCountyShowVet:
    """Show veterinarian's inspection console for the 2026 Cedar County Fair."""

    def __init__(self, config: dict):
        self.config = CedarCountyShowVetState(**config)

    # -- helpers ----------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _fair_window(self) -> Tuple[datetime, datetime]:
        fair = self.config.fair
        try:
            start_day = date.fromisoformat(fair.start_date)
            end_day = date.fromisoformat(fair.end_date)
        except ValueError:
            raise _Refusal(
                "invalid_reference_data",
                "The fair start_date/end_date must be ISO 8601 dates such as 2026-07-21.",
                "fair",
            )
        start = datetime.combine(start_day, dtime(0, 0), tzinfo=CHICAGO_TZ)
        end = datetime.combine(end_day + timedelta(days=1), dtime(0, 0), tzinfo=CHICAGO_TZ)
        return start, end

    def _receipts_for(self, request_id: str) -> List[HealthInspectionRequestReceipt]:
        rows = [
            row
            for row in self.config.inspection_requests.values()
            if row.inspection_request_id == request_id
        ]
        rows.sort(key=lambda row: row.receipt_sequence)
        return rows

    def _current_receipt(
        self, request_id: str
    ) -> Optional[HealthInspectionRequestReceipt]:
        rows = self._receipts_for(request_id)
        return rows[-1] if rows else None

    def _clearance_versions(self, clearance_id: str) -> List[HealthClearanceVersion]:
        rows = [
            row
            for row in self.config.health_clearances.values()
            if row.clearance_id == clearance_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_clearances_for_request(
        self, request_id: str
    ) -> Dict[str, HealthClearanceVersion]:
        grouped: Dict[str, List[HealthClearanceVersion]] = {}
        for row in self.config.health_clearances.values():
            if row.inspection_request_id == request_id:
                grouped.setdefault(row.clearance_id, []).append(row)
        current: Dict[str, HealthClearanceVersion] = {}
        for clearance_id in sorted(grouped):
            rows = sorted(grouped[clearance_id], key=lambda row: row.version)
            current[clearance_id] = rows[-1]
        return current

    def _active_license(self) -> Optional[VeterinarianLicense]:
        now = self._now()
        for license_id in sorted(self.config.veterinarian_licenses):
            lic = self.config.veterinarian_licenses[license_id]
            if not lic.active:
                continue
            try:
                expires = _parse_instant(lic.expires_at, "expires_at")
            except _Refusal:
                continue
            if expires > now:
                return lic
        return None

    def _live_examinations(self, request_id: str) -> List[Examination]:
        rows = [
            row
            for row in self.config.examinations.values()
            if row.inspection_request_id == request_id and row.voided_at is None
        ]
        rows.sort(key=lambda row: (_dt_or_min(row.examined_at), row.examination_id))
        return rows

    def _install(self, candidate: CedarCountyShowVetState) -> None:
        data = candidate.model_dump()
        json.dumps(data)
        self.config = CedarCountyShowVetState(**data)

    def _allocate_examination_id(self, candidate: CedarCountyShowVetState) -> str:
        number = candidate.examination_seq + 1
        while True:
            examination_id = f"EXAM-2026-{number:04d}"
            if examination_id not in candidate.examinations:
                candidate.examination_seq = number
                return examination_id
            number += 1

    @staticmethod
    def _receipt_wire(row: HealthInspectionRequestReceipt) -> dict:
        return {field: getattr(row, field) for field in WIRE_RECEIPT_FIELDS}

    @staticmethod
    def _receipt_row(
        row: HealthInspectionRequestReceipt, current_sequence: int
    ) -> dict:
        return {
            "inspection_request_id": row.inspection_request_id,
            "receipt_sequence": row.receipt_sequence,
            "received_at": row.received_at,
            "is_current": row.receipt_sequence == current_sequence,
            "fair_id": row.fair_id,
            "roster_id": row.roster_id,
            "roster_version": row.roster_version,
            "animal_id": row.animal_id,
            "exhibitor_id": row.exhibitor_id,
            "species": row.species,
            "arrival_location": row.arrival_location,
            "requested_inspection_at": row.requested_inspection_at,
            "request_status": row.request_status,
            "cancellation_reason": row.cancellation_reason,
            "requested_at": row.requested_at,
        }

    @staticmethod
    def _examination_row(row: Examination) -> dict:
        return {
            "examination_id": row.examination_id,
            "inspection_request_id": row.inspection_request_id,
            "animal_id": row.animal_id,
            "examined_at": row.examined_at,
            "exam_location": row.exam_location,
            "species_observed": row.species_observed,
            "findings": row.findings,
            "reason_codes": list(row.reason_codes),
            "examiner_license_id": row.examiner_license_id,
            "voided_at": row.voided_at,
            "void_reason": row.void_reason,
        }

    @staticmethod
    def _clearance_wire(row: HealthClearanceVersion) -> dict:
        return {field: getattr(row, field) for field in WIRE_CLEARANCE_FIELDS}

    # -- tools ------------------------------------------------------------

    @tool
    def import_health_inspection_request(
        self,
        inspection_request_id: str,
        fair_id: str,
        roster_id: str,
        roster_version: int,
        animal_id: str,
        exhibitor_id: str,
        species: SpeciesCode,
        arrival_location: LocationCode,
        requested_inspection_at: DateTimeText,
        request_status: RequestStatus,
        cancellation_reason: Optional[str],
        requested_at: DateTimeText,
    ) -> dict:
        """Store one CedarCountyFairBoard health inspection request wire verbatim.

        A new inspection_request_id accepts only a REQUESTED wire; for an existing id a
        CANCELLED wire retires the current REQUESTED receipt and both stay readable. Exact
        duplicates, a second REQUESTED, or a second CANCELLED are refused without a write.
        roster_id and roster_version are kept as received assertions and are not verified.

        Args:
            inspection_request_id: Immutable request business identifier from the wire.
            fair_id: Fair identifier; must be FAIR-2026-CEDAR.
            roster_id: Received roster assertion, preserved as received.
            roster_version: Received roster version assertion (integer >= 1).
            animal_id: Animal named by the request.
            exhibitor_id: Exhibitor named by the request.
            species: Species enum: BEEF, SWINE, SHEEP or GOAT.
            arrival_location: Reference location: BARN-C or LOADING-DOCK.
            requested_inspection_at: Scheduled inspection instant (ISO 8601 with offset) inside the 2026 fair window in America/Chicago.
            request_status: REQUESTED or CANCELLED.
            cancellation_reason: Null when REQUESTED; non-empty when CANCELLED.
            requested_at: Instant the fair board sent the request; not later than current_time.

        Returns:
            The stored receipt: all 12 wire fields, receipt_sequence, received_at and
            is_current. Refusals return error, message and field and write nothing.
        """
        try:
            _require_text(inspection_request_id, "inspection_request_id")
            _require_text(fair_id, "fair_id")
            _require_text(roster_id, "roster_id")
            _require_int(roster_version, "roster_version", 1)
            _require_text(animal_id, "animal_id")
            _require_text(exhibitor_id, "exhibitor_id")
            if species not in self.config.species:
                raise _Refusal(
                    "invalid_species",
                    f"species must be one of {SPECIES_CODES}.",
                    "species",
                )
            if arrival_location not in self.config.locations:
                raise _Refusal(
                    "invalid_location",
                    f"arrival_location must be one of {sorted(self.config.locations)}.",
                    "arrival_location",
                )
            if request_status not in REQUEST_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"request_status must be one of {REQUEST_STATUSES}.",
                    "request_status",
                )
            if fair_id != self.config.fair.fair_id:
                raise _Refusal(
                    "unknown_fair",
                    f"fair_id must be {self.config.fair.fair_id}.",
                    "fair_id",
                )

            sent_at = _parse_instant(requested_at, "requested_at")
            scheduled_at = _parse_instant(
                requested_inspection_at, "requested_inspection_at"
            )
            now = self._now()
            if sent_at > now:
                raise _Refusal(
                    "future_request",
                    f"requested_at must not be later than current_time {self.config.current_time}.",
                    "requested_at",
                )
            if scheduled_at < sent_at:
                raise _Refusal(
                    "invalid_inspection_window",
                    "requested_inspection_at must not be earlier than requested_at.",
                    "requested_inspection_at",
                )
            window_start, window_end = self._fair_window()
            if not (window_start <= scheduled_at < window_end):
                raise _Refusal(
                    "inspection_outside_fair_window",
                    (
                        "requested_inspection_at must fall inside the 2026 Cedar County Fair window "
                        f"{self.config.fair.start_date} through {self.config.fair.end_date} in America/Chicago."
                    ),
                    "requested_inspection_at",
                )

            if request_status == "REQUESTED":
                if cancellation_reason is not None:
                    raise _Refusal(
                        "invalid_cancellation_reason",
                        "cancellation_reason must be null when request_status is REQUESTED.",
                        "cancellation_reason",
                    )
            else:
                if not isinstance(cancellation_reason, str) or not cancellation_reason.strip():
                    raise _Refusal(
                        "invalid_cancellation_reason",
                        "cancellation_reason must be a non-empty string when request_status is CANCELLED.",
                        "cancellation_reason",
                    )

            existing = self._receipts_for(inspection_request_id)
            incoming = {
                "inspection_request_id": inspection_request_id,
                "fair_id": fair_id,
                "roster_id": roster_id,
                "roster_version": roster_version,
                "animal_id": animal_id,
                "exhibitor_id": exhibitor_id,
                "species": species,
                "arrival_location": arrival_location,
                "requested_inspection_at": requested_inspection_at,
                "request_status": request_status,
                "cancellation_reason": cancellation_reason,
                "requested_at": requested_at,
            }
            for row in existing:
                if self._receipt_wire(row) == incoming:
                    raise _Refusal(
                        "duplicate_import",
                        "An identical inspection request receipt already exists.",
                        "inspection_request_id",
                    )
            if not existing:
                if request_status != "REQUESTED":
                    raise _Refusal(
                        "cancellation_without_request",
                        (
                            f"No REQUESTED receipt exists for inspection_request_id {inspection_request_id}; "
                            "a new request id must first arrive as REQUESTED."
                        ),
                        "request_status",
                    )
            else:
                current = existing[-1]
                if request_status == "REQUESTED":
                    raise _Refusal(
                        "request_already_received",
                        (
                            f"inspection_request_id {inspection_request_id} already has a receipt "
                            f"(current request_status {current.request_status}); a later REQUESTED wire is not accepted, "
                            "the fair board must send a new inspection request id."
                        ),
                        "request_status",
                    )
                if current.request_status == "CANCELLED":
                    raise _Refusal(
                        "request_already_cancelled",
                        (
                            f"inspection_request_id {inspection_request_id} is already CANCELLED; "
                            "a second CANCELLED wire is not accepted."
                        ),
                        "request_status",
                    )
                for field in IDENTITY_FIELDS:
                    if incoming[field] != getattr(current, field):
                        raise _Refusal(
                            "conflicting_request",
                            (
                                f"The CANCELLED wire changes {field} from {getattr(current, field)!r} to "
                                f"{incoming[field]!r}; a cancellation must name the same request."
                            ),
                            field,
                        )

            candidate = self.config.model_copy(deep=True)
            sequence = (
                max(
                    (row.receipt_sequence for row in candidate.inspection_requests.values()),
                    default=0,
                )
                + 1
            )
            receipt = HealthInspectionRequestReceipt(
                inspection_request_id=inspection_request_id,
                receipt_key=f"{inspection_request_id}#{sequence}",
                receipt_sequence=sequence,
                received_at=self.config.current_time,
                fair_id=fair_id,
                roster_id=roster_id,
                roster_version=roster_version,
                animal_id=animal_id,
                exhibitor_id=exhibitor_id,
                species=species,
                arrival_location=arrival_location,
                requested_inspection_at=requested_inspection_at,
                request_status=request_status,
                cancellation_reason=cancellation_reason,
                requested_at=requested_at,
            )
            candidate.inspection_requests[receipt.receipt_key] = receipt
            candidate.receipt_seq = max(candidate.receipt_seq, sequence)
            self._install(candidate)
            return self._receipt_row(receipt, sequence)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_health_inspection_requests(
        self,
        inspection_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        species: Optional[SpeciesCode] = None,
        request_status: Optional[RequestStatus] = None,
        current_only: bool = False,
    ) -> dict:
        """List received inspection request receipts, including cancelled ones.

        Ordered by inspection_request_id then receipt_sequence. current_only returns only the
        highest receipt_sequence per inspection_request_id.

        Args:
            inspection_request_id: Exact request identifier filter; omit for all requests.
            animal_id: Exact animal identifier filter; omit for all animals.
            species: Species filter: BEEF, SWINE, SHEEP or GOAT.
            request_status: Receipt status filter: REQUESTED or CANCELLED.
            current_only: True returns only the current receipt per request; default False.

        Returns:
            total and receipts, each carrying all 12 wire fields plus receipt_sequence,
            received_at and is_current. Invalid enum filters return error, message and field.
        """
        try:
            if inspection_request_id is not None:
                _require_text(inspection_request_id, "inspection_request_id")
            if animal_id is not None:
                _require_text(animal_id, "animal_id")
            if species is not None and species not in SPECIES_CODES:
                raise _Refusal(
                    "invalid_filter",
                    f"species must be one of {SPECIES_CODES}.",
                    "species",
                )
            if request_status is not None and request_status not in REQUEST_STATUSES:
                raise _Refusal(
                    "invalid_filter",
                    f"request_status must be one of {REQUEST_STATUSES}.",
                    "request_status",
                )
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "invalid_filter", "current_only must be a boolean.", "current_only"
                )

            current_sequences: Dict[str, int] = {}
            for row in self.config.inspection_requests.values():
                current_sequences[row.inspection_request_id] = max(
                    current_sequences.get(row.inspection_request_id, 0),
                    row.receipt_sequence,
                )

            rows = sorted(
                self.config.inspection_requests.values(),
                key=lambda row: (row.inspection_request_id, row.receipt_sequence),
            )
            payload = []
            for row in rows:
                if (
                    inspection_request_id is not None
                    and row.inspection_request_id != inspection_request_id
                ):
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if species is not None and row.species != species:
                    continue
                if request_status is not None and row.request_status != request_status:
                    continue
                current_sequence = current_sequences[row.inspection_request_id]
                if current_only and row.receipt_sequence != current_sequence:
                    continue
                payload.append(self._receipt_row(row, current_sequence))
            return {"total": len(payload), "receipts": payload}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_examination(
        self,
        inspection_request_id: str,
        examined_at: DateTimeText,
        exam_location: LocationCode,
        findings: str,
        species_observed: Optional[SpeciesCode] = None,
        reason_codes: Optional[List[str]] = None,
    ) -> dict:
        """Record one on-site examination against a currently requested animal.

        The request must exist and be currently REQUESTED; animal_id and the acting licence are
        derived, never re-keyed. examined_at must not be later than current_time, not earlier
        than the request's requested_at, and must fall inside the fair window.

        Args:
            inspection_request_id: Current request identifier from list_health_inspection_requests.
            examined_at: Actual examination instant (ISO 8601 with offset) inside the fair window.
            exam_location: Reference location: BARN-C or LOADING-DOCK.
            findings: Non-empty free-text examination findings.
            species_observed: Observed species: BEEF, SWINE, SHEEP or GOAT; defaults to the request species.
            reason_codes: Unique local reason codes; defaults to an empty list.

        Returns:
            The stored examination with examination_id, derived animal_id, examiner_license_id
            and null void fields, or an error envelope when the request cannot be examined.
        """
        try:
            _require_text(inspection_request_id, "inspection_request_id")
            _require_text(findings, "findings")
            request = self._current_receipt(inspection_request_id)
            if request is None:
                raise _Refusal(
                    "unknown_request",
                    f"No inspection request receipt exists for inspection_request_id {inspection_request_id}.",
                    "inspection_request_id",
                )
            if request.request_status == "CANCELLED":
                raise _Refusal(
                    "request_cancelled",
                    "A cancelled inspection request cannot be examined; a new inspection request id is required.",
                    "inspection_request_id",
                )
            if request.request_status != "REQUESTED":
                raise _Refusal(
                    "invalid_request_status",
                    f"inspection_request_id {inspection_request_id} is {request.request_status}; only REQUESTED requests can be examined.",
                    "inspection_request_id",
                )
            if exam_location not in self.config.locations:
                raise _Refusal(
                    "invalid_location",
                    f"exam_location must be one of {sorted(self.config.locations)}.",
                    "exam_location",
                )

            examined = _parse_instant(examined_at, "examined_at")
            now = self._now()
            if examined > now:
                raise _Refusal(
                    "future_examination",
                    f"examined_at must not be later than current_time {self.config.current_time}.",
                    "examined_at",
                )
            requested_sent = _parse_instant(request.requested_at, "requested_at")
            if examined < requested_sent:
                raise _Refusal(
                    "examination_before_request",
                    f"examined_at must not be earlier than the request requested_at {request.requested_at}.",
                    "examined_at",
                )
            window_start, window_end = self._fair_window()
            if not (window_start <= examined < window_end):
                raise _Refusal(
                    "examination_outside_fair_window",
                    (
                        "examined_at must fall inside the 2026 Cedar County Fair window "
                        f"{self.config.fair.start_date} through {self.config.fair.end_date} in America/Chicago."
                    ),
                    "examined_at",
                )

            observed = request.species if species_observed is None else species_observed
            if observed not in self.config.species:
                raise _Refusal(
                    "invalid_species",
                    f"species_observed must be one of {SPECIES_CODES}.",
                    "species_observed",
                )

            codes: List[str] = []
            if reason_codes is not None:
                if not isinstance(reason_codes, list):
                    raise _Refusal(
                        "invalid_reason_codes",
                        "reason_codes must be a list of reason code strings.",
                        "reason_codes",
                    )
                for code in reason_codes:
                    if not isinstance(code, str) or not code.strip():
                        raise _Refusal(
                            "invalid_reason_codes",
                            "reason_codes must contain non-empty reason code strings.",
                            "reason_codes",
                        )
                    if code not in self.config.reason_codes:
                        raise _Refusal(
                            "invalid_reason_codes",
                            f"reason_codes contains unknown code {code!r}; known codes are {sorted(self.config.reason_codes)}.",
                            "reason_codes",
                        )
                    if code in codes:
                        raise _Refusal(
                            "invalid_reason_codes",
                            f"reason_codes contains duplicate code {code!r}; each code may appear once.",
                            "reason_codes",
                        )
                    codes.append(code)

            license_row = self._active_license()
            if license_row is None:
                raise _Refusal(
                    "license_unavailable",
                    f"No active unexpired veterinarian licence exists at current_time {self.config.current_time}.",
                    "veterinarian_license_id",
                )

            candidate = self.config.model_copy(deep=True)
            examination_id = self._allocate_examination_id(candidate)
            examination = Examination(
                examination_id=examination_id,
                inspection_request_id=inspection_request_id,
                animal_id=request.animal_id,
                examined_at=examined_at,
                exam_location=exam_location,
                species_observed=observed,
                findings=findings,
                reason_codes=codes,
                examiner_license_id=license_row.license_id,
                voided_at=None,
                void_reason=None,
            )
            candidate.examinations[examination_id] = examination
            self._install(candidate)
            return self._examination_row(examination)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_examination(self, examination_id: str, void_reason: str) -> dict:
        """Retire wrong-animal, wrong-time or wrong-finding examination evidence.

        The examination stays readable but can no longer support a new clearance export, and
        any current clearance version that cited it reports evidence_live false.

        Args:
            examination_id: Exact examination identifier from record_examination or list_examinations.
            void_reason: Non-empty reason for retiring the evidence.

        Returns:
            The updated examination with voided_at set to current_time and void_reason, or an
            error envelope for an unknown or already voided examination.
        """
        try:
            _require_text(examination_id, "examination_id")
            _require_text(void_reason, "void_reason")
            existing = self.config.examinations.get(examination_id)
            if existing is None:
                raise _Refusal(
                    "unknown_examination",
                    f"No examination exists with examination_id {examination_id}.",
                    "examination_id",
                )
            if existing.voided_at is not None:
                raise _Refusal(
                    "examination_already_voided",
                    "The examination is already voided.",
                    "examination_id",
                )
            candidate = self.config.model_copy(deep=True)
            updated = candidate.examinations[examination_id]
            updated.voided_at = self.config.current_time
            updated.void_reason = void_reason
            self._install(candidate)
            return self._examination_row(updated)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def export_health_clearance(
        self,
        clearance_id: str,
        inspection_request_id: str,
        inspection_status: ClearanceStatus,
        reason_code: Optional[str],
        valid_through: Optional[DateTimeText],
        withdrawal_reason: Optional[str],
    ) -> dict:
        """Produce one immutable CedarCountyFairBoard health-clearance wire version.

        A new clearance_id starts at version 1 with null supersedes_version and needs a
        REQUESTED request with no other current CLEARED or HOLD clearance; an existing
        clearance_id emits the next version superseding the current one. CLEARED, HOLD and
        REJECTED need live examination evidence; WITHDRAWN is the only status allowed once the
        request is CANCELLED and carries the request cancellation_reason.

        Args:
            clearance_id: Clearance business identifier; a new value starts version 1.
            inspection_request_id: Request this clearance covers; immutable per clearance_id.
            inspection_status: CLEARED, HOLD, REJECTED or WITHDRAWN.
            reason_code: Null for CLEARED; known code for HOLD and REJECTED; null or known for WITHDRAWN.
            valid_through: Required and future for CLEARED and HOLD (ISO 8601, re-check deadline for HOLD); null for REJECTED and WITHDRAWN.
            withdrawal_reason: Non-empty only for WITHDRAWN; equals the request cancellation_reason when cancelled.

        Returns:
            The exported wire: exactly the 12 clearance keys, with version, supersedes_version,
            inspected_at and the derived veterinarian_license_id the fair board evaluates next.
        """
        try:
            _require_text(clearance_id, "clearance_id")
            _require_text(inspection_request_id, "inspection_request_id")
            if inspection_status not in CLEARANCE_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"inspection_status must be one of {CLEARANCE_STATUSES}.",
                    "inspection_status",
                )
            request = self._current_receipt(inspection_request_id)
            if request is None:
                raise _Refusal(
                    "unknown_request",
                    f"No inspection request receipt exists for inspection_request_id {inspection_request_id}.",
                    "inspection_request_id",
                )
            now = self._now()
            request_cancelled = request.request_status == "CANCELLED"
            if request_cancelled and inspection_status != "WITHDRAWN":
                raise _Refusal(
                    "request_cancelled",
                    (
                        f"inspection_request_id {inspection_request_id} is CANCELLED; only a WITHDRAWN "
                        "clearance version with the request cancellation_reason may be exported."
                    ),
                    "inspection_status",
                )

            versions = self._clearance_versions(clearance_id)
            if versions and versions[0].inspection_request_id != inspection_request_id:
                raise _Refusal(
                    "request_mismatch",
                    (
                        f"clearance_id {clearance_id} covers inspection_request_id "
                        f"{versions[0].inspection_request_id}, not {inspection_request_id}."
                    ),
                    "inspection_request_id",
                )

            current_version: Optional[HealthClearanceVersion] = (
                versions[-1] if versions else None
            )
            baseline_raw: Optional[str] = None
            if current_version is None:
                if inspection_status == "WITHDRAWN":
                    raise _Refusal(
                        "invalid_transition",
                        "A new clearance_id cannot start as WITHDRAWN; only an existing clearance can be withdrawn.",
                        "inspection_status",
                    )
                if request_cancelled:
                    raise _Refusal(
                        "request_cancelled",
                        (
                            f"inspection_request_id {inspection_request_id} is CANCELLED; only an existing "
                            "clearance may be exported as WITHDRAWN, no new or positive clearance is accepted."
                        ),
                        "inspection_request_id",
                    )
                others = self._current_clearances_for_request(inspection_request_id)
                terminals: List[HealthClearanceVersion] = []
                for other_id in sorted(others):
                    other = others[other_id]
                    if other.inspection_status in ("CLEARED", "HOLD"):
                        raise _Refusal(
                            "clearance_already_current",
                            (
                                f"Clearance {other_id} version {other.version} is current with inspection_status "
                                f"{other.inspection_status} for inspection_request_id {inspection_request_id}; "
                                "correct or withdraw it before starting a new clearance_id."
                            ),
                            "clearance_id",
                        )
                    if other.inspection_status in ("REJECTED", "WITHDRAWN"):
                        terminals.append(other)
                if terminals:
                    baseline_raw = max(
                        (row.inspected_at for row in terminals),
                        key=lambda text: _dt_or_min(text),
                    )
                version = 1
                supersedes: Optional[int] = None
            else:
                if current_version.inspection_status in ("REJECTED", "WITHDRAWN"):
                    raise _Refusal(
                        "terminal_clearance",
                        (
                            f"clearance_id {clearance_id} version {current_version.version} is terminal "
                            f"({current_version.inspection_status}); record a new clearance_id for further clearances."
                        ),
                        "clearance_id",
                    )
                allowed = {
                    "CLEARED": ("CLEARED", "WITHDRAWN"),
                    "HOLD": ("CLEARED", "REJECTED", "WITHDRAWN"),
                }[current_version.inspection_status]
                if inspection_status not in allowed:
                    raise _Refusal(
                        "invalid_transition",
                        (
                            f"A {current_version.inspection_status} clearance may only become "
                            f"{' or '.join(allowed)}."
                        ),
                        "inspection_status",
                    )
                if (
                    current_version.inspection_status == "HOLD"
                    and inspection_status == "CLEARED"
                ):
                    baseline_raw = current_version.inspected_at
                if (
                    current_version.inspection_status == "CLEARED"
                    and inspection_status == "CLEARED"
                ):
                    stale = True
                    if current_version.valid_through is not None and (
                        _parse_instant(current_version.valid_through, "valid_through") > now
                    ):
                        stale = False
                        for cited in current_version.source_examination_ids:
                            cited_row = self.config.examinations.get(cited)
                            if cited_row is None or cited_row.voided_at is not None:
                                stale = True
                                break
                    if stale:
                        baseline_raw = current_version.inspected_at
                version = current_version.version + 1
                supersedes = current_version.version

            latest: Optional[Examination] = None
            if inspection_status == "WITHDRAWN":
                if current_version is None:
                    raise _Refusal(
                        "invalid_transition",
                        "A WITHDRAWN clearance version requires an existing clearance to retire.",
                        "inspection_status",
                    )
                inspected_at = current_version.inspected_at
                source_ids = list(current_version.source_examination_ids)
            else:
                live = self._live_examinations(inspection_request_id)
                if not live:
                    raise _Refusal(
                        "no_live_examination",
                        (
                            f"No live examination exists on inspection_request_id {inspection_request_id}; "
                            f"record an examination before exporting {inspection_status}."
                        ),
                        "inspection_request_id",
                    )
                latest = live[-1]
                inspected_at = latest.examined_at
                source_ids = [latest.examination_id]
                if baseline_raw is not None:
                    baseline_dt = _parse_instant(baseline_raw, "inspected_at")
                    if not (_parse_instant(inspected_at, "inspected_at") > baseline_dt):
                        raise _Refusal(
                            "examination_required",
                            (
                                f"{inspection_status} for clearance {clearance_id} requires a live examination later "
                                f"than {baseline_raw} (the evidence this version supersedes); record a new examination first."
                            ),
                            "inspection_request_id",
                        )

            inspected_dt = _dt_or_min(inspected_at)
            if inspection_status == "CLEARED":
                if reason_code is not None:
                    raise _Refusal(
                        "invalid_reason_code",
                        "reason_code must be null when inspection_status is CLEARED.",
                        "reason_code",
                    )
                if valid_through is None:
                    raise _Refusal(
                        "missing_valid_through",
                        "valid_through is required when inspection_status is CLEARED.",
                        "valid_through",
                    )
                through_dt = _parse_instant(valid_through, "valid_through")
                if through_dt <= inspected_dt:
                    raise _Refusal(
                        "invalid_valid_through",
                        f"valid_through must be strictly later than inspected_at {inspected_at}.",
                        "valid_through",
                    )
                if through_dt <= now:
                    raise _Refusal(
                        "stale_valid_through",
                        f"valid_through must be later than current_time {self.config.current_time}.",
                        "valid_through",
                    )
                if withdrawal_reason is not None:
                    raise _Refusal(
                        "invalid_withdrawal_reason",
                        "withdrawal_reason must be null when inspection_status is CLEARED.",
                        "withdrawal_reason",
                    )
            elif inspection_status == "HOLD":
                if reason_code is None:
                    raise _Refusal(
                        "missing_reason_code",
                        "reason_code is required when inspection_status is HOLD.",
                        "reason_code",
                    )
                if reason_code not in self.config.reason_codes:
                    raise _Refusal(
                        "invalid_reason_code",
                        f"reason_code must be one of {sorted(self.config.reason_codes)}.",
                        "reason_code",
                    )
                if valid_through is None:
                    raise _Refusal(
                        "missing_valid_through",
                        "valid_through is required when inspection_status is HOLD as the re-check deadline.",
                        "valid_through",
                    )
                through_dt = _parse_instant(valid_through, "valid_through")
                if through_dt <= inspected_dt:
                    raise _Refusal(
                        "invalid_valid_through",
                        f"valid_through must be strictly later than inspected_at {inspected_at}.",
                        "valid_through",
                    )
                if through_dt <= now:
                    raise _Refusal(
                        "stale_valid_through",
                        f"valid_through must be later than current_time {self.config.current_time}.",
                        "valid_through",
                    )
                if withdrawal_reason is not None:
                    raise _Refusal(
                        "invalid_withdrawal_reason",
                        "withdrawal_reason must be null when inspection_status is HOLD.",
                        "withdrawal_reason",
                    )
            elif inspection_status == "REJECTED":
                if reason_code is None:
                    raise _Refusal(
                        "missing_reason_code",
                        "reason_code is required when inspection_status is REJECTED.",
                        "reason_code",
                    )
                if reason_code not in self.config.reason_codes:
                    raise _Refusal(
                        "invalid_reason_code",
                        f"reason_code must be one of {sorted(self.config.reason_codes)}.",
                        "reason_code",
                    )
                if valid_through is not None:
                    raise _Refusal(
                        "invalid_valid_through",
                        "valid_through must be null when inspection_status is REJECTED.",
                        "valid_through",
                    )
                if withdrawal_reason is not None:
                    raise _Refusal(
                        "invalid_withdrawal_reason",
                        "withdrawal_reason must be null when inspection_status is REJECTED.",
                        "withdrawal_reason",
                    )
            else:
                if valid_through is not None:
                    raise _Refusal(
                        "invalid_valid_through",
                        "valid_through must be null when inspection_status is WITHDRAWN.",
                        "valid_through",
                    )
                if not isinstance(withdrawal_reason, str) or not withdrawal_reason.strip():
                    raise _Refusal(
                        "missing_withdrawal_reason",
                        "withdrawal_reason must be a non-empty string when inspection_status is WITHDRAWN.",
                        "withdrawal_reason",
                    )
                if reason_code is not None and reason_code not in self.config.reason_codes:
                    raise _Refusal(
                        "invalid_reason_code",
                        f"reason_code must be null or one of {sorted(self.config.reason_codes)}.",
                        "reason_code",
                    )
                if request_cancelled and withdrawal_reason != request.cancellation_reason:
                    raise _Refusal(
                        "withdrawal_reason_mismatch",
                        (
                            f"The request cancellation_reason is {request.cancellation_reason!r}; "
                            "withdrawal_reason must equal it."
                        ),
                        "withdrawal_reason",
                    )

            license_row = self._active_license()
            if license_row is None:
                raise _Refusal(
                    "license_unavailable",
                    f"No active unexpired veterinarian licence exists at current_time {self.config.current_time}.",
                    "veterinarian_license_id",
                )

            record = HealthClearanceVersion(
                clearance_id=clearance_id,
                version_key=f"{clearance_id}#{version}",
                version=version,
                supersedes_version=supersedes,
                inspection_request_id=inspection_request_id,
                fair_id=request.fair_id,
                animal_id=request.animal_id,
                inspection_status=inspection_status,
                reason_code=reason_code,
                inspected_at=inspected_at,
                valid_through=valid_through if inspection_status in ("CLEARED", "HOLD") else None,
                veterinarian_license_id=license_row.license_id,
                withdrawal_reason=withdrawal_reason
                if inspection_status == "WITHDRAWN"
                else None,
                exported_at=self.config.current_time,
                source_examination_ids=source_ids,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.health_clearances[record.version_key] = record
            self._install(candidate)
            return self._clearance_wire(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_health_clearances(
        self,
        clearance_id: Optional[str] = None,
        inspection_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        inspection_status: Optional[ClearanceStatus] = None,
        current_only: bool = False,
    ) -> dict:
        """List clearance versions with currentness, evidence and validity flags.

        Ordered by clearance_id then version. current_only returns only the highest version per
        clearance_id. Computed flags are response-only; no state is written.

        Args:
            clearance_id: Exact clearance identifier filter; omit for all clearances.
            inspection_request_id: Exact request identifier filter; omit for all requests.
            animal_id: Exact animal identifier filter; omit for all animals.
            inspection_status: Version status filter: CLEARED, HOLD, REJECTED or WITHDRAWN.
            current_only: True returns only the current version per clearance_id; default False.

        Returns:
            total and clearances, each with the 12 wire fields plus exported_at,
            source_examination_ids, is_current, evidence_live, valid_now, request_status and
            request_cancellation_reason. Invalid filters return an error envelope.
        """
        try:
            if clearance_id is not None:
                _require_text(clearance_id, "clearance_id")
            if inspection_request_id is not None:
                _require_text(inspection_request_id, "inspection_request_id")
            if animal_id is not None:
                _require_text(animal_id, "animal_id")
            if inspection_status is not None and inspection_status not in CLEARANCE_STATUSES:
                raise _Refusal(
                    "invalid_filter",
                    f"inspection_status must be one of {CLEARANCE_STATUSES}.",
                    "inspection_status",
                )
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "invalid_filter", "current_only must be a boolean.", "current_only"
                )

            now = self._now()
            highest: Dict[str, int] = {}
            for row in self.config.health_clearances.values():
                highest[row.clearance_id] = max(
                    highest.get(row.clearance_id, 0), row.version
                )

            rows = sorted(
                self.config.health_clearances.values(),
                key=lambda row: (row.clearance_id, row.version),
            )
            payload = []
            for row in rows:
                if clearance_id is not None and row.clearance_id != clearance_id:
                    continue
                if (
                    inspection_request_id is not None
                    and row.inspection_request_id != inspection_request_id
                ):
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if inspection_status is not None and row.inspection_status != inspection_status:
                    continue
                is_current = row.version == highest.get(row.clearance_id, row.version)
                if current_only and not is_current:
                    continue

                evidence_live = bool(row.source_examination_ids)
                for cited in row.source_examination_ids:
                    cited_row = self.config.examinations.get(cited)
                    if cited_row is None or cited_row.voided_at is not None:
                        evidence_live = False
                        break

                request = self._current_receipt(row.inspection_request_id)
                request_status = request.request_status if request else None
                cancellation_reason = request.cancellation_reason if request else None
                valid_now = False
                if (
                    request is not None
                    and request.request_status == "REQUESTED"
                    and row.inspection_status == "CLEARED"
                    and row.valid_through is not None
                ):
                    try:
                        valid_now = (
                            _parse_instant(row.valid_through, "valid_through") > now
                        )
                    except _Refusal:
                        valid_now = False

                item = self._clearance_wire(row)
                item.update(
                    {
                        "exported_at": row.exported_at,
                        "source_examination_ids": list(row.source_examination_ids),
                        "is_current": is_current,
                        "evidence_live": evidence_live,
                        "valid_now": valid_now,
                        "request_status": request_status,
                        "request_cancellation_reason": cancellation_reason,
                    }
                )
                payload.append(item)
            return {"total": len(payload), "clearances": payload}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_examinations(
        self,
        examination_id: Optional[str] = None,
        inspection_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        include_voided: bool = True,
    ) -> dict:
        """List live and voided examination evidence, ordered by examined_at then id.

        Args:
            examination_id: Exact examination identifier filter; omit for all examinations.
            inspection_request_id: Exact request identifier filter; omit for all requests.
            animal_id: Exact animal identifier filter; omit for all animals.
            include_voided: True returns live and voided examinations; default True.

        Returns:
            total and examinations, each with examination_id, request and animal identifiers,
            examined_at, exam_location, species_observed, findings, reason_codes,
            examiner_license_id, voided_at and void_reason.
        """
        try:
            if examination_id is not None:
                _require_text(examination_id, "examination_id")
            if inspection_request_id is not None:
                _require_text(inspection_request_id, "inspection_request_id")
            if animal_id is not None:
                _require_text(animal_id, "animal_id")
            if not isinstance(include_voided, bool):
                raise _Refusal(
                    "invalid_filter", "include_voided must be a boolean.", "include_voided"
                )
            rows = sorted(
                self.config.examinations.values(),
                key=lambda row: (_dt_or_min(row.examined_at), row.examination_id),
            )
            payload = []
            for row in rows:
                if examination_id is not None and row.examination_id != examination_id:
                    continue
                if (
                    inspection_request_id is not None
                    and row.inspection_request_id != inspection_request_id
                ):
                    continue
                if animal_id is not None and row.animal_id != animal_id:
                    continue
                if not include_voided and row.voided_at is not None:
                    continue
                payload.append(self._examination_row(row))
            return {"total": len(payload), "examinations": payload}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_reference_data(self) -> dict:
        """Return the seeded fair, site, location, species, licence and reason-code references.

        Returns:
            fair and site objects plus locations, species, veterinarian_licenses and
            reason_codes arrays in catalogue order; no parameters and no state changes.
        """

        def ordered(mapping: Dict[str, object], preferred: List[str]) -> List[str]:
            keys = [key for key in preferred if key in mapping]
            keys.extend(sorted(key for key in mapping if key not in preferred))
            return keys

        fair = self.config.fair
        site = self.config.site
        return {
            "fair": {
                "fair_id": fair.fair_id,
                "name": fair.name,
                "start_date": fair.start_date,
                "end_date": fair.end_date,
                "time_zone": fair.time_zone,
            },
            "site": {
                "site_id": site.site_id,
                "name": site.name,
                "city": site.city,
                "state": site.state,
                "country": site.country,
            },
            "locations": [
                {
                    "location_id": self.config.locations[key].location_id,
                    "name": self.config.locations[key].name,
                }
                for key in ordered(self.config.locations, LOCATION_CODES)
            ],
            "species": [
                {
                    "species_code": self.config.species[key].species_code,
                    "name": self.config.species[key].name,
                }
                for key in ordered(self.config.species, SPECIES_CODES)
            ],
            "veterinarian_licenses": [
                {
                    "license_id": self.config.veterinarian_licenses[key].license_id,
                    "veterinarian_name": self.config.veterinarian_licenses[
                        key
                    ].veterinarian_name,
                    "state": self.config.veterinarian_licenses[key].state,
                    "expires_at": self.config.veterinarian_licenses[key].expires_at,
                    "active": self.config.veterinarian_licenses[key].active,
                }
                for key in ordered(self.config.veterinarian_licenses, [])
            ],
            "reason_codes": [
                {
                    "code": self.config.reason_codes[key].code,
                    "label": self.config.reason_codes[key].label,
                }
                for key in ordered(self.config.reason_codes, REASON_CODES)
            ],
        }


DATABASE_SCHEMA = [
    Fair,
    Site,
    Location,
    Species,
    VeterinarianLicense,
    ReasonCode,
    HealthInspectionRequestReceipt,
    Examination,
    HealthClearanceVersion,
    CedarCountyShowVetState,
]

TOOL_CLASS = CedarCountyShowVet
