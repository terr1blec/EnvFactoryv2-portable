"""PacificMailConsolidator: the postal consolidation hub supervisor's console for
Millbrook County's 2026 vote-by-mail returns. It imports versioned mail inductions,
records USPS dock acceptance and returned/undeliverable envelope scans, and exports
versioned return-envelope scans to RivertonBallotProcessing.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Fixed reference vocabularies
# --------------------------------------------------------------------------------------
FACILITY_CODES: List[str] = ["PMC-DOCK-01", "USPS-PDX-PDC", "USPS-MC-STA"]

NON_DELIVERY_REASON_CODES: List[str] = [
    "MOVED_LEFT_NO_ADDRESS",
    "NOT_DELIVERABLE_UNABLE_TO_FORWARD",
    "NO_SUCH_NUMBER",
    "NO_SUCH_STREET",
    "INSUFFICIENT_ADDRESS",
    "ATTEMPTED_NOT_KNOWN",
    "VACANT",
    "REFUSED",
    "UNCLAIMED",
    "DECEASED",
]

FacilityCode = Literal["PMC-DOCK-01", "USPS-PDX-PDC", "USPS-MC-STA"]
NonDeliveryReasonCode = Literal[
    "MOVED_LEFT_NO_ADDRESS",
    "NOT_DELIVERABLE_UNABLE_TO_FORWARD",
    "NO_SUCH_NUMBER",
    "NO_SUCH_STREET",
    "INSUFFICIENT_ADDRESS",
    "ATTEMPTED_NOT_KNOWN",
    "VACANT",
    "REFUSED",
    "UNCLAIMED",
    "DECEASED",
]
InductionStatus = Literal["INDUCTED"]
ReturnStatus = Literal["RETURNED", "UNDELIVERABLE"]
ScanStatus = Literal["ACTIVE", "SUPERSEDED", "VOID"]
EvidenceStatus = Literal["ACTIVE", "SUPERSEDED"]

_SERIAL_RE = re.compile(r"^MC-(\d{7})$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SCAN_ID_RE = re.compile(r"^RES-2026-(\d+)$")
LA_TZ = ZoneInfo("America/Los_Angeles")


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """Controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_FIELD_TYPE",
            f"{field} must be a string; received {type(value).__name__}.",
            field,
        )
    return value


def _require_id(value, field: str) -> str:
    _require_str(value, field)
    if value == "":
        raise _Refusal("INVALID_FIELD_TYPE", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_FIELD_TYPE",
            f"{field} must be an integer; received {type(value).__name__}.",
            field,
        )
    return value


def _serial_num(value) -> Optional[int]:
    if not isinstance(value, str):
        return None
    match = _SERIAL_RE.match(value)
    if match is None:
        return None
    return int(match.group(1))


def _induction_key(induction_id: str, induction_version: int) -> str:
    return f"{induction_id}#{induction_version}"


def _evidence_key(induction_id: str, induction_version: int, evidence_version: int) -> str:
    return f"{induction_id}#{induction_version}#{evidence_version}"


def _scan_key(scan_id: str, scan_version: int) -> str:
    return f"{scan_id}#{scan_version}"


def _iso_utc(instant: datetime) -> str:
    normalized = instant.astimezone(timezone.utc)
    if normalized.microsecond:
        return normalized.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return normalized.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_aware_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp string.",
            field,
        )
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} value {value!r} is not an ISO 8601 timestamp such as 2026-10-09T17:12:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} value {value!r} must carry a UTC offset, such as 2026-10-09T17:12:00Z.",
            field,
        )
    return parsed


def _parse_instant(value, field: str) -> datetime:
    """Parse a stored instant; any explicit offset is normalized to UTC."""
    return _parse_aware_instant(value, field).astimezone(timezone.utc)


def _parse_wire_instant(value, field: str):
    """Parse a caller instant, require UTC, and return (utc_datetime, canonical Z text)."""
    aware = _parse_aware_instant(value, field)
    if aware.utcoffset() != timedelta(0):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC instant; received {value!r} with UTC offset "
            f"{aware.utcoffset()}. Supply the same instant in UTC, such as {_iso_utc(aware)}.",
            field,
        )
    utc_instant = aware.astimezone(timezone.utc)
    return utc_instant, _iso_utc(utc_instant)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or _DATE_RE.match(value.strip()) is None:
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a calendar date formatted YYYY-MM-DD; received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal(
            "INVALID_DATE",
            f"{field} value {value!r} is not a real calendar date formatted YYYY-MM-DD.",
            field,
        )


def _la_local(utc_instant: datetime) -> datetime:
    return utc_instant.astimezone(LA_TZ)


def _la_date(utc_instant: datetime) -> date:
    return _la_local(utc_instant).date()


def _la_midnight_utc(local_date: date) -> datetime:
    midnight = datetime(local_date.year, local_date.month, local_date.day, tzinfo=LA_TZ)
    return midnight.astimezone(timezone.utc)


def _validate_pagination(limit, offset) -> None:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise _Refusal("INVALID_PAGINATION", "limit must be an integer between 1 and 100.", "limit")
    if isinstance(offset, bool) or not isinstance(offset, int):
        raise _Refusal("INVALID_PAGINATION", "offset must be an integer of at least 0.", "offset")
    if not 1 <= limit <= 100:
        raise _Refusal(
            "INVALID_PAGINATION",
            "limit must be between 1 and 100 and offset must be at least 0.",
            "limit",
        )
    if offset < 0:
        raise _Refusal(
            "INVALID_PAGINATION",
            "limit must be between 1 and 100 and offset must be at least 0.",
            "offset",
        )


def _build_record(model_cls, payload: dict):
    try:
        return model_cls.model_validate(payload)
    except ValidationError as exc:
        lines = str(exc).splitlines()
        detail = lines[1].strip() if len(lines) > 1 else lines[0]
        raise _Refusal("INVALID_RECORD", f"the record would be invalid: {detail}")


# --------------------------------------------------------------------------------------
# Reference records
# --------------------------------------------------------------------------------------
class ElectionCalendar(BaseModel):
    election_id: str = Field(default="ELE-2026-11", description="Shared election identifier.")
    jurisdiction_id: str = Field(default="JUR-MC-01", description="Shared jurisdiction identifier.")
    election_name: str = Field(
        default="2026 Millbrook Municipal General Election", description="Election name."
    )
    election_day: str = Field(default="2026-11-03", description="Election day (America/Los_Angeles).")
    mail_window_start: str = Field(
        default="2026-10-05",
        description="First day of the ballot mail window; earliest acceptable postmark date.",
    )
    mail_window_end: str = Field(
        default="2026-10-09", description="Last day of the ballot mail window."
    )
    production_due_date: str = Field(
        default="2026-09-25", description="Ballot production due date."
    )
    cure_deadline: str = Field(default="2026-11-10", description="Voter cure deadline.")
    certification_target: str = Field(
        default="2026-11-24", description="Canvass certification target date."
    )
    time_zone: str = Field(
        default="America/Los_Angeles",
        description="IANA time zone used for every calendar date and deadline.",
    )
    currency: str = Field(default="USD", description="Currency for monetary amounts.")


class Facility(BaseModel):
    facility_code: FacilityCode = Field(description="Postal facility code accepted on dock evidence.")
    name: str = Field(description="Facility name.")
    role: str = Field(description="Role of the facility in the induction workflow.")


class NonDeliveryReason(BaseModel):
    reason_code: NonDeliveryReasonCode = Field(
        description="DMM 507 non-delivery endorsement code; local only, never exported."
    )
    description: str = Field(description="Plain-language meaning of the endorsement.")


def _default_facilities() -> Dict[str, Facility]:
    return {
        "PMC-DOCK-01": Facility(
            facility_code="PMC-DOCK-01",
            name="Pacific Mail Consolidator dock 01",
            role="Hub dock where the county's ballot containers are tendered.",
        ),
        "USPS-PDX-PDC": Facility(
            facility_code="USPS-PDX-PDC",
            name="Portland Processing and Distribution Center",
            role="USPS entry facility for inducted ballot containers.",
        ),
        "USPS-MC-STA": Facility(
            facility_code="USPS-MC-STA",
            name="Millbrook Station delivery unit",
            role="USPS delivery unit that returns undeliverable ballot envelopes.",
        ),
    }


