"""MillworkDetail — shop-drawing and field-measurement studio console (CedarWorks network)."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - availability of the IANA database
    from zoneinfo import ZoneInfo

    _DENVER = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    _DENVER = None

INITIAL_TIME = "2026-04-06T15:00:00+00:00"

PayloadValue = Union[str, int, float, bool, None]

_REQUEST_KEYS = (
    "request_id",
    "version",
    "predecessor_version",
    "status",
    "account_id",
    "opportunity_id",
    "site_address",
    "purchase_order_id",
    "purchase_order_version",
    "finish_schedule_ref",
    "facility_id",
    "requested_at",
)

_RELAY_KEYS = (
    "relay_id",
    "version",
    "predecessor_version",
    "status",
    "review_id",
    "review_version",
    "submittal_id",
    "submittal_version",
    "decision",
    "resubmittal_required",
    "approved_finish_code",
    "comments",
    "drawing_set_id",
    "drawing_set_version",
    "relayed_at",
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class ToolError(Exception):
    """A refused request; converted into the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> Dict[str, str]:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


def _parse_instant(text: object) -> datetime:
    """Parse a timezone-aware ISO 8601 instant."""
    if not isinstance(text, str):
        raise ValueError("timestamp must be an ISO 8601 string")
    raw = text.strip()
    if not raw:
        raise ValueError("timestamp must not be blank")
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"'{text}' is not an ISO 8601 instant")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed


def _norm_instant(parsed: datetime) -> str:
    return parsed.astimezone(timezone.utc).isoformat()


def _denver_day(instant: datetime) -> date:
    if _DENVER is not None:
        return instant.astimezone(_DENVER).date()
    return instant.astimezone(timezone(timedelta(hours=-6))).date()


