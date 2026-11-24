"""SnakeRiverSecureLogistics — sealed-custody transport console.

2026 Treasure Valley Health hospital IT decommissioning cycle, Boise, Idaho.
Snake River Secure Logistics imports TVH pickup requests, plans vehicle /
driver / seal dispatch, records dock pickup and delivery custody evidence,
and exports versioned pickup receipts (to Treasure Valley Health) and
delivery confirmations (to Boise Asset Recovery).
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SITE_IDS = ["SITE-TVH-01", "SITE-BAR-02", "SITE-GSER-03"]

ASSET_CLASSES = ["LAPTOP", "DESKTOP", "SERVER", "NETWORK"]
DATA_CLASSIFICATIONS = ["PHI", "PII", "PUBLIC"]
SPECIAL_HANDLING = ["SEALED_CONTAINER", "STANDARD"]
REQUEST_STATUSES = ["REQUESTED", "CANCELLED"]
SCHEDULE_STATUSES = ["PLANNED", "CANCELLED", "EXECUTED"]
CUSTODY_STATES = ["RECORDED", "EXPORTED"]
RECEIPT_STATUSES = ["PICKED_UP", "VOID"]
DELIVERY_STATUSES = ["DELIVERED", "VOID"]
CONDITIONS = ["INTACT", "DAMAGED", "MISSING"]
SEAL_STATUSES = ["AVAILABLE", "ISSUED", "APPLIED", "RETIRED"]

HOSPITAL_SITE = "SITE-TVH-01"
ITAD_SITE = "SITE-BAR-02"

try:  # America/Boise, DST-correct without hard-coded offsets
    from zoneinfo import ZoneInfo

    BOISE_TZ = ZoneInfo("America/Boise")
except Exception:  # pragma: no cover - fallback when tzdata is absent
    BOISE_TZ = timezone(timedelta(hours=-6), "America/Boise")


# ---------------------------------------------------------------------------
# Helpers (pure)
# ---------------------------------------------------------------------------

_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,6})?)?"
    r"(Z|[+-]\d{2}:\d{2})$"
)


def _parse_instant(value: object, field: str) -> datetime:
    """Parse an ISO 8601 instant carrying an explicit UTC offset."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO 8601 UTC timestamp string")
    m = _ISO_RE.match(value.strip())
    if not m:
        raise ValueError(f"{field} must be an ISO 8601 UTC timestamp like 2026-05-04T15:10:00Z")
    year, month, day, hour, minute = (int(m.group(i)) for i in range(1, 6))
    second = int(m.group(6)) if m.group(6) else 0
    off = m.group(7)
    if off == "Z":
        tz = timezone.utc
    else:
        sign = 1 if off[0] == "+" else -1
        tz = timezone(sign * timedelta(hours=int(off[1:3]), minutes=int(off[4:6])))
    try:
        return datetime(year, month, day, hour, minute, second, tzinfo=tz)
    except ValueError as exc:
        raise ValueError(f"{field} is not a possible instant: {exc}") from exc


def _norm_instant(value: object, field: str) -> str:
    """Validate an instant and normalise it to ISO 8601 UTC ('Z' form)."""
    dt = _parse_instant(value, field).astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_date(value: object, field: str) -> str:
    """Validate a YYYY-MM-DD calendar date."""
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", value.strip()):
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD form")
    try:
        date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"{field} is not a possible calendar date: {exc}") from exc
    return value.strip()


def _local_date_of(instant: str) -> str:
    """America/Boise calendar date of a stored UTC instant."""
    dt = _parse_instant(instant, "timestamp").astimezone(BOISE_TZ)
    return dt.date().isoformat()


def _norm_clock(value: object, field: str) -> str:
    if not isinstance(value, str) or not re.match(r"^\d{2}:\d{2}$", value.strip()):
        raise ValueError(f"{field} must be a 24-hour HH:MM string")
    hh, mm = (int(x) for x in value.strip().split(":"))
    if hh > 23 or mm > 59:
        raise ValueError(f"{field} must be a valid 24-hour HH:MM string")
    return f"{hh:02d}:{mm:02d}"