def _default_reasons() -> Dict[str, NonDeliveryReason]:
    descriptions = {
        "MOVED_LEFT_NO_ADDRESS": "Moved, Left No Address",
        "NOT_DELIVERABLE_UNABLE_TO_FORWARD": "Not Deliverable as Addressed - Unable to Forward",
        "NO_SUCH_NUMBER": "No Such Number",
        "NO_SUCH_STREET": "No Such Street",
        "INSUFFICIENT_ADDRESS": "Insufficient Address",
        "ATTEMPTED_NOT_KNOWN": "Attempted - Not Known",
        "VACANT": "Vacant",
        "REFUSED": "Refused",
        "UNCLAIMED": "Unclaimed",
        "DECEASED": "Deceased",
    }
    return {
        code: NonDeliveryReason(reason_code=code, description=descriptions[code])
        for code in NON_DELIVERY_REASON_CODES
    }


# --------------------------------------------------------------------------------------
# Operational records
# --------------------------------------------------------------------------------------
class MailInduction(BaseModel):
    induction_id: str = Field(description="Producer-assigned induction business ID.")
    induction_version: int = Field(ge=1, description="Version of this induction; highest is current.")
    manifest_id: str = Field(description="Producer mailing manifest ID, stored verbatim.")
    manifest_version: int = Field(ge=1, description="Producer manifest version, stored verbatim.")
    order_id: str = Field(description="Producer ballot production order ID, stored verbatim.")
    order_version: int = Field(ge=1, description="Producer production order version, stored verbatim.")
    envelope_serial_start: str = Field(
        pattern=r"^MC-\d{7}$", description="First envelope serial in the inducted range."
    )
    envelope_serial_end: str = Field(
        pattern=r"^MC-\d{7}$", description="Last envelope serial in the inducted range."
    )
    ballots_inducted: int = Field(ge=1, description="Integer ballots physically inducted.")
    induction_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Los_Angeles calendar date of the induction.",
    )
    status: InductionStatus = Field(
        default="INDUCTED", description="Always INDUCTED on the wire; currentness comes from version."
    )

    @model_validator(mode="after")
    def _check_serial_range(self):
        start = _serial_num(self.envelope_serial_start)
        end = _serial_num(self.envelope_serial_end)
        if start is None or end is None:
            raise ValueError("envelope serials must be formatted MC- plus seven digits")
        if start > end:
            raise ValueError(
                f"envelope_serial_start {self.envelope_serial_start} must not be greater than "
                f"envelope_serial_end {self.envelope_serial_end}"
            )
        size = end - start + 1
        if not 1 <= self.ballots_inducted <= size:
            raise ValueError(f"ballots_inducted must be an integer between 1 and {size}")
        return self


class USPSInductionRecord(BaseModel):
    evidence_version: int = Field(ge=1, description="Local dock evidence version; highest is current.")
    induction_id: str = Field(description="Imported induction this evidence supports.")
    induction_version: int = Field(ge=1, description="Exact imported induction version tendered.")
    facility_code: FacilityCode = Field(description="Postal facility where the containers were tendered.")
    inducted_at: str = Field(description="ISO 8601 UTC time of dock acceptance.")
    containers_presented: int = Field(ge=1, description="Integer containers presented at the dock.")
    containers_accepted: int = Field(ge=0, description="Integer containers accepted by USPS.")
    discrepancy_note: Optional[str] = Field(
        default=None, description="Optional operator note about a dock discrepancy."
    )
    status: EvidenceStatus = Field(
        default="ACTIVE", description="ACTIVE while current, SUPERSEDED after correction or supersession."
    )

    @model_validator(mode="after")
    def _check_containers(self):
        if self.containers_accepted > self.containers_presented:
            raise ValueError(
                f"containers_accepted {self.containers_accepted} exceeds "
                f"containers_presented {self.containers_presented}"
            )
        return self


