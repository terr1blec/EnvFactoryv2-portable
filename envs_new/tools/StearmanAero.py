"""StearmanAero — Part 145 repair-station project-manager console for the September 2026
C-check of Boeing 737-800BCF tail N742PC (work order WO-2026-0142) at Wichita, Kansas.

The module holds the full Pydantic v2 state model (``StearmanAeroConfig``), the authoring
policy used by the fixture host, and the tool class ``StearmanAero``.
"""

import functools
import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_INITIAL_TIME = "2026-09-14T14:00:00+00:00"
_OPENING_INSTANT = "2026-09-14T14:00:00Z"
_OPENING_DT = datetime(2026, 9, 14, 14, 0, tzinfo=timezone.utc)

GATE_OPERATOR_CODE = "PCA-01"
GATE_TAIL_NUMBER = "N742PC"
GATE_COMPONENT_ORDER_ID = "CWO-2026-0117"
GATE_NDT_REQUEST_ID = "NDT-2026-0088"
GATE_SERIAL_NUMBER = "LG-4471"
GEAR_SHOP_CERTIFICATE = "CRS-145-0773"
OWN_CERTIFICATE = "CRS-145-2214"

_WO_STATUSES = ("ISSUED", "WITHDRAWN")
_CHECK_TYPES = ("C_CHECK", "A_CHECK", "LINE")
_SCOPE_CODES = ("LANDING_GEAR_OVERHAUL", "NDT", "AIRFRAME_STRUCTURE", "COMPONENT_REPLACEMENT")
_ORDER_STATUSES = ("OPEN", "CANCELLED")
_REQUEST_STATUSES = ("OPEN", "CANCELLED")
_SUBJECT_TYPES = ("AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT")
_NDT_METHODS = ("FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE")
_NDT_RESULTS = ("ACCEPTED", "REJECTED", "INCONCLUSIVE", "VOID")
_WORK_STATUSES = ("OVERHAULED", "REPAIRED", "INSPECTED_TESTED", "MODIFIED")
_RELEASE_STATUSES = ("RELEASED", "VOID")
_SHIPMENT_STATUSES = ("SHIPPED", "CANCELLED")
_CERT_REQUIREMENTS = ("8130_3", "NONE")
_OVERHAUL_REASONS = ("SCHEDULED", "UNSCHEDULED_DAMAGE")
_UNITS = ("EA",)
_CURRENCIES = ("USD",)

_RECORD_TYPES = ("MAINTENANCE_WORK_ORDER", "COMPONENT_RELEASE", "NDT_REPORT", "SHIPMENT_CONFIRMATION")

_WIRE_ID_FIELDS = {
    "MAINTENANCE_WORK_ORDER": "work_order_id",
    "COMPONENT_RELEASE": "component_release_id",
    "NDT_REPORT": "inspection_report_id",
    "SHIPMENT_CONFIRMATION": "shipment_confirmation_id",
}

_REFERENCE_ROWS = [
    ("PCA-01", "Prairie Cargo Air"),
    ("N742PC", "N742PC"),
    ("CRS-145-2214", "Stearman Aero"),
    ("CRS-145-0773", "Mid-Continent Gear"),
    ("NDT-118", "Air Capital NDT"),
    ("SUP-0412", "Wichita Spares"),
]