def _error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _require_int(value: object, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    if value < minimum:
        raise ValueError(f"{field} must be at least {minimum}")
    return value


def _require_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be a boolean")
    return value


def _norm_note(value: object) -> Optional[str]:
    """Normalise an optional exception note: whitespace-only becomes null."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("exception_note must be a string or null")
    text = value.strip()
    return text or None


def _require_str_list(value: object, field: str, allowed: Optional[List[str]] = None) -> List[str]:
    if not isinstance(value, list):
        raise ValueError(f"{field} must be an array of strings")
    out: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{field} must contain only strings")
        if allowed is not None and item not in allowed:
            raise ValueError(f"{field} value {item!r} is not one of {allowed}")
        if item not in out:
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

class PickupRequestVersion(BaseModel):
    pickup_request_id: str = Field(description="Wire business ID of the pickup request, e.g. PU-2026-0412.")
    version: int = Field(ge=1, description="Wire version, integer starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately previous version, null for version 1.")
    submitted_at: str = Field(description="ISO 8601 UTC instant the hospital submitted the request.")
    requested_pickup_date: str = Field(description="Requested pickup calendar date in America/Boise (YYYY-MM-DD).")
    site_id: str = Field(description="Authorized pickup site reference ID.")
    site_name: str = Field(description="Site display name as received.")
    contact_name: str = Field(description="Hospital release contact name as received.")
    contact_phone: str = Field(description="Hospital release contact phone as received.")
    asset_count: int = Field(ge=0, description="Requested asset quantity as received (informational).")
    asset_classes: List[str] = Field(default_factory=list, description="Authorized asset classes as received.")
    data_classification: Literal["PHI", "PII", "PUBLIC"] = Field(description="Wire data classification.")
    special_handling: Literal["SEALED_CONTAINER", "STANDARD"] = Field(description="Wire special handling instruction.")
    status: Literal["REQUESTED", "CANCELLED"] = Field(description="Wire request status.")

    @field_validator("asset_classes")
    @classmethod
    def _classes(cls, v: List[str]) -> List[str]:
        if not v:
            raise ValueError("asset_classes must not be empty")
        for item in v:
            if item not in ASSET_CLASSES:
                raise ValueError(f"asset_classes value {item!r} is not one of {ASSET_CLASSES}")
        return v


class PickupSchedule(BaseModel):
    schedule_id: str = Field(description="Local dispatch ID, e.g. SCH-2026-0412-01.")
    pickup_request_id: str = Field(description="Wire business ID of the request being serviced.")
    pickup_request_version: int = Field(ge=1, description="Request version the plan was built against.")
    service_date: str = Field(description="America/Boise calendar date of the planned pickup.")
    window_start: str = Field(description="Local 24-hour HH:MM pickup window start.")
    window_end: str = Field(description="Local 24-hour HH:MM pickup window end.")
    vehicle_id: str = Field(description="Assigned vehicle reference ID.")
    driver_id: str = Field(description="Assigned driver reference ID.")
    crew_names: List[str] = Field(default_factory=list, description="Additional crew member names on the run.")
    container_count: int = Field(ge=1, description="Number of containers planned for the load.")
    seal_ids: List[str] = Field(default_factory=list, description="Pre-numbered seals issued to this schedule.")
    window_exception: bool = Field(default=False, description="True when service_date differs from the requested pickup date.")
    status: Literal["PLANNED", "CANCELLED", "EXECUTED"] = Field(default="PLANNED", description="Local schedule status.")


class PickupCustody(BaseModel):
    custody_id: str = Field(description="Local custody ID, e.g. PC-2026-0412-01.")
    version: int = Field(ge=1, description="Local append-only version starting at 1.")
    schedule_id: str = Field(description="Schedule whose execution produced this evidence.")
    pickup_request_id: str = Field(description="Request business ID the custody belongs to.")
    pickup_request_version: int = Field(ge=1, description="Request version in force when custody was recorded.")
    picked_up_at: str = Field(description="ISO 8601 UTC instant of physical pickup.")
    asset_count: int = Field(ge=0, description="Quantity actually counted at the dock.")
    container_count: int = Field(ge=1, description="Containers actually handed over.")
    seal_number: str = Field(description="The sealing seal recorded at application.")
    seal_intact: bool = Field(description="Whether the applied or found seal was undamaged.")
    released_by_name: str = Field(description="Name of the hospital person who released the assets.")
    service_date_deviation: bool = Field(default=False, description="True when the recorded America/Boise pickup date differs from the planned schedule service_date.")
    state: Literal["RECORDED", "EXPORTED"] = Field(default="RECORDED", description="RECORDED or EXPORTED evidence state.")


class PickupReceipt(BaseModel):
    pickup_receipt_id: str = Field(description="Wire business ID, e.g. PR-2026-0412.")
    version: int = Field(ge=1, description="Wire version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately previous version, null for version 1.")
    pickup_request_id: str = Field(description="Request business ID this receipt answers.")
    site_id: str = Field(description="Pickup site; always SITE-TVH-01 for a valid receipt.")
    picked_up_at: str = Field(description="ISO 8601 UTC pickup instant copied from custody.")
    asset_count: int = Field(ge=0, description="Counted quantity copied from custody.")
    seal_number: str = Field(description="Seal applied at pickup, copied from custody.")
    seal_intact: bool = Field(description="Seal intactness at pickup, copied from custody.")
    status: Literal["PICKED_UP", "VOID"] = Field(description="PICKED_UP or VOID.")
    custody_id: str = Field(description="Local source custody ID (audit, outside the wire).")
    custody_version: int = Field(ge=1, description="Local source custody version (audit, outside the wire).")
    exported_at: str = Field(description="ISO 8601 UTC instant of export (audit, outside the wire).")


class DeliveryCustody(BaseModel):
    delivery_custody_id: str = Field(description="Local custody ID, e.g. DC-2026-0412-01.")
    version: int = Field(ge=1, description="Local append-only version starting at 1.")
    pickup_request_id: str = Field(description="Request business ID whose pickup this delivery follows.")
    received_at: str = Field(description="ISO 8601 UTC instant of receipt at SITE-BAR-02.")
    seal_number: str = Field(description="Seal number observed at destination before opening.")
    seal_intact: bool = Field(description="Whether the observed seal was undamaged.")
    asset_count: int = Field(ge=0, description="Quantity actually handed over at the ITAD dock.")
    condition: Literal["INTACT", "DAMAGED", "MISSING"] = Field(description="Condition of the load at receipt.")
    exception_note: Optional[str] = Field(default=None, description="Null means no delivery exception.")
    received_by_name: str = Field(description="Name of the ITAD person who signed for the load.")
    state: Literal["RECORDED", "EXPORTED"] = Field(default="RECORDED", description="RECORDED or EXPORTED evidence state.")


class DeliveryConfirmation(BaseModel):
    delivery_id: str = Field(description="Wire business ID, e.g. DEL-2026-0412.")
    version: int = Field(ge=1, description="Wire version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately previous version, null for version 1.")
    pickup_request_id: str = Field(description="Request business ID the delivery belongs to.")
    pickup_receipt_id: str = Field(description="Business ID of the current PICKED_UP pickup receipt.")
    received_at: str = Field(description="ISO 8601 UTC receipt instant copied from delivery custody.")
    site_id: str = Field(description="Delivery site; always SITE-BAR-02.")
    seal_number: str = Field(description="Seal number observed at destination.")
    seal_intact: bool = Field(description="Seal intactness at destination.")
    asset_count: int = Field(ge=0, description="Handed-over quantity.")
    condition: Literal["INTACT", "DAMAGED", "MISSING"] = Field(description="Condition of the load at receipt.")
    exception_note: Optional[str] = Field(default=None, description="Null means no delivery exception.")
    status: Literal["DELIVERED", "VOID"] = Field(description="DELIVERED or VOID.")
    custody_id: str = Field(description="Local source delivery custody ID (audit, outside the wire).")
    custody_version: int = Field(ge=1, description="Local source delivery custody version (audit, outside the wire).")
    exported_at: str = Field(description="ISO 8601 UTC instant of export (audit, outside the wire).")


class Seal(BaseModel):
    seal_id: str = Field(description="Pre-numbered seal identifier, e.g. SEAL-88421.")
    status: Literal["AVAILABLE", "ISSUED", "APPLIED", "RETIRED"] = Field(description="Single-use seal stock status.")
    assigned_schedule_id: Optional[str] = Field(default=None, description="Schedule the seal is issued or applied to.")


class TransportResource(BaseModel):
    resource_id: str = Field(description="SITE-TVH-01, SITE-BAR-02, VEH-SR-0x or DRV-0x.")
    resource_type: Literal["SITE", "VEHICLE", "DRIVER"] = Field(description="Selects which following fields are populated.")
    display_name: str = Field(description="Legal or operational name.")
    site_role: Optional[str] = Field(default=None, description="HOSPITAL_LOADING or ITAD_FACILITY for sites.")
    sealed_cargo: Optional[bool] = Field(default=None, description="Vehicle sealed-cargo capability.")
    clearance_expires_at: Optional[str] = Field(default=None, description="Driver secure-transport clearance expiry date in America/Boise.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-05-01T16:30:00Z", description="ISO 8601 UTC current instant owned by the runtime.")
    pickup_requests: Dict[str, PickupRequestVersion] = Field(default_factory=lambda: _open("pickup_requests"), description="Received pickup request wire versions keyed by request ID plus version.")
    schedules: Dict[str, PickupSchedule] = Field(default_factory=lambda: _open("schedules"), description="Local dispatch plans keyed by schedule ID.")
    pickup_custody: Dict[str, PickupCustody] = Field(default_factory=dict, description="Pickup dock evidence keyed by custody ID plus version.")
    pickup_receipts: Dict[str, PickupReceipt] = Field(default_factory=dict, description="Outbound pickup receipt wire versions keyed by receipt ID plus version.")
    delivery_custody: Dict[str, DeliveryCustody] = Field(default_factory=dict, description="Delivery dock evidence keyed by custody ID plus version.")
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(default_factory=dict, description="Outbound delivery confirmation wire versions keyed by delivery ID plus version.")
    seals: Dict[str, Seal] = Field(default_factory=lambda: _open("seals"), description="Pre-numbered tamper-evident seal stock keyed by seal ID.")
    transport_resources: Dict[str, TransportResource] = Field(default_factory=lambda: _open("transport_resources"), description="Local site, vehicle and driver reference rows keyed by resource ID.")
    schedule_seq: int = Field(default=1, ge=0, description="Counter used to allocate schedule IDs.")
    custody_seq: int = Field(default=0, ge=0, description="Counter used to allocate pickup custody IDs.")
    delivery_custody_seq: int = Field(default=0, ge=0, description="Counter used to allocate delivery custody IDs.")


DATABASE_SCHEMA = [
    PickupRequestVersion,
    PickupSchedule,
    PickupCustody,
    PickupReceipt,
    DeliveryCustody,
    DeliveryConfirmation,
    Seal,
    TransportResource,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/pickup_requests",
        "/schedules",
        "/pickup_custody",
        "/pickup_receipts",
        "/delivery_custody",
        "/delivery_confirmations",
        "/seals",
        "/transport_resources",
    ],
    "advance": [
        "/pickup_requests",
        "/pickup_receipts",
        "/delivery_confirmations",
    ],
    "protected": [
        "/pickup_requests/*/pickup_request_id",
        "/pickup_receipts/*/pickup_receipt_id",
        "/delivery_confirmations/*/delivery_id",
        "/transport_resources",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring. Pure; never mutates inputs."""
    seals = after.get("seals") or {}
    schedules = after.get("schedules") or {}

    # Stored key must equal the row's own identity (business id plus version).
    for key, id_field in (
        ("pickup_requests", None),
        ("pickup_custody", "custody_id"),
        ("pickup_receipts", "pickup_receipt_id"),
        ("delivery_custody", "delivery_custody_id"),
        ("delivery_confirmations", "delivery_id"),
    ):
        for row_key, row in (after.get(key) or {}).items():
            if id_field is None:
                expected = f"{row.get('pickup_request_id')}::{row.get('version')}"
            else:
                expected = f"{row.get(id_field)}::{row.get('version')}"
            if row_key != expected:
                raise ValueError(
                    f"{key} entry {row_key!r} must be keyed as {expected!r} (business id plus version)"
                )

    # A seal issued or applied must point at a real schedule.
    for seal_id, seal in seals.items():
        sid = seal.get("assigned_schedule_id")
        if seal.get("status") in ("ISSUED", "APPLIED"):
            if not sid or sid not in schedules:
                raise ValueError(
                    f"seal {seal_id} has status {seal.get('status')} but "
                    f"assigned_schedule_id {sid!r} is not a stored schedule"
                )

    # Every request version must chain to its immediate predecessor.
    requests = after.get("pickup_requests") or {}
    by_id: Dict[str, Dict[int, dict]] = {}
    for row in requests.values():
        by_id.setdefault(row["pickup_request_id"], {})[row["version"]] = row
    for rid, versions in by_id.items():
        for ver, row in versions.items():
            sup = row.get("supersedes_version")
            if ver == 1 and sup is not None:
                raise ValueError(f"pickup request {rid} version 1 must have supersedes_version null, got {sup}")
            if ver > 1:
                if sup != ver - 1:
                    raise ValueError(
                        f"pickup request {rid} version {ver} must supersede version {ver - 1}, got {sup}"
                    )
                if (ver - 1) not in versions:
                    raise ValueError(
                        f"pickup request {rid} version {ver} supersedes missing version {ver - 1}"
                    )

    # Wire version chains for receipts and confirmations.
    for key, label, id_field in (
        ("pickup_receipts", "pickup receipt", "pickup_receipt_id"),
        ("delivery_confirmations", "delivery confirmation", "delivery_id"),
    ):
        rows = after.get(key) or {}
        grouped: Dict[str, Dict[int, dict]] = {}
        for row in rows.values():
            grouped.setdefault(row[id_field], {})[row["version"]] = row
        for bid, versions in grouped.items():
            for ver, row in versions.items():
                sup = row.get("supersedes_version")
                if ver == 1 and sup is not None:
                    raise ValueError(f"{label} {bid} version 1 must have supersedes_version null, got {sup}")
                if ver > 1 and sup != ver - 1:
                    raise ValueError(f"{label} {bid} version {ver} must supersede version {ver - 1}, got {sup}")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

def _opening_state() -> dict:
    """Reference data plus the single received opening pickup request."""
    resources = {
        "SITE-TVH-01": TransportResource(
            resource_id="SITE-TVH-01",
            resource_type="SITE",
            display_name="Treasure Valley Health - Boise Campus",
            site_role="HOSPITAL_LOADING",
        ),
        "SITE-BAR-02": TransportResource(
            resource_id="SITE-BAR-02",
            resource_type="SITE",
            display_name="Boise Asset Recovery - Facility 2",
            site_role="ITAD_FACILITY",
        ),
        "SITE-GSER-03": TransportResource(
            resource_id="SITE-GSER-03",
            resource_type="SITE",
            display_name="Gem State Electronics Recycling - Plant 1",
            site_role="ITAD_FACILITY",
        ),
        "VEH-SR-01": TransportResource(
            resource_id="VEH-SR-01",
            resource_type="VEHICLE",
            display_name="Box truck - lockable sealed cargo bay",
            sealed_cargo=True,
        ),
        "VEH-SR-02": TransportResource(
            resource_id="VEH-SR-02",
            resource_type="VEHICLE",
            display_name="Cargo van - lockable sealed cargo bay",
            sealed_cargo=True,
        ),
        "VEH-SR-03": TransportResource(
            resource_id="VEH-SR-03",
            resource_type="VEHICLE",
            display_name="Flatbed utility truck - open deck",
            sealed_cargo=False,
        ),
        "DRV-01": TransportResource(
            resource_id="DRV-01",
            resource_type="DRIVER",
            display_name="Alicia Moreno",
            clearance_expires_at="2026-12-31",
        ),
        "DRV-02": TransportResource(
            resource_id="DRV-02",
            resource_type="DRIVER",
            display_name="Dwight Okafor",
            clearance_expires_at="2026-05-31",
        ),
        "DRV-03": TransportResource(
            resource_id="DRV-03",
            resource_type="DRIVER",
            display_name="Marcus Webb",
            clearance_expires_at="2026-06-30",
        ),
        "DRV-04": TransportResource(
            resource_id="DRV-04",
            resource_type="DRIVER",
            display_name="Percy Nakamura",
            clearance_expires_at="2026-03-31",
        ),
    }
    seals = {
        "SEAL-88419": Seal(seal_id="SEAL-88419", status="AVAILABLE", assigned_schedule_id=None),
        "SEAL-88420": Seal(seal_id="SEAL-88420", status="AVAILABLE", assigned_schedule_id=None),
        "SEAL-88421": Seal(seal_id="SEAL-88421", status="AVAILABLE", assigned_schedule_id=None),
        "SEAL-88422": Seal(seal_id="SEAL-88422", status="AVAILABLE", assigned_schedule_id=None),
        "SEAL-88423": Seal(seal_id="SEAL-88423", status="AVAILABLE", assigned_schedule_id=None),
        "SEAL-88424": Seal(seal_id="SEAL-88424", status="AVAILABLE", assigned_schedule_id=None),
    }
    request = PickupRequestVersion(
        pickup_request_id="PU-2026-0412",
        version=1,
        supersedes_version=None,
        submitted_at="2026-05-01T15:45:00Z",
        requested_pickup_date="2026-05-04",
        site_id="SITE-TVH-01",
        site_name="Treasure Valley Health - Boise Campus",
        contact_name="Riley Chen",
        contact_phone="208-555-0142",
        asset_count=3,
        asset_classes=["LAPTOP", "DESKTOP", "SERVER"],
        data_classification="PHI",
        special_handling="SEALED_CONTAINER",
        status="REQUESTED",
    )
    schedule = PickupSchedule(
        schedule_id="SCH-2026-0412-01",
        pickup_request_id="PU-2026-0412",
        pickup_request_version=1,
        service_date="2026-05-04",
        window_start="08:00",
        window_end="11:00",
        vehicle_id="VEH-SR-01",
        driver_id="DRV-01",
        crew_names=["Marcus Webb"],
        container_count=1,
        seal_ids=["SEAL-88421"],
        window_exception=False,
        status="PLANNED",
    )
    seals["SEAL-88421"] = Seal(
        seal_id="SEAL-88421", status="ISSUED", assigned_schedule_id="SCH-2026-0412-01"
    )
    return {
        "current_time": "2026-05-01T16:30:00Z",
        "pickup_requests": {"PU-2026-0412::1": request},
        "schedules": {"SCH-2026-0412-01": schedule},
        "pickup_custody": {},
        "pickup_receipts": {},
        "delivery_custody": {},
        "delivery_confirmations": {},
        "seals": seals,
        "transport_resources": resources,
        "schedule_seq": 1,
        "custody_seq": 0,
        "delivery_custody_seq": 0,
    }


_OPENING = _opening_state()


def _open(key: str):
    """Fresh deep copy of one opening fixture collection."""
    value = _OPENING[key]
    if isinstance(value, dict):
        return {k: v.model_copy(deep=True) for k, v in value.items()}
    return value


class SnakeRiverSecureLogistics:
    """Sealed-custody transport console for the Boise dispatch supervisor."""

    def __init__(self, config: dict):
        self.config = MainModel(**(config or {}))

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _requests_for(self, request_id: str) -> List[PickupRequestVersion]:
        rows = [r for r in self.config.pickup_requests.values() if r.pickup_request_id == request_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_request(self, request_id: str) -> Optional[PickupRequestVersion]:
        rows = self._requests_for(request_id)
        return rows[-1] if rows else None

    def _site(self, site_id: str) -> Optional[TransportResource]:
        row = self.config.transport_resources.get(site_id)
        if row is not None and row.resource_type == "SITE":
            return row
        return None

    def _vehicle(self, vehicle_id: str) -> Optional[TransportResource]:
        row = self.config.transport_resources.get(vehicle_id)
        if row is not None and row.resource_type == "VEHICLE":
            return row
        return None

    def _driver(self, driver_id: str) -> Optional[TransportResource]:
        row = self.config.transport_resources.get(driver_id)
        if row is not None and row.resource_type == "DRIVER":
            return row
        return None

    def _alloc_schedule_id(self, request_id: str) -> str:
        suffix = request_id.split("-")[-1]
        while True:
            self.config.schedule_seq += 1
            candidate = f"SCH-2026-{suffix}-{self.config.schedule_seq:02d}"
            if candidate not in self.config.schedules and not self._id_taken(candidate):
                return candidate

    def _id_taken(self, candidate: str) -> bool:
        for row in self.config.pickup_custody.values():
            if row.custody_id == candidate:
                return True
        for row in self.config.delivery_custody.values():
            if row.delivery_custody_id == candidate:
                return True
        return False

    def _alloc_custody_id(self, request_id: str) -> str:
        suffix = request_id.split("-")[-1]
        while True:
            self.config.custody_seq += 1
            candidate = f"PC-2026-{suffix}-{self.config.custody_seq:02d}"
            if not any(r.custody_id == candidate for r in self.config.pickup_custody.values()):
                return candidate

    def _alloc_delivery_custody_id(self, request_id: str) -> str:
        suffix = request_id.split("-")[-1]
        while True:
            self.config.delivery_custody_seq += 1
            candidate = f"DC-2026-{suffix}-{self.config.delivery_custody_seq:02d}"
            if not any(r.delivery_custody_id == candidate for r in self.config.delivery_custody.values()):
                return candidate

    def _next_business_id(self, base: str, existing: List[str]) -> str:
        """Next free business ID: base, then base-R1, base-R2, ..."""
        if base not in existing:
            return base
        n = 1
        while f"{base}-R{n}" in existing:
            n += 1
        return f"{base}-R{n}"

    def _receipt_versions(self, receipt_id: str) -> List[PickupReceipt]:
        rows = [r for r in self.config.pickup_receipts.values() if r.pickup_receipt_id == receipt_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_receipts(self) -> Dict[str, PickupReceipt]:
        out: Dict[str, PickupReceipt] = {}
        for row in self.config.pickup_receipts.values():
            cur = out.get(row.pickup_receipt_id)
            if cur is None or row.version > cur.version:
                out[row.pickup_receipt_id] = row
        return out

    def _receipt_for_request(self, request_id: str) -> Optional[PickupReceipt]:
        candidates = [
            r for r in self._current_receipts().values()
            if r.pickup_request_id == request_id and r.status == "PICKED_UP"
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda r: (r.exported_at, r.pickup_receipt_id))
        return candidates[-1]

    def _delivery_versions(self, delivery_id: str) -> List[DeliveryConfirmation]:
        rows = [r for r in self.config.delivery_confirmations.values() if r.delivery_id == delivery_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_deliveries(self) -> Dict[str, DeliveryConfirmation]:
        out: Dict[str, DeliveryConfirmation] = {}
        for row in self.config.delivery_confirmations.values():
            cur = out.get(row.delivery_id)
            if cur is None or row.version > cur.version:
                out[row.delivery_id] = row
        return out

    def _delivery_for_request(self, request_id: str) -> Optional[DeliveryConfirmation]:
        candidates = [
            r for r in self._current_deliveries().values()
            if r.pickup_request_id == request_id and r.status == "DELIVERED"
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda r: (r.exported_at, r.delivery_id))
        return candidates[-1]

    def _pickup_custody_versions(self, request_id: str, schedule_id: Optional[str] = None) -> List[PickupCustody]:
        rows = [r for r in self.config.pickup_custody.values() if r.pickup_request_id == request_id]
        if schedule_id is not None:
            rows = [r for r in rows if r.schedule_id == schedule_id]
        return sorted(rows, key=lambda r: (r.custody_id, r.version))

    def _current_pickup_custody(self, custody_id: str) -> Optional[PickupCustody]:
        rows = [r for r in self.config.pickup_custody.values() if r.custody_id == custody_id]
        if not rows:
            return None
        return sorted(rows, key=lambda r: r.version)[-1]

    def _current_pickup_custody_for_request(self, request_id: str) -> Optional[PickupCustody]:
        rows = self._pickup_custody_versions(request_id)
        if not rows:
            return None
        return rows[-1]

    def _current_delivery_custody(self, custody_id: str) -> Optional[DeliveryCustody]:
        rows = [r for r in self.config.delivery_custody.values() if r.delivery_custody_id == custody_id]
        if not rows:
            return None
        return sorted(rows, key=lambda r: r.version)[-1]

    def _delivery_custody_for_request(self, request_id: str) -> Optional[DeliveryCustody]:
        rows = [r for r in self.config.delivery_custody.values() if r.pickup_request_id == request_id]
        if not rows:
            return None
        rows.sort(key=lambda r: (r.delivery_custody_id, r.version))
        return rows[-1]

    # -- scheduling validation ---------------------------------------------

    def _site_error(self, request: PickupRequestVersion) -> Optional[dict]:
        """Refuse any request that is not a pickup at the HOSPITAL_LOADING site."""
        site = self._site(request.site_id)
        if site is None:
            return _error(
                "site_not_authorized",
                f"pickup request {request.pickup_request_id} names site {request.site_id}, which is not a listed site row; "
                f"this console only collects at the HOSPITAL_LOADING site {HOSPITAL_SITE}",
                "site_id",
            )
        if request.site_id != HOSPITAL_SITE or site.site_role != "HOSPITAL_LOADING":
            return _error(
                "site_not_authorized",
                f"pickup request {request.pickup_request_id} names site {request.site_id} with site_role "
                f"{site.site_role}; this console only collects at the HOSPITAL_LOADING site {HOSPITAL_SITE}",
                "site_id",
            )
        if request.site_name != site.display_name:
            return _error(
                "site_name_mismatch",
                f"pickup request {request.pickup_request_id} site_name {request.site_name!r} does not equal the "
                f"display name {site.display_name!r} of {request.site_id}",
                "site_name",
            )
        return None

    def _validate_schedule_fields(
        self,
        request: PickupRequestVersion,
        service_date: str,
        window_start: str,
        window_end: str,
        vehicle_id: str,
        driver_id: str,
        container_count: int,
        seal_ids: List[str],
        ignore_schedule_id: Optional[str] = None,
        previous_seal_ids: Optional[List[str]] = None,
    ) -> Optional[dict]:
        """Return an error envelope or None when the plan is valid."""
        problem = self._site_error(request)
        if problem is not None:
            return problem
        submitted_local = _local_date_of(request.submitted_at)
        if service_date < submitted_local:
            return _error(
                "service_date_before_request",
                f"service_date {service_date} is earlier than the request submission date {submitted_local} in America/Boise",
                "service_date",
            )
        if window_end <= window_start:
            return _error(
                "invalid_window",
                f"window_end {window_end} must be later than window_start {window_start}",
                "window_end",
            )
        vehicle = self._vehicle(vehicle_id)
        if vehicle is None:
            return _error("unknown_vehicle", f"vehicle {vehicle_id} is not a listed vehicle reference row", "vehicle_id")
        driver = self._driver(driver_id)
        if driver is None:
            return _error("unknown_driver", f"driver {driver_id} is not a listed driver reference row", "driver_id")
        if request.special_handling == "SEALED_CONTAINER" and not vehicle.sealed_cargo:
            return _error(
                "vehicle_not_sealed",
                f"vehicle {vehicle_id} is not sealed-cargo capable but request {request.pickup_request_id} requires "
                f"SEALED_CONTAINER handling; use a vehicle with sealed_cargo true",
                "vehicle_id",
            )
        if request.data_classification == "PHI":
            expiry = driver.clearance_expires_at
            if not expiry or expiry < service_date:
                return _error(
                    "driver_not_cleared",
                    f"driver {driver_id} secure-transport clearance expires {expiry} before service_date {service_date}; "
                    f"PHI loads require clearance valid on the service date",
                    "driver_id",
                )
        if container_count < 1:
            return _error("invalid_container_count", "container_count must be at least 1", "container_count")
        if not seal_ids:
            return _error(
                "seal_required",
                f"schedule for pickup request {request.pickup_request_id} needs at least one seal_ids entry; "
                f"every load leaves {HOSPITAL_SITE} under a pre-numbered seal",
                "seal_ids",
            )
        # Vehicle / driver double booking on the service date.
        for sched in self.config.schedules.values():
            if sched.schedule_id == ignore_schedule_id:
                continue
            if sched.status != "PLANNED" or sched.service_date != service_date:
                continue
            if sched.vehicle_id == vehicle_id:
                return _error(
                    "resource_unavailable",
                    f"vehicle {vehicle_id} is already assigned to a planned schedule on {service_date}",
                    "vehicle_id",
                )
            if sched.driver_id == driver_id:
                return _error(
                    "resource_unavailable",
                    f"driver {driver_id} is already assigned to a planned schedule on {service_date}",
                    "driver_id",
                )
        # Seals.
        keep = set(previous_seal_ids or [])
        for seal_id in seal_ids:
            seal = self.config.seals.get(seal_id)
            if seal is None:
                return _error("unknown_seal", f"seal {seal_id} is not a listed seal stock row", "seal_ids")
            if seal_id in keep:
                continue
            if seal.status != "AVAILABLE":
                return _error(
                    "seal_unavailable",
                    f"seal {seal_id} has status {seal.status} and cannot be issued; only AVAILABLE seals may be newly issued",
                    "seal_ids",
                )
        return None

    def _create_or_update_seals(self, schedule_id: str, new_ids: List[str], old_ids: List[str]) -> None:
        for seal_id in old_ids:
            if seal_id in new_ids:
                continue
            seal = self.config.seals.get(seal_id)
            if seal is not None and seal.status == "ISSUED" and seal.assigned_schedule_id == schedule_id:
                seal.status = "AVAILABLE"
                seal.assigned_schedule_id = None
        for seal_id in new_ids:
            seal = self.config.seals.get(seal_id)
            if seal is None:
                continue
            if seal.status == "AVAILABLE":
                seal.status = "ISSUED"
                seal.assigned_schedule_id = schedule_id

    def _schedule_out(self, sched: PickupSchedule) -> dict:
        return {
            "schedule_id": sched.schedule_id,
            "pickup_request_id": sched.pickup_request_id,
            "pickup_request_version": sched.pickup_request_version,
            "service_date": sched.service_date,
            "window_start": sched.window_start,
            "window_end": sched.window_end,
            "vehicle_id": sched.vehicle_id,
            "driver_id": sched.driver_id,
            "crew_names": list(sched.crew_names),
            "container_count": sched.container_count,
            "seal_ids": list(sched.seal_ids),
            "window_exception": sched.window_exception,
            "status": sched.status,
        }

    def _request_out(self, req: PickupRequestVersion, is_current: bool) -> dict:
        return {
            "pickup_request_id": req.pickup_request_id,
            "version": req.version,
            "supersedes_version": req.supersedes_version,
            "submitted_at": req.submitted_at,
            "requested_pickup_date": req.requested_pickup_date,
            "site_id": req.site_id,
            "site_name": req.site_name,
            "contact_name": req.contact_name,
            "contact_phone": req.contact_phone,
            "asset_count": req.asset_count,
            "asset_classes": list(req.asset_classes),
            "data_classification": req.data_classification,
            "special_handling": req.special_handling,
            "status": req.status,
            "is_current": is_current,
        }

    def _custody_out(self, row: PickupCustody) -> dict:
        return {
            "custody_id": row.custody_id,
            "version": row.version,
            "schedule_id": row.schedule_id,
            "pickup_request_id": row.pickup_request_id,
            "pickup_request_version": row.pickup_request_version,
            "picked_up_at": row.picked_up_at,
            "asset_count": row.asset_count,
            "container_count": row.container_count,
            "seal_number": row.seal_number,
            "seal_intact": row.seal_intact,
            "released_by_name": row.released_by_name,
            "service_date_deviation": row.service_date_deviation,
            "state": row.state,
        }

    def _delivery_custody_out(self, row: DeliveryCustody) -> dict:
        return {
            "delivery_custody_id": row.delivery_custody_id,
            "version": row.version,
            "pickup_request_id": row.pickup_request_id,
            "received_at": row.received_at,
            "seal_number": row.seal_number,
            "seal_intact": row.seal_intact,
            "asset_count": row.asset_count,
            "condition": row.condition,
            "exception_note": row.exception_note,
            "received_by_name": row.received_by_name,
            "state": row.state,
        }

    def _receipt_wire(self, row: PickupReceipt) -> dict:
        return {
            "pickup_receipt_id": row.pickup_receipt_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "pickup_request_id": row.pickup_request_id,
            "site_id": row.site_id,
            "picked_up_at": row.picked_up_at,
            "asset_count": row.asset_count,
            "seal_number": row.seal_number,
            "seal_intact": row.seal_intact,
            "status": row.status,
        }

    def _delivery_wire(self, row: DeliveryConfirmation) -> dict:
        return {
            "delivery_id": row.delivery_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "pickup_request_id": row.pickup_request_id,
            "pickup_receipt_id": row.pickup_receipt_id,
            "received_at": row.received_at,
            "site_id": row.site_id,
            "seal_number": row.seal_number,
            "seal_intact": row.seal_intact,
            "asset_count": row.asset_count,
            "condition": row.condition,
            "exception_note": row.exception_note,
            "status": row.status,
        }

    # -- import / discovery -------------------------------------------------

    @tool
    def import_pickup_request(
        self,
        pickup_request_id: str,
        version: int,
        supersedes_version: Optional[int],
        submitted_at: str,
        requested_pickup_date: str,
        site_id: str,
        site_name: str,
        contact_name: str,
        contact_phone: str,
        asset_count: int,
        asset_classes: List[str],
        data_classification: Literal["PHI", "PII", "PUBLIC"],
        special_handling: Literal["SEALED_CONTAINER", "STANDARD"],
        status: Literal["REQUESTED", "CANCELLED"],
    ) -> dict:
        """Import one version of Treasure Valley Health's pickup_request wire verbatim.

        Stores a new version of a received pickup request so it can be scheduled. Version 1
        must have supersedes_version null; later versions must supersede the immediately
        previous stored version. An exact duplicate is refused with duplicate_import and a
        differing payload for a stored version with version_conflict.

        Args:
            pickup_request_id: Wire business ID, e.g. PU-2026-0412.
            version: Wire version, integer starting at 1.
            supersedes_version: Null for version 1, otherwise version - 1.
            submitted_at: ISO 8601 UTC submission instant, not after current_time.
            requested_pickup_date: Requested America/Boise pickup date (YYYY-MM-DD).
            site_id: Authorized pickup site reference ID.
            site_name: Site display name that must equal the reference row name.
            contact_name: Hospital release contact name.
            contact_phone: Hospital release contact phone.
            asset_count: Requested quantity (informational, not the counted quantity).
            asset_classes: Non-empty array of LAPTOP, DESKTOP, SERVER, NETWORK.
            data_classification: PHI, PII or PUBLIC.
            special_handling: SEALED_CONTAINER or STANDARD.
            status: REQUESTED or CANCELLED.

        Returns:
            The stored wire record exactly as received. Refusals carry an ``error`` object
            with ``code``, ``message`` and ``field``.
        """
        try:
            rid = _require_text(pickup_request_id, "pickup_request_id")
            ver = _require_int(version, "version", 1)
            if supersedes_version is not None:
                if isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int):
                    raise ValueError("supersedes_version must be an integer or null")
            submitted = _norm_instant(submitted_at, "submitted_at")
            req_date = _norm_date(requested_pickup_date, "requested_pickup_date")
            contact = _require_text(contact_name, "contact_name")
            phone = _require_text(contact_phone, "contact_phone")
            count = _require_int(asset_count, "asset_count", 0)
            classes = _require_str_list(asset_classes, "asset_classes", ASSET_CLASSES)
            if not classes:
                raise ValueError("asset_classes must contain at least one of LAPTOP, DESKTOP, SERVER, NETWORK")
            if data_classification not in DATA_CLASSIFICATIONS:
                raise ValueError(f"data_classification must be one of {DATA_CLASSIFICATIONS}")
            if special_handling not in SPECIAL_HANDLING:
                raise ValueError(f"special_handling must be one of {SPECIAL_HANDLING}")
            if status not in REQUEST_STATUSES:
                raise ValueError(f"status must be one of {REQUEST_STATUSES}")
            if not isinstance(site_id, str):
                raise ValueError("site_id must be a string")
        except ValueError as exc:
            return _error("invalid_argument", str(exc), "payload")
        # -- pending requested fields are now normalised.

        if _parse_instant(submitted, "submitted_at") > self._now_dt():
            return _error(
                "invalid_submitted_at",
                f"submitted_at {submitted} is later than current_time {self._now()}",
                "submitted_at",
            )

        site = self._site(site_id)
        if site is None:
            return _error("unknown_site", f"site_id {site_id} is not a listed site reference row", "site_id")
        if site_name != site.display_name:
            return _error(
                "site_name_mismatch",
                f"site_name {site_name!r} does not equal the display name {site.display_name!r} of {site_id}",
                "site_name",
            )

        key = f"{rid}::{ver}"
        existing = self.config.pickup_requests.get(key)
        incoming = {
            "pickup_request_id": rid,
            "version": ver,
            "supersedes_version": supersedes_version,
            "submitted_at": submitted,
            "requested_pickup_date": req_date,
            "site_id": site_id,
            "site_name": site_name,
            "contact_name": contact,
            "contact_phone": phone,
            "asset_count": count,
            "asset_classes": classes,
            "data_classification": data_classification,
            "special_handling": special_handling,
            "status": status,
        }
        if existing is not None:
            same = (
                existing.supersedes_version == supersedes_version
                and existing.submitted_at == submitted
                and existing.requested_pickup_date == req_date
                and existing.site_id == site_id
                and existing.site_name == site_name
                and existing.contact_name == contact
                and existing.contact_phone == phone
                and existing.asset_count == count
                and existing.asset_classes == classes
                and existing.data_classification == data_classification
                and existing.special_handling == special_handling
                and existing.status == status
            )
            if same:
                return _error(
                    "duplicate_import",
                    f"pickup_request {rid} version {ver} is already stored with identical values",
                    "version",
                )
            return _error(
                "version_conflict",
                f"pickup_request {rid} version {ver} is already stored with different values; a correction needs a new version",
                "version",
            )

        if ver == 1:
            if supersedes_version is not None:
                return _error(
                    "invalid_supersedes_version",
                    f"version 1 of pickup_request {rid} must have supersedes_version null, got {supersedes_version}",
                    "supersedes_version",
                )
        else:
            if supersedes_version != ver - 1:
                return _error(
                    "invalid_supersedes_version",
                    f"version {ver} of pickup_request {rid} must supersede version {ver - 1}, got {supersedes_version}",
                    "supersedes_version",
                )
            if f"{rid}::{ver - 1}" not in self.config.pickup_requests:
                return _error(
                    "missing_predecessor",
                    f"pickup_request {rid} version {ver} supersedes version {ver - 1}, which is not stored",
                    "supersedes_version",
                )

        try:
            record = PickupRequestVersion(**incoming)
            self.config.pickup_requests[key] = record
            # Validate the resulting state loads cleanly before keeping the write.
            MainModel(**self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config.pickup_requests.pop(key, None)
            return _error("invalid_payload", str(exc), "payload")

        stored = self._request_out(record, is_current=True)
        stored.pop("is_current", None)
        return stored

    @tool
    def list_pickup_requests(
        self,
        pickup_request_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: Optional[bool] = None,
    ) -> dict:
        """List every received pickup request version with full wire values and currentness.

        Read-only. Versions are ordered by pickup_request_id then version ascending and each
        row carries ``is_current`` true only for the highest version of that business ID.

        Args:
            pickup_request_id: Restrict to one business ID and all of its versions.
            status: Restrict to REQUESTED or CANCELLED versions.
            current_only: When true return only the current version of each business ID; defaults to false.

        Returns:
            ``{"pickup_requests": [...], "count": n}``; an empty array when nothing matches.
            Refusals carry an ``error`` object with ``code``, ``message`` and ``field``.
        """
        if status is not None and status not in REQUEST_STATUSES:
            return _error("invalid_filter", "status must be REQUESTED or CANCELLED", "status")
        if pickup_request_id is not None and not isinstance(pickup_request_id, str):
            return _error("invalid_filter", "pickup_request_id must be a string", "pickup_request_id")
        want_current = bool(current_only) if current_only is not None else False

        rows = sorted(
            self.config.pickup_requests.values(),
            key=lambda r: (r.pickup_request_id, r.version),
        )
        current_map = {r.pickup_request_id: r.version for r in rows}
        out = []
        for row in rows:
            is_cur = current_map[row.pickup_request_id] == row.version
            if pickup_request_id is not None and row.pickup_request_id != pickup_request_id:
                continue
            if status is not None and row.status != status:
                continue
            if want_current and not is_cur:
                continue
            out.append(self._request_out(row, is_cur))
        return {"pickup_requests": out, "count": len(out)}

    @tool
    def list_reference_data(self, resource_type: Optional[str] = None) -> dict:
        """List the site, vehicle, driver and seal identifiers valid as scheduling inputs.

        Read-only. Sites carry ``site_role``; vehicles carry ``sealed_cargo``; drivers carry
        ``clearance_expires_at`` (America/Boise date); seals carry ``status`` and
        ``assigned_schedule_id``. Seals and vehicles already committed are listed with their
        current status so the operator can pick another.

        Args:
            resource_type: SITE, VEHICLE, DRIVER or SEAL; omit to return all four tables.

        Returns:
            An object with ``sites``, ``vehicles``, ``drivers`` and ``seals`` arrays (only the
            requested table is populated when resource_type is given). Refusals carry an
            ``error`` object with ``code``, ``message`` and ``field``.
        """
        allowed = ["SITE", "VEHICLE", "DRIVER", "SEAL"]
        if resource_type is not None and resource_type not in allowed:
            return _error(
                "invalid_resource_type",
                "resource_type must be SITE, VEHICLE, DRIVER or SEAL",
                "resource_type",
            )
        want = resource_type or "ALL"
        rows = sorted(self.config.transport_resources.values(), key=lambda r: r.resource_id)
        sites = [
            {"resource_id": r.resource_id, "display_name": r.display_name, "site_role": r.site_role}
            for r in rows
            if r.resource_type == "SITE" and want in ("ALL", "SITE")
        ]
        vehicles = [
            {"resource_id": r.resource_id, "display_name": r.display_name, "sealed_cargo": r.sealed_cargo}
            for r in rows
            if r.resource_type == "VEHICLE" and want in ("ALL", "VEHICLE")
        ]
        drivers = [
            {
                "resource_id": r.resource_id,
                "display_name": r.display_name,
                "clearance_expires_at": r.clearance_expires_at,
            }
            for r in rows
            if r.resource_type == "DRIVER" and want in ("ALL", "DRIVER")
        ]
        seals = [
            {
                "seal_id": r.seal_id,
                "status": r.status,
                "assigned_schedule_id": r.assigned_schedule_id,
            }
            for r in sorted(self.config.seals.values(), key=lambda s: s.seal_id)
            if want in ("ALL", "SEAL")
        ]
        return {"sites": sites, "vehicles": vehicles, "drivers": drivers, "seals": seals}

    @tool
    def receive_seal_stock(self, seal_ids: List[str]) -> dict:
        """Receive pre-numbered tamper-evident seals into AVAILABLE seal stock.

        Adds newly delivered seal numbers to the local stock so a run can be sealed once the
        previous numbers are issued, applied or retired. Every number must be a non-empty
        string, unique within the call and not already in stock; the whole batch is refused
        atomically otherwise.

        Args:
            seal_ids: Pre-numbered seal identifiers received, e.g. ["SEAL-88425", "SEAL-88426"].

        Returns:
            ``{"seals": [...], "count": n}`` with each added row's ``seal_id``, ``status``
            AVAILABLE and ``assigned_schedule_id`` null. Refusals carry an ``error`` object
            with ``code``, ``message`` and ``field``.
        """
        if not isinstance(seal_ids, list):
            return _error("invalid_argument", "seal_ids must be an array of seal identifiers", "seal_ids")
        ids: List[str] = []
        for item in seal_ids:
            if not isinstance(item, str) or not item.strip():
                return _error(
                    "invalid_argument", "seal_ids must contain only non-empty strings", "seal_ids"
                )
            if item in ids:
                return _error("duplicate_seal", f"seal {item} appears twice in seal_ids", "seal_ids")
            if item in self.config.seals:
                return _error(
                    "seal_exists",
                    f"seal {item} is already in stock with status {self.config.seals[item].status}",
                    "seal_ids",
                )
            ids.append(item)
        if not ids:
            return _error(
                "invalid_argument", "seal_ids must contain at least one seal identifier", "seal_ids"
            )
        snapshot = self.config.model_dump()
        try:
            for seal_id in ids:
                self.config.seals[seal_id] = Seal(
                    seal_id=seal_id, status="AVAILABLE", assigned_schedule_id=None
                )
            MainModel(**self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = MainModel(**snapshot)
            return _error("invalid_payload", str(exc), "seal_ids")
        rows = [
            {"seal_id": sid, "status": "AVAILABLE", "assigned_schedule_id": None} for sid in ids
        ]
        return {"seals": rows, "count": len(rows)}

    # -- scheduling ---------------------------------------------------------

    @tool
    def schedule_pickup(
        self,
        pickup_request_id: str,
        service_date: str,
        window_start: str,
        window_end: str,
        vehicle_id: str,
        driver_id: str,
        container_count: int,
        crew_names: Optional[List[str]] = None,
        seal_ids: Optional[List[str]] = None,
    ) -> dict:
        """Create the dispatch plan for the current REQUESTED pickup request version.

        Reserves a sealed-cargo vehicle, a cleared driver, the local service window, the
        container count and at least one pre-numbered seal, and issues those seals. Only a
        request whose current version is REQUESTED at the HOSPITAL_LOADING site SITE-TVH-01
        can be scheduled; SEALED_CONTAINER requests also need a sealed-cargo vehicle and PHI
        requests a driver whose clearance is valid on the service date. Only one PLANNED or
        EXECUTED schedule may exist per pickup request.

        Args:
            pickup_request_id: Business ID from list_pickup_requests; its current version must be REQUESTED.
            service_date: America/Boise calendar date of the planned pickup (YYYY-MM-DD).
            window_start: Local 24-hour HH:MM window start.
            window_end: Local 24-hour HH:MM window end, later than window_start.
            vehicle_id: Vehicle reference ID from list_reference_data.
            driver_id: Driver reference ID from list_reference_data.
            container_count: Number of containers planned, at least 1.
            crew_names: Additional crew member names; omit or pass an empty array for a solo run.
            seal_ids: Seal identifiers to issue; at least one is required for every run.

        Returns:
            The created schedule with ``schedule_id``, ``status`` PLANNED and
            ``window_exception`` derived from the requested pickup date. Refusals carry an
            ``error`` object with ``code``, ``message`` and ``field``.
        """
        try:
            rid = _require_text(pickup_request_id, "pickup_request_id")
            svc = _norm_date(service_date, "service_date")
            w_start = _norm_clock(window_start, "window_start")
            w_end = _norm_clock(window_end, "window_end")
            vehicle = _require_text(vehicle_id, "vehicle_id")
            driver = _require_text(driver_id, "driver_id")
            containers = _require_int(container_count, "container_count", 1)
            crew = _require_str_list(crew_names if crew_names is not None else [], "crew_names")
            seals = _require_str_list(seal_ids if seal_ids is not None else [], "seal_ids")
        except ValueError as exc:
            return _error("invalid_argument", str(exc), "payload")

        request = self._current_request(rid)
        if request is None:
            return _error("request_missing", f"no pickup request {rid} is stored", "pickup_request_id")
        if request.status == "CANCELLED":
            return _error(
                "request_cancelled",
                f"pickup request {rid} current version {request.version} is CANCELLED; new scheduling is blocked",
                "pickup_request_id",
            )
        for sched in self.config.schedules.values():
            if sched.pickup_request_id == rid and sched.status in ("PLANNED", "EXECUTED"):
                return _error(
                    "schedule_exists",
                    f"pickup request {rid} already has schedule {sched.schedule_id} with status {sched.status}",
                    "pickup_request_id",
                )
        problem = self._validate_schedule_fields(
            request, svc, w_start, w_end, vehicle, driver, containers, seals
        )
        if problem is not None:
            return problem

        schedule_id = self._alloc_schedule_id(rid)
        sched = PickupSchedule(
            schedule_id=schedule_id,
            pickup_request_id=rid,
            pickup_request_version=request.version,
            service_date=svc,
            window_start=w_start,
            window_end=w_end,
            vehicle_id=vehicle,
            driver_id=driver,
            crew_names=crew,
            container_count=containers,
            seal_ids=list(seals),
            window_exception=svc != request.requested_pickup_date,
            status="PLANNED",
        )
        snapshot = self.config.model_dump()
        try:
            self._create_or_update_seals(schedule_id, seals, [])
            self.config.schedules[schedule_id] = sched
            MainModel(**self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = MainModel(**snapshot)
            return _error("invalid_payload", str(exc), "payload")
        return self._schedule_out(sched)

    @tool
    def update_pickup_schedule(
        self,
        schedule_id: str,
        service_date: Optional[str] = None,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
        vehicle_id: Optional[str] = None,
        driver_id: Optional[str] = None,
        container_count: Optional[int] = None,
        crew_names: Optional[List[str]] = None,
        seal_ids: Optional[List[str]] = None,
    ) -> dict:
        """Re-plan an existing PLANNED schedule before the pickup without cancelling the run.

        Applies only the supplied fields and re-runs every scheduling validation against the
        request's current version: the HOSPITAL_LOADING site, window order, sealed-cargo
        vehicle for SEALED_CONTAINER, driver clearance for PHI, vehicle and driver not
        double-booked on that service date, and at least one AVAILABLE seal. Seals dropped from
        ``seal_ids`` return to AVAILABLE and newly added AVAILABLE seals are issued.

        Args:
            schedule_id: PLANNED schedule to re-plan, from get_transport_status.
            service_date: Replacement America/Boise service date.
            window_start: Replacement local HH:MM window start.
            window_end: Replacement local HH:MM window end.
            vehicle_id: Replacement vehicle reference ID.
            driver_id: Replacement driver reference ID.
            container_count: Replacement container count, at least 1.
            crew_names: Replacement full crew list.
            seal_ids: Replacement full seal list, at least one entry; removed seals return to AVAILABLE.

        Returns:
            The updated schedule. Refusals carry an ``error`` object with ``code``,
            ``message`` and ``field``.
        """
        try:
            sid = _require_text(schedule_id, "schedule_id")
            svc = _norm_date(service_date, "service_date") if service_date is not None else None
            w_start = _norm_clock(window_start, "window_start") if window_start is not None else None
            w_end = _norm_clock(window_end, "window_end") if window_end is not None else None
            vehicle = _require_text(vehicle_id, "vehicle_id") if vehicle_id is not None else None
            driver = _require_text(driver_id, "driver_id") if driver_id is not None else None
            containers = _require_int(container_count, "container_count", 1) if container_count is not None else None
            crew = _require_str_list(crew_names, "crew_names") if crew_names is not None else None
            seals = _require_str_list(seal_ids, "seal_ids") if seal_ids is not None else None
        except ValueError as exc:
            return _error("invalid_argument", str(exc), "payload")

        sched = self.config.schedules.get(sid)
        if sched is None:
            return _error("unknown_schedule", f"no schedule {sid} is stored", "schedule_id")
        if sched.status == "CANCELLED":
            return _error("schedule_cancelled", f"schedule {sid} is already CANCELLED", "schedule_id")
        if sched.status == "EXECUTED":
            return _error(
                "schedule_executed",
                f"schedule {sid} already has pickup custody recorded",
                "schedule_id",
            )
        request = self._current_request(sched.pickup_request_id)
        if request is None:
            return _error(
                "request_missing",
                f"pickup request {sched.pickup_request_id} is no longer stored",
                "schedule_id",
            )
        if request.version != sched.pickup_request_version:
            return _error(
                "request_superseded",
                f"pickup request {sched.pickup_request_id} current version {request.version} supersedes the "
                f"scheduled version {sched.pickup_request_version}; re-plan against the current version",
                "schedule_id",
            )
        if request.status == "CANCELLED":
            return _error(
                "request_cancelled",
                f"pickup request {sched.pickup_request_id} current version {request.version} is CANCELLED",
                "schedule_id",
            )

        new_svc = svc if svc is not None else sched.service_date
        new_start = w_start if w_start is not None else sched.window_start
        new_end = w_end if w_end is not None else sched.window_end
        new_vehicle = vehicle if vehicle is not None else sched.vehicle_id
        new_driver = driver if driver is not None else sched.driver_id
        new_containers = containers if containers is not None else sched.container_count
        new_crew = crew if crew is not None else list(sched.crew_names)
        new_seals = seals if seals is not None else list(sched.seal_ids)

        problem = self._validate_schedule_fields(
            request,
            new_svc,
            new_start,
            new_end,
            new_vehicle,
            new_driver,
            new_containers,
            new_seals,
            ignore_schedule_id=sid,
            previous_seal_ids=list(sched.seal_ids),
        )
        if problem is not None:
            return problem

        snapshot = self.config.model_dump()
        try:
            old_seals = list(sched.seal_ids)
            self._create_or_update_seals(sid, new_seals, old_seals)
            sched.service_date = new_svc
            sched.window_start = new_start
            sched.window_end = new_end
            sched.vehicle_id = new_vehicle
            sched.driver_id = new_driver
            sched.container_count = new_containers
            sched.crew_names = new_crew
            sched.seal_ids = list(new_seals)
            sched.window_exception = new_svc != request.requested_pickup_date
            MainModel(**self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = MainModel(**snapshot)
            return _error("invalid_payload", str(exc), "payload")
        return self._schedule_out(sched)

    @tool
    def cancel_pickup_schedule(self, schedule_id: str) -> dict:
        """Release a planned run and its reserved seals before pickup.

        Sets the schedule status to CANCELLED, returns every seal it holds to AVAILABLE with
        no assigned schedule, and frees the vehicle and driver for that service date. Custody
        and wire records are untouched.

        Args:
            schedule_id: PLANNED schedule to release, from get_transport_status.

        Returns:
            The cancelled schedule with an empty ``seal_ids``. Refusals carry an ``error``
            object with ``code``, ``message`` and ``field``.
        """
        sid = schedule_id if isinstance(schedule_id, str) else ""
        sched = self.config.schedules.get(sid)
        if sched is None:
            return _error("unknown_schedule", f"no schedule {schedule_id} is stored", "schedule_id")
        if sched.status == "CANCELLED":
            return _error("schedule_cancelled", f"schedule {sid} is already CANCELLED", "schedule_id")
        if sched.status == "EXECUTED":
            return _error(
                "schedule_executed",
                f"schedule {sid} already has pickup custody recorded",
                "schedule_id",
            )
        for seal_id in list(sched.seal_ids):
            seal = self.config.seals.get(seal_id)
            if seal is not None and seal.status == "ISSUED" and seal.assigned_schedule_id == sid:
                seal.status = "AVAILABLE"
                seal.assigned_schedule_id = None
        sched.seal_ids = []
        sched.status = "CANCELLED"
        return self._schedule_out(sched)

    # -- pickup custody -----------------------------------------------------

    def _validate_pickup_custody(
        self,
        sched: PickupSchedule,
        request: PickupRequestVersion,
        picked_up_at: str,
        asset_count: int,
        container_count: int,
        seal_number: str,
        seal_intact: bool,
        allow_stock_seal: bool,
        allow_date_deviation: bool = False,
    ) -> Optional[dict]:
        problem = self._site_error(request)
        if problem is not None:
            return problem
        if _parse_instant(picked_up_at, "picked_up_at") > self._now_dt():
            return _error(
                "pickup_in_future",
                f"picked_up_at {picked_up_at} is later than current_time {self._now()}",
                "picked_up_at",
            )
        if _parse_instant(picked_up_at, "picked_up_at") < _parse_instant(request.submitted_at, "submitted_at"):
            return _error(
                "pickup_before_request",
                f"picked_up_at {picked_up_at} precedes the request submission at {request.submitted_at}",
                "picked_up_at",
            )
        local_date = _local_date_of(picked_up_at)
        if local_date != sched.service_date and not allow_date_deviation:
            return _error(
                "outside_service_date",
                f"picked_up_at local date {local_date} does not match schedule service_date {sched.service_date}",
                "picked_up_at",
            )
        if asset_count < 0:
            return _error("invalid_asset_count", "asset_count must be at least 0", "asset_count")
        if container_count < 1:
            return _error("invalid_container_count", "container_count must be at least 1", "container_count")
        seal = self.config.seals.get(seal_number)
        if seal is None:
            return _error("unknown_seal", f"seal {seal_number} is not a listed seal stock row", "seal_number")
        holding = seal.assigned_schedule_id == sched.schedule_id and seal.status in ("ISSUED", "APPLIED")
        if not holding:
            if not (allow_stock_seal and seal.status == "AVAILABLE"):
                return _error(
                    "seal_not_issued",
                    f"seal {seal_number} is not issued to schedule {sched.schedule_id}",
                    "seal_number",
                )
        return None

    @tool
    def record_pickup_custody(
        self,
        schedule_id: str,
        picked_up_at: str,
        asset_count: int,
        container_count: int,
        seal_number: str,
        seal_intact: bool,
        released_by_name: str,
    ) -> dict:
        """Record the sealed custody actually taken at SITE-TVH-01 for a planned schedule.

        Requires a PLANNED schedule built against the request's current REQUESTED version that
        names the HOSPITAL_LOADING site SITE-TVH-01. The pickup instant must not be in the
        future, must not precede the request submission, and its America/Boise local date must
        equal the schedule service date. The sealing seal must be one issued to this schedule
        or an AVAILABLE stock seal taken at the dock, and is then held by the schedule.
        Recording marks the schedule EXECUTED and the seal APPLIED when intact or RETIRED when
        not.

        Args:
            schedule_id: PLANNED schedule being executed, from get_transport_status.
            picked_up_at: ISO 8601 UTC instant custody changed hands.
            asset_count: Quantity actually counted at the dock.
            container_count: Containers actually handed over, at least 1.
            seal_number: The sealing seal applied, from the seals issued to this schedule or an AVAILABLE stock seal.
            seal_intact: Whether the applied seal was undamaged; false retires the seal.
            released_by_name: Name of the hospital person who released the assets.

        Returns:
            The pickup custody record with ``custody_id`` and ``state`` RECORDED, usable by
            export_pickup_receipt. Refusals carry an ``error`` object with ``code``,
            ``message`` and ``field``.
        """
        try:
            sid = _require_text(schedule_id, "schedule_id")
            picked = _norm_instant(picked_up_at, "picked_up_at")
            count = _require_int(asset_count, "asset_count", 0)
            containers = _require_int(container_count, "container_count", 1)
            seal_number_c = _require_text(seal_number, "seal_number")
            intact = _require_bool(seal_intact, "seal_intact")
            released = _require_text(released_by_name, "released_by_name")
        except ValueError as exc:
            return _error("invalid_argument", str(exc), "payload")

        sched = self.config.schedules.get(sid)
        if sched is None:
            return _error("unknown_schedule", f"no schedule {sid} is stored", "schedule_id")
        if sched.status == "CANCELLED":
            return _error("schedule_cancelled", f"schedule {sid} is already CANCELLED", "schedule_id")
        if sched.status == "EXECUTED":
            return _error(
                "schedule_executed",
                f"schedule {sid} already has pickup custody recorded; use correct_pickup_custody",
                "schedule_id",
            )
        request = self._current_request(sched.pickup_request_id)
        if request is None:
            return _error(
                "request_missing",
                f"pickup request {sched.pickup_request_id} is no longer stored",
                "schedule_id",
            )
        if request.version != sched.pickup_request_version:
            return _error(
                "request_superseded",
                f"pickup request {sched.pickup_request_id} current version {request.version} supersedes the "
                f"scheduled version {sched.pickup_request_version}; re-plan against the current version",
                "schedule_id",
            )
        if request.status == "CANCELLED":
            return _error(
                "request_cancelled",
                f"pickup request {sched.pickup_request_id} current version {request.version} is CANCELLED",
                "schedule_id",
            )
        problem = self._validate_pickup_custody(
            sched, request, picked, count, containers, seal_number_c, intact, allow_stock_seal=True
        )
        if problem is not None:
            return problem

        custody_id = self._alloc_custody_id(sched.pickup_request_id)
        row = PickupCustody(
            custody_id=custody_id,
            version=1,
            schedule_id=sid,
            pickup_request_id=sched.pickup_request_id,
            pickup_request_version=sched.pickup_request_version,
            picked_up_at=picked,
            asset_count=count,
            container_count=containers,
            seal_number=seal_number_c,
            seal_intact=intact,
            released_by_name=released,
            service_date_deviation=_local_date_of(picked) != sched.service_date,
            state="RECORDED",
        )
        snapshot = self.config.model_dump()
        try:
            self.config.pickup_custody[f"{custody_id}::1"] = row
            sched.status = "EXECUTED"
            if seal_number_c not in sched.seal_ids:
                sched.seal_ids.append(seal_number_c)
            seal = self.config.seals[seal_number_c]
            seal.status = "APPLIED" if intact else "RETIRED"
            seal.assigned_schedule_id = sid if intact else None
            MainModel(**self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = MainModel(**snapshot)
            return _error("invalid_payload", str(exc), "payload")
        return self._custody_out(row)

    @tool
    def correct_pickup_custody(
        self,
        custody_id: str,
        picked_up_at: str,
        asset_count: int,
        container_count: int,
        seal_number: str,
        seal_intact: bool,
        released_by_name: str,
    ) -> dict:
        """Append a corrected pickup custody version so wrong dock evidence is never exported.

        Re-runs the record_pickup_custody checks against the schedule: the instant may not
        follow current_time, and it must not precede the submission of the request version
        this custody cites, so a later revision or cancellation cannot invalidate a correction.
        A corrected America/Boise pickup date that differs from the planned service date is
        accepted and flagged with ``service_date_deviation``, which lets export_pickup_receipt
        emit a VOID version on the old receipt business ID plus a new business ID. Earlier
        versions stay readable. A previously recorded intact seal returns to AVAILABLE when
        replaced; a seal recorded not intact stays RETIRED. The replacement seal must be a
        seal of this schedule or an AVAILABLE stock seal, which is then applied or retired.

        Args:
            custody_id: Custody record to correct, from get_transport_status.
            picked_up_at: Corrected ISO 8601 UTC pickup instant.
            asset_count: Corrected counted quantity.
            container_count: Corrected container count, at least 1.
            seal_number: Corrected sealing seal number.
            seal_intact: Corrected seal intactness.
            released_by_name: Corrected hospital releaser name.

        Returns:
            The new custody version with ``state`` RECORDED. Refusals carry an ``error``
            object with ``code``, ``message`` and ``field``.
        """
        try:
            cid = _require_text(custody_id, "custody_id")
            picked = _norm_instant(picked_up_at, "picked_up_at")
            count = _require_int(asset_count, "asset_count", 0)
            containers = _require_int(container_count, "container_count", 1)
            seal_number_c = _require_text(seal_number, "seal_number")
            intact = _require_bool(seal_intact, "seal_intact")
            released = _require_text(released_by_name, "released_by_name")
        except ValueError as exc:
            return _error("invalid_argument", str(exc), "payload")

        current = self._current_pickup_custody(cid)
        if current is None:
            return _error("unknown_custody", f"no pickup custody {cid} is stored", "custody_id")
        sched = self.config.schedules.get(current.schedule_id)
        if sched is None:
            return _error(
                "unknown_schedule",
                f"schedule {current.schedule_id} for custody {cid} is no longer stored",
                "custody_id",
            )
        request = self.config.pickup_requests.get(
            f"{current.pickup_request_id}::{current.pickup_request_version}"
        )
        if request is None:
            stored = self._requests_for(current.pickup_request_id)
            request = stored[0] if stored else None
        if request is None:
            return _error(
                "request_missing",
                f"pickup request {current.pickup_request_id} is no longer stored",
                "custody_id",
            )
        if _parse_instant(picked, "picked_up_at") < _parse_instant(request.submitted_at, "submitted_at"):
            return _error(
                "pickup_before_request",
                f"picked_up_at {picked} precedes the submission of pickup request "
                f"{request.pickup_request_id} version {request.version} at {request.submitted_at}",
                "picked_up_at",
            )
        if _parse_instant(picked, "picked_up_at") > self._now_dt():
            return _error(
                "pickup_in_future",
                f"picked_up_at {picked} is later than current_time {self._now()}",
                "picked_up_at",
            )
        problem = self._validate_pickup_custody(
            sched,
            request,
            picked,
            count,
            containers,
            seal_number_c,
            intact,
            allow_stock_seal=True,
            allow_date_deviation=True,
        )
        if problem is not None:
            return problem

        new_version = current.version + 1
        row = PickupCustody(
            custody_id=cid,
            version=new_version,
            schedule_id=current.schedule_id,
            pickup_request_id=current.pickup_request_id,
            pickup_request_version=current.pickup_request_version,
            picked_up_at=picked,
            asset_count=count,
            container_count=containers,
            seal_number=seal_number_c,
            seal_intact=intact,
            released_by_name=released,
            service_date_deviation=_local_date_of(picked) != sched.service_date,
            state="RECORDED",
        )
        snapshot = self.config.model_dump()
        try:
            if seal_number_c not in sched.seal_ids:
                sched.seal_ids.append(seal_number_c)
            # Release the seal this version replaces.
            if current.seal_number != seal_number_c:
                old = self.config.seals.get(current.seal_number)
                if (
                    old is not None
                    and old.status == "APPLIED"
                    and old.assigned_schedule_id == current.schedule_id
                ):
                    old.status = "AVAILABLE"
                    old.assigned_schedule_id = None
            new_seal = self.config.seals.get(seal_number_c)
            if new_seal is not None:
                new_seal.status = "APPLIED" if intact else "RETIRED"
                new_seal.assigned_schedule_id = current.schedule_id if intact else None
            self.config.pickup_custody[f"{cid}::{new_version}"] = row
            MainModel(**self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = MainModel(**snapshot)
            return _error("invalid_payload", str(exc), "payload")
        return self._custody_out(row)

    # -- receipts -----------------------------------------------------------

    def _confirmation_citing(self, receipt_id: str) -> Optional[DeliveryConfirmation]:
        for row in self._current_deliveries().values():
            if row.pickup_receipt_id == receipt_id and row.status == "DELIVERED":
                return row
        return None

    @tool
    def export_pickup_receipt(self, custody_id: str, corrects_receipt_id: Optional[str] = None) -> dict:
        """Export the pickup_receipt wire for Treasure Valley Health from current custody.

        Builds the wire from the current pickup custody version: site_id is always
        SITE-TVH-01 and picked_up_at, asset_count, seal_number and seal_intact come from
        custody. Omit ``corrects_receipt_id`` to issue a receipt when none is current; supply
        the current PICKED_UP receipt ID to correct it. A change of picked-up local date or
        asset count voids the old business ID and issues a new ``-R`` business ID; any other
        change keeps the ID at version + 1. A current DELIVERED confirmation blocks a
        subject-change reissue.

        Args:
            custody_id: Custody record whose current version is the evidence, from get_transport_status.
            corrects_receipt_id: Current PICKED_UP receipt business ID being corrected or
                replaced; omit to issue a receipt when none is current.

        Returns:
            The new pickup receipt wire version with ``pickup_receipt_id``, ``version`` and
            ``status``. Refusals carry an ``error`` object with ``code``, ``message`` and ``field``.
        """
        cid = custody_id if isinstance(custody_id, str) else ""
        custody = self._current_pickup_custody(cid)
        if custody is None:
            return _error("unknown_custody", f"no pickup custody {cid} is stored", "custody_id")
        if not isinstance(custody.pickup_request_id, str) or not custody.pickup_request_id:
            return _error("unknown_custody", f"pickup custody {cid} has no pickup request", "custody_id")

        sched = self.config.schedules.get(custody.schedule_id)
        if sched is None:
            return _error(
                "unknown_schedule",
                f"schedule {custody.schedule_id} for custody {cid} is no longer stored",
                "custody_id",
            )
        if custody.pickup_request_version < 1:
            return _error("subject_mismatch", "custody has no requested version", "custody_id")
        cited = self.config.pickup_requests.get(
            f"{custody.pickup_request_id}::{custody.pickup_request_version}"
        )
        if cited is None:
            stored = self._requests_for(custody.pickup_request_id)
            cited = stored[0] if stored else None
        if cited is None:
            return _error(
                "request_missing",
                f"pickup request {custody.pickup_request_id} is no longer stored",
                "custody_id",
            )
        problem = self._site_error(cited)
        if problem is not None:
            return problem
        current_request = self._current_request(custody.pickup_request_id)
        if current_request is not None:
            problem = self._site_error(current_request)
            if problem is not None:
                return problem
        seal_row = self.config.seals.get(custody.seal_number)
        if (
            seal_row is None
            or seal_row.status not in ("APPLIED", "RETIRED")
            or seal_row.assigned_schedule_id not in (None, custody.schedule_id)
        ):
            return _error(
                "seal_not_issued",
                f"seal {custody.seal_number} recorded on custody {cid} is not held by schedule "
                f"{custody.schedule_id}",
                "custody_id",
            )

        if corrects_receipt_id is not None and not isinstance(corrects_receipt_id, str):
            return _error("invalid_argument", "corrects_receipt_id must be a string", "corrects_receipt_id")

        projected = {
            "pickup_request_id": custody.pickup_request_id,
            "site_id": cited.site_id,
            "picked_up_at": custody.picked_up_at,
            "asset_count": custody.asset_count,
            "seal_number": custody.seal_number,
            "seal_intact": custody.seal_intact,
        }
        now = self._now()

        current_for_request = self._receipt_for_request(custody.pickup_request_id)

        target: Optional[PickupReceipt] = None
        if corrects_receipt_id is not None:
            versions = self._receipt_versions(corrects_receipt_id)
            if not versions:
                return _error(
                    "unknown_receipt",
                    f"no pickup receipt {corrects_receipt_id} is stored",
                    "corrects_receipt_id",
                )
            latest = versions[-1]
            if latest.pickup_request_id != custody.pickup_request_id:
                return _error(
                    "subject_mismatch",
                    f"pickup receipt {corrects_receipt_id} belongs to request {latest.pickup_request_id}, "
                    f"not {custody.pickup_request_id}",
                    "corrects_receipt_id",
                )
            if latest.status != "PICKED_UP":
                return _error(
                    "receipt_void",
                    f"pickup receipt {corrects_receipt_id} current version {latest.version} is VOID; "
                    f"omit corrects_receipt_id to issue a new receipt",
                    "corrects_receipt_id",
                )
            target = latest
            if current_for_request is None or current_for_request.pickup_receipt_id != corrects_receipt_id:
                return _error(
                    "subject_mismatch",
                    f"pickup receipt {corrects_receipt_id} is not the current PICKED_UP receipt for "
                    f"{custody.pickup_request_id}",
                    "corrects_receipt_id",
                )
        else:
            if current_for_request is not None:
                return _error(
                    "receipt_exists",
                    f"pickup request {custody.pickup_request_id} already has current receipt "
                    f"{current_for_request.pickup_receipt_id}; supply corrects_receipt_id to correct or replace it",
                    "corrects_receipt_id",
                )

        snapshot = self.config.model_dump()
        try:
            if target is not None:
                subject_changed = (
                    _local_date_of(target.picked_up_at) != _local_date_of(projected["picked_up_at"])
                    or target.asset_count != projected["asset_count"]
                    or target.site_id != projected["site_id"]
                )
                if not subject_changed:
                    same = (
                        target.seal_number == projected["seal_number"]
                        and target.seal_intact == projected["seal_intact"]
                        and target.picked_up_at == projected["picked_up_at"]
                    )
                    if same:
                        return _error(
                            "no_change",
                            f"projected pickup receipt equals current version {target.version} of "
                            f"{target.pickup_receipt_id}",
                            "custody_id",
                        )
                    new_row = PickupReceipt(
                        pickup_receipt_id=target.pickup_receipt_id,
                        version=target.version + 1,
                        supersedes_version=target.version,
                        pickup_request_id=target.pickup_request_id,
                        site_id=projected["site_id"],
                        picked_up_at=projected["picked_up_at"],
                        asset_count=projected["asset_count"],
                        seal_number=projected["seal_number"],
                        seal_intact=projected["seal_intact"],
                        status="PICKED_UP",
                        custody_id=cid,
                        custody_version=custody.version,
                        exported_at=now,
                    )
                else:
                    citing = self._confirmation_citing(target.pickup_receipt_id)
                    if citing is not None:
                        return _error(
                            "confirmation_cites_receipt",
                            f"delivery confirmation {citing.delivery_id} still cites receipt "
                            f"{target.pickup_receipt_id}; void it first",
                            "corrects_receipt_id",
                        )
                    void_row = PickupReceipt(
                        pickup_receipt_id=target.pickup_receipt_id,
                        version=target.version + 1,
                        supersedes_version=target.version,
                        pickup_request_id=target.pickup_request_id,
                        site_id=target.site_id,
                        picked_up_at=target.picked_up_at,
                        asset_count=target.asset_count,
                        seal_number=target.seal_number,
                        seal_intact=target.seal_intact,
                        status="VOID",
                        custody_id=target.custody_id,
                        custody_version=target.custody_version,
                        exported_at=now,
                    )
                    next_id = self._next_business_id(
                        target.pickup_receipt_id,
                        [r.pickup_receipt_id for r in self.config.pickup_receipts.values()],
                    )
                    new_row = PickupReceipt(
                        pickup_receipt_id=next_id,
                        version=1,
                        supersedes_version=None,
                        pickup_request_id=projected["pickup_request_id"],
                        site_id=projected["site_id"],
                        picked_up_at=projected["picked_up_at"],
                        asset_count=projected["asset_count"],
                        seal_number=projected["seal_number"],
                        seal_intact=projected["seal_intact"],
                        status="PICKED_UP",
                        custody_id=cid,
                        custody_version=custody.version,
                        exported_at=now,
                    )
                    self.config.pickup_receipts[
                        f"{void_row.pickup_receipt_id}::{void_row.version}"
                    ] = void_row
            else:
                base_id = f"PR-{self._request_suffix(custody.pickup_request_id)}"
                next_id = self._next_business_id(
                    base_id, [r.pickup_receipt_id for r in self.config.pickup_receipts.values()]
                )
                new_row = PickupReceipt(
                    pickup_receipt_id=next_id,
                    version=1,
                    supersedes_version=None,
                    pickup_request_id=projected["pickup_request_id"],
                    site_id=projected["site_id"],
                    picked_up_at=projected["picked_up_at"],
                    asset_count=projected["asset_count"],
                    seal_number=projected["seal_number"],
                    seal_intact=projected["seal_intact"],
                    status="PICKED_UP",
                    custody_id=cid,
                    custody_version=custody.version,
                    exported_at=now,
                )

            self.config.pickup_receipts[f"{new_row.pickup_receipt_id}::{new_row.version}"] = new_row
            custody.state = "EXPORTED"
            MainModel(**self.config.model_dump())
            self._mark_custody_earlier_versions(cid, custody.version)
        except Exception as exc:  # pragma: no cover - defensive
            self.config = MainModel(**snapshot)
            return _error("invalid_payload", str(exc), "payload")
        return self._receipt_wire(new_row)

    def _mark_custody_earlier_versions(self, custody_id: str, current_version: int) -> None:
        for row in self.config.pickup_custody.values():
            if row.custody_id == custody_id and row.version < current_version:
                row.state = "EXPORTED"

    @tool
    def void_pickup_receipt(self, pickup_receipt_id: str) -> dict:
        """Withdraw a current PICKED_UP pickup receipt without issuing a replacement.

        Appends version + 1 with the same wire values and status VOID, keeping every earlier
        version readable. Refused while a current DELIVERED delivery confirmation cites the
        receipt: void that confirmation first. A later export_pickup_receipt for the same
        request creates a new business ID at version 1.

        Args:
            pickup_receipt_id: Current receipt business ID from list_pickup_receipts.

        Returns:
            The void receipt wire with ``version`` and ``status`` VOID. Refusals carry an
            ``error`` object with ``code``, ``message`` and ``field``.
        """
        rid = pickup_receipt_id if isinstance(pickup_receipt_id, str) else ""
        versions = self._receipt_versions(rid)
        if not versions:
            return _error("unknown_receipt", f"no pickup receipt {rid} is stored", "pickup_receipt_id")
        current = versions[-1]
        if current.status == "VOID":
            return _error(
                "already_void",
                f"pickup receipt {rid} current version {current.version} is already VOID",
                "pickup_receipt_id",
            )
        citing = self._confirmation_citing(rid)
        if citing is not None:
            return _error(
                "confirmation_cites_receipt",
                f"delivery confirmation {citing.delivery_id} still cites receipt {rid}; void it first",
                "pickup_receipt_id",
            )
        row = PickupReceipt(
            pickup_receipt_id=current.pickup_receipt_id,
            version=current.version + 1,
            supersedes_version=current.version,
            pickup_request_id=current.pickup_request_id,
            site_id=current.site_id,
            picked_up_at=current.picked_up_at,
            asset_count=current.asset_count,
            seal_number=current.seal_number,
            seal_intact=current.seal_intact,
            status="VOID",
            custody_id=current.custody_id,
            custody_version=current.custody_version,
            exported_at=self._now(),
        )
        self.config.pickup_receipts[f"{row.pickup_receipt_id}::{row.version}"] = row
        return self._receipt_wire(row)

    @tool
    def list_pickup_receipts(
        self,
        pickup_receipt_id: Optional[str] = None,
        pickup_request_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List every exported pickup receipt version with its wire values and currentness.

        Read-only. Versions are ordered by pickup_receipt_id then version ascending; each row
        carries ``is_current`` true only for the highest version of that business ID, including
        a current VOID version.

        Args:
            pickup_receipt_id: Restrict to one receipt business ID and all of its versions.
            pickup_request_id: Restrict to receipts issued for one pickup request.
            status: Restrict to PICKED_UP or VOID versions.

        Returns:
            ``{"pickup_receipts": [...], "count": n}``; an empty array when nothing matches.
            Refusals carry an ``error`` object with ``code``, ``message`` and ``field``.
        """
        if status is not None and status not in RECEIPT_STATUSES:
            return _error("invalid_status", "status must be PICKED_UP or VOID", "status")
        rows = sorted(
            self.config.pickup_receipts.values(),
            key=lambda r: (r.pickup_receipt_id, r.version),
        )
        current_map = {r.pickup_receipt_id: r.version for r in rows}
        out = []
        for row in rows:
            if pickup_receipt_id is not None and row.pickup_receipt_id != pickup_receipt_id:
                continue
            if pickup_request_id is not None and row.pickup_request_id != pickup_request_id:
                continue
            if status is not None and row.status != status:
                continue
            payload = self._receipt_wire(row)
            payload["is_current"] = current_map[row.pickup_receipt_id] == row.version
            out.append(payload)
        return {"pickup_receipts": out, "count": len(out)}

    # -- delivery -----------------------------------------------------------

    def _request_suffix(self, request_id: str) -> str:
        m = re.search(r"(\d{4}-\d{4})", request_id)
        if m:
            return m.group(1)
        return request_id

    @tool
    def record_delivery_custody(
        self,
        pickup_request_id: str,
        received_at: str,
        seal_number: str,
        seal_intact: bool,
        asset_count: int,
        condition: Literal["INTACT", "DAMAGED", "MISSING"],
        exception_note: Optional[str],
        received_by_name: str,
    ) -> dict:
        """Record what actually arrived at SITE-BAR-02 for a picked-up request.

        Requires current pickup custody for the request and refuses a second delivery custody
        record (correct the existing one instead). The receipt instant may not precede the
        pickup instant or follow current_time. A non-empty ``exception_note`` is required when
        the seal is not intact, the condition is DAMAGED or MISSING, or the observed seal
        differs from the applied seal; null means no delivery exception.

        Args:
            pickup_request_id: Request business ID whose pickup this delivery follows.
            received_at: ISO 8601 UTC instant the load was received at SITE-BAR-02.
            seal_number: Seal number observed on the container at destination.
            seal_intact: Whether the observed seal was undamaged.
            asset_count: Quantity actually handed over at the ITAD dock.
            condition: INTACT, DAMAGED or MISSING.
            exception_note: Delivery exception description, or null when there is none.
            received_by_name: Name of the ITAD person signing for the load.

        Returns:
            The delivery custody record with ``delivery_custody_id`` and ``state`` RECORDED.
            Refusals carry an ``error`` object with ``code``, ``message`` and ``field``.
        """
        try:
            rid = _require_text(pickup_request_id, "pickup_request_id")
            received = _norm_instant(received_at, "received_at")
            seal_c = _require_text(seal_number, "seal_number")
            intact = _require_bool(seal_intact, "seal_intact")
            count = _require_int(asset_count, "asset_count", 0)
            if condition not in CONDITIONS:
                raise ValueError(f"condition must be one of {CONDITIONS}")
            note = _norm_note(exception_note)
            received_by = _require_text(received_by_name, "received_by_name")
        except ValueError as exc:
            return _error("invalid_argument", str(exc), "payload")

        pickup = self._current_pickup_custody_for_request(rid)
        if pickup is None:
            return _error(
                "pickup_required",
                f"no pickup custody exists for {rid}; record the pickup before the delivery",
                "pickup_request_id",
            )
        existing = self._delivery_custody_for_request(rid)
        if existing is not None:
            return _error(
                "delivery_exists",
                f"delivery custody {existing.delivery_custody_id} already exists for {rid}; correct it instead",
                "pickup_request_id",
            )
        problem = self._validate_delivery_custody(
            pickup, received, seal_c, intact, count, condition, note
        )
        if problem is not None:
            return problem

        dc_id = self._alloc_delivery_custody_id(rid)
        row = DeliveryCustody(
            delivery_custody_id=dc_id,
            version=1,
            pickup_request_id=rid,
            received_at=received,
            seal_number=seal_c,
            seal_intact=intact,
            asset_count=count,
            condition=condition,
            exception_note=note,
            received_by_name=received_by,
            state="RECORDED",
        )
        self.config.delivery_custody[f"{dc_id}::1"] = row
        return self._delivery_custody_out(row)

    def _validate_delivery_custody(
        self,
        pickup: PickupCustody,
        received_at: str,
        seal_number: str,
        seal_intact: bool,
        asset_count: int,
        condition: str,
        exception_note: Optional[str],
    ) -> Optional[dict]:
        if _parse_instant(received_at, "received_at") < _parse_instant(pickup.picked_up_at, "picked_up_at"):
            return _error(
                "received_before_pickup",
                f"received_at {received_at} precedes pickup at {pickup.picked_up_at}",
                "received_at",
            )
        if _parse_instant(received_at, "received_at") > self._now_dt():
            return _error(
                "received_in_future",
                f"received_at {received_at} is later than current_time {self._now()}",
                "received_at",
            )
        if asset_count < 0:
            return _error("invalid_asset_count", "asset_count must be at least 0", "asset_count")
        if condition not in CONDITIONS:
            return _error("invalid_condition", f"condition must be one of {CONDITIONS}", "condition")
        note = exception_note.strip() if isinstance(exception_note, str) else ""
        reasons = []
        if not seal_intact:
            reasons.append("seal_intact is false")
        if condition != "INTACT":
            reasons.append(f"condition is {condition}")
        if seal_number != pickup.seal_number:
            reasons.append(f"observed seal {seal_number} differs from the applied seal {pickup.seal_number}")
        if reasons and not note:
            return _error(
                "exception_note_required",
                "; ".join(reasons) + " requires a non-null exception_note",
                "exception_note",
            )
        return None

    @tool
    def correct_delivery_custody(
        self,
        delivery_custody_id: str,
        received_at: str,
        seal_number: str,
        seal_intact: bool,
        asset_count: int,
        condition: Literal["INTACT", "DAMAGED", "MISSING"],
        exception_note: Optional[str],
        received_by_name: str,
    ) -> dict:
        """Append a corrected delivery custody version so wrong evidence is never exported.

        Re-runs every record_delivery_custody check against the pickup instant and current_time.
        Earlier versions stay readable, and a correction after export keeps the current
        confirmation in place until export_delivery_confirmation runs again.

        Args:
            delivery_custody_id: Delivery custody record to correct, from get_transport_status.
            received_at: Corrected ISO 8601 UTC receipt instant.
            seal_number: Corrected observed seal number.
            seal_intact: Corrected seal intactness.
            asset_count: Corrected handed-over quantity.
            condition: INTACT, DAMAGED or MISSING.
            exception_note: Corrected exception note, or null when there is no exception.
            received_by_name: Corrected receiving party name.

        Returns:
            The new delivery custody version with ``state`` RECORDED. Refusals carry an
            ``error`` object with ``code``, ``message`` and ``field``.
        """
        try:
            did = _require_text(delivery_custody_id, "delivery_custody_id")
            received = _norm_instant(received_at, "received_at")
            seal_c = _require_text(seal_number, "seal_number")
            intact = _require_bool(seal_intact, "seal_intact")
            count = _require_int(asset_count, "asset_count", 0)
            if condition not in CONDITIONS:
                raise ValueError(f"condition must be one of {CONDITIONS}")
            note = _norm_note(exception_note)
            received_by = _require_text(received_by_name, "received_by_name")
        except ValueError as exc:
            return _error("invalid_argument", str(exc), "payload")

        current = self._current_delivery_custody(did)
        if current is None:
            return _error(
                "unknown_delivery_custody",
                f"no delivery custody {did} is stored",
                "delivery_custody_id",
            )
        pickup = self._current_pickup_custody_for_request(current.pickup_request_id)
        if pickup is None:
            return _error(
                "pickup_required",
                f"no pickup custody exists for {current.pickup_request_id}",
                "delivery_custody_id",
            )
        problem = self._validate_delivery_custody(
            pickup, received, seal_c, intact, count, condition, note
        )
        if problem is not None:
            return problem

        new_version = current.version + 1
        row = DeliveryCustody(
            delivery_custody_id=did,
            version=new_version,
            pickup_request_id=current.pickup_request_id,
            received_at=received,
            seal_number=seal_c,
            seal_intact=intact,
            asset_count=count,
            condition=condition,
            exception_note=note,
            received_by_name=received_by,
            state="RECORDED",
        )
        self.config.delivery_custody[f"{did}::{new_version}"] = row
        return self._delivery_custody_out(row)

    @tool
    def export_delivery_confirmation(
        self, delivery_custody_id: str, corrects_delivery_id: Optional[str] = None
    ) -> dict:
        """Export the delivery_confirmation wire for Boise Asset Recovery from current custody.

        Requires the current delivery custody version and a current PICKED_UP pickup receipt for
        the same request. The receipt instant must not precede the receipt's picked-up instant,
        the handed-over count must not exceed the receipted count, and a broken or mismatched
        seal or non-INTACT condition needs a non-null exception note. Omit
        ``corrects_delivery_id`` to issue a confirmation when none is current; supply the
        current DELIVERED confirmation ID to correct it. A change of received local date or
        asset count voids the old business ID and issues a new ``-R`` business ID.

        Args:
            delivery_custody_id: Delivery custody record whose current version is the evidence.
            corrects_delivery_id: Current DELIVERED confirmation business ID being corrected or
                replaced; omit to issue a confirmation when none is current.

        Returns:
            The new delivery confirmation wire with ``delivery_id``, ``version``,
            ``pickup_receipt_id`` and ``status``. Refusals carry an ``error`` object with
            ``code``, ``message`` and ``field``.
        """
        did = delivery_custody_id if isinstance(delivery_custody_id, str) else ""
        custody = self._current_delivery_custody(did)
        if custody is None:
            return _error(
                "unknown_delivery_custody", f"no delivery custody {did} is stored", "delivery_custody_id"
            )
        if corrects_delivery_id is not None and not isinstance(corrects_delivery_id, str):
            return _error("invalid_argument", "corrects_delivery_id must be a string", "corrects_delivery_id")

        receipt = self._receipt_for_request(custody.pickup_request_id)
        if receipt is None:
            any_receipt = [
                r for r in self.config.pickup_receipts.values()
                if r.pickup_request_id == custody.pickup_request_id
            ]
            if any_receipt:
                latest = sorted(any_receipt, key=lambda r: (r.pickup_receipt_id, r.version))[-1]
                return _error(
                    "receipt_void",
                    f"current pickup receipt {latest.pickup_receipt_id} version {latest.version} is VOID for "
                    f"{custody.pickup_request_id}; re-export the pickup receipt first",
                    "delivery_custody_id",
                )
            return _error(
                "receipt_required",
                f"no current PICKED_UP pickup receipt exists for {custody.pickup_request_id}; "
                f"export the pickup receipt first",
                "delivery_custody_id",
            )

        if _parse_instant(custody.received_at, "received_at") < _parse_instant(receipt.picked_up_at, "picked_up_at"):
            return _error(
                "received_before_receipt",
                f"received_at {custody.received_at} precedes the receipted pickup at {receipt.picked_up_at}",
                "received_at",
            )
        if custody.asset_count > receipt.asset_count:
            return _error(
                "count_exceeds_receipt",
                f"handed-over count {custody.asset_count} exceeds the receipted count {receipt.asset_count}",
                "asset_count",
            )
        note = custody.exception_note.strip() if isinstance(custody.exception_note, str) else ""
        if custody.seal_number != receipt.seal_number and not (custody.seal_intact is False and note):
            return _error(
                "seal_mismatch",
                f"observed seal {custody.seal_number} differs from the receipted seal {receipt.seal_number}; "
                f"record seal_intact false with a non-null exception_note",
                "seal_number",
            )
        if (not custody.seal_intact or custody.condition != "INTACT") and not note:
            return _error(
                "exception_note_required",
                "a broken seal or non-INTACT condition requires a non-null exception_note",
                "exception_note",
            )
        if not custody.seal_intact and receipt.seal_intact and not note:
            return _error(
                "exception_note_required",
                "a seal that is not intact at delivery requires a non-null exception_note",
                "exception_note",
            )

        projected = {
            "pickup_request_id": custody.pickup_request_id,
            "pickup_receipt_id": receipt.pickup_receipt_id,
            "received_at": custody.received_at,
            "site_id": ITAD_SITE,
            "seal_number": custody.seal_number,
            "seal_intact": custody.seal_intact,
            "asset_count": custody.asset_count,
            "condition": custody.condition,
            "exception_note": custody.exception_note,
        }
        now = self._now()

        target: Optional[DeliveryConfirmation] = None
        if corrects_delivery_id is not None:
            versions = self._delivery_versions(corrects_delivery_id)
            if not versions:
                return _error(
                    "unknown_confirmation",
                    f"no delivery confirmation {corrects_delivery_id} is stored",
                    "corrects_delivery_id",
                )
            latest = versions[-1]
            if latest.pickup_request_id != custody.pickup_request_id:
                return _error(
                    "subject_mismatch",
                    f"delivery confirmation {corrects_delivery_id} belongs to request "
                    f"{latest.pickup_request_id}, not {custody.pickup_request_id}",
                    "corrects_delivery_id",
                )
            if latest.status != "DELIVERED":
                return _error(
                    "confirmation_void",
                    f"delivery confirmation {corrects_delivery_id} current version {latest.version} is VOID; "
                    f"omit corrects_delivery_id to issue a new confirmation",
                    "corrects_delivery_id",
                )
            target = latest
        else:
            current_for_request = self._delivery_for_request(custody.pickup_request_id)
            if current_for_request is not None:
                return _error(
                    "confirmation_exists",
                    f"pickup request {custody.pickup_request_id} already has current confirmation "
                    f"{current_for_request.delivery_id}; supply corrects_delivery_id to correct or replace it",
                    "corrects_delivery_id",
                )

        snapshot = self.config.model_dump()
        try:
            if target is not None:
                subject_changed = (
                    _local_date_of(target.received_at) != _local_date_of(projected["received_at"])
                    or target.asset_count != projected["asset_count"]
                    or target.site_id != projected["site_id"]
                )
                if not subject_changed:
                    same = (
                        target.pickup_receipt_id == projected["pickup_receipt_id"]
                        and target.seal_number == projected["seal_number"]
                        and target.seal_intact == projected["seal_intact"]
                        and target.condition == projected["condition"]
                        and (target.exception_note or None) == (projected["exception_note"] or None)
                        and target.received_at == projected["received_at"]
                    )
                    if same:
                        return _error(
                            "no_change",
                            f"projected delivery confirmation equals current version {target.version} of "
                            f"{target.delivery_id}",
                            "delivery_custody_id",
                        )
                    new_row = DeliveryConfirmation(
                        delivery_id=target.delivery_id,
                        version=target.version + 1,
                        supersedes_version=target.version,
                        pickup_request_id=projected["pickup_request_id"],
                        pickup_receipt_id=projected["pickup_receipt_id"],
                        received_at=projected["received_at"],
                        site_id=projected["site_id"],
                        seal_number=projected["seal_number"],
                        seal_intact=projected["seal_intact"],
                        asset_count=projected["asset_count"],
                        condition=projected["condition"],
                        exception_note=projected["exception_note"],
                        status="DELIVERED",
                        custody_id=did,
                        custody_version=custody.version,
                        exported_at=now,
                    )
                else:
                    void_row = DeliveryConfirmation(
                        delivery_id=target.delivery_id,
                        version=target.version + 1,
                        supersedes_version=target.version,
                        pickup_request_id=target.pickup_request_id,
                        pickup_receipt_id=target.pickup_receipt_id,
                        received_at=target.received_at,
                        site_id=target.site_id,
                        seal_number=target.seal_number,
                        seal_intact=target.seal_intact,
                        asset_count=target.asset_count,
                        condition=target.condition,
                        exception_note=target.exception_note,
                        status="VOID",
                        custody_id=target.custody_id,
                        custody_version=target.custody_version,
                        exported_at=now,
                    )
                    base_id = f"DEL-{self._request_suffix(custody.pickup_request_id)}"
                    next_id = self._next_business_id(
                        base_id, [r.delivery_id for r in self.config.delivery_confirmations.values()]
                    )
                    new_row = DeliveryConfirmation(
                        delivery_id=next_id,
                        version=1,
                        supersedes_version=None,
                        pickup_request_id=projected["pickup_request_id"],
                        pickup_receipt_id=projected["pickup_receipt_id"],
                        received_at=projected["received_at"],
                        site_id=projected["site_id"],
                        seal_number=projected["seal_number"],
                        seal_intact=projected["seal_intact"],
                        asset_count=projected["asset_count"],
                        condition=projected["condition"],
                        exception_note=projected["exception_note"],
                        status="DELIVERED",
                        custody_id=did,
                        custody_version=custody.version,
                        exported_at=now,
                    )
                    self.config.delivery_confirmations[
                        f"{void_row.delivery_id}::{void_row.version}"
                    ] = void_row
            else:
                base_id = f"DEL-{self._request_suffix(custody.pickup_request_id)}"
                next_id = self._next_business_id(
                    base_id, [r.delivery_id for r in self.config.delivery_confirmations.values()]
                )
                new_row = DeliveryConfirmation(
                    delivery_id=next_id,
                    version=1,
                    supersedes_version=None,
                    pickup_request_id=projected["pickup_request_id"],
                    pickup_receipt_id=projected["pickup_receipt_id"],
                    received_at=projected["received_at"],
                    site_id=projected["site_id"],
                    seal_number=projected["seal_number"],
                    seal_intact=projected["seal_intact"],
                    asset_count=projected["asset_count"],
                    condition=projected["condition"],
                    exception_note=projected["exception_note"],
                    status="DELIVERED",
                    custody_id=did,
                    custody_version=custody.version,
                    exported_at=now,
                )

            self.config.delivery_confirmations[
                f"{new_row.delivery_id}::{new_row.version}"
            ] = new_row
            custody.state = "EXPORTED"
            for row in self.config.delivery_custody.values():
                if row.delivery_custody_id == did and row.version < custody.version:
                    row.state = "EXPORTED"
            MainModel(**self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = MainModel(**snapshot)
            return _error("invalid_payload", str(exc), "payload")
        return self._delivery_wire(new_row)

    @tool
    def void_delivery_confirmation(self, delivery_id: str) -> dict:
        """Withdraw a current DELIVERED delivery confirmation.

        Appends version + 1 with the same wire values and status VOID, keeping every earlier
        version readable, so the pickup receipt it cites can later be corrected or voided and
        the delivery re-evidenced under a new delivery ID.

        Args:
            delivery_id: Current confirmation business ID from list_delivery_confirmations.

        Returns:
            The void confirmation wire with ``version`` and ``status`` VOID. Refusals carry an
            ``error`` object with ``code``, ``message`` and ``field``.
        """
        did = delivery_id if isinstance(delivery_id, str) else ""
        versions = self._delivery_versions(did)
        if not versions:
            return _error("unknown_confirmation", f"no delivery confirmation {did} is stored", "delivery_id")
        current = versions[-1]
        if current.status == "VOID":
            return _error(
                "already_void",
                f"delivery confirmation {did} current version {current.version} is already VOID",
                "delivery_id",
            )
        row = DeliveryConfirmation(
            delivery_id=current.delivery_id,
            version=current.version + 1,
            supersedes_version=current.version,
            pickup_request_id=current.pickup_request_id,
            pickup_receipt_id=current.pickup_receipt_id,
            received_at=current.received_at,
            site_id=current.site_id,
            seal_number=current.seal_number,
            seal_intact=current.seal_intact,
            asset_count=current.asset_count,
            condition=current.condition,
            exception_note=current.exception_note,
            status="VOID",
            custody_id=current.custody_id,
            custody_version=current.custody_version,
            exported_at=self._now(),
        )
        self.config.delivery_confirmations[f"{row.delivery_id}::{row.version}"] = row
        return self._delivery_wire(row)

    @tool
    def list_delivery_confirmations(
        self,
        delivery_id: Optional[str] = None,
        pickup_request_id: Optional[str] = None,
        pickup_receipt_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List every exported delivery confirmation version with wire values and currentness.

        Read-only. Versions are ordered by delivery_id then version ascending; each row carries
        ``is_current`` true only for the highest version of that business ID.

        Args:
            delivery_id: Restrict to one confirmation business ID and all of its versions.
            pickup_request_id: Restrict to confirmations for one pickup request.
            pickup_receipt_id: Restrict to confirmations citing one pickup receipt.
            status: Restrict to DELIVERED or VOID versions.

        Returns:
            ``{"delivery_confirmations": [...], "count": n}``; an empty array when nothing
            matches. Refusals carry an ``error`` object with ``code``, ``message`` and ``field``.
        """
        if status is not None and status not in DELIVERY_STATUSES:
            return _error("invalid_status", "status must be DELIVERED or VOID", "status")
        rows = sorted(
            self.config.delivery_confirmations.values(),
            key=lambda r: (r.delivery_id, r.version),
        )
        current_map = {r.delivery_id: r.version for r in rows}
        out = []
        for row in rows:
            if delivery_id is not None and row.delivery_id != delivery_id:
                continue
            if pickup_request_id is not None and row.pickup_request_id != pickup_request_id:
                continue
            if pickup_receipt_id is not None and row.pickup_receipt_id != pickup_receipt_id:
                continue
            if status is not None and row.status != status:
                continue
            payload = self._delivery_wire(row)
            payload["is_current"] = current_map[row.delivery_id] == row.version
            out.append(payload)
        return {"delivery_confirmations": out, "count": len(out)}

    # -- consolidated read --------------------------------------------------

    @tool
    def get_transport_status(self, pickup_request_id: str) -> dict:
        """Return one pickup request's whole custody picture in a single read.

        Read-only. Includes the current request wire (or null when unknown) plus every
        schedule, pickup custody version, pickup receipt version, delivery custody version and
        delivery confirmation version related to that request, in creation order. Wire rows
        carry ``is_current`` for their business ID; unrelated requests are never included.

        Args:
            pickup_request_id: Request business ID from list_pickup_requests.

        Returns:
            An object with ``pickup_request``, ``schedules``, ``pickup_custody``,
            ``pickup_receipts``, ``delivery_custody`` and ``delivery_confirmations`` arrays.
            An unknown request returns an ``error`` object with code ``unknown_request``.
        """
        rid = pickup_request_id if isinstance(pickup_request_id, str) else ""
        if not rid or rid not in {r.pickup_request_id for r in self.config.pickup_requests.values()}:
            return _error(
                "unknown_request",
                f"no pickup request {pickup_request_id} is stored",
                "pickup_request_id",
            )
        current = self._current_request(rid)
        assert current is not None
        schedules = [
            self._schedule_out(s)
            for s in sorted(self.config.schedules.values(), key=lambda s: s.schedule_id)
            if s.pickup_request_id == rid
        ]
        custody_rows = self._pickup_custody_versions(rid)
        current_custody: Dict[str, int] = {}
        for row in custody_rows:
            current_custody[row.custody_id] = max(current_custody.get(row.custody_id, 0), row.version)
        custody_out = []
        for row in custody_rows:
            payload = self._custody_out(row)
            payload["is_current"] = current_custody[row.custody_id] == row.version
            custody_out.append(payload)

        receipt_rows = sorted(
            [r for r in self.config.pickup_receipts.values() if r.pickup_request_id == rid],
            key=lambda r: (r.pickup_receipt_id, r.version),
        )
        receipt_current = {r.pickup_receipt_id: r.version for r in receipt_rows}
        receipts_out = []
        for row in receipt_rows:
            payload = self._receipt_wire(row)
            payload["is_current"] = receipt_current[row.pickup_receipt_id] == row.version
            receipts_out.append(payload)

        dc_rows = sorted(
            [r for r in self.config.delivery_custody.values() if r.pickup_request_id == rid],
            key=lambda r: (r.delivery_custody_id, r.version),
        )
        dc_current: Dict[str, int] = {}
        for row in dc_rows:
            dc_current[row.delivery_custody_id] = max(
                dc_current.get(row.delivery_custody_id, 0), row.version
            )
        dc_out = []
        for row in dc_rows:
            payload = self._delivery_custody_out(row)
            payload["is_current"] = dc_current[row.delivery_custody_id] == row.version
            dc_out.append(payload)

        del_rows = sorted(
            [r for r in self.config.delivery_confirmations.values() if r.pickup_request_id == rid],
            key=lambda r: (r.delivery_id, r.version),
        )
        del_current = {r.delivery_id: r.version for r in del_rows}
        del_out = []
        for row in del_rows:
            payload = self._delivery_wire(row)
            payload["is_current"] = del_current[row.delivery_id] == row.version
            del_out.append(payload)

        return {
            "pickup_request": self._request_out(current, True),
            "schedules": schedules,
            "pickup_custody": custody_out,
            "pickup_receipts": receipts_out,
            "delivery_custody": dc_out,
            "delivery_confirmations": del_out,
        }


TOOL_CLASS = SnakeRiverSecureLogistics
