"""SeasideHatchery — hatchery production manager console for the 2026 ESVA-OYSTER-2026 season.

Cape Charles, Virginia. Calendar dates are evaluated in America/New_York; every locally
recorded timestamp is ISO 8601 UTC.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/New_York")
SPECIES = "CRASSOSTREA_VIRGINICA"
SEASON_START = date(2026, 3, 1)
SEASON_END = date(2026, 11, 30)
SIZE_GRADES = ("SEED", "SMALL", "MARKET")
ORDER_STATUSES = ("SUBMITTED", "ACCEPTED", "CANCELLED")
SHIPMENT_STATUSES = ("IN_TRANSIT", "VOID")
CERT_TYPES = ("BATCH_HEALTH", "FACILITY_BIOSECURITY")
TEST_METHODS = ("HISTOLOGY_FTM", "HISTOLOGY_PCR")
PROGRAM_STATUSES = ("Enrolled", "BMP-Compliant", "Biosecure Product")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

class _Refusal(Exception):
    """Internal refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _order_key(order_id: object, version: object) -> str:
    return f"{order_id}::v{version}"


def _shipment_key(shipment_id: object, version: object) -> str:
    return f"{shipment_id}::v{version}"


def _parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fmt_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_date(ts: str) -> date:
    return _parse_ts(ts).astimezone(LOCAL_TZ).date()


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a non-empty string.", field)
    return value


def _optional_str(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_str(value, field)


def _require_int(value: object, field: str, positive: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer (got {value!r}).", field)
    if positive and value <= 0:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a positive integer (got {value}).", field)
    return value


def _require_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a number (got {value!r}).", field)
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a positive finite number (got {value!r}).", field)
    return number


def _require_enum(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be one of {', '.join(allowed)} (got {value!r}).",
            field,
        )
    return value


def _require_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be a calendar date formatted YYYY-MM-DD (got {value!r}).",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} is not a valid calendar date: {value!r}.", field)


def _stored_date(value: str) -> date:
    return date.fromisoformat(value)


def _unique_strings(value: object, field: str) -> List[str]:
    if not isinstance(value, list) or not value:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a non-empty array of strings.", field)
    seen: List[str] = []
    for item in value:
        text = _require_str(item, field)
        if text not in seen:
            seen.append(text)
    return seen


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------

class SeedOrder(BaseModel):
    order_id: str = Field(default="", description="Farm-owned seed-order business ID preserved verbatim.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version for an order_id is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Null for version 1, otherwise exactly version - 1.")
    farm_lease_id: str = Field(default="", description="Farm/customer reference such as VA-ES-0142, preserved verbatim.")
    species: Literal["CRASSOSTREA_VIRGINICA"] = Field(default=SPECIES, description="Constant CRASSOSTREA_VIRGINICA.")
    seed_count: int = Field(default=1, ge=1, description="Exact integer seed count, not bushels.")
    size_grade: Literal["SEED", "SMALL", "MARKET"] = Field(default="SEED", description="Seed size grade.")
    requested_ship_date: str = Field(default="2026-03-01", description="Requested dispatch date YYYY-MM-DD in America/New_York.")
    status: Literal["SUBMITTED", "ACCEPTED", "CANCELLED"] = Field(default="SUBMITTED", description="Farm wire status.")
    received_at: str = Field(default="2026-04-15T13:00:00Z", description="Local receipt timestamp, ISO 8601 UTC.")
    local_review_status: Literal["PENDING", "ACCEPTED", "EXCEPTION"] = Field(default="PENDING", description="Hatchery local review state.")
    local_review_reason: Optional[str] = Field(default=None, description="Operator exception reason; null when not set.")
    local_reviewed_at: Optional[str] = Field(default=None, description="Local review timestamp ISO 8601 UTC; null before review.")


class SeedShipment(BaseModel):
    shipment_id: str = Field(default="", description="Hatchery-owned shipment business ID; versioning is by this ID.")
    order_id: str = Field(default="", description="Received seed-order business ID cited by this shipment.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Null for version 1, otherwise exactly version - 1.")
    hatchery_lot_id: str = Field(default="", description="Producing hatchery seed lot ID carried as wire hatchery_lot_id.")
    species: Literal["CRASSOSTREA_VIRGINICA"] = Field(default=SPECIES, description="Constant CRASSOSTREA_VIRGINICA.")
    seed_count: int = Field(default=1, ge=1, description="Exact integer seed count committed to this shipment.")
    size_grade: Literal["SEED", "SMALL", "MARKET"] = Field(default="SEED", description="Seed size grade; matches the order and lot.")
    ship_date: str = Field(default="2026-03-01", description="Calendar dispatch date YYYY-MM-DD in America/New_York.")
    disease_certificate_id: Optional[str] = Field(default=None, description="Optional certificate reference preserved verbatim.")
    status: Literal["IN_TRANSIT", "VOID"] = Field(default="IN_TRANSIT", description="IN_TRANSIT or VOID; RECEIVED is never produced here.")
    exported_at: str = Field(default="2026-04-15T13:00:00Z", description="Local export timestamp ISO 8601 UTC.")
    source_order_version: int = Field(default=1, ge=1, description="Local audit: current order version at export time.")
    seed_did_not_leave_hatchery: Optional[bool] = Field(default=None, description="Null for IN_TRANSIT; on VOID, true releases the commitment.")


class BroodstockLot(BaseModel):
    broodstock_lot_id: str = Field(default="", description="Local broodstock business ID; unique and immutable.")
    species: Literal["CRASSOSTREA_VIRGINICA"] = Field(default=SPECIES, description="Constant CRASSOSTREA_VIRGINICA.")
    source_location: str = Field(default="", description="Collection source location for traceability.")
    genetic_background: str = Field(default="", description="Genetic line or background, e.g. wild diploid.")
    collection_date: str = Field(default="2026-03-01", description="Calendar collection date YYYY-MM-DD in America/New_York.")
    adult_count: int = Field(default=1, ge=1, description="Exact positive adult oyster count.")
    conditioning_start_date: str = Field(default="2026-03-01", description="Calendar conditioning start date YYYY-MM-DD.")
    created_at: str = Field(default="2026-04-15T13:00:00Z", description="Local creation timestamp ISO 8601 UTC.")


class LarvalLot(BaseModel):
    larval_lot_id: str = Field(default="", description="Local larval-lot business ID; unique and immutable.")
    spawn_code: str = Field(default="", description="Spawn event code used for traceback.")
    spawn_date: str = Field(default="2026-03-01", description="Calendar spawn date YYYY-MM-DD in America/New_York.")
    broodstock_lot_ids: List[str] = Field(default_factory=list, description="Existing broodstock lots used in the spawn.")
    tank_volume_liters: float = Field(default=1.0, gt=0, description="Larval tank volume in liters; positive.")
    initial_larval_count: int = Field(default=1, ge=1, description="Exact positive initial larval count.")
    set_date: str = Field(default="2026-03-01", description="Calendar set date YYYY-MM-DD; on or after spawn_date.")
    created_at: str = Field(default="2026-04-15T13:00:00Z", description="Local creation timestamp ISO 8601 UTC.")


class HatcherySeedLot(BaseModel):
    hatchery_lot_id: str = Field(default="", description="Local hatchery seed-lot ID; appears as wire hatchery_lot_id.")
    species: Literal["CRASSOSTREA_VIRGINICA"] = Field(default=SPECIES, description="Constant CRASSOSTREA_VIRGINICA.")
    source_larval_lot_ids: List[str] = Field(default_factory=list, description="Existing larval lots tracing to broodstock.")
    set_date: str = Field(default="2026-03-01", description="Calendar set date YYYY-MM-DD; on or after every source set date.")
    grade_date: str = Field(default="2026-03-01", description="Calendar grading date YYYY-MM-DD; on or after set_date.")
    size_grade: Literal["SEED", "SMALL", "MARKET"] = Field(default="SEED", description="Seed size grade of the graded lot.")
    initial_count: int = Field(default=1, ge=1, description="Exact positive initial seed count.")
    created_at: str = Field(default="2026-04-15T13:00:00Z", description="Local creation timestamp ISO 8601 UTC.")


class DiseaseCertificate(BaseModel):
    certificate_id: str = Field(default="", description="Local or external-preserved certificate reference.")
    certificate_type: Literal["BATCH_HEALTH", "FACILITY_BIOSECURITY"] = Field(default="BATCH_HEALTH", description="Certificate evidence type.")
    species: Literal["CRASSOSTREA_VIRGINICA"] = Field(default=SPECIES, description="Constant CRASSOSTREA_VIRGINICA.")
    hatchery_lot_id: Optional[str] = Field(default=None, description="Local hatchery-lot reference; null for facility-wide evidence.")
    issuing_authority: str = Field(default="", description="Approved pathologist, laboratory or VIMS-supported program identity.")
    sample_date: Optional[str] = Field(default=None, description="Batch-health sample date YYYY-MM-DD; null otherwise.")
    sample_size: Optional[int] = Field(default=None, ge=1, description="Batch-health sample size; 60 when present.")
    test_method: Optional[Literal["HISTOLOGY_FTM", "HISTOLOGY_PCR"]] = Field(default=None, description="Batch-health test method; null otherwise.")
    result: Optional[str] = Field(default=None, description="Batch-health result such as NEGATIVE; null otherwise.")
    program_status: Optional[Literal["Enrolled", "BMP-Compliant", "Biosecure Product"]] = Field(default=None, description="Facility biosecurity program status; null otherwise.")
    health_history_years: Optional[int] = Field(default=None, ge=0, description="Facility health-history years; 3 or more for Biosecure Product.")
    created_at: str = Field(default="2026-04-15T13:00:00Z", description="Local creation timestamp ISO 8601 UTC.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-04-15T13:00:00+00:00", description="Runtime clock, ISO 8601 UTC; 09:00 EDT 2026-04-15 at opening.")
    seed_orders: Dict[str, SeedOrder] = Field(default_factory=dict, description="Received seed-order versions keyed by order_id and version.")
    seed_shipments: Dict[str, SeedShipment] = Field(default_factory=dict, description="Exported shipment versions keyed by shipment_id and version.")
    broodstock_lots: Dict[str, BroodstockLot] = Field(default_factory=dict, description="Local broodstock lots keyed by broodstock_lot_id.")
    larval_lots: Dict[str, LarvalLot] = Field(default_factory=dict, description="Local spawn/larval lots keyed by larval_lot_id.")
    hatchery_lots: Dict[str, HatcherySeedLot] = Field(default_factory=dict, description="Graded hatchery seed lots keyed by hatchery_lot_id.")
    disease_certificates: Dict[str, DiseaseCertificate] = Field(default_factory=dict, description="Local certificate evidence keyed by certificate_id.")


DATABASE_SCHEMA = [
    SeedOrder,
    SeedShipment,
    BroodstockLot,
    LarvalLot,
    HatcherySeedLot,
    DiseaseCertificate,
    MainModel,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/seed_orders",
        "/seed_shipments",
        "/broodstock_lots",
        "/larval_lots",
        "/hatchery_lots",
        "/disease_certificates",
    ],
    "advance": [],
    "protected": [],
    "collections": {},
}