# --------------------------------------------------------------------------------------
# Refusals and small validators
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope details."""

    def __init__(self, code, message, field=None, extra=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra or {}

    def envelope(self):
        body = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        body.update(self.extra)
        return {"success": False, "error": body}


def _tool_guard(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # malformed input must never leak a half-applied write
            return {"success": False, "error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    return wrapper


def _need_str(value, field):
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string; got {value!r}", field)
    if value == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
    return value


def _need_optional_str(value, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string or null; got {value!r}", field)
    if value == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string or null", field)
    return value


def _need_int(value, field, minimum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer; got {value!r}", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}; got {value}", field)
    return value


def _need_number(value, field, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number; got {value!r}", field)
    num = float(value)
    if not math.isfinite(num):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number", field)
    if minimum is not None and num < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}; got {num}", field)
    return num


def _need_literal(value, field, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be one of {list(allowed)}; got {value!r}", field)
    return value


def _need_code_list(value, field, allowed):
    if not isinstance(value, list):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an array of {list(allowed)}; got {value!r}", field)
    if not value:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must contain at least one of {list(allowed)}", field)
    out = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            raise _Refusal("INVALID_ARGUMENT", f"{field} contains {item!r}; accepted values: {list(allowed)}", field)
        if item in out:
            raise _Refusal("INVALID_ARGUMENT", f"{field} repeats {item!r}; every value must be unique", field)
        out.append(item)
    return out


def _need_date(value, field):
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a calendar date in YYYY-MM-DD form; got {value!r}", field)
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_ARGUMENT", f"{field} is not a real calendar date: {value!r}", field)
    return value


def _need_instant(value, field):
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 date-time string; got {value!r}",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_ARGUMENT", f"{field} is not a valid ISO 8601 date-time: {value!r}", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must carry a timezone offset or Z: {value!r}", field)
    return parsed.astimezone(timezone.utc)


def _parse_dt(value):
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _fmt_dt(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _nth_sunday(year, month, n):
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_date(instant):
    """Local America/Chicago calendar date for a UTC instant (US DST rules)."""
    naive = instant.astimezone(timezone.utc).replace(tzinfo=None)
    year = naive.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(2, 0)) + timedelta(hours=6)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(2, 0)) + timedelta(hours=5)
    if dst_start <= naive < dst_end:
        return (naive - timedelta(hours=5)).date()
    return (naive - timedelta(hours=6)).date()


def _round_hours(value, field):
    num = _need_number(value, field, 0.0)
    return float(Decimal(str(num)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _rr_key(record_type, business_id, version):
    return f"{record_type}|{business_id}|v{version}"


def _owned_key(business_id, version):
    return f"{business_id}|v{version}"


def _owned_versions(collection, id_field, business_id):
    rows = [row for row in collection.values() if getattr(row, id_field) == business_id]
    rows.sort(key=lambda row: row.version)
    return rows


def _current_owned(collection, id_field, business_id):
    rows = _owned_versions(collection, id_field, business_id)
    return rows[-1] if rows else None


def _owned_ids(collection, id_field):
    return sorted({getattr(row, id_field) for row in collection.values()})


# --------------------------------------------------------------------------------------
# Wire bodies
# --------------------------------------------------------------------------------------


class MaintenanceWorkOrderWire(BaseModel):
    work_order_id: str
    version: int = Field(ge=1)
    work_order_status: Literal["ISSUED", "WITHDRAWN"]
    operator_code: str
    tail_number: str
    aircraft_type: str
    check_type: Literal["C_CHECK", "A_CHECK", "LINE"]
    induction_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    due_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    scope_codes: List[Literal["LANDING_GEAR_OVERHAUL", "NDT", "AIRFRAME_STRUCTURE", "COMPONENT_REPLACEMENT"]] = Field(
        min_length=1
    )
    planned_labor_hours: float
    currency: Literal["USD"]
    issued_at: str


class ComponentReleaseWire(BaseModel):
    component_release_id: str
    version: int = Field(ge=1)
    component_order_id: str
    component_order_version: int = Field(ge=1)
    form_tracking_number: str
    part_number: str
    serial_number: str
    work_status: Literal["OVERHAULED", "REPAIRED", "INSPECTED_TESTED", "MODIFIED"]
    approved_data_reference: str
    certificate_number: str
    release_status: Literal["RELEASED", "VOID"]
    released_at: str


class NDTReportWire(BaseModel):
    inspection_report_id: str
    version: int = Field(ge=1)
    inspection_request_id: str
    inspection_request_version: int = Field(ge=1)
    subject_type: Literal["AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT"]
    subject_serial_number: Optional[str]
    method: Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]
    result: Literal["ACCEPTED", "REJECTED", "INCONCLUSIVE", "VOID"]
    indication_count: int = Field(ge=0)
    finding_note: Optional[str]
    level_iii_certification: str
    equipment_calibration_due: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    completed_at: str


class ShipmentConfirmationWire(BaseModel):
    shipment_confirmation_id: str
    version: int = Field(ge=1)
    part_order_id: str
    part_order_version: int = Field(ge=1)
    shipment_status: Literal["SHIPPED", "CANCELLED"]
    part_number: str
    quantity_shipped: int = Field(ge=0)
    unit: Literal["EA"]
    lot_number: str
    airworthiness_tag_number: Optional[str]
    carrier: str
    tracking_number: Optional[str]
    shipped_at: str


WireBody = Union[MaintenanceWorkOrderWire, ComponentReleaseWire, NDTReportWire, ShipmentConfirmationWire]


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class SharedReference(BaseModel):
    reference_code: str = Field(description="Exact shared reference code")
    display_name: str = Field(description="Exact display name paired with the code")


class ReceivedPeerRecord(BaseModel):
    record_type: Literal["MAINTENANCE_WORK_ORDER", "COMPONENT_RELEASE", "NDT_REPORT", "SHIPMENT_CONFIRMATION"]
    business_id: str
    version: int = Field(ge=1)
    record: WireBody
    acceptance_status: Literal["ACCEPTED", "DISCREPANCY"]
    discrepancy_reason: Optional[str] = None
    warning: Optional[str] = None
    received_at: str


class WorkPackage(BaseModel):
    work_package_id: str
    work_order_id: str
    work_order_version: int = Field(ge=1)
    check_type: Literal["C_CHECK", "A_CHECK", "LINE"]
    scope_codes: List[Literal["LANDING_GEAR_OVERHAUL", "NDT", "AIRFRAME_STRUCTURE", "COMPONENT_REPLACEMENT"]] = Field(
        min_length=1
    )
    induction_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    due_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: Literal["OPEN", "CLOSED"]
    opened_at: str


class TaskCard(BaseModel):
    task_card_id: str
    work_package_id: str
    scope_code: Literal["LANDING_GEAR_OVERHAUL", "NDT", "AIRFRAME_STRUCTURE", "COMPONENT_REPLACEMENT"]
    task_description: str
    planned_labor_hours: float = Field(ge=0.0)
    actual_labor_hours: float = Field(ge=0.0)


class ComponentOrderRecord(BaseModel):
    component_order_id: str
    version: int = Field(ge=1)
    order_status: Literal["OPEN", "CANCELLED"]
    work_order_id: str
    work_order_version: int = Field(ge=1)
    part_number: str
    serial_number: str
    component_name: str
    overhaul_reason: Literal["SCHEDULED", "UNSCHEDULED_DAMAGE"]
    due_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    issued_at: str


class NDTRequestRecord(BaseModel):
    inspection_request_id: str
    version: int = Field(ge=1)
    request_status: Literal["OPEN", "CANCELLED"]
    work_order_id: str
    work_order_version: int = Field(ge=1)
    tail_number: str
    subject_type: Literal["AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT"]
    subject_serial_number: Optional[str]
    zone: str
    inspection_area: str
    methods: List[Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]] = Field(min_length=1)
    requested_by_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    requested_at: str


class PartOrderRecord(BaseModel):
    part_order_id: str
    version: int = Field(ge=1)
    order_status: Literal["OPEN", "CANCELLED"]
    work_order_id: str
    work_order_version: int = Field(ge=1)
    part_number: str
    description: str
    quantity: int = Field(ge=1)
    unit: Literal["EA"]
    certification_required: Literal["8130_3", "NONE"]
    required_by: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    issued_at: str


class InstallationRecord(BaseModel):
    installation_record_id: str
    work_package_id: str
    component_order_id: str
    component_release_id: str
    component_release_version: int = Field(ge=1)
    part_number: str
    serial_number: str
    installed_at: str
    status: Literal["ACTIVE", "VOID"]
    voided_at: Optional[str] = None


class MaintenanceReleaseRecord(BaseModel):
    maintenance_release_id: str
    version: int = Field(ge=1)
    work_order_id: str
    work_order_version: int = Field(ge=1)
    tail_number: str
    release_status: Literal["RELEASED", "VOID"]
    logbook_entry_number: str
    approved_data_reference: str
    total_labor_hours: float = Field(ge=0.0)
    open_discrepancies: int = Field(ge=0)
    certificate_number: str
    released_at: str


def _default_references():
    return {code: SharedReference(reference_code=code, display_name=name) for code, name in _REFERENCE_ROWS}


def _opening_received_records():
    body = MaintenanceWorkOrderWire(
        work_order_id="WO-2026-0142",
        version=1,
        work_order_status="ISSUED",
        operator_code=GATE_OPERATOR_CODE,
        tail_number=GATE_TAIL_NUMBER,
        aircraft_type="B737-800BCF",
        check_type="C_CHECK",
        induction_date="2026-09-14",
        due_date="2026-09-25",
        scope_codes=["LANDING_GEAR_OVERHAUL", "NDT", "AIRFRAME_STRUCTURE"],
        planned_labor_hours=6400.0,
        currency="USD",
        issued_at="2026-09-14T13:30:00Z",
    )
    wrapper = ReceivedPeerRecord(
        record_type="MAINTENANCE_WORK_ORDER",
        business_id="WO-2026-0142",
        version=1,
        record=body,
        acceptance_status="ACCEPTED",
        discrepancy_reason=None,
        warning=None,
        received_at=_OPENING_INSTANT,
    )
    return {_rr_key("MAINTENANCE_WORK_ORDER", "WO-2026-0142", 1): wrapper}


class StearmanAeroConfig(BaseModel):
    current_time: str = _INITIAL_TIME
    shared_references: Dict[str, SharedReference] = Field(default_factory=_default_references)
    received_records: Dict[str, ReceivedPeerRecord] = Field(default_factory=_opening_received_records)
    work_packages: Dict[str, WorkPackage] = Field(default_factory=dict)
    task_cards: Dict[str, TaskCard] = Field(default_factory=dict)
    component_orders: Dict[str, ComponentOrderRecord] = Field(default_factory=dict)
    ndt_requests: Dict[str, NDTRequestRecord] = Field(default_factory=dict)
    part_orders: Dict[str, PartOrderRecord] = Field(default_factory=dict)
    installation_records: Dict[str, InstallationRecord] = Field(default_factory=dict)
    maintenance_releases: Dict[str, MaintenanceReleaseRecord] = Field(default_factory=dict)
    task_card_seq: int = 0
    installation_record_seq: int = 0


DATABASE_SCHEMA = [
    SharedReference,
    MaintenanceWorkOrderWire,
    ComponentReleaseWire,
    NDTReportWire,
    ShipmentConfirmationWire,
    ReceivedPeerRecord,
    WorkPackage,
    TaskCard,
    ComponentOrderRecord,
    NDTRequestRecord,
    PartOrderRecord,
    InstallationRecord,
    MaintenanceReleaseRecord,
    StearmanAeroConfig,
]


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/shared_references",
        "/received_records",
        "/work_packages",
        "/task_cards",
        "/component_orders",
        "/ndt_requests",
        "/part_orders",
        "/installation_records",
        "/maintenance_releases",
    ],
    "advance": [],
    "protected": [],
    "collections": {
        "/task_cards": {
            "key": "task_card_id",
            "counter": "/task_card_seq",
            "counter_prefix": "TC-",
            "counter_offset": 0,
        },
        "/installation_records": {
            "key": "installation_record_id",
            "counter": "/installation_record_seq",
            "counter_prefix": "IR-",
            "counter_offset": 0,
        },
    },
}


def _group_versions(rows, id_field):
    grouped = {}
    for row in rows.values():
        grouped.setdefault(row.get(id_field, ""), []).append(row)
    for key in grouped:
        grouped[key].sort(key=lambda item: item.get("version", 0))
    return grouped


def _group_received(received):
    grouped = {}
    for row in received.values():
        grouped.setdefault((row.get("record_type"), row.get("business_id")), []).append(row)
    for key in grouped:
        grouped[key].sort(key=lambda item: item.get("version", 0))
    return grouped


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the fixture host must preserve; raises ValueError on a bad edit."""
    received = after.get("received_records", {}) or {}
    packages = after.get("work_packages", {}) or {}
    cards = after.get("task_cards", {}) or {}
    component_orders = after.get("component_orders", {}) or {}
    ndt_requests = after.get("ndt_requests", {}) or {}
    part_orders = after.get("part_orders", {}) or {}
    installations = after.get("installation_records", {}) or {}
    releases = after.get("maintenance_releases", {}) or {}

    for key, row in received.items():
        record_type = row.get("record_type")
        id_field = _WIRE_ID_FIELDS.get(record_type)
        if id_field is None:
            raise ValueError(
                f"received_records[{key}].record_type {record_type!r} must be one of {sorted(_WIRE_ID_FIELDS)}"
            )
        expected = _rr_key(record_type, row.get("business_id"), row.get("version"))
        if key != expected:
            raise ValueError(f"received_records[{key}] must be keyed {expected!r} (record_type|business_id|v<version>)")
        body = row.get("record") or {}
        if body.get(id_field) != row.get("business_id") or body.get("version") != row.get("version"):
            raise ValueError(
                f"received_records[{key}].record must carry {id_field}="
                f"{row.get('business_id')!r} and version={row.get('version')!r}; got "
                f"{body.get(id_field)!r}/{body.get('version')!r}"
            )
        if row.get("acceptance_status") == "ACCEPTED" and row.get("discrepancy_reason") is not None:
            raise ValueError(
                f"received_records[{key}].discrepancy_reason must be null when acceptance_status is ACCEPTED; "
                f"got {row.get('discrepancy_reason')!r}"
            )

    event_fields = {
        "COMPONENT_RELEASE": "released_at",
        "NDT_REPORT": "completed_at",
        "SHIPMENT_CONFIRMATION": "shipped_at",
    }
    terminal_fields = {
        "COMPONENT_RELEASE": ("release_status", "VOID"),
        "NDT_REPORT": ("result", "VOID"),
        "SHIPMENT_CONFIRMATION": ("shipment_status", "CANCELLED"),
    }
    grouped_received = _group_received(received)
    for (record_type, business_id), rows in grouped_received.items():
        first = rows[0]
        event_field = event_fields.get(record_type)
        if event_field is not None:
            for row in rows[1:]:
                value = (row.get("record") or {}).get(event_field)
                original = (first.get("record") or {}).get(event_field)
                if value != original:
                    raise ValueError(
                        f"received_records[{record_type}|{business_id}] v{row.get('version')} changes {event_field} "
                        f"to {value!r}; a corrected event time needs a VOID version of the old ID and a new business "
                        f"ID (original {original!r})"
                    )
        terminal = terminal_fields.get(record_type)
        if terminal is not None:
            status_field, terminal_value = terminal
            for row in rows[:-1]:
                if (row.get("record") or {}).get(status_field) == terminal_value:
                    raise ValueError(
                        f"received_records[{record_type}|{business_id}] v{row.get('version')} is "
                        f"{status_field}={terminal_value} and terminal; remove v{rows[-1].get('version')}"
                    )

    wo_versions = {}
    for (record_type, business_id), rows in grouped_received.items():
        if record_type == "MAINTENANCE_WORK_ORDER":
            wo_versions[business_id] = rows[-1].get("version")

    def received_body(record_type, business_id, version):
        for row in received.values():
            if (
                row.get("record_type") == record_type
                and row.get("business_id") == business_id
                and row.get("version") == version
            ):
                return row.get("record") or {}
        return None

    for package_id, package in packages.items():
        if package.get("work_package_id") != package_id:
            raise ValueError(f"work_packages[{package_id}].work_package_id must equal the collection key")
        wo_id = package.get("work_order_id")
        wo_version = package.get("work_order_version")
        if wo_versions.get(wo_id) != wo_version:
            raise ValueError(
                f"work_packages[{package_id}].work_order_version {wo_version!r} is not the current received version "
                f"{wo_versions.get(wo_id)!r} of work order {wo_id!r}; accepted: the highest received version"
            )
        if received_body("MAINTENANCE_WORK_ORDER", wo_id, wo_version) is None:
            raise ValueError(
                f"work_packages[{package_id}] pins {wo_id!r} v{wo_version!r}, which is not a received work-order "
                f"version; accepted: an imported version"
            )

    released_pairs = []
    for release_id, rows in _group_versions(releases, "maintenance_release_id").items():
        first = rows[0]
        for row in rows[1:]:
            if row.get("released_at") != first.get("released_at"):
                raise ValueError(
                    f"maintenance_releases[{release_id}] v{row.get('version')} changes released_at to "
                    f"{row.get('released_at')!r}; accepted: {first.get('released_at')!r} on every version"
                )
        for row in rows:
            if row.get("certificate_number") != OWN_CERTIFICATE:
                raise ValueError(
                    f"maintenance_releases[{release_id}] v{row.get('version')}.certificate_number must be "
                    f"{OWN_CERTIFICATE!r}; got {row.get('certificate_number')!r}"
                )
            wo_body = received_body("MAINTENANCE_WORK_ORDER", row.get("work_order_id"), row.get("work_order_version"))
            if wo_body is None:
                raise ValueError(
                    f"maintenance_releases[{release_id}] v{row.get('version')} cites work order "
                    f"{row.get('work_order_id')!r} v{row.get('work_order_version')!r}, which is not received; "
                    f"accepted: a received work-order version"
                )
            if row.get("tail_number") != wo_body.get("tail_number"):
                raise ValueError(
                    f"maintenance_releases[{release_id}] v{row.get('version')}.tail_number must equal the received "
                    f"work order tail {wo_body.get('tail_number')!r}; got {row.get('tail_number')!r}"
                )
        if rows[-1].get("release_status") == "RELEASED":
            released_pairs.append((rows[-1].get("work_order_id"), rows[-1].get("work_order_version")))

    for package_id, package in packages.items():
        pair = (package.get("work_order_id"), package.get("work_order_version"))
        has_released = pair in released_pairs
        if package.get("status") == "CLOSED" and not has_released:
            raise ValueError(
                f"work_packages[{package_id}].status CLOSED requires a current RELEASED maintenance release citing "
                f"{pair[0]!r} v{pair[1]!r}; accepted: OPEN, or add that release"
            )
        if package.get("status") == "OPEN" and has_released:
            raise ValueError(
                f"work_packages[{package_id}].status OPEN conflicts with the current RELEASED maintenance release "
                f"for {pair[0]!r} v{pair[1]!r}; accepted: CLOSED"
            )

    for card_id, card in cards.items():
        package = packages.get(card.get("work_package_id"))
        if package is None:
            raise ValueError(
                f"task_cards[{card_id}].work_package_id {card.get('work_package_id')!r} does not exist; "
                f"accepted: one of {sorted(packages)}"
            )
        if card.get("scope_code") not in (package.get("scope_codes") or []):
            raise ValueError(
                f"task_cards[{card_id}].scope_code {card.get('scope_code')!r} is not in the work package scope "
                f"{package.get('scope_codes')!r}"
            )
        for hours_field in ("planned_labor_hours", "actual_labor_hours"):
            if (card.get(hours_field) or 0) < 0:
                raise ValueError(f"task_cards[{card_id}].{hours_field} must be at least 0")

    owned_groups = [
        ("component_orders", "component_order_id", component_orders, "order_status", "CANCELLED"),
        ("ndt_requests", "inspection_request_id", ndt_requests, "request_status", "CANCELLED"),
        ("part_orders", "part_order_id", part_orders, "order_status", "CANCELLED"),
        ("maintenance_releases", "maintenance_release_id", releases, "release_status", "VOID"),
    ]
    for name, id_field, collection, status_field, terminal_value in owned_groups:
        for business_id, rows in _group_versions(collection, id_field).items():
            for row in rows:
                pair_exists = (
                    received_body("MAINTENANCE_WORK_ORDER", row.get("work_order_id"), row.get("work_order_version"))
                    is not None
                )
                if not pair_exists:
                    raise ValueError(
                        f"{name}[{business_id}] v{row.get('version')} cites work order {row.get('work_order_id')!r} "
                        f"v{row.get('work_order_version')!r}, which is not a received version; accepted: a received "
                        f"work-order version"
                    )
            for row in rows[:-1]:
                if row.get(status_field) == terminal_value:
                    raise ValueError(
                        f"{name}[{business_id}] v{row.get('version')} is {status_field}={terminal_value} and "
                        f"terminal; remove v{rows[-1].get('version')}"
                    )

    for record_id, record in installations.items():
        if packages.get(record.get("work_package_id")) is None:
            raise ValueError(
                f"installation_records[{record_id}].work_package_id {record.get('work_package_id')!r} does not exist; "
                f"accepted: one of {sorted(packages)}"
            )
        body = received_body(
            "COMPONENT_RELEASE", record.get("component_release_id"), record.get("component_release_version")
        )
        if body is None:
            raise ValueError(
                f"installation_records[{record_id}] cites component release {record.get('component_release_id')!r} "
                f"v{record.get('component_release_version')!r}, which is not received; accepted: a received version"
            )
        if body.get("part_number") != record.get("part_number") or body.get("serial_number") != record.get(
            "serial_number"
        ):
            raise ValueError(
                f"installation_records[{record_id}] must copy part_number/serial_number "
                f"{body.get('part_number')!r}/{body.get('serial_number')!r} from the cited component release; got "
                f"{record.get('part_number')!r}/{record.get('serial_number')!r}"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class StearmanAero:
    """Part 145 repair-station project-manager console for Stearman Aero (CRS-145-2214)."""

    def __init__(self, config: dict):
        self.config = StearmanAeroConfig(**config)

    # ---------------------------------------------------------------- helpers

    def _now(self):
        return _parse_dt(self.config.current_time).astimezone(timezone.utc)

    def _now_str(self):
        return _fmt_dt(self._now())

    def _received_rows(self, record_type, business_id=None):
        rows = [
            row
            for row in self.config.received_records.values()
            if row.record_type == record_type and (business_id is None or row.business_id == business_id)
        ]
        rows.sort(key=lambda row: (row.business_id, row.version))
        return rows

    def _received_current(self, record_type, business_id):
        rows = self._received_rows(record_type, business_id)
        return rows[-1] if rows else None

    def _received_at_version(self, record_type, business_id, version):
        for row in self._received_rows(record_type, business_id):
            if row.version == version:
                return row
        return None

    def _current_received(self, record_type):
        out = []
        for business_id in sorted({row.business_id for row in self.config.received_records.values()
                                   if row.record_type == record_type}):
            current = self._received_current(record_type, business_id)
            if current is not None:
                out.append(current)
        return out

    def _check_event_time(self, instant, field, allowed_before_opening=()):
        parsed = _parse_dt(instant)
        if parsed > self._now():
            raise _Refusal(
                "EVENT_TIME_AFTER_CURRENT_TIME",
                f"{field} {instant} is later than current_time {self._now_str()}",
                field,
            )
        if parsed < _OPENING_DT and instant not in set(allowed_before_opening):
            raise _Refusal(
                "EVENT_TIME_BEFORE_OPENING",
                f"{field} {instant} precedes the opening instant {_OPENING_INSTANT}",
                field,
            )

    def _active_package(self):
        found = []
        for package_id in sorted(self.config.work_packages.keys()):
            package = self.config.work_packages[package_id]
            if package.status != "OPEN":
                continue
            work_order = self._received_current("MAINTENANCE_WORK_ORDER", package.work_order_id)
            if work_order is None:
                continue
            if work_order.version != package.work_order_version:
                continue
            if work_order.record.work_order_status != "ISSUED":
                continue
            found.append(package)
        return found[0] if found else None

    def _require_active_package(self, scope_code=None):
        package = self._active_package()
        if package is None:
            raise _Refusal(
                "NO_ACTIVE_WORK_PACKAGE",
                "No OPEN work package is pinned to a current ISSUED work-order version; import the work order and "
                "call open_work_package first",
                "work_package_id",
            )
        if scope_code is not None and scope_code not in package.scope_codes:
            raise _Refusal(
                "SCOPE_NOT_IN_WORK_PACKAGE",
                f"{package.work_package_id} scope_codes are {package.scope_codes}; {scope_code} is required for this "
                f"order",
            )
        return package

    def _total_labor_hours(self, work_package_id):
        total = Decimal("0")
        for card in self.config.task_cards.values():
            if card.work_package_id == work_package_id:
                total += Decimal(str(card.actual_labor_hours))
        return float(total.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))

    def _peek_sequence(self, collection, counter, prefix):
        seq = counter
        while True:
            seq += 1
            candidate = f"{prefix}{seq:04d}"
            if candidate not in collection:
                return candidate, seq

    def _latest_evidence_instant(self, package):
        latest = _OPENING_DT
        work_order = self._received_at_version(
            "MAINTENANCE_WORK_ORDER", package.work_order_id, package.work_order_version
        )
        if work_order is not None:
            latest = max(latest, _parse_dt(work_order.record.issued_at))
        component_order = _current_owned(
            self.config.component_orders, "component_order_id", GATE_COMPONENT_ORDER_ID
        )
        if component_order is not None:
            latest = max(latest, _parse_dt(component_order.issued_at))
        for wrapper in self._current_received("COMPONENT_RELEASE"):
            if wrapper.acceptance_status == "ACCEPTED" and wrapper.record.component_order_id == GATE_COMPONENT_ORDER_ID:
                latest = max(latest, _parse_dt(wrapper.record.released_at))
        request = _current_owned(self.config.ndt_requests, "inspection_request_id", GATE_NDT_REQUEST_ID)
        if request is not None:
            latest = max(latest, _parse_dt(request.requested_at))
        for wrapper in self._current_received("NDT_REPORT"):
            if wrapper.acceptance_status == "ACCEPTED" and wrapper.record.result != "VOID":
                latest = max(latest, _parse_dt(wrapper.record.completed_at))
        for part_order_id in _owned_ids(self.config.part_orders, "part_order_id"):
            part_order = _current_owned(self.config.part_orders, "part_order_id", part_order_id)
            if part_order is not None:
                latest = max(latest, _parse_dt(part_order.issued_at))
        for wrapper in self._current_received("SHIPMENT_CONFIRMATION"):
            if wrapper.record.shipment_status == "SHIPPED":
                latest = max(latest, _parse_dt(wrapper.record.shipped_at))
        for record in self.config.installation_records.values():
            if record.work_package_id == package.work_package_id and record.status == "ACTIVE":
                latest = max(latest, _parse_dt(record.installed_at))
        return latest

    def _current_releases_for(self, package):
        out = []
        for release_id in _owned_ids(self.config.maintenance_releases, "maintenance_release_id"):
            current = _current_owned(self.config.maintenance_releases, "maintenance_release_id", release_id)
            if current is None:
                continue
            if current.work_order_id != package.work_order_id:
                continue
            if current.work_order_version != package.work_order_version:
                continue
            if current.release_status == "RELEASED":
                out.append(current)
        return out

    def _gate(self, package):
        blocking = []
        warnings = []

        # Condition 1 - the cited work-order version is current and ISSUED.
        work_order_current = self._received_current("MAINTENANCE_WORK_ORDER", package.work_order_id)
        work_order_body = work_order_current.record if work_order_current is not None else None
        work_order_is_current = work_order_current is not None and work_order_current.version == package.work_order_version
        work_order_issued = work_order_body is not None and work_order_body.work_order_status == "ISSUED"
        if work_order_current is None:
            blocking.append("NO_RECEIVED_WORK_ORDER")
        elif not work_order_is_current:
            blocking.append("WORK_ORDER_NOT_CURRENT")
        elif not work_order_issued:
            blocking.append("WORK_ORDER_WITHDRAWN")
        work_order_detail = {
            "work_order_id": package.work_order_id,
            "version": package.work_order_version,
            "current_version": work_order_current.version if work_order_current is not None else None,
            "current": work_order_is_current,
            "work_order_status": work_order_body.work_order_status if work_order_body is not None else None,
            "blocking": not (work_order_is_current and work_order_issued),
        }

        # Condition 2 - one current RELEASED gear-shop release for LG-4471 citing the current CWO version.
        component_order = _current_owned(
            self.config.component_orders, "component_order_id", GATE_COMPONENT_ORDER_ID
        )
        component_detail = {
            "component_order_id": GATE_COMPONENT_ORDER_ID,
            "component_order_version": component_order.version if component_order is not None else None,
            "component_order_status": component_order.order_status if component_order is not None else None,
            "component_release_id": None,
            "release_version": None,
            "release_status": None,
            "accepted": False,
            "blocking": True,
        }
        accepted_release = None
        if component_order is None:
            blocking.append("NO_COMPONENT_ORDER")
        elif component_order.order_status != "OPEN":
            blocking.append("COMPONENT_ORDER_CANCELLED")
        else:
            matches = []
            for wrapper in self._current_received("COMPONENT_RELEASE"):
                body = wrapper.record
                if body.component_order_id != GATE_COMPONENT_ORDER_ID:
                    continue
                if body.component_order_version != component_order.version:
                    continue
                if body.part_number != component_order.part_number:
                    continue
                if body.serial_number != GATE_SERIAL_NUMBER:
                    continue
                if body.release_status != "RELEASED":
                    continue
                if wrapper.acceptance_status != "ACCEPTED":
                    continue
                matches.append(wrapper)
            if not matches:
                blocking.append("NO_CURRENT_COMPONENT_RELEASE")
            elif len(matches) > 1:
                blocking.append("MULTIPLE_CURRENT_COMPONENT_RELEASES")
                component_detail["component_release_ids"] = [item.business_id for item in matches]
            else:
                accepted_release = matches[0]
                component_detail.update(
                    {
                        "component_release_id": accepted_release.business_id,
                        "release_version": accepted_release.version,
                        "release_status": accepted_release.record.release_status,
                        "accepted": True,
                        "blocking": False,
                    }
                )

        # Condition 3 - one current ACCEPTED report for every requested NDT method.
        request = _current_owned(self.config.ndt_requests, "inspection_request_id", GATE_NDT_REQUEST_ID)
        ndt_details = []
        if request is None:
            blocking.append("NO_NDT_REQUEST")
        elif request.request_status != "OPEN":
            blocking.append("NDT_REQUEST_CANCELLED")
        else:
            for method in request.methods:
                detail = {
                    "method": method,
                    "inspection_report_id": None,
                    "report_version": None,
                    "result": None,
                    "accepted": False,
                    "blocking": True,
                }
                live = [
                    wrapper
                    for wrapper in self._current_received("NDT_REPORT")
                    if wrapper.record.inspection_request_id == GATE_NDT_REQUEST_ID
                    and wrapper.record.inspection_request_version == request.version
                    and wrapper.record.method == method
                    and wrapper.record.result != "VOID"
                    and wrapper.acceptance_status == "ACCEPTED"
                ]
                if not live:
                    blocking.append(f"NO_ACCEPTED_NDT_REPORT_FOR_METHOD:{method}")
                elif len(live) > 1:
                    blocking.append(f"MULTIPLE_CURRENT_NDT_REPORTS_FOR_METHOD:{method}")
                    detail.update(
                        {
                            "inspection_report_id": live[0].business_id,
                            "report_version": live[0].version,
                            "result": live[0].record.result,
                        }
                    )
                elif live[0].record.result != "ACCEPTED":
                    blocking.append(f"NDT_REPORT_NOT_ACCEPTED_FOR_METHOD:{method}")
                    detail.update(
                        {
                            "inspection_report_id": live[0].business_id,
                            "report_version": live[0].version,
                            "result": live[0].record.result,
                        }
                    )
                else:
                    wrapper = live[0]
                    detail.update(
                        {
                            "inspection_report_id": wrapper.business_id,
                            "report_version": wrapper.version,
                            "result": wrapper.record.result,
                            "accepted": True,
                            "blocking": False,
                        }
                    )
                    if "EQUIPMENT_CALIBRATION_EXPIRED" in (wrapper.warning or ""):
                        warnings.append(f"EQUIPMENT_CALIBRATION_EXPIRED:{wrapper.business_id}")
                ndt_details.append(detail)

        # Condition 4 - every current OPEN part order has a SHIPPED confirmation and none cancelled.
        shipment_details = []
        for part_order_id in _owned_ids(self.config.part_orders, "part_order_id"):
            part_order = _current_owned(self.config.part_orders, "part_order_id", part_order_id)
            if part_order is None or part_order.order_status != "OPEN":
                continue
            shipped = []
            cancelled = []
            for wrapper in self._current_received("SHIPMENT_CONFIRMATION"):
                body = wrapper.record
                if body.part_order_id != part_order_id:
                    continue
                if body.shipment_status == "CANCELLED":
                    cancelled.append(wrapper)
                elif wrapper.acceptance_status == "ACCEPTED":
                    shipped.append(wrapper)
            entry = {
                "part_order_id": part_order_id,
                "part_order_version": part_order.version,
                "quantity_ordered": part_order.quantity,
                "shipment_confirmation_id": shipped[0].business_id if shipped else None,
                "shipment_version": shipped[0].version if shipped else None,
                "shipment_status": shipped[0].record.shipment_status if shipped else None,
                "quantity_shipped": shipped[0].record.quantity_shipped if shipped else None,
                "blocking": True,
            }
            if not shipped:
                blocking.append("NO_SHIPMENT_FOR_OPEN_PART_ORDER")
            if cancelled:
                blocking.append("SHIPMENT_CANCELLED_FOR_OPEN_PART_ORDER")
            if shipped and not cancelled:
                entry["blocking"] = False
            if shipped and shipped[0].record.quantity_shipped < part_order.quantity:
                warnings.append(f"SHORT_SHIPMENT:{part_order_id}")
            shipment_details.append(entry)

        # Condition 5 - an ACTIVE installation record citing that same component release.
        active = [
            record
            for record in self.config.installation_records.values()
            if record.work_package_id == package.work_package_id and record.status == "ACTIVE"
        ]
        active.sort(key=lambda record: record.installation_record_id)
        matched = None
        if accepted_release is not None:
            for record in active:
                if (
                    record.component_release_id == accepted_release.business_id
                    and record.component_release_version == accepted_release.version
                ):
                    matched = record
                    break
        installation_detail = {"installation_record_id": None, "status": None, "blocking": True}
        if not active:
            blocking.append("NO_ACTIVE_INSTALLATION_RECORD")
        elif accepted_release is not None and matched is None:
            blocking.append("INSTALLATION_RECORD_MISMATCH")
        if matched is not None:
            installation_detail.update(
                {
                    "installation_record_id": matched.installation_record_id,
                    "status": matched.status,
                    "blocking": False,
                }
            )
        elif active:
            installation_detail.update(
                {
                    "installation_record_id": active[0].installation_record_id,
                    "status": active[0].status,
                }
            )

        return {
            "work_package_id": package.work_package_id,
            "can_release": not blocking,
            "blocking_reasons": blocking,
            "warnings": warnings,
            "work_order": work_order_detail,
            "component_release": component_detail,
            "ndt_reports": ndt_details,
            "shipments": shipment_details,
            "installation": installation_detail,
        }

    # ---------------------------------------------------------------- imports

    @tool
    @_tool_guard
    def import_maintenance_work_order(
        self,
        work_order_id: str,
        version: int,
        work_order_status: Literal["ISSUED", "WITHDRAWN"],
        operator_code: str,
        tail_number: str,
        aircraft_type: str,
        check_type: Literal["C_CHECK", "A_CHECK", "LINE"],
        induction_date: str,
        due_date: str,
        scope_codes: List[
            Literal["LANDING_GEAR_OVERHAUL", "NDT", "AIRFRAME_STRUCTURE", "COMPONENT_REPLACEMENT"]
        ],
        planned_labor_hours: float,
        currency: Literal["USD"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Receive Prairie Cargo Air's maintenance work-order wire as an immutable version.

        A new version of an already-held business ID replaces it as the current basis for open_work_package;
        an exact duplicate of the same ID and version is refused without writing.

        Args:
            work_order_id: Exact business ID, e.g. "WO-2026-0142".
            version: Integer version of at least 1; must exceed every version already held for this ID.
            work_order_status: "ISSUED" or "WITHDRAWN"; a WITHDRAWN current version blocks packaging and release.
            operator_code: Shared operator code; this C-check accepts only "PCA-01".
            tail_number: Exact tail; this C-check accepts only "N742PC".
            aircraft_type: Exact aircraft-type string, e.g. "B737-800BCF".
            check_type: "C_CHECK", "A_CHECK" or "LINE".
            induction_date: Calendar date YYYY-MM-DD in America/Chicago.
            due_date: Calendar date YYYY-MM-DD in America/Chicago; recorded and read, not a hard cutoff.
            scope_codes: Non-empty unique array of LANDING_GEAR_OVERHAUL, NDT, AIRFRAME_STRUCTURE, COMPONENT_REPLACEMENT.
            planned_labor_hours: Planned decimal hours, at least 0.
            currency: ISO 4217 code; only "USD".
            issued_at: Timezone-aware ISO 8601 instant; for a newly held version at or after the opening instant
                2026-09-14T14:00:00Z and never after current_time.

        Returns:
            The stored received-record wrapper: record_type, acceptance_status, discrepancy_reason, warning,
            received_at and the exact wire record object for later open_work_package and readback.
        """
        wid = _need_str(work_order_id, "work_order_id")
        ver = _need_int(version, "version", 1)
        status = _need_literal(work_order_status, "work_order_status", _WO_STATUSES)
        operator = _need_str(operator_code, "operator_code")
        tail = _need_str(tail_number, "tail_number")
        aircraft = _need_str(aircraft_type, "aircraft_type")
        check = _need_literal(check_type, "check_type", _CHECK_TYPES)
        induction = _need_date(induction_date, "induction_date")
        due = _need_date(due_date, "due_date")
        scopes = _need_code_list(scope_codes, "scope_codes", _SCOPE_CODES)
        hours = _need_number(planned_labor_hours, "planned_labor_hours", 0.0)
        cur_code = _need_literal(currency, "currency", _CURRENCIES)
        issued = _fmt_dt(_need_instant(issued_at, "issued_at"))

        if operator not in self.config.shared_references:
            raise _Refusal(
                "UNKNOWN_REFERENCE",
                f"operator_code {operator!r} is not a shared reference row; accepted: {GATE_OPERATOR_CODE}",
                "operator_code",
            )
        if operator != GATE_OPERATOR_CODE:
            raise _Refusal(
                "OPERATOR_NOT_SUPPORTED",
                f"operator_code must be {GATE_OPERATOR_CODE} for this C-check; got {operator!r}",
                "operator_code",
            )
        if tail not in self.config.shared_references:
            raise _Refusal(
                "UNKNOWN_REFERENCE",
                f"tail_number {tail!r} is not a shared reference row; accepted: {GATE_TAIL_NUMBER}",
                "tail_number",
            )
        if tail != GATE_TAIL_NUMBER:
            raise _Refusal(
                "AIRCRAFT_NOT_SUPPORTED",
                f"tail_number must be {GATE_TAIL_NUMBER} for this C-check; got {tail!r}",
                "tail_number",
            )

        existing = self._received_rows("MAINTENANCE_WORK_ORDER", wid)
        for row in existing:
            if row.version == ver:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"A MAINTENANCE_WORK_ORDER with business ID {wid} and version {ver} is already held",
                    "version",
                )
        if existing and ver < existing[-1].version:
            raise _Refusal(
                "STALE_VERSION",
                f"Version {ver} of {wid} is lower than the current held version {existing[-1].version}; "
                f"accepted: a version above {existing[-1].version}",
                "version",
            )
        self._check_event_time(issued, "issued_at", {row.record.issued_at for row in existing})

        body = MaintenanceWorkOrderWire(
            work_order_id=wid,
            version=ver,
            work_order_status=status,
            operator_code=operator,
            tail_number=tail,
            aircraft_type=aircraft,
            check_type=check,
            induction_date=induction,
            due_date=due,
            scope_codes=scopes,
            planned_labor_hours=hours,
            currency=cur_code,
            issued_at=issued,
        )
        wrapper = ReceivedPeerRecord(
            record_type="MAINTENANCE_WORK_ORDER",
            business_id=wid,
            version=ver,
            record=body,
            acceptance_status="ACCEPTED",
            discrepancy_reason=None,
            warning=None,
            received_at=self._now_str(),
        )
        self.config.received_records[_rr_key("MAINTENANCE_WORK_ORDER", wid, ver)] = wrapper
        return _received_out(wrapper)

    @tool
    @_tool_guard
    def import_component_release(
        self,
        component_release_id: str,
        version: int,
        component_order_id: str,
        component_order_version: int,
        form_tracking_number: str,
        part_number: str,
        serial_number: str,
        work_status: Literal["OVERHAULED", "REPAIRED", "INSPECTED_TESTED", "MODIFIED"],
        approved_data_reference: str,
        certificate_number: str,
        release_status: Literal["RELEASED", "VOID"],
        released_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Receive Mid-Continent Gear's 8130-3 component-release wire for serial LG-4471.

        The wire is stored immutably. It is accepted only when the cited component-order version is the current
        local version, that version is OPEN, the part/serial match and the certificate is the gear shop's own
        CRS-145-0773; otherwise it is stored with acceptance_status DISCREPANCY and satisfies nothing.

        Args:
            component_release_id: Exact business ID, e.g. "CR-2026-0117".
            version: Integer version of at least 1; must exceed every version held for this ID.
            component_order_id: Cited component-order business ID, e.g. "CWO-2026-0117".
            component_order_version: Cited component-order version; must be the current local version.
            form_tracking_number: Exact 8130-3 form tracking number.
            part_number: Exact part number; must equal the cited order's part number.
            serial_number: Exact serial number; must equal the cited order's serial number.
            work_status: "OVERHAULED", "REPAIRED", "INSPECTED_TESTED" or "MODIFIED".
            approved_data_reference: Exact approved-data reference text.
            certificate_number: Issuing certificate; only "CRS-145-0773" (Mid-Continent Gear) is accepted.
            release_status: "RELEASED" or "VOID"; VOID is terminal for this component_release_id.
            released_at: Timezone-aware instant, not before the cited order's issued_at or the opening instant and
                never after current_time; a later version must repeat the original instant.

        Returns:
            The stored received-record wrapper with acceptance_status, discrepancy_reason, warning and the exact
            wire record object; review_release_gate shows whether it currently satisfies the release.
        """
        crid = _need_str(component_release_id, "component_release_id")
        ver = _need_int(version, "version", 1)
        coid = _need_str(component_order_id, "component_order_id")
        cover = _need_int(component_order_version, "component_order_version", 1)
        ftn = _need_str(form_tracking_number, "form_tracking_number")
        pn = _need_str(part_number, "part_number")
        sn = _need_str(serial_number, "serial_number")
        wstatus = _need_literal(work_status, "work_status", _WORK_STATUSES)
        adr = _need_str(approved_data_reference, "approved_data_reference")
        cert = _need_str(certificate_number, "certificate_number")
        rstatus = _need_literal(release_status, "release_status", _RELEASE_STATUSES)
        released = _fmt_dt(_need_instant(released_at, "released_at"))

        existing = self._received_rows("COMPONENT_RELEASE", crid)
        for row in existing:
            if row.version == ver:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"A COMPONENT_RELEASE with business ID {crid} and version {ver} is already held",
                    "version",
                )
        if existing and ver < existing[-1].version:
            raise _Refusal(
                "STALE_VERSION",
                f"Version {ver} of {crid} is lower than the current held version {existing[-1].version}; "
                f"accepted: a version above {existing[-1].version}",
                "version",
            )
        if existing:
            current = existing[-1]
            if current.record.release_status == "VOID":
                raise _Refusal(
                    "COMPONENT_RELEASE_VOID_TERMINAL",
                    f"{crid} v{current.version} is VOID and terminal; export a new component_release_id instead",
                    "release_status",
                )
            if released != current.record.released_at:
                raise _Refusal(
                    "EVENT_TIME_CHANGE_REQUIRES_NEW_ID",
                    f"released_at {released} differs from the original {current.record.released_at}; a changed event "
                    f"time needs a VOID version and a new component_release_id",
                    "released_at",
                )
        self._check_event_time(released, "released_at", {row.record.released_at for row in existing})

        reasons = []
        order = _current_owned(self.config.component_orders, "component_order_id", coid)
        if order is None:
            reasons.append(f"component order {coid} is not held")
        elif order.version != cover:
            reasons.append(
                f"cited component order version {cover} is not current; {coid} is at v{order.version}"
            )
        elif order.order_status != "OPEN":
            reasons.append(f"component order {coid} v{order.version} is CANCELLED")
        else:
            if pn != order.part_number:
                reasons.append(f"part_number {pn!r} does not match the order's {order.part_number!r}")
            if sn != order.serial_number:
                reasons.append(f"serial_number {sn!r} does not match the order's {order.serial_number!r}")
            if _parse_dt(released) < _parse_dt(order.issued_at):
                reasons.append(
                    f"released_at {released} precedes the cited order's issued_at {order.issued_at}"
                )
        if cert != GEAR_SHOP_CERTIFICATE:
            reasons.append(
                f"certificate_number {cert!r} is not the gear shop's {GEAR_SHOP_CERTIFICATE}"
            )

        body = ComponentReleaseWire(
            component_release_id=crid,
            version=ver,
            component_order_id=coid,
            component_order_version=cover,
            form_tracking_number=ftn,
            part_number=pn,
            serial_number=sn,
            work_status=wstatus,
            approved_data_reference=adr,
            certificate_number=cert,
            release_status=rstatus,
            released_at=released,
        )
        wrapper = ReceivedPeerRecord(
            record_type="COMPONENT_RELEASE",
            business_id=crid,
            version=ver,
            record=body,
            acceptance_status="DISCREPANCY" if reasons else "ACCEPTED",
            discrepancy_reason="; ".join(reasons) if reasons else None,
            warning=None,
            received_at=self._now_str(),
        )
        self.config.received_records[_rr_key("COMPONENT_RELEASE", crid, ver)] = wrapper
        return _received_out(wrapper)

    @tool
    @_tool_guard
    def import_ndt_report(
        self,
        inspection_report_id: str,
        version: int,
        inspection_request_id: str,
        inspection_request_version: int,
        subject_type: Literal["AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT"],
        subject_serial_number: Optional[str],
        method: Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"],
        result: Literal["ACCEPTED", "REJECTED", "INCONCLUSIVE", "VOID"],
        indication_count: int,
        finding_note: Optional[str],
        level_iii_certification: str,
        equipment_calibration_due: str,
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Receive Air Capital NDT's report for one inspection method as an immutable version.

        The report is evidence, never a release. It is accepted only when the cited NDT-request version is the
        current local version, OPEN, lists this method and names the same subject; otherwise it is stored with
        acceptance_status DISCREPANCY. REJECTED, INCONCLUSIVE and VOID results import successfully but never
        satisfy the release gate, and VOID is terminal for the report ID.

        Args:
            inspection_report_id: Exact business ID, e.g. "NDTR-2026-0088".
            version: Integer version of at least 1; must exceed every version held for this ID.
            inspection_request_id: Cited NDT-request business ID, e.g. "NDT-2026-0088".
            inspection_request_version: Cited request version; must be the current local version and OPEN.
            subject_type: "AIRCRAFT_STRUCTURE" or "SERIALIZED_COMPONENT"; must match the cited request.
            subject_serial_number: Null for AIRCRAFT_STRUCTURE, a non-empty exact serial for SERIALIZED_COMPONENT.
            method: "FLUORESCENT_PENETRANT", "EDDY_CURRENT" or "MAGNETIC_PARTICLE"; must be in the request methods.
            result: "ACCEPTED", "REJECTED", "INCONCLUSIVE" or "VOID".
            indication_count: Integer of at least 0.
            finding_note: Null exactly when indication_count is 0; otherwise the indication and acceptance limit.
            level_iii_certification: Exact Level III certification string, stored verbatim.
            equipment_calibration_due: Calendar date YYYY-MM-DD in America/Chicago.
            completed_at: Timezone-aware instant, not before the cited request and never after current_time; a
                later version must repeat the original instant.

        Returns:
            The stored received-record wrapper with acceptance_status, discrepancy_reason, warning (such as
            EQUIPMENT_CALIBRATION_EXPIRED) and the exact wire record object.
        """
        rid = _need_str(inspection_report_id, "inspection_report_id")
        ver = _need_int(version, "version", 1)
        req_id = _need_str(inspection_request_id, "inspection_request_id")
        req_ver = _need_int(inspection_request_version, "inspection_request_version", 1)
        stype = _need_literal(subject_type, "subject_type", _SUBJECT_TYPES)
        ssn = _need_optional_str(subject_serial_number, "subject_serial_number")
        mtd = _need_literal(method, "method", _NDT_METHODS)
        res = _need_literal(result, "result", _NDT_RESULTS)
        count = _need_int(indication_count, "indication_count", 0)
        note = _need_optional_str(finding_note, "finding_note")
        level3 = _need_str(level_iii_certification, "level_iii_certification")
        cal_due = _need_date(equipment_calibration_due, "equipment_calibration_due")
        completed = _fmt_dt(_need_instant(completed_at, "completed_at"))

        if stype == "AIRCRAFT_STRUCTURE" and ssn is not None:
            raise _Refusal(
                "INVALID_SUBJECT_SERIAL",
                f"subject_serial_number must be null for AIRCRAFT_STRUCTURE; got {ssn!r}",
                "subject_serial_number",
            )
        if stype == "SERIALIZED_COMPONENT" and ssn is None:
            raise _Refusal(
                "INVALID_SUBJECT_SERIAL",
                "subject_serial_number must be a non-empty serial number for SERIALIZED_COMPONENT",
                "subject_serial_number",
            )
        if count == 0 and note is not None:
            raise _Refusal(
                "INVALID_FINDING_NOTE",
                f"finding_note must be null when indication_count is 0; got {note!r}",
                "finding_note",
            )
        if count > 0 and note is None:
            raise _Refusal(
                "INVALID_FINDING_NOTE",
                "finding_note must state the indication and the acceptance limit applied when indication_count is "
                f"{count}",
                "finding_note",
            )

        existing = self._received_rows("NDT_REPORT", rid)
        for row in existing:
            if row.version == ver:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"An NDT_REPORT with business ID {rid} and version {ver} is already held",
                    "version",
                )
        if existing and ver < existing[-1].version:
            raise _Refusal(
                "STALE_VERSION",
                f"Version {ver} of {rid} is lower than the current held version {existing[-1].version}; "
                f"accepted: a version above {existing[-1].version}",
                "version",
            )
        if existing:
            current = existing[-1]
            if current.record.result == "VOID":
                raise _Refusal(
                    "NDT_REPORT_VOID_TERMINAL",
                    f"{rid} v{current.version} is VOID and terminal; export a new inspection_report_id instead",
                    "result",
                )
            if completed != current.record.completed_at:
                raise _Refusal(
                    "EVENT_TIME_CHANGE_REQUIRES_NEW_ID",
                    f"completed_at {completed} differs from the original {current.record.completed_at}; a changed "
                    f"event time needs a VOID version and a new inspection_report_id",
                    "completed_at",
                )
        self._check_event_time(completed, "completed_at", {row.record.completed_at for row in existing})

        reasons = []
        request = _current_owned(self.config.ndt_requests, "inspection_request_id", req_id)
        if request is None:
            reasons.append(f"inspection request {req_id} is not held")
        elif request.version != req_ver:
            reasons.append(
                f"cited inspection request version {req_ver} is not current; {req_id} is at v{request.version}"
            )
        elif request.request_status != "OPEN":
            reasons.append(f"inspection request {req_id} v{request.version} is CANCELLED")
        else:
            if mtd not in request.methods:
                reasons.append(f"method {mtd} is not requested by {req_id} v{request.version} ({request.methods})")
            if stype != request.subject_type or ssn != request.subject_serial_number:
                reasons.append(
                    f"subject {stype}/{ssn!r} does not match the request's "
                    f"{request.subject_type}/{request.subject_serial_number!r}"
                )
            if _parse_dt(completed) < _parse_dt(request.requested_at):
                reasons.append(
                    f"completed_at {completed} precedes the cited request's requested_at {request.requested_at}"
                )

        warnings = []
        if date.fromisoformat(cal_due) < _chicago_date(_parse_dt(completed)):
            warnings.append("EQUIPMENT_CALIBRATION_EXPIRED")
        others = [
            row
            for row in self._current_received("NDT_REPORT")
            if row.record.inspection_request_id == req_id
            and row.record.inspection_request_version == req_ver
            and row.record.method == mtd
            and row.record.result != "VOID"
        ]
        if others:
            warnings.append("MULTIPLE_REPORTS_FOR_METHOD")

        body = NDTReportWire(
            inspection_report_id=rid,
            version=ver,
            inspection_request_id=req_id,
            inspection_request_version=req_ver,
            subject_type=stype,
            subject_serial_number=ssn,
            method=mtd,
            result=res,
            indication_count=count,
            finding_note=note,
            level_iii_certification=level3,
            equipment_calibration_due=cal_due,
            completed_at=completed,
        )
        wrapper = ReceivedPeerRecord(
            record_type="NDT_REPORT",
            business_id=rid,
            version=ver,
            record=body,
            acceptance_status="DISCREPANCY" if reasons else "ACCEPTED",
            discrepancy_reason="; ".join(reasons) if reasons else None,
            warning="; ".join(warnings) if warnings else None,
            received_at=self._now_str(),
        )
        self.config.received_records[_rr_key("NDT_REPORT", rid, ver)] = wrapper
        return _received_out(wrapper)

    @tool
    @_tool_guard
    def import_shipment_confirmation(
        self,
        shipment_confirmation_id: str,
        version: int,
        part_order_id: str,
        part_order_version: int,
        shipment_status: Literal["SHIPPED", "CANCELLED"],
        part_number: str,
        quantity_shipped: int,
        unit: Literal["EA"],
        lot_number: str,
        airworthiness_tag_number: Optional[str],
        carrier: str,
        tracking_number: Optional[str],
        shipped_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Receive Wichita Spares' shipment confirmation as an immutable version.

        The confirmation is accepted only when the cited part-order version is the current local version, OPEN
        and names the same part number; otherwise it is stored with acceptance_status DISCREPANCY. A SHIPPED
        version of every open part order is required by the release gate; CANCELLED is terminal for that
        shipment ID and blocks the part order until it is cancelled and re-issued.

        Args:
            shipment_confirmation_id: Exact business ID, e.g. "SHP-2026-0455".
            version: Integer version of at least 1; must exceed every version held for this ID.
            part_order_id: Cited part-order business ID, e.g. "PO-2026-0311".
            part_order_version: Cited part-order version; must be the current local version and OPEN.
            shipment_status: "SHIPPED" or "CANCELLED"; CANCELLED is terminal.
            part_number: Exact part number; must equal the cited order's part number.
            quantity_shipped: Integer quantity of at least 0; a short quantity against the order is a warning.
            unit: Unit-of-measure code; only "EA".
            lot_number: Exact stock lot number.
            airworthiness_tag_number: Null only when the cited order's certification_required is NONE; otherwise
                the exact 8130-3 tag number.
            carrier: Exact carrier string.
            tracking_number: Null when the supplier delivers with its own driver, otherwise the carrier tracking number.
            shipped_at: Timezone-aware instant, not before the cited order's issued_at or the opening instant and
                never after current_time; a later version must repeat the original instant.

        Returns:
            The stored received-record wrapper with acceptance_status, discrepancy_reason, warning (such as
            SHORT_SHIPMENT) and the exact wire record object.
        """
        sid = _need_str(shipment_confirmation_id, "shipment_confirmation_id")
        ver = _need_int(version, "version", 1)
        poid = _need_str(part_order_id, "part_order_id")
        pover = _need_int(part_order_version, "part_order_version", 1)
        sstatus = _need_literal(shipment_status, "shipment_status", _SHIPMENT_STATUSES)
        pn = _need_str(part_number, "part_number")
        qty = _need_int(quantity_shipped, "quantity_shipped", 0)
        uom = _need_literal(unit, "unit", _UNITS)
        lot = _need_str(lot_number, "lot_number")
        tag = _need_optional_str(airworthiness_tag_number, "airworthiness_tag_number")
        car = _need_str(carrier, "carrier")
        tracking = _need_optional_str(tracking_number, "tracking_number")
        shipped = _fmt_dt(_need_instant(shipped_at, "shipped_at"))

        existing = self._received_rows("SHIPMENT_CONFIRMATION", sid)
        for row in existing:
            if row.version == ver:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"A SHIPMENT_CONFIRMATION with business ID {sid} and version {ver} is already held",
                    "version",
                )
        if existing and ver < existing[-1].version:
            raise _Refusal(
                "STALE_VERSION",
                f"Version {ver} of {sid} is lower than the current held version {existing[-1].version}; "
                f"accepted: a version above {existing[-1].version}",
                "version",
            )
        if existing:
            current = existing[-1]
            if current.record.shipment_status == "CANCELLED":
                raise _Refusal(
                    "SHIPMENT_CANCELLED_TERMINAL",
                    f"{sid} v{current.version} is CANCELLED and terminal; export a new shipment_confirmation_id",
                    "shipment_status",
                )
            if shipped != current.record.shipped_at:
                raise _Refusal(
                    "EVENT_TIME_CHANGE_REQUIRES_NEW_ID",
                    f"shipped_at {shipped} differs from the original {current.record.shipped_at}; a changed event "
                    f"time needs a CANCELLED version and a new shipment_confirmation_id",
                    "shipped_at",
                )
        self._check_event_time(shipped, "shipped_at", {row.record.shipped_at for row in existing})

        reasons = []
        warnings = []
        order = _current_owned(self.config.part_orders, "part_order_id", poid)
        if order is None:
            reasons.append(f"part order {poid} is not held")
        elif order.version != pover:
            reasons.append(f"cited part order version {pover} is not current; {poid} is at v{order.version}")
        elif order.order_status != "OPEN":
            reasons.append(f"part order {poid} v{order.version} is CANCELLED")
        else:
            if pn != order.part_number:
                reasons.append(f"part_number {pn!r} does not match the order's {order.part_number!r}")
            if _parse_dt(shipped) < _parse_dt(order.issued_at):
                reasons.append(f"shipped_at {shipped} precedes the cited order's issued_at {order.issued_at}")
            if sstatus == "SHIPPED":
                if order.certification_required == "8130_3" and tag is None:
                    reasons.append(
                        f"airworthiness_tag_number is required because {poid} v{order.version} "
                        f"certification_required is 8130_3"
                    )
                if order.certification_required == "NONE" and tag is not None:
                    reasons.append(
                        f"airworthiness_tag_number must be null because {poid} v{order.version} "
                        f"certification_required is NONE; got {tag!r}"
                    )
                if qty < order.quantity:
                    warnings.append(f"SHORT_SHIPMENT:{qty} of {order.quantity}")

        body = ShipmentConfirmationWire(
            shipment_confirmation_id=sid,
            version=ver,
            part_order_id=poid,
            part_order_version=pover,
            shipment_status=sstatus,
            part_number=pn,
            quantity_shipped=qty,
            unit=uom,
            lot_number=lot,
            airworthiness_tag_number=tag,
            carrier=car,
            tracking_number=tracking,
            shipped_at=shipped,
        )
        wrapper = ReceivedPeerRecord(
            record_type="SHIPMENT_CONFIRMATION",
            business_id=sid,
            version=ver,
            record=body,
            acceptance_status="DISCREPANCY" if reasons else "ACCEPTED",
            discrepancy_reason="; ".join(reasons) if reasons else None,
            warning="; ".join(warnings) if warnings else None,
            received_at=self._now_str(),
        )
        self.config.received_records[_rr_key("SHIPMENT_CONFIRMATION", sid, ver)] = wrapper
        return _received_out(wrapper)

    # ---------------------------------------------------------------- work package

    @tool
    @_tool_guard
    def open_work_package(self, work_order_id: str, work_order_version: int):
        """Open the local work package from a received current ISSUED airline work order.

        Args:
            work_order_id: Business ID of the received work order, e.g. "WO-2026-0142".
            work_order_version: Version to pin; it must be the highest version held and its status must be ISSUED.

        Returns:
            The work package object with work_package_id, the pinned work-order pair, check type, scope codes,
            induction and due dates, status OPEN and opened_at equal to current_time.
        """
        wid = _need_str(work_order_id, "work_order_id")
        ver = _need_int(work_order_version, "work_order_version", 1)
        rows = self._received_rows("MAINTENANCE_WORK_ORDER", wid)
        if not rows:
            raise _Refusal(
                "UNKNOWN_WORK_ORDER",
                f"No MAINTENANCE_WORK_ORDER {wid!r} has been imported; import it first",
                "work_order_id",
            )
        current = rows[-1]
        if current.version != ver:
            raise _Refusal(
                "WORK_ORDER_NOT_CURRENT",
                f"{wid} v{ver} is not the current received version (v{current.version}); accepted: v{current.version}",
                "work_order_version",
            )
        if current.record.work_order_status != "ISSUED":
            raise _Refusal(
                "WORK_ORDER_WITHDRAWN",
                f"{wid} v{ver} is WITHDRAWN and cannot open a work package; accepted status: ISSUED",
                "work_order_status",
            )
        package_id = f"WP-{wid}-v{ver}"
        if package_id in self.config.work_packages:
            raise _Refusal(
                "WORK_PACKAGE_EXISTS",
                f"A work package {package_id} already exists for {wid} v{ver}",
                "work_order_version",
            )
        package = WorkPackage(
            work_package_id=package_id,
            work_order_id=wid,
            work_order_version=ver,
            check_type=current.record.check_type,
            scope_codes=list(current.record.scope_codes),
            induction_date=current.record.induction_date,
            due_date=current.record.due_date,
            status="OPEN",
            opened_at=self._now_str(),
        )
        self.config.work_packages[package_id] = package
        return package.model_dump()

    @tool
    @_tool_guard
    def create_task_card(
        self,
        work_package_id: str,
        scope_code: Literal["LANDING_GEAR_OVERHAUL", "NDT", "AIRFRAME_STRUCTURE", "COMPONENT_REPLACEMENT"],
        task_description: str,
        planned_labor_hours: float,
        actual_labor_hours: float = 0.0,
    ):
        """Add a local task card to an OPEN work package.

        Args:
            work_package_id: Local package ID, e.g. "WP-WO-2026-0142-v1"; it must exist and be OPEN.
            scope_code: Must be one of that package's scope_codes.
            task_description: Exact local task-card description.
            planned_labor_hours: Planned decimal hours, at least 0; stored to one decimal place.
            actual_labor_hours: Actual decimal hours, at least 0, default 0.0; stored to one decimal place.

        Returns:
            The task card with task_card_id, work_package_id, scope_code, description and both hour values; the
            actual hours of all cards of a package sum into every later maintenance release.
        """
        pid = _need_str(work_package_id, "work_package_id")
        scope = _need_literal(scope_code, "scope_code", _SCOPE_CODES)
        description = _need_str(task_description, "task_description")
        planned = _round_hours(planned_labor_hours, "planned_labor_hours")
        actual = _round_hours(actual_labor_hours, "actual_labor_hours")

        package = self.config.work_packages.get(pid)
        if package is None:
            raise _Refusal(
                "UNKNOWN_WORK_PACKAGE",
                f"No work package {pid!r} exists; accepted: an ID returned by open_work_package or get_work_package",
                "work_package_id",
            )
        if package.status != "OPEN":
            raise _Refusal(
                "WORK_PACKAGE_CLOSED",
                f"{pid} is CLOSED; new task cards are accepted only while the package is OPEN",
                "work_package_id",
            )
        if scope not in package.scope_codes:
            raise _Refusal(
                "SCOPE_NOT_IN_WORK_PACKAGE",
                f"{pid} scope_codes are {package.scope_codes}; {scope} is not authorized",
                "scope_code",
            )

        card_id, seq = self._peek_sequence(self.config.task_cards, self.config.task_card_seq, "TC-")
        card = TaskCard(
            task_card_id=card_id,
            work_package_id=pid,
            scope_code=scope,
            task_description=description,
            planned_labor_hours=planned,
            actual_labor_hours=actual,
        )
        self.config.task_card_seq = seq
        self.config.task_cards[card_id] = card
        return card.model_dump()

    @tool
    @_tool_guard
    def update_task_card(
        self,
        task_card_id: str,
        task_description: Optional[str] = None,
        planned_labor_hours: Optional[float] = None,
        actual_labor_hours: Optional[float] = None,
    ):
        """Correct a task card's description, planned hours or actual hours.

        Allowed while the owning work package is OPEN or CLOSED, so labor can be corrected before a new
        maintenance-release version is exported. Setting actual_labor_hours to 0 retires that card's contribution
        without deleting the card.

        Args:
            task_card_id: Local card ID, e.g. "TC-0001".
            task_description: Replacement exact description; omit to keep the current one.
            planned_labor_hours: Replacement planned decimal hours, at least 0; omit to keep the current value.
            actual_labor_hours: Replacement actual decimal hours, at least 0; omit to keep the current value.

        Returns:
            The updated task card; a matching new RELEASED maintenance-release version is needed before the
            corrected total appears on a release.
        """
        cid = _need_str(task_card_id, "task_card_id")
        if task_description is None and planned_labor_hours is None and actual_labor_hours is None:
            raise _Refusal(
                "NO_UPDATE_FIELDS",
                "Supply at least one of task_description, planned_labor_hours or actual_labor_hours",
            )
        card = self.config.task_cards.get(cid)
        if card is None:
            raise _Refusal(
                "UNKNOWN_TASK_CARD",
                f"No task card {cid!r} exists; accepted: an ID returned by create_task_card or get_work_package",
                "task_card_id",
            )
        description = card.task_description if task_description is None else _need_str(
            task_description, "task_description"
        )
        planned = card.planned_labor_hours if planned_labor_hours is None else _round_hours(
            planned_labor_hours, "planned_labor_hours"
        )
        actual = card.actual_labor_hours if actual_labor_hours is None else _round_hours(
            actual_labor_hours, "actual_labor_hours"
        )
        updated = TaskCard(
            task_card_id=card.task_card_id,
            work_package_id=card.work_package_id,
            scope_code=card.scope_code,
            task_description=description,
            planned_labor_hours=planned,
            actual_labor_hours=actual,
        )
        self.config.task_cards[cid] = updated
        return updated.model_dump()

    @tool
    @_tool_guard
    def record_installation(
        self,
        work_package_id: str,
        component_release_id: str,
        component_release_version: int,
        installed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Record the local installation certification for serial LG-4471.

        The 8130-3 block 14a release is not installation certification, so this local record is required before
        the aircraft release. Preconditions are an OPEN work package, no ACTIVE installation record for it and a
        current ACCEPTED RELEASED component release for LG-4471 citing the current CWO-2026-0117 version.

        Args:
            work_package_id: Local package ID; it must exist and be OPEN.
            component_release_id: Received component-release business ID, e.g. "CR-2026-0117".
            component_release_version: Received version; it must be the current version and RELEASED.
            installed_at: Timezone-aware instant, not before the release's released_at or the opening instant and
                never after current_time.

        Returns:
            The ACTIVE installation record with installation_record_id, copied component order, part and serial
            numbers, installed_at and status.
        """
        pid = _need_str(work_package_id, "work_package_id")
        crid = _need_str(component_release_id, "component_release_id")
        crver = _need_int(component_release_version, "component_release_version", 1)
        installed = _fmt_dt(_need_instant(installed_at, "installed_at"))

        package = self.config.work_packages.get(pid)
        if package is None:
            raise _Refusal(
                "UNKNOWN_WORK_PACKAGE",
                f"No work package {pid!r} exists; accepted: an ID returned by open_work_package or get_work_package",
                "work_package_id",
            )
        if package.status != "OPEN":
            raise _Refusal(
                "WORK_PACKAGE_CLOSED",
                f"{pid} is CLOSED; export a VOID maintenance-release version before recording another installation",
                "work_package_id",
            )
        wrapper = self._received_at_version("COMPONENT_RELEASE", crid, crver)
        if wrapper is None:
            raise _Refusal(
                "UNKNOWN_COMPONENT_RELEASE",
                f"No received COMPONENT_RELEASE {crid!r} v{crver} exists; accepted: a version returned by "
                f"list_received_records",
                "component_release_id",
            )
        current = self._received_current("COMPONENT_RELEASE", crid)
        if current is None or current.version != crver:
            raise _Refusal(
                "COMPONENT_RELEASE_NOT_CURRENT",
                f"{crid} v{crver} is not the current received version (v{current.version if current else None})",
                "component_release_version",
            )
        body = wrapper.record
        if body.release_status != "RELEASED":
            raise _Refusal(
                "COMPONENT_RELEASE_NOT_RELEASED",
                f"{crid} v{crver} is {body.release_status}; accepted: a current RELEASED component release",
                "release_status",
            )
        if wrapper.acceptance_status != "ACCEPTED":
            raise _Refusal(
                "COMPONENT_RELEASE_DISCREPANCY",
                f"{crid} v{crver} was stored with acceptance_status DISCREPANCY ({wrapper.discrepancy_reason}) and "
                f"cannot authorize an installation",
                "component_release_id",
            )
        if body.serial_number != GATE_SERIAL_NUMBER:
            raise _Refusal(
                "SERIAL_NOT_SUPPORTED",
                f"{crid} v{crver} is for serial {body.serial_number!r}; this C-check installs {GATE_SERIAL_NUMBER}",
                "serial_number",
            )
        order = _current_owned(self.config.component_orders, "component_order_id", body.component_order_id)
        if order is None or order.version != body.component_order_version or order.order_status != "OPEN":
            raise _Refusal(
                "COMPONENT_ORDER_NOT_CURRENT",
                f"{crid} v{crver} cites {body.component_order_id} v{body.component_order_version}, which is not the "
                f"current OPEN local component order; accepted: a release citing the current version",
                "component_release_id",
            )
        if _parse_dt(installed) < _parse_dt(body.released_at):
            raise _Refusal(
                "INSTALLED_BEFORE_RELEASE",
                f"installed_at {installed} precedes the cited release time {body.released_at}",
                "installed_at",
            )
        self._check_event_time(installed, "installed_at")

        for record in self.config.installation_records.values():
            if record.work_package_id == pid and record.status == "ACTIVE":
                raise _Refusal(
                    "INSTALLATION_ALREADY_ACTIVE",
                    f"{pid} already has ACTIVE installation record {record.installation_record_id}; void it before "
                    f"recording another installation",
                    "work_package_id",
                )

        record_id, seq = self._peek_sequence(
            self.config.installation_records, self.config.installation_record_seq, "IR-"
        )
        record = InstallationRecord(
            installation_record_id=record_id,
            work_package_id=pid,
            component_order_id=body.component_order_id,
            component_release_id=crid,
            component_release_version=crver,
            part_number=body.part_number,
            serial_number=body.serial_number,
            installed_at=installed,
            status="ACTIVE",
            voided_at=None,
        )
        self.config.installation_record_seq = seq
        self.config.installation_records[record_id] = record
        return _installation_out(record)

    @tool
    @_tool_guard
    def void_installation_record(self, installation_record_id: str):
        """Retire an ACTIVE installation record so it no longer satisfies the aircraft release gate.

        The owning work package must be OPEN; if a RELEASED maintenance release exists, export a VOID
        maintenance-release version first.

        Args:
            installation_record_id: Local record ID, e.g. "IR-0001".

        Returns:
            The updated installation record with status VOID and voided_at equal to current_time.
        """
        rid = _need_str(installation_record_id, "installation_record_id")
        record = self.config.installation_records.get(rid)
        if record is None:
            raise _Refusal(
                "UNKNOWN_INSTALLATION_RECORD",
                f"No installation record {rid!r} exists; accepted: an ID returned by record_installation or "
                f"get_work_package",
                "installation_record_id",
            )
        if record.status != "ACTIVE":
            raise _Refusal(
                "INSTALLATION_RECORD_NOT_ACTIVE",
                f"{rid} is already {record.status}; only an ACTIVE record can be voided",
                "status",
            )
        package = self.config.work_packages.get(record.work_package_id)
        if package is None:
            raise _Refusal(
                "UNKNOWN_WORK_PACKAGE",
                f"{rid} cites work package {record.work_package_id!r}, which does not exist",
                "work_package_id",
            )
        if package.status != "OPEN":
            raise _Refusal(
                "WORK_PACKAGE_CLOSED",
                f"{package.work_package_id} is CLOSED; export a VOID maintenance-release version to reopen it before "
                f"voiding {rid}",
                "work_package_id",
            )
        updated = InstallationRecord(
            installation_record_id=record.installation_record_id,
            work_package_id=record.work_package_id,
            component_order_id=record.component_order_id,
            component_release_id=record.component_release_id,
            component_release_version=record.component_release_version,
            part_number=record.part_number,
            serial_number=record.serial_number,
            installed_at=record.installed_at,
            status="VOID",
            voided_at=self._now_str(),
        )
        self.config.installation_records[rid] = updated
        return _installation_out(updated)

    # ---------------------------------------------------------------- order-out exports

    @tool
    @_tool_guard
    def export_component_order(
        self,
        component_order_id: str,
        order_status: Literal["OPEN", "CANCELLED"],
        part_number: str,
        serial_number: str,
        component_name: str,
        overhaul_reason: Literal["SCHEDULED", "UNSCHEDULED_DAMAGE"],
        due_date: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Issue, correct or withdraw Stearman Aero's component overhaul order to Mid-Continent Gear.

        A new ID requires an OPEN work package pinned to a current ISSUED work order with LANDING_GEAR_OVERHAUL in
        scope, and is created as version 1 OPEN. A later version of the same ID may change only due_date or
        overhaul_reason while OPEN; CANCELLED is terminal. The release gate expects CWO-2026-0117.

        Args:
            component_order_id: Producer-assigned business ID, e.g. "CWO-2026-0117"; a new ID for a new order, an
                existing current OPEN ID for a correction or cancellation.
            order_status: "OPEN" or "CANCELLED"; a new ID must be OPEN.
            part_number: Exact part number, e.g. "65-46102-12"; must match the existing order on later versions.
            serial_number: Exact serial number, e.g. "LG-4471"; must match the existing order on later versions.
            component_name: Exact component name, e.g. "MAIN_LANDING_GEAR_LEFT"; immutable per ID.
            overhaul_reason: "SCHEDULED" or "UNSCHEDULED_DAMAGE"; correctable while OPEN.
            due_date: Calendar date YYYY-MM-DD in America/Chicago; recorded and read, not a hard cutoff.
            issued_at: Timezone-aware original issuance instant; at or after the opening instant and never after
                current_time for a new ID, and repeated unchanged on every later version.

        Returns:
            The exact component-order wire object (business ID, version, status, pinned work order, subject, reason,
            due date and issued_at) that is exported to Mid-Continent Gear and stored locally.
        """
        coid = _need_str(component_order_id, "component_order_id")
        status = _need_literal(order_status, "order_status", _ORDER_STATUSES)
        pn = _need_str(part_number, "part_number")
        sn = _need_str(serial_number, "serial_number")
        name = _need_str(component_name, "component_name")
        reason = _need_literal(overhaul_reason, "overhaul_reason", _OVERHAUL_REASONS)
        due = _need_date(due_date, "due_date")
        issued = _fmt_dt(_need_instant(issued_at, "issued_at"))

        existing = _owned_versions(self.config.component_orders, "component_order_id", coid)
        if existing:
            current = existing[-1]
            if current.order_status == "CANCELLED":
                raise _Refusal(
                    "ORDER_CANCELLED_TERMINAL",
                    f"{coid} v{current.version} is CANCELLED and terminal; issue a new component_order_id instead",
                    "order_status",
                )
            mismatches = []
            if pn != current.part_number:
                mismatches.append(f"part_number must stay {current.part_number!r}")
            if sn != current.serial_number:
                mismatches.append(f"serial_number must stay {current.serial_number!r}")
            if name != current.component_name:
                mismatches.append(f"component_name must stay {current.component_name!r}")
            if issued != current.issued_at:
                mismatches.append(f"issued_at must stay {current.issued_at!r}")
            if mismatches:
                raise _Refusal(
                    "IMMUTABLE_ORDER_FIELD",
                    f"{coid} v{current.version} cannot change subject fields ({'; '.join(mismatches)}); a subject "
                    f"change requires a CANCELLED version plus a new component_order_id",
                )
            version = current.version + 1
            body = ComponentOrderRecord(
                component_order_id=coid,
                version=version,
                order_status=status,
                work_order_id=current.work_order_id,
                work_order_version=current.work_order_version,
                part_number=pn,
                serial_number=sn,
                component_name=name,
                overhaul_reason=reason,
                due_date=due,
                issued_at=issued,
            )
        else:
            if status != "OPEN":
                raise _Refusal(
                    "NEW_ORDER_MUST_BE_OPEN",
                    f"A new component_order_id must be exported with order_status OPEN; got {status}",
                    "order_status",
                )
            package = self._require_active_package("LANDING_GEAR_OVERHAUL")
            self._check_event_time(issued, "issued_at")
            body = ComponentOrderRecord(
                component_order_id=coid,
                version=1,
                order_status=status,
                work_order_id=package.work_order_id,
                work_order_version=package.work_order_version,
                part_number=pn,
                serial_number=sn,
                component_name=name,
                overhaul_reason=reason,
                due_date=due,
                issued_at=issued,
            )
        self.config.component_orders[_owned_key(coid, body.version)] = body
        return body.model_dump()

    @tool
    @_tool_guard
    def export_ndt_request(
        self,
        inspection_request_id: str,
        request_status: Literal["OPEN", "CANCELLED"],
        tail_number: str,
        subject_type: Literal["AIRCRAFT_STRUCTURE", "SERIALIZED_COMPONENT"],
        subject_serial_number: Optional[str],
        zone: str,
        inspection_area: str,
        methods: List[Literal["FLUORESCENT_PENETRANT", "EDDY_CURRENT", "MAGNETIC_PARTICLE"]],
        requested_by_date: str,
        requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Issue, correct or withdraw Stearman Aero's NDT inspection request to Air Capital NDT.

        A new ID requires an OPEN work package pinned to a current ISSUED work order with NDT in scope; an
        AIRCRAFT_STRUCTURE subject also requires AIRFRAME_STRUCTURE, and a SERIALIZED_COMPONENT subject requires
        LANDING_GEAR_OVERHAUL or COMPONENT_REPLACEMENT. Later versions may change only requested_by_date while OPEN;
        CANCELLED is terminal. The release gate expects NDT-2026-0088 and one accepted report per requested method.

        Args:
            inspection_request_id: Producer-assigned business ID, e.g. "NDT-2026-0088".
            request_status: "OPEN" or "CANCELLED"; a new ID must be OPEN.
            tail_number: Exact tail; must equal the received work order tail N742PC.
            subject_type: "AIRCRAFT_STRUCTURE" or "SERIALIZED_COMPONENT".
            subject_serial_number: Null for AIRCRAFT_STRUCTURE; a non-empty exact serial for SERIALIZED_COMPONENT.
            zone: Exact zone string, e.g. "LEFT_WING_TO_BODY_FAIRING"; immutable per ID.
            inspection_area: Exact inspection-area string, e.g. "MLG_TRUNNION_BORE"; immutable per ID.
            methods: Non-empty unique array of FLUORESCENT_PENETRANT, EDDY_CURRENT, MAGNETIC_PARTICLE; immutable per ID.
            requested_by_date: Calendar date YYYY-MM-DD in America/Chicago; correctable while OPEN, not a cutoff.
            requested_at: Timezone-aware original request instant; at or after the opening instant and never after
                current_time for a new ID, and repeated unchanged on every later version.

        Returns:
            The exact NDT-request wire object (business ID, version, status, pinned work order, tail, subject, zone,
            area, methods and dates) exported to Air Capital NDT and stored locally.
        """
        req_id = _need_str(inspection_request_id, "inspection_request_id")
        status = _need_literal(request_status, "request_status", _REQUEST_STATUSES)
        tail = _need_str(tail_number, "tail_number")
        stype = _need_literal(subject_type, "subject_type", _SUBJECT_TYPES)
        ssn = _need_optional_str(subject_serial_number, "subject_serial_number")
        zone = _need_str(zone, "zone")
        area = _need_str(inspection_area, "inspection_area")
        method_list = _need_code_list(methods, "methods", _NDT_METHODS)
        by_date = _need_date(requested_by_date, "requested_by_date")
        requested = _fmt_dt(_need_instant(requested_at, "requested_at"))

        if stype == "AIRCRAFT_STRUCTURE" and ssn is not None:
            raise _Refusal(
                "INVALID_SUBJECT_SERIAL",
                f"subject_serial_number must be null for AIRCRAFT_STRUCTURE; got {ssn!r}",
                "subject_serial_number",
            )
        if stype == "SERIALIZED_COMPONENT" and ssn is None:
            raise _Refusal(
                "INVALID_SUBJECT_SERIAL",
                "subject_serial_number must be a non-empty serial number for SERIALIZED_COMPONENT",
                "subject_serial_number",
            )

        existing = _owned_versions(self.config.ndt_requests, "inspection_request_id", req_id)
        if existing:
            current = existing[-1]
            if current.request_status == "CANCELLED":
                raise _Refusal(
                    "REQUEST_CANCELLED_TERMINAL",
                    f"{req_id} v{current.version} is CANCELLED and terminal; issue a new inspection_request_id instead",
                    "request_status",
                )
            mismatches = []
            if tail != current.tail_number:
                mismatches.append(f"tail_number must stay {current.tail_number!r}")
            if stype != current.subject_type:
                mismatches.append(f"subject_type must stay {current.subject_type!r}")
            if ssn != current.subject_serial_number:
                mismatches.append(f"subject_serial_number must stay {current.subject_serial_number!r}")
            if zone != current.zone:
                mismatches.append(f"zone must stay {current.zone!r}")
            if area != current.inspection_area:
                mismatches.append(f"inspection_area must stay {current.inspection_area!r}")
            if method_list != list(current.methods):
                mismatches.append(f"methods must stay {list(current.methods)!r}")
            if requested != current.requested_at:
                mismatches.append(f"requested_at must stay {current.requested_at!r}")
            if mismatches:
                raise _Refusal(
                    "IMMUTABLE_REQUEST_FIELD",
                    f"{req_id} v{current.version} cannot change subject or location ({'; '.join(mismatches)}); such a "
                    f"change requires a CANCELLED version plus a new inspection_request_id",
                )
            version = current.version + 1
            body = NDTRequestRecord(
                inspection_request_id=req_id,
                version=version,
                request_status=status,
                work_order_id=current.work_order_id,
                work_order_version=current.work_order_version,
                tail_number=tail,
                subject_type=stype,
                subject_serial_number=ssn,
                zone=zone,
                inspection_area=area,
                methods=method_list,
                requested_by_date=by_date,
                requested_at=requested,
            )
        else:
            if status != "OPEN":
                raise _Refusal(
                    "NEW_REQUEST_MUST_BE_OPEN",
                    f"A new inspection_request_id must be exported with request_status OPEN; got {status}",
                    "request_status",
                )
            package = self._require_active_package("NDT")
            work_order = self._received_at_version(
                "MAINTENANCE_WORK_ORDER", package.work_order_id, package.work_order_version
            )
            if work_order is None:
                raise _Refusal(
                    "UNKNOWN_WORK_ORDER_VERSION",
                    f"The work package pins {package.work_order_id} v{package.work_order_version}, which is not held",
                    "work_package_id",
                )
            if tail != work_order.record.tail_number:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"tail_number {tail!r} must equal the received work order tail {work_order.record.tail_number!r}",
                    "tail_number",
                )
            if stype == "AIRCRAFT_STRUCTURE" and "AIRFRAME_STRUCTURE" not in package.scope_codes:
                raise _Refusal(
                    "SCOPE_NOT_IN_WORK_PACKAGE",
                    f"An AIRCRAFT_STRUCTURE inspection needs AIRFRAME_STRUCTURE in {package.work_package_id} scope "
                    f"{package.scope_codes}",
                    "subject_type",
                )
            if stype == "SERIALIZED_COMPONENT" and not (
                {"LANDING_GEAR_OVERHAUL", "COMPONENT_REPLACEMENT"} & set(package.scope_codes)
            ):
                raise _Refusal(
                    "SCOPE_NOT_IN_WORK_PACKAGE",
                    f"A SERIALIZED_COMPONENT inspection needs LANDING_GEAR_OVERHAUL or COMPONENT_REPLACEMENT in "
                    f"{package.work_package_id} scope {package.scope_codes}",
                    "subject_type",
                )
            self._check_event_time(requested, "requested_at")
            body = NDTRequestRecord(
                inspection_request_id=req_id,
                version=1,
                request_status=status,
                work_order_id=package.work_order_id,
                work_order_version=package.work_order_version,
                tail_number=tail,
                subject_type=stype,
                subject_serial_number=ssn,
                zone=zone,
                inspection_area=area,
                methods=method_list,
                requested_by_date=by_date,
                requested_at=requested,
            )
        self.config.ndt_requests[_owned_key(req_id, body.version)] = body
        return body.model_dump()

    @tool
    @_tool_guard
    def export_part_order(
        self,
        part_order_id: str,
        order_status: Literal["OPEN", "CANCELLED"],
        part_number: str,
        description: str,
        quantity: int,
        unit: Literal["EA"],
        certification_required: Literal["8130_3", "NONE"],
        required_by: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Issue, correct or withdraw Stearman Aero's part order to Wichita Spares.

        A new ID requires an OPEN work package pinned to a current ISSUED work order. Later versions of the same ID
        may change only quantity or required_by while OPEN; CANCELLED is terminal and removes the order from the
        open-order release condition.

        Args:
            part_order_id: Producer-assigned business ID, e.g. "PO-2026-0311".
            order_status: "OPEN" or "CANCELLED"; a new ID must be OPEN.
            part_number: Exact part number, e.g. "161A1130-14"; immutable per ID.
            description: Exact part description, e.g. "MLG DOOR ACTUATOR SEAL KIT"; immutable per ID.
            quantity: Ordered quantity, an integer of at least 1; correctable while OPEN.
            unit: Unit-of-measure code; only "EA".
            certification_required: "8130_3" or "NONE"; immutable per ID and it decides the required tag number.
            required_by: Calendar date YYYY-MM-DD in America/Chicago; correctable while OPEN, not a hard cutoff.
            issued_at: Timezone-aware original issuance instant; at or after the opening instant and never after
                current_time for a new ID, and repeated unchanged on every later version.

        Returns:
            The exact part-order wire object (business ID, version, status, pinned work order, part, description,
            quantity, unit, certification requirement, required_by and issued_at) exported to Wichita Spares.
        """
        poid = _need_str(part_order_id, "part_order_id")
        status = _need_literal(order_status, "order_status", _ORDER_STATUSES)
        pn = _need_str(part_number, "part_number")
        desc = _need_str(description, "description")
        qty = _need_int(quantity, "quantity", 1)
        uom = _need_literal(unit, "unit", _UNITS)
        cert = _need_literal(certification_required, "certification_required", _CERT_REQUIREMENTS)
        req_by = _need_date(required_by, "required_by")
        issued = _fmt_dt(_need_instant(issued_at, "issued_at"))

        existing = _owned_versions(self.config.part_orders, "part_order_id", poid)
        if existing:
            current = existing[-1]
            if current.order_status == "CANCELLED":
                raise _Refusal(
                    "ORDER_CANCELLED_TERMINAL",
                    f"{poid} v{current.version} is CANCELLED and terminal; issue a new part_order_id instead",
                    "order_status",
                )
            mismatches = []
            if pn != current.part_number:
                mismatches.append(f"part_number must stay {current.part_number!r}")
            if desc != current.description:
                mismatches.append(f"description must stay {current.description!r}")
            if cert != current.certification_required:
                mismatches.append(f"certification_required must stay {current.certification_required!r}")
            if uom != current.unit:
                mismatches.append(f"unit must stay {current.unit!r}")
            if issued != current.issued_at:
                mismatches.append(f"issued_at must stay {current.issued_at!r}")
            if mismatches:
                raise _Refusal(
                    "IMMUTABLE_ORDER_FIELD",
                    f"{poid} v{current.version} cannot change subject fields ({'; '.join(mismatches)}); a subject "
                    f"change requires a CANCELLED version plus a new part_order_id",
                )
            version = current.version + 1
            body = PartOrderRecord(
                part_order_id=poid,
                version=version,
                order_status=status,
                work_order_id=current.work_order_id,
                work_order_version=current.work_order_version,
                part_number=pn,
                description=desc,
                quantity=qty,
                unit=uom,
                certification_required=cert,
                required_by=req_by,
                issued_at=issued,
            )
        else:
            if status != "OPEN":
                raise _Refusal(
                    "NEW_ORDER_MUST_BE_OPEN",
                    f"A new part_order_id must be exported with order_status OPEN; got {status}",
                    "order_status",
                )
            package = self._require_active_package()
            self._check_event_time(issued, "issued_at")
            body = PartOrderRecord(
                part_order_id=poid,
                version=1,
                order_status=status,
                work_order_id=package.work_order_id,
                work_order_version=package.work_order_version,
                part_number=pn,
                description=desc,
                quantity=qty,
                unit=uom,
                certification_required=cert,
                required_by=req_by,
                issued_at=issued,
            )
        self.config.part_orders[_owned_key(poid, body.version)] = body
        return body.model_dump()

    # ---------------------------------------------------------------- maintenance release

    @tool
    @_tool_guard
    def export_maintenance_release(
        self,
        maintenance_release_id: str,
        work_package_id: str,
        release_status: Literal["RELEASED", "VOID"],
        logbook_entry_number: str,
        approved_data_reference: str,
        open_discrepancies: int,
        released_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ):
        """Export, correct or void Stearman Aero's aircraft maintenance release to Prairie Cargo Air.

        A RELEASED version authorizes return to service of N742PC only for the work package's pinned work-order
        version, and only when all current received evidence passes the release gate: current ISSUED work order,
        one current RELEASED gear release for LG-4471 citing the current CWO-2026-0117, one current ACCEPTED report
        for every requested NDT method, a SHIPPED confirmation for every open part order with no cancellation, and
        an ACTIVE installation record citing that release. A correction version repeats the original released_at
        and re-passes the gate; a VOID version is terminal, needs no gate and reopens the work package.

        Args:
            maintenance_release_id: Producer-assigned business ID, e.g. "MR-2026-0142".
            work_package_id: Local package ID whose pinned work-order version is released.
            release_status: "RELEASED" or "VOID"; a new ID must be RELEASED and VOID is terminal per ID.
            logbook_entry_number: Exact operator-supplied logbook entry number.
            approved_data_reference: Exact approved-data reference text.
            open_discrepancies: Integer of at least 0; a nonzero value is disclosed and never blocks the release.
            released_at: Timezone-aware original work-completion instant; for a new ID at or after the opening
                instant, at or after every cited evidence instant and never after current_time, and repeated
                unchanged on every later version.

        Returns:
            The exact maintenance-release wire object with business ID, version, pinned work-order pair, tail,
            status, logbook entry, approved data, task-card labor total, disclosed discrepancies, certificate
            CRS-145-2214 and released_at.
        """
        mrid = _need_str(maintenance_release_id, "maintenance_release_id")
        pid = _need_str(work_package_id, "work_package_id")
        rstatus = _need_literal(release_status, "release_status", _RELEASE_STATUSES)
        lbn = _need_str(logbook_entry_number, "logbook_entry_number")
        adr = _need_str(approved_data_reference, "approved_data_reference")
        discrepancies = _need_int(open_discrepancies, "open_discrepancies", 0)
        released = _fmt_dt(_need_instant(released_at, "released_at"))

        package = self.config.work_packages.get(pid)
        if package is None:
            raise _Refusal(
                "UNKNOWN_WORK_PACKAGE",
                f"No work package {pid!r} exists; accepted: an ID returned by open_work_package or get_work_package",
                "work_package_id",
            )
        work_order = self._received_at_version(
            "MAINTENANCE_WORK_ORDER", package.work_order_id, package.work_order_version
        )
        if work_order is None:
            raise _Refusal(
                "UNKNOWN_WORK_ORDER_VERSION",
                f"The work package pins {package.work_order_id} v{package.work_order_version}, which is not held",
                "work_package_id",
            )

        existing = _owned_versions(self.config.maintenance_releases, "maintenance_release_id", mrid)
        if existing:
            current = existing[-1]
            if current.release_status == "VOID":
                raise _Refusal(
                    "MAINTENANCE_RELEASE_VOID_TERMINAL",
                    f"{mrid} v{current.version} is VOID and terminal; use a new maintenance_release_id",
                    "release_status",
                )
            if (
                current.work_order_id != package.work_order_id
                or current.work_order_version != package.work_order_version
            ):
                raise _Refusal(
                    "SUBJECT_CHANGE_REQUIRES_NEW_ID",
                    f"{mrid} releases {current.work_order_id} v{current.work_order_version}; changing the subject "
                    f"requires a VOID version plus a new maintenance_release_id",
                    "work_package_id",
                )
            if released != current.released_at:
                raise _Refusal(
                    "EVENT_TIME_CHANGE_REQUIRES_NEW_ID",
                    f"released_at {released} differs from the original {current.released_at}; changing the event "
                    f"time requires a VOID version plus a new maintenance_release_id",
                    "released_at",
                )
            version = current.version + 1
        else:
            if rstatus != "RELEASED":
                raise _Refusal(
                    "NEW_RELEASE_MUST_BE_RELEASED",
                    "A new maintenance_release_id must be exported with release_status RELEASED; VOID withdraws an "
                    "existing release",
                    "release_status",
                )
            if package.status != "OPEN":
                raise _Refusal(
                    "WORK_PACKAGE_CLOSED",
                    f"{pid} is CLOSED; export a VOID maintenance-release version before releasing again",
                    "work_package_id",
                )
            self._check_event_time(released, "released_at")
            version = 1

        if rstatus == "RELEASED":
            gate = self._gate(package)
            if gate["blocking_reasons"]:
                raise _Refusal(
                    "RELEASE_GATE_FAILED",
                    "The maintenance release cannot be exported: " + "; ".join(gate["blocking_reasons"]),
                    None,
                    {"blocking_reasons": gate["blocking_reasons"], "warnings": gate["warnings"]},
                )
            evidence = self._latest_evidence_instant(package)
            if _parse_dt(released) < evidence:
                raise _Refusal(
                    "RELEASED_AT_PRECEDES_EVIDENCE",
                    f"released_at {released} precedes the latest cited evidence instant {_fmt_dt(evidence)}",
                    "released_at",
                )

        body = MaintenanceReleaseRecord(
            maintenance_release_id=mrid,
            version=version,
            work_order_id=package.work_order_id,
            work_order_version=package.work_order_version,
            tail_number=work_order.record.tail_number,
            release_status=rstatus,
            logbook_entry_number=lbn,
            approved_data_reference=adr,
            total_labor_hours=self._total_labor_hours(pid),
            open_discrepancies=discrepancies,
            certificate_number=OWN_CERTIFICATE,
            released_at=released,
        )
        self.config.maintenance_releases[_owned_key(mrid, version)] = body
        package.status = "CLOSED" if rstatus == "RELEASED" else "OPEN"
        self.config.work_packages[pid] = package
        return body.model_dump()

    # ---------------------------------------------------------------- reads

    @tool
    @_tool_guard
    def list_received_records(
        self,
        record_type: Literal["MAINTENANCE_WORK_ORDER", "COMPONENT_RELEASE", "NDT_REPORT", "SHIPMENT_CONFIRMATION"],
        business_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """List every imported peer wire version of one record type, newest version last.

        Every version is retained, including VOID, CANCELLED, REJECTED and DISCREPANCY records, so the operator can
        audit the evidence behind the release gate. Read-only.

        Args:
            record_type: "MAINTENANCE_WORK_ORDER", "COMPONENT_RELEASE", "NDT_REPORT" or "SHIPMENT_CONFIRMATION".
            business_id: Optional exact wire business ID filter, e.g. "CR-2026-0117".
            version: Optional exact version filter.
            limit: Maximum rows to return, 1-200; defaults to 50.
            offset: Rows to skip, at least 0; defaults to 0.

        Returns:
            Object with records (each carrying record_type, acceptance_status, discrepancy_reason, warning,
            received_at and the exact wire record), plus total, limit and offset for paging.
        """
        rtype = _need_literal(record_type, "record_type", _RECORD_TYPES)
        bid = _need_optional_str(business_id, "business_id")
        ver = None if version is None else _need_int(version, "version", 1)
        lim = _need_int(limit, "limit", 1)
        if lim > 200:
            raise _Refusal("INVALID_ARGUMENT", f"limit must be between 1 and 200; got {lim}", "limit")
        off = _need_int(offset, "offset", 0)

        rows = [
            row
            for row in self.config.received_records.values()
            if row.record_type == rtype
            and (bid is None or row.business_id == bid)
            and (ver is None or row.version == ver)
        ]
        rows.sort(key=lambda row: (row.business_id, row.version))
        page = rows[off : off + lim]
        return {
            "records": [_received_out(row) for row in page],
            "total": len(rows),
            "limit": lim,
            "offset": off,
        }

    @tool
    @_tool_guard
    def get_work_package(self, work_order_id: str, work_order_version: int):
        """Read the local work package with all its task cards, orders, installation records and releases.

        Read-only. Use the returned IDs and versions to drive update_task_card, record_installation,
        void_installation_record and export_maintenance_release.

        Args:
            work_order_id: Business ID of the received work order, e.g. "WO-2026-0142".
            work_order_version: Version pinned by the work package.

        Returns:
            Object with work_package plus task_cards, component_orders, ndt_requests, part_orders,
            installation_records and maintenance_releases; order and release entries are exact wire objects for
            every version held.
        """
        wid = _need_str(work_order_id, "work_order_id")
        ver = _need_int(work_order_version, "work_order_version", 1)
        package = self.config.work_packages.get(f"WP-{wid}-v{ver}")
        if package is None:
            raise _Refusal(
                "UNKNOWN_WORK_PACKAGE",
                f"No work package is pinned to {wid} v{ver}; accepted: a pair returned by open_work_package",
                "work_order_id",
            )
        pid = package.work_package_id
        cards = sorted(
            [card for card in self.config.task_cards.values() if card.work_package_id == pid],
            key=lambda card: card.task_card_id,
        )
        component_orders = sorted(
            [
                row
                for row in self.config.component_orders.values()
                if row.work_order_id == wid and row.work_order_version == ver
            ],
            key=lambda row: (row.component_order_id, row.version),
        )
        ndt_requests = sorted(
            [
                row
                for row in self.config.ndt_requests.values()
                if row.work_order_id == wid and row.work_order_version == ver
            ],
            key=lambda row: (row.inspection_request_id, row.version),
        )
        part_orders = sorted(
            [
                row
                for row in self.config.part_orders.values()
                if row.work_order_id == wid and row.work_order_version == ver
            ],
            key=lambda row: (row.part_order_id, row.version),
        )
        installations = sorted(
            [
                row
                for row in self.config.installation_records.values()
                if row.work_package_id == pid
            ],
            key=lambda row: row.installation_record_id,
        )
        releases = sorted(
            [
                row
                for row in self.config.maintenance_releases.values()
                if row.work_order_id == wid and row.work_order_version == ver
            ],
            key=lambda row: (row.maintenance_release_id, row.version),
        )
        return {
            "work_package": package.model_dump(),
            "task_cards": [card.model_dump() for card in cards],
            "component_orders": [row.model_dump() for row in component_orders],
            "ndt_requests": [row.model_dump() for row in ndt_requests],
            "part_orders": [row.model_dump() for row in part_orders],
            "installation_records": [_installation_out(row) for row in installations],
            "maintenance_releases": [row.model_dump() for row in releases],
        }

    @tool
    @_tool_guard
    def review_release_gate(self, work_package_id: str):
        """Evaluate the aircraft release gate for a work package without writing anything.

        Read-only. Applies the same conditions as export_maintenance_release, showing which current received
        evidence satisfies each condition and what still blocks it. A short shipment quantity and an NDT
        equipment-calibration warning are reported as warnings only.

        Args:
            work_package_id: Local work package ID, e.g. "WP-WO-2026-0142-v1".

        Returns:
            Object with can_release, void_required (a RELEASED release exists but its basis now fails),
            blocking_reasons, warnings and per-condition details for the work order, component release, NDT reports
            per method, shipments per open part order and the installation record.
        """
        pid = _need_str(work_package_id, "work_package_id")
        package = self.config.work_packages.get(pid)
        if package is None:
            raise _Refusal(
                "UNKNOWN_WORK_PACKAGE",
                f"No work package {pid!r} exists; accepted: an ID returned by open_work_package or get_work_package",
                "work_package_id",
            )
        gate = self._gate(package)
        released = self._current_releases_for(package)
        gate["void_required"] = bool(released) and not gate["can_release"]
        return {
            "work_package_id": gate["work_package_id"],
            "can_release": gate["can_release"],
            "void_required": gate["void_required"],
            "blocking_reasons": gate["blocking_reasons"],
            "warnings": gate["warnings"],
            "work_order": gate["work_order"],
            "component_release": gate["component_release"],
            "ndt_reports": gate["ndt_reports"],
            "shipments": gate["shipments"],
            "installation": gate["installation"],
        }

    @tool
    @_tool_guard
    def list_shared_references(self):
        """List the stable shared reference rows used to validate codes on wires and releases.

        Read-only.

        Returns:
            Object with references, each carrying the exact reference_code and display_name for the operator,
            aircraft, repair station, gear shop, NDT laboratory and supplier.
        """
        rows = []
        for code, name in _REFERENCE_ROWS:
            reference = self.config.shared_references.get(code)
            if reference is None:
                continue
            rows.append({"reference_code": reference.reference_code, "display_name": reference.display_name})
        return {"references": rows}


# --------------------------------------------------------------------------------------
# Response serializers and the runtime advance hook
# --------------------------------------------------------------------------------------


def _received_out(wrapper):
    return {
        "record_type": wrapper.record_type,
        "acceptance_status": wrapper.acceptance_status,
        "discrepancy_reason": wrapper.discrepancy_reason,
        "warning": wrapper.warning,
        "received_at": wrapper.received_at,
        "record": wrapper.record.model_dump(),
    }


def _installation_out(record):
    body = {
        "installation_record_id": record.installation_record_id,
        "work_package_id": record.work_package_id,
        "component_order_id": record.component_order_id,
        "component_release_id": record.component_release_id,
        "component_release_version": record.component_release_version,
        "part_number": record.part_number,
        "serial_number": record.serial_number,
        "installed_at": record.installed_at,
        "status": record.status,
    }
    if record.voided_at is not None:
        body["voided_at"] = record.voided_at
    return body


def advance(state: dict, new_time: str) -> dict:
    """Runtime hook: no time-driven effect exists here, only the clock advances."""
    state["current_time"] = new_time
    return state


TOOL_CLASS = StearmanAero
