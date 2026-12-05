"""MidContinentGear: landing-gear overhaul supervisor console.

FAA Part 145 repair station CRS-145-0773, Wichita, Kansas. Receives Stearman Aero component
orders for serial LG-4471, records teardown / inspection / rework / assembly / functional-test
evidence, and issues, corrects and voids the FAA Form 8130-3 component release.
"""

import copy
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with the supported runtime
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - September 2026 is CDT (UTC-05:00)
    _CHICAGO_TZ = timezone(timedelta(hours=-5))

STAGE_RANK = {
    "TEARDOWN": 1,
    "INSPECTION": 2,
    "REWORK": 3,
    "ASSEMBLY": 4,
    "FUNCTIONAL_TEST": 5,
}

OWN_CERTIFICATE = "CRS-145-0773"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# small parsing helpers (the runtime passes decoded arguments, not validated
# models, so every declared contract is checked explicitly here)
# ---------------------------------------------------------------------------
def _instant(value):
    """Return an aware datetime for a timezone-aware ISO 8601 string, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _calendar_date(value):
    """Return a date for a strict YYYY-MM-DD string, else None."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _int_arg(value):
    """Return an int for an integer argument (integral floats accepted), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def _num_arg(value):
    """Return a finite float for a numeric argument, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            return number
    return None


def _req_str(value):
    """Return the string when it is a non-empty string, else None."""
    if isinstance(value, str) and len(value) > 0:
        return value
    return None


def _chicago_date(instant):
    """Calendar date of an aware instant in America/Chicago."""
    return instant.astimezone(_CHICAGO_TZ).date()


def _err(code, message, field=None):
    return {"error": {"code": code, "message": message, "field": field}}


def _required_stages(work_status):
    if work_status == "OVERHAULED":
        return ["TEARDOWN", "INSPECTION", "ASSEMBLY", "FUNCTIONAL_TEST"]
    if work_status == "REPAIRED":
        return ["INSPECTION", "REWORK", "ASSEMBLY", "FUNCTIONAL_TEST"]
    return ["INSPECTION", "FUNCTIONAL_TEST"]


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------
class ReceivedComponentOrder(BaseModel):
    """Immutable received version of Stearman Aero's component order."""

    record_key: str = Field(description="Local row key, component_order_id|v<version>.")
    component_order_id: str = Field(description="Stearman Aero business ID.")
    version: int = Field(ge=1, description="Business version, at least 1.")
    order_status: Literal["OPEN", "CANCELLED"] = Field(description="Order status.")
    work_order_id: str = Field(description="Opaque upstream airline work-order ID cited.")
    work_order_version: int = Field(ge=1, description="Upstream work-order version cited.")
    part_number: str = Field(description="Exact part number.")
    serial_number: str = Field(description="Exact serial number.")
    component_name: str = Field(description="Exact component name.")
    overhaul_reason: Literal["SCHEDULED", "UNSCHEDULED_DAMAGE"] = Field(
        description="Why the unit was removed."
    )
    due_date: str = Field(description="Calendar date YYYY-MM-DD in America/Chicago.")
    issued_at: str = Field(description="Timezone-aware ISO 8601 instant of issue.")


class SerializedUnit(BaseModel):
    """Shop-owned identity and accumulated history of a serialized landing-gear unit."""

    part_number: str = Field(description="Exact part number.")
    serial_number: str = Field(description="Exact serial number.")
    component_name: str = Field(description="Exact component name.")
    total_hours: float = Field(ge=0, description="Accumulated decimal hours at latest intake.")
    total_cycles: int = Field(ge=0, description="Accumulated integer cycles at latest intake.")
    last_shop_visit_date: Optional[str] = Field(
        default=None, description="YYYY-MM-DD of last terminal visit, or null."
    )
    last_shop_visit_reference: Optional[str] = Field(
        default=None, description="Visit ID of last terminal visit, or null."
    )


class ShopVisit(BaseModel):
    """Shop-owned physical intake and work container for one serial on one order version."""

    visit_id: str = Field(description="Shop-local visit ID.")
    visit_status: Literal["OPEN", "RELEASED", "CLOSED_NO_RELEASE"] = Field(
        description="Visit status."
    )
    component_order_id: str = Field(description="Component-order business ID.")
    component_order_version: int = Field(ge=1, description="Component-order version at intake.")
    part_number: str = Field(description="Part number verified at intake.")
    serial_number: str = Field(description="Serial number verified at intake.")
    component_name: str = Field(description="Component name verified at intake.")
    received_at: str = Field(description="Timezone-aware ISO 8601 instant of physical receipt.")
    receipt_reference: str = Field(description="Local receipt or shipping reference.")
    received_condition: str = Field(description="Condition recorded at intake.")
    total_hours: float = Field(ge=0, description="Decimal unit hours captured at intake.")
    total_cycles: int = Field(ge=0, description="Integer unit cycles captured at intake.")
    closed_at: Optional[str] = Field(default=None, description="Closure instant, or null.")
    closure_reason: Optional[
        Literal["ORDER_CANCELLED", "CUSTOMER_WITHDRAWN", "UNIT_UNSERVICEABLE"]
    ] = Field(default=None, description="Closure reason, or null.")


class PartUsed(BaseModel):
    """Part or material consumed or installed during a shop stage."""

    part_number: str = Field(description="Exact part number.")
    serial_or_lot: str = Field(description="Exact serial or lot number.")
    quantity: int = Field(ge=1, description="Integer quantity, at least 1.")
    unit: Literal["EA"] = Field(description="Unit-of-measure code, EA.")


class ShopStageRecord(BaseModel):
    """One version of a shop-floor stage record."""

    record_key: str = Field(description="Local row key, stage_record_id|v<version>.")
    stage_record_id: str = Field(description="Shop-local stage-record ID.")
    version: int = Field(ge=1, description="Integer version, at least 1.")
    visit_id: str = Field(description="Visit this record belongs to.")
    stage: Literal["TEARDOWN", "INSPECTION", "REWORK", "ASSEMBLY", "FUNCTIONAL_TEST"] = Field(
        description="Shop stage."
    )
    record_status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or terminal VOID.")
    completed_at: str = Field(description="Timezone-aware ISO 8601 completion instant.")
    technician_name: str = Field(description="Exact technician or inspector name.")
    findings: str = Field(description="Exact findings text; empty allowed.")
    parts_used: List[PartUsed] = Field(description="Parts and materials recorded for the stage.")
    equipment_id: Optional[str] = Field(default=None, description="Test equipment ID, or null.")
    equipment_calibration_due: Optional[str] = Field(
        default=None, description="YYYY-MM-DD calibration due, or null."
    )
    void_reason: Optional[
        Literal[
            "WRONG_EVENT_TIME",
            "WRONG_SUBJECT",
            "WRONG_LOCATION",
            "RECORDED_IN_ERROR",
            "EVIDENCE_RETIRED",
        ]
    ] = Field(default=None, description="Void reason on the terminal VOID version, or null.")


class ComponentRelease(BaseModel):
    """One version of the shop's FAA Form 8130-3 component release."""

    record_key: str = Field(description="Local row key, component_release_id|v<version>.")
    component_release_id: str = Field(description="Shop-owned business ID.")
    version: int = Field(ge=1, description="Integer version, at least 1.")
    component_order_id: str = Field(description="Upstream component-order business ID cited.")
    component_order_version: int = Field(ge=1, description="Upstream order version cited.")
    form_tracking_number: str = Field(description="Exact 8130-3 Block 3 form tracking number.")
    part_number: str = Field(description="Exact released part number.")
    serial_number: str = Field(description="Exact released serial number.")
    work_status: Literal["OVERHAULED", "REPAIRED", "INSPECTED_TESTED", "MODIFIED"] = Field(
        description="Single 8130-3 status word."
    )
    approved_data_reference: str = Field(description="Approved data reference with revision.")
    certificate_number: str = Field(description="Releasing repair-station certificate.")
    release_status: Literal["RELEASED", "VOID"] = Field(description="RELEASED or terminal VOID.")
    released_at: str = Field(description="Timezone-aware ISO 8601 release instant.")


class Discrepancy(BaseModel):
    """Local record of a received or intake mismatch that prevented silent acceptance."""

    discrepancy_id: str = Field(description="Shop-local discrepancy ID.")
    component_order_id: str = Field(description="Component-order business ID that caused it.")
    version: int = Field(ge=1, description="Component-order version that caused it.")
    reason: Literal[
        "VERSION_CONFLICT", "SUBJECT_MISMATCH", "UNRATED_PART", "ORDER_CANCELLED"
    ] = Field(description="Why the wire or intake was not accepted.")
    offending_values: Dict[str, Union[str, int, float]] = Field(
        description="Received or local values that caused the mismatch."
    )
    recorded_at: str = Field(description="Timezone-aware ISO 8601 instant recorded.")


class CapabilityRating(BaseModel):
    """Rated capability and approved-data reference for a part number."""

    part_number: str = Field(description="Exact rated part number.")
    component_name: str = Field(description="Exact rated component name.")
    rating: str = Field(description="Exact rating text.")
    unit: Literal["EA"] = Field(description="Unit-of-measure code, EA.")
    approved_data_reference: str = Field(description="OEM data reference with revision.")
    active: bool = Field(description="True when usable for intake and release.")


class TestEquipment(BaseModel):
    """Functional-test equipment reference row."""

    equipment_id: str = Field(description="Exact test equipment ID.")
    description: str = Field(description="Exact equipment description.")
    calibration_due: str = Field(description="YYYY-MM-DD calibration due date.")


class CertificateReference(BaseModel):
    """Stable repair-station certificate reference row."""

    certificate_code: str = Field(description="Exact certificate code.")
    display_name: str = Field(description="Exact display name.")


def _default_capabilities():
    return {
        "65-46102-12": CapabilityRating(
            part_number="65-46102-12",
            component_name="MAIN_LANDING_GEAR_LEFT",
            rating="LANDING_GEAR_OVERHAUL_AND_REPAIR",
            unit="EA",
            approved_data_reference="Boeing CMM 32-21-11 Rev 42",
            active=True,
        )
    }


def _default_equipment():
    return {
        "TEST-BENCH-02": TestEquipment(
            equipment_id="TEST-BENCH-02",
            description="Landing gear functional test bench",
            calibration_due="2027-02-28",
        )
    }


def _default_certificates():
    return {
        "CRS-145-0773": CertificateReference(
            certificate_code="CRS-145-0773", display_name="Mid-Continent Gear"
        ),
        "CRS-145-2214": CertificateReference(
            certificate_code="CRS-145-2214", display_name="Stearman Aero"
        ),
    }