_IMMUTABLE_FIELDS = {
    "seed_orders": [
        "order_id", "version", "predecessor_version", "farm_lease_id", "species",
        "seed_count", "size_grade", "requested_ship_date", "status", "received_at",
    ],
    "seed_shipments": [
        "shipment_id", "order_id", "version", "predecessor_version", "hatchery_lot_id",
        "species", "seed_count", "size_grade", "ship_date", "disease_certificate_id",
        "status", "exported_at", "source_order_version", "seed_did_not_leave_hatchery",
    ],
    "broodstock_lots": [
        "broodstock_lot_id", "species", "source_location", "genetic_background",
        "collection_date", "adult_count", "conditioning_start_date", "created_at",
    ],
    "larval_lots": [
        "larval_lot_id", "spawn_code", "spawn_date", "broodstock_lot_ids",
        "tank_volume_liters", "initial_larval_count", "set_date", "created_at",
    ],
    "hatchery_lots": [
        "hatchery_lot_id", "species", "source_larval_lot_ids", "set_date",
        "grade_date", "size_grade", "initial_count", "created_at",
    ],
    "disease_certificates": [
        "certificate_id", "certificate_type", "species", "hatchery_lot_id",
        "issuing_authority", "sample_date", "sample_size", "test_method", "result",
        "program_status", "health_history_years", "created_at",
    ],
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cross-record invariants of authored state without mutating it.

    Args:
        before: State dump before the authored edit.
        after: Candidate state dump after the authored edit.
        mode: Authoring mode supplied by the host ("seed" or "advance").

    Raises:
        ValueError: If identity keys, version chains or record links are broken.
    """
    orders = after.get("seed_orders") or {}
    for key, rec in orders.items():
        if not isinstance(rec, dict):
            raise ValueError(f"seed order {key}: record must be an object")
        expected = _order_key(rec.get("order_id"), rec.get("version"))
        if key != expected:
            raise ValueError(
                f"seed order {key}: stored under {key!r} but order_id {rec.get('order_id')!r} "
                f"version {rec.get('version')!r} require key {expected!r}"
            )
        version = rec.get("version")
        pred = rec.get("predecessor_version")
        if version == 1:
            if pred is not None:
                raise ValueError(f"seed order {key}: predecessor_version must be null for version 1, got {pred!r}")
        else:
            if pred != version - 1:
                raise ValueError(f"seed order {key}: predecessor_version must be {version - 1}, got {pred!r}")
            if _order_key(rec.get("order_id"), pred) not in orders:
                raise ValueError(
                    f"seed order {key}: predecessor version {pred} of {rec.get('order_id')!r} is missing; "
                    f"import version {version - 1} first"
                )

    shipments = after.get("seed_shipments") or {}
    for key, rec in shipments.items():
        if not isinstance(rec, dict):
            raise ValueError(f"seed shipment {key}: record must be an object")
        expected = _shipment_key(rec.get("shipment_id"), rec.get("version"))
        if key != expected:
            raise ValueError(
                f"seed shipment {key}: stored under {key!r} but shipment_id {rec.get('shipment_id')!r} "
                f"version {rec.get('version')!r} require key {expected!r}"
            )
        version = rec.get("version")
        pred = rec.get("predecessor_version")
        if version == 1:
            if pred is not None:
                raise ValueError(f"seed shipment {key}: predecessor_version must be null for version 1, got {pred!r}")
        else:
            if pred != version - 1:
                raise ValueError(f"seed shipment {key}: predecessor_version must be {version - 1}, got {pred!r}")
            if _shipment_key(rec.get("shipment_id"), pred) not in shipments:
                raise ValueError(
                    f"seed shipment {key}: predecessor version {pred} of {rec.get('shipment_id')!r} is missing"
                )
        if rec.get("status") == "RECEIVED":
            raise ValueError(
                f"seed shipment {key}: status 'RECEIVED' is farm custody and cannot be authored here; "
                f"use 'IN_TRANSIT' or 'VOID'"
            )

    broodstock = after.get("broodstock_lots") or {}
    larval = after.get("larval_lots") or {}
    lots = after.get("hatchery_lots") or {}
    certs = after.get("disease_certificates") or {}

    for key, rec in larval.items():
        if not isinstance(rec, dict):
            raise ValueError(f"larval lot {key}: record must be an object")
        for bid in rec.get("broodstock_lot_ids") or []:
            if bid not in broodstock:
                raise ValueError(
                    f"larval lot {key}: broodstock_lot_ids references unknown broodstock lot {bid!r}; "
                    f"create that broodstock lot first"
                )
    for key, rec in lots.items():
        if not isinstance(rec, dict):
            raise ValueError(f"hatchery lot {key}: record must be an object")
        if not rec.get("source_larval_lot_ids"):
            raise ValueError(f"hatchery lot {key}: source_larval_lot_ids must name at least one existing larval lot")
        for lid in rec.get("source_larval_lot_ids") or []:
            if lid not in larval:
                raise ValueError(
                    f"hatchery lot {key}: source_larval_lot_ids references unknown larval lot {lid!r}; "
                    f"create that larval lot first"
                )
    known_order_ids = {rec.get("order_id") for rec in orders.values() if isinstance(rec, dict)}
    for key, rec in shipments.items():
        if not isinstance(rec, dict):
            continue
        if rec.get("order_id") not in known_order_ids:
            raise ValueError(
                f"seed shipment {key}: order_id {rec.get('order_id')!r} has no received seed order; "
                f"import that order first"
            )
        if rec.get("hatchery_lot_id") not in lots:
            raise ValueError(
                f"seed shipment {key}: hatchery_lot_id {rec.get('hatchery_lot_id')!r} does not exist; "
                f"create that hatchery lot first"
            )
    for key, rec in certs.items():
        if not isinstance(rec, dict):
            raise ValueError(f"disease certificate {key}: record must be an object")
        lot_id = rec.get("hatchery_lot_id")
        if lot_id is not None and lot_id not in lots:
            raise ValueError(
                f"disease certificate {key}: hatchery_lot_id {lot_id!r} does not exist; "
                f"use null for facility-wide evidence or an existing hatchery lot"
            )

    for collection, fields in _IMMUTABLE_FIELDS.items():
        old_rows = before.get(collection) or {}
        new_rows = after.get(collection) or {}
        for key, record in old_rows.items():
            if not isinstance(record, dict):
                continue
            updated = new_rows.get(key)
            if not isinstance(updated, dict):
                raise ValueError(f"{collection} {key}: existing record cannot be removed or re-identified")
            for field in fields:
                if record.get(field) != updated.get(field):
                    raise ValueError(
                        f"{collection} {key}: field {field!r} is immutable; was {record.get(field)!r}, "
                        f"would become {updated.get(field)!r}; write a new version or record instead"
                    )


# ---------------------------------------------------------------------------
# derived (read-only) helpers
# ---------------------------------------------------------------------------

def _current_shipments(model: MainModel) -> Dict[str, SeedShipment]:
    latest: Dict[str, SeedShipment] = {}
    for rec in model.seed_shipments.values():
        current = latest.get(rec.shipment_id)
        if current is None or rec.version > current.version:
            latest[rec.shipment_id] = rec
    return latest


def _committed_totals(model: MainModel, exclude: Optional[str] = None):
    """Return (lot_committed, order_committed) seed counts from current committed shipments."""
    lot_totals: Dict[str, int] = {}
    order_totals: Dict[str, int] = {}
    for shipment_id, rec in _current_shipments(model).items():
        if exclude is not None and shipment_id == exclude:
            continue
        committed = rec.status == "IN_TRANSIT" or (
            rec.status == "VOID" and rec.seed_did_not_leave_hatchery is False
        )
        if not committed:
            continue
        lot_totals[rec.hatchery_lot_id] = lot_totals.get(rec.hatchery_lot_id, 0) + rec.seed_count
        order_totals[rec.order_id] = order_totals.get(rec.order_id, 0) + rec.seed_count
    return lot_totals, order_totals


def _current_order(model: MainModel, order_id: str) -> Optional[SeedOrder]:
    versions = [rec for rec in model.seed_orders.values() if rec.order_id == order_id]
    if not versions:
        return None
    return max(versions, key=lambda rec: rec.version)


def _opening_state() -> dict:
    return {
        "current_time": "2026-04-15T13:00:00+00:00",
        "seed_orders": {
            _order_key("SEED-ORD-2026-0003", 1): {
                "order_id": "SEED-ORD-2026-0003",
                "version": 1,
                "predecessor_version": None,
                "farm_lease_id": "VA-ES-0142",
                "species": SPECIES,
                "seed_count": 250000,
                "size_grade": "SEED",
                "requested_ship_date": "2026-05-04",
                "status": "SUBMITTED",
                "received_at": "2026-04-15T13:00:00Z",
                "local_review_status": "PENDING",
                "local_review_reason": None,
                "local_reviewed_at": None,
            }
        },
        "seed_shipments": {},
        "broodstock_lots": {
            "BROOD-2026-004": {
                "broodstock_lot_id": "BROOD-2026-004",
                "species": SPECIES,
                "source_location": "Machipongo, VA",
                "genetic_background": "wild diploid",
                "collection_date": "2025-11-18",
                "adult_count": 1500,
                "conditioning_start_date": "2026-03-02",
                "created_at": "2026-04-15T13:00:00Z",
            },
            "BROOD-2026-005": {
                "broodstock_lot_id": "BROOD-2026-005",
                "species": SPECIES,
                "source_location": "Cape Charles, VA",
                "genetic_background": "selected diploid",
                "collection_date": "2025-12-02",
                "adult_count": 800,
                "conditioning_start_date": "2026-03-16",
                "created_at": "2026-04-15T13:00:00Z",
            },
        },
        "larval_lots": {},
        "hatchery_lots": {},
        "disease_certificates": {},
    }


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class SeasideHatchery:
    """Hatchery production manager console for the 2026 ESVA-OYSTER-2026 season."""

    def __init__(self, config: dict):
        base = _opening_state()
        if config:
            base.update(config)
        self.config = MainModel(**base)

    # -- internal plumbing --------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _now_str(self) -> str:
        return _fmt_utc(self._now())

    def _today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _candidate(self, **updates) -> MainModel:
        data = self.config.model_dump()
        data.update(updates)
        return MainModel(**data)

    def _order_item(self, rec: SeedOrder, current_version: int) -> dict:
        return {
            "order_id": rec.order_id,
            "version": rec.version,
            "predecessor_version": rec.predecessor_version,
            "farm_lease_id": rec.farm_lease_id,
            "species": rec.species,
            "seed_count": rec.seed_count,
            "size_grade": rec.size_grade,
            "requested_ship_date": rec.requested_ship_date,
            "status": rec.status,
            "received_at": rec.received_at,
            "local_review_status": rec.local_review_status,
            "local_review_reason": rec.local_review_reason,
            "local_reviewed_at": rec.local_reviewed_at,
            "is_current": rec.version == current_version,
        }

    def _shipment_item(self, rec: SeedShipment, current_version: int) -> dict:
        return {
            "shipment_id": rec.shipment_id,
            "order_id": rec.order_id,
            "version": rec.version,
            "predecessor_version": rec.predecessor_version,
            "hatchery_lot_id": rec.hatchery_lot_id,
            "species": rec.species,
            "seed_count": rec.seed_count,
            "size_grade": rec.size_grade,
            "ship_date": rec.ship_date,
            "disease_certificate_id": rec.disease_certificate_id,
            "status": rec.status,
            "exported_at": rec.exported_at,
            "is_current": rec.version == current_version,
            "source_order_version": rec.source_order_version,
            "seed_did_not_leave_hatchery": rec.seed_did_not_leave_hatchery,
        }

    def _order_receipt_anchor(self, model: MainModel, order_id: str,
                              current: Optional[SeedShipment], ship_date: str) -> Optional[date]:
        """Local date the ship-date receipt gate anchors to, or None when the gate is waived.

        For a correction of an existing shipment that still cites the same order, the anchor is
        the order version the physical dispatch actually fulfilled: the source_order_version
        recorded by the earliest shipment version citing that order (falling back to the earliest
        received version of the order). That anchor is constant across corrections, so a later
        farm amendment cannot retroactively invalidate or freeze the physical ship_date. When the
        correction repeats the current ship_date and order, the gate is waived entirely. A new
        shipment, or a correction that cites a different order, anchors to that order's current
        receipt date.
        """
        if current is not None and current.order_id == order_id:
            if current.ship_date == ship_date:
                return None
            versions = [rec for rec in model.seed_orders.values() if rec.order_id == order_id]
            if not versions:
                return None
            order_shipment_versions = [
                rec for rec in model.seed_shipments.values()
                if rec.shipment_id == current.shipment_id and rec.order_id == order_id
            ]
            if order_shipment_versions:
                source_version = min(
                    order_shipment_versions, key=lambda rec: rec.version
                ).source_order_version
            else:
                source_version = current.source_order_version
            anchor = next(
                (rec for rec in versions if rec.version == source_version), None
            )
            if anchor is None:
                anchor = min(versions, key=lambda rec: rec.version)
            return _local_date(anchor.received_at)
        order_current = _current_order(model, order_id)
        if order_current is None:
            return None
        return _local_date(order_current.received_at)

    def _lot_available(self, model: MainModel, hatchery_lot_id: str) -> int:
        lot = model.hatchery_lots.get(hatchery_lot_id)
        if lot is None:
            return 0
        lot_totals, _ = _committed_totals(model)
        return max(0, lot.initial_count - lot_totals.get(hatchery_lot_id, 0))

    def _evaluate(self, model: MainModel, shipment_id: Optional[str], order_id: str,
                  hatchery_lot_id: str, species: str, seed_count: int, size_grade: str,
                  ship_d: date, disease_certificate_id: Optional[str],
                  current: Optional[SeedShipment]) -> dict:
        blockers: List[str] = []
        warnings: List[str] = []

        order_current = _current_order(model, order_id)
        lot = model.hatchery_lots.get(hatchery_lot_id)
        has_history = bool(shipment_id) and any(
            rec.shipment_id == shipment_id for rec in model.seed_shipments.values()
        )
        lot_totals, order_totals = _committed_totals(model, exclude=shipment_id if has_history else None)
        order_committed_count = order_totals.get(order_id, 0)
        lot_committed_count = lot_totals.get(hatchery_lot_id, 0)
        order_seed_count = order_current.seed_count if order_current else 0
        lot_initial_count = lot.initial_count if lot else 0
        lot_available = max(0, lot_initial_count - lot_committed_count)
        today = self._today()

        if current is not None and current.status == "VOID":
            blockers.append(
                f"Seed shipment {shipment_id} version {current.version} is VOID and terminal; "
                f"create a new shipment_id for a replacement dispatch."
            )

        if order_current is None:
            blockers.append(f"Seed order {order_id} has not been received.")
        else:
            if order_current.status == "CANCELLED":
                blockers.append(
                    f"Seed order {order_id} version {order_current.version} has wire status CANCELLED."
                )
            if order_current.local_review_status != "ACCEPTED":
                blockers.append(
                    f"Seed order {order_id} version {order_current.version} has local review status "
                    f"{order_current.local_review_status}; review it with ACCEPT before export."
                )
            if order_current.species != species:
                blockers.append(
                    f"Shipment species {species} does not match seed order {order_id} species "
                    f"{order_current.species}."
                )
            if size_grade != order_current.size_grade:
                blockers.append(
                    f"Shipment size_grade {size_grade} does not match seed order {order_id} size_grade "
                    f"{order_current.size_grade}."
                )
            received_local = self._order_receipt_anchor(model, order_id, current, ship_d.isoformat())
            if received_local is not None and ship_d < received_local:
                blockers.append(
                    f"ship_date {ship_d.isoformat()} precedes the order receipt date "
                    f"{received_local.isoformat()}."
                )

        if lot is None:
            blockers.append(f"Hatchery lot {hatchery_lot_id} does not exist.")
        else:
            if lot.species != species:
                blockers.append(
                    f"Shipment species {species} does not match hatchery lot {hatchery_lot_id} species "
                    f"{lot.species}."
                )
            if size_grade != lot.size_grade:
                blockers.append(
                    f"Shipment size_grade {size_grade} does not match hatchery lot {hatchery_lot_id} "
                    f"size_grade {lot.size_grade}."
                )
            if ship_d < _stored_date(lot.grade_date):
                blockers.append(
                    f"ship_date {ship_d.isoformat()} precedes hatchery lot {hatchery_lot_id} grade_date "
                    f"{lot.grade_date}."
                )

        if ship_d < SEASON_START or ship_d > SEASON_END:
            blockers.append(
                f"ship_date {ship_d.isoformat()} is outside the 2026-03-01 through 2026-11-30 season window."
            )
        if ship_d > today:
            blockers.append(
                f"ship_date {ship_d.isoformat()} is after the current local date {today.isoformat()}."
            )

        if lot is not None and seed_count > lot_available:
            blockers.append(
                f"Hatchery lot {hatchery_lot_id} has {lot_available} seed available "
                f"({lot_initial_count} initial, {lot_committed_count} committed); {seed_count} requested."
            )

        if order_current is not None:
            same_order_reduction = (
                current is not None
                and current.order_id == order_id
                and seed_count < current.seed_count
            )
            if not same_order_reduction:
                remaining = order_seed_count - order_committed_count
                if seed_count > remaining:
                    blockers.append(
                        f"Seed order {order_id} version {order_current.version} has {remaining} seed "
                        f"uncommitted of {order_seed_count}; {seed_count} requested."
                    )

        local_cert: Optional[DiseaseCertificate] = None
        if disease_certificate_id is not None:
            local_cert = model.disease_certificates.get(disease_certificate_id)
            if (
                local_cert is not None
                and local_cert.hatchery_lot_id is not None
                and local_cert.hatchery_lot_id != hatchery_lot_id
            ):
                blockers.append(
                    f"Disease certificate {disease_certificate_id} belongs to hatchery lot "
                    f"{local_cert.hatchery_lot_id}, not {hatchery_lot_id}."
                )
        evidence = local_cert
        if evidence is None:
            ordered = sorted(model.disease_certificates.values(), key=lambda c: c.certificate_id)
            evidence = next(
                (c for c in ordered if c.hatchery_lot_id is None or c.hatchery_lot_id == hatchery_lot_id),
                None,
            )
        local_certificate_found = evidence is not None
        if size_grade == "SEED" and not local_certificate_found:
            warnings.append("SEED-grade shipment has no local BATCH_HEALTH or FACILITY_BIOSECURITY certificate.")
        if (
            local_cert is not None
            and local_cert.certificate_type == "BATCH_HEALTH"
            and local_cert.sample_date
            and (ship_d - _stored_date(local_cert.sample_date)).days > 30
        ):
            warnings.append(
                f"Batch-health certificate {local_cert.certificate_id} sample_date "
                f"{local_cert.sample_date} is more than 30 days before ship_date {ship_d.isoformat()}."
            )

        return {
            "eligible": not blockers,
            "blockers": blockers,
            "warnings": warnings,
            "order_current_version": order_current.version if order_current else None,
            "order_seed_count": order_seed_count,
            "order_committed_count": order_committed_count,
            "lot_initial_count": lot_initial_count,
            "lot_committed_count": lot_committed_count,
            "lot_available_count": lot_available,
            "local_certificate_found": local_certificate_found,
        }

    # -- order intake -------------------------------------------------------

    @tool
    def import_seed_order(self, order_id: str, version: int, predecessor_version: Optional[int],
                          farm_lease_id: str, species: str, seed_count: int, size_grade: str,
                          requested_ship_date: str, status: str) -> dict:
        """Import one farm seed-order version from the ESVA-OYSTER-2026 handoff.

        Stores the nine fixed wire keys verbatim as a new read-only version and resets local
        review to PENDING. Version 1 requires predecessor_version null; a later version must be
        the immediate successor naming exactly version - 1. A duplicate, an older version or an
        out-of-sequence version is refused with no write.

        Args:
            order_id: Farm seed-order business ID.
            version: Positive order version; the highest received version for the order is current.
            predecessor_version: Null for version 1, otherwise exactly version - 1.
            farm_lease_id: Farm reference such as VA-ES-0142, preserved verbatim.
            species: Must be CRASSOSTREA_VIRGINICA.
            seed_count: Exact integer seed count, not bushels; must be positive.
            size_grade: SEED, SMALL or MARKET.
            requested_ship_date: Requested dispatch date, YYYY-MM-DD in America/New_York.
            status: SUBMITTED, ACCEPTED or CANCELLED.

        Returns:
            The nine preserved wire fields of the accepted version, or a refusal envelope with
            code CONFLICT or VALIDATION_ERROR; read review state with list_seed_orders.
        """
        try:
            order_id = _require_str(order_id, "order_id")
            version = _require_int(version, "version", positive=True)
            if predecessor_version is not None:
                predecessor_version = _require_int(predecessor_version, "predecessor_version", positive=True)
            farm_lease_id = _require_str(farm_lease_id, "farm_lease_id")
            species = _require_str(species, "species")
            if species != SPECIES:
                raise _Refusal("VALIDATION_ERROR", f"species must be {SPECIES} (got {species!r}).", "species")
            seed_count = _require_int(seed_count, "seed_count", positive=True)
            size_grade = _require_enum(size_grade, "size_grade", SIZE_GRADES)
            requested_ship_date = _require_date(requested_ship_date, "requested_ship_date").isoformat()
            status = _require_enum(status, "status", ORDER_STATUSES)

            if version == 1:
                if predecessor_version is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"predecessor_version must be null for version 1 (got {predecessor_version}).",
                        "predecessor_version",
                    )
            elif predecessor_version != version - 1:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"predecessor_version must be {version - 1} for version {version} "
                    f"(got {predecessor_version!r}).",
                    "predecessor_version",
                )

            payload = {
                "order_id": order_id,
                "version": version,
                "predecessor_version": predecessor_version,
                "farm_lease_id": farm_lease_id,
                "species": species,
                "seed_count": seed_count,
                "size_grade": size_grade,
                "requested_ship_date": requested_ship_date,
                "status": status,
            }

            existing = [rec for rec in self.config.seed_orders.values() if rec.order_id == order_id]
            if existing:
                current = max(existing, key=lambda rec: rec.version)
                duplicate = next((rec for rec in existing if rec.version == version), None)
                if duplicate is not None:
                    same = all(getattr(duplicate, key) == payload[key] for key in payload)
                    if same:
                        raise _Refusal(
                            "CONFLICT",
                            f"Seed order {order_id} version {version} already exists with identical values.",
                            "version",
                        )
                    raise _Refusal(
                        "CONFLICT",
                        f"Seed order {order_id} version {version} already exists with different values; "
                        f"send a new version {current.version + 1} with predecessor_version {current.version}.",
                        "version",
                    )
                if version != current.version + 1:
                    raise _Refusal(
                        "CONFLICT",
                        f"Seed order {order_id} version {version} cannot follow current version "
                        f"{current.version}; the next accepted version is {current.version + 1}.",
                        "version",
                    )
            elif version != 1:
                raise _Refusal(
                    "CONFLICT",
                    f"Seed order {order_id} has no received version; the first accepted version must be 1.",
                    "version",
                )

            record = SeedOrder(
                **payload,
                received_at=self._now_str(),
                local_review_status="PENDING",
                local_review_reason=None,
                local_reviewed_at=None,
            )
            orders = dict(self.config.seed_orders)
            orders[_order_key(order_id, version)] = record.model_dump()
            candidate = self._candidate(seed_orders=orders)
            response = dict(payload)
        except _Refusal as exc:
            return exc.envelope()
        self.config = candidate
        return response

    @tool
    def list_seed_orders(self, order_id: Optional[str] = None, version: Optional[int] = None,
                         include_history: bool = False) -> dict:
        """List received seed-order versions with wire values, currentness and local review metadata.

        Read-only. Without order_id every current version is listed; with include_history true
        all preserved versions are listed. version requires order_id and returns that exact
        version only.

        Args:
            order_id: Optional seed-order business ID; omit to list across orders.
            version: Optional exact version; requires order_id.
            include_history: When true, return every version instead of only current ones.

        Returns:
            Object with items (wire fields plus received_at, local_review_status,
            local_review_reason, local_reviewed_at and is_current, ordered by order_id then
            version) and total; an unknown ID yields an empty items list.
        """
        try:
            if order_id is not None:
                order_id = _require_str(order_id, "order_id")
            if version is not None:
                version = _require_int(version, "version", positive=True)
                if order_id is None:
                    raise _Refusal("VALIDATION_ERROR", "version requires order_id.", "order_id")
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be a boolean.", "include_history")

            records = list(self.config.seed_orders.values())
            if order_id is not None:
                records = [rec for rec in records if rec.order_id == order_id]
            latest: Dict[str, int] = {}
            for rec in records:
                if rec.order_id not in latest or rec.version > latest[rec.order_id]:
                    latest[rec.order_id] = rec.version

            selected: List[SeedOrder] = []
            for rec in records:
                if version is not None and rec.version != version:
                    continue
                if version is None and not include_history and latest[rec.order_id] != rec.version:
                    continue
                selected.append(rec)
            selected.sort(key=lambda rec: (rec.order_id, rec.version))
            items = [self._order_item(rec, latest[rec.order_id]) for rec in selected]
        except _Refusal as exc:
            return exc.envelope()
        return {"items": items, "total": len(items)}

    @tool
    def review_seed_order(self, order_id: str, review_status: str, exception_reason: Optional[str] = None) -> dict:
        """Record the hatchery's local acceptance or exception decision on the current order version.

        ACCEPT requires the current wire status not CANCELLED; FLAG_EXCEPTION requires a
        non-empty exception_reason and succeeds as a negative business outcome. Only local
        metadata changes; wire values and older versions stay untouched, and export requires
        local ACCEPT.

        Args:
            order_id: Seed-order business ID from import_seed_order or list_seed_orders.
            review_status: ACCEPT or FLAG_EXCEPTION.
            exception_reason: Required non-empty text for FLAG_EXCEPTION; omit or null for ACCEPT.

        Returns:
            The current order version with all wire fields plus received_at, local_review_status,
            local_review_reason, local_reviewed_at and is_current, or a refusal envelope.
        """
        try:
            order_id = _require_str(order_id, "order_id")
            review_status = _require_enum(review_status, "review_status", ("ACCEPT", "FLAG_EXCEPTION"))
            if review_status == "ACCEPT":
                reason: Optional[str] = None
            else:
                if not isinstance(exception_reason, str) or exception_reason.strip() == "":
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "exception_reason is required and must be non-empty when review_status is "
                        "FLAG_EXCEPTION.",
                        "exception_reason",
                    )
                reason = exception_reason

            versions = [rec for rec in self.config.seed_orders.values() if rec.order_id == order_id]
            if not versions:
                raise _Refusal("NOT_FOUND", f"Seed order {order_id} has not been received.", "order_id")
            current = max(versions, key=lambda rec: rec.version)
            if review_status == "ACCEPT" and current.status == "CANCELLED":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"Seed order {order_id} version {current.version} has wire status CANCELLED and "
                    f"cannot be locally accepted.",
                    "review_status",
                )

            updated = current.model_copy(update={
                "local_review_status": "ACCEPTED" if review_status == "ACCEPT" else "EXCEPTION",
                "local_review_reason": reason,
                "local_reviewed_at": self._now_str(),
            })
            orders = dict(self.config.seed_orders)
            orders[_order_key(order_id, current.version)] = updated.model_dump()
            candidate = self._candidate(seed_orders=orders)
            response = self._order_item(updated, current.version)
        except _Refusal as exc:
            return exc.envelope()
        self.config = candidate
        return response

    # -- production records -------------------------------------------------

    @tool
    def create_broodstock_lot(self, broodstock_lot_id: str, source_location: str,
                              genetic_background: str, collection_date: str, adult_count: int,
                              conditioning_start_date: str) -> dict:
        """Create an immutable broodstock lot recording source location, genetics and dates.

        collection_date and conditioning_start_date are America/New_York calendar dates that may
        not be after the current local date, and conditioning must start on or after collection.
        Species is fixed to CRASSOSTREA_VIRGINICA. Corrections use a new broodstock_lot_id.

        Args:
            broodstock_lot_id: New local broodstock business ID.
            source_location: Collection source location for RSSBP-style traceability.
            genetic_background: Genetic line or background, e.g. wild diploid.
            collection_date: Collection date, YYYY-MM-DD.
            adult_count: Exact positive adult oyster count.
            conditioning_start_date: Conditioning start date, YYYY-MM-DD, on or after collection.

        Returns:
            The created broodstock record including created_at in UTC, or a refusal envelope with
            code CONFLICT or VALIDATION_ERROR; its ID feeds create_larval_lot.
        """
        try:
            lot_id = _require_str(broodstock_lot_id, "broodstock_lot_id")
            source_location = _require_str(source_location, "source_location")
            genetic_background = _require_str(genetic_background, "genetic_background")
            collected = _require_date(collection_date, "collection_date")
            conditioning = _require_date(conditioning_start_date, "conditioning_start_date")
            adult_count = _require_int(adult_count, "adult_count", positive=True)
            if lot_id in self.config.broodstock_lots:
                raise _Refusal(
                    "CONFLICT",
                    f"Broodstock lot {lot_id} already exists; corrections require a new broodstock_lot_id.",
                    "broodstock_lot_id",
                )
            today = self._today()
            if collected > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"collection_date {collected.isoformat()} is after the current local date {today.isoformat()}.",
                    "collection_date",
                )
            if conditioning < collected:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"conditioning_start_date {conditioning.isoformat()} precedes collection_date "
                    f"{collected.isoformat()}.",
                    "conditioning_start_date",
                )
            if conditioning > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"conditioning_start_date {conditioning.isoformat()} is after the current local date "
                    f"{today.isoformat()}.",
                    "conditioning_start_date",
                )
            record = BroodstockLot(
                broodstock_lot_id=lot_id,
                species=SPECIES,
                source_location=source_location,
                genetic_background=genetic_background,
                collection_date=collected.isoformat(),
                adult_count=adult_count,
                conditioning_start_date=conditioning.isoformat(),
                created_at=self._now_str(),
            )
            lots = dict(self.config.broodstock_lots)
            lots[lot_id] = record.model_dump()
            candidate = self._candidate(broodstock_lots=lots)
            response = record.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        self.config = candidate
        return response

    @tool
    def list_broodstock_lots(self, broodstock_lot_id: Optional[str] = None) -> dict:
        """List broodstock lots and their traceability fields for broodstock selection.

        Read-only. Optionally filters to one broodstock_lot_id.

        Args:
            broodstock_lot_id: Optional broodstock business ID to read.

        Returns:
            Object with items (all broodstock fields, ordered by broodstock_lot_id) and total; an
            unknown ID yields an empty items list.
        """
        try:
            if broodstock_lot_id is not None:
                broodstock_lot_id = _require_str(broodstock_lot_id, "broodstock_lot_id")
            records = sorted(self.config.broodstock_lots.values(), key=lambda rec: rec.broodstock_lot_id)
            if broodstock_lot_id is not None:
                records = [rec for rec in records if rec.broodstock_lot_id == broodstock_lot_id]
            items = [rec.model_dump() for rec in records]
        except _Refusal as exc:
            return exc.envelope()
        return {"items": items, "total": len(items)}

    @tool
    def create_larval_lot(self, larval_lot_id: str, spawn_code: str, spawn_date: str,
                          broodstock_lot_ids: list, tank_volume_liters: float,
                          initial_larval_count: int, set_date: str) -> dict:
        """Create an immutable spawn and larval-rearing record tied to existing broodstock lots.

        Every referenced broodstock_lot_id must already exist, the spawn must fall on or after
        each referenced conditioning start and not after the current local date, and the set date
        must be on or after the spawn date and not after the current local date.

        Args:
            larval_lot_id: New local larval-lot business ID.
            spawn_code: Spawn event code used for traceback.
            spawn_date: Spawn date, YYYY-MM-DD in America/New_York.
            broodstock_lot_ids: Non-empty array of existing broodstock_lot_id strings.
            tank_volume_liters: Positive larval tank volume in liters.
            initial_larval_count: Exact positive initial larval count.
            set_date: Set date, YYYY-MM-DD, on or after spawn_date.

        Returns:
            The created larval lot including created_at in UTC, or a refusal envelope; its ID
            feeds create_hatchery_lot.
        """
        try:
            lot_id = _require_str(larval_lot_id, "larval_lot_id")
            spawn_code = _require_str(spawn_code, "spawn_code")
            spawned = _require_date(spawn_date, "spawn_date")
            brood_ids = _unique_strings(broodstock_lot_ids, "broodstock_lot_ids")
            volume = _require_number(tank_volume_liters, "tank_volume_liters")
            initial_count = _require_int(initial_larval_count, "initial_larval_count", positive=True)
            set_on = _require_date(set_date, "set_date")
            if lot_id in self.config.larval_lots:
                raise _Refusal(
                    "CONFLICT",
                    f"Larval lot {lot_id} already exists; corrections require a new larval_lot_id.",
                    "larval_lot_id",
                )
            today = self._today()
            missing = [bid for bid in brood_ids if bid not in self.config.broodstock_lots]
            if missing:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Unknown broodstock_lot_ids: {', '.join(missing)}; create those broodstock lots first.",
                    "broodstock_lot_ids",
                )
            for bid in brood_ids:
                brood = self.config.broodstock_lots[bid]
                if spawned < _stored_date(brood.conditioning_start_date):
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"spawn_date {spawned.isoformat()} precedes broodstock lot {bid} conditioning start "
                        f"{brood.conditioning_start_date}.",
                        "spawn_date",
                    )
            if spawned > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"spawn_date {spawned.isoformat()} is after the current local date {today.isoformat()}.",
                    "spawn_date",
                )
            if set_on < spawned:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"set_date {set_on.isoformat()} precedes spawn_date {spawned.isoformat()}.",
                    "set_date",
                )
            if set_on > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"set_date {set_on.isoformat()} is after the current local date {today.isoformat()}.",
                    "set_date",
                )
            record = LarvalLot(
                larval_lot_id=lot_id,
                spawn_code=spawn_code,
                spawn_date=spawned.isoformat(),
                broodstock_lot_ids=list(brood_ids),
                tank_volume_liters=volume,
                initial_larval_count=initial_count,
                set_date=set_on.isoformat(),
                created_at=self._now_str(),
            )
            lots = dict(self.config.larval_lots)
            lots[lot_id] = record.model_dump()
            candidate = self._candidate(larval_lots=lots)
            response = record.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        self.config = candidate
        return response

    @tool
    def list_larval_lots(self, larval_lot_id: Optional[str] = None,
                         broodstock_lot_id: Optional[str] = None) -> dict:
        """List larval lots with their broodstock links for traceback to broodstock.

        Read-only. Optionally filters by larval lot or by a broodstock lot used in the spawn.

        Args:
            larval_lot_id: Optional larval-lot business ID to read.
            broodstock_lot_id: Optional broodstock ID to find larval lots that used it.

        Returns:
            Object with items (all larval-lot fields, ordered by larval_lot_id) and total; unknown
            filters yield an empty items list.
        """
        try:
            if larval_lot_id is not None:
                larval_lot_id = _require_str(larval_lot_id, "larval_lot_id")
            if broodstock_lot_id is not None:
                broodstock_lot_id = _require_str(broodstock_lot_id, "broodstock_lot_id")
            records = sorted(self.config.larval_lots.values(), key=lambda rec: rec.larval_lot_id)
            if larval_lot_id is not None:
                records = [rec for rec in records if rec.larval_lot_id == larval_lot_id]
            if broodstock_lot_id is not None:
                records = [rec for rec in records if broodstock_lot_id in rec.broodstock_lot_ids]
            items = [rec.model_dump() for rec in records]
        except _Refusal as exc:
            return exc.envelope()
        return {"items": items, "total": len(items)}

    @tool
    def create_hatchery_lot(self, hatchery_lot_id: str, source_larval_lot_ids: list,
                            set_date: str, grade_date: str, size_grade: str,
                            initial_count: int) -> dict:
        """Create an immutable graded hatchery seed lot that traces through larval lots to broodstock.

        Every source_larval_lot_id must exist, the lot set date must be on or after every source
        larval set date and on or before grade_date, and grade_date may not be after the current
        local date. Species is fixed to CRASSOSTREA_VIRGINICA; corrections use a new lot ID.

        Args:
            hatchery_lot_id: New hatchery seed-lot business ID; becomes the wire hatchery_lot_id.
            source_larval_lot_ids: Non-empty array of existing larval_lot_id strings.
            set_date: Lot set date, YYYY-MM-DD in America/New_York.
            grade_date: Grading date, YYYY-MM-DD, on or after set_date.
            size_grade: SEED, SMALL or MARKET.
            initial_count: Exact positive initial seed count.

        Returns:
            The created hatchery lot including created_at in UTC, or a refusal envelope; pass the
            ID to preview_seed_shipment and export_seed_shipment.
        """
        try:
            lot_id = _require_str(hatchery_lot_id, "hatchery_lot_id")
            source_ids = _unique_strings(source_larval_lot_ids, "source_larval_lot_ids")
            set_on = _require_date(set_date, "set_date")
            graded = _require_date(grade_date, "grade_date")
            size_grade = _require_enum(size_grade, "size_grade", SIZE_GRADES)
            initial_count = _require_int(initial_count, "initial_count", positive=True)
            if lot_id in self.config.hatchery_lots:
                raise _Refusal(
                    "CONFLICT",
                    f"Hatchery lot {lot_id} already exists; corrections require a new hatchery_lot_id.",
                    "hatchery_lot_id",
                )
            missing = [lid for lid in source_ids if lid not in self.config.larval_lots]
            if missing:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Unknown source_larval_lot_ids: {', '.join(missing)}; create those larval lots first.",
                    "source_larval_lot_ids",
                )
            for lid in source_ids:
                larval = self.config.larval_lots[lid]
                if set_on < _stored_date(larval.set_date):
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"set_date {set_on.isoformat()} precedes source larval lot {lid} set date "
                        f"{larval.set_date}.",
                        "set_date",
                    )
            if graded < set_on:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"grade_date {graded.isoformat()} precedes set_date {set_on.isoformat()}.",
                    "grade_date",
                )
            today = self._today()
            if graded > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"grade_date {graded.isoformat()} is after the current local date {today.isoformat()}.",
                    "grade_date",
                )
            record = HatcherySeedLot(
                hatchery_lot_id=lot_id,
                species=SPECIES,
                source_larval_lot_ids=list(source_ids),
                set_date=set_on.isoformat(),
                grade_date=graded.isoformat(),
                size_grade=size_grade,
                initial_count=initial_count,
                created_at=self._now_str(),
            )
            lots = dict(self.config.hatchery_lots)
            lots[lot_id] = record.model_dump()
            candidate = self._candidate(hatchery_lots=lots)
            response = record.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        self.config = candidate
        return response

    @tool
    def list_hatchery_lots(self, hatchery_lot_id: Optional[str] = None, size_grade: Optional[str] = None,
                           source_larval_lot_id: Optional[str] = None) -> dict:
        """List hatchery seed lots with derived available_count before selecting one for shipment.

        Read-only. available_count is initial_count minus the seed_count of committed current
        shipments citing the lot (IN_TRANSIT, or VOID that still left the hatchery).

        Args:
            hatchery_lot_id: Optional hatchery-lot business ID to read.
            size_grade: Optional grade filter: SEED, SMALL or MARKET.
            source_larval_lot_id: Optional larval-lot ID to find lots sourced from it.

        Returns:
            Object with items (all hatchery-lot fields plus available_count, ordered by lot ID) and
            total; unknown filters yield an empty items list.
        """
        try:
            if hatchery_lot_id is not None:
                hatchery_lot_id = _require_str(hatchery_lot_id, "hatchery_lot_id")
            if size_grade is not None:
                size_grade = _require_enum(size_grade, "size_grade", SIZE_GRADES)
            if source_larval_lot_id is not None:
                source_larval_lot_id = _require_str(source_larval_lot_id, "source_larval_lot_id")
            records = sorted(self.config.hatchery_lots.values(), key=lambda rec: rec.hatchery_lot_id)
            if hatchery_lot_id is not None:
                records = [rec for rec in records if rec.hatchery_lot_id == hatchery_lot_id]
            if size_grade is not None:
                records = [rec for rec in records if rec.size_grade == size_grade]
            if source_larval_lot_id is not None:
                records = [rec for rec in records if source_larval_lot_id in rec.source_larval_lot_ids]
            items = []
            for rec in records:
                item = rec.model_dump()
                item["available_count"] = self._lot_available(self.config, rec.hatchery_lot_id)
                items.append(item)
        except _Refusal as exc:
            return exc.envelope()
        return {"items": items, "total": len(items)}

    @tool
    def create_disease_certificate(self, certificate_id: str, certificate_type: str,
                                   issuing_authority: str, hatchery_lot_id: Optional[str] = None,
                                   sample_date: Optional[str] = None, sample_size: Optional[int] = None,
                                   test_method: Optional[str] = None, result: Optional[str] = None,
                                   program_status: Optional[str] = None,
                                   health_history_years: Optional[int] = None) -> dict:
        """Record immutable batch-health or facility-biosecurity evidence for optional shipment citation.

        BATCH_HEALTH requires sample_date, sample_size exactly 60, test_method and a non-empty
        result, with the other facility fields null. FACILITY_BIOSECURITY requires program_status
        and health_history_years, with Biosecure Product needing at least 3 years, and the batch
        fields null. A supplied hatchery_lot_id must exist; corrections use a new certificate_id.

        Args:
            certificate_id: New local certificate reference; may become the wire disease_certificate_id.
            certificate_type: BATCH_HEALTH or FACILITY_BIOSECURITY.
            issuing_authority: Approved shellfish pathologist/laboratory or VIMS-supported program identity.
            hatchery_lot_id: Optional existing hatchery-lot ID; null for facility-wide evidence.
            sample_date: Batch-health sample date, YYYY-MM-DD; null for facility evidence.
            sample_size: Batch-health sample size, exactly 60; null for facility evidence.
            test_method: HISTOLOGY_FTM or HISTOLOGY_PCR for batch health; null otherwise.
            result: Batch-health result such as NEGATIVE; null for facility evidence.
            program_status: Enrolled, BMP-Compliant or Biosecure Product; null for batch health.
            health_history_years: Facility health-history years; null for batch health.

        Returns:
            The created certificate record including created_at in UTC, or a refusal envelope;
            cite certificate_id in preview_seed_shipment or export_seed_shipment.
        """
        try:
            cert_id = _require_str(certificate_id, "certificate_id")
            cert_type = _require_enum(certificate_type, "certificate_type", CERT_TYPES)
            issuing_authority = _require_str(issuing_authority, "issuing_authority")
            lot_id = _optional_str(hatchery_lot_id, "hatchery_lot_id")
            if cert_id in self.config.disease_certificates:
                raise _Refusal(
                    "CONFLICT",
                    f"Disease certificate {cert_id} already exists; corrections require a new certificate_id.",
                    "certificate_id",
                )
            if lot_id is not None and lot_id not in self.config.hatchery_lots:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Hatchery lot {lot_id} does not exist; use an existing lot or null for facility-wide evidence.",
                    "hatchery_lot_id",
                )
            today = self._today()

            if cert_type == "BATCH_HEALTH":
                sample_on = _require_date(sample_date, "sample_date")
                sample_size = _require_int(sample_size, "sample_size", positive=True)
                method = _require_enum(test_method, "test_method", TEST_METHODS)
                if not isinstance(result, str) or result.strip() == "":
                    raise _Refusal("VALIDATION_ERROR", "result is required and must be non-empty for BATCH_HEALTH.", "result")
                if sample_size != 60:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"sample_size must be exactly 60 for BATCH_HEALTH (got {sample_size}).",
                        "sample_size",
                    )
                if sample_on > today:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"sample_date {sample_on.isoformat()} is after the current local date {today.isoformat()}.",
                        "sample_date",
                    )
                if program_status is not None or health_history_years is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "program_status and health_history_years must be null for BATCH_HEALTH.",
                        "program_status",
                    )
                final_program = None
                final_years = None
                final_sample = sample_on.isoformat()
            else:
                program = _require_enum(program_status, "program_status", PROGRAM_STATUSES)
                years = _require_int(health_history_years, "health_history_years")
                if years < 0:
                    raise _Refusal("VALIDATION_ERROR", f"health_history_years must be zero or more (got {years}).", "health_history_years")
                if program == "Biosecure Product" and years < 3:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Biosecure Product requires health_history_years of at least 3 (got {years}).",
                        "health_history_years",
                    )
                if sample_date is not None or sample_size is not None or test_method is not None or result is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "sample_date, sample_size, test_method and result must be null for FACILITY_BIOSECURITY.",
                        "sample_date",
                    )
                final_program = program
                final_years = years
                final_sample = None
                method = None

            record = DiseaseCertificate(
                certificate_id=cert_id,
                certificate_type=cert_type,
                species=SPECIES,
                hatchery_lot_id=lot_id,
                issuing_authority=issuing_authority,
                sample_date=final_sample,
                sample_size=sample_size if cert_type == "BATCH_HEALTH" else None,
                test_method=method,
                result=result if cert_type == "BATCH_HEALTH" else None,
                program_status=final_program,
                health_history_years=final_years,
                created_at=self._now_str(),
            )
            certificates = dict(self.config.disease_certificates)
            certificates[cert_id] = record.model_dump()
            candidate = self._candidate(disease_certificates=certificates)
            response = record.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        self.config = candidate
        return response

    @tool
    def list_disease_certificates(self, certificate_id: Optional[str] = None,
                                 certificate_type: Optional[str] = None,
                                 hatchery_lot_id: Optional[str] = None) -> dict:
        """List local disease-certificate evidence for optional citation in a seed shipment.

        Read-only. Optionally filters by certificate reference, certificate type or hatchery lot.

        Args:
            certificate_id: Optional certificate reference to read.
            certificate_type: Optional type filter: BATCH_HEALTH or FACILITY_BIOSECURITY.
            hatchery_lot_id: Optional hatchery-lot ID filter.

        Returns:
            Object with items (all certificate fields, ordered by certificate_id) and total;
            unknown filters yield an empty items list.
        """
        try:
            if certificate_id is not None:
                certificate_id = _require_str(certificate_id, "certificate_id")
            if certificate_type is not None:
                certificate_type = _require_enum(certificate_type, "certificate_type", CERT_TYPES)
            if hatchery_lot_id is not None:
                hatchery_lot_id = _require_str(hatchery_lot_id, "hatchery_lot_id")
            records = sorted(self.config.disease_certificates.values(), key=lambda rec: rec.certificate_id)
            if certificate_id is not None:
                records = [rec for rec in records if rec.certificate_id == certificate_id]
            if certificate_type is not None:
                records = [rec for rec in records if rec.certificate_type == certificate_type]
            if hatchery_lot_id is not None:
                records = [rec for rec in records if rec.hatchery_lot_id == hatchery_lot_id]
            items = [rec.model_dump() for rec in records]
        except _Refusal as exc:
            return exc.envelope()
        return {"items": items, "total": len(items)}

    # -- shipment preview and export ----------------------------------------

    @tool
    def preview_seed_shipment(self, order_id: str, hatchery_lot_id: str, species: str,
                              seed_count: int, size_grade: str, ship_date: str,
                              disease_certificate_id: Optional[str],
                              shipment_id: Optional[str] = None) -> dict:
        """Advisory read-only preflight of a proposed new shipment or correction; nothing is written.

        Applies the export gates and reports blockers and warnings without reserving lot or order
        capacity. Pass shipment_id when previewing a correction so that shipment's current
        contribution is excluded from the balances; a current VOID shipment_id is a blocker
        because a void is terminal.

        Args:
            order_id: Current seed-order business ID to fulfill.
            hatchery_lot_id: Existing hatchery seed-lot ID from list_hatchery_lots.
            species: Must be CRASSOSTREA_VIRGINICA.
            seed_count: Proposed exact positive integer seed count.
            size_grade: SEED, SMALL or MARKET; must match the order and lot.
            ship_date: Proposed dispatch date, YYYY-MM-DD in America/New_York.
            disease_certificate_id: Optional local or external certificate reference; null when none.
            shipment_id: Optional existing shipment ID when previewing a correction.

        Returns:
            Object with eligible, blockers, warnings, order_current_version, order_seed_count,
            order_committed_count, lot_initial_count, lot_committed_count, lot_available_count and
            local_certificate_found. Warnings never block export.
        """
        try:
            order_id = _require_str(order_id, "order_id")
            hatchery_lot_id = _require_str(hatchery_lot_id, "hatchery_lot_id")
            species = _require_str(species, "species")
            if species != SPECIES:
                raise _Refusal("VALIDATION_ERROR", f"species must be {SPECIES} (got {species!r}).", "species")
            seed_count = _require_int(seed_count, "seed_count", positive=True)
            size_grade = _require_enum(size_grade, "size_grade", SIZE_GRADES)
            ship_d = _require_date(ship_date, "ship_date")
            cert_id = _optional_str(disease_certificate_id, "disease_certificate_id")
            if shipment_id is not None:
                shipment_id = _require_str(shipment_id, "shipment_id")

            current: Optional[SeedShipment] = None
            if shipment_id is not None:
                versions = [rec for rec in self.config.seed_shipments.values() if rec.shipment_id == shipment_id]
                if versions:
                    current = max(versions, key=lambda rec: rec.version)
            response = self._evaluate(
                self.config, shipment_id, order_id, hatchery_lot_id, species, seed_count,
                size_grade, ship_d, cert_id, current,
            )
        except _Refusal as exc:
            return exc.envelope()
        return response

    @tool
    def export_seed_shipment(self, shipment_id: str, order_id: str, hatchery_lot_id: str,
                             species: str, seed_count: int, size_grade: str, ship_date: str,
                             disease_certificate_id: Optional[str], status: str,
                             seed_did_not_leave_hatchery: Optional[bool] = None) -> dict:
        """Export the fixed flat seed-shipment wire as an initial dispatch, correction or terminal void.

        A new shipment_id creates version 1 with predecessor_version null and requires status
        IN_TRANSIT; an existing IN_TRANSIT shipment takes a correction that changes at least one
        field, revalidating order acceptance, grade, season dates, lot capacity and order capacity.
        A VOID version repeats the current version's values, is exempt from those gates and is
        terminal, so replacements use a new shipment_id. RECEIVED is never produced here.

        Args:
            shipment_id: Hatchery shipment business ID; new for version 1, existing for correction or void.
            order_id: Received seed-order business ID being fulfilled.
            hatchery_lot_id: Existing hatchery seed-lot ID from list_hatchery_lots.
            species: Must be CRASSOSTREA_VIRGINICA.
            seed_count: Exact positive integer seed count for this version.
            size_grade: SEED, SMALL or MARKET; must match the order and lot.
            ship_date: Dispatch date, YYYY-MM-DD in America/New_York, within 2026-03-01 to 2026-11-30.
            disease_certificate_id: Optional local or external certificate reference; null when none.
            status: IN_TRANSIT for a dispatch or correction, VOID for a terminal retirement.
            seed_did_not_leave_hatchery: For VOID only; true releases the commitment, false or null keeps it consumed.

        Returns:
            The eleven wire fields of the new version (shipment_id through status), or a refusal
            envelope with code INELIGIBLE, CONFLICT or VALIDATION_ERROR; read versions with
            list_seed_shipments.
        """
        try:
            shipment_id = _require_str(shipment_id, "shipment_id")
            order_id = _require_str(order_id, "order_id")
            hatchery_lot_id = _require_str(hatchery_lot_id, "hatchery_lot_id")
            species = _require_str(species, "species")
            if species != SPECIES:
                raise _Refusal("VALIDATION_ERROR", f"species must be {SPECIES} (got {species!r}).", "species")
            seed_count = _require_int(seed_count, "seed_count", positive=True)
            size_grade = _require_enum(size_grade, "size_grade", SIZE_GRADES)
            ship_d = _require_date(ship_date, "ship_date")
            ship_date = ship_d.isoformat()
            cert_id = _optional_str(disease_certificate_id, "disease_certificate_id")
            status = _require_enum(status, "status", SHIPMENT_STATUSES)
            if seed_did_not_leave_hatchery is not None and not isinstance(seed_did_not_leave_hatchery, bool):
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"seed_did_not_leave_hatchery must be true, false or null "
                    f"(got {seed_did_not_leave_hatchery!r}).",
                    "seed_did_not_leave_hatchery",
                )

            versions = sorted(
                (rec for rec in self.config.seed_shipments.values() if rec.shipment_id == shipment_id),
                key=lambda rec: rec.version,
            )
            current = versions[-1] if versions else None
            if current is None:
                if status != "IN_TRANSIT":
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"Seed shipment {shipment_id} does not exist; a new shipment must be exported with "
                        f"status IN_TRANSIT.",
                        "status",
                    )
                new_version = 1
                predecessor = None
            else:
                if current.status == "VOID":
                    raise _Refusal(
                        "CONFLICT",
                        f"Seed shipment {shipment_id} version {current.version} is VOID and terminal; "
                        f"create a new shipment_id for a replacement dispatch.",
                        "shipment_id",
                    )
                new_version = current.version + 1
                predecessor = current.version

            proposed = {
                "order_id": order_id,
                "hatchery_lot_id": hatchery_lot_id,
                "species": species,
                "seed_count": seed_count,
                "size_grade": size_grade,
                "ship_date": ship_date,
                "disease_certificate_id": cert_id,
            }

            if status == "VOID":
                existing_values = {
                    "order_id": current.order_id,
                    "hatchery_lot_id": current.hatchery_lot_id,
                    "species": current.species,
                    "seed_count": current.seed_count,
                    "size_grade": current.size_grade,
                    "ship_date": current.ship_date,
                    "disease_certificate_id": current.disease_certificate_id,
                }
                changed = [key for key in proposed if proposed[key] != existing_values[key]]
                if changed:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"A VOID version must repeat the current version's values; changed field(s): "
                        f"{', '.join(sorted(changed))}.",
                        sorted(changed)[0],
                    )
                stock: Optional[bool] = bool(seed_did_not_leave_hatchery) if seed_did_not_leave_hatchery is not None else False
            else:
                if current is not None:
                    existing_values = {
                        "order_id": current.order_id,
                        "hatchery_lot_id": current.hatchery_lot_id,
                        "species": current.species,
                        "seed_count": current.seed_count,
                        "size_grade": current.size_grade,
                        "ship_date": current.ship_date,
                        "disease_certificate_id": current.disease_certificate_id,
                    }
                    if all(proposed[key] == existing_values[key] for key in proposed):
                        raise _Refusal(
                            "VALIDATION_ERROR",
                            f"Correction to seed shipment {shipment_id} must change at least one of order_id, "
                            f"hatchery_lot_id, seed_count, size_grade, ship_date or disease_certificate_id.",
                            "shipment_id",
                        )
                evaluation = self._evaluate(
                    self.config, shipment_id, order_id, hatchery_lot_id, species, seed_count,
                    size_grade, ship_d, cert_id, current,
                )
                if not evaluation["eligible"]:
                    raise _Refusal(
                        "INELIGIBLE",
                        "Seed shipment export blocked: " + " ".join(evaluation["blockers"]),
                    )
                stock = None

            order_current = _current_order(self.config, order_id)
            if order_current is not None:
                source_order_version = order_current.version
            elif current is not None:
                source_order_version = current.source_order_version
            else:
                raise _Refusal("NOT_FOUND", f"Seed order {order_id} has not been received.", "order_id")

            record = SeedShipment(
                shipment_id=shipment_id,
                order_id=order_id,
                version=new_version,
                predecessor_version=predecessor,
                hatchery_lot_id=hatchery_lot_id,
                species=species,
                seed_count=seed_count,
                size_grade=size_grade,
                ship_date=ship_date,
                disease_certificate_id=cert_id,
                status=status,
                exported_at=self._now_str(),
                source_order_version=source_order_version,
                seed_did_not_leave_hatchery=stock,
            )
            shipments = dict(self.config.seed_shipments)
            shipments[_shipment_key(shipment_id, new_version)] = record.model_dump()
            candidate = self._candidate(seed_shipments=shipments)
            response = {
                "shipment_id": record.shipment_id,
                "order_id": record.order_id,
                "version": record.version,
                "predecessor_version": record.predecessor_version,
                "hatchery_lot_id": record.hatchery_lot_id,
                "species": record.species,
                "seed_count": record.seed_count,
                "size_grade": record.size_grade,
                "ship_date": record.ship_date,
                "disease_certificate_id": record.disease_certificate_id,
                "status": record.status,
            }
        except _Refusal as exc:
            return exc.envelope()
        self.config = candidate
        return response

    @tool
    def list_seed_shipments(self, shipment_id: Optional[str] = None, version: Optional[int] = None,
                            order_id: Optional[str] = None, include_history: bool = False) -> dict:
        """List exported seed-shipment versions with wire values, currentness and local audit facts.

        Read-only. Without include_history only the highest version of each shipment_id is
        returned; version requires shipment_id and returns that exact version.

        Args:
            shipment_id: Optional shipment business ID to read.
            version: Optional exact shipment version; requires shipment_id.
            order_id: Optional seed-order ID to find shipments citing it.
            include_history: When true, return every preserved version, not only current ones.

        Returns:
            Object with items (the eleven wire fields plus exported_at, is_current,
            source_order_version and seed_did_not_leave_hatchery, ordered by shipment_id then
            version) and total; unknown filters yield an empty items list.
        """
        try:
            if shipment_id is not None:
                shipment_id = _require_str(shipment_id, "shipment_id")
            if version is not None:
                version = _require_int(version, "version", positive=True)
                if shipment_id is None:
                    raise _Refusal("VALIDATION_ERROR", "version requires shipment_id.", "shipment_id")
            if order_id is not None:
                order_id = _require_str(order_id, "order_id")
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be a boolean.", "include_history")

            records = list(self.config.seed_shipments.values())
            if shipment_id is not None:
                records = [rec for rec in records if rec.shipment_id == shipment_id]
            if order_id is not None:
                records = [rec for rec in records if rec.order_id == order_id]
            latest: Dict[str, int] = {}
            for rec in records:
                if rec.shipment_id not in latest or rec.version > latest[rec.shipment_id]:
                    latest[rec.shipment_id] = rec.version

            selected: List[SeedShipment] = []
            for rec in records:
                if version is not None and rec.version != version:
                    continue
                if version is None and not include_history and latest[rec.shipment_id] != rec.version:
                    continue
                selected.append(rec)
            selected.sort(key=lambda rec: (rec.shipment_id, rec.version))
            items = [self._shipment_item(rec, latest[rec.shipment_id]) for rec in selected]
        except _Refusal as exc:
            return exc.envelope()
        return {"items": items, "total": len(items)}


TOOL_CLASS = SeasideHatchery