class ReturnEnvelopeScan(BaseModel):
    scan_id: str = Field(description="Hub-assigned scan ID in the RES-2026-NNNN series.")
    scan_version: int = Field(ge=1, description="Version of this scan; highest is current.")
    envelope_id: str = Field(
        pattern=r"^MC-\d{7}$", description="Fixed-width MC envelope serial scanned at the hub."
    )
    election_id: Literal["ELE-2026-11"] = Field(
        default="ELE-2026-11", description="Election stamped from hub reference data."
    )
    received_at: str = Field(description="ISO 8601 UTC hub receipt time.")
    return_channel: Literal["USPS"] = Field(
        default="USPS", description="Return channel; always USPS from this member."
    )
    return_status: ReturnStatus = Field(description="RETURNED or UNDELIVERABLE.")
    postmark_date: Optional[str] = Field(
        default=None, description="Optional USPS postmark date in America/Los_Angeles."
    )
    status: ScanStatus = Field(
        default="ACTIVE",
        description="ACTIVE for a live current scan, SUPERSEDED for a prior version, VOID for a withdrawal.",
    )
    non_delivery_reason: Optional[NonDeliveryReasonCode] = Field(
        default=None,
        description="Local-only DMM 507 endorsement; required for UNDELIVERABLE, never exported.",
    )
    exported_at: Optional[str] = Field(
        default=None, description="Local-only time this version was exported to RivertonBallotProcessing."
    )

    @field_validator("postmark_date")
    @classmethod
    def _check_postmark(cls, value):
        if value is None:
            return value
        if _DATE_RE.match(value) is None:
            raise ValueError("postmark_date must be formatted YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def _check_reason(self):
        if self.return_status == "UNDELIVERABLE" and self.non_delivery_reason is None:
            raise ValueError("non_delivery_reason is required when return_status is UNDELIVERABLE")
        if self.return_status == "RETURNED" and self.non_delivery_reason is not None:
            raise ValueError("non_delivery_reason applies only when return_status is UNDELIVERABLE")
        return self


# --------------------------------------------------------------------------------------
# State model
# --------------------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T16:00:00+00:00",
        description="Hub clock; ISO 8601 UTC instant every write is stamped from.",
    )
    election_calendar: ElectionCalendar = Field(
        default_factory=ElectionCalendar, description="Fixed election calendar reference."
    )
    facilities: Dict[str, Facility] = Field(
        default_factory=_default_facilities,
        description="Allowed postal facility codes keyed by facility code.",
    )
    non_delivery_reasons: Dict[str, NonDeliveryReason] = Field(
        default_factory=_default_reasons,
        description="Allowed DMM 507 non-delivery endorsement codes keyed by reason code.",
    )
    mail_inductions: Dict[str, MailInduction] = Field(
        default_factory=dict,
        description="Imported mail induction versions keyed by '<induction_id>#<induction_version>'.",
    )
    usps_induction_records: Dict[str, USPSInductionRecord] = Field(
        default_factory=dict,
        description="Hub-local dock evidence versions keyed by '<induction_id>#<version>#<evidence_version>'.",
    )
    return_scans: Dict[str, ReturnEnvelopeScan] = Field(
        default_factory=dict,
        description="Return envelope scan versions keyed by '<scan_id>#<scan_version>'.",
    )


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": ["/mail_inductions", "/usps_induction_records", "/return_scans"],
    "advance": ["/mail_inductions"],
    "protected": [
        "/mail_inductions/*/induction_id",
        "/mail_inductions/*/induction_version",
        "/usps_induction_records/*/induction_id",
        "/usps_induction_records/*/induction_version",
        "/return_scans/*/scan_id",
        "/return_scans/*/scan_version",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authoring edits; raises ValueError, never mutates."""
    for reference_field in ("election_calendar", "facilities", "non_delivery_reasons"):
        if before.get(reference_field) != after.get(reference_field):
            raise ValueError(
                f"{reference_field} is fixed reference data and cannot be authored; "
                f"delete the edit to /{reference_field}."
            )

    inductions = after.get("mail_inductions") or {}
    seen_induction_pairs = {}
    ranges = []
    for key, record in inductions.items():
        pair = (record.get("induction_id"), record.get("induction_version"))
        if key != _induction_key(pair[0], pair[1]):
            raise ValueError(
                f"mail induction stored under {key} must be keyed "
                f"'{pair[0]}#{pair[1]}' from induction_id {pair[0]} and induction_version {pair[1]}."
            )
        if pair in seen_induction_pairs:
            raise ValueError(
                f"induction_id {pair[0]} version {pair[1]} appears under both "
                f"{seen_induction_pairs[pair]} and {key}; keep one row per version."
            )
        seen_induction_pairs[pair] = key
        start = _serial_num(record.get("envelope_serial_start"))
        end = _serial_num(record.get("envelope_serial_end"))
        if start is None or end is None or start > end:
            raise ValueError(
                f"induction {key} needs MC- plus seven-digit serials with start not greater than end; "
                f"received {record.get('envelope_serial_start')!r} and {record.get('envelope_serial_end')!r}."
            )
        size = end - start + 1
        ballots = record.get("ballots_inducted")
        if not isinstance(ballots, int) or isinstance(ballots, bool) or not 1 <= ballots <= size:
            raise ValueError(
                f"induction {key} ballots_inducted must be an integer between 1 and {size}; "
                f"received {ballots!r}."
            )
        ranges.append((start, end))

    scans = after.get("return_scans") or {}
    seen_scan_pairs = {}
    for key, record in scans.items():
        pair = (record.get("scan_id"), record.get("scan_version"))
        if key != _scan_key(pair[0], pair[1]):
            raise ValueError(
                f"return scan stored under {key} must be keyed "
                f"'{pair[0]}#{pair[1]}' from scan_id {pair[0]} and scan_version {pair[1]}."
            )
        if pair in seen_scan_pairs:
            raise ValueError(
                f"scan_id {pair[0]} version {pair[1]} appears under both "
                f"{seen_scan_pairs[pair]} and {key}; keep one row per version."
            )
        seen_scan_pairs[pair] = key
        if record.get("election_id") != (after.get("election_calendar") or {}).get("election_id"):
            raise ValueError(
                f"return scan {key} election_id must be "
                f"{(after.get('election_calendar') or {}).get('election_id')!r}; "
                f"received {record.get('election_id')!r}."
            )
        if mode == "seed" and key not in (before.get("return_scans") or {}):
            serial = _serial_num(record.get("envelope_id"))
            if serial is None or not any(start <= serial <= end for start, end in ranges):
                raise ValueError(
                    f"return scan {key} envelope_id {record.get('envelope_id')!r} must lie inside an "
                    f"authored mail induction envelope range."
                )

    evidence_keys = {}
    for key, record in (after.get("usps_induction_records") or {}).items():
        pair = (record.get("induction_id"), record.get("induction_version"))
        if pair not in seen_induction_pairs:
            raise ValueError(
                f"USPS induction evidence {key} references induction_id {pair[0]} version {pair[1]}, "
                f"which is not an imported mail induction in this state."
            )
        expected = _evidence_key(pair[0], pair[1], record.get("evidence_version"))
        if key != expected:
            raise ValueError(f"USPS induction evidence stored under {key} must be keyed {expected}.")
        if key in evidence_keys:
            raise ValueError(f"USPS induction evidence {key} is duplicated.")
        evidence_keys[key] = True

    if mode == "advance":
        before_inductions = before.get("mail_inductions") or {}
        for key, record in before_inductions.items():
            if key not in inductions:
                raise ValueError(
                    f"imported induction {key} is committed producer history and cannot be removed; "
                    f"keep the record verbatim."
                )
            if inductions[key] != record:
                raise ValueError(
                    f"imported induction {key} wire values are immutable once received; "
                    f"store a higher induction_version instead of editing it."
                )
        if (before.get("return_scans") or {}) != scans:
            raise ValueError(
                "return scans are hub user outcomes and are not writable in advance mode; "
                "leave /return_scans unchanged."
            )
        if (before.get("usps_induction_records") or {}) != (after.get("usps_induction_records") or {}):
            raise ValueError(
                "USPS dock evidence is hub user evidence and is not writable in advance mode; "
                "leave /usps_induction_records unchanged."
            )


# --------------------------------------------------------------------------------------
# Response serializers
# --------------------------------------------------------------------------------------
def _induction_wire(record: MailInduction) -> dict:
    return {
        "induction_id": record.induction_id,
        "induction_version": record.induction_version,
        "manifest_id": record.manifest_id,
        "manifest_version": record.manifest_version,
        "order_id": record.order_id,
        "order_version": record.order_version,
        "envelope_serial_start": record.envelope_serial_start,
        "envelope_serial_end": record.envelope_serial_end,
        "ballots_inducted": record.ballots_inducted,
        "induction_date": record.induction_date,
        "status": record.status,
    }


def _evidence_response(record: USPSInductionRecord) -> dict:
    out = {
        "evidence_version": record.evidence_version,
        "induction_id": record.induction_id,
        "induction_version": record.induction_version,
        "facility_code": record.facility_code,
        "inducted_at": record.inducted_at,
        "containers_presented": record.containers_presented,
        "containers_accepted": record.containers_accepted,
    }
    if record.discrepancy_note is not None:
        out["discrepancy_note"] = record.discrepancy_note
    out["status"] = record.status
    return out


def _scan_response(record: ReturnEnvelopeScan) -> dict:
    out = {
        "scan_id": record.scan_id,
        "scan_version": record.scan_version,
        "envelope_id": record.envelope_id,
        "election_id": record.election_id,
        "received_at": record.received_at,
        "return_channel": record.return_channel,
        "return_status": record.return_status,
    }
    if record.postmark_date is not None:
        out["postmark_date"] = record.postmark_date
    out["status"] = record.status
    if record.non_delivery_reason is not None:
        out["non_delivery_reason"] = record.non_delivery_reason
    if record.exported_at is not None:
        out["exported_at"] = record.exported_at
    return out


def _scan_wire(record: ReturnEnvelopeScan) -> dict:
    """Serialize the declared return-envelope scan wire with all of its fixed keys."""
    return {
        "scan_id": record.scan_id,
        "scan_version": record.scan_version,
        "envelope_id": record.envelope_id,
        "election_id": record.election_id,
        "received_at": record.received_at,
        "return_channel": record.return_channel,
        "return_status": record.return_status,
        "postmark_date": record.postmark_date,
        "status": record.status,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class PacificMailConsolidator:
    """Postal consolidation hub supervisor's console for Millbrook County vote-by-mail returns."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------ internal helpers ------------------------------
    def _now(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time, "current_time")
        except _Refusal:
            raise _Refusal(
                "INVALID_CLOCK", "current_time is not a valid ISO 8601 timestamp.", "current_time"
            )

    def _current_induction_versions(self) -> Dict[str, int]:
        versions: Dict[str, int] = {}
        for record in self.config.mail_inductions.values():
            known = versions.get(record.induction_id)
            if known is None or record.induction_version > known:
                versions[record.induction_id] = record.induction_version
        return versions

    def _current_induction_records(self) -> List[MailInduction]:
        versions = self._current_induction_versions()
        return [
            record
            for record in self.config.mail_inductions.values()
            if versions.get(record.induction_id) == record.induction_version
        ]

    def _matching_inductions(self, serial: int) -> List[MailInduction]:
        matches: List[MailInduction] = []
        for record in self._current_induction_records():
            start = _serial_num(record.envelope_serial_start)
            end = _serial_num(record.envelope_serial_end)
            if start is None or end is None:
                continue
            if record.status == "INDUCTED" and start <= serial <= end:
                matches.append(record)
        matches.sort(key=lambda row: (row.induction_id, row.induction_version))
        return matches

    def _current_evidence(
        self, induction_id: str, induction_version: int
    ) -> Optional[USPSInductionRecord]:
        rows = [
            record
            for record in self.config.usps_induction_records.values()
            if record.induction_id == induction_id
            and record.induction_version == induction_version
        ]
        if not rows:
            return None
        rows.sort(key=lambda row: row.evidence_version)
        return rows[-1]

    def _scan_versions(self, scan_id: str) -> List[ReturnEnvelopeScan]:
        rows = [
            record for record in self.config.return_scans.values() if record.scan_id == scan_id
        ]
        rows.sort(key=lambda row: row.scan_version)
        return rows

    def _current_scan_records(self) -> List[ReturnEnvelopeScan]:
        best: Dict[str, ReturnEnvelopeScan] = {}
        for record in self.config.return_scans.values():
            known = best.get(record.scan_id)
            if known is None or record.scan_version > known.scan_version:
                best[record.scan_id] = record
        return [best[scan_id] for scan_id in sorted(best)]

    def _active_scan_for_envelope(self, envelope_id: str) -> Optional[ReturnEnvelopeScan]:
        for record in self._current_scan_records():
            if record.status == "ACTIVE" and record.envelope_id == envelope_id:
                return record
        return None

    def _admission_failure(self, scan: ReturnEnvelopeScan) -> Optional[str]:
        """Return why a scan fails its current induction admission, or None when it passes."""
        serial = _serial_num(scan.envelope_id)
        matches = self._matching_inductions(serial) if serial is not None else []
        if not matches:
            return (
                f"envelope_id {scan.envelope_id} is not inside any current INDUCTED induction "
                f"serial range; correct the scan to an in-range envelope or void it."
            )
        if len(matches) > 1:
            described = ", ".join(
                f"{row.induction_id} version {row.induction_version}" for row in matches
            )
            return (
                f"envelope_id {scan.envelope_id} lies inside more than one current induction "
                f"range ({described}); correct the scan or void it."
            )
        induction = matches[0]
        received = _parse_instant(scan.received_at, "received_at")
        opening = _la_midnight_utc(_parse_date(induction.induction_date, "induction_date"))
        if received < opening:
            return (
                f"received_at {scan.received_at} precedes {_iso_utc(opening)}, the "
                f"America/Los_Angeles start of induction_date {induction.induction_date} of "
                f"induction_id {induction.induction_id} version {induction.induction_version}; "
                f"correct the receipt time or void the scan."
            )
        evidence = self._current_evidence(induction.induction_id, induction.induction_version)
        if evidence is not None and evidence.status == "ACTIVE":
            inducted = _parse_instant(evidence.inducted_at, "inducted_at")
            if received < inducted:
                return (
                    f"received_at {scan.received_at} precedes the recorded dock acceptance "
                    f"{evidence.inducted_at} of induction_id {induction.induction_id} version "
                    f"{induction.induction_version}; correct the receipt time or void the scan."
                )
        return None

    def _next_scan_id(self) -> str:
        taken = {record.scan_id for record in self.config.return_scans.values()}
        highest = 0
        for scan_id in taken:
            match = _SCAN_ID_RE.match(scan_id)
            if match is not None:
                highest = max(highest, int(match.group(1)))
        candidate_number = highest + 1
        while True:
            candidate = f"RES-2026-{candidate_number:04d}"
            if candidate not in taken:
                return candidate
            candidate_number += 1

    def _commit(self, updater: Callable[[dict], None]) -> None:
        state = self.config.model_dump()
        updater(state)
        try:
            new_config = MainModel.model_validate(state)
        except ValidationError as exc:
            lines = str(exc).splitlines()
            detail = lines[1].strip() if len(lines) > 1 else lines[0]
            raise _Refusal("INVALID_STATE", f"the change would store an invalid record: {detail}")
        self.config = new_config

    def _validate_scan_fields(
        self,
        envelope_id,
        received_at,
        return_status,
        postmark_date,
        non_delivery_reason,
        exclude_scan_id: Optional[str] = None,
    ) -> tuple:
        _require_id(envelope_id, "envelope_id")
        serial = _serial_num(envelope_id)
        if serial is None:
            raise _Refusal(
                "INVALID_ENVELOPE_SERIAL",
                f"envelope_id {envelope_id!r} must be formatted MC- plus seven digits, "
                f"for example MC-0001842.",
                "envelope_id",
            )
        if return_status not in ("RETURNED", "UNDELIVERABLE"):
            raise _Refusal(
                "INVALID_RETURN_STATUS",
                f"return_status must be RETURNED or UNDELIVERABLE; received {return_status!r}.",
                "return_status",
            )
        if return_status == "UNDELIVERABLE":
            if non_delivery_reason is None:
                raise _Refusal(
                    "NON_DELIVERY_REASON_REQUIRED",
                    "non_delivery_reason is required when return_status is UNDELIVERABLE; use one of "
                    + ", ".join(NON_DELIVERY_REASON_CODES)
                    + ".",
                    "non_delivery_reason",
                )
            if non_delivery_reason not in NON_DELIVERY_REASON_CODES:
                raise _Refusal(
                    "INVALID_NON_DELIVERY_REASON",
                    f"non_delivery_reason {non_delivery_reason!r} is not a DMM 507 endorsement on file; "
                    "use one of " + ", ".join(NON_DELIVERY_REASON_CODES) + ".",
                    "non_delivery_reason",
                )
        elif non_delivery_reason is not None:
            raise _Refusal(
                "INVALID_NON_DELIVERY_REASON",
                "non_delivery_reason applies only to UNDELIVERABLE scans; omit it when "
                "return_status is RETURNED.",
                "non_delivery_reason",
            )

        instant, canonical_received_at = _parse_wire_instant(received_at, "received_at")
        now = self._now()
        if instant > now:
            raise _Refusal(
                "RECEIVED_AT_IN_FUTURE",
                f"received_at {received_at} is later than the hub clock {self.config.current_time}.",
                "received_at",
            )

        matches = self._matching_inductions(serial)
        if not matches:
            raise _Refusal(
                "UNKNOWN_ENVELOPE",
                f"envelope_id {envelope_id} is not inside the serial range of any current "
                f"INDUCTED mail induction; record the mail induction first.",
                "envelope_id",
            )
        if len(matches) > 1:
            described = ", ".join(
                f"{row.induction_id} version {row.induction_version}" for row in matches
            )
            raise _Refusal(
                "AMBIGUOUS_ENVELOPE_RANGE",
                f"envelope_id {envelope_id} lies inside more than one current induction range "
                f"({described}); the hub cannot pick a custody source.",
                "envelope_id",
            )
        induction = matches[0]

        opening = _la_midnight_utc(_parse_date(induction.induction_date, "induction_date"))
        if instant < opening:
            raise _Refusal(
                "RECEIVED_BEFORE_INDUCTION",
                f"received_at must be on or after {_iso_utc(opening)}, the America/Los_Angeles start "
                f"of induction_date {induction.induction_date}.",
                "received_at",
            )

        evidence = self._current_evidence(induction.induction_id, induction.induction_version)
        if evidence is not None and evidence.status == "ACTIVE":
            inducted_instant = _parse_instant(evidence.inducted_at, "inducted_at")
            if instant < inducted_instant:
                raise _Refusal(
                    "RECEIVED_BEFORE_INDUCTION",
                    f"received_at {received_at} precedes the recorded dock acceptance "
                    f"{evidence.inducted_at} of induction_id {induction.induction_id} version "
                    f"{induction.induction_version}.",
                    "received_at",
                )

        if postmark_date is not None:
            postmark = _parse_date(postmark_date, "postmark_date")
            window_start = _parse_date(
                self.config.election_calendar.mail_window_start, "mail_window_start"
            )
            if postmark < window_start:
                raise _Refusal(
                    "POSTMARK_BEFORE_MAIL_WINDOW",
                    f"postmark_date must be on or after {self.config.election_calendar.mail_window_start}, "
                    f"the mail window start.",
                    "postmark_date",
                )
            local_receipt_date = _la_date(instant)
            if postmark > local_receipt_date:
                raise _Refusal(
                    "POSTMARK_AFTER_RECEIPT",
                    f"postmark_date must not be later than the America/Los_Angeles date of "
                    f"received_at ({local_receipt_date.isoformat()}).",
                    "postmark_date",
                )

        other = self._active_scan_for_envelope(envelope_id)
        if other is not None and other.scan_id != exclude_scan_id:
            raise _Refusal(
                "DUPLICATE_LIVE_SCAN",
                f"envelope_id {envelope_id} already has a current ACTIVE scan {other.scan_id} "
                f"version {other.scan_version}; correct or void that scan instead of recording a "
                f"second live scan.",
                "envelope_id",
            )
        return induction, canonical_received_at

    # ------------------------------ inbound handoff ------------------------------
    @tool
    def import_mail_induction(
        self,
        induction_id: str,
        induction_version: int,
        manifest_id: str,
        manifest_version: int,
        order_id: str,
        order_version: int,
        envelope_serial_start: str,
        envelope_serial_end: str,
        ballots_inducted: int,
        induction_date: str,
        status: InductionStatus,
    ) -> dict:
        """Store CascadeBallotPress's export_mail_induction wire as a new induction version.

        All eleven wire values are kept verbatim. induction_date must not be after the hub's
        current America/Los_Angeles date. An exact duplicate (induction_id, induction_version),
        a version at or below the current highest, a malformed MC serial range, or a
        ballots_inducted count outside 1..range size are refused with no write. A higher version
        becomes current, marks dock evidence tied to lower versions SUPERSEDED, and leaves return
        scans untouched. manifest_id and order_id are recorded without cross-validation.

        Args:
            induction_id: Producer induction business ID; versions of one induction share it.
            induction_version: Producer version, at least 1, must exceed the current highest.
            manifest_id: Producer mailing manifest ID, stored verbatim.
            manifest_version: Producer manifest version, at least 1.
            order_id: Producer ballot production order ID, stored verbatim.
            order_version: Producer production order version, at least 1.
            envelope_serial_start: First inducted serial, formatted MC- plus seven digits.
            envelope_serial_end: Last inducted serial, same format, not lower than the start.
            ballots_inducted: Integer ballots inducted, greater than 0 and within the range size.
            induction_date: America/Los_Angeles calendar date YYYY-MM-DD, not in the future.
            status: Must be INDUCTED.

        Returns:
            The stored wire record with induction_id, induction_version, manifest_id,
            manifest_version, order_id, order_version, envelope_serial_start,
            envelope_serial_end, ballots_inducted, induction_date and status.
        """
        try:
            _require_id(induction_id, "induction_id")
            induction_version = _require_int(induction_version, "induction_version")
            _require_id(manifest_id, "manifest_id")
            manifest_version = _require_int(manifest_version, "manifest_version")
            _require_id(order_id, "order_id")
            order_version = _require_int(order_version, "order_version")
            ballots_inducted = _require_int(ballots_inducted, "ballots_inducted")

            if induction_version < 1:
                raise _Refusal(
                    "INVALID_INDUCTION_VERSION",
                    f"induction_version must be an integer of at least 1; received {induction_version}.",
                    "induction_version",
                )
            if manifest_version < 1:
                raise _Refusal(
                    "INVALID_MANIFEST_VERSION",
                    f"manifest_version must be an integer of at least 1; received {manifest_version}.",
                    "manifest_version",
                )
            if order_version < 1:
                raise _Refusal(
                    "INVALID_ORDER_VERSION",
                    f"order_version must be an integer of at least 1; received {order_version}.",
                    "order_version",
                )
            if status != "INDUCTED":
                raise _Refusal(
                    "INVALID_STATUS",
                    f"status must be INDUCTED on this wire; received {status!r}.",
                    "status",
                )

            start = _serial_num(envelope_serial_start)
            if start is None:
                raise _Refusal(
                    "INVALID_ENVELOPE_SERIAL",
                    f"envelope_serial_start {envelope_serial_start!r} must be formatted MC- plus "
                    f"seven digits, for example MC-0000001.",
                    "envelope_serial_start",
                )
            end = _serial_num(envelope_serial_end)
            if end is None:
                raise _Refusal(
                    "INVALID_ENVELOPE_SERIAL",
                    f"envelope_serial_end {envelope_serial_end!r} must be formatted MC- plus "
                    f"seven digits, for example MC-0008340.",
                    "envelope_serial_end",
                )
            if start > end:
                raise _Refusal(
                    "INVALID_ENVELOPE_RANGE",
                    f"envelope_serial_start {envelope_serial_start} must not be greater than "
                    f"envelope_serial_end {envelope_serial_end}.",
                    "envelope_serial_start",
                )
            range_size = end - start + 1
            if not 1 <= ballots_inducted <= range_size:
                raise _Refusal(
                    "INVALID_BALLOTS_INDUCTED",
                    f"ballots_inducted must be an integer between 1 and {range_size} for the serial "
                    f"range {envelope_serial_start} through {envelope_serial_end}; "
                    f"received {ballots_inducted}.",
                    "ballots_inducted",
                )

            induction_day = _parse_date(induction_date, "induction_date")
            now = self._now()
            if induction_day > _la_date(now):
                raise _Refusal(
                    "INDUCTION_DATE_IN_FUTURE",
                    f"induction_date {induction_date} is after the hub's current "
                    f"America/Los_Angeles date {_la_date(now).isoformat()}; the wire asserts a "
                    f"completed induction.",
                    "induction_date",
                )

            key = _induction_key(induction_id, induction_version)
            if key in self.config.mail_inductions:
                raise _Refusal(
                    "DUPLICATE_INDUCTION_VERSION",
                    f"induction_id {induction_id} version {induction_version} already exists; "
                    f"no write was made.",
                    "induction_version",
                )
            current_version = self._current_induction_versions().get(induction_id)
            if current_version is not None and induction_version < current_version:
                raise _Refusal(
                    "STALE_INDUCTION_VERSION",
                    f"induction_id {induction_id} current version is {current_version}; version "
                    f"{induction_version} is stale and no write was made.",
                    "induction_version",
                )

            record = _build_record(
                MailInduction,
                {
                    "induction_id": induction_id,
                    "induction_version": induction_version,
                    "manifest_id": manifest_id,
                    "manifest_version": manifest_version,
                    "order_id": order_id,
                    "order_version": order_version,
                    "envelope_serial_start": envelope_serial_start,
                    "envelope_serial_end": envelope_serial_end,
                    "ballots_inducted": ballots_inducted,
                    "induction_date": induction_date,
                    "status": status,
                },
            )
            stored = record.model_dump()

            def updater(state: dict) -> None:
                state["mail_inductions"][key] = dict(stored)
                for evidence in state["usps_induction_records"].values():
                    if (
                        evidence["induction_id"] == induction_id
                        and evidence["induction_version"] < induction_version
                        and evidence["status"] == "ACTIVE"
                    ):
                        evidence["status"] = "SUPERSEDED"

            self._commit(updater)
        except _Refusal as refusal:
            return refusal.envelope()
        return _induction_wire(self.config.mail_inductions[key])

    # ------------------------------ dock evidence ------------------------------
    @tool
    def record_usps_induction(
        self,
        induction_id: str,
        induction_version: int,
        facility_code: FacilityCode,
        inducted_at: str,
        containers_presented: int,
        containers_accepted: int,
        discrepancy_note: Optional[str] = None,
    ) -> dict:
        """Record the hub's physical USPS dock acceptance for a current imported induction version.

        The induction version must be the current highest for that induction_id. facility_code
        must be a known postal facility code, inducted_at an ISO 8601 UTC instant that is not in
        the future and not before the America/Los_Angeles start of induction_date, and
        containers_accepted must not exceed containers_presented. A second call for the same
        induction version is a correction: it must change a field, becomes the next
        evidence_version, and supersedes the prior evidence version. inducted_at may not postdate
        the earliest received_at of current ACTIVE scans inside the induction range.

        Args:
            induction_id: Imported induction business ID.
            induction_version: Exact current induction version being tendered.
            facility_code: PMC-DOCK-01, USPS-PDX-PDC or USPS-MC-STA.
            inducted_at: ISO 8601 UTC dock acceptance time.
            containers_presented: Integer containers presented, at least 1.
            containers_accepted: Integer containers accepted, 0 through containers_presented.
            discrepancy_note: Optional operator note; omission clears any prior note.

        Returns:
            The evidence record with evidence_version, induction_id, induction_version,
            facility_code, inducted_at, containers_presented, containers_accepted,
            discrepancy_note when present, and status.
        """
        try:
            _require_id(induction_id, "induction_id")
            induction_version = _require_int(induction_version, "induction_version")
            containers_presented = _require_int(containers_presented, "containers_presented")
            containers_accepted = _require_int(containers_accepted, "containers_accepted")
            if discrepancy_note is not None:
                _require_str(discrepancy_note, "discrepancy_note")
            if facility_code not in FACILITY_CODES:
                raise _Refusal(
                    "INVALID_FACILITY_CODE",
                    f"facility_code must be one of {', '.join(FACILITY_CODES)}; "
                    f"received {facility_code!r}.",
                    "facility_code",
                )
            if containers_presented < 1:
                raise _Refusal(
                    "INVALID_CONTAINER_COUNT",
                    f"containers_presented must be an integer of at least 1; "
                    f"received {containers_presented}.",
                    "containers_presented",
                )
            if not 0 <= containers_accepted <= containers_presented:
                raise _Refusal(
                    "INVALID_CONTAINER_COUNT",
                    f"containers_accepted must be an integer between 0 and {containers_presented}; "
                    f"received {containers_accepted}.",
                    "containers_accepted",
                )

            induction = self.config.mail_inductions.get(
                _induction_key(induction_id, induction_version)
            )
            if induction is None:
                raise _Refusal(
                    "UNKNOWN_INDUCTION",
                    f"induction_id {induction_id} version {induction_version} has not been imported.",
                    "induction_version",
                )
            current_version = self._current_induction_versions().get(induction_id)
            if current_version != induction_version:
                raise _Refusal(
                    "NOT_CURRENT_INDUCTION_VERSION",
                    f"induction_id {induction_id} current version is {current_version}; dock evidence "
                    f"may only be recorded for the current version.",
                    "induction_version",
                )

            instant, canonical_inducted_at = _parse_wire_instant(inducted_at, "inducted_at")
            now = self._now()
            if instant > now:
                raise _Refusal(
                    "INDUCTED_AT_IN_FUTURE",
                    f"inducted_at {inducted_at} is later than the hub clock {self.config.current_time}.",
                    "inducted_at",
                )
            opening = _la_midnight_utc(_parse_date(induction.induction_date, "induction_date"))
            if instant < opening:
                raise _Refusal(
                    "INDUCTED_AT_BEFORE_INDUCTION_DATE",
                    f"inducted_at must be on or after {_iso_utc(opening)}, the America/Los_Angeles "
                    f"start of induction_date {induction.induction_date}.",
                    "inducted_at",
                )

            range_start = _serial_num(induction.envelope_serial_start)
            range_end = _serial_num(induction.envelope_serial_end)
            if range_start is not None and range_end is not None:
                for scan in self._current_scan_records():
                    if scan.status != "ACTIVE":
                        continue
                    serial = _serial_num(scan.envelope_id)
                    if serial is None or not range_start <= serial <= range_end:
                        continue
                    scan_instant = _parse_instant(scan.received_at, "received_at")
                    if instant > scan_instant:
                        raise _Refusal(
                            "INDUCTION_AFTER_SCAN",
                            f"inducted_at {inducted_at} would postdate received_at {scan.received_at} "
                            f"of current scan {scan.scan_id} version {scan.scan_version} for "
                            f"envelope_id {scan.envelope_id}; correct that scan first.",
                            "inducted_at",
                        )

            prior = self._current_evidence(induction_id, induction_version)
            if prior is None:
                evidence_version = 1
            else:
                evidence_version = prior.evidence_version + 1
                prior_instant = _parse_instant(prior.inducted_at, "inducted_at")
                unchanged = (
                    prior.facility_code == facility_code
                    and prior_instant == instant
                    and prior.containers_presented == containers_presented
                    and prior.containers_accepted == containers_accepted
                    and (prior.discrepancy_note or None) == (discrepancy_note or None)
                )
                if unchanged:
                    raise _Refusal(
                        "NO_CHANGE",
                        f"the submitted dock evidence matches current evidence_version "
                        f"{prior.evidence_version} for induction_id {induction_id} version "
                        f"{induction_version}; no write was made.",
                        "inducted_at",
                    )

            record = _build_record(
                USPSInductionRecord,
                {
                    "evidence_version": evidence_version,
                    "induction_id": induction_id,
                    "induction_version": induction_version,
                    "facility_code": facility_code,
                    "inducted_at": canonical_inducted_at,
                    "containers_presented": containers_presented,
                    "containers_accepted": containers_accepted,
                    "discrepancy_note": discrepancy_note,
                    "status": "ACTIVE",
                },
            )
            stored = record.model_dump()
            new_key = _evidence_key(induction_id, induction_version, evidence_version)

            def updater(state: dict) -> None:
                for evidence in state["usps_induction_records"].values():
                    if (
                        evidence["induction_id"] == induction_id
                        and evidence["induction_version"] == induction_version
                        and evidence["status"] == "ACTIVE"
                    ):
                        evidence["status"] = "SUPERSEDED"
                state["usps_induction_records"][new_key] = dict(stored)

            self._commit(updater)
        except _Refusal as refusal:
            return refusal.envelope()
        return _evidence_response(self.config.usps_induction_records[new_key])

    # ------------------------------ return scans ------------------------------
    @tool
    def record_return_scan(
        self,
        envelope_id: str,
        received_at: str,
        return_status: ReturnStatus,
        postmark_date: Optional[str] = None,
        non_delivery_reason: Optional[NonDeliveryReasonCode] = None,
    ) -> dict:
        """Record a USPS return or undeliverable ballot envelope scan at the consolidation hub.

        The envelope serial must fall inside exactly one current INDUCTED induction range.
        received_at must not be in the future, must be on or after the America/Los_Angeles start
        of that induction_date and on or after its recorded dock acceptance. postmark_date, when
        supplied, must be between the mail window start 2026-10-05 and the local date of
        received_at; it is never used to reject a late ballot. An envelope that already has a
        current ACTIVE scan is refused. A RES-2026-NNNN scan_id is allocated, the scan is created
        at version 1 with status ACTIVE, channel USPS and election ELE-2026-11, unexported.

        Args:
            envelope_id: MC- plus seven-digit envelope serial, for example MC-0001842.
            received_at: ISO 8601 UTC hub receipt time.
            return_status: RETURNED or UNDELIVERABLE.
            postmark_date: Optional America/Los_Angeles postmark date YYYY-MM-DD.
            non_delivery_reason: Required DMM 507 reason code for UNDELIVERABLE; omit for RETURNED.

        Returns:
            The working scan with scan_id, scan_version, envelope_id, election_id, received_at,
            return_channel, return_status, postmark_date when present, status ACTIVE and
            non_delivery_reason when present. Export it next with export_return_envelope_scan.
        """
        try:
            _induction, canonical_received_at = self._validate_scan_fields(
                envelope_id, received_at, return_status, postmark_date, non_delivery_reason
            )
            scan_id = self._next_scan_id()
            record = _build_record(
                ReturnEnvelopeScan,
                {
                    "scan_id": scan_id,
                    "scan_version": 1,
                    "envelope_id": envelope_id,
                    "election_id": self.config.election_calendar.election_id,
                    "received_at": canonical_received_at,
                    "return_channel": "USPS",
                    "return_status": return_status,
                    "postmark_date": postmark_date,
                    "status": "ACTIVE",
                    "non_delivery_reason": non_delivery_reason,
                    "exported_at": None,
                },
            )
            stored = record.model_dump()
            new_key = _scan_key(scan_id, 1)

            def updater(state: dict) -> None:
                state["return_scans"][new_key] = dict(stored)

            self._commit(updater)
        except _Refusal as refusal:
            return refusal.envelope()
        return _scan_response(self.config.return_scans[new_key])

    @tool
    def correct_return_scan(
        self,
        scan_id: str,
        envelope_id: str,
        received_at: str,
        return_status: ReturnStatus,
        postmark_date: Optional[str] = None,
        non_delivery_reason: Optional[NonDeliveryReasonCode] = None,
    ) -> dict:
        """Replace the current values of a return scan, including a misidentified envelope.

        Supply complete replacement values; omitting postmark_date or non_delivery_reason clears
        that optional field. The current version must not be VOID, at least one value must
        change, and the replacement is validated with the same envelope-range, causal-time,
        postmark, return_status and non_delivery_reason rules as record_return_scan, including
        that a newly named envelope has no other current ACTIVE scan. Before the current version
        is exported the amendment happens in place at the same scan_version; after export it
        becomes the next scan_version with the prior version SUPERSEDED. The hub never marks a
        version SUPERSEDED on Riverton's behalf.

        Args:
            scan_id: Hub-assigned scan ID whose current version is being replaced.
            envelope_id: Complete replacement MC- plus seven-digit serial, inside a current range.
            received_at: Complete replacement ISO 8601 UTC receipt time.
            return_status: Complete replacement status, RETURNED or UNDELIVERABLE.
            postmark_date: Optional replacement postmark date YYYY-MM-DD; omission clears it.
            non_delivery_reason: Required DMM 507 reason for UNDELIVERABLE; omit for RETURNED.

        Returns:
            The current scan version with its wire fields, local non_delivery_reason and
            exported_at when present, and status; export it with export_return_envelope_scan.
        """
        try:
            _require_id(scan_id, "scan_id")
            versions = self._scan_versions(scan_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_SCAN", f"scan_id {scan_id} does not exist; no write was made.", "scan_id"
                )
            current = versions[-1]
            if current.status == "VOID":
                raise _Refusal(
                    "SCAN_VOID",
                    f"scan_id {scan_id} version {current.scan_version} is VOID and cannot be "
                    f"corrected; record a new return scan instead.",
                    "scan_id",
                )
            _induction, canonical_received_at = self._validate_scan_fields(
                envelope_id,
                received_at,
                return_status,
                postmark_date,
                non_delivery_reason,
                exclude_scan_id=scan_id,
            )
            unchanged = (
                current.envelope_id == envelope_id
                and _parse_instant(current.received_at, "received_at")
                == _parse_instant(received_at, "received_at")
                and current.return_status == return_status
                and (current.postmark_date or None) == (postmark_date or None)
                and (current.non_delivery_reason or None) == (non_delivery_reason or None)
            )
            if unchanged:
                raise _Refusal(
                    "NO_CHANGE",
                    f"the submitted replacement matches scan_id {scan_id} version "
                    f"{current.scan_version}; no write was made.",
                    "scan_id",
                )

            payload = current.model_dump()
            payload.update(
                {
                    "envelope_id": envelope_id,
                    "received_at": canonical_received_at,
                    "return_status": return_status,
                    "postmark_date": postmark_date,
                    "non_delivery_reason": non_delivery_reason,
                    "status": "ACTIVE",
                    "exported_at": None,
                }
            )
            in_place = current.exported_at is None
            if in_place:
                payload["scan_version"] = current.scan_version
                record = _build_record(ReturnEnvelopeScan, payload)
                old_key = _scan_key(scan_id, current.scan_version)
                stored = record.model_dump()

                def updater(state: dict) -> None:
                    state["return_scans"][old_key] = dict(stored)

            else:
                payload["scan_version"] = current.scan_version + 1
                record = _build_record(ReturnEnvelopeScan, payload)
                old_key = _scan_key(scan_id, current.scan_version)
                new_key = _scan_key(scan_id, record.scan_version)
                stored = record.model_dump()

                def updater(state: dict) -> None:
                    state["return_scans"][old_key]["status"] = "SUPERSEDED"
                    state["return_scans"][new_key] = dict(stored)

            self._commit(updater)
        except _Refusal as refusal:
            return refusal.envelope()
        return _scan_response(self.config.return_scans[_scan_key(scan_id, record.scan_version)])

    @tool
    def void_return_scan(self, scan_id: str) -> dict:
        """Withdraw a current return scan that should never have stood, preserving its history.

        Use this for a non-ballot piece, a destroyed envelope or a wholly misidentified piece. If
        the current version was never exported it is marked VOID in place at the same
        scan_version; if it was exported, a new scan_version copies the fields with status VOID
        and the prior version becomes SUPERSEDED. A VOID is only exportable as a withdrawal when
        some earlier version of that scan_id was already exported; otherwise it stays local. No
        reason field is added and no Riverton acceptance is inferred.

        Args:
            scan_id: Hub-assigned scan ID whose current version is being withdrawn.

        Returns:
            The current scan version with its wire fields, status VOID, local
            non_delivery_reason and exported_at when present.
        """
        try:
            _require_id(scan_id, "scan_id")
            versions = self._scan_versions(scan_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_SCAN", f"scan_id {scan_id} does not exist; no write was made.", "scan_id"
                )
            current = versions[-1]
            if current.status == "VOID":
                raise _Refusal(
                    "ALREADY_VOID",
                    f"scan_id {scan_id} version {current.scan_version} is already VOID; "
                    f"no write was made.",
                    "scan_id",
                )

            payload = current.model_dump()
            payload.update({"status": "VOID", "exported_at": None})
            old_key = _scan_key(scan_id, current.scan_version)
            if current.exported_at is None:
                payload["scan_version"] = current.scan_version
                record = _build_record(ReturnEnvelopeScan, payload)
                stored = record.model_dump()

                def updater(state: dict) -> None:
                    state["return_scans"][old_key] = dict(stored)

            else:
                payload["scan_version"] = current.scan_version + 1
                record = _build_record(ReturnEnvelopeScan, payload)
                new_key = _scan_key(scan_id, record.scan_version)
                stored = record.model_dump()

                def updater(state: dict) -> None:
                    state["return_scans"][old_key]["status"] = "SUPERSEDED"
                    state["return_scans"][new_key] = dict(stored)

            self._commit(updater)
        except _Refusal as refusal:
            return refusal.envelope()
        return _scan_response(self.config.return_scans[_scan_key(scan_id, record.scan_version)])

    # ------------------------------ outbound handoff ------------------------------
    @tool
    def export_return_envelope_scan(self, scan_id: str, scan_version: int) -> dict:
        """Emit the current return scan version as the export_return_envelope_scan wire to Riverton.

        The supplied scan_version must be the current highest for that scan_id, and that version
        must not already have been exported. An ACTIVE current version must still lie inside a
        current INDUCTED induction range and its received_at must not precede that induction's
        America/Los_Angeles date opening or its active dock acceptance; an inadmissible scan is
        refused with RANGE_MISMATCH and must be corrected or voided first. A VOID current version
        is exportable only when an earlier version of the same scan_id was exported. On success
        the version is stamped exported at
        the hub clock and the flat nine-key wire is returned, always carrying postmark_date (null
        when none was recorded); local fields such as non_delivery_reason and the export stamp are
        never sent. The hub cannot know whether Riverton already accepted
        the envelope, so corrections and voids are always new versions.

        Args:
            scan_id: Hub-assigned scan ID to export.
            scan_version: Exact current highest scan version to export; stale versions are refused.

        Returns:
            The flat wire with scan_id, scan_version, envelope_id, election_id, received_at,
            return_channel, return_status, postmark_date and status; postmark_date is null on the
            wire when no postmark was recorded, so all nine wire keys are always present.
        """
        try:
            _require_id(scan_id, "scan_id")
            scan_version = _require_int(scan_version, "scan_version")
            versions = self._scan_versions(scan_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_SCAN", f"scan_id {scan_id} does not exist; no write was made.", "scan_id"
                )
            current = versions[-1]
            if scan_version != current.scan_version:
                raise _Refusal(
                    "STALE_SCAN_VERSION",
                    f"scan_id {scan_id} version {scan_version} is not current; the current version is "
                    f"{current.scan_version}.",
                    "scan_version",
                )
            if current.exported_at is not None:
                raise _Refusal(
                    "DUPLICATE_EXPORT",
                    f"scan_id {scan_id} version {current.scan_version} was already exported at "
                    f"{current.exported_at}; no write was made.",
                    "scan_version",
                )
            if current.status == "VOID":
                if not any(version.exported_at is not None for version in versions):
                    raise _Refusal(
                        "NOTHING_TO_EXPORT",
                        f"scan_id {scan_id} version {current.scan_version} is a local-only VOID and no "
                        f"version of this scan was ever exported; nothing to send to "
                        f"RivertonBallotProcessing.",
                        "scan_id",
                    )
            else:
                failure = self._admission_failure(current)
                if failure is not None:
                    raise _Refusal("RANGE_MISMATCH", failure, "scan_id")

            export_stamp = self.config.current_time
            key = _scan_key(scan_id, current.scan_version)

            def updater(state: dict) -> None:
                state["return_scans"][key]["exported_at"] = export_stamp

            self._commit(updater)
        except _Refusal as refusal:
            return refusal.envelope()
        return _scan_wire(self.config.return_scans[key])

    # ------------------------------ readback ------------------------------
    @tool
    def list_mail_inductions(
        self,
        induction_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Page imported mail induction versions with every wire field and their currentness.

        Items are sorted by induction_id ascending and induction_version descending. Every wire
        value is returned verbatim plus is_current, true only for the highest induction_version of
        that induction_id. An unknown induction_id yields an empty page, not an error.

        Args:
            induction_id: Optional exact induction business ID filter.
            current_only: When true, return only the highest version per induction_id.
            limit: Page size from 1 through 100; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items, total, limit, offset and has_more; each item carries induction_id,
            induction_version, manifest_id, manifest_version, order_id, order_version,
            envelope_serial_start, envelope_serial_end, ballots_inducted, induction_date, status
            and is_current.
        """
        try:
            _validate_pagination(limit, offset)
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "INVALID_FILTER", "current_only must be a boolean.", "current_only"
                )
            if induction_id is not None:
                _require_str(induction_id, "induction_id")
            current_versions = self._current_induction_versions()
            rows = sorted(
                self.config.mail_inductions.values(),
                key=lambda row: (row.induction_id, -row.induction_version),
            )
            items: List[dict] = []
            for row in rows:
                if induction_id is not None and row.induction_id != induction_id:
                    continue
                is_current = current_versions.get(row.induction_id) == row.induction_version
                if current_only and not is_current:
                    continue
                item = _induction_wire(row)
                item["is_current"] = is_current
                items.append(item)
            total = len(items)
            page = items[offset : offset + limit]
            return {
                "items": page,
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_more": offset + len(page) < total,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_usps_induction_records(
        self,
        induction_id: Optional[str] = None,
        induction_version: Optional[int] = None,
        status: Optional[EvidenceStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Page hub-local USPS dock evidence and its correction history.

        Items are sorted by induction_id ascending, induction_version descending and
        evidence_version descending, so the current ACTIVE evidence for an induction version is
        listed first.

        Args:
            induction_id: Optional exact induction business ID filter.
            induction_version: Optional exact induction version filter.
            status: Optional evidence status filter, ACTIVE or SUPERSEDED.
            limit: Page size from 1 through 100; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items, total, limit, offset and has_more; each item carries evidence_version,
            induction_id, induction_version, facility_code, inducted_at, containers_presented,
            containers_accepted, discrepancy_note when present, and status.
        """
        try:
            _validate_pagination(limit, offset)
            if induction_id is not None:
                _require_str(induction_id, "induction_id")
            if induction_version is not None:
                induction_version = _require_int(induction_version, "induction_version")
            if status is not None and status not in ("ACTIVE", "SUPERSEDED"):
                raise _Refusal(
                    "INVALID_FILTER",
                    f"status must be ACTIVE or SUPERSEDED; received {status!r}.",
                    "status",
                )
            rows = sorted(
                self.config.usps_induction_records.values(),
                key=lambda row: (row.induction_id, -row.induction_version, -row.evidence_version),
            )
            items: List[dict] = []
            for row in rows:
                if induction_id is not None and row.induction_id != induction_id:
                    continue
                if induction_version is not None and row.induction_version != induction_version:
                    continue
                if status is not None and row.status != status:
                    continue
                items.append(_evidence_response(row))
            total = len(items)
            page = items[offset : offset + limit]
            return {
                "items": page,
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_more": offset + len(page) < total,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_return_scans(
        self,
        scan_id: Optional[str] = None,
        envelope_id: Optional[str] = None,
        election_id: Optional[str] = None,
        return_status: Optional[ReturnStatus] = None,
        status: Optional[ScanStatus] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Page return-scan history, including undeliverable exceptions and export state.

        Items are sorted by scan_id ascending and scan_version descending. Every wire field is
        returned verbatim; postmark_date, local non_delivery_reason and exported_at appear only
        when present, with is_current true for the highest scan_version of a scan_id,
        in_current_induction_range flagging a serial that fell outside every current induction
        range after a later correction, and date_admissible false when received_at precedes the
        matched induction's America/Los_Angeles date opening or its active dock acceptance. Such
        scans are flagged, never voided, and the read infers nothing about Riverton acceptance.
        Filter return_status by UNDELIVERABLE for the undeliverable-exception view.

        Args:
            scan_id: Optional exact scan business ID filter.
            envelope_id: Optional exact envelope serial filter.
            election_id: Optional election filter; the hub holds ELE-2026-11.
            return_status: Optional filter, RETURNED or UNDELIVERABLE.
            status: Optional version status filter, ACTIVE, SUPERSEDED or VOID.
            current_only: When true, return only the highest scan_version per scan_id.
            limit: Page size from 1 through 100; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items, total, limit, offset and has_more; each item carries scan_id, scan_version,
            envelope_id, election_id, received_at, return_channel, return_status, status,
            postmark_date/non_delivery_reason/exported_at when present, is_current,
            in_current_induction_range and date_admissible.
        """
        try:
            _validate_pagination(limit, offset)
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "INVALID_FILTER", "current_only must be a boolean.", "current_only"
                )
            if scan_id is not None:
                _require_str(scan_id, "scan_id")
            if envelope_id is not None:
                _require_str(envelope_id, "envelope_id")
            if election_id is not None:
                _require_str(election_id, "election_id")
            if return_status is not None and return_status not in ("RETURNED", "UNDELIVERABLE"):
                raise _Refusal(
                    "INVALID_FILTER",
                    f"return_status must be RETURNED or UNDELIVERABLE; received {return_status!r}.",
                    "return_status",
                )
            if status is not None and status not in ("ACTIVE", "SUPERSEDED", "VOID"):
                raise _Refusal(
                    "INVALID_FILTER",
                    f"status must be ACTIVE, SUPERSEDED or VOID; received {status!r}.",
                    "status",
                )

            ranges: List[tuple] = []
            for induction in self._current_induction_records():
                start = _serial_num(induction.envelope_serial_start)
                end = _serial_num(induction.envelope_serial_end)
                if start is not None and end is not None and induction.status == "INDUCTED":
                    ranges.append((start, end))

            best: Dict[str, int] = {}
            for row in self.config.return_scans.values():
                known = best.get(row.scan_id)
                if known is None or row.scan_version > known:
                    best[row.scan_id] = row.scan_version

            rows = sorted(
                self.config.return_scans.values(),
                key=lambda row: (row.scan_id, -row.scan_version),
            )
            items: List[dict] = []
            for row in rows:
                is_current = best.get(row.scan_id) == row.scan_version
                if scan_id is not None and row.scan_id != scan_id:
                    continue
                if envelope_id is not None and row.envelope_id != envelope_id:
                    continue
                if election_id is not None and row.election_id != election_id:
                    continue
                if return_status is not None and row.return_status != return_status:
                    continue
                if status is not None and row.status != status:
                    continue
                if current_only and not is_current:
                    continue
                serial = _serial_num(row.envelope_id)
                in_range = serial is not None and any(
                    start <= serial <= end for start, end in ranges
                )
                item = _scan_response(row)
                item["is_current"] = is_current
                item["in_current_induction_range"] = in_range
                try:
                    item["date_admissible"] = self._admission_failure(row) is None
                except _Refusal:
                    item["date_admissible"] = False
                items.append(item)
            total = len(items)
            page = items[offset : offset + limit]
            return {
                "items": page,
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_more": offset + len(page) < total,
            }
        except _Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [
    ElectionCalendar,
    Facility,
    NonDeliveryReason,
    MailInduction,
    USPSInductionRecord,
    ReturnEnvelopeScan,
    MainModel,
]

TOOL_CLASS = PacificMailConsolidator