class MidContinentGearState(BaseModel):
    """Complete shop state for Mid-Continent Gear."""

    current_time: str = Field(
        default="2026-09-14T14:00:00+00:00",
        description="Shop clock; timezone-aware ISO 8601 instant.",
    )
    component_orders: Dict[str, ReceivedComponentOrder] = Field(
        default_factory=dict, description="Received component-order versions by local row key."
    )
    serialized_units: Dict[str, SerializedUnit] = Field(
        default_factory=dict, description="Serialized unit history by serial number."
    )
    shop_visits: Dict[str, ShopVisit] = Field(
        default_factory=dict, description="Shop visits by visit ID."
    )
    stage_records: Dict[str, ShopStageRecord] = Field(
        default_factory=dict, description="Stage-record versions by local row key."
    )
    component_releases: Dict[str, ComponentRelease] = Field(
        default_factory=dict, description="Component-release versions by local row key."
    )
    discrepancies: Dict[str, Discrepancy] = Field(
        default_factory=dict, description="Recorded discrepancies by discrepancy ID."
    )
    capabilities: Dict[str, CapabilityRating] = Field(
        default_factory=_default_capabilities, description="Rated capabilities by part number."
    )
    test_equipment: Dict[str, TestEquipment] = Field(
        default_factory=_default_equipment, description="Test equipment by equipment ID."
    )
    certificates: Dict[str, CertificateReference] = Field(
        default_factory=_default_certificates, description="Certificate rows by code."
    )


DATABASE_SCHEMA = [
    ReceivedComponentOrder,
    SerializedUnit,
    ShopVisit,
    PartUsed,
    ShopStageRecord,
    ComponentRelease,
    Discrepancy,
    CapabilityRating,
    TestEquipment,
    CertificateReference,
    MidContinentGearState,
]