def _parse_calendar_date(text: object, field: str) -> date:
    if not isinstance(text, str):
        raise ToolError("invalid_date", f"{field} must be a YYYY-MM-DD calendar date.", field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise ToolError("invalid_date", f"{field} '{text}' is not a calendar date formatted YYYY-MM-DD.", field)
    if parsed.isoformat() != text:
        raise ToolError("invalid_date", f"{field} must be YYYY-MM-DD exactly; got '{text}'.", field)
    return parsed


def _as_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError("invalid_type", f"{field} must be a JSON integer.", field)
    if minimum is not None and value < minimum:
        raise ToolError("invalid_value", f"{field} must be at least {minimum}.", field)
    return value


def _as_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError("invalid_type", f"{field} must be a JSON number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise ToolError("invalid_value", f"{field} must be a finite number.", field)
    return number


def _as_str(value: object, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise ToolError("invalid_type", f"{field} must be a JSON string.", field)
    if not allow_blank and not value.strip():
        raise ToolError("invalid_value", f"{field} must not be blank.", field)
    return value


def _quantize(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _sheet_sequence_error(sheets: List[dict]) -> Optional[str]:
    """Return a message when the ordered sheet list is not sequential/datable."""
    if not sheets:
        return "a drawing set requires at least one sheet"
    prefix: Optional[str] = None
    previous: Optional[int] = None
    seen = set()
    for sheet in sheets:
        number = sheet.get("sheet_number")
        if not isinstance(number, str) or not number.strip():
            return "every sheet needs a non-empty sheet_number"
        if number in seen:
            return f"sheet number {number} appears more than once"
        seen.add(number)
        match = re.match(r"^(.*?)(\d+)$", number)
        if match is None:
            return f"sheet number '{number}' must end with a numeric suffix"
        sheet_prefix = match.group(1)
        suffix = int(match.group(2))
        if prefix is None:
            prefix = sheet_prefix
        elif sheet_prefix != prefix:
            return f"sheet number '{number}' does not share the prefix '{prefix}'"
        if previous is not None and suffix != previous + 1:
            return f"sheet number '{number}' does not follow the previous sheet by exactly one"
        previous = suffix
    return None


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------


class StudioProfile(BaseModel):
    party_id: str = Field(default="MDT-032", description="Fixed party identifier for MillworkDetail.")
    studio_name: str = Field(default="MillworkDetail", description="Studio display name.")
    address: str = Field(default="135 Depot Street, Kalispell, MT 59901", description="Studio address.")
    principal_name: str = Field(default="Dana Whitlock", description="Signed-in principal on the cover block.")
    contact_email: str = Field(default="dana@millworkdetail.example", description="Studio contact email.")
    timezone: str = Field(default="America/Denver", description="IANA time zone for calendar dates.")


class PartyRecord(BaseModel):
    party_id: str = Field(description="Shared party identifier.")
    party_name: str = Field(description="Shared party display name.")
    role: str = Field(description="Role of the party on this project.")


class ProjectReference(BaseModel):
    account_id: str = Field(default="CW-0142")
    account_name: str = Field(default="Glacier Ridge Lodge")
    opportunity_id: str = Field(default="OPP-2026-0017")
    opportunity_name: str = Field(default="Glacier Ridge Lodge Public Spaces Renovation")
    site_address: str = Field(default="2450 Big Mountain Road, Whitefish, MT 59937")
    facility_id: str = Field(default="CWM-KAL-01")
    facility_name: str = Field(default="CedarWorks Millwork - Kalispell")
    parties: List[PartyRecord] = Field(
        default_factory=lambda: [
            PartyRecord(party_id="CWM-001", party_name="CedarWorks Millwork", role="manufacturer"),
            PartyRecord(
                party_id="NRG-004",
                party_name="Northridge Rep Group",
                role="manufacturer representative",
            ),
            PartyRecord(party_id="GDS-014", party_name="Glacier Design Studio", role="project architect"),
            PartyRecord(party_id="HWB-021", party_name="Highwood Builders", role="general contractor"),
            PartyRecord(
                party_id="ALP-009",
                party_name="Alpine Installation",
                role="installation subcontractor",
            ),
        ]
    )


class FinishSchedule(BaseModel):
    finish_schedule_ref: str = Field(default="FS-2026-03")
    finish_code: str = Field(default="CW-WHITE-OAK-03")
    lines: List[str] = Field(default_factory=lambda: ["CW-WHITE-OAK-03"])
    authority_party_id: str = Field(default="GDS-014")


class FieldMeasurementRequest(BaseModel):
    record_key: str = Field(description="Storage key: <request_id>#<version>.")
    request_id: str = Field(description="Business identifier, format FMR-2026-####.")
    version: int = Field(description="Positive integer version.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately preceding version.")
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"] = Field(description="Wire status.")
    account_id: str
    opportunity_id: str
    site_address: str
    purchase_order_id: str
    purchase_order_version: int
    finish_schedule_ref: str
    facility_id: str
    requested_at: str = Field(description="Timezone-aware instant the mill requested measurement.")


class MeasurementReading(BaseModel):
    reading_id: str = Field(description="Reading identifier, format RD-####.")
    opening_id: str
    location: str
    drawn_inches: float
    measured_inches: float
    difference_inches: float
    is_conflict: bool
    note: str = Field(default="")


class MeasurementDraft(BaseModel):
    draft_id: str
    source_report_id: Optional[str] = None
    source_report_version: Optional[int] = None
    request_id: str
    request_version: int
    visit_date: str
    conflict_tolerance_inches: float
    readings: List[MeasurementReading] = Field(default_factory=list)
    dimension_conflict_count: int = 0
    conflict_notes: str = ""


class MeasurementReport(BaseModel):
    record_key: str = Field(description="Storage key: <measurement_report_id>#<version>.")
    measurement_report_id: str
    version: int
    predecessor_version: Optional[int] = None
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"]
    request_id: str
    request_version: int
    account_id: str
    opportunity_id: str
    visit_date: str
    conflict_tolerance_inches: float
    readings: List[MeasurementReading]
    dimension_conflict_count: int
    conflict_notes: str
    issued_at: str


class DrawingSheet(BaseModel):
    sheet_number: str
    title: str
    sheet_size: str
    sheet_date: str


class DrawingSetDraft(BaseModel):
    draft_id: str
    source_drawing_set_id: Optional[str] = None
    source_version: Optional[int] = None
    measurement_report_id: str
    measurement_report_version: int
    finish_schedule_ref: str
    finish_callouts: List[str]
    sheets: List[DrawingSheet] = Field(default_factory=list)
    drawing_sheet_count: int = 0


class DrawingSet(BaseModel):
    record_key: str = Field(description="Storage key: <drawing_set_id>#<version>.")
    drawing_set_id: str
    version: int
    predecessor_version: Optional[int] = None
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"]
    account_id: str
    opportunity_id: str
    measurement_report_id: str
    measurement_report_version: int
    finish_schedule_ref: str
    finish_callouts: List[str]
    sheets: List[DrawingSheet]
    drawing_sheet_count: int
    issued_at: str


class ReviewRelay(BaseModel):
    record_key: str = Field(description="Storage key: <relay_id>#<version>.")
    relay_id: str
    version: int
    predecessor_version: Optional[int] = None
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"]
    review_id: str
    review_version: int
    submittal_id: str
    submittal_version: int
    decision: Literal["APPROVED", "APPROVED_AS_NOTED", "REVISE_AND_RESUBMIT", "REJECTED"]
    resubmittal_required: bool
    approved_finish_code: Optional[str] = None
    comments: Optional[str] = None
    drawing_set_id: str
    drawing_set_version: int
    relayed_at: str


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Single simulator clock.")
    request_seq: int = 0
    measurement_seq: int = 0
    drawing_seq: int = 0
    relay_seq: int = 0
    measurement_draft_seq: int = 0
    drawing_set_draft_seq: int = 0
    reading_seq: int = 0
    studio: StudioProfile = Field(default_factory=StudioProfile)
    project: ProjectReference = Field(default_factory=ProjectReference)
    finish_schedule: FinishSchedule = Field(default_factory=FinishSchedule)
    field_measurement_requests: Dict[str, FieldMeasurementRequest] = Field(default_factory=dict)
    measurement_drafts: Dict[str, MeasurementDraft] = Field(default_factory=dict)
    measurement_reports: Dict[str, MeasurementReport] = Field(default_factory=dict)
    drawing_set_drafts: Dict[str, DrawingSetDraft] = Field(default_factory=dict)
    drawing_sets: Dict[str, DrawingSet] = Field(default_factory=dict)
    review_relays: Dict[str, ReviewRelay] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    StudioProfile,
    PartyRecord,
    ProjectReference,
    FinishSchedule,
    FieldMeasurementRequest,
    MeasurementReading,
    MeasurementDraft,
    MeasurementReport,
    DrawingSheet,
    DrawingSetDraft,
    DrawingSet,
    ReviewRelay,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/studio",
        "/project",
        "/finish_schedule",
        "/field_measurement_requests",
        "/measurement_reports",
        "/drawing_sets",
        "/review_relays",
    ],
    "advance": [
        "/field_measurement_requests",
        "/review_relays",
    ],
    "protected": [
        "/current_time",
        "/request_seq",
        "/measurement_seq",
        "/drawing_seq",
        "/relay_seq",
        "/measurement_draft_seq",
        "/drawing_set_draft_seq",
        "/reading_seq",
        "/field_measurement_requests/*/record_key",
        "/measurement_reports/*/record_key",
        "/drawing_sets/*/record_key",
        "/review_relays/*/record_key",
        "/measurement_reports/*/measurement_report_id",
        "/drawing_sets/*/drawing_set_id",
        "/review_relays/*/relay_id",
    ],
    "collections": {
        "/field_measurement_requests": {
            "key": "record_key",
            "counter": "/request_seq",
            "counter_prefix": "FMR-2026-",
        },
        "/measurement_reports": {
            "key": "record_key",
            "counter": "/measurement_seq",
            "counter_prefix": "FM-2026-",
        },
        "/drawing_sets": {
            "key": "record_key",
            "counter": "/drawing_seq",
            "counter_prefix": "DS-2026-",
        },
        "/review_relays": {
            "key": "record_key",
            "counter": "/relay_seq",
            "counter_prefix": "RR-2026-",
        },
    },
}


# ---------------------------------------------------------------------------
# authoring validation
# ---------------------------------------------------------------------------

_VERSIONED = (
    "field_measurement_requests",
    "measurement_reports",
    "drawing_sets",
    "review_relays",
)


def _check_history(before: dict, after: dict) -> None:
    for collection in _VERSIONED:
        before_rows = before.get(collection) or {}
        after_rows = after.get(collection) or {}
        for key, row in before_rows.items():
            if key not in after_rows:
                raise ValueError(
                    f"{collection} record {key} cannot be deleted; issued records stay readable."
                )
            changed = [f for f in row if after_rows[key].get(f) != row[f]]
            if not changed:
                continue
            if (
                changed == ["status"]
                and row.get("status") == "ISSUED"
                and after_rows[key].get("status") == "SUPERSEDED"
            ):
                continue
            raise ValueError(
                f"{collection} record {key} field(s) {sorted(changed)} may not change; "
                "publish a new version instead of editing an issued record."
            )


def _check_reference_rows(after: dict) -> None:
    project = after.get("project") or {}
    finish = after.get("finish_schedule") or {}
    if project.get("account_id") != "CW-0142" or project.get("opportunity_id") != "OPP-2026-0017":
        raise ValueError(
            "project must keep account_id CW-0142 and opportunity_id OPP-2026-0017; "
            "CedarWorks Millwork is authority for the account and opportunity."
        )
    if project.get("site_address") != "2450 Big Mountain Road, Whitefish, MT 59937":
        raise ValueError("project.site_address must stay 2450 Big Mountain Road, Whitefish, MT 59937.")
    if project.get("facility_id") != "CWM-KAL-01":
        raise ValueError("project.facility_id must stay CWM-KAL-01.")
    if finish.get("finish_schedule_ref") != "FS-2026-03":
        raise ValueError("finish_schedule.finish_schedule_ref must stay FS-2026-03.")
    lines = finish.get("lines") or []
    if "CW-WHITE-OAK-03" not in lines:
        raise ValueError(
            "finish_schedule.lines must keep the architect's verbatim line CW-WHITE-OAK-03; "
            "Glacier Design Studio is authority for the finish schedule."
        )
    if finish.get("authority_party_id") != "GDS-014":
        raise ValueError("finish_schedule.authority_party_id must stay GDS-014.")


def _check_versioning(collection: str, rows: dict, id_field: str) -> None:
    groups: Dict[str, List[dict]] = {}
    for row in rows.values():
        groups.setdefault(row.get(id_field), []).append(row)
    for business_id, versions in groups.items():
        versions = sorted(versions, key=lambda r: r.get("version", 0))
        for row in versions:
            version = row.get("version")
            if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                raise ValueError(f"{collection} {business_id} has a non-positive version.")
            predecessor = row.get("predecessor_version")
            expected = None if version == 1 else version - 1
            if predecessor != expected:
                raise ValueError(
                    f"{collection} {business_id} v{version} predecessor_version must be "
                    f"{expected}; correct it or start a new business ID."
                )
            if row.get("record_key") != f"{business_id}#{version}":
                raise ValueError(
                    f"{collection} record key must be '{business_id}#{version}' for "
                    f"{business_id} v{version}."
                )
        highest = versions[-1]
        if highest.get("status") not in ("ISSUED", "WITHDRAWN"):
            raise ValueError(
                f"{collection} {business_id} v{highest.get('version')} is the highest version and "
                "must be ISSUED or WITHDRAWN."
            )
        for row in versions[:-1]:
            if row.get("status") != "SUPERSEDED":
                raise ValueError(
                    f"{collection} {business_id} v{row.get('version')} is not current and must be "
                    "SUPERSEDED."
                )


def _check_requests(after: dict) -> None:
    rows = after.get("field_measurement_requests") or {}
    project = after.get("project") or {}
    finish = after.get("finish_schedule") or {}
    _check_versioning("field_measurement_requests", rows, "request_id")
    for key, row in rows.items():
        if row.get("status") not in ("ISSUED", "SUPERSEDED", "WITHDRAWN"):
            raise ValueError(f"field_measurement_requests {key} has an unknown status.")
        if row.get("account_id") != project.get("account_id"):
            raise ValueError(f"field_measurement_requests {key} account_id must be CW-0142.")
        if row.get("opportunity_id") != project.get("opportunity_id"):
            raise ValueError(f"field_measurement_requests {key} opportunity_id must be OPP-2026-0017.")
        if row.get("site_address") != project.get("site_address"):
            raise ValueError(f"field_measurement_requests {key} site_address must match the project site.")
        if row.get("facility_id") != project.get("facility_id"):
            raise ValueError(f"field_measurement_requests {key} facility_id must be CWM-KAL-01.")
        if row.get("finish_schedule_ref") != finish.get("finish_schedule_ref"):
            raise ValueError(f"field_measurement_requests {key} finish_schedule_ref must be FS-2026-03.")
        try:
            _parse_instant(row.get("requested_at"))
        except ValueError as exc:
            raise ValueError(f"field_measurement_requests {key} requested_at: {exc}")


def _check_reports(after: dict) -> None:
    rows = after.get("measurement_reports") or {}
    requests = after.get("field_measurement_requests") or {}
    project = after.get("project") or {}
    _check_versioning("measurement_reports", rows, "measurement_report_id")
    for key, row in rows.items():
        link = f"{row.get('request_id')}#{row.get('request_version')}"
        if link not in requests:
            raise ValueError(
                f"measurement_reports {key} cites request {link}, which does not exist; "
                "receive that request version first."
            )
        if row.get("account_id") != project.get("account_id"):
            raise ValueError(f"measurement_reports {key} account_id must be CW-0142.")
        if row.get("opportunity_id") != project.get("opportunity_id"):
            raise ValueError(f"measurement_reports {key} opportunity_id must be OPP-2026-0017.")
        readings = row.get("readings") or []
        conflicts = [r for r in readings if r.get("is_conflict")]
        if row.get("dimension_conflict_count") != len(conflicts):
            raise ValueError(
                f"measurement_reports {key} dimension_conflict_count must equal the "
                f"{len(conflicts)} conflicting readings."
            )
        notes = row.get("conflict_notes")
        if len(conflicts) == 0 and notes != "":
            raise ValueError(f"measurement_reports {key} conflict_notes must be empty with no conflicts.")
        if len(conflicts) > 0 and not (notes or "").strip():
            raise ValueError(f"measurement_reports {key} conflict_notes must describe its conflicts.")
        for reading in readings:
            note = reading.get("note") or ""
            if reading.get("is_conflict") and not note.strip():
                raise ValueError(
                    f"measurement_reports {key} reading {reading.get('reading_id')} is a conflict "
                    "and needs a non-empty note."
                )
            if not reading.get("is_conflict") and note != "":
                raise ValueError(
                    f"measurement_reports {key} reading {reading.get('reading_id')} is not a "
                    "conflict and its note must be empty."
                )
        try:
            _parse_instant(row.get("issued_at"))
        except ValueError as exc:
            raise ValueError(f"measurement_reports {key} issued_at: {exc}")


def _check_sets(after: dict) -> None:
    rows = after.get("drawing_sets") or {}
    reports = after.get("measurement_reports") or {}
    finish = after.get("finish_schedule") or {}
    _check_versioning("drawing_sets", rows, "drawing_set_id")
    for key, row in rows.items():
        link = f"{row.get('measurement_report_id')}#{row.get('measurement_report_version')}"
        if link not in reports:
            raise ValueError(
                f"drawing_sets {key} cites measurement report {link}, which does not exist."
            )
        if row.get("finish_callouts") != list(finish.get("lines") or []):
            raise ValueError(
                f"drawing_sets {key} finish_callouts must copy FS-2026-03 verbatim: "
                f"{list(finish.get('lines') or [])}."
            )
        if row.get("finish_schedule_ref") != finish.get("finish_schedule_ref"):
            raise ValueError(f"drawing_sets {key} finish_schedule_ref must be FS-2026-03.")
        sheets = row.get("sheets") or []
        if row.get("drawing_sheet_count") != len(sheets):
            raise ValueError(
                f"drawing_sets {key} drawing_sheet_count must equal the {len(sheets)} sheets listed."
            )
        problem = _sheet_sequence_error(sheets)
        if problem is not None:
            raise ValueError(f"drawing_sets {key} sheets: {problem}.")


def _check_relays(after: dict) -> None:
    rows = after.get("review_relays") or {}
    sets = after.get("drawing_sets") or {}
    finish = after.get("finish_schedule") or {}
    lines = list(finish.get("lines") or [])
    _check_versioning("review_relays", rows, "relay_id")
    for key, row in rows.items():
        link = f"{row.get('drawing_set_id')}#{row.get('drawing_set_version')}"
        if link not in sets:
            raise ValueError(f"review_relays {key} names drawing set {link}, which does not exist.")
        decision = row.get("decision")
        code = row.get("approved_finish_code")
        if decision in ("APPROVED", "APPROVED_AS_NOTED"):
            if code is None or code not in lines:
                raise ValueError(
                    f"review_relays {key} decision {decision} requires approved_finish_code from "
                    f"FS-2026-03 ({lines})."
                )
        elif code is not None:
            raise ValueError(
                f"review_relays {key} decision {decision} must carry approved_finish_code null."
            )
        try:
            _parse_instant(row.get("relayed_at"))
        except ValueError as exc:
            raise ValueError(f"review_relays {key} relayed_at: {exc}")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance edits against the studio's domain invariants."""
    _check_history(before, after)
    _check_reference_rows(after)
    _check_requests(after)
    _check_reports(after)
    _check_sets(after)
    _check_relays(after)


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class MillworkDetail:
    """MillworkDetail shop-drawing and field-measurement studio console."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_instant(self) -> str:
        return self.config.current_time

    @staticmethod
    def _latest(collection: Dict[str, object], id_field: str, business_id: str):
        rows = [r for r in collection.values() if getattr(r, id_field) == business_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r.version)

    @staticmethod
    def _at(collection: Dict[str, object], id_field: str, business_id: str, version: int):
        for row in collection.values():
            if getattr(row, id_field) == business_id and row.version == version:
                return row
        return None

    @staticmethod
    def _taken(collection: Dict[str, object], id_field: str) -> set:
        return {getattr(r, id_field) for r in collection.values()}

    def _peek_id(self, seq_field: str, prefix: str, taken: set) -> tuple:
        number = getattr(self.config, seq_field)
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                return candidate, number

    def _request_wire(self, row: FieldMeasurementRequest) -> dict:
        return {key: getattr(row, key) for key in _REQUEST_KEYS}

    def _relay_wire(self, row: ReviewRelay) -> dict:
        return {key: getattr(row, key) for key in _RELAY_KEYS}

    def _report_wire(self, row: MeasurementReport) -> dict:
        return {
            "measurement_report_id": row.measurement_report_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "request_id": row.request_id,
            "request_version": row.request_version,
            "account_id": row.account_id,
            "opportunity_id": row.opportunity_id,
            "visit_date": row.visit_date,
            "conflict_tolerance_inches": row.conflict_tolerance_inches,
            "readings": [r.model_dump() for r in row.readings],
            "dimension_conflict_count": row.dimension_conflict_count,
            "conflict_notes": row.conflict_notes,
            "issued_at": row.issued_at,
        }

    def _set_wire(self, row: DrawingSet) -> dict:
        return {
            "drawing_set_id": row.drawing_set_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "account_id": row.account_id,
            "opportunity_id": row.opportunity_id,
            "measurement_report_id": row.measurement_report_id,
            "measurement_report_version": row.measurement_report_version,
            "finish_schedule_ref": row.finish_schedule_ref,
            "finish_callouts": list(row.finish_callouts),
            "sheets": [s.model_dump() for s in row.sheets],
            "drawing_sheet_count": row.drawing_sheet_count,
            "issued_at": row.issued_at,
        }

    def _request_is_current_issued(self, request_id: str, version: int) -> bool:
        row = self._at(self.config.field_measurement_requests, "request_id", request_id, version)
        if row is None or row.status != "ISSUED":
            return False
        latest = self._latest(self.config.field_measurement_requests, "request_id", request_id)
        return latest is not None and latest.version == version

    def _report_is_current_issued(self, report_id: str, version: int) -> bool:
        row = self._at(self.config.measurement_reports, "measurement_report_id", report_id, version)
        if row is None or row.status != "ISSUED":
            return False
        latest = self._latest(self.config.measurement_reports, "measurement_report_id", report_id)
        return latest is not None and latest.version == version

    def _report_basis_current(self, report: MeasurementReport) -> bool:
        if not self._report_is_current_issued(report.measurement_report_id, report.version):
            return False
        return self._request_is_current_issued(report.request_id, report.request_version)

    def _set_is_current_issued(self, set_id: str, version: int) -> bool:
        row = self._at(self.config.drawing_sets, "drawing_set_id", set_id, version)
        if row is None or row.status != "ISSUED":
            return False
        latest = self._latest(self.config.drawing_sets, "drawing_set_id", set_id)
        return latest is not None and latest.version == version

    def _current_relay_for(self, set_id: str, set_version: int):
        candidates = []
        for row in self.config.review_relays.values():
            if row.drawing_set_id != set_id or row.drawing_set_version != set_version:
                continue
            latest = self._latest(self.config.review_relays, "relay_id", row.relay_id)
            if latest is None or latest.record_key != row.record_key:
                continue
            if row.status != "ISSUED":
                continue
            candidates.append(row)
        if not candidates:
            return None
        candidates.sort(key=lambda r: (r.relayed_at, r.relay_id, r.version))
        return candidates[-1]

    def _standing(self, row: DrawingSet) -> str:
        relay = self._current_relay_for(row.drawing_set_id, row.version)
        if relay is None:
            return "AWAITING_REVIEW"
        if relay.decision in ("APPROVED", "APPROVED_AS_NOTED") and not relay.resubmittal_required:
            return "CLOSED_AS_REVIEWED"
        return "REOPENED_FOR_REWORK"

    def _citable(self, row: DrawingSet) -> bool:
        if not self._set_is_current_issued(row.drawing_set_id, row.version):
            return False
        if not row.sheets:
            return False
        report = self._at(
            self.config.measurement_reports,
            "measurement_report_id",
            row.measurement_report_id,
            row.measurement_report_version,
        )
        if report is None or not self._report_basis_current(report):
            return False
        return self._standing(row) != "REOPENED_FOR_REWORK"

    def _derive_readings(self, readings: List[MeasurementReading], tolerance: float):
        derived: List[MeasurementReading] = []
        conflicts: List[MeasurementReading] = []
        tolerance_dec = Decimal(str(tolerance))
        for reading in readings:
            drawn = Decimal(str(reading.drawn_inches))
            measured = Decimal(str(reading.measured_inches))
            delta = measured - drawn
            difference = float(delta.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            is_conflict = abs(delta) > tolerance_dec
            updated = reading.model_copy(
                update={"difference_inches": difference, "is_conflict": is_conflict}
            )
            derived.append(updated)
            if is_conflict:
                conflicts.append(updated)
        notes = " | ".join(self._conflict_segment(c) for c in conflicts)
        return derived, len(conflicts), notes

    @staticmethod
    def _conflict_segment(reading: MeasurementReading) -> str:
        return (
            f"{reading.opening_id} ({reading.location}): measured "
            f"{reading.measured_inches:.2f} in vs drawn {reading.drawn_inches:.2f} in, "
            f"difference {reading.difference_inches:+.2f} in; {reading.note}"
        )

    @staticmethod
    def _check_note_rules(readings: List[MeasurementReading]) -> None:
        for reading in readings:
            if reading.is_conflict and not reading.note.strip():
                raise ToolError(
                    "conflict_note_required",
                    f"Reading {reading.reading_id} at {reading.opening_id} exceeds the absorber and "
                    "needs a non-empty conflict note.",
                    "note",
                )
            if not reading.is_conflict and reading.note != "":
                raise ToolError(
                    "unexpected_conflict_note",
                    f"Reading {reading.reading_id} at {reading.opening_id} is within the absorber; "
                    "its note must be empty.",
                    "note",
                )

    def _require_current_request(self, request_id: str, version: int) -> FieldMeasurementRequest:
        row = self._at(self.config.field_measurement_requests, "request_id", request_id, version)
        if row is None:
            raise ToolError(
                "unknown_request",
                f"Field-measurement request {request_id} v{version} has not been received.",
                "request_id",
            )
        latest = self._latest(self.config.field_measurement_requests, "request_id", request_id)
        if latest is None or latest.version != version:
            raise ToolError(
                "stale_request",
                f"Field-measurement request {request_id} v{version} is not current; "
                f"v{latest.version} is the current version." if latest else "no current version exists.",
                "request_version",
            )
        if row.status != "ISSUED":
            raise ToolError(
                "request_not_issued",
                f"Field-measurement request {request_id} v{version} is {row.status} and cannot gate work.",
                "request_version",
            )
        return row

    def _check_visit_date(self, text: object, request: FieldMeasurementRequest) -> str:
        visit = _parse_calendar_date(text, "visit_date")
        requested_day = _denver_day(_parse_instant(request.requested_at))
        if visit < requested_day:
            raise ToolError(
                "invalid_visit_date",
                f"visit_date {visit.isoformat()} is before the request was received on "
                f"{requested_day.isoformat()} (America/Denver).",
                "visit_date",
            )
        today = _denver_day(self._now())
        if visit > today:
            raise ToolError(
                "future_visit_date",
                f"visit_date {visit.isoformat()} is after the current America/Denver date "
                f"{today.isoformat()}.",
                "visit_date",
            )
        return visit.isoformat()

    def _check_tolerance(self, value: object) -> float:
        number = _quantize(_as_number(value, "conflict_tolerance_inches"))
        if number < 0.0 or number > 12.0:
            raise ToolError(
                "invalid_tolerance",
                "conflict_tolerance_inches must be between 0.00 and 12.00 inches.",
                "conflict_tolerance_inches",
            )
        return number

    def _parse_sheets(self, sheets: object) -> List[DrawingSheet]:
        if not isinstance(sheets, list):
            raise ToolError("invalid_sheets", "sheets must be a JSON array.", "sheets")
        parsed: List[DrawingSheet] = []
        for index, raw in enumerate(sheets):
            if not isinstance(raw, dict):
                raise ToolError("invalid_sheets", f"sheets[{index}] must be a JSON object.", "sheets")
            expected = {"sheet_number", "title", "sheet_size", "sheet_date"}
            if set(raw.keys()) != expected:
                raise ToolError(
                    "invalid_sheets",
                    f"sheets[{index}] must contain exactly sheet_number, title, sheet_size and "
                    "sheet_date.",
                    "sheets",
                )
            parsed.append(
                DrawingSheet(
                    sheet_number=_as_str(raw["sheet_number"], f"sheets[{index}].sheet_number"),
                    title=_as_str(raw["title"], f"sheets[{index}].title"),
                    sheet_size=_as_str(raw["sheet_size"], f"sheets[{index}].sheet_size"),
                    sheet_date=_as_str(raw["sheet_date"], f"sheets[{index}].sheet_date"),
                )
            )
        return parsed

    def _check_sheets(self, sheets: List[DrawingSheet], report: MeasurementReport) -> List[DrawingSheet]:
        problem = _sheet_sequence_error([s.model_dump() for s in sheets])
        if problem is not None:
            raise ToolError("invalid_sheets", f"{problem}.", "sheets")
        visit_day = _parse_calendar_date(report.visit_date, "visit_date")
        today = _denver_day(self._now())
        for sheet in sheets:
            day = _parse_calendar_date(sheet.sheet_date, "sheet_date")
            if day < visit_day:
                raise ToolError(
                    "invalid_sheet_date",
                    f"Sheet {sheet.sheet_number} is dated {day.isoformat()}, before the measured "
                    f"site visit on {visit_day.isoformat()}.",
                    "sheets",
                )
            if day > today:
                raise ToolError(
                    "future_sheet_date",
                    f"Sheet {sheet.sheet_number} is dated {day.isoformat()}, after the current "
                    f"America/Denver date {today.isoformat()}.",
                    "sheets",
                )
        return sheets

    def _draft_by_id(self, draft_id: object) -> MeasurementDraft:
        key = _as_str(draft_id, "draft_id")
        draft = self.config.measurement_drafts.get(key)
        if draft is None:
            raise ToolError(
                "unknown_draft", f"Measurement draft {key} does not exist.", "draft_id"
            )
        return draft

    def _drawing_draft_by_id(self, draft_id: object) -> DrawingSetDraft:
        key = _as_str(draft_id, "draft_id")
        draft = self.config.drawing_set_drafts.get(key)
        if draft is None:
            raise ToolError(
                "unknown_draft", f"Drawing-set draft {key} does not exist.", "draft_id"
            )
        return draft

    # -- read tools ---------------------------------------------------------

    @tool
    def get_project_reference(self) -> dict:
        """Reads the studio profile and the read-only shared project references.

        Returns the MDT-032 party profile, account CW-0142 and opportunity OPP-2026-0017, the
        Whitefish project site, the CWM-KAL-01 facility, finish schedule FS-2026-03 with its
        verbatim callout lines, and the party contact block used on drawing-set covers. Read-only.

        Returns:
            dict: studio, project, facility, finish_schedule and parties, unchanged by any call.
        """
        studio = self.config.studio
        project = self.config.project
        finish = self.config.finish_schedule
        return {
            "studio": studio.model_dump(),
            "project": {
                "account_id": project.account_id,
                "account_name": project.account_name,
                "opportunity_id": project.opportunity_id,
                "opportunity_name": project.opportunity_name,
                "site_address": project.site_address,
            },
            "facility": {
                "facility_id": project.facility_id,
                "facility_name": project.facility_name,
            },
            "finish_schedule": {
                "finish_schedule_ref": finish.finish_schedule_ref,
                "finish_code": finish.finish_code,
                "lines": list(finish.lines),
                "authority_party_id": finish.authority_party_id,
            },
            "parties": [party.model_dump() for party in project.parties],
        }

    @tool
    def list_field_measurement_requests(
        self,
        request_id: Optional[str] = None,
        opportunity_id: Optional[str] = None,
        status: Optional[Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """Lists stored field-measurement request versions with their currentness.

        Args:
            request_id: Exact request business ID to filter; omit for all.
            opportunity_id: Exact opportunity ID to filter, normally OPP-2026-0017.
            status: Exact wire status to filter.
            current_only: When true, return only the highest version of each request ID.

        Returns:
            dict: requests sorted by request_id then version, each with is_current, plus total.
        """
        try:
            rows = list(self.config.field_measurement_requests.values())
            if request_id is not None:
                wanted = _as_str(request_id, "request_id")
                rows = [r for r in rows if r.request_id == wanted]
            if opportunity_id is not None:
                wanted_opp = _as_str(opportunity_id, "opportunity_id")
                rows = [r for r in rows if r.opportunity_id == wanted_opp]
            if status is not None:
                if status not in ("ISSUED", "SUPERSEDED", "WITHDRAWN"):
                    raise ToolError("invalid_status", "status must be ISSUED, SUPERSEDED or WITHDRAWN.", "status")
                rows = [r for r in rows if r.status == status]
            rows.sort(key=lambda r: (r.request_id, r.version))
            output = []
            for row in rows:
                latest = self._latest(
                    self.config.field_measurement_requests, "request_id", row.request_id
                )
                is_current = latest is not None and latest.version == row.version
                if current_only and not is_current:
                    continue
                payload = self._request_wire(row)
                payload["is_current"] = is_current
                output.append(payload)
            return {"requests": output, "total": len(output)}
        except ToolError as exc:
            return exc.payload()

    @tool
    def list_measurement_reports(
        self,
        measurement_report_id: Optional[str] = None,
        opportunity_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """Lists issued measurement-report versions with their currentness.

        Args:
            measurement_report_id: Exact measurement report ID to filter; omit for all.
            opportunity_id: Exact opportunity ID to filter, normally OPP-2026-0017.
            current_only: When true, return only the highest version of each report ID.

        Returns:
            dict: measurement_reports sorted by ID then version, each with is_current, plus total.
        """
        try:
            rows = list(self.config.measurement_reports.values())
            if measurement_report_id is not None:
                wanted = _as_str(measurement_report_id, "measurement_report_id")
                rows = [r for r in rows if r.measurement_report_id == wanted]
            if opportunity_id is not None:
                wanted_opp = _as_str(opportunity_id, "opportunity_id")
                rows = [r for r in rows if r.opportunity_id == wanted_opp]
            rows.sort(key=lambda r: (r.measurement_report_id, r.version))
            output = []
            for row in rows:
                latest = self._latest(
                    self.config.measurement_reports, "measurement_report_id", row.measurement_report_id
                )
                is_current = latest is not None and latest.version == row.version
                if current_only and not is_current:
                    continue
                payload = self._report_wire(row)
                payload["is_current"] = is_current
                output.append(payload)
            return {"measurement_reports": output, "total": len(output)}
        except ToolError as exc:
            return exc.payload()

    @tool
    def list_drawing_sets(
        self,
        drawing_set_id: Optional[str] = None,
        opportunity_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """Lists drawing-set versions with sheet counts, review standing and citable status.

        Args:
            drawing_set_id: Exact drawing-set ID to filter; omit for all.
            opportunity_id: Exact opportunity ID to filter, normally OPP-2026-0017.
            current_only: When true, return only the highest version of each drawing-set ID.

        Returns:
            dict: drawing_sets sorted by ID then version with is_current, review_standing and
            citable flags, plus total.
        """
        try:
            rows = list(self.config.drawing_sets.values())
            if drawing_set_id is not None:
                wanted = _as_str(drawing_set_id, "drawing_set_id")
                rows = [r for r in rows if r.drawing_set_id == wanted]
            if opportunity_id is not None:
                wanted_opp = _as_str(opportunity_id, "opportunity_id")
                rows = [r for r in rows if r.opportunity_id == wanted_opp]
            rows.sort(key=lambda r: (r.drawing_set_id, r.version))
            output = []
            for row in rows:
                latest = self._latest(self.config.drawing_sets, "drawing_set_id", row.drawing_set_id)
                is_current = latest is not None and latest.version == row.version
                if current_only and not is_current:
                    continue
                payload = self._set_wire(row)
                payload["is_current"] = is_current
                payload["review_standing"] = self._standing(row)
                payload["citable"] = self._citable(row)
                output.append(payload)
            return {"drawing_sets": output, "total": len(output)}
        except ToolError as exc:
            return exc.payload()

    @tool
    def list_review_relays(
        self,
        relay_id: Optional[str] = None,
        drawing_set_id: Optional[str] = None,
        review_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """Lists relayed architect submittal-review versions and their currentness.

        Args:
            relay_id: Exact relay business ID to filter; omit for all.
            drawing_set_id: Exact drawing-set ID whose relays should be returned.
            review_id: Exact architect review ID to filter.
            current_only: When true, return only the highest version of each relay ID.

        Returns:
            dict: relays sorted by relay ID then version, each with is_current, plus total.
        """
        try:
            rows = list(self.config.review_relays.values())
            if relay_id is not None:
                wanted = _as_str(relay_id, "relay_id")
                rows = [r for r in rows if r.relay_id == wanted]
            if drawing_set_id is not None:
                wanted_set = _as_str(drawing_set_id, "drawing_set_id")
                rows = [r for r in rows if r.drawing_set_id == wanted_set]
            if review_id is not None:
                wanted_review = _as_str(review_id, "review_id")
                rows = [r for r in rows if r.review_id == wanted_review]
            rows.sort(key=lambda r: (r.relay_id, r.version))
            output = []
            for row in rows:
                latest = self._latest(self.config.review_relays, "relay_id", row.relay_id)
                is_current = latest is not None and latest.version == row.version
                if current_only and not is_current:
                    continue
                payload = self._relay_wire(row)
                payload["is_current"] = is_current
                output.append(payload)
            return {"relays": output, "total": len(output)}
        except ToolError as exc:
            return exc.payload()

    @tool
    def get_case_readiness(self, opportunity_id: str) -> dict:
        """Shows the current measurement/drawing/review chain and both release readiness flags.

        Args:
            opportunity_id: Shared opportunity ID to evaluate, normally OPP-2026-0017.

        Returns:
            dict: the current request, measurement report, drawing set and relay, as_of, the
            submittal_publication_ready and installation_release_ready flags, and blockers.
        """
        try:
            wanted = _as_str(opportunity_id, "opportunity_id")
            if wanted != self.config.project.opportunity_id:
                raise ToolError(
                    "unknown_opportunity",
                    f"opportunity_id must be the shared opportunity {self.config.project.opportunity_id}.",
                    "opportunity_id",
                )

            current_request = None
            request_ids: Dict[str, object] = {}
            for row in self.config.field_measurement_requests.values():
                if row.opportunity_id != wanted:
                    continue
                latest = self._latest(
                    self.config.field_measurement_requests, "request_id", row.request_id
                )
                request_ids[row.request_id] = latest
            if request_ids:
                current_request = max(
                    request_ids.values(), key=lambda r: (r.requested_at, r.request_id)
                )

            current_report = None
            report_ids: Dict[str, object] = {}
            for row in self.config.measurement_reports.values():
                if row.opportunity_id != wanted:
                    continue
                latest = self._latest(
                    self.config.measurement_reports, "measurement_report_id", row.measurement_report_id
                )
                report_ids[row.measurement_report_id] = latest
            live_reports = [
                r for r in report_ids.values() if r is not None and r.status == "ISSUED"
            ]
            if live_reports:
                current_report = max(
                    live_reports, key=lambda r: (r.issued_at, r.measurement_report_id)
                )

            current_set = None
            set_ids: Dict[str, object] = {}
            for row in self.config.drawing_sets.values():
                if row.opportunity_id != wanted:
                    continue
                latest = self._latest(self.config.drawing_sets, "drawing_set_id", row.drawing_set_id)
                set_ids[row.drawing_set_id] = latest
            live_sets = [r for r in set_ids.values() if r is not None and r.status == "ISSUED"]
            if live_sets:
                current_set = max(live_sets, key=lambda r: (r.issued_at, r.drawing_set_id))

            current_relay = None
            if current_set is not None:
                current_relay = self._current_relay_for(current_set.drawing_set_id, current_set.version)

            blockers: List[str] = []
            if current_request is None:
                blockers.append("missing_field_measurement_request")
            elif current_request.status != "ISSUED":
                blockers.append("field_measurement_request_not_current")

            if current_report is None:
                blockers.append("missing_measurement_report")
            elif not self._report_basis_current(current_report):
                blockers.append("measurement_report_basis_stale")

            standing = "AWAITING_REVIEW"
            citable = False
            if current_set is None:
                blockers.append("missing_drawing_set")
            else:
                standing = self._standing(current_set)
                citable = self._citable(current_set)
                basis = self._at(
                    self.config.measurement_reports,
                    "measurement_report_id",
                    current_set.measurement_report_id,
                    current_set.measurement_report_version,
                )
                if basis is None or not self._report_basis_current(basis):
                    blockers.append("drawing_set_measurement_basis_stale")
                if not current_set.sheets:
                    blockers.append("drawing_set_has_no_sheets")
                if standing == "REOPENED_FOR_REWORK":
                    blockers.append("drawing_set_reopened_for_rework")
                elif standing == "AWAITING_REVIEW":
                    blockers.append("drawing_set_awaiting_review")

            submittal_ready = bool(
                current_set is not None and citable and current_set.sheets
            )
            installation_ready = bool(submittal_ready and standing == "CLOSED_AS_REVIEWED")

            current_set_payload = None
            if current_set is not None:
                current_set_payload = self._set_wire(current_set)
                current_set_payload["review_standing"] = standing
                current_set_payload["citable"] = citable

            return {
                "opportunity_id": wanted,
                "as_of": self._now_instant(),
                "current_request": None if current_request is None else self._request_wire(current_request),
                "current_measurement_report": None
                if current_report is None
                else self._report_wire(current_report),
                "current_drawing_set": current_set_payload,
                "current_relay": None if current_relay is None else self._relay_wire(current_relay),
                "submittal_publication_ready": submittal_ready,
                "installation_release_ready": installation_ready,
                "blockers": blockers,
            }
        except ToolError as exc:
            return exc.payload()

    # -- clock --------------------------------------------------------------

    @tool
    def advance_time(self, instant: str) -> dict:
        """Moves the single shared studio clock forward to a later timezone-aware instant.

        Args:
            instant: Target ISO 8601 instant with a UTC offset, strictly later than the current
                clock. America/Denver calendar dates are derived from it.

        Returns:
            dict: previous_time and current_time. Business records are not changed; later
            requests, visits, sheet dates and relays are measured against the new clock.
        """
        try:
            if not isinstance(instant, str):
                raise ToolError("invalid_timestamp", "instant must be an ISO 8601 string.", "instant")
            try:
                target = _parse_instant(instant)
            except ValueError as exc:
                raise ToolError("invalid_timestamp", str(exc), "instant")
            current = self._now()
            if target <= current:
                raise ToolError(
                    "non_advancing_time",
                    f"instant {instant} is not later than the current clock {self.config.current_time}.",
                    "instant",
                )
            previous = self.config.current_time
            self.config.current_time = _norm_instant(target)
            return {"previous_time": previous, "current_time": self.config.current_time}
        except ToolError as exc:
            return exc.payload()

    # -- inbound request ----------------------------------------------------

    @tool
    def receive_field_measurement_request(self, payload: Dict[str, PayloadValue]) -> dict:
        """Imports CedarWorks Millwork's versioned field-measurement request.

        The request gates all measurement and drawing-set work. The account, opportunity, site,
        finish schedule and facility must match the shared references; requested_at may not be in
        the future. An identical repeat of a stored version is accepted without writing, and a
        higher version must name the current highest version as its predecessor.

        Args:
            payload: Exact 12-key request wire: request_id, version, predecessor_version, status,
                account_id, opportunity_id, site_address, purchase_order_id,
                purchase_order_version, finish_schedule_ref, facility_id, requested_at.

        Returns:
            dict: payload_path, the stored request wire and created (false for an exact repeat).
        """
        try:
            if not isinstance(payload, dict):
                raise ToolError("invalid_payload", "payload must be a JSON object.", "payload")
            if set(payload.keys()) != set(_REQUEST_KEYS):
                missing = sorted(set(_REQUEST_KEYS) - set(payload.keys()))
                unexpected = sorted(set(payload.keys()) - set(_REQUEST_KEYS))
                raise ToolError(
                    "invalid_payload",
                    f"payload must contain exactly the 12 request keys; missing={missing}, "
                    f"unexpected={unexpected}.",
                    "payload",
                )
            request_id = _as_str(payload["request_id"], "request_id")
            version = _as_int(payload["version"], "version", 1)
            predecessor_raw = payload["predecessor_version"]
            predecessor: Optional[int] = None
            if predecessor_raw is not None:
                predecessor = _as_int(predecessor_raw, "predecessor_version", 1)
            status = _as_str(payload["status"], "status")
            if status not in ("ISSUED", "WITHDRAWN"):
                raise ToolError(
                    "invalid_status",
                    "status must be ISSUED or WITHDRAWN; SUPERSEDED is assigned by the recipient.",
                    "status",
                )
            account_id = _as_str(payload["account_id"], "account_id")
            opportunity_id = _as_str(payload["opportunity_id"], "opportunity_id")
            site_address = _as_str(payload["site_address"], "site_address")
            purchase_order_id = _as_str(payload["purchase_order_id"], "purchase_order_id")
            purchase_order_version = _as_int(
                payload["purchase_order_version"], "purchase_order_version", 1
            )
            finish_schedule_ref = _as_str(payload["finish_schedule_ref"], "finish_schedule_ref")
            facility_id = _as_str(payload["facility_id"], "facility_id")
            requested_at = _as_str(payload["requested_at"], "requested_at")

            project = self.config.project
            if account_id != project.account_id:
                raise ToolError(
                    "unknown_reference",
                    f"account_id must be the shared account {project.account_id}.",
                    "account_id",
                )
            if opportunity_id != project.opportunity_id:
                raise ToolError(
                    "unknown_reference",
                    f"opportunity_id must be the shared opportunity {project.opportunity_id}.",
                    "opportunity_id",
                )
            if site_address != project.site_address:
                raise ToolError(
                    "unknown_reference",
                    f"site_address must be the project site {project.site_address}.",
                    "site_address",
                )
            if finish_schedule_ref != self.config.finish_schedule.finish_schedule_ref:
                raise ToolError(
                    "unknown_reference",
                    "finish_schedule_ref must be "
                    f"{self.config.finish_schedule.finish_schedule_ref}.",
                    "finish_schedule_ref",
                )
            if facility_id != project.facility_id:
                raise ToolError(
                    "unknown_reference",
                    f"facility_id must be the requesting facility {project.facility_id}.",
                    "facility_id",
                )
            try:
                requested_dt = _parse_instant(requested_at)
            except ValueError as exc:
                raise ToolError("invalid_timestamp", f"requested_at: {exc}", "requested_at")
            if requested_dt > self._now():
                raise ToolError(
                    "future_timestamp",
                    f"requested_at {requested_at} is later than the current clock "
                    f"{self.config.current_time}.",
                    "requested_at",
                )
            if version == 1 and predecessor is not None:
                raise ToolError(
                    "invalid_precondition",
                    "predecessor_version must be null on version 1.",
                    "predecessor_version",
                )
            if version > 1 and predecessor is None:
                raise ToolError(
                    "invalid_precondition",
                    f"version {version} must name predecessor_version {version - 1}.",
                    "predecessor_version",
                )

            wire = {
                "request_id": request_id,
                "version": version,
                "predecessor_version": predecessor,
                "status": status,
                "account_id": account_id,
                "opportunity_id": opportunity_id,
                "site_address": site_address,
                "purchase_order_id": purchase_order_id,
                "purchase_order_version": purchase_order_version,
                "finish_schedule_ref": finish_schedule_ref,
                "facility_id": facility_id,
                "requested_at": _norm_instant(requested_dt),
            }

            latest = self._latest(
                self.config.field_measurement_requests, "request_id", request_id
            )
            if latest is None:
                if version != 1:
                    raise ToolError(
                        "invalid_precondition",
                        f"Field-measurement request {request_id} has no stored version; "
                        "the first received version must be version 1.",
                        "version",
                    )
            else:
                if version == latest.version:
                    if self._request_wire(latest) == wire:
                        return {
                            "payload_path": "request",
                            "request": self._request_wire(latest),
                            "created": False,
                        }
                    raise ToolError(
                        "duplicate_version",
                        f"Field-measurement request {request_id} v{version} is already stored with "
                        "different values; export a higher version instead.",
                        "version",
                    )
                if version < latest.version:
                    raise ToolError(
                        "stale_version",
                        f"Field-measurement request {request_id} v{version} is older than the "
                        f"stored v{latest.version}.",
                        "version",
                    )
                if latest.status == "WITHDRAWN":
                    raise ToolError(
                        "terminal_version",
                        f"Field-measurement request {request_id} v{latest.version} is WITHDRAWN; "
                        "no later version can be received.",
                        "version",
                    )
                if version != latest.version + 1:
                    raise ToolError(
                        "invalid_precondition",
                        f"Field-measurement request {request_id} v{version} cannot be stored because "
                        f"the next acceptable version is v{latest.version + 1}.",
                        "version",
                    )
                if predecessor != latest.version:
                    raise ToolError(
                        "invalid_precondition",
                        f"Field-measurement request {request_id} v{version} cannot be stored because "
                        f"its predecessor does not name the current version v{latest.version}.",
                        "predecessor_version",
                    )

            record = FieldMeasurementRequest(record_key=f"{request_id}#{version}", **wire)
            if latest is not None:
                latest.status = "SUPERSEDED"
            self.config.field_measurement_requests[record.record_key] = record
            return {
                "payload_path": "request",
                "request": self._request_wire(record),
                "created": True,
            }
        except ToolError as exc:
            return exc.payload()

    # -- measurement drafts -------------------------------------------------

    @tool
    def create_measurement_draft(
        self,
        request_id: str,
        request_version: int,
        visit_date: str,
        conflict_tolerance_inches: float,
    ) -> dict:
        """Starts an unsent measurement draft against a current field-measurement request.

        The request must be the current ISSUED version. The visit date is an America/Denver
        calendar date on or after the request date and not after today; the tolerance is the
        studio's local absorber threshold, not an AWI tolerance.

        Args:
            request_id: Field-measurement request business ID from list_field_measurement_requests.
            request_version: Current ISSUED request version being measured.
            visit_date: America/Denver site-visit date, YYYY-MM-DD.
            conflict_tolerance_inches: Absorber threshold in decimal inches, 0.00 to 12.00.

        Returns:
            dict: draft with its draft_id, cited request version, visit_date, tolerance, empty
            readings and zero conflict totals; use the draft_id with add_measurement_reading.
        """
        try:
            request = self._require_current_request(
                _as_str(request_id, "request_id"), _as_int(request_version, "request_version", 1)
            )
            visit = self._check_visit_date(visit_date, request)
            tolerance = self._check_tolerance(conflict_tolerance_inches)

            draft_id, number = self._peek_id(
                "measurement_draft_seq", "MD-", set(self.config.measurement_drafts.keys())
            )
            draft = MeasurementDraft(
                draft_id=draft_id,
                source_report_id=None,
                source_report_version=None,
                request_id=request.request_id,
                request_version=request.version,
                visit_date=visit,
                conflict_tolerance_inches=tolerance,
                readings=[],
                dimension_conflict_count=0,
                conflict_notes="",
            )
            self.config.measurement_draft_seq = number
            self.config.measurement_drafts[draft_id] = draft
            return {"draft": draft.model_dump()}
        except ToolError as exc:
            return exc.payload()

    @tool
    def revise_measurement_report(self, measurement_report_id: str, source_version: int) -> dict:
        """Creates an editable draft for a new version of an existing measurement report.

        Args:
            measurement_report_id: Measurement report business ID from list_measurement_reports.
            source_version: Current ISSUED version of that report to revise.

        Returns:
            dict: draft carrying source_report_id and source_report_version, the copied visit
            facts, tolerance and readings; issue it with issue_measurement_report.
        """
        try:
            report_id = _as_str(measurement_report_id, "measurement_report_id")
            version = _as_int(source_version, "source_version", 1)
            report = self._at(
                self.config.measurement_reports, "measurement_report_id", report_id, version
            )
            if report is None:
                raise ToolError(
                    "unknown_measurement_report",
                    f"Measurement report {report_id} v{version} does not exist.",
                    "measurement_report_id",
                )
            latest = self._latest(
                self.config.measurement_reports, "measurement_report_id", report_id
            )
            if latest is None or latest.version != version or report.status != "ISSUED":
                raise ToolError(
                    "stale_source",
                    f"Measurement report {report_id} v{version} is not the current ISSUED version; "
                    "only a current ISSUED report can be revised.",
                    "source_version",
                )

            readings, count, notes = self._derive_readings(
                [r.model_copy(deep=True) for r in report.readings],
                report.conflict_tolerance_inches,
            )
            self._check_note_rules(readings)

            draft_id, number = self._peek_id(
                "measurement_draft_seq", "MD-", set(self.config.measurement_drafts.keys())
            )
            draft = MeasurementDraft(
                draft_id=draft_id,
                source_report_id=report.measurement_report_id,
                source_report_version=report.version,
                request_id=report.request_id,
                request_version=report.request_version,
                visit_date=report.visit_date,
                conflict_tolerance_inches=report.conflict_tolerance_inches,
                readings=readings,
                dimension_conflict_count=count,
                conflict_notes=notes,
            )
            self.config.measurement_draft_seq = number
            self.config.measurement_drafts[draft_id] = draft
            return {"draft": draft.model_dump()}
        except ToolError as exc:
            return exc.payload()

    @tool
    def update_measurement_draft(
        self,
        draft_id: str,
        visit_date: Optional[str] = None,
        conflict_tolerance_inches: Optional[float] = None,
        request_version: Optional[int] = None,
    ) -> dict:
        """Corrects the visit date, absorber tolerance or cited request version of a draft.

        Args:
            draft_id: Measurement draft ID from create_measurement_draft or revise_measurement_report.
            visit_date: Corrected America/Denver visit date, YYYY-MM-DD; omit to leave unchanged.
            conflict_tolerance_inches: Corrected absorber threshold in decimal inches, 0.00 to
                12.00; omit to leave unchanged.
            request_version: New current ISSUED version of the same request; omit to leave unchanged.

        Returns:
            dict: the updated draft with recomputed differences, dimension_conflict_count and
            conflict_notes.
        """
        try:
            draft = self._draft_by_id(draft_id)
            if visit_date is None and conflict_tolerance_inches is None and request_version is None:
                raise ToolError(
                    "nothing_to_update",
                    "Provide at least one of visit_date, conflict_tolerance_inches or request_version.",
                    "draft_id",
                )
            new_request_version = draft.request_version
            if request_version is not None:
                new_request_version = _as_int(request_version, "request_version", 1)
                request = self._require_current_request(draft.request_id, new_request_version)
            else:
                request = self._at(
                    self.config.field_measurement_requests,
                    "request_id",
                    draft.request_id,
                    new_request_version,
                )
                if request is None:
                    raise ToolError(
                        "unknown_request",
                        f"Field-measurement request {draft.request_id} "
                        f"v{new_request_version} no longer exists.",
                        "request_version",
                    )

            new_visit = self._check_visit_date(
                draft.visit_date if visit_date is None else visit_date, request
            )

            new_tolerance = draft.conflict_tolerance_inches
            if conflict_tolerance_inches is not None:
                new_tolerance = self._check_tolerance(conflict_tolerance_inches)

            readings, count, notes = self._derive_readings(
                [r.model_copy(deep=True) for r in draft.readings], new_tolerance
            )
            self._check_note_rules(readings)

            updated = draft.model_copy(
                update={
                    "request_version": new_request_version,
                    "visit_date": new_visit,
                    "conflict_tolerance_inches": new_tolerance,
                    "readings": readings,
                    "dimension_conflict_count": count,
                    "conflict_notes": notes,
                }
            )
            self.config.measurement_drafts[draft.draft_id] = updated
            return {"draft": updated.model_dump()}
        except ToolError as exc:
            return exc.payload()

    @tool
    def add_measurement_reading(
        self,
        draft_id: str,
        opening_id: str,
        location: str,
        drawn_inches: float,
        measured_inches: float,
        note: str = "",
    ) -> dict:
        """Adds one opening or run reading to an unsent measurement draft.

        Args:
            draft_id: Measurement draft ID.
            opening_id: Opening or run identifier unique within the draft, such as LBY-N-01.
            location: Human-readable location, such as Lobby north wall.
            drawn_inches: Architect's drawn dimension in decimal inches, 0.01 to 1200.00.
            measured_inches: Field-measured dimension in decimal inches, 0.01 to 1200.00.
            note: Conflict note; required when the difference exceeds the draft tolerance and
                must be empty otherwise. Defaults to empty.

        Returns:
            dict: the updated draft with the new reading, its difference_inches and is_conflict,
            plus recomputed dimension_conflict_count and conflict_notes.
        """
        try:
            draft = self._draft_by_id(draft_id)
            opening = _as_str(opening_id, "opening_id")
            place = _as_str(location, "location")
            if not isinstance(note, str):
                raise ToolError("invalid_type", "note must be a JSON string.", "note")
            drawn = _quantize(_as_number(drawn_inches, "drawn_inches"))
            measured = _quantize(_as_number(measured_inches, "measured_inches"))
            for name, value in (("drawn_inches", drawn), ("measured_inches", measured)):
                if value < 0.01 or value > 1200.00:
                    raise ToolError(
                        "invalid_dimension",
                        f"{name} must be between 0.01 and 1200.00 decimal inches.",
                        name,
                    )
            for existing in draft.readings:
                if existing.opening_id == opening:
                    raise ToolError(
                        "duplicate_opening",
                        f"Opening {opening} already has reading {existing.reading_id} in draft "
                        f"{draft.draft_id}; correct that reading instead.",
                        "opening_id",
                    )
            reading_id, number = self._peek_id(
                "reading_seq", "RD-", self._collect_reading_ids()
            )
            candidate = MeasurementReading(
                reading_id=reading_id,
                opening_id=opening,
                location=place,
                drawn_inches=drawn,
                measured_inches=measured,
                difference_inches=0.0,
                is_conflict=False,
                note=note,
            )
            readings, count, notes = self._derive_readings(
                [r.model_copy(deep=True) for r in draft.readings] + [candidate],
                draft.conflict_tolerance_inches,
            )
            self._check_note_rules(readings)
            updated = draft.model_copy(
                update={
                    "readings": readings,
                    "dimension_conflict_count": count,
                    "conflict_notes": notes,
                }
            )
            self.config.reading_seq = number
            self.config.measurement_drafts[draft.draft_id] = updated
            return {"draft": updated.model_dump()}
        except ToolError as exc:
            return exc.payload()

    def _collect_reading_ids(self) -> set:
        taken = set()
        for draft in self.config.measurement_drafts.values():
            for reading in draft.readings:
                taken.add(reading.reading_id)
        for report in self.config.measurement_reports.values():
            for reading in report.readings:
                taken.add(reading.reading_id)
        return taken

    @tool
    def correct_measurement_reading(
        self,
        draft_id: str,
        reading_id: str,
        opening_id: Optional[str] = None,
        location: Optional[str] = None,
        drawn_inches: Optional[float] = None,
        measured_inches: Optional[float] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Corrects or clears one reading in an unsent measurement draft.

        Args:
            draft_id: Measurement draft ID.
            reading_id: Reading identifier within the draft.
            opening_id: Corrected opening identifier; omit to leave unchanged.
            location: Corrected location; omit to leave unchanged.
            drawn_inches: Corrected drawn dimension in decimal inches; omit to leave unchanged.
            measured_inches: Corrected measured dimension in decimal inches; omit to leave unchanged.
            note: Corrected note; must be empty when the corrected reading is within the absorber.

        Returns:
            dict: the updated draft with recomputed difference, conflict totals and notes.
        """
        try:
            draft = self._draft_by_id(draft_id)
            target_id = _as_str(reading_id, "reading_id")
            index = None
            for position, reading in enumerate(draft.readings):
                if reading.reading_id == target_id:
                    index = position
                    break
            if index is None:
                raise ToolError(
                    "unknown_reading",
                    f"Reading {target_id} does not exist in draft {draft.draft_id}.",
                    "reading_id",
                )
            updates = {}
            if opening_id is not None:
                opening = _as_str(opening_id, "opening_id")
                for position, reading in enumerate(draft.readings):
                    if position != index and reading.opening_id == opening:
                        raise ToolError(
                            "duplicate_opening",
                            f"Opening {opening} already has reading {reading.reading_id}.",
                            "opening_id",
                        )
                updates["opening_id"] = opening
            if location is not None:
                updates["location"] = _as_str(location, "location")
            if drawn_inches is not None:
                value = _quantize(_as_number(drawn_inches, "drawn_inches"))
                if value < 0.01 or value > 1200.00:
                    raise ToolError(
                        "invalid_dimension",
                        "drawn_inches must be between 0.01 and 1200.00 decimal inches.",
                        "drawn_inches",
                    )
                updates["drawn_inches"] = value
            if measured_inches is not None:
                value = _quantize(_as_number(measured_inches, "measured_inches"))
                if value < 0.01 or value > 1200.00:
                    raise ToolError(
                        "invalid_dimension",
                        "measured_inches must be between 0.01 and 1200.00 decimal inches.",
                        "measured_inches",
                    )
                updates["measured_inches"] = value
            if note is not None:
                if not isinstance(note, str):
                    raise ToolError("invalid_type", "note must be a JSON string.", "note")
                updates["note"] = note
            if not updates:
                raise ToolError(
                    "nothing_to_update",
                    "Provide at least one of opening_id, location, drawn_inches, measured_inches "
                    "or note.",
                    "reading_id",
                )
            readings = [r.model_copy(deep=True) for r in draft.readings]
            readings[index] = readings[index].model_copy(update=updates)
            readings, count, notes = self._derive_readings(
                readings, draft.conflict_tolerance_inches
            )
            self._check_note_rules(readings)
            updated = draft.model_copy(
                update={
                    "readings": readings,
                    "dimension_conflict_count": count,
                    "conflict_notes": notes,
                }
            )
            self.config.measurement_drafts[draft.draft_id] = updated
            return {"draft": updated.model_dump()}
        except ToolError as exc:
            return exc.payload()

    @tool
    def remove_measurement_reading(self, draft_id: str, reading_id: str) -> dict:
        """Removes one reading from an unsent measurement draft and recomputes conflicts.

        Args:
            draft_id: Measurement draft ID.
            reading_id: Reading identifier to remove.

        Returns:
            dict: the updated draft with recomputed dimension_conflict_count and conflict_notes.
        """
        try:
            draft = self._draft_by_id(draft_id)
            target_id = _as_str(reading_id, "reading_id")
            remaining = [r for r in draft.readings if r.reading_id != target_id]
            if len(remaining) == len(draft.readings):
                raise ToolError(
                    "unknown_reading",
                    f"Reading {target_id} does not exist in draft {draft.draft_id}.",
                    "reading_id",
                )
            readings, count, notes = self._derive_readings(
                [r.model_copy(deep=True) for r in remaining], draft.conflict_tolerance_inches
            )
            self._check_note_rules(readings)
            updated = draft.model_copy(
                update={
                    "readings": readings,
                    "dimension_conflict_count": count,
                    "conflict_notes": notes,
                }
            )
            self.config.measurement_drafts[draft.draft_id] = updated
            return {"draft": updated.model_dump()}
        except ToolError as exc:
            return exc.payload()

    @tool
    def discard_draft(self, draft_type: Literal["measurement", "drawing_set"], draft_id: str) -> dict:
        """Discards an unsent measurement or drawing-set draft without consuming a business ID.

        Args:
            draft_type: Draft kind to discard: measurement or drawing_set.
            draft_id: Local draft ID to discard.

        Returns:
            dict: discarded true with the draft_type and draft_id that were removed. Issued
            versions are never affected.
        """
        try:
            if draft_type not in ("measurement", "drawing_set"):
                raise ToolError(
                    "invalid_draft_type",
                    "draft_type must be measurement or drawing_set.",
                    "draft_type",
                )
            key = _as_str(draft_id, "draft_id")
            if draft_type == "measurement":
                if key not in self.config.measurement_drafts:
                    raise ToolError(
                        "unknown_draft",
                        f"Measurement draft {key} does not exist; an issued draft no longer exists.",
                        "draft_id",
                    )
                del self.config.measurement_drafts[key]
            else:
                if key not in self.config.drawing_set_drafts:
                    raise ToolError(
                        "unknown_draft",
                        f"Drawing-set draft {key} does not exist; an issued draft no longer exists.",
                        "draft_id",
                    )
                del self.config.drawing_set_drafts[key]
            return {"discarded": True, "draft_type": draft_type, "draft_id": key}
        except ToolError as exc:
            return exc.payload()

    @tool
    def issue_measurement_report(self, draft_id: str) -> dict:
        """Issues a measurement draft as the next version of a measurement report.

        Requires a current ISSUED request and at least one reading. A new draft starts a fresh
        FM-2026-#### at version 1; a revision draft continues its source report at the next
        version with predecessor_version naming it, and the earlier version becomes SUPERSEDED.

        Args:
            draft_id: Measurement draft ID to issue.

        Returns:
            dict: payload_path measurement_report plus the complete issued report wire with its
            readings, dimension_conflict_count, conflict_notes and issued_at.
        """
        try:
            draft = self._draft_by_id(draft_id)
            request = self._require_current_request(draft.request_id, draft.request_version)
            if not draft.readings:
                raise ToolError(
                    "empty_readings",
                    "A measurement report needs at least one reading before it can be issued.",
                    "draft_id",
                )
            readings, count, notes = self._derive_readings(
                [r.model_copy(deep=True) for r in draft.readings],
                draft.conflict_tolerance_inches,
            )
            self._check_note_rules(readings)
            if count != draft.dimension_conflict_count or notes != draft.conflict_notes:
                raise ToolError(
                    "inconsistent_conflict_totals",
                    "dimension_conflict_count and conflict_notes do not match the stored readings; "
                    "update the draft before issuing.",
                    "draft_id",
                )

            source = None
            if draft.source_report_id is not None:
                source = self._at(
                    self.config.measurement_reports,
                    "measurement_report_id",
                    draft.source_report_id,
                    draft.source_report_version or 0,
                )
                if source is None or not self._report_is_current_issued(
                    source.measurement_report_id, source.version
                ):
                    raise ToolError(
                        "stale_source",
                        f"Measurement report {draft.source_report_id} "
                        f"v{draft.source_report_version} is no longer the current ISSUED version.",
                        "draft_id",
                    )

            if source is None:
                report_id, number = self._peek_id(
                    "measurement_seq", "FM-2026-", self._taken(
                        self.config.measurement_reports, "measurement_report_id"
                    )
                )
                version = 1
                predecessor = None
            else:
                report_id = source.measurement_report_id
                version = source.version + 1
                predecessor = source.version
                number = self.config.measurement_seq

            report = MeasurementReport(
                record_key=f"{report_id}#{version}",
                measurement_report_id=report_id,
                version=version,
                predecessor_version=predecessor,
                status="ISSUED",
                request_id=request.request_id,
                request_version=request.version,
                account_id=self.config.project.account_id,
                opportunity_id=self.config.project.opportunity_id,
                visit_date=draft.visit_date,
                conflict_tolerance_inches=draft.conflict_tolerance_inches,
                readings=readings,
                dimension_conflict_count=count,
                conflict_notes=notes,
                issued_at=self._now_instant(),
            )
            if source is None:
                self.config.measurement_seq = number
            else:
                source.status = "SUPERSEDED"
            self.config.measurement_reports[report.record_key] = report
            del self.config.measurement_drafts[draft.draft_id]
            return {
                "payload_path": "measurement_report",
                "measurement_report": self._report_wire(report),
            }
        except ToolError as exc:
            return exc.payload()

    @tool
    def withdraw_measurement_report(self, measurement_report_id: str, version: int) -> dict:
        """Withdraws a current issued measurement report with a terminal WITHDRAWN version.

        Args:
            measurement_report_id: Measurement report business ID to withdraw.
            version: Current ISSUED version to withdraw.

        Returns:
            dict: payload_path measurement_report plus the new WITHDRAWN wire; the prior version
            stays readable as SUPERSEDED and no longer authorizes a drawing set.
        """
        try:
            report_id = _as_str(measurement_report_id, "measurement_report_id")
            source_version = _as_int(version, "version", 1)
            source = self._at(
                self.config.measurement_reports, "measurement_report_id", report_id, source_version
            )
            if source is None:
                raise ToolError(
                    "unknown_measurement_report",
                    f"Measurement report {report_id} v{source_version} does not exist.",
                    "measurement_report_id",
                )
            if not self._report_is_current_issued(report_id, source_version):
                raise ToolError(
                    "invalid_transition",
                    f"Measurement report {report_id} v{source_version} is not the current ISSUED "
                    "version and cannot be withdrawn.",
                    "version",
                )
            withdrawn = MeasurementReport(
                record_key=f"{report_id}#{source_version + 1}",
                measurement_report_id=report_id,
                version=source_version + 1,
                predecessor_version=source_version,
                status="WITHDRAWN",
                request_id=source.request_id,
                request_version=source.request_version,
                account_id=source.account_id,
                opportunity_id=source.opportunity_id,
                visit_date=source.visit_date,
                conflict_tolerance_inches=source.conflict_tolerance_inches,
                readings=[r.model_copy(deep=True) for r in source.readings],
                dimension_conflict_count=source.dimension_conflict_count,
                conflict_notes=source.conflict_notes,
                issued_at=self._now_instant(),
            )
            source.status = "SUPERSEDED"
            self.config.measurement_reports[withdrawn.record_key] = withdrawn
            return {
                "payload_path": "measurement_report",
                "measurement_report": self._report_wire(withdrawn),
            }
        except ToolError as exc:
            return exc.payload()

    # -- drawing-set drafts -------------------------------------------------

    @tool
    def create_drawing_set_draft(
        self, measurement_report_id: str, measurement_report_version: int
    ) -> dict:
        """Starts an unsent drawing-set draft from a current measurement-report version.

        The finish schedule reference and its verbatim callout lines are copied from FS-2026-03;
        the caller cannot supply callouts or any approved finish code.

        Args:
            measurement_report_id: Measurement report business ID to draw from.
            measurement_report_version: Current ISSUED measurement-report version to cite.

        Returns:
            dict: draft with its draft_id, the measurement basis, FS-2026-03 callouts, empty
            sheets and drawing_sheet_count 0; set sheets with set_drawing_sheets.
        """
        try:
            report_id = _as_str(measurement_report_id, "measurement_report_id")
            version = _as_int(measurement_report_version, "measurement_report_version", 1)
            report = self._at(
                self.config.measurement_reports, "measurement_report_id", report_id, version
            )
            if report is None:
                raise ToolError(
                    "unknown_measurement_report",
                    f"Measurement report {report_id} v{version} does not exist.",
                    "measurement_report_id",
                )
            if not self._report_basis_current(report):
                raise ToolError(
                    "stale_measurement_basis",
                    f"Measurement report {report_id} v{version} is not a current ISSUED report "
                    "whose request is current ISSUED.",
                    "measurement_report_version",
                )
            finish = self.config.finish_schedule
            draft_id, number = self._peek_id(
                "drawing_set_draft_seq", "DD-", set(self.config.drawing_set_drafts.keys())
            )
            draft = DrawingSetDraft(
                draft_id=draft_id,
                source_drawing_set_id=None,
                source_version=None,
                measurement_report_id=report.measurement_report_id,
                measurement_report_version=report.version,
                finish_schedule_ref=finish.finish_schedule_ref,
                finish_callouts=list(finish.lines),
                sheets=[],
                drawing_sheet_count=0,
            )
            self.config.drawing_set_draft_seq = number
            self.config.drawing_set_drafts[draft_id] = draft
            return {"draft": draft.model_dump()}
        except ToolError as exc:
            return exc.payload()

    @tool
    def revise_drawing_set(
        self,
        drawing_set_id: str,
        source_version: int,
        measurement_report_version: int,
    ) -> dict:
        """Creates an editable draft for a new drawing-set version.

        Args:
            drawing_set_id: Drawing-set business ID to revise.
            source_version: Current ISSUED set version to revise.
            measurement_report_version: Current ISSUED measurement-report version to cite on the
                new set version.

        Returns:
            dict: draft carrying source_drawing_set_id and source_version, the copied sheets and
            callouts and the updated measurement basis; issue it with issue_drawing_set.
        """
        try:
            set_id = _as_str(drawing_set_id, "drawing_set_id")
            version = _as_int(source_version, "source_version", 1)
            report_version = _as_int(measurement_report_version, "measurement_report_version", 1)
            source = self._at(self.config.drawing_sets, "drawing_set_id", set_id, version)
            if source is None:
                raise ToolError(
                    "unknown_drawing_set",
                    f"Drawing set {set_id} v{version} does not exist.",
                    "drawing_set_id",
                )
            if not self._set_is_current_issued(set_id, version):
                raise ToolError(
                    "stale_source",
                    f"Drawing set {set_id} v{version} is not the current ISSUED version.",
                    "source_version",
                )
            report = self._at(
                self.config.measurement_reports,
                "measurement_report_id",
                source.measurement_report_id,
                report_version,
            )
            if report is None:
                raise ToolError(
                    "unknown_measurement_report",
                    f"Measurement report {source.measurement_report_id} v{report_version} does not exist.",
                    "measurement_report_version",
                )
            if not self._report_basis_current(report):
                raise ToolError(
                    "stale_measurement_basis",
                    f"Measurement report {report.measurement_report_id} v{report.version} is not a "
                    "current ISSUED report whose request is current ISSUED.",
                    "measurement_report_version",
                )
            finish = self.config.finish_schedule
            draft_id, number = self._peek_id(
                "drawing_set_draft_seq", "DD-", set(self.config.drawing_set_drafts.keys())
            )
            draft = DrawingSetDraft(
                draft_id=draft_id,
                source_drawing_set_id=source.drawing_set_id,
                source_version=source.version,
                measurement_report_id=report.measurement_report_id,
                measurement_report_version=report.version,
                finish_schedule_ref=finish.finish_schedule_ref,
                finish_callouts=list(finish.lines),
                sheets=[s.model_copy(deep=True) for s in source.sheets],
                drawing_sheet_count=len(source.sheets),
            )
            self.config.drawing_set_draft_seq = number
            self.config.drawing_set_drafts[draft_id] = draft
            return {"draft": draft.model_dump()}
        except ToolError as exc:
            return exc.payload()

    @tool
    def set_drawing_sheets(self, draft_id: str, sheets: List[Dict[str, str]]) -> dict:
        """Sets the ordered sheet list on a drawing-set draft and derives drawing_sheet_count.

        Sheet numbers must share a prefix and increase by exactly one in array order. Each sheet
        date is an America/Denver calendar date on or after the measured site visit and not after
        today.

        Args:
            draft_id: Drawing-set draft ID.
            sheets: Ordered array of objects with sheet_number, title, sheet_size and sheet_date
                (YYYY-MM-DD); at least one sheet is required.

        Returns:
            dict: the updated draft with the stored sheet list and drawing_sheet_count equal to
            the number of sheets.
        """
        try:
            draft = self._drawing_draft_by_id(draft_id)
            parsed = self._parse_sheets(sheets)
            if not parsed:
                raise ToolError(
                    "empty_sheet_list",
                    "A drawing set requires at least one sheet.",
                    "sheets",
                )
            report = self._at(
                self.config.measurement_reports,
                "measurement_report_id",
                draft.measurement_report_id,
                draft.measurement_report_version,
            )
            if report is None:
                raise ToolError(
                    "unknown_measurement_report",
                    f"Measurement report {draft.measurement_report_id} "
                    f"v{draft.measurement_report_version} no longer exists.",
                    "draft_id",
                )
            self._check_sheets(parsed, report)
            updated = draft.model_copy(
                update={"sheets": parsed, "drawing_sheet_count": len(parsed)}
            )
            self.config.drawing_set_drafts[draft.draft_id] = updated
            return {"draft": updated.model_dump()}
        except ToolError as exc:
            return exc.payload()

    @tool
    def issue_drawing_set(self, draft_id: str) -> dict:
        """Issues a drawing-set draft as the next version and exports its sheet-count wire.

        Requires a current ISSUED measurement report whose request is current ISSUED, a valid
        non-empty sheet list and callouts still matching FS-2026-03. A new draft starts a fresh
        DS-2026-#### at version 1; a revision draft continues its source set at the next version
        with predecessor_version naming it, and the earlier version becomes SUPERSEDED.

        Args:
            draft_id: Drawing-set draft ID to issue.

        Returns:
            dict: payload_path drawing_set plus the complete issued set wire, whose
            drawing_sheet_count is the number the mill republishes on its submittal.
        """
        try:
            draft = self._drawing_draft_by_id(draft_id)
            report = self._at(
                self.config.measurement_reports,
                "measurement_report_id",
                draft.measurement_report_id,
                draft.measurement_report_version,
            )
            if report is None:
                raise ToolError(
                    "unknown_measurement_report",
                    f"Measurement report {draft.measurement_report_id} "
                    f"v{draft.measurement_report_version} no longer exists.",
                    "draft_id",
                )
            if not self._report_basis_current(report):
                raise ToolError(
                    "stale_measurement_basis",
                    f"Measurement report {report.measurement_report_id} v{report.version} is not a "
                    "current ISSUED report whose request is current ISSUED; issue a new "
                    "measurement version first.",
                    "draft_id",
                )
            if not draft.sheets:
                raise ToolError(
                    "empty_sheet_list",
                    "A drawing set requires at least one sheet before it can be issued.",
                    "draft_id",
                )
            self._check_sheets([s.model_copy(deep=True) for s in draft.sheets], report)
            if draft.finish_schedule_ref != self.config.finish_schedule.finish_schedule_ref or list(
                draft.finish_callouts
            ) != list(self.config.finish_schedule.lines):
                raise ToolError(
                    "finish_callouts_mismatch",
                    "finish_callouts must copy FS-2026-03 verbatim; the studio cannot author or "
                    "change a finish decision.",
                    "draft_id",
                )

            source = None
            if draft.source_drawing_set_id is not None:
                source = self._at(
                    self.config.drawing_sets,
                    "drawing_set_id",
                    draft.source_drawing_set_id,
                    draft.source_version or 0,
                )
                if source is None or not self._set_is_current_issued(
                    source.drawing_set_id, source.version
                ):
                    raise ToolError(
                        "stale_source",
                        f"Drawing set {draft.source_drawing_set_id} v{draft.source_version} is no "
                        "longer the current ISSUED version.",
                        "draft_id",
                    )

            if source is None:
                set_id, number = self._peek_id(
                    "drawing_seq", "DS-2026-", self._taken(self.config.drawing_sets, "drawing_set_id")
                )
                version = 1
                predecessor = None
            else:
                set_id = source.drawing_set_id
                version = source.version + 1
                predecessor = source.version
                number = self.config.drawing_seq

            record = DrawingSet(
                record_key=f"{set_id}#{version}",
                drawing_set_id=set_id,
                version=version,
                predecessor_version=predecessor,
                status="ISSUED",
                account_id=self.config.project.account_id,
                opportunity_id=self.config.project.opportunity_id,
                measurement_report_id=report.measurement_report_id,
                measurement_report_version=report.version,
                finish_schedule_ref=draft.finish_schedule_ref,
                finish_callouts=list(draft.finish_callouts),
                sheets=[s.model_copy(deep=True) for s in draft.sheets],
                drawing_sheet_count=len(draft.sheets),
                issued_at=self._now_instant(),
            )
            if source is None:
                self.config.drawing_seq = number
            else:
                source.status = "SUPERSEDED"
            self.config.drawing_sets[record.record_key] = record
            del self.config.drawing_set_drafts[draft.draft_id]
            return {
                "payload_path": "drawing_set",
                "drawing_set": self._set_wire(record),
            }
        except ToolError as exc:
            return exc.payload()

    @tool
    def withdraw_drawing_set(self, drawing_set_id: str, version: int) -> dict:
        """Withdraws a current issued drawing set with a terminal WITHDRAWN version.

        Args:
            drawing_set_id: Drawing-set business ID to withdraw.
            version: Current ISSUED set version to withdraw.

        Returns:
            dict: payload_path drawing_set plus the new WITHDRAWN wire; the prior version stays
            readable as SUPERSEDED and is not citable.
        """
        try:
            set_id = _as_str(drawing_set_id, "drawing_set_id")
            source_version = _as_int(version, "version", 1)
            source = self._at(self.config.drawing_sets, "drawing_set_id", set_id, source_version)
            if source is None:
                raise ToolError(
                    "unknown_drawing_set",
                    f"Drawing set {set_id} v{source_version} does not exist.",
                    "drawing_set_id",
                )
            if not self._set_is_current_issued(set_id, source_version):
                raise ToolError(
                    "invalid_transition",
                    f"Drawing set {set_id} v{source_version} is not the current ISSUED version "
                    "and cannot be withdrawn.",
                    "version",
                )
            withdrawn = DrawingSet(
                record_key=f"{set_id}#{source_version + 1}",
                drawing_set_id=set_id,
                version=source_version + 1,
                predecessor_version=source_version,
                status="WITHDRAWN",
                account_id=source.account_id,
                opportunity_id=source.opportunity_id,
                measurement_report_id=source.measurement_report_id,
                measurement_report_version=source.measurement_report_version,
                finish_schedule_ref=source.finish_schedule_ref,
                finish_callouts=list(source.finish_callouts),
                sheets=[s.model_copy(deep=True) for s in source.sheets],
                drawing_sheet_count=source.drawing_sheet_count,
                issued_at=self._now_instant(),
            )
            source.status = "SUPERSEDED"
            self.config.drawing_sets[withdrawn.record_key] = withdrawn
            return {
                "payload_path": "drawing_set",
                "drawing_set": self._set_wire(withdrawn),
            }
        except ToolError as exc:
            return exc.payload()

    # -- inbound review relay ----------------------------------------------

    @tool
    def receive_submittal_review_relay(self, payload: Dict[str, PayloadValue]) -> dict:
        """Imports CedarWorks Millwork's relay of the architect's submittal review.

        The relay must name a current ISSUED drawing-set version whose measurement basis and
        request are current ISSUED, and may not be relayed before that set was issued or after the
        current clock. An APPROVED or APPROVED_AS_NOTED decision requires an approved_finish_code
        from FS-2026-03; REVISE_AND_RESUBMIT and REJECTED require a null one. A higher version of
        the same relay ID corrects its decision or withdraws it, and a terminal WITHDRAWN relay
        version returns the set to AWAITING_REVIEW.

        Args:
            payload: Exact 15-key relay wire: relay_id, version, predecessor_version, status,
                review_id, review_version, submittal_id, submittal_version, decision,
                resubmittal_required, approved_finish_code, comments, drawing_set_id,
                drawing_set_version, relayed_at.

        Returns:
            dict: payload_path relay, the stored relay wire, created, and a drawing_set summary
            carrying its recomputed review_standing and citable flag.
        """
        try:
            if not isinstance(payload, dict):
                raise ToolError("invalid_payload", "payload must be a JSON object.", "payload")
            if set(payload.keys()) != set(_RELAY_KEYS):
                missing = sorted(set(_RELAY_KEYS) - set(payload.keys()))
                unexpected = sorted(set(payload.keys()) - set(_RELAY_KEYS))
                raise ToolError(
                    "invalid_payload",
                    f"payload must contain exactly the 15 relay keys; missing={missing}, "
                    f"unexpected={unexpected}.",
                    "payload",
                )
            relay_id = _as_str(payload["relay_id"], "relay_id")
            version = _as_int(payload["version"], "version", 1)
            predecessor_raw = payload["predecessor_version"]
            predecessor: Optional[int] = None
            if predecessor_raw is not None:
                predecessor = _as_int(predecessor_raw, "predecessor_version", 1)
            status = _as_str(payload["status"], "status")
            if status not in ("ISSUED", "WITHDRAWN"):
                raise ToolError(
                    "invalid_status",
                    "status must be ISSUED or WITHDRAWN; SUPERSEDED is assigned by the recipient.",
                    "status",
                )
            review_id = _as_str(payload["review_id"], "review_id")
            review_version = _as_int(payload["review_version"], "review_version", 1)
            submittal_id = _as_str(payload["submittal_id"], "submittal_id")
            submittal_version = _as_int(payload["submittal_version"], "submittal_version", 1)
            decision = _as_str(payload["decision"], "decision")
            allowed_decisions = (
                "APPROVED",
                "APPROVED_AS_NOTED",
                "REVISE_AND_RESUBMIT",
                "REJECTED",
            )
            if decision not in allowed_decisions:
                raise ToolError(
                    "invalid_decision",
                    f"decision must be one of {list(allowed_decisions)}.",
                    "decision",
                )
            resubmittal = payload["resubmittal_required"]
            if not isinstance(resubmittal, bool):
                raise ToolError(
                    "invalid_type", "resubmittal_required must be a JSON boolean.", "resubmittal_required"
                )
            approved_raw = payload["approved_finish_code"]
            approved_code: Optional[str] = None
            if approved_raw is not None:
                approved_code = _as_str(approved_raw, "approved_finish_code")
            comments_raw = payload["comments"]
            comments: Optional[str] = None
            if comments_raw is not None:
                if not isinstance(comments_raw, str):
                    raise ToolError("invalid_type", "comments must be a string or null.", "comments")
                comments = comments_raw
            drawing_set_id = _as_str(payload["drawing_set_id"], "drawing_set_id")
            drawing_set_version = _as_int(payload["drawing_set_version"], "drawing_set_version", 1)
            relayed_at = _as_str(payload["relayed_at"], "relayed_at")

            approved_family = decision in ("APPROVED", "APPROVED_AS_NOTED")
            if approved_family:
                if approved_code is None:
                    raise ToolError(
                        "invalid_precondition",
                        f"decision {decision} requires an approved_finish_code from FS-2026-03.",
                        "approved_finish_code",
                    )
                if approved_code not in self.config.finish_schedule.lines:
                    raise ToolError(
                        "unknown_finish_code",
                        f"approved_finish_code {approved_code} is not a line of "
                        f"{self.config.finish_schedule.finish_schedule_ref}: "
                        f"{list(self.config.finish_schedule.lines)}.",
                        "approved_finish_code",
                    )
            elif approved_code is not None:
                raise ToolError(
                    "invalid_precondition",
                    f"decision {decision} must carry approved_finish_code null.",
                    "approved_finish_code",
                )

            drawing_set = self._at(
                self.config.drawing_sets, "drawing_set_id", drawing_set_id, drawing_set_version
            )
            if drawing_set is None:
                raise ToolError(
                    "unknown_drawing_set",
                    f"Drawing set {drawing_set_id} v{drawing_set_version} was never issued.",
                    "drawing_set_id",
                )
            if not self._set_is_current_issued(drawing_set_id, drawing_set_version):
                raise ToolError(
                    "stale_drawing_set",
                    f"Drawing set {drawing_set_id} v{drawing_set_version} is not the current ISSUED "
                    "version; a relay may only name the current set version.",
                    "drawing_set_version",
                )
            report = self._at(
                self.config.measurement_reports,
                "measurement_report_id",
                drawing_set.measurement_report_id,
                drawing_set.measurement_report_version,
            )
            if report is None or not self._report_basis_current(report):
                raise ToolError(
                    "stale_measurement_basis",
                    f"Drawing set {drawing_set_id} v{drawing_set_version} rests on a measurement "
                    "basis that is no longer current ISSUED.",
                    "drawing_set_version",
                )

            try:
                relayed_dt = _parse_instant(relayed_at)
            except ValueError as exc:
                raise ToolError("invalid_timestamp", f"relayed_at: {exc}", "relayed_at")
            issued_dt = _parse_instant(drawing_set.issued_at)
            if relayed_dt < issued_dt:
                raise ToolError(
                    "invalid_timestamp",
                    f"relayed_at {relayed_at} is earlier than the set issue instant "
                    f"{drawing_set.issued_at}.",
                    "relayed_at",
                )
            if relayed_dt > self._now():
                raise ToolError(
                    "future_timestamp",
                    f"relayed_at {relayed_at} is later than the current clock "
                    f"{self.config.current_time}.",
                    "relayed_at",
                )
            if version == 1 and predecessor is not None:
                raise ToolError(
                    "invalid_precondition",
                    "predecessor_version must be null on version 1.",
                    "predecessor_version",
                )
            if version > 1 and predecessor is None:
                raise ToolError(
                    "invalid_precondition",
                    f"version {version} must name predecessor_version {version - 1}.",
                    "predecessor_version",
                )

            wire = {
                "relay_id": relay_id,
                "version": version,
                "predecessor_version": predecessor,
                "status": status,
                "review_id": review_id,
                "review_version": review_version,
                "submittal_id": submittal_id,
                "submittal_version": submittal_version,
                "decision": decision,
                "resubmittal_required": resubmittal,
                "approved_finish_code": approved_code,
                "comments": comments,
                "drawing_set_id": drawing_set_id,
                "drawing_set_version": drawing_set_version,
                "relayed_at": _norm_instant(relayed_dt),
            }

            for row in self.config.review_relays.values():
                if row.relay_id == relay_id:
                    # Corrections and withdrawals of this relay use a higher version.
                    continue
                if row.review_id == review_id and row.review_version == review_version:
                    raise ToolError(
                        "duplicate_review",
                        f"Architect review {review_id} v{review_version} is already relayed as "
                        f"{row.relay_id} v{row.version}.",
                        "review_version",
                    )

            latest = self._latest(self.config.review_relays, "relay_id", relay_id)
            if latest is None:
                if version != 1:
                    raise ToolError(
                        "invalid_precondition",
                        f"Relay {relay_id} has no stored version; the first received version must "
                        "be version 1.",
                        "version",
                    )
                for row in self.config.review_relays.values():
                    if row.drawing_set_id != drawing_set_id:
                        continue
                    if row.drawing_set_version != drawing_set_version:
                        continue
                    other = self._latest(self.config.review_relays, "relay_id", row.relay_id)
                    if (
                        other is not None
                        and other.status == "ISSUED"
                        and other.drawing_set_id == drawing_set_id
                        and other.drawing_set_version == drawing_set_version
                    ):
                        raise ToolError(
                            "conflicting_relay",
                            f"Drawing set {drawing_set_id} v{drawing_set_version} already has the "
                            f"current relay {other.relay_id} v{other.version}; correct that relay "
                            "with a higher version instead.",
                            "drawing_set_id",
                        )
            else:
                if version == latest.version:
                    if self._relay_wire(latest) == wire:
                        return {
                            "payload_path": "relay",
                            "relay": self._relay_wire(latest),
                            "created": False,
                            "drawing_set": {
                                "drawing_set_id": drawing_set_id,
                                "version": drawing_set_version,
                                "review_standing": self._standing(drawing_set),
                                "citable": self._citable(drawing_set),
                            },
                        }
                    raise ToolError(
                        "duplicate_version",
                        f"Relay {relay_id} v{version} is already stored with different values; "
                        "export a higher version instead.",
                        "version",
                    )
                if version < latest.version:
                    raise ToolError(
                        "stale_version",
                        f"Relay {relay_id} v{version} is older than the stored v{latest.version}.",
                        "version",
                    )
                if latest.status == "WITHDRAWN":
                    raise ToolError(
                        "terminal_version",
                        f"Relay {relay_id} v{latest.version} is WITHDRAWN; no later version can be "
                        "received.",
                        "version",
                    )
                if version != latest.version + 1:
                    raise ToolError(
                        "invalid_precondition",
                        f"Relay {relay_id} v{version} cannot be stored because the next acceptable "
                        f"version is v{latest.version + 1}.",
                        "version",
                    )
                if predecessor != latest.version:
                    raise ToolError(
                        "invalid_precondition",
                        f"Relay {relay_id} v{version} cannot be stored because its predecessor does "
                        f"not name the current version v{latest.version}.",
                        "predecessor_version",
                    )

            record = ReviewRelay(record_key=f"{relay_id}#{version}", **wire)
            if latest is not None:
                latest.status = "SUPERSEDED"
            self.config.review_relays[record.record_key] = record
            return {
                "payload_path": "relay",
                "relay": self._relay_wire(record),
                "created": True,
                "drawing_set": {
                    "drawing_set_id": drawing_set_id,
                    "version": drawing_set_version,
                    "review_standing": self._standing(drawing_set),
                    "citable": self._citable(drawing_set),
                },
            }
        except ToolError as exc:
            return exc.payload()


TOOL_CLASS = MillworkDetail