AUTHORING_POLICY = {
    "seed": [
        "/certificates",
        "/capabilities",
        "/test_equipment",
        "/serialized_units",
    ],
    "advance": [],
    "protected": [
        "/component_orders",
        "/component_releases",
        "/shop_visits",
        "/stage_records",
        "/discrepancies",
    ],
    "collections": {
        "/component_orders": {"key": "record_key"},
        "/serialized_units": {"key": "serial_number"},
        "/shop_visits": {"key": "visit_id"},
        "/stage_records": {"key": "record_key"},
        "/component_releases": {"key": "record_key"},
        "/discrepancies": {"key": "discrepancy_id"},
        "/capabilities": {"key": "part_number"},
        "/test_equipment": {"key": "equipment_id"},
        "/certificates": {"key": "certificate_code"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state; the host owns paths, clock and counters."""
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode must be 'seed' or 'advance'")

    keyed = (
        ("component_orders", "record_key"),
        ("serialized_units", "serial_number"),
        ("shop_visits", "visit_id"),
        ("stage_records", "record_key"),
        ("component_releases", "record_key"),
        ("discrepancies", "discrepancy_id"),
        ("capabilities", "part_number"),
        ("test_equipment", "equipment_id"),
        ("certificates", "certificate_code"),
    )
    for path, key_field in keyed:
        rows = after.get(path) or {}
        for row_key, row in rows.items():
            if row.get(key_field) != row_key:
                raise ValueError(
                    f"{path}[{row_key}] must be stored under its {key_field} value "
                    f"{row.get(key_field)!r}; accepted form is {key_field}=<the mapping key>"
                )

    visits = after.get("shop_visits") or {}
    units = after.get("serialized_units") or {}
    stages = after.get("stage_records") or {}
    releases = after.get("component_releases") or {}
    orders = after.get("component_orders") or {}

    order_ids = {row["component_order_id"] for row in orders.values()}

    for visit_id, visit in visits.items():
        serial = visit.get("serial_number")
        unit = units.get(serial)
        if unit is None:
            raise ValueError(
                f"shop_visits[{visit_id}].serial_number={serial!r} has no serialized_units row; "
                "a visit must reference an existing unit (seed /serialized_units first)"
            )
        if unit.get("part_number") != visit.get("part_number"):
            raise ValueError(
                f"shop_visits[{visit_id}].part_number={visit.get('part_number')!r} conflicts with "
                f"serialized_units[{serial}].part_number={unit.get('part_number')!r}; they must match"
            )
    for serial, unit in units.items():
        reference = unit.get("last_shop_visit_reference")
        if reference is not None and reference not in visits:
            raise ValueError(
                f"serialized_units[{serial}].last_shop_visit_reference={reference!r} names no shop "
                "visit; accepted values are null or an existing visit_id"
            )

    for row_key, stage in stages.items():
        if stage.get("visit_id") not in visits:
            raise ValueError(
                f"stage_records[{row_key}].visit_id={stage.get('visit_id')!r} names no shop visit; "
                "seed the visit first"
            )

    for row_key, release in releases.items():
        if release.get("component_order_id") not in order_ids:
            raise ValueError(
                f"component_releases[{row_key}].component_order_id="
                f"{release.get('component_order_id')!r} names no received component order; "
                "a release may only cite an order this shop holds"
            )

    active_by_stage: Dict[str, Dict[str, int]] = {}
    latest_stage: Dict[str, dict] = {}
    for stage in stages.values():
        current = latest_stage.get(stage["stage_record_id"])
        if current is None or stage["version"] > current["version"]:
            latest_stage[stage["stage_record_id"]] = stage
    for stage in latest_stage.values():
        if stage["record_status"] == "ACTIVE":
            bucket = active_by_stage.setdefault(stage["visit_id"], {})
            if stage["stage"] in bucket:
                raise ValueError(
                    f"shop_visits[{stage['visit_id']}] has two current ACTIVE stage records for "
                    f"stage {stage['stage']}: {bucket[stage['stage']]!r} and "
                    f"{stage['stage_record_id']!r}; void one of them"
                )
            bucket[stage["stage"]] = stage["stage_record_id"]
        lower = [
            row
            for row in stages.values()
            if row["stage_record_id"] == stage["stage_record_id"]
            and row["version"] > stage["version"]
        ]
        if stage["record_status"] == "VOID" and lower:
            raise ValueError(
                f"stage_records[{stage['stage_record_id']}] has a terminal VOID version "
                f"{stage['version']} followed by version {lower[0]['version']}; VOID is terminal"
            )

    latest_release: Dict[str, dict] = {}
    for release in releases.values():
        current = latest_release.get(release["component_release_id"])
        if current is None or release["version"] > current["version"]:
            latest_release[release["component_release_id"]] = release
    for release in releases.values():
        if release["release_status"] != "VOID":
            continue
        higher = [
            row
            for row in releases.values()
            if row["component_release_id"] == release["component_release_id"]
            and row["version"] > release["version"]
        ]
        if higher:
            raise ValueError(
                f"component_releases[{release['component_release_id']}] has a terminal VOID version "
                f"{release['version']} followed by version {higher[0]['version']}; VOID is terminal"
            )


# ---------------------------------------------------------------------------
# serializers (public response contracts only)
# ---------------------------------------------------------------------------
def _order_wire(row: ReceivedComponentOrder) -> dict:
    return {
        "component_order_id": row.component_order_id,
        "version": row.version,
        "order_status": row.order_status,
        "work_order_id": row.work_order_id,
        "work_order_version": row.work_order_version,
        "part_number": row.part_number,
        "serial_number": row.serial_number,
        "component_name": row.component_name,
        "overhaul_reason": row.overhaul_reason,
        "due_date": row.due_date,
        "issued_at": row.issued_at,
    }


def _visit_wire(visit: ShopVisit) -> dict:
    return {
        "visit_id": visit.visit_id,
        "visit_status": visit.visit_status,
        "component_order_id": visit.component_order_id,
        "component_order_version": visit.component_order_version,
        "part_number": visit.part_number,
        "serial_number": visit.serial_number,
        "component_name": visit.component_name,
        "received_at": visit.received_at,
        "receipt_reference": visit.receipt_reference,
        "received_condition": visit.received_condition,
        "total_hours": visit.total_hours,
        "total_cycles": visit.total_cycles,
        "closed_at": visit.closed_at,
        "closure_reason": visit.closure_reason,
    }


def _parts_wire(parts: List[PartUsed]) -> List[dict]:
    return [
        {
            "part_number": part.part_number,
            "serial_or_lot": part.serial_or_lot,
            "quantity": part.quantity,
            "unit": part.unit,
        }
        for part in parts
    ]


def _stage_wire(record: ShopStageRecord) -> dict:
    return {
        "stage_record_id": record.stage_record_id,
        "version": record.version,
        "visit_id": record.visit_id,
        "stage": record.stage,
        "record_status": record.record_status,
        "completed_at": record.completed_at,
        "technician_name": record.technician_name,
        "findings": record.findings,
        "parts_used": _parts_wire(record.parts_used),
        "equipment_id": record.equipment_id,
        "equipment_calibration_due": record.equipment_calibration_due,
        "void_reason": record.void_reason,
    }


def _release_wire(row: ComponentRelease) -> dict:
    return {
        "component_release_id": row.component_release_id,
        "version": row.version,
        "component_order_id": row.component_order_id,
        "component_order_version": row.component_order_version,
        "form_tracking_number": row.form_tracking_number,
        "part_number": row.part_number,
        "serial_number": row.serial_number,
        "work_status": row.work_status,
        "approved_data_reference": row.approved_data_reference,
        "certificate_number": row.certificate_number,
        "release_status": row.release_status,
        "released_at": row.released_at,
    }


def _discrepancy_wire(row: Discrepancy) -> dict:
    return {
        "discrepancy_id": row.discrepancy_id,
        "component_order_id": row.component_order_id,
        "version": row.version,
        "reason": row.reason,
        "offending_values": dict(row.offending_values),
        "recorded_at": row.recorded_at,
    }


def _unit_wire(unit: SerializedUnit) -> dict:
    return {
        "part_number": unit.part_number,
        "serial_number": unit.serial_number,
        "component_name": unit.component_name,
        "total_hours": unit.total_hours,
        "total_cycles": unit.total_cycles,
        "last_shop_visit_date": unit.last_shop_visit_date,
        "last_shop_visit_reference": unit.last_shop_visit_reference,
    }


def advance(state: dict, new_time: str) -> dict:
    """Apply the runtime clock advance; the shop has no time-driven effects of its own."""
    parsed = _instant(new_time)
    if parsed is None:
        raise ValueError(
            "new_time must be a timezone-aware ISO 8601 instant, for example 2026-09-15T15:10:00Z"
        )
    updated = copy.deepcopy(state)
    updated["current_time"] = new_time
    return updated


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class MidContinentGear:
    """Landing-gear overhaul supervisor console for Mid-Continent Gear (CRS-145-0773)."""

    def __init__(self, config: dict):
        self.config = MidContinentGearState(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        now = _instant(self.config.current_time)
        if now is None:  # pragma: no cover - state is validated on load
            raise ValueError("current_time is not a timezone-aware ISO 8601 instant")
        return now

    def _next_id(self, prefix: str, taken: List[str]) -> str:
        year = _chicago_date(self._now()).year
        pattern = re.compile(r"^" + re.escape(prefix) + r"-(\d{4})-(\d+)$")
        highest = 0
        for value in taken:
            match = pattern.match(value)
            if match:
                highest = max(highest, int(match.group(2)))
        existing = set(taken)
        number = highest + 1
        while True:
            candidate = "%s-%04d-%04d" % (prefix, year, number)
            if candidate not in existing:
                return candidate
            number += 1

    def _order_versions(self, component_order_id: str) -> List[ReceivedComponentOrder]:
        rows = [
            row
            for row in self.config.component_orders.values()
            if row.component_order_id == component_order_id
        ]
        return sorted(rows, key=lambda row: row.version)

    def _current_order(self, component_order_id: str) -> Optional[ReceivedComponentOrder]:
        rows = self._order_versions(component_order_id)
        return rows[-1] if rows else None

    def _order_version(self, component_order_id: str, version: int):
        for row in self.config.component_orders.values():
            if row.component_order_id == component_order_id and row.version == version:
                return row
        return None

    def _stage_current(self, stage_record_id: str) -> Optional[ShopStageRecord]:
        rows = [
            row
            for row in self.config.stage_records.values()
            if row.stage_record_id == stage_record_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.version)

    def _active_stages(self, visit_id: str) -> List[ShopStageRecord]:
        latest: Dict[str, ShopStageRecord] = {}
        for row in self.config.stage_records.values():
            if row.visit_id != visit_id:
                continue
            current = latest.get(row.stage_record_id)
            if current is None or row.version > current.version:
                latest[row.stage_record_id] = row
        active = [row for row in latest.values() if row.record_status == "ACTIVE"]
        return sorted(active, key=lambda row: (STAGE_RANK[row.stage], row.stage_record_id))

    def _release_current(self, component_release_id: str) -> Optional[ComponentRelease]:
        rows = [
            row
            for row in self.config.component_releases.values()
            if row.component_release_id == component_release_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.version)

    def _visit_for(self, component_order_id: str, serial_number: str) -> Optional[ShopVisit]:
        candidates = [
            visit
            for visit in self.config.shop_visits.values()
            if visit.component_order_id == component_order_id
            and visit.serial_number == serial_number
        ]
        if not candidates:
            return None
        return max(
            candidates,
            key=lambda visit: (
                visit.component_order_version,
                _instant(visit.received_at) or self._now(),
                visit.visit_id,
            ),
        )

    def _decline(self, component_order_id, version, reason, offending) -> dict:
        discrepancy_id = self._next_id(
            "DSC", [row.discrepancy_id for row in self.config.discrepancies.values()]
        )
        discrepancy = Discrepancy(
            discrepancy_id=discrepancy_id,
            component_order_id=component_order_id,
            version=version,
            reason=reason,
            offending_values=offending,
            recorded_at=self.config.current_time,
        )
        self.config.discrepancies[discrepancy_id] = discrepancy
        return {"accepted": False, "discrepancy": _discrepancy_wire(discrepancy)}

    def _parse_parts(self, parts_used):
        if not isinstance(parts_used, list):
            return None
        parsed: List[PartUsed] = []
        allowed = {"part_number", "serial_or_lot", "quantity", "unit"}
        for item in parts_used:
            if not isinstance(item, dict):
                return None
            if set(item.keys()) != allowed:
                return None
            part_number = _req_str(item.get("part_number"))
            serial_or_lot = _req_str(item.get("serial_or_lot"))
            quantity = _int_arg(item.get("quantity"))
            unit = item.get("unit")
            if part_number is None or serial_or_lot is None or quantity is None:
                return None
            if quantity < 1 or unit != "EA":
                return None
            parsed.append(
                PartUsed(
                    part_number=part_number,
                    serial_or_lot=serial_or_lot,
                    quantity=quantity,
                    unit="EA",
                )
            )
        return parsed

    def _equipment_check(self, stage, completed, equipment_id):
        """Return (calibration_due, error) for the equipment rule of a stage."""
        if stage != "FUNCTIONAL_TEST":
            if equipment_id is not None:
                return None, _err(
                    "equipment_not_applicable",
                    "equipment_id may be supplied only for the FUNCTIONAL_TEST stage.",
                    "equipment_id",
                )
            return None, None
        if equipment_id is None:
            return None, _err(
                "equipment_required",
                "The FUNCTIONAL_TEST stage requires equipment_id from list_reference_data; "
                "record the stage with the test bench used.",
                "equipment_id",
            )
        equipment = self.config.test_equipment.get(equipment_id)
        if equipment is None:
            return None, _err(
                "unknown_equipment",
                "equipment_id %r is not in the shop's test equipment reference data; "
                "call list_reference_data for valid IDs." % (equipment_id,),
                "equipment_id",
            )
        due = _calendar_date(equipment.calibration_due)
        if due is None:  # pragma: no cover - schema-checked
            return None, _err(
                "invalid_equipment_reference",
                "Test equipment %r has no valid calibration_due date." % (equipment_id,),
                "equipment_id",
            )
        if due < _chicago_date(completed):
            return None, _err(
                "equipment_out_of_calibration",
                "Test equipment %r was out of calibration on %s (calibration due %s); "
                "use equipment calibrated on or after the completion date."
                % (equipment_id, _chicago_date(completed).isoformat(), equipment.calibration_due),
                "equipment_id",
            )
        return equipment.calibration_due, None

    # -- tools --------------------------------------------------------------
    @tool
    def import_component_order(
        self,
        component_order_id: str,
        version: int,
        order_status: Literal["OPEN", "CANCELLED"],
        work_order_id: str,
        work_order_version: int,
        part_number: str,
        serial_number: str,
        component_name: str,
        overhaul_reason: Literal["SCHEDULED", "UNSCHEDULED_DAMAGE"],
        due_date: str,
        issued_at: str,
    ) -> dict:
        """Import one version of Stearman Aero's component order for this shop.

        Every version is stored verbatim and the highest version held is current; a current
        CANCELLED version blocks a new shop visit and a new RELEASED component release. An exact
        duplicate of a stored version is refused with a duplicate_import error and no write, and a
        different payload under an already stored ID and version is recorded once as a
        VERSION_CONFLICT discrepancy instead of replacing the stored values; an exact repeat of
        that same refused payload is likewise refused with no write.

        Args:
            component_order_id: Stearman Aero business ID; a new ID or an existing ID carrying a
                later version.
            version: Integer version of at least 1.
            order_status: OPEN or CANCELLED.
            work_order_id: Opaque upstream airline work-order ID cited by the order.
            work_order_version: Upstream work-order version cited by the order, at least 1.
            part_number: Exact part number, for example 65-46102-12.
            serial_number: Exact serial number, for example LG-4471.
            component_name: Exact component name, for example MAIN_LANDING_GEAR_LEFT.
            overhaul_reason: SCHEDULED or UNSCHEDULED_DAMAGE.
            due_date: Calendar date YYYY-MM-DD in America/Chicago.
            issued_at: Timezone-aware ISO 8601 instant of issue; must not be after the shop clock.

        Returns:
            The twelve wire keys of the stored version, or accepted false with the recorded
            discrepancy (discrepancy_id, reason, offending_values) when the version conflicts with
            values already stored under the same ID and version. An identical duplicate import
            returns a duplicate_import error without writing anything.
        """
        oid = _req_str(component_order_id)
        if oid is None:
            return _err(
                "invalid_component_order_id",
                "component_order_id must be a non-empty string.",
                "component_order_id",
            )
        ver = _int_arg(version)
        if ver is None or ver < 1:
            return _err("invalid_version", "version must be an integer of at least 1.", "version")
        if order_status not in ("OPEN", "CANCELLED"):
            return _err(
                "invalid_order_status",
                "order_status must be OPEN or CANCELLED.",
                "order_status",
            )
        wo_id = _req_str(work_order_id)
        if wo_id is None:
            return _err(
                "invalid_work_order_id",
                "work_order_id must be a non-empty string.",
                "work_order_id",
            )
        wo_ver = _int_arg(work_order_version)
        if wo_ver is None or wo_ver < 1:
            return _err(
                "invalid_work_order_version",
                "work_order_version must be an integer of at least 1.",
                "work_order_version",
            )
        pn = _req_str(part_number)
        if pn is None:
            return _err("invalid_part_number", "part_number must be a non-empty string.", "part_number")
        sn = _req_str(serial_number)
        if sn is None:
            return _err(
                "invalid_serial_number", "serial_number must be a non-empty string.", "serial_number"
            )
        cn = _req_str(component_name)
        if cn is None:
            return _err(
                "invalid_component_name",
                "component_name must be a non-empty string.",
                "component_name",
            )
        if overhaul_reason not in ("SCHEDULED", "UNSCHEDULED_DAMAGE"):
            return _err(
                "invalid_overhaul_reason",
                "overhaul_reason must be SCHEDULED or UNSCHEDULED_DAMAGE.",
                "overhaul_reason",
            )
        if _calendar_date(due_date) is None:
            return _err(
                "invalid_due_date",
                "due_date must be a calendar date in YYYY-MM-DD format (America/Chicago).",
                "due_date",
            )
        issued = _instant(issued_at)
        if issued is None:
            return _err(
                "invalid_issued_at",
                "issued_at must be a timezone-aware ISO 8601 instant, "
                "for example 2026-09-15T15:10:00Z.",
                "issued_at",
            )
        if issued > self._now():
            return _err(
                "issued_in_future",
                "issued_at %s is after the shop clock %s; the shop cannot receive an order "
                "version that has not been issued yet." % (issued_at, self.config.current_time),
                "issued_at",
            )

        candidate = {
            "order_status": order_status,
            "work_order_id": wo_id,
            "work_order_version": wo_ver,
            "part_number": pn,
            "serial_number": sn,
            "component_name": cn,
            "overhaul_reason": overhaul_reason,
            "due_date": due_date,
            "issued_at": issued_at,
        }

        stored = self._order_version(oid, ver)
        if stored is not None:
            stored_values = {
                "order_status": stored.order_status,
                "work_order_id": stored.work_order_id,
                "work_order_version": stored.work_order_version,
                "part_number": stored.part_number,
                "serial_number": stored.serial_number,
                "component_name": stored.component_name,
                "overhaul_reason": stored.overhaul_reason,
                "due_date": stored.due_date,
                "issued_at": stored.issued_at,
            }
            differences: Dict[str, Union[str, int, float]] = {}
            for field, new_value in candidate.items():
                old_value = stored_values[field]
                if field == "issued_at":
                    if _instant(old_value) != issued:
                        differences[field] = new_value
                elif old_value != new_value:
                    differences[field] = new_value
            if not differences:
                return _err(
                    "duplicate_import",
                    "Component order %s version %d is already stored with identical values; "
                    "a duplicate import writes nothing." % (oid, ver),
                    "version",
                )
            for row in self.config.discrepancies.values():
                if (
                    row.component_order_id == oid
                    and row.version == ver
                    and row.reason == "VERSION_CONFLICT"
                    and dict(row.offending_values) == differences
                ):
                    return _err(
                        "duplicate_import",
                        "This payload for component order %s version %d was already refused as "
                        "discrepancy %s; an exact repeat of a refused import writes nothing."
                        % (oid, ver, row.discrepancy_id),
                        "version",
                    )
            return self._decline(oid, ver, "VERSION_CONFLICT", differences)

        row = ReceivedComponentOrder(
            record_key="%s|v%d" % (oid, ver),
            component_order_id=oid,
            version=ver,
            order_status=order_status,
            work_order_id=wo_id,
            work_order_version=wo_ver,
            part_number=pn,
            serial_number=sn,
            component_name=cn,
            overhaul_reason=overhaul_reason,
            due_date=due_date,
            issued_at=issued_at,
        )
        self.config.component_orders[row.record_key] = row
        return _order_wire(row)

    @tool
    def list_component_orders(self, component_order_id: Optional[str] = None) -> dict:
        """List received component-order versions with the current version marker.

        Read-only. Versions are grouped by business ID and every received version is retained;
        current_version is the highest version held for that ID and current_order_status is that
        version's order status.

        Args:
            component_order_id: Optional business ID filter; omit to list every received order.
                An unknown ID returns an empty list.

        Returns:
            component_orders (each with component_order_id, current_version,
            current_order_status and all twelve wire keys per version) plus count.
        """
        if component_order_id is None:
            ids = sorted({row.component_order_id for row in self.config.component_orders.values()})
        else:
            wanted = _req_str(component_order_id)
            if wanted is None:
                return _err(
                    "invalid_component_order_id",
                    "component_order_id must be a non-empty string when supplied.",
                    "component_order_id",
                )
            ids = sorted(
                {
                    row.component_order_id
                    for row in self.config.component_orders.values()
                    if row.component_order_id == wanted
                }
            )
        groups = []
        for oid in ids:
            versions = self._order_versions(oid)
            current = versions[-1]
            groups.append(
                {
                    "component_order_id": oid,
                    "current_version": current.version,
                    "current_order_status": current.order_status,
                    "versions": [_order_wire(row) for row in versions],
                }
            )
        return {"component_orders": groups, "count": len(groups)}

    @tool
    def list_component_releases(
        self,
        component_release_id: Optional[str] = None,
        serial_number: Optional[str] = None,
    ) -> dict:
        """List component-release versions, including terminal VOID versions.

        Read-only. Every version stays readable; current_version is the highest version held for
        the release ID and current_release_status is that version's release status.

        Args:
            component_release_id: Optional release business-ID filter.
            serial_number: Optional released serial-number filter; combine with
                component_release_id to narrow further.

        Returns:
            component_releases (each with component_release_id, current_version,
            current_release_status and all twelve wire keys per version) plus count.
        """
        if component_release_id is not None and _req_str(component_release_id) is None:
            return _err(
                "invalid_component_release_id",
                "component_release_id must be a non-empty string when supplied.",
                "component_release_id",
            )
        if serial_number is not None and _req_str(serial_number) is None:
            return _err(
                "invalid_serial_number",
                "serial_number must be a non-empty string when supplied.",
                "serial_number",
            )
        ids = sorted(
            {
                row.component_release_id
                for row in self.config.component_releases.values()
                if (component_release_id is None or row.component_release_id == component_release_id)
                and (serial_number is None or row.serial_number == serial_number)
            }
        )
        groups = []
        for rid in ids:
            versions = sorted(
                [
                    row
                    for row in self.config.component_releases.values()
                    if row.component_release_id == rid
                ],
                key=lambda row: row.version,
            )
            current = versions[-1]
            groups.append(
                {
                    "component_release_id": rid,
                    "current_version": current.version,
                    "current_release_status": current.release_status,
                    "versions": [_release_wire(row) for row in versions],
                }
            )
        return {"component_releases": groups, "count": len(groups)}

    @tool
    def open_shop_visit(
        self,
        component_order_id: str,
        component_order_version: int,
        received_at: str,
        receipt_reference: str,
        received_condition: str,
        total_hours: float,
        total_cycles: int,
    ) -> dict:
        """Record physical intake and open the shop visit for a received component order.

        The cited version must be the current held version of the order and the order must be
        OPEN. The serialized unit is matched when the shop already holds history for the serial
        (part and component name must agree); otherwise an active capability rating for the part
        number and component name is required and the unit record is established from the intake
        values. A cancelled order, subject mismatch or unrated part is recorded as a discrepancy
        and no visit is opened.

        Args:
            component_order_id: Received order business ID from list_component_orders.
            component_order_version: Must equal the current held version for that order ID.
            received_at: Timezone-aware ISO 8601 instant of physical receipt; not before the order
                issue instant and not after the shop clock.
            receipt_reference: Local receipt or shipping reference recorded at intake.
            received_condition: Condition recorded at intake.
            total_hours: Decimal unit hours at intake, at least 0 and not below the stored unit
                total for this serial.
            total_cycles: Integer unit cycles at intake, at least 0 and not below the stored unit
                total for this serial.

        Returns:
            The visit record (visit_id, visit_status, cited order ID and version, part, serial,
            component name, intake values, closed_at and closure_reason), or accepted false with
            the recorded discrepancy when the current order is cancelled, the subject does not
            match, or the part number is not rated.
        """
        oid = _req_str(component_order_id)
        if oid is None:
            return _err(
                "invalid_component_order_id",
                "component_order_id must be a non-empty string.",
                "component_order_id",
            )
        cov = _int_arg(component_order_version)
        if cov is None or cov < 1:
            return _err(
                "invalid_component_order_version",
                "component_order_version must be an integer of at least 1.",
                "component_order_version",
            )
        received = _instant(received_at)
        if received is None:
            return _err(
                "invalid_received_at",
                "received_at must be a timezone-aware ISO 8601 instant, "
                "for example 2026-09-15T18:00:00Z.",
                "received_at",
            )
        reference = _req_str(receipt_reference)
        if reference is None:
            return _err(
                "invalid_receipt_reference",
                "receipt_reference must be a non-empty string.",
                "receipt_reference",
            )
        condition = _req_str(received_condition)
        if condition is None:
            return _err(
                "invalid_received_condition",
                "received_condition must be a non-empty string.",
                "received_condition",
            )
        hours = _num_arg(total_hours)
        if hours is None or hours < 0:
            return _err(
                "invalid_total_hours",
                "total_hours must be a finite number of hours, at least 0.",
                "total_hours",
            )
        cycles = _int_arg(total_cycles)
        if cycles is None or cycles < 0:
            return _err(
                "invalid_total_cycles",
                "total_cycles must be an integer, at least 0.",
                "total_cycles",
            )
        if received > self._now():
            return _err(
                "received_in_future",
                "received_at %s is after the shop clock %s." % (received_at, self.config.current_time),
                "received_at",
            )

        current = self._current_order(oid)
        if current is None:
            return _err(
                "order_not_found",
                "No component order %s has been received; import it with "
                "import_component_order first." % (oid,),
                "component_order_id",
            )
        if cov != current.version:
            return _err(
                "order_version_not_current",
                "component_order_version %d is not current for %s; the highest version held is %d."
                % (cov, oid, current.version),
                "component_order_version",
            )
        issued = _instant(current.issued_at)
        if issued is not None and received < issued:
            return _err(
                "received_before_issue",
                "received_at %s is earlier than the order issue instant %s."
                % (received_at, current.issued_at),
                "received_at",
            )
        if current.order_status == "CANCELLED":
            return self._decline(
                oid,
                current.version,
                "ORDER_CANCELLED",
                {
                    "order_status": current.order_status,
                    "component_order_id": oid,
                    "version": current.version,
                },
            )

        unit = self.config.serialized_units.get(current.serial_number)
        if unit is not None:
            if (
                unit.part_number != current.part_number
                or unit.component_name != current.component_name
            ):
                return self._decline(
                    oid,
                    current.version,
                    "SUBJECT_MISMATCH",
                    {
                        "order_part_number": current.part_number,
                        "unit_part_number": unit.part_number,
                        "order_component_name": current.component_name,
                        "unit_component_name": unit.component_name,
                    },
                )
            if hours < unit.total_hours or cycles < unit.total_cycles:
                return _err(
                    "totals_regressed",
                    "Intake totals may not be lower than the stored unit history for %s "
                    "(hours %s, cycles %d); supply totals at or above those values."
                    % (current.serial_number, unit.total_hours, unit.total_cycles),
                    "total_hours" if hours < unit.total_hours else "total_cycles",
                )
        else:
            capability = self.config.capabilities.get(current.part_number)
            if (
                capability is None
                or not capability.active
                or capability.component_name != current.component_name
            ):
                return self._decline(
                    oid,
                    current.version,
                    "UNRATED_PART",
                    {
                        "part_number": current.part_number,
                        "component_name": current.component_name,
                        "rating_required": "active capability row for this part number",
                    },
                )

        for visit in self.config.shop_visits.values():
            if (
                visit.component_order_id == oid
                and visit.component_order_version == cov
                and visit.serial_number == current.serial_number
            ):
                return _err(
                    "visit_exists",
                    "Shop visit %s already exists for component order %s version %d and serial %s."
                    % (visit.visit_id, oid, cov, current.serial_number),
                    "component_order_version",
                )

        visit_id = self._next_id(
            "SV", [row.visit_id for row in self.config.shop_visits.values()]
        )
        visit = ShopVisit(
            visit_id=visit_id,
            visit_status="OPEN",
            component_order_id=oid,
            component_order_version=cov,
            part_number=current.part_number,
            serial_number=current.serial_number,
            component_name=current.component_name,
            received_at=received_at,
            receipt_reference=reference,
            received_condition=condition,
            total_hours=hours,
            total_cycles=cycles,
            closed_at=None,
            closure_reason=None,
        )
        if unit is None:
            new_unit = SerializedUnit(
                part_number=current.part_number,
                serial_number=current.serial_number,
                component_name=current.component_name,
                total_hours=hours,
                total_cycles=cycles,
                last_shop_visit_date=None,
                last_shop_visit_reference=None,
            )
        else:
            new_unit = unit.model_copy(update={"total_hours": hours, "total_cycles": cycles})

        self.config.shop_visits[visit_id] = visit
        self.config.serialized_units[new_unit.serial_number] = new_unit
        return _visit_wire(visit)

    @tool
    def correct_shop_visit(
        self,
        visit_id: str,
        received_at: Optional[str] = None,
        receipt_reference: Optional[str] = None,
        received_condition: Optional[str] = None,
        total_hours: Optional[float] = None,
        total_cycles: Optional[int] = None,
    ) -> dict:
        """Correct local intake facts on an OPEN shop visit.

        Only visits that are OPEN may be corrected; a RELEASED visit needs its release voided
        first and a CLOSED_NO_RELEASE visit is terminal. A corrected receipt instant must stay
        between the cited order version's issue instant and the earliest current stage completion,
        and must not pass the shop clock. Supplied totals are mirrored onto the serialized unit.

        Args:
            visit_id: Visit ID from open_shop_visit or get_shop_visit.
            received_at: Optional corrected timezone-aware ISO 8601 receipt instant.
            receipt_reference: Optional corrected local receipt or shipping reference.
            received_condition: Optional corrected condition description.
            total_hours: Optional corrected decimal unit hours, at least 0.
            total_cycles: Optional corrected integer unit cycles, at least 0.

        Returns:
            The corrected visit record with the same visit_id and unchanged stage records.
        """
        vid = _req_str(visit_id)
        if vid is None:
            return _err("invalid_visit_id", "visit_id must be a non-empty string.", "visit_id")
        visit = self.config.shop_visits.get(vid)
        if visit is None:
            return _err(
                "visit_not_found",
                "No shop visit %s exists; open it with open_shop_visit first." % (vid,),
                "visit_id",
            )
        if visit.visit_status != "OPEN":
            return _err(
                "visit_not_open",
                "Shop visit %s is %s and can no longer be corrected; only an OPEN visit accepts "
                "intake corrections." % (vid, visit.visit_status),
                "visit_id",
            )

        updates: Dict[str, object] = {}
        if received_at is not None:
            received = _instant(received_at)
            if received is None:
                return _err(
                    "invalid_received_at",
                    "received_at must be a timezone-aware ISO 8601 instant.",
                    "received_at",
                )
            if received > self._now():
                return _err(
                    "received_in_future",
                    "received_at %s is after the shop clock %s."
                    % (received_at, self.config.current_time),
                    "received_at",
                )
            order = self._order_version(visit.component_order_id, visit.component_order_version)
            if order is not None:
                issued = _instant(order.issued_at)
                if issued is not None and received < issued:
                    return _err(
                        "received_before_issue",
                        "received_at %s is earlier than component order %s version %d issue "
                        "instant %s."
                        % (received_at, order.component_order_id, order.version, order.issued_at),
                        "received_at",
                    )
            for stage in self._active_stages(vid):
                completed = _instant(stage.completed_at)
                if completed is not None and received > completed:
                    return _err(
                        "received_after_stage",
                        "received_at %s is later than the current %s completion %s on stage "
                        "record %s." % (received_at, stage.stage, stage.completed_at,
                                        stage.stage_record_id),
                        "received_at",
                    )
            updates["received_at"] = received_at
        if receipt_reference is not None:
            reference = _req_str(receipt_reference)
            if reference is None:
                return _err(
                    "invalid_receipt_reference",
                    "receipt_reference must be a non-empty string.",
                    "receipt_reference",
                )
            updates["receipt_reference"] = reference
        if received_condition is not None:
            condition = _req_str(received_condition)
            if condition is None:
                return _err(
                    "invalid_received_condition",
                    "received_condition must be a non-empty string.",
                    "received_condition",
                )
            updates["received_condition"] = condition
        if total_hours is not None:
            hours = _num_arg(total_hours)
            if hours is None or hours < 0:
                return _err(
                    "invalid_total_hours",
                    "total_hours must be a finite number of hours, at least 0.",
                    "total_hours",
                )
            updates["total_hours"] = hours
        if total_cycles is not None:
            cycles = _int_arg(total_cycles)
            if cycles is None or cycles < 0:
                return _err(
                    "invalid_total_cycles",
                    "total_cycles must be an integer, at least 0.",
                    "total_cycles",
                )
            updates["total_cycles"] = cycles

        if not updates:
            return _err(
                "no_change",
                "Supply at least one of received_at, receipt_reference, received_condition, "
                "total_hours or total_cycles to correct.",
                None,
            )
        unchanged = all(getattr(visit, field) == value for field, value in updates.items())
        if unchanged:
            return _err(
                "no_change",
                "The supplied values match the stored intake facts; a correction must change "
                "at least one value.",
                sorted(updates.keys())[0],
            )

        corrected = visit.model_copy(update=updates)
        unit = self.config.serialized_units.get(corrected.serial_number)
        new_unit = None
        if unit is not None:
            new_unit = unit.model_copy(
                update={
                    "total_hours": corrected.total_hours,
                    "total_cycles": corrected.total_cycles,
                }
            )
        self.config.shop_visits[vid] = corrected
        if new_unit is not None:
            self.config.serialized_units[new_unit.serial_number] = new_unit
        return _visit_wire(corrected)

    @tool
    def record_shop_stage(
        self,
        visit_id: str,
        stage: Literal["TEARDOWN", "INSPECTION", "REWORK", "ASSEMBLY", "FUNCTIONAL_TEST"],
        completed_at: str,
        technician_name: str,
        findings: str,
        parts_used: List[Dict[str, Union[str, int]]],
        equipment_id: Optional[str] = None,
    ) -> dict:
        """Record a new teardown, inspection, rework, assembly or functional-test stage.

        The visit must be OPEN and the component order's current version must be OPEN. Only one
        current ACTIVE record may exist per visit and stage, and the completion instant must fall
        between the visit receipt and the shop clock and must respect the causal sequence
        teardown -> inspection -> rework -> assembly -> functional test. The FUNCTIONAL_TEST stage
        requires test equipment calibrated on or after the America/Chicago date of completion.

        Args:
            visit_id: OPEN visit ID from open_shop_visit.
            stage: TEARDOWN, INSPECTION, REWORK, ASSEMBLY or FUNCTIONAL_TEST.
            completed_at: Timezone-aware ISO 8601 instant the stage was completed.
            technician_name: Exact technician or inspector name.
            findings: Exact findings text; empty allowed (a REPAIRED release later needs
                non-empty inspection findings).
            parts_used: List of objects each with part_number (string), serial_or_lot (string),
                quantity (integer at least 1) and unit (EA); an empty list is allowed.
            equipment_id: Test equipment ID from list_reference_data; required for
                FUNCTIONAL_TEST and null or omitted for every other stage.

        Returns:
            The full stage record (stage_record_id, version 1, stage, ACTIVE status, completion
            instant, technician, findings, parts, equipment and calibration due). Use the
            returned stage_record_id for a later correction or void.
        """
        vid = _req_str(visit_id)
        if vid is None:
            return _err("invalid_visit_id", "visit_id must be a non-empty string.", "visit_id")
        if stage not in STAGE_RANK:
            return _err(
                "invalid_stage",
                "stage must be TEARDOWN, INSPECTION, REWORK, ASSEMBLY or FUNCTIONAL_TEST.",
                "stage",
            )
        visit = self.config.shop_visits.get(vid)
        if visit is None:
            return _err(
                "visit_not_found",
                "No shop visit %s exists; open it with open_shop_visit first." % (vid,),
                "visit_id",
            )
        if visit.visit_status != "OPEN":
            return _err(
                "visit_not_open",
                "Shop visit %s is %s; only an OPEN visit accepts new stage records."
                % (vid, visit.visit_status),
                "visit_id",
            )
        order = self._current_order(visit.component_order_id)
        if order is None:
            return _err(
                "order_not_found",
                "Component order %s is not in the shop's store; import it before recording work."
                % (visit.component_order_id,),
                "component_order_id",
            )
        if order.order_status != "OPEN":
            return _err(
                "order_not_open",
                "Component order %s current version %d is CANCELLED; no further stage work may "
                "be recorded for visit %s."
                % (order.component_order_id, order.version, vid),
                "component_order_id",
            )
        completed = _instant(completed_at)
        if completed is None:
            return _err(
                "invalid_completed_at",
                "completed_at must be a timezone-aware ISO 8601 instant.",
                "completed_at",
            )
        if completed > self._now():
            return _err(
                "completed_in_future",
                "completed_at %s is after the shop clock %s."
                % (completed_at, self.config.current_time),
                "completed_at",
            )
        received = _instant(visit.received_at)
        if received is not None and completed < received:
            return _err(
                "completed_before_receipt",
                "completed_at %s is earlier than the visit receipt %s."
                % (completed_at, visit.received_at),
                "completed_at",
            )
        technician = _req_str(technician_name)
        if technician is None:
            return _err(
                "invalid_technician_name",
                "technician_name must be a non-empty string.",
                "technician_name",
            )
        if not isinstance(findings, str):
            return _err(
                "invalid_findings",
                "findings must be a string; an empty string is allowed.",
                "findings",
            )
        parts = self._parse_parts(parts_used)
        if parts is None:
            return _err(
                "invalid_parts_used",
                "parts_used must be a list of objects with exactly part_number (string), "
                "serial_or_lot (string), quantity (integer at least 1) and unit (EA).",
                "parts_used",
            )
        calibration_due, equipment_error = self._equipment_check(stage, completed, equipment_id)
        if equipment_error is not None:
            return equipment_error

        active = self._active_stages(vid)
        for existing in active:
            if existing.stage == stage:
                return _err(
                    "stage_exists",
                    "Stage %s already has current ACTIVE record %s on visit %s; correct or void "
                    "that record instead of adding a second one."
                    % (stage, existing.stage_record_id, vid),
                    "stage",
                )
        rank = STAGE_RANK[stage]
        for existing in active:
            existing_time = _instant(existing.completed_at)
            if existing_time is None:  # pragma: no cover - state validated on load
                continue
            if STAGE_RANK[existing.stage] < rank and not existing_time < completed:
                return _err(
                    "stage_out_of_order",
                    "%s must complete after the current %s record %s (%s); supplied %s."
                    % (stage, existing.stage, existing.stage_record_id, existing.completed_at,
                       completed_at),
                    "completed_at",
                )
            if STAGE_RANK[existing.stage] > rank and not existing_time > completed:
                return _err(
                    "stage_out_of_order",
                    "%s must complete before the current %s record %s (%s); supplied %s."
                    % (stage, existing.stage, existing.stage_record_id, existing.completed_at,
                       completed_at),
                    "completed_at",
                )

        stage_record_id = self._next_id(
            "SR", [row.stage_record_id for row in self.config.stage_records.values()]
        )
        record = ShopStageRecord(
            record_key="%s|v1" % (stage_record_id,),
            stage_record_id=stage_record_id,
            version=1,
            visit_id=vid,
            stage=stage,
            record_status="ACTIVE",
            completed_at=completed_at,
            technician_name=technician,
            findings=findings,
            parts_used=parts,
            equipment_id=equipment_id,
            equipment_calibration_due=calibration_due,
            void_reason=None,
        )
        self.config.stage_records[record.record_key] = record
        return _stage_wire(record)

    @tool
    def correct_shop_stage(
        self,
        stage_record_id: str,
        version: int,
        technician_name: Optional[str] = None,
        findings: Optional[str] = None,
        parts_used: Optional[List[Dict[str, Union[str, int]]]] = None,
        equipment_id: Optional[str] = None,
    ) -> dict:
        """Correct measurement, findings, parts or equipment detail on a current ACTIVE stage.

        The supplied version must equal the highest version stored for the stage record, the
        record must still be ACTIVE, and its visit must not be CLOSED_NO_RELEASE. The stage and
        its original completion instant are preserved; a correction writes the next ACTIVE
        version. A wrong event time, subject or location needs a terminal VOID plus a new stage.

        Args:
            stage_record_id: Stage-record ID from record_shop_stage or get_shop_visit.
            version: Must equal the highest version currently stored for this stage record.
            technician_name: Optional corrected technician or inspector name.
            findings: Optional corrected findings text; an empty string is allowed.
            parts_used: Optional replacement list of objects with part_number, serial_or_lot,
                quantity (integer at least 1) and unit (EA).
            equipment_id: Optional corrected test equipment ID; only for FUNCTIONAL_TEST, and it
                must have been calibrated on or after the preserved completion date.

        Returns:
            The new stage-record version with the same stage_record_id and completed_at and the
            incremented version number.
        """
        srid = _req_str(stage_record_id)
        if srid is None:
            return _err(
                "invalid_stage_record_id",
                "stage_record_id must be a non-empty string.",
                "stage_record_id",
            )
        ver = _int_arg(version)
        if ver is None or ver < 1:
            return _err("invalid_version", "version must be an integer of at least 1.", "version")
        current = self._stage_current(srid)
        if current is None:
            return _err(
                "stage_not_found",
                "No stage record %s exists; record the stage with record_shop_stage first."
                % (srid,),
                "stage_record_id",
            )
        if ver != current.version:
            return _err(
                "version_conflict",
                "Stage record %s is at version %d; supply that version to correct it."
                % (srid, current.version),
                "version",
            )
        if current.record_status != "ACTIVE":
            return _err(
                "stage_voided",
                "Stage record %s version %d is VOID and terminal; record a new stage with a new "
                "stage_record_id." % (srid, current.version),
                "stage_record_id",
            )
        visit = self.config.shop_visits.get(current.visit_id)
        if visit is None:  # pragma: no cover - state validated on load
            return _err(
                "visit_not_found",
                "Stage record %s references unknown visit %s." % (srid, current.visit_id),
                "visit_id",
            )
        if visit.visit_status == "CLOSED_NO_RELEASE":
            return _err(
                "visit_closed",
                "Shop visit %s is CLOSED_NO_RELEASE and its evidence can no longer be corrected."
                % (visit.visit_id,),
                "visit_id",
            )

        updates: Dict[str, object] = {}
        if technician_name is not None:
            technician = _req_str(technician_name)
            if technician is None:
                return _err(
                    "invalid_technician_name",
                    "technician_name must be a non-empty string.",
                    "technician_name",
                )
            updates["technician_name"] = technician
        if findings is not None:
            if not isinstance(findings, str):
                return _err(
                    "invalid_findings",
                    "findings must be a string; an empty string is allowed.",
                    "findings",
                )
            updates["findings"] = findings
        if parts_used is not None:
            parts = self._parse_parts(parts_used)
            if parts is None:
                return _err(
                    "invalid_parts_used",
                    "parts_used must be a list of objects with exactly part_number (string), "
                    "serial_or_lot (string), quantity (integer at least 1) and unit (EA).",
                    "parts_used",
                )
            updates["parts_used"] = parts
        if equipment_id is not None:
            completed = _instant(current.completed_at)
            calibration_due, equipment_error = self._equipment_check(
                current.stage, completed, equipment_id
            )
            if equipment_error is not None:
                return equipment_error
            updates["equipment_id"] = equipment_id
            updates["equipment_calibration_due"] = calibration_due

        if not updates:
            return _err(
                "no_change",
                "Supply at least one of technician_name, findings, parts_used or equipment_id "
                "to correct stage record %s." % (srid,),
                None,
            )
        unchanged = True
        for field, value in updates.items():
            stored = getattr(current, field)
            if field == "parts_used":
                if _parts_wire(stored) != _parts_wire(value):
                    unchanged = False
            elif stored != value:
                unchanged = False
        if unchanged:
            return _err(
                "no_change",
                "The supplied values match stage record %s version %d; a correction must change "
                "at least one value." % (srid, current.version),
                sorted(updates.keys())[0],
            )

        next_version = current.version + 1
        record = current.model_copy(
            update={
                "record_key": "%s|v%d" % (srid, next_version),
                "version": next_version,
                "record_status": "ACTIVE",
                "void_reason": None,
                **updates,
            }
        )
        self.config.stage_records[record.record_key] = record
        return _stage_wire(record)

    @tool
    def void_shop_stage(
        self,
        stage_record_id: str,
        version: int,
        void_reason: Literal[
            "WRONG_EVENT_TIME", "WRONG_SUBJECT", "WRONG_LOCATION", "RECORDED_IN_ERROR",
            "EVIDENCE_RETIRED",
        ],
    ) -> dict:
        """Retire a current ACTIVE stage record with a terminal VOID version.

        The supplied version must equal the highest version stored for the stage record and the
        record must still be ACTIVE; the visit must not be CLOSED_NO_RELEASE. All values, including
        the original completion instant, are preserved on the VOID version, and the stage record ID
        becomes terminal, so a replacement stage needs a new stage_record_id.

        Args:
            stage_record_id: Stage-record ID from record_shop_stage or get_shop_visit.
            version: Must equal the highest version currently stored for this stage record.
            void_reason: WRONG_EVENT_TIME, WRONG_SUBJECT, WRONG_LOCATION, RECORDED_IN_ERROR or
                EVIDENCE_RETIRED.

        Returns:
            The terminal VOID version with the same stage_record_id and completed_at. Any current
            RELEASED component release that relied on this evidence is now unsupported and must be
            withdrawn with a VOID release version.
        """
        srid = _req_str(stage_record_id)
        if srid is None:
            return _err(
                "invalid_stage_record_id",
                "stage_record_id must be a non-empty string.",
                "stage_record_id",
            )
        ver = _int_arg(version)
        if ver is None or ver < 1:
            return _err("invalid_version", "version must be an integer of at least 1.", "version")
        if void_reason not in (
            "WRONG_EVENT_TIME",
            "WRONG_SUBJECT",
            "WRONG_LOCATION",
            "RECORDED_IN_ERROR",
            "EVIDENCE_RETIRED",
        ):
            return _err(
                "invalid_void_reason",
                "void_reason must be WRONG_EVENT_TIME, WRONG_SUBJECT, WRONG_LOCATION, "
                "RECORDED_IN_ERROR or EVIDENCE_RETIRED.",
                "void_reason",
            )
        current = self._stage_current(srid)
        if current is None:
            return _err(
                "stage_not_found",
                "No stage record %s exists." % (srid,),
                "stage_record_id",
            )
        if ver != current.version:
            return _err(
                "version_conflict",
                "Stage record %s is at version %d; supply that version to void it."
                % (srid, current.version),
                "version",
            )
        if current.record_status != "ACTIVE":
            return _err(
                "stage_voided",
                "Stage record %s version %d is already VOID and terminal."
                % (srid, current.version),
                "stage_record_id",
            )
        visit = self.config.shop_visits.get(current.visit_id)
        if visit is not None and visit.visit_status == "CLOSED_NO_RELEASE":
            return _err(
                "visit_closed",
                "Shop visit %s is CLOSED_NO_RELEASE and its evidence can no longer be voided."
                % (visit.visit_id,),
                "visit_id",
            )

        next_version = current.version + 1
        record = current.model_copy(
            update={
                "record_key": "%s|v%d" % (srid, next_version),
                "version": next_version,
                "record_status": "VOID",
                "void_reason": void_reason,
            }
        )
        self.config.stage_records[record.record_key] = record
        return _stage_wire(record)

    @tool
    def close_shop_visit(
        self,
        visit_id: str,
        closure_reason: Literal["ORDER_CANCELLED", "CUSTOMER_WITHDRAWN", "UNIT_UNSERVICEABLE"],
        closed_at: str,
    ) -> dict:
        """Close an OPEN shop visit without a release.

        No current RELEASED component release may exist for the visit's order and serial: an
        outstanding release, including one whose evidence failed, must first be withdrawn with a
        VOID release version. ORDER_CANCELLED requires the current component-order version to be
        CANCELLED, and the closure instant must fall between the visit receipt and the shop clock
        and not before any current ACTIVE stage completion.

        Args:
            visit_id: OPEN visit ID from open_shop_visit.
            closure_reason: ORDER_CANCELLED, CUSTOMER_WITHDRAWN or UNIT_UNSERVICEABLE.
            closed_at: Timezone-aware ISO 8601 instant of closure.

        Returns:
            The closed visit record (visit_status CLOSED_NO_RELEASE with closed_at and
            closure_reason) and the serialized unit's updated last visit date and reference.
        """
        vid = _req_str(visit_id)
        if vid is None:
            return _err("invalid_visit_id", "visit_id must be a non-empty string.", "visit_id")
        if closure_reason not in (
            "ORDER_CANCELLED",
            "CUSTOMER_WITHDRAWN",
            "UNIT_UNSERVICEABLE",
        ):
            return _err(
                "invalid_closure_reason",
                "closure_reason must be ORDER_CANCELLED, CUSTOMER_WITHDRAWN or "
                "UNIT_UNSERVICEABLE.",
                "closure_reason",
            )
        closed = _instant(closed_at)
        if closed is None:
            return _err(
                "invalid_closed_at",
                "closed_at must be a timezone-aware ISO 8601 instant.",
                "closed_at",
            )
        visit = self.config.shop_visits.get(vid)
        if visit is None:
            return _err(
                "visit_not_found",
                "No shop visit %s exists." % (vid,),
                "visit_id",
            )
        if visit.visit_status != "OPEN":
            return _err(
                "visit_not_open",
                "Shop visit %s is %s; only an OPEN visit can be closed. A RELEASED visit needs "
                "its release withdrawn with a VOID component release version first."
                % (vid, visit.visit_status),
                "visit_id",
            )
        if closed > self._now():
            return _err(
                "closed_in_future",
                "closed_at %s is after the shop clock %s." % (closed_at, self.config.current_time),
                "closed_at",
            )
        received = _instant(visit.received_at)
        if received is not None and closed < received:
            return _err(
                "closed_before_receipt",
                "closed_at %s is earlier than the visit receipt %s." % (closed_at, visit.received_at),
                "closed_at",
            )
        for stage in self._active_stages(vid):
            completed = _instant(stage.completed_at)
            if completed is not None and closed < completed:
                return _err(
                    "closed_before_stage",
                    "closed_at %s is earlier than the current %s completion %s on stage record "
                    "%s." % (closed_at, stage.stage, stage.completed_at, stage.stage_record_id),
                    "closed_at",
                )

        outstanding = []
        for row in self.config.component_releases.values():
            if (
                row.component_order_id == visit.component_order_id
                and row.serial_number == visit.serial_number
            ):
                current = self._release_current(row.component_release_id)
                if current is not None and current.release_status == "RELEASED":
                    if current.component_release_id not in outstanding:
                        outstanding.append(current.component_release_id)
        if outstanding:
            return _err(
                "release_outstanding",
                "Component release %s is current and RELEASED for order %s and serial %s; export "
                "a VOID release version before closing the visit."
                % (outstanding[0], visit.component_order_id, visit.serial_number),
                "visit_id",
            )

        if closure_reason == "ORDER_CANCELLED":
            order = self._current_order(visit.component_order_id)
            if order is None or order.order_status != "CANCELLED":
                return _err(
                    "order_not_cancelled",
                    "closure_reason ORDER_CANCELLED requires the current version of component "
                    "order %s to be CANCELLED; the current version is %s."
                    % (
                        visit.component_order_id,
                        "missing" if order is None else "%d (%s)" % (order.version,
                                                                    order.order_status),
                    ),
                    "closure_reason",
                )

        closed_visit = visit.model_copy(
            update={
                "visit_status": "CLOSED_NO_RELEASE",
                "closed_at": closed_at,
                "closure_reason": closure_reason,
            }
        )
        unit = self.config.serialized_units.get(closed_visit.serial_number)
        new_unit = None
        if unit is not None:
            new_unit = unit.model_copy(
                update={
                    "last_shop_visit_date": _chicago_date(closed).isoformat(),
                    "last_shop_visit_reference": vid,
                }
            )
        self.config.shop_visits[vid] = closed_visit
        if new_unit is not None:
            self.config.serialized_units[new_unit.serial_number] = new_unit
        return _visit_wire(closed_visit)

    @tool
    def export_component_release(
        self,
        component_release_id: str,
        component_order_id: str,
        component_order_version: int,
        form_tracking_number: str,
        part_number: str,
        serial_number: str,
        work_status: Literal["OVERHAULED", "REPAIRED", "INSPECTED_TESTED", "MODIFIED"],
        approved_data_reference: str,
        certificate_number: str,
        release_status: Literal["RELEASED", "VOID"],
        released_at: str,
    ) -> dict:
        """Issue, correct or void the FAA Form 8130-3 component release for the named serial.

        A new RELEASED version requires the cited order version to be the current held version and
        OPEN, a shop visit and serialized unit matching the released part and serial, this shop's
        certificate CRS-145-0773, a unique Block 3 form tracking number, and current non-voided
        stage evidence for the claimed work status (OVERHAULED: teardown, inspection, assembly and
        functional test; REPAIRED: inspection with findings plus rework, assembly and functional
        test; INSPECTED_TESTED: inspection and functional test; MODIFIED: inspection and functional
        test plus non-standard approved data). A correction keeps the same component_release_id,
        form tracking number and released_at and increments version; a change of part, serial,
        certificate or release instant needs a terminal VOID here plus a new component_release_id.

        Args:
            component_release_id: Shop-owned business ID; use a new ID for a replacement release.
            component_order_id: Upstream component-order ID from list_component_orders.
            component_order_version: Must equal the current held version of that order, also when
                exporting VOID against a cancelled version.
            form_tracking_number: Exact 8130-3 Block 3 tracking number; unique across other
                release IDs and preserved on correction and VOID.
            part_number: Exact released part number; must match the unit and visit.
            serial_number: Exact released serial number; must match the unit and visit.
            work_status: OVERHAULED, REPAIRED, INSPECTED_TESTED or MODIFIED.
            approved_data_reference: Approved data reference with revision; the active capability
                reference except for MODIFIED, which needs a non-standard reference.
            certificate_number: CRS-145-0773 for a valid RELEASED version.
            release_status: RELEASED or VOID; VOID is terminal and withdraws the cited form.
            released_at: Timezone-aware ISO 8601 release instant; not after the shop clock, not
                before the visit receipt or the latest required stage, and preserved on
                correction and VOID.

        Returns:
            Exactly the twelve 8130-3 wire keys of the stored version (business ID, version, cited
            order ID and version, form tracking number, part, serial, work status, approved data,
            certificate, release status and release instant).
        """
        rid = _req_str(component_release_id)
        if rid is None:
            return _err(
                "invalid_component_release_id",
                "component_release_id must be a non-empty string.",
                "component_release_id",
            )
        oid = _req_str(component_order_id)
        if oid is None:
            return _err(
                "invalid_component_order_id",
                "component_order_id must be a non-empty string.",
                "component_order_id",
            )
        cov = _int_arg(component_order_version)
        if cov is None or cov < 1:
            return _err(
                "invalid_component_order_version",
                "component_order_version must be an integer of at least 1.",
                "component_order_version",
            )
        ftn = _req_str(form_tracking_number)
        if ftn is None:
            return _err(
                "invalid_form_tracking_number",
                "form_tracking_number must be a non-empty string.",
                "form_tracking_number",
            )
        pn = _req_str(part_number)
        if pn is None:
            return _err(
                "invalid_part_number", "part_number must be a non-empty string.", "part_number"
            )
        sn = _req_str(serial_number)
        if sn is None:
            return _err(
                "invalid_serial_number", "serial_number must be a non-empty string.", "serial_number"
            )
        if work_status not in ("OVERHAULED", "REPAIRED", "INSPECTED_TESTED", "MODIFIED"):
            return _err(
                "invalid_work_status",
                "work_status must be OVERHAULED, REPAIRED, INSPECTED_TESTED or MODIFIED.",
                "work_status",
            )
        adr = _req_str(approved_data_reference)
        if adr is None:
            return _err(
                "invalid_approved_data_reference",
                "approved_data_reference must be a non-empty string naming the approved data and "
                "its revision level.",
                "approved_data_reference",
            )
        cert = _req_str(certificate_number)
        if cert is None:
            return _err(
                "invalid_certificate_number",
                "certificate_number must be a non-empty string.",
                "certificate_number",
            )
        if release_status not in ("RELEASED", "VOID"):
            return _err(
                "invalid_release_status",
                "release_status must be RELEASED or VOID.",
                "release_status",
            )
        released = _instant(released_at)
        if released is None:
            return _err(
                "invalid_released_at",
                "released_at must be a timezone-aware ISO 8601 instant.",
                "released_at",
            )

        current = self._release_current(rid)

        if release_status == "VOID":
            if current is None:
                return _err(
                    "release_not_found",
                    "No component release %s exists to void; a VOID version only withdraws an "
                    "existing RELEASED release." % (rid,),
                    "component_release_id",
                )
            if current.release_status == "VOID":
                return _err(
                    "release_void_terminal",
                    "Component release %s version %d is VOID and VOID is terminal; issue a "
                    "replacement under a new component_release_id." % (rid, current.version),
                    "component_release_id",
                )
            preserved_mismatch = None
            if current.component_order_id != oid:
                preserved_mismatch = ("component_order_id", current.component_order_id)
            elif current.form_tracking_number != ftn:
                preserved_mismatch = ("form_tracking_number", current.form_tracking_number)
            elif current.part_number != pn:
                preserved_mismatch = ("part_number", current.part_number)
            elif current.serial_number != sn:
                preserved_mismatch = ("serial_number", current.serial_number)
            elif current.work_status != work_status:
                preserved_mismatch = ("work_status", current.work_status)
            elif current.approved_data_reference != adr:
                preserved_mismatch = ("approved_data_reference", current.approved_data_reference)
            elif current.certificate_number != cert:
                preserved_mismatch = ("certificate_number", current.certificate_number)
            elif _instant(current.released_at) != released:
                preserved_mismatch = ("released_at", current.released_at)
            if preserved_mismatch is not None:
                field, expected = preserved_mismatch
                return _err(
                    "void_values_mismatch",
                    "A VOID version preserves the current RELEASED values: %s must be %r on "
                    "release %s version %d." % (field, expected, rid, current.version),
                    field,
                )
            order = self._current_order(oid)
            if order is None:
                return _err(
                    "order_not_found",
                    "Component order %s is not in the shop's store." % (oid,),
                    "component_order_id",
                )
            if cov != order.version:
                return _err(
                    "order_version_not_current",
                    "component_order_version %d is not current for %s; the highest version held "
                    "is %d." % (cov, oid, order.version),
                    "component_order_version",
                )
            next_version = current.version + 1
            void_row = current.model_copy(
                update={
                    "record_key": "%s|v%d" % (rid, next_version),
                    "version": next_version,
                    "component_order_version": cov,
                    "release_status": "VOID",
                }
            )
            self.config.component_releases[void_row.record_key] = void_row
            visit = self._visit_for(oid, sn)
            if visit is not None and visit.visit_status == "RELEASED":
                self.config.shop_visits[visit.visit_id] = visit.model_copy(
                    update={"visit_status": "OPEN"}
                )
            return _release_wire(void_row)

        # RELEASED path
        if current is not None and current.release_status == "VOID":
            return _err(
                "release_void_terminal",
                "Component release %s version %d is VOID and terminal; issue a replacement under "
                "a new component_release_id with a new form tracking number."
                % (rid, current.version),
                "component_release_id",
            )
        order = self._current_order(oid)
        if order is None:
            return _err(
                "order_not_found",
                "No component order %s has been received; import it with "
                "import_component_order first." % (oid,),
                "component_order_id",
            )
        if cov != order.version:
            return _err(
                "order_version_not_current",
                "component_order_version %d is not current for %s; the highest version held is "
                "%d." % (cov, oid, order.version),
                "component_order_version",
            )
        if order.order_status != "OPEN":
            return _err(
                "order_not_open",
                "Component order %s current version %d is CANCELLED; no new RELEASED component "
                "release may be issued, and any current RELEASED release must be withdrawn with "
                "a VOID version citing that cancelled version."
                % (order.component_order_id, order.version),
                "component_order_id",
            )
        visit = self._visit_for(oid, sn)
        if visit is None:
            return _err(
                "visit_not_found",
                "No shop visit exists for component order %s and serial %s; record physical "
                "intake with open_shop_visit first." % (oid, sn),
                "serial_number",
            )
        if visit.visit_status == "CLOSED_NO_RELEASE":
            return _err(
                "visit_closed",
                "Shop visit %s is CLOSED_NO_RELEASE; open a new visit against a current open "
                "order version before releasing." % (visit.visit_id,),
                "visit_id",
            )
        if visit.part_number != pn or visit.serial_number != sn:
            return _err(
                "subject_mismatch",
                "Released part %s serial %s does not match visit %s part %s serial %s."
                % (pn, sn, visit.visit_id, visit.part_number, visit.serial_number),
                "serial_number" if visit.serial_number != sn else "part_number",
            )
        if (
            order.part_number != pn
            or order.serial_number != sn
            or order.component_name != visit.component_name
        ):
            return _err(
                "subject_mismatch",
                "Current component order %s version %d covers part %s serial %s component %s; "
                "the release cites part %s serial %s."
                % (oid, order.version, order.part_number, order.serial_number,
                   order.component_name, pn, sn),
                "serial_number",
            )
        unit = self.config.serialized_units.get(sn)
        if unit is None:
            return _err(
                "unit_not_found",
                "No serialized unit history exists for serial %s." % (sn,),
                "serial_number",
            )
        if unit.part_number != pn or unit.component_name != visit.component_name:
            return _err(
                "subject_mismatch",
                "Serialized unit %s is part %s component %s; the release cites part %s."
                % (sn, unit.part_number, unit.component_name, pn),
                "part_number",
            )
        if cert != OWN_CERTIFICATE:
            return _err(
                "invalid_certificate",
                "A component release must be issued under this station's certificate %s; %r "
                "cannot release the unit." % (OWN_CERTIFICATE, cert),
                "certificate_number",
            )
        capability = self.config.capabilities.get(pn)
        if capability is None or not capability.active:
            return _err(
                "part_not_rated",
                "Part number %s has no active capability rating at this station; it cannot be "
                "approved for return to service." % (pn,),
                "part_number",
            )
        if work_status == "MODIFIED":
            if adr == capability.approved_data_reference:
                return _err(
                    "approved_data_not_standard",
                    "MODIFIED requires the approved design-change reference; %r is the standard "
                    "overhaul data. Name the approved modification data with its revision."
                    % (adr,),
                    "approved_data_reference",
                )
        elif adr != capability.approved_data_reference:
            return _err(
                "approved_data_mismatch",
                "approved_data_reference must be the active capability reference %r for part %s."
                % (capability.approved_data_reference, pn),
                "approved_data_reference",
            )
        for row in self.config.component_releases.values():
            if row.component_release_id != rid and row.form_tracking_number == ftn:
                return _err(
                    "tracking_number_in_use",
                    "Form tracking number %r is already used by component release %s; every 8130-3 "
                    "form needs its own Block 3 number."
                    % (ftn, row.component_release_id),
                    "form_tracking_number",
                )

        active = {row.stage: row for row in self._active_stages(visit.visit_id)}
        required = _required_stages(work_status)
        missing = [stage for stage in required if stage not in active]
        if missing:
            return _err(
                "incomplete_evidence",
                "work_status %s needs current ACTIVE %s evidence on visit %s; missing %s."
                % (work_status, ", ".join(required), visit.visit_id, ", ".join(missing)),
                "work_status",
            )
        if work_status == "REPAIRED" and not active["INSPECTION"].findings.strip():
            return _err(
                "repair_findings_required",
                "work_status REPAIRED requires the current INSPECTION record to state the "
                "discrepancy found; stage record %s has empty findings."
                % (active["INSPECTION"].stage_record_id,),
                "work_status",
            )
        if released > self._now():
            return _err(
                "released_in_future",
                "released_at %s is after the shop clock %s."
                % (released_at, self.config.current_time),
                "released_at",
            )
        received = _instant(visit.received_at)
        if received is not None and released < received:
            return _err(
                "released_before_receipt",
                "released_at %s is earlier than the visit receipt %s." % (released_at,
                                                                        visit.received_at),
                "released_at",
            )
        for stage in required:
            completed = _instant(active[stage].completed_at)
            if completed is not None and released < completed:
                return _err(
                    "released_before_stage",
                    "released_at %s is earlier than the current %s completion %s on stage record "
                    "%s." % (released_at, stage, active[stage].completed_at,
                             active[stage].stage_record_id),
                    "released_at",
                )

        if current is None:
            next_version = 1
        else:
            if current.component_order_id != oid:
                return _err(
                    "order_change_requires_new_release",
                    "Release %s version %d cites component order %s; citing %s needs a new "
                    "component_release_id after a VOID version."
                    % (rid, current.version, current.component_order_id, oid),
                    "component_order_id",
                )
            if current.form_tracking_number != ftn:
                return _err(
                    "tracking_number_change_requires_void",
                    "A correction keeps form tracking number %r; a different Block 3 number needs "
                    "a VOID version followed by a new component_release_id."
                    % (current.form_tracking_number,),
                    "form_tracking_number",
                )
            if current.part_number != pn or current.serial_number != sn:
                return _err(
                    "subject_change_requires_void",
                    "A correction cannot change part %s serial %s; export a VOID version and open "
                    "a new component_release_id for a different subject."
                    % (current.part_number, current.serial_number),
                    "serial_number",
                )
            if current.certificate_number != cert:
                return _err(
                    "certificate_change_requires_void",
                    "A correction keeps certificate %s; a different certificate needs a VOID "
                    "version and a new component_release_id."
                    % (current.certificate_number,),
                    "certificate_number",
                )
            if _instant(current.released_at) != released:
                return _err(
                    "released_at_change_requires_void",
                    "A correction preserves the release instant %s; a different released_at "
                    "needs a VOID version and a new component_release_id."
                    % (current.released_at,),
                    "released_at",
                )
            if (
                current.work_status == work_status
                and current.approved_data_reference == adr
                and current.component_order_version == cov
            ):
                return _err(
                    "no_change",
                    "Release %s version %d already states work_status %s with that approved data "
                    "and order version; a correction must change a value."
                    % (rid, current.version, work_status),
                    "work_status",
                )
            next_version = current.version + 1

        row = ComponentRelease(
            record_key="%s|v%d" % (rid, next_version),
            component_release_id=rid,
            version=next_version,
            component_order_id=oid,
            component_order_version=cov,
            form_tracking_number=ftn,
            part_number=pn,
            serial_number=sn,
            work_status=work_status,
            approved_data_reference=adr,
            certificate_number=cert,
            release_status="RELEASED",
            released_at=released_at,
        )
        new_unit = unit.model_copy(
            update={
                "last_shop_visit_date": _chicago_date(released).isoformat(),
                "last_shop_visit_reference": visit.visit_id,
            }
        )
        self.config.component_releases[row.record_key] = row
        self.config.shop_visits[visit.visit_id] = visit.model_copy(
            update={"visit_status": "RELEASED"}
        )
        self.config.serialized_units[new_unit.serial_number] = new_unit
        return _release_wire(row)

    @tool
    def get_shop_visit(self, visit_id: str) -> dict:
        """Read one shop visit with every stage-record version it carries.

        Read-only. Every version of every stage record stays visible, including corrections and
        terminal VOID versions with their void reason; current_version and current_record_status
        identify the controlling version of each stage record.

        Args:
            visit_id: Visit ID from open_shop_visit or get_serialized_unit.

        Returns:
            The visit fields plus stage_records, each grouped with stage_record_id, stage,
            current_version, current_record_status and its versions.
        """
        vid = _req_str(visit_id)
        if vid is None:
            return _err("invalid_visit_id", "visit_id must be a non-empty string.", "visit_id")
        visit = self.config.shop_visits.get(vid)
        if visit is None:
            return _err(
                "visit_not_found",
                "No shop visit %s exists; use get_serialized_unit or open_shop_visit to find one."
                % (vid,),
                "visit_id",
            )
        grouped: Dict[str, List[ShopStageRecord]] = {}
        for row in self.config.stage_records.values():
            if row.visit_id != vid:
                continue
            grouped.setdefault(row.stage_record_id, []).append(row)
        stage_groups = []
        for srid in sorted(grouped):
            versions = sorted(grouped[srid], key=lambda row: row.version)
            current = versions[-1]
            stage_groups.append(
                {
                    "stage_record_id": srid,
                    "stage": current.stage,
                    "current_version": current.version,
                    "current_record_status": current.record_status,
                    "versions": [
                        {
                            "version": row.version,
                            "record_status": row.record_status,
                            "completed_at": row.completed_at,
                            "technician_name": row.technician_name,
                            "findings": row.findings,
                            "parts_used": _parts_wire(row.parts_used),
                            "equipment_id": row.equipment_id,
                            "equipment_calibration_due": row.equipment_calibration_due,
                            "void_reason": row.void_reason,
                        }
                        for row in versions
                    ],
                }
            )
        payload = _visit_wire(visit)
        payload["stage_records"] = stage_groups
        return payload

    @tool
    def get_serialized_unit(self, serial_number: str) -> dict:
        """Read the serialized unit history and its visit summaries.

        Read-only. Returns the unit identity, accumulated totals captured at the latest intake and
        the last terminal visit date and reference, together with every visit recorded for the
        serial and the component-order version each visit was opened against.

        Args:
            serial_number: Exact serial number, for example LG-4471.

        Returns:
            The unit fields (part_number, serial_number, component_name, total_hours,
            total_cycles, last_shop_visit_date, last_shop_visit_reference) plus visits.
        """
        sn = _req_str(serial_number)
        if sn is None:
            return _err(
                "invalid_serial_number", "serial_number must be a non-empty string.", "serial_number"
            )
        unit = self.config.serialized_units.get(sn)
        if unit is None:
            return _err(
                "unit_not_found",
                "No serialized unit history exists for serial %s; it is established by "
                "open_shop_visit when the unit first arrives." % (sn,),
                "serial_number",
            )
        visits = sorted(
            [visit for visit in self.config.shop_visits.values() if visit.serial_number == sn],
            key=lambda visit: (visit.received_at, visit.visit_id),
        )
        payload = _unit_wire(unit)
        payload["visits"] = [
            {
                "visit_id": visit.visit_id,
                "component_order_id": visit.component_order_id,
                "component_order_version": visit.component_order_version,
                "visit_status": visit.visit_status,
                "received_at": visit.received_at,
            }
            for visit in visits
        ]
        return payload

    @tool
    def list_discrepancies(self, component_order_id: Optional[str] = None) -> dict:
        """List recorded import and intake discrepancies.

        Read-only. Discrepancies are never edited; each names the component order ID and version
        that could not be applied, the reason, the offending values and when it was recorded.

        Args:
            component_order_id: Optional component-order business-ID filter; omit to list all.

        Returns:
            discrepancies (discrepancy_id, component_order_id, version, reason,
            offending_values, recorded_at) plus count.
        """
        if component_order_id is not None and _req_str(component_order_id) is None:
            return _err(
                "invalid_component_order_id",
                "component_order_id must be a non-empty string when supplied.",
                "component_order_id",
            )
        rows = sorted(
            [
                row
                for row in self.config.discrepancies.values()
                if component_order_id is None or row.component_order_id == component_order_id
            ],
            key=lambda row: row.discrepancy_id,
        )
        return {"discrepancies": [_discrepancy_wire(row) for row in rows], "count": len(rows)}

    @tool
    def list_reference_data(self) -> dict:
        """List the local certificates, rated capabilities and test equipment.

        Read-only. CRS-145-0773 is this shop's own release certificate; an active capability row
        supplies the part rating and standard approved-data reference used at intake and release;
        test equipment calibration due dates gate FUNCTIONAL_TEST evidence.

        Returns:
            certificates (certificate_code, display_name), capabilities (part_number,
            component_name, rating, unit, approved_data_reference, active) and test_equipment
            (equipment_id, description, calibration_due).
        """
        certificates = [
            {"certificate_code": row.certificate_code, "display_name": row.display_name}
            for row in sorted(self.config.certificates.values(), key=lambda r: r.certificate_code)
        ]
        capabilities = [
            {
                "part_number": row.part_number,
                "component_name": row.component_name,
                "rating": row.rating,
                "unit": row.unit,
                "approved_data_reference": row.approved_data_reference,
                "active": row.active,
            }
            for row in sorted(self.config.capabilities.values(), key=lambda r: r.part_number)
        ]
        equipment = [
            {
                "equipment_id": row.equipment_id,
                "description": row.description,
                "calibration_due": row.calibration_due,
            }
            for row in sorted(self.config.test_equipment.values(), key=lambda r: r.equipment_id)
        ]
        return {
            "certificates": certificates,
            "capabilities": capabilities,
            "test_equipment": equipment,
        }


TOOL_CLASS = MidContinentGear
