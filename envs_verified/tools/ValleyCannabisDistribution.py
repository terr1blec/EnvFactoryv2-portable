"""ValleyCannabisDistribution.

Dispatch supervisor's console for Valley Cannabis Distribution, LLC (TRA-0214) in
Northampton, Massachusetts: imports cultivator transfer manifests, verifies manifest and
license currency, assigns a fleet vehicle and driver, records sealed pickup and delivery
custody, and exports versioned delivery confirmations to the dispensary.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------

TRANSPORTER_LICENSE_ID = "TRA-0214"
TRANSPORTER_FACILITY_ID = "FAC-TRA-0214"
OPENING_INSTANT = "2026-09-14T13:00:00+00:00"

MANIFEST_STATUSES = ("ISSUED", "CORRECTED", "VOID")
DELIVERY_STATUSES = ("DELIVERED", "CORRECTED", "VOID")
CONDITIONS = ("ACCEPTABLE", "EXCEPTION")
EXCEPTION_CODES = ("SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE")

try:  # pragma: no cover - zoneinfo is available on the target runtime
    from zoneinfo import ZoneInfo

    _EASTERN_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - deterministic US Eastern fallback
    _EASTERN_TZ = None


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------

class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _as_str(value, field_name: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_type", f"{field_name} must be a JSON string; received {value!r}.", field_name)
    return value


def _as_enum(value, allowed: Tuple[str, ...], field_name: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_value",
            f"{field_name} must be one of {', '.join(allowed)}; received {value!r}.",
            field_name,
        )
    return value


def _as_int(value, field_name: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_type", f"{field_name} must be a JSON integer; received {value!r}.", field_name)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_number", f"{field_name} must be at least {minimum}; received {value!r}.", field_name)
    return value


def _as_number(value, field_name: str, minimum: Optional[float] = None, exclusive_min: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_type", f"{field_name} must be a JSON number; received {value!r}.", field_name)
    result = float(value)
    if not math.isfinite(result):
        raise _Refusal("invalid_number", f"{field_name} must be a finite number; received {value!r}.", field_name)
    if minimum is not None:
        if exclusive_min and result <= minimum:
            raise _Refusal("invalid_number", f"{field_name} must be greater than {minimum}; received {value!r}.", field_name)
        if not exclusive_min and result < minimum:
            raise _Refusal("invalid_number", f"{field_name} must be at least {minimum}; received {value!r}.", field_name)
    return result


def _parse_instant(value, field_name: str) -> datetime:
    text = _as_str(value, field_name).strip()
    if not text:
        raise _Refusal("invalid_datetime", f"{field_name} must be an ISO 8601 date-time with an offset.", field_name)
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_datetime",
            f"{field_name} must be an ISO 8601 date-time such as 2026-09-22T14:18:00Z; received {value!r}.",
            field_name,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "invalid_datetime",
            f"{field_name} must include a UTC offset such as Z or -04:00; received {value!r}.",
            field_name,
        )
    return parsed.astimezone(timezone.utc)


def _norm_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _fallback_eastern(instant: datetime) -> datetime:
    year = instant.year
    start_day = _nth_sunday(year, 3, 2)
    end_day = _nth_sunday(year, 11, 1)
    start = datetime(start_day.year, 3, start_day.day, 7, 0, tzinfo=timezone.utc)
    end = datetime(end_day.year, 11, end_day.day, 6, 0, tzinfo=timezone.utc)
    if start <= instant < end:
        return instant.astimezone(timezone(timedelta(hours=-4)))
    return instant.astimezone(timezone(timedelta(hours=-5)))


def _eastern_date(instant: datetime) -> date:
    if _EASTERN_TZ is not None:
        return instant.astimezone(_EASTERN_TZ).date()
    return _fallback_eastern(instant).date()


def _date_at_least(value: str, boundary: date) -> bool:
    try:
        return date.fromisoformat(str(value)) >= boundary
    except ValueError:
        return False


def _dec_eq(a, b) -> bool:
    return Decimal(str(a)) == Decimal(str(b))


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------

class LicenseReference(BaseModel):
    """Read-only local copy of a shared Massachusetts license / facility row."""

    license_id: str = Field(description="Exact Massachusetts Cannabis Control Commission license ID.")
    legal_name: str = Field(description="Exact licensed legal name.")
    facility_id: str = Field(description="Exact facility ID associated with the license.")
    license_type: Literal["cultivation", "testing", "transporter", "retail"] = Field(
        description="License type held by the operator."
    )
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="Only ACTIVE rows pass pickup gating.")
    valid_until: str = Field(description="Calendar date YYYY-MM-DD through which the license is valid in America/New_York.")


class FleetVehicle(BaseModel):
    """Local dispatch vehicle."""

    vehicle_id: str = Field(description="Exact local vehicle ID.")
    description: str = Field(description="Local vehicle description.")
    status: Literal["ACTIVE", "OUT_OF_SERVICE"] = Field(description="Only ACTIVE vehicles can be assigned.")
    compliance_expires_on: str = Field(description="Calendar date YYYY-MM-DD of compliance expiry.")


class FleetDriver(BaseModel):
    """Local dispatch driver with agent-registration evidence."""

    driver_id: str = Field(description="Exact local driver ID.")
    name: str = Field(description="Local driver name.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="Only ACTIVE drivers can be assigned.")
    agent_registration_status: Literal["ACTIVE", "INACTIVE", "EXPIRED"] = Field(
        description="Massachusetts agent registration status."
    )
    agent_registration_expires_on: str = Field(description="Calendar date YYYY-MM-DD of agent registration expiry.")


class TransferManifest(BaseModel):
    """A received, versioned cultivator transfer manifest (wire values preserved)."""

    manifest_id: str = Field(description="Cultivator's exact business ID for the manifest.")
    manifest_version: int = Field(ge=1, description="Positive integer version; highest is current.")
    cultivator_license_id: str = Field(description="Exact cultivator license ID carried on the wire.")
    transporter_license_id: str = Field(description="Exact transporter license ID carried on the wire.")
    harvest_batch_id: str = Field(description="Cultivator harvest batch ID carried unchanged.")
    package_lot_id: str = Field(description="Cultivator package lot ID used for lot exclusivity.")
    coa_id: str = Field(description="Laboratory COA identifier cited by the manifest; never recomputed.")
    coa_version: int = Field(ge=1, description="Integer COA version cited by the manifest.")
    coa_result: Literal["PASS", "FAIL"] = Field(description="COA result as carried on the manifest.")
    release_decision_id: str = Field(description="Cultivator release-decision identifier cited.")
    product_form: Literal["FLOWER", "PREROLL"] = Field(description="Product form tendered.")
    package_count: int = Field(gt=0, description="Integer package count tendered.")
    net_weight_grams: float = Field(gt=0, description="Decimal grams tendered.")
    origin_facility_id: str = Field(description="Facility ID matching the cultivator license row.")
    destination_license_id: str = Field(description="Destination license ID.")
    scheduled_pickup_at: str = Field(description="Scheduled pickup instant, ISO 8601 with offset.")
    status: Literal["ISSUED", "CORRECTED", "VOID"] = Field(description="Manifest version status.")
    supersedes_version: Optional[int] = Field(description="Null on version 1; otherwise the immediately prior version.")
    received_at: str = Field(description="Local import instant.")


class DispatchAssignment(BaseModel):
    """Local versioned assignment of a vehicle and driver to one manifest version."""

    dispatch_assignment_id: str = Field(description="Local assignment identifier.")
    manifest_id: str = Field(description="Manifest business ID assigned.")
    manifest_version: int = Field(ge=1, description="Manifest version assigned.")
    assignment_version: int = Field(ge=1, description="Positive integer assignment version.")
    vehicle_id: str = Field(description="Assigned vehicle ID.")
    driver_id: str = Field(description="Assigned driver ID.")
    assigned_at: str = Field(description="ISO 8601 instant the assignment version was recorded.")
    status: Literal["ACTIVE", "CANCELLED"] = Field(description="Assignment status.")
    supersedes_version: Optional[int] = Field(description="Null on version 1; otherwise the prior assignment version.")


class PickupCustodyRecord(BaseModel):
    """Local evidence of sealed pickup custody."""

    pickup_custody_id: str = Field(description="Local custody record identifier.")
    manifest_id: str = Field(description="Manifest business ID picked up.")
    manifest_version: int = Field(ge=1, description="Manifest version picked up.")
    custody_version: int = Field(ge=1, description="Positive integer custody version.")
    pickup_at: str = Field(description="ISO 8601 instant of sealed pickup.")
    seal_number: str = Field(description="Exact seal identifier observed at pickup.")
    package_count: int = Field(ge=0, description="Observed integer package count at pickup.")
    net_weight_grams: float = Field(ge=0, description="Observed decimal grams at pickup.")
    status: Literal["RECORDED", "CORRECTED", "VOID"] = Field(description="Custody record status.")
    supersedes_version: Optional[int] = Field(description="Null on version 1; otherwise the prior custody version.")
    reason: Optional[str] = Field(description="Local correction or void reason; null for an original record.")
    recorded_at: str = Field(description="ISO 8601 instant this custody version was recorded.")
    recorded_by_license_id: str = Field(description="Always TRA-0214 in this console.")


class DeliveryConfirmation(BaseModel):
    """The distributor's versioned, exported evidence of physical delivery."""

    delivery_confirmation_id: str = Field(description="Distributor's exact confirmation ID.")
    delivery_confirmation_version: int = Field(ge=1, description="Positive integer version; highest is current.")
    manifest_id: str = Field(description="Manifest business ID cited.")
    manifest_version: int = Field(ge=1, description="Manifest version cited.")
    transporter_license_id: str = Field(description="Transporter license ID; always TRA-0214.")
    destination_license_id: str = Field(description="Destination license ID from the manifest.")
    vehicle_id: str = Field(description="Vehicle ID from the locked dispatch assignment.")
    driver_id: str = Field(description="Driver ID from the locked dispatch assignment.")
    seal_number: str = Field(description="Seal identifier from the pickup record.")
    pickup_at: str = Field(description="Pickup instant from the pickup record.")
    delivered_at: str = Field(description="Delivery instant, ISO 8601 with offset.")
    package_count: int = Field(ge=0, description="Integer package count delivered.")
    net_weight_grams: float = Field(ge=0, description="Decimal grams delivered.")
    condition: Literal["ACCEPTABLE", "EXCEPTION"] = Field(description="Delivery condition.")
    exception_code: Optional[Literal["SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE"]] = Field(
        description="Null when ACCEPTABLE; otherwise the observed failure mode."
    )
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(description="Confirmation version status.")
    supersedes_version: Optional[int] = Field(description="Null on version 1; otherwise the prior confirmation version.")
    exported_at: str = Field(description="Local instant this version was exported.")
    reason: Optional[str] = Field(description="Local correction or void reason; never sent on the wire.")


def _license_defaults() -> Dict[str, LicenseReference]:
    rows = [
        LicenseReference(
            license_id="CUL-0142",
            legal_name="Pioneer Cultivation, LLC",
            facility_id="FAC-CUL-0142",
            license_type="cultivation",
            status="ACTIVE",
            valid_until="2027-03-31",
        ),
        LicenseReference(
            license_id="LAB-0087",
            legal_name="Hampden Cannabis Analytical Laboratory",
            facility_id="FAC-LAB-0087",
            license_type="testing",
            status="ACTIVE",
            valid_until="2027-01-31",
        ),
        LicenseReference(
            license_id="TRA-0214",
            legal_name="Valley Cannabis Distribution, LLC",
            facility_id="FAC-TRA-0214",
            license_type="transporter",
            status="ACTIVE",
            valid_until="2027-02-28",
        ),
        LicenseReference(
            license_id="RET-0311",
            legal_name="Elm Street Cannabis, LLC",
            facility_id="FAC-RET-0311",
            license_type="retail",
            status="ACTIVE",
            valid_until="2027-04-30",
        ),
    ]
    return {row.license_id: row for row in rows}


def _vehicle_defaults() -> Dict[str, FleetVehicle]:
    row = FleetVehicle(
        vehicle_id="VEH-0214",
        description="Cargo van",
        status="ACTIVE",
        compliance_expires_on="2027-05-31",
    )
    return {row.vehicle_id: row}


def _driver_defaults() -> Dict[str, FleetDriver]:
    row = FleetDriver(
        driver_id="DRV-0088",
        name="Driver 0088",
        status="ACTIVE",
        agent_registration_status="ACTIVE",
        agent_registration_expires_on="2027-06-30",
    )
    return {row.driver_id: row}


class MainModel(BaseModel):
    """Complete state of the Valley Cannabis Distribution dispatch console."""

    current_time: str = Field(default=OPENING_INSTANT, description="Current instant, ISO 8601 with offset.")
    license_references: Dict[str, LicenseReference] = Field(default_factory=_license_defaults)
    vehicles: Dict[str, FleetVehicle] = Field(default_factory=_vehicle_defaults)
    drivers: Dict[str, FleetDriver] = Field(default_factory=_driver_defaults)
    transfer_manifests: Dict[str, TransferManifest] = Field(default_factory=dict)
    dispatch_assignments: Dict[str, DispatchAssignment] = Field(default_factory=dict)
    pickup_custody_records: Dict[str, PickupCustodyRecord] = Field(default_factory=dict)
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(default_factory=dict)
    dispatch_assignment_seq: int = Field(default=0, description="Allocator for local dispatch assignment IDs.")
    pickup_custody_seq: int = Field(default=0, description="Allocator for local pickup custody IDs.")


DATABASE_SCHEMA = [
    LicenseReference,
    FleetVehicle,
    FleetDriver,
    TransferManifest,
    DispatchAssignment,
    PickupCustodyRecord,
    DeliveryConfirmation,
    MainModel,
]


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/license_references", "/vehicles", "/drivers"],
    "advance": ["/transfer_manifests"],
    "protected": [
        "/current_time",
        "/license_references/*/license_id",
        "/vehicles/*/vehicle_id",
        "/drivers/*/driver_id",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants an authoring Seed or Advance could break (no mutation)."""
    if mode not in ("seed", "advance"):
        return
    licenses = after.get("license_references") or {}
    manifests = after.get("transfer_manifests") or {}
    confirmations = after.get("delivery_confirmations") or {}

    by_manifest: Dict[str, List[dict]] = {}
    for key in sorted(manifests):
        rec = manifests[key] or {}
        mid = rec.get("manifest_id")
        version = rec.get("manifest_version")
        cultivator = licenses.get(rec.get("cultivator_license_id"))
        if cultivator is None:
            raise ValueError(
                f"transfer manifest {mid} version {version} cites cultivator license "
                f"{rec.get('cultivator_license_id')} which is absent from license_references"
            )
        if cultivator.get("facility_id") != rec.get("origin_facility_id"):
            raise ValueError(
                f"transfer manifest {mid} version {version} sets origin_facility_id "
                f"{rec.get('origin_facility_id')} but license {rec.get('cultivator_license_id')} has facility "
                f"{cultivator.get('facility_id')}"
            )
        if rec.get("transporter_license_id") != TRANSPORTER_LICENSE_ID:
            raise ValueError(
                f"transfer manifest {mid} version {version} names transporter "
                f"{rec.get('transporter_license_id')}; the accepted value is {TRANSPORTER_LICENSE_ID}"
            )
        if rec.get("destination_license_id") not in licenses:
            raise ValueError(
                f"transfer manifest {mid} version {version} cites destination license "
                f"{rec.get('destination_license_id')} which is absent from license_references"
            )
        by_manifest.setdefault(mid, []).append(rec)

    for mid in sorted(by_manifest):
        rows = sorted(by_manifest[mid], key=lambda r: r.get("manifest_version") or 0)
        versions = [r.get("manifest_version") for r in rows]
        if versions != list(range(1, len(rows) + 1)):
            raise ValueError(f"transfer manifest {mid} has versions {versions}; versions must run 1..N without gaps")
        first = rows[0]
        if first.get("supersedes_version") is not None or first.get("status") != "ISSUED":
            raise ValueError(
                f"transfer manifest {mid} version 1 must carry supersedes_version null and status ISSUED"
            )
        for row in rows[1:]:
            version = row.get("manifest_version")
            if row.get("supersedes_version") != version - 1:
                raise ValueError(
                    f"transfer manifest {mid} version {version} must set supersedes_version {version - 1}"
                )
            if row.get("status") not in ("CORRECTED", "VOID"):
                raise ValueError(
                    f"transfer manifest {mid} version {version} must carry status CORRECTED or VOID"
                )

    by_confirmation: Dict[str, List[dict]] = {}
    for key in sorted(confirmations):
        rec = confirmations[key] or {}
        by_confirmation.setdefault(rec.get("delivery_confirmation_id"), []).append(rec)

    for cid in sorted(by_confirmation):
        rows = sorted(by_confirmation[cid], key=lambda r: r.get("delivery_confirmation_version") or 0)
        versions = [r.get("delivery_confirmation_version") for r in rows]
        if versions != list(range(1, len(rows) + 1)):
            raise ValueError(
                f"delivery confirmation {cid} has versions {versions}; versions must run 1..N without gaps"
            )
        first = rows[0]
        if first.get("supersedes_version") is not None or first.get("status") != "DELIVERED":
            raise ValueError(
                f"delivery confirmation {cid} version 1 must carry supersedes_version null and status DELIVERED"
            )
        for row in rows[1:]:
            version = row.get("delivery_confirmation_version")
            if row.get("supersedes_version") != version - 1:
                raise ValueError(
                    f"delivery confirmation {cid} version {version} must set supersedes_version {version - 1}"
                )
            if row.get("status") not in ("CORRECTED", "VOID"):
                raise ValueError(
                    f"delivery confirmation {cid} version {version} must carry status CORRECTED or VOID"
                )
        for row in rows:
            version = row.get("delivery_confirmation_version")
            manifest = manifests.get(f"{row.get('manifest_id')}::v{row.get('manifest_version')}")
            if manifest is None:
                raise ValueError(
                    f"delivery confirmation {cid} version {version} cites manifest {row.get('manifest_id')} "
                    f"version {row.get('manifest_version')} which is not held"
                )
            if row.get("transporter_license_id") != TRANSPORTER_LICENSE_ID:
                raise ValueError(
                    f"delivery confirmation {cid} version {version} must name transporter {TRANSPORTER_LICENSE_ID}"
                )
            if row.get("destination_license_id") != manifest.get("destination_license_id"):
                raise ValueError(
                    f"delivery confirmation {cid} version {version} sets destination_license_id "
                    f"{row.get('destination_license_id')} but its manifest names "
                    f"{manifest.get('destination_license_id')}"
                )
            condition = row.get("condition")
            code = row.get("exception_code")
            if condition == "ACCEPTABLE" and code is not None:
                raise ValueError(
                    f"delivery confirmation {cid} version {version} is ACCEPTABLE but carries exception_code {code}; "
                    f"an ACCEPTABLE delivery must carry null"
                )
            if condition == "EXCEPTION" and code is None:
                raise ValueError(
                    f"delivery confirmation {cid} version {version} is EXCEPTION but carries no exception_code; "
                    f"supply SEAL_BROKEN, WEIGHT_VARIANCE or PACKAGE_DAMAGE"
                )


# --------------------------------------------------------------------------------------
# Wire / row serializers
# --------------------------------------------------------------------------------------

def _manifest_wire(record: TransferManifest) -> dict:
    return {
        "manifest_id": record.manifest_id,
        "manifest_version": record.manifest_version,
        "cultivator_license_id": record.cultivator_license_id,
        "transporter_license_id": record.transporter_license_id,
        "harvest_batch_id": record.harvest_batch_id,
        "package_lot_id": record.package_lot_id,
        "coa_id": record.coa_id,
        "coa_version": record.coa_version,
        "coa_result": record.coa_result,
        "release_decision_id": record.release_decision_id,
        "product_form": record.product_form,
        "package_count": record.package_count,
        "net_weight_grams": record.net_weight_grams,
        "origin_facility_id": record.origin_facility_id,
        "destination_license_id": record.destination_license_id,
        "scheduled_pickup_at": record.scheduled_pickup_at,
        "status": record.status,
        "supersedes_version": record.supersedes_version,
    }


def _confirmation_wire(record: DeliveryConfirmation) -> dict:
    return {
        "delivery_confirmation_id": record.delivery_confirmation_id,
        "delivery_confirmation_version": record.delivery_confirmation_version,
        "manifest_id": record.manifest_id,
        "manifest_version": record.manifest_version,
        "transporter_license_id": record.transporter_license_id,
        "destination_license_id": record.destination_license_id,
        "vehicle_id": record.vehicle_id,
        "driver_id": record.driver_id,
        "seal_number": record.seal_number,
        "pickup_at": record.pickup_at,
        "delivered_at": record.delivered_at,
        "package_count": record.package_count,
        "net_weight_grams": record.net_weight_grams,
        "condition": record.condition,
        "exception_code": record.exception_code,
        "status": record.status,
        "supersedes_version": record.supersedes_version,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class ValleyCannabisDistribution:
    """Dispatch supervisor's console for Valley Cannabis Distribution, LLC (TRA-0214)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ state helpers

    def _snapshot(self) -> dict:
        return self.config.model_dump()

    def _commit(self, data: dict) -> None:
        self.config = MainModel(**data)

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    @staticmethod
    def _manifest_key(manifest_id: str, version: int) -> str:
        return f"{manifest_id}::v{version}"

    @staticmethod
    def _custody_key(custody_id: str, version: int) -> str:
        return f"{custody_id}::v{version}"

    @staticmethod
    def _assignment_key(assignment_id: str, version: int) -> str:
        return f"{assignment_id}::v{version}"

    @staticmethod
    def _confirmation_key(confirmation_id: str, version: int) -> str:
        return f"{confirmation_id}::v{version}"

    # ------------------------------------------------------------------ lookups

    def _manifest_versions(self, manifest_id: str) -> List[TransferManifest]:
        rows = [m for m in self.config.transfer_manifests.values() if m.manifest_id == manifest_id]
        return sorted(rows, key=lambda m: m.manifest_version)

    def _find_manifest(self, manifest_id: str, version: int) -> Optional[TransferManifest]:
        return self.config.transfer_manifests.get(self._manifest_key(manifest_id, version))

    def _current_manifest(self, manifest_id: str) -> Optional[TransferManifest]:
        rows = self._manifest_versions(manifest_id)
        return rows[-1] if rows else None

    def _require_manifest(self, manifest_id: str, version: int) -> TransferManifest:
        record = self._find_manifest(manifest_id, version)
        if record is None:
            raise _Refusal(
                "unknown_manifest_version",
                f"No transfer manifest {manifest_id} version {version} has been imported; "
                f"call list_transfer_manifests to discover the versions held.",
                "manifest_id",
            )
        return record

    def _custody_versions(self, manifest_id: str, version: int) -> List[PickupCustodyRecord]:
        rows = [
            p
            for p in self.config.pickup_custody_records.values()
            if p.manifest_id == manifest_id and p.manifest_version == version
        ]
        return sorted(rows, key=lambda p: p.custody_version)

    def _current_custody(self, manifest_id: str, version: int) -> Optional[PickupCustodyRecord]:
        rows = self._custody_versions(manifest_id, version)
        return rows[-1] if rows else None

    def _effective_custody(self, manifest_id: str, version: int) -> Optional[PickupCustodyRecord]:
        current = self._current_custody(manifest_id, version)
        if current is not None and current.status in ("RECORDED", "CORRECTED"):
            return current
        return None

    def _current_custody_map(self) -> Dict[Tuple[str, int], PickupCustodyRecord]:
        best: Dict[Tuple[str, int], PickupCustodyRecord] = {}
        for record in self.config.pickup_custody_records.values():
            key = (record.manifest_id, record.manifest_version)
            existing = best.get(key)
            if existing is None or record.custody_version > existing.custody_version:
                best[key] = record
        return best

    def _effective_pickup_for_manifest(self, manifest_id: str) -> Optional[PickupCustodyRecord]:
        for (mid, _version), record in self._current_custody_map().items():
            if mid == manifest_id and record.status in ("RECORDED", "CORRECTED"):
                return record
        return None

    def _assignment_versions(self, manifest_id: str, version: int) -> List[DispatchAssignment]:
        rows = [
            a
            for a in self.config.dispatch_assignments.values()
            if a.manifest_id == manifest_id and a.manifest_version == version
        ]
        return sorted(rows, key=lambda a: a.assignment_version)

    def _current_assignment(self, manifest_id: str, version: int) -> Optional[DispatchAssignment]:
        rows = self._assignment_versions(manifest_id, version)
        return rows[-1] if rows else None

    def _active_assignment(self, manifest_id: str, version: int) -> Optional[DispatchAssignment]:
        current = self._current_assignment(manifest_id, version)
        if current is not None and current.status == "ACTIVE":
            return current
        return None

    def _confirmation_versions(self, confirmation_id: str) -> List[DeliveryConfirmation]:
        rows = [
            c
            for c in self.config.delivery_confirmations.values()
            if c.delivery_confirmation_id == confirmation_id
        ]
        return sorted(rows, key=lambda c: c.delivery_confirmation_version)

    def _current_confirmation(self, confirmation_id: str) -> Optional[DeliveryConfirmation]:
        rows = self._confirmation_versions(confirmation_id)
        return rows[-1] if rows else None

    def _current_confirmation_map(self) -> Dict[str, DeliveryConfirmation]:
        best: Dict[str, DeliveryConfirmation] = {}
        for record in self.config.delivery_confirmations.values():
            existing = best.get(record.delivery_confirmation_id)
            if existing is None or record.delivery_confirmation_version > existing.delivery_confirmation_version:
                best[record.delivery_confirmation_id] = record
        return best

    def _live_confirmation_for(self, manifest_id: str, version: int) -> Optional[DeliveryConfirmation]:
        for record in self._current_confirmation_map().values():
            if (
                record.manifest_id == manifest_id
                and record.manifest_version == version
                and record.status != "VOID"
            ):
                return record
        return None

    def _is_current_confirmation(self, record: DeliveryConfirmation) -> bool:
        rows = self._confirmation_versions(record.delivery_confirmation_id)
        return bool(rows) and rows[-1].delivery_confirmation_version == record.delivery_confirmation_version

    # ------------------------------------------------------------------ derivations

    def _transport_status(self, record: TransferManifest) -> str:
        if record.status == "VOID":
            return "VOID"
        live = self._live_confirmation_for(record.manifest_id, record.manifest_version)
        if live is not None:
            return "DELIVERED" if live.condition == "ACCEPTABLE" else "EXCEPTION"
        if self._effective_custody(record.manifest_id, record.manifest_version) is not None:
            return "PICKED_UP"
        if self._active_assignment(record.manifest_id, record.manifest_version) is not None:
            return "ASSIGNED"
        return "RECEIVED"

    def _manifest_row(self, record: TransferManifest) -> dict:
        row = _manifest_wire(record)
        current = self._current_manifest(record.manifest_id)
        row["received_at"] = record.received_at
        row["is_current"] = bool(current) and current.manifest_version == record.manifest_version
        row["transport_status"] = self._transport_status(record)
        assignment = self._current_assignment(record.manifest_id, record.manifest_version)
        row["dispatch_assignment"] = assignment.model_dump() if assignment is not None else None
        custody = self._current_custody(record.manifest_id, record.manifest_version)
        row["pickup_custody"] = custody.model_dump() if custody is not None else None

        assignments = self._assignment_versions(record.manifest_id, record.manifest_version)
        latest_assignment_version = assignments[-1].assignment_version if assignments else None
        assignment_rows = []
        for item in assignments:
            entry = item.model_dump()
            entry["is_current"] = item.assignment_version == latest_assignment_version
            assignment_rows.append(entry)
        row["dispatch_assignment_versions"] = assignment_rows

        custodies = self._custody_versions(record.manifest_id, record.manifest_version)
        latest_custody_version = custodies[-1].custody_version if custodies else None
        custody_rows = []
        for item in custodies:
            entry = item.model_dump()
            entry["is_current"] = item.custody_version == latest_custody_version
            custody_rows.append(entry)
        row["pickup_custody_versions"] = custody_rows

        references = []
        confirmations = sorted(
            self.config.delivery_confirmations.values(),
            key=lambda c: (c.delivery_confirmation_id, c.delivery_confirmation_version),
        )
        for confirmation in confirmations:
            if (
                confirmation.manifest_id == record.manifest_id
                and confirmation.manifest_version == record.manifest_version
            ):
                references.append(
                    {
                        "delivery_confirmation_id": confirmation.delivery_confirmation_id,
                        "delivery_confirmation_version": confirmation.delivery_confirmation_version,
                        "status": confirmation.status,
                        "is_current": self._is_current_confirmation(confirmation),
                    }
                )
        row["delivery_confirmations"] = references
        return row

    # ------------------------------------------------------------------ pickup gate

    def _lot_custody_holder(self, record: TransferManifest) -> Optional[PickupCustodyRecord]:
        for (mid, version), custody in self._current_custody_map().items():
            if custody.status not in ("RECORDED", "CORRECTED"):
                continue
            if mid == record.manifest_id and version == record.manifest_version:
                continue
            other = self._find_manifest(mid, version)
            if other is not None and other.package_lot_id == record.package_lot_id:
                return custody
        return None

    def _evaluate_pickup(
        self,
        record: TransferManifest,
        pickup_dt: datetime,
        ignore_own_pickup: bool,
    ) -> Tuple[Dict[str, Union[bool, str]], List[Dict[str, str]]]:
        checks: Dict[str, Union[bool, str]] = {}
        blockers: List[Dict[str, str]] = []

        def block(code: str, message: str) -> None:
            blockers.append({"code": code, "message": message})

        current = self._current_manifest(record.manifest_id)
        is_current = current is not None and current.manifest_version == record.manifest_version
        checks["manifest_current"] = is_current
        checks["manifest_status"] = record.status
        if not is_current:
            block(
                "manifest_not_current",
                f"Manifest {record.manifest_id} version {record.manifest_version} is superseded by version "
                f"{current.manifest_version if current else 'unknown'}; pick up the current version.",
            )
        if record.status == "VOID":
            block(
                "manifest_void",
                f"Manifest {record.manifest_id} version {record.manifest_version} is VOID and cannot be picked up.",
            )
        if record.transporter_license_id != TRANSPORTER_LICENSE_ID:
            block(
                "transporter_mismatch",
                f"Manifest {record.manifest_id} version {record.manifest_version} names transporter "
                f"{record.transporter_license_id}; this console operates {TRANSPORTER_LICENSE_ID}.",
            )

        pickup_date = _eastern_date(pickup_dt)
        licenses = self.config.license_references

        transporter_row = licenses.get(record.transporter_license_id)
        transporter_ok = (
            transporter_row is not None
            and transporter_row.status == "ACTIVE"
            and _date_at_least(transporter_row.valid_until, pickup_date)
        )
        checks["transporter_license_valid"] = transporter_ok
        if not transporter_ok:
            block(
                "transporter_license_invalid",
                f"Transporter license {record.transporter_license_id} is "
                f"{transporter_row.status if transporter_row else 'absent'} with valid_until "
                f"{transporter_row.valid_until if transporter_row else 'unknown'}; pickup date in "
                f"America/New_York is {pickup_date.isoformat()}.",
            )

        cultivator_row = licenses.get(record.cultivator_license_id)
        origin_ok = (
            cultivator_row is not None
            and cultivator_row.status == "ACTIVE"
            and _date_at_least(cultivator_row.valid_until, pickup_date)
            and cultivator_row.facility_id == record.origin_facility_id
        )
        checks["origin_license_valid"] = origin_ok
        if not origin_ok:
            block(
                "origin_license_invalid",
                f"Origin license {record.cultivator_license_id} (facility {record.origin_facility_id}) is "
                f"{cultivator_row.status if cultivator_row else 'absent'} with valid_until "
                f"{cultivator_row.valid_until if cultivator_row else 'unknown'}; pickup date in "
                f"America/New_York is {pickup_date.isoformat()}.",
            )

        destination_row = licenses.get(record.destination_license_id)
        destination_ok = (
            destination_row is not None
            and destination_row.status == "ACTIVE"
            and _date_at_least(destination_row.valid_until, pickup_date)
        )
        checks["destination_license_valid"] = destination_ok
        if not destination_ok:
            block(
                "destination_license_invalid",
                f"Destination license {record.destination_license_id} is "
                f"{destination_row.status if destination_row else 'absent'} with valid_until "
                f"{destination_row.valid_until if destination_row else 'unknown'}; pickup date in "
                f"America/New_York is {pickup_date.isoformat()}.",
            )

        holder = self._lot_custody_holder(record)
        checks["package_lot_available"] = holder is None
        if holder is not None:
            block(
                "package_lot_already_picked_up",
                f"Package lot {record.package_lot_id} is already in distributor custody under manifest "
                f"{holder.manifest_id} version {holder.manifest_version} (custody {holder.pickup_custody_id} "
                f"version {holder.custody_version}).",
            )

        existing_custody = self._effective_custody(record.manifest_id, record.manifest_version)
        pickup_recorded = existing_custody is not None and not ignore_own_pickup
        checks["pickup_not_recorded"] = not pickup_recorded
        if pickup_recorded:
            block(
                "pickup_already_recorded",
                f"Pickup custody {existing_custody.pickup_custody_id} version "
                f"{existing_custody.custody_version} is already recorded for manifest "
                f"{record.manifest_id} version {record.manifest_version}.",
            )

        received_dt = _parse_instant(record.received_at, "received_at")
        scheduled_dt = _parse_instant(record.scheduled_pickup_at, "scheduled_pickup_at")
        schedule_ok = pickup_dt >= received_dt and pickup_dt >= scheduled_dt
        checks["pickup_schedule_valid"] = schedule_ok
        if pickup_dt < scheduled_dt:
            block(
                "pickup_before_scheduled",
                f"Proposed pickup {_norm_instant(pickup_dt)} precedes the scheduled pickup "
                f"{record.scheduled_pickup_at} on manifest {record.manifest_id} version {record.manifest_version}.",
            )
        if pickup_dt < received_dt:
            block(
                "pickup_before_receipt",
                f"Proposed pickup {_norm_instant(pickup_dt)} precedes the manifest receipt instant "
                f"{record.received_at}.",
            )

        assignment = self._active_assignment(record.manifest_id, record.manifest_version)
        checks["dispatch_assignment_active"] = assignment is not None
        if assignment is None:
            checks["vehicle_eligible"] = False
            checks["driver_eligible"] = False
            block(
                "dispatch_assignment_missing",
                f"No ACTIVE dispatch assignment exists for manifest {record.manifest_id} version "
                f"{record.manifest_version}; call assign_dispatch first.",
            )
        else:
            vehicle = self.config.vehicles.get(assignment.vehicle_id)
            vehicle_ok = (
                vehicle is not None
                and vehicle.status == "ACTIVE"
                and _date_at_least(vehicle.compliance_expires_on, pickup_date)
            )
            checks["vehicle_eligible"] = vehicle_ok
            if not vehicle_ok:
                block(
                    "vehicle_ineligible",
                    f"Vehicle {assignment.vehicle_id} is "
                    f"{vehicle.status if vehicle else 'absent'} with compliance_expires_on "
                    f"{vehicle.compliance_expires_on if vehicle else 'unknown'}; pickup date in "
                    f"America/New_York is {pickup_date.isoformat()}.",
                )
            driver = self.config.drivers.get(assignment.driver_id)
            driver_ok = (
                driver is not None
                and driver.status == "ACTIVE"
                and driver.agent_registration_status == "ACTIVE"
                and _date_at_least(driver.agent_registration_expires_on, pickup_date)
            )
            checks["driver_eligible"] = driver_ok
            if not driver_ok:
                block(
                    "driver_ineligible",
                    f"Driver {assignment.driver_id} is "
                    f"{driver.status if driver else 'absent'} with agent registration "
                    f"{driver.agent_registration_status if driver else 'unknown'} expiring "
                    f"{driver.agent_registration_expires_on if driver else 'unknown'}; pickup date in "
                    f"America/New_York is {pickup_date.isoformat()}.",
                )
        return checks, blockers

    def _delivery_value_errors(
        self,
        manifest: TransferManifest,
        pickup: PickupCustodyRecord,
        package_count: int,
        net_weight: float,
        condition: str,
        exception_code: Optional[str],
    ) -> List[str]:
        errors: List[str] = []
        if condition == "ACCEPTABLE":
            if exception_code is not None:
                errors.append(f"condition ACCEPTABLE requires exception_code null; received {exception_code}")
            if package_count != manifest.package_count:
                errors.append(
                    f"package_count {package_count} must equal the manifest package_count "
                    f"{manifest.package_count} for an ACCEPTABLE delivery"
                )
            if not _dec_eq(net_weight, manifest.net_weight_grams):
                errors.append(
                    f"net_weight_grams {net_weight} must equal the manifest net_weight_grams "
                    f"{manifest.net_weight_grams} for an ACCEPTABLE delivery"
                )
            if package_count != pickup.package_count:
                errors.append(
                    f"package_count {package_count} must equal the picked-up package_count "
                    f"{pickup.package_count} for an ACCEPTABLE delivery"
                )
            if not _dec_eq(net_weight, pickup.net_weight_grams):
                errors.append(
                    f"net_weight_grams {net_weight} must equal the picked-up net_weight_grams "
                    f"{pickup.net_weight_grams} for an ACCEPTABLE delivery"
                )
        else:
            if exception_code is None:
                errors.append(
                    "condition EXCEPTION requires a non-null exception_code "
                    "(SEAL_BROKEN, WEIGHT_VARIANCE, PACKAGE_DAMAGE)"
                )
            elif exception_code == "WEIGHT_VARIANCE":
                if package_count != pickup.package_count:
                    errors.append(
                        f"exception_code WEIGHT_VARIANCE keeps the picked-up package_count "
                        f"{pickup.package_count} and changes only net_weight_grams"
                    )
            else:
                if package_count != pickup.package_count:
                    errors.append(
                        f"exception_code {exception_code} keeps the picked-up package_count "
                        f"{pickup.package_count}"
                    )
                if not _dec_eq(net_weight, pickup.net_weight_grams):
                    errors.append(
                        f"exception_code {exception_code} keeps the picked-up net_weight_grams "
                        f"{pickup.net_weight_grams}"
                    )
        return errors

    # ------------------------------------------------------------------ allocation

    @staticmethod
    def _alloc_assignment_id(data: dict) -> str:
        rows = data.get("dispatch_assignments") or {}
        taken = {row.get("dispatch_assignment_id") for row in rows.values()}
        seq = int(data.get("dispatch_assignment_seq") or 0)
        while True:
            seq += 1
            candidate = f"DA-{seq:04d}"
            if candidate not in taken:
                break
        data["dispatch_assignment_seq"] = seq
        return candidate

    @staticmethod
    def _alloc_custody_id(data: dict) -> str:
        rows = data.get("pickup_custody_records") or {}
        taken = {row.get("pickup_custody_id") for row in rows.values()}
        seq = int(data.get("pickup_custody_seq") or 0)
        while True:
            seq += 1
            candidate = f"PC-{seq:04d}"
            if candidate not in taken:
                break
        data["pickup_custody_seq"] = seq
        return candidate

    # ================================================================== tools

    @tool
    def import_transfer_manifest(
        self,
        manifest_id: str,
        manifest_version: int,
        cultivator_license_id: str,
        transporter_license_id: str,
        harvest_batch_id: str,
        package_lot_id: str,
        coa_id: str,
        coa_version: int,
        coa_result: Literal["PASS", "FAIL"],
        release_decision_id: str,
        product_form: Literal["FLOWER", "PREROLL"],
        package_count: int,
        net_weight_grams: float,
        origin_facility_id: str,
        destination_license_id: str,
        scheduled_pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["ISSUED", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one cultivator transfer-manifest version into the dispatch console.

        Accepts the exact manifest wire record from Pioneer Cultivation, preserving every
        value; version 1 must be ISSUED with supersedes_version null, and later versions must
        increment by one, name the immediately prior version, and arrive before pickup custody
        is recorded. Re-importing an already held (manifest_id, manifest_version) is refused.

        Args:
            manifest_id: Cultivator's exact manifest business ID, such as TM-2026-0088.
            manifest_version: Positive integer version; the highest version is current.
            cultivator_license_id: Exact cultivator license ID on the wire; must be a held license row.
            transporter_license_id: Must equal TRA-0214, this console's transporter license.
            harvest_batch_id: Cultivator harvest batch ID carried unchanged.
            package_lot_id: Cultivator package lot ID used for lot exclusivity.
            coa_id: Laboratory COA identifier cited by the manifest.
            coa_version: Integer COA version cited by the manifest.
            coa_result: PASS or FAIL, carried unchanged and never recomputed.
            release_decision_id: Cultivator release-decision identifier cited.
            product_form: FLOWER or PREROLL.
            package_count: Integer package count tendered; must be positive.
            net_weight_grams: Decimal grams tendered; must be positive and finite.
            origin_facility_id: Facility ID that must match the cultivator license row.
            destination_license_id: Destination license ID; must be a held license row.
            scheduled_pickup_at: Scheduled pickup instant, ISO 8601 with a UTC offset.
            status: ISSUED for version 1, CORRECTED or VOID for later versions.
            supersedes_version: Null on version 1, otherwise the immediately prior version.

        Returns:
            The stored manifest with received_at and is_current; use manifest_id and
            manifest_version with preflight_pickup or assign_dispatch next. Refusals return an
            error object and write nothing.
        """
        try:
            manifest_id = _as_str(manifest_id, "manifest_id")
            manifest_version = _as_int(manifest_version, "manifest_version", minimum=1)
            cultivator_license_id = _as_str(cultivator_license_id, "cultivator_license_id")
            transporter_license_id = _as_str(transporter_license_id, "transporter_license_id")
            harvest_batch_id = _as_str(harvest_batch_id, "harvest_batch_id")
            package_lot_id = _as_str(package_lot_id, "package_lot_id")
            coa_id = _as_str(coa_id, "coa_id")
            coa_version = _as_int(coa_version, "coa_version", minimum=1)
            coa_result = _as_enum(coa_result, ("PASS", "FAIL"), "coa_result")
            release_decision_id = _as_str(release_decision_id, "release_decision_id")
            product_form = _as_enum(product_form, ("FLOWER", "PREROLL"), "product_form")
            package_count = _as_int(package_count, "package_count", minimum=1)
            net_weight_grams = _as_number(net_weight_grams, "net_weight_grams", minimum=0.0, exclusive_min=True)
            origin_facility_id = _as_str(origin_facility_id, "origin_facility_id")
            destination_license_id = _as_str(destination_license_id, "destination_license_id")
            scheduled_dt = _parse_instant(scheduled_pickup_at, "scheduled_pickup_at")
            status = _as_enum(status, MANIFEST_STATUSES, "status")
            if supersedes_version is not None:
                supersedes_version = _as_int(supersedes_version, "supersedes_version", minimum=1)

            if transporter_license_id != TRANSPORTER_LICENSE_ID:
                raise _Refusal(
                    "transporter_license_mismatch",
                    f"Manifest {manifest_id} names transporter {transporter_license_id}; this console "
                    f"accepts manifests addressed to {TRANSPORTER_LICENSE_ID}.",
                    "transporter_license_id",
                )
            licenses = self.config.license_references
            cultivator_row = licenses.get(cultivator_license_id)
            if cultivator_row is None:
                raise _Refusal(
                    "unknown_cultivator_license",
                    f"Cultivator license {cultivator_license_id} is not held in license_references; held rows are "
                    f"{', '.join(sorted(licenses))}.",
                    "cultivator_license_id",
                )
            if transporter_license_id not in licenses:
                raise _Refusal(
                    "unknown_transporter_license",
                    f"Transporter license {transporter_license_id} is not held in license_references.",
                    "transporter_license_id",
                )
            if destination_license_id not in licenses:
                raise _Refusal(
                    "unknown_destination_license",
                    f"Destination license {destination_license_id} is not held in license_references; held rows are "
                    f"{', '.join(sorted(licenses))}.",
                    "destination_license_id",
                )
            if cultivator_row.facility_id != origin_facility_id:
                raise _Refusal(
                    "origin_facility_mismatch",
                    f"origin_facility_id {origin_facility_id} does not match cultivator license "
                    f"{cultivator_license_id} facility {cultivator_row.facility_id}.",
                    "origin_facility_id",
                )

            candidate_wire = {
                "manifest_id": manifest_id,
                "manifest_version": manifest_version,
                "cultivator_license_id": cultivator_license_id,
                "transporter_license_id": transporter_license_id,
                "harvest_batch_id": harvest_batch_id,
                "package_lot_id": package_lot_id,
                "coa_id": coa_id,
                "coa_version": coa_version,
                "coa_result": coa_result,
                "release_decision_id": release_decision_id,
                "product_form": product_form,
                "package_count": package_count,
                "net_weight_grams": net_weight_grams,
                "origin_facility_id": origin_facility_id,
                "destination_license_id": destination_license_id,
                "scheduled_pickup_at": _norm_instant(scheduled_dt),
                "status": status,
                "supersedes_version": supersedes_version,
            }

            existing = self._find_manifest(manifest_id, manifest_version)
            if existing is not None:
                if _manifest_wire(existing) == candidate_wire:
                    raise _Refusal(
                        "duplicate_manifest_version",
                        f"Transfer manifest {manifest_id} version {manifest_version} is already held with "
                        f"identical values.",
                        "manifest_id",
                    )
                raise _Refusal(
                    "manifest_version_conflict",
                    f"Transfer manifest {manifest_id} version {manifest_version} is already held with different "
                    f"values; the cultivator must send a higher manifest_version for a correction.",
                    "manifest_version",
                )

            versions = self._manifest_versions(manifest_id)
            if not versions:
                if manifest_version != 1:
                    raise _Refusal(
                        "missing_predecessor",
                        f"Transfer manifest {manifest_id} has no held version; the first version accepted is 1, "
                        f"received {manifest_version}.",
                        "manifest_version",
                    )
                if supersedes_version is not None:
                    raise _Refusal(
                        "invalid_supersedes_version",
                        f"Transfer manifest {manifest_id} version 1 must set supersedes_version null; received "
                        f"{supersedes_version}.",
                        "supersedes_version",
                    )
                if status != "ISSUED":
                    raise _Refusal(
                        "invalid_initial_status",
                        f"Transfer manifest {manifest_id} version 1 must carry status ISSUED; received {status}.",
                        "status",
                    )
            else:
                latest = versions[-1]
                expected = latest.manifest_version + 1
                if manifest_version != expected:
                    raise _Refusal(
                        "manifest_version_gap",
                        f"Transfer manifest {manifest_id} is held through version {latest.manifest_version}; the next "
                        f"acceptable version is {expected}, received {manifest_version}.",
                        "manifest_version",
                    )
                if supersedes_version != latest.manifest_version:
                    raise _Refusal(
                        "invalid_supersedes_version",
                        f"Transfer manifest {manifest_id} version {manifest_version} must set supersedes_version "
                        f"{latest.manifest_version}; received {supersedes_version}.",
                        "supersedes_version",
                    )
                if status not in ("CORRECTED", "VOID"):
                    raise _Refusal(
                        "invalid_correction_status",
                        f"Transfer manifest {manifest_id} version {manifest_version} must carry status CORRECTED or "
                        f"VOID; received {status}.",
                        "status",
                    )
                pickup = self._effective_pickup_for_manifest(manifest_id)
                if pickup is not None:
                    raise _Refusal(
                        "manifest_locked_after_pickup",
                        f"Pickup custody {pickup.pickup_custody_id} version {pickup.custody_version} is recorded for "
                        f"manifest {manifest_id}; no further manifest version is accepted after pickup. Report the "
                        f"discrepancy as a delivery exception and send remaining product under a new manifest.",
                        "manifest_id",
                    )

            data = self._snapshot()
            key = self._manifest_key(manifest_id, manifest_version)
            record = dict(candidate_wire)
            record["scheduled_pickup_at"] = _norm_instant(scheduled_dt)
            record["received_at"] = self.config.current_time
            data["transfer_manifests"][key] = record
            self._commit(data)

            stored = self.config.transfer_manifests[key]
            row = _manifest_wire(stored)
            row["received_at"] = stored.received_at
            row["is_current"] = True
            return row
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_transfer_manifests(
        self,
        manifest_id: Optional[str] = None,
        current_only: bool = False,
        status: Optional[Literal["ISSUED", "CORRECTED", "VOID"]] = None,
    ) -> dict:
        """List received transfer-manifest versions with custody and confirmation references.

        Read-only. Rows are sorted by manifest_id then manifest_version and include every
        received wire value, received_at, is_current, the derived transport_status, the current
        dispatch assignment, the current pickup custody record, every retained version of both,
        and delivery-confirmation references.

        Args:
            manifest_id: Optional exact manifest ID filter; omit to list every held manifest.
            current_only: If true, return only the highest manifest_version per manifest_id.
            status: Optional manifest status filter: ISSUED, CORRECTED or VOID.

        Returns:
            A manifests array; each row carries manifest_id, manifest_version, is_current,
            transport_status (RECEIVED, ASSIGNED, PICKED_UP, DELIVERED, EXCEPTION or VOID),
            dispatch_assignment_versions and pickup_custody_versions (all retained versions with
            is_current, historical seals, instants, counts, weights and correction/void reasons),
            plus delivery-confirmation references.
        """
        try:
            if manifest_id is not None:
                manifest_id = _as_str(manifest_id, "manifest_id")
            if status is not None:
                status = _as_enum(status, MANIFEST_STATUSES, "status")
            flag = bool(current_only) if current_only is not None else False

            manifests = sorted(
                self.config.transfer_manifests.values(),
                key=lambda m: (m.manifest_id, m.manifest_version),
            )
            current_versions: Dict[str, int] = {}
            for record in manifests:
                current_versions[record.manifest_id] = record.manifest_version

            rows = []
            for record in manifests:
                if manifest_id is not None and record.manifest_id != manifest_id:
                    continue
                if flag and current_versions.get(record.manifest_id) != record.manifest_version:
                    continue
                if status is not None and record.status != status:
                    continue
                rows.append(self._manifest_row(record))
            return {"manifests": rows}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def preflight_pickup(
        self,
        manifest_id: str,
        manifest_version: int,
        pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Evaluate whether a manifest version may be picked up at a proposed instant.

        Read-only gate calculation: the version must be the current one with status ISSUED or
        CORRECTED, the transporter, origin and destination license rows must be ACTIVE and
        unexpired on the America/New_York date of pickup_at, the package lot must not already be
        in distributor custody, no pickup may be recorded, pickup_at must not precede receipt
        or the scheduled pickup, and an ACTIVE dispatch assignment with eligible vehicle and
        driver must exist.

        Args:
            manifest_id: Exact manifest ID to evaluate.
            manifest_version: Exact manifest version to evaluate; must be the current version.
            pickup_at: Proposed pickup instant, ISO 8601 with a UTC offset.

        Returns:
            manifest_id, manifest_version, pickup_at, eligible, blocking_reasons (entries with
            code and message) and a checks object naming each gate. Assign or correct the
            blockers, then call record_pickup when eligible is true.
        """
        try:
            manifest_id = _as_str(manifest_id, "manifest_id")
            manifest_version = _as_int(manifest_version, "manifest_version", minimum=1)
            pickup_dt = _parse_instant(pickup_at, "pickup_at")
            record = self._require_manifest(manifest_id, manifest_version)
            checks, blockers = self._evaluate_pickup(record, pickup_dt, ignore_own_pickup=False)
            return {
                "manifest_id": manifest_id,
                "manifest_version": manifest_version,
                "pickup_at": _norm_instant(pickup_dt),
                "eligible": not blockers,
                "blocking_reasons": blockers,
                "checks": checks,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def assign_dispatch(
        self,
        manifest_id: str,
        manifest_version: int,
        vehicle_id: str,
        driver_id: str,
    ) -> dict:
        """Assign or reassign an ACTIVE fleet vehicle and driver to a current manifest version.

        Requires a current manifest version with status ISSUED or CORRECTED and no recorded
        pickup custody. The vehicle must be ACTIVE with compliance_expires_on and the driver
        ACTIVE with an unexpired ACTIVE agent registration, both evaluated on the
        America/New_York date of the later of current_time and the manifest's
        scheduled_pickup_at. Any prior ACTIVE assignment for the same manifest version is
        cancelled and the next assignment_version is created.

        Args:
            manifest_id: Exact manifest ID to assign.
            manifest_version: Exact current manifest version to assign.
            vehicle_id: Vehicle ID from list_fleet_resources; must be ACTIVE and unexpired.
            driver_id: Driver ID from list_fleet_resources; must be ACTIVE with current registration.

        Returns:
            The new assignment with dispatch_assignment_id, assignment_version, vehicle_id,
            driver_id, assigned_at, status and supersedes_version; use it with preflight_pickup
            and record_pickup.
        """
        try:
            manifest_id = _as_str(manifest_id, "manifest_id")
            manifest_version = _as_int(manifest_version, "manifest_version", minimum=1)
            vehicle_id = _as_str(vehicle_id, "vehicle_id")
            driver_id = _as_str(driver_id, "driver_id")

            record = self._require_manifest(manifest_id, manifest_version)
            current = self._current_manifest(manifest_id)
            if current is None or current.manifest_version != manifest_version:
                raise _Refusal(
                    "manifest_not_current",
                    f"Manifest {manifest_id} version {manifest_version} is not current; assign the current version "
                    f"{current.manifest_version if current else 'unknown'} instead.",
                    "manifest_version",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "manifest_void",
                    f"Manifest {manifest_id} version {manifest_version} is VOID; no vehicle or driver can be "
                    f"assigned to it.",
                    "manifest_id",
                )
            pickup = self._effective_custody(manifest_id, manifest_version)
            if pickup is not None:
                raise _Refusal(
                    "pickup_already_recorded",
                    f"Pickup custody {pickup.pickup_custody_id} version {pickup.custody_version} is already recorded "
                    f"for manifest {manifest_id} version {manifest_version}; the assignment is locked.",
                    "manifest_id",
                )

            now_dt = self._now()
            scheduled_dt = _parse_instant(record.scheduled_pickup_at, "scheduled_pickup_at")
            eval_date = _eastern_date(max(now_dt, scheduled_dt))

            vehicle = self.config.vehicles.get(vehicle_id)
            if vehicle is None:
                raise _Refusal(
                    "unknown_vehicle",
                    f"Vehicle {vehicle_id} is not in fleet; call list_fleet_resources to discover vehicles.",
                    "vehicle_id",
                )
            if vehicle.status != "ACTIVE":
                raise _Refusal(
                    "vehicle_not_active",
                    f"Vehicle {vehicle_id} has status {vehicle.status}; only ACTIVE vehicles can be assigned.",
                    "vehicle_id",
                )
            if not _date_at_least(vehicle.compliance_expires_on, eval_date):
                raise _Refusal(
                    "vehicle_compliance_expired",
                    f"Vehicle {vehicle_id} compliance_expires_on {vehicle.compliance_expires_on} precedes the "
                    f"evaluated date {eval_date.isoformat()} in America/New_York.",
                    "vehicle_id",
                )

            driver = self.config.drivers.get(driver_id)
            if driver is None:
                raise _Refusal(
                    "unknown_driver",
                    f"Driver {driver_id} is not in fleet; call list_fleet_resources to discover drivers.",
                    "driver_id",
                )
            if driver.status != "ACTIVE":
                raise _Refusal(
                    "driver_not_active",
                    f"Driver {driver_id} has status {driver.status}; only ACTIVE drivers can be assigned.",
                    "driver_id",
                )
            if driver.agent_registration_status != "ACTIVE":
                raise _Refusal(
                    "driver_registration_inactive",
                    f"Driver {driver_id} agent registration status is {driver.agent_registration_status}; only ACTIVE "
                    f"registration can be assigned.",
                    "driver_id",
                )
            if not _date_at_least(driver.agent_registration_expires_on, eval_date):
                raise _Refusal(
                    "driver_registration_expired",
                    f"Driver {driver_id} agent registration expires {driver.agent_registration_expires_on}, before "
                    f"the evaluated date {eval_date.isoformat()} in America/New_York.",
                    "driver_id",
                )

            data = self._snapshot()
            prior_rows = [
                row
                for row in data["dispatch_assignments"].values()
                if row["manifest_id"] == manifest_id and row["manifest_version"] == manifest_version
            ]
            prior_rows.sort(key=lambda row: row["assignment_version"])
            if prior_rows:
                prior = prior_rows[-1]
                assignment_id = prior["dispatch_assignment_id"]
                assignment_version = prior["assignment_version"] + 1
                supersedes = prior["assignment_version"]
                for row in prior_rows:
                    if row["status"] == "ACTIVE":
                        row["status"] = "CANCELLED"
                key = self._assignment_key(assignment_id, assignment_version)
            else:
                assignment_id = self._alloc_assignment_id(data)
                assignment_version = 1
                supersedes = None
                key = self._assignment_key(assignment_id, assignment_version)

            data["dispatch_assignments"][key] = {
                "dispatch_assignment_id": assignment_id,
                "manifest_id": manifest_id,
                "manifest_version": manifest_version,
                "assignment_version": assignment_version,
                "vehicle_id": vehicle_id,
                "driver_id": driver_id,
                "assigned_at": self.config.current_time,
                "status": "ACTIVE",
                "supersedes_version": supersedes,
            }
            self._commit(data)
            return self.config.dispatch_assignments[key].model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def cancel_dispatch_assignment(self, manifest_id: str, manifest_version: int) -> dict:
        """Cancel the ACTIVE vehicle and driver assignment for a manifest version before pickup.

        Requires a current manifest version with no recorded pickup custody and an ACTIVE
        assignment. The current assignment version is marked CANCELLED and kept readable; a
        later assign_dispatch creates the next assignment_version.

        Args:
            manifest_id: Exact manifest ID whose assignment is cancelled.
            manifest_version: Exact current manifest version whose assignment is cancelled.

        Returns:
            The cancelled assignment with dispatch_assignment_id, assignment_version, vehicle_id,
            driver_id, assigned_at, status CANCELLED and supersedes_version.
        """
        try:
            manifest_id = _as_str(manifest_id, "manifest_id")
            manifest_version = _as_int(manifest_version, "manifest_version", minimum=1)
            record = self._require_manifest(manifest_id, manifest_version)
            current = self._current_manifest(manifest_id)
            if current is None or current.manifest_version != manifest_version:
                raise _Refusal(
                    "manifest_not_current",
                    f"Manifest {manifest_id} version {manifest_version} is not current; the current version is "
                    f"{current.manifest_version if current else 'unknown'}.",
                    "manifest_version",
                )
            pickup = self._effective_custody(manifest_id, manifest_version)
            if pickup is not None:
                raise _Refusal(
                    "pickup_already_recorded",
                    f"Pickup custody {pickup.pickup_custody_id} version {pickup.custody_version} is recorded for "
                    f"manifest {manifest_id} version {manifest_version}; the assignment can no longer be cancelled.",
                    "manifest_id",
                )
            assignment = self._active_assignment(manifest_id, manifest_version)
            if assignment is None:
                raise _Refusal(
                    "no_active_assignment",
                    f"Manifest {manifest_id} version {manifest_version} has no ACTIVE dispatch assignment to cancel.",
                    "manifest_id",
                )
            key = self._assignment_key(assignment.dispatch_assignment_id, assignment.assignment_version)
            data = self._snapshot()
            data["dispatch_assignments"][key]["status"] = "CANCELLED"
            self._commit(data)
            return self.config.dispatch_assignments[key].model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_pickup(
        self,
        manifest_id: str,
        manifest_version: int,
        pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        seal_number: str,
        package_count: int,
        net_weight_grams: float,
    ) -> dict:
        """Record sealed pickup custody, transferring custody of the lot to the distributor.

        Every preflight_pickup gate must pass for the same manifest_id, manifest_version and
        pickup_at, and pickup_at must not be after current_time. The observed seal, package
        count and weight are stored unchanged; custody moves to Valley Cannabis Distribution at
        pickup_at and the manifest version and its assignment are locked.

        Args:
            manifest_id: Exact manifest ID being picked up.
            manifest_version: Exact current manifest version being picked up.
            pickup_at: Pickup instant, ISO 8601 with a UTC offset; at or before current_time.
            seal_number: Exact seal identifier observed on the load.
            package_count: Observed integer package count; zero or greater.
            net_weight_grams: Observed decimal grams; zero or greater and finite.

        Returns:
            The pickup custody record with pickup_custody_id, custody_version, status RECORDED,
            seal_number, counts/weights and recorded_at; it is the evidence an
            export_delivery_confirmation must cite.
        """
        try:
            manifest_id = _as_str(manifest_id, "manifest_id")
            manifest_version = _as_int(manifest_version, "manifest_version", minimum=1)
            pickup_dt = _parse_instant(pickup_at, "pickup_at")
            seal_number = _as_str(seal_number, "seal_number")
            package_count = _as_int(package_count, "package_count", minimum=0)
            net_weight_grams = _as_number(net_weight_grams, "net_weight_grams", minimum=0.0)

            record = self._require_manifest(manifest_id, manifest_version)
            checks, blockers = self._evaluate_pickup(record, pickup_dt, ignore_own_pickup=False)
            now_dt = self._now()
            if pickup_dt > now_dt:
                blockers.append(
                    {
                        "code": "pickup_in_future",
                        "message": f"pickup_at {_norm_instant(pickup_dt)} is after current_time "
                        f"{self.config.current_time}; custody cannot be recorded before the event.",
                    }
                )
            if blockers:
                envelope = _Refusal(
                    "pickup_not_eligible",
                    f"Pickup of manifest {manifest_id} version {manifest_version} is blocked: "
                    + "; ".join(item["message"] for item in blockers),
                    "manifest_id",
                ).payload
                envelope["error"]["blocking_reasons"] = blockers
                return envelope

            data = self._snapshot()
            rows = [
                row
                for row in data["pickup_custody_records"].values()
                if row["manifest_id"] == manifest_id and row["manifest_version"] == manifest_version
            ]
            rows.sort(key=lambda row: row["custody_version"])
            if rows:
                custody_id = rows[-1]["pickup_custody_id"]
                custody_version = rows[-1]["custody_version"] + 1
                supersedes = rows[-1]["custody_version"]
            else:
                custody_id = self._alloc_custody_id(data)
                custody_version = 1
                supersedes = None
            key = self._custody_key(custody_id, custody_version)
            data["pickup_custody_records"][key] = {
                "pickup_custody_id": custody_id,
                "manifest_id": manifest_id,
                "manifest_version": manifest_version,
                "custody_version": custody_version,
                "pickup_at": _norm_instant(pickup_dt),
                "seal_number": seal_number,
                "package_count": package_count,
                "net_weight_grams": net_weight_grams,
                "status": "RECORDED",
                "supersedes_version": supersedes,
                "reason": None,
                "recorded_at": self.config.current_time,
                "recorded_by_license_id": TRANSPORTER_LICENSE_ID,
            }
            self._commit(data)
            return self.config.pickup_custody_records[key].model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def correct_pickup_custody(
        self,
        manifest_id: str,
        manifest_version: int,
        pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        seal_number: str,
        package_count: int,
        net_weight_grams: float,
        reason: str,
    ) -> dict:
        """Correct a recorded pickup seal, instant, package count or weight.

        Allowed only while the current custody version is RECORDED or CORRECTED and no non-void
        delivery confirmation cites the manifest version. The replacement pickup instant must
        satisfy the current-version, license, package-lot, schedule and fleet checks that
        record_pickup applies and must not be after current_time; the existing pickup is not
        itself a blocker.

        Args:
            manifest_id: Exact manifest ID whose pickup is corrected.
            manifest_version: Exact manifest version whose pickup is corrected.
            pickup_at: Corrected pickup instant, ISO 8601 with a UTC offset.
            seal_number: Corrected exact seal identifier.
            package_count: Corrected observed integer package count; zero or greater.
            net_weight_grams: Corrected observed decimal grams; zero or greater and finite.
            reason: Required local correction reason; kept in readback, never sent on the wire.

        Returns:
            The new custody version with custody_version, status CORRECTED,
            supersedes_version and the corrected fields; the response also names the reason.
        """
        try:
            manifest_id = _as_str(manifest_id, "manifest_id")
            manifest_version = _as_int(manifest_version, "manifest_version", minimum=1)
            pickup_dt = _parse_instant(pickup_at, "pickup_at")
            seal_number = _as_str(seal_number, "seal_number")
            package_count = _as_int(package_count, "package_count", minimum=0)
            net_weight_grams = _as_number(net_weight_grams, "net_weight_grams", minimum=0.0)
            reason = _as_str(reason, "reason")
            if not reason.strip():
                raise _Refusal("missing_reason", "reason must be a non-empty correction reason.", "reason")

            self._require_manifest(manifest_id, manifest_version)
            custody = self._current_custody(manifest_id, manifest_version)
            if custody is None or custody.status == "VOID":
                raise _Refusal(
                    "no_effective_pickup",
                    f"Manifest {manifest_id} version {manifest_version} has no RECORDED or CORRECTED pickup custody "
                    f"to correct; use record_pickup instead.",
                    "manifest_id",
                )
            live = self._live_confirmation_for(manifest_id, manifest_version)
            if live is not None:
                raise _Refusal(
                    "live_delivery_confirmation",
                    f"Delivery confirmation {live.delivery_confirmation_id} version "
                    f"{live.delivery_confirmation_version} cites manifest {manifest_id} version {manifest_version}; "
                    f"void that confirmation before correcting the pickup.",
                    "manifest_id",
                )
            record = self._require_manifest(manifest_id, manifest_version)
            checks, blockers = self._evaluate_pickup(record, pickup_dt, ignore_own_pickup=True)
            now_dt = self._now()
            if pickup_dt > now_dt:
                blockers.append(
                    {
                        "code": "pickup_in_future",
                        "message": f"pickup_at {_norm_instant(pickup_dt)} is after current_time "
                        f"{self.config.current_time}; a correction cannot place pickup in the future.",
                    }
                )
            if blockers:
                envelope = _Refusal(
                    "pickup_correction_not_eligible",
                    f"Correction of manifest {manifest_id} version {manifest_version} is blocked: "
                    + "; ".join(item["message"] for item in blockers),
                    "manifest_id",
                ).payload
                envelope["error"]["blocking_reasons"] = blockers
                return envelope

            data = self._snapshot()
            rows = [
                row
                for row in data["pickup_custody_records"].values()
                if row["manifest_id"] == manifest_id and row["manifest_version"] == manifest_version
            ]
            rows.sort(key=lambda row: row["custody_version"])
            prior = rows[-1]
            key = self._custody_key(prior["pickup_custody_id"], prior["custody_version"] + 1)
            data["pickup_custody_records"][key] = {
                "pickup_custody_id": prior["pickup_custody_id"],
                "manifest_id": manifest_id,
                "manifest_version": manifest_version,
                "custody_version": prior["custody_version"] + 1,
                "pickup_at": _norm_instant(pickup_dt),
                "seal_number": seal_number,
                "package_count": package_count,
                "net_weight_grams": net_weight_grams,
                "status": "CORRECTED",
                "supersedes_version": prior["custody_version"],
                "reason": reason,
                "recorded_at": self.config.current_time,
                "recorded_by_license_id": TRANSPORTER_LICENSE_ID,
            }
            self._commit(data)
            return self.config.pickup_custody_records[key].model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_pickup_custody(self, manifest_id: str, manifest_version: int, reason: str) -> dict:
        """Void the current pickup custody record, releasing the package lot.

        Allowed only while the current custody version is RECORDED or CORRECTED and no non-void
        delivery confirmation cites the manifest version. The void keeps the recorded pickup
        fields, releases the package lot for lot-exclusivity purposes and unlocks the manifest
        so a later record_pickup can create the next custody version.

        Args:
            manifest_id: Exact manifest ID whose pickup is voided.
            manifest_version: Exact manifest version whose pickup is voided.
            reason: Required local void reason; kept in readback.

        Returns:
            The new custody version with custody_version, status VOID, supersedes_version, the
            retained pickup fields and the reason.
        """
        try:
            manifest_id = _as_str(manifest_id, "manifest_id")
            manifest_version = _as_int(manifest_version, "manifest_version", minimum=1)
            reason = _as_str(reason, "reason")
            if not reason.strip():
                raise _Refusal("missing_reason", "reason must be a non-empty void reason.", "reason")

            self._require_manifest(manifest_id, manifest_version)
            custody = self._current_custody(manifest_id, manifest_version)
            if custody is None or custody.status == "VOID":
                raise _Refusal(
                    "no_effective_pickup",
                    f"Manifest {manifest_id} version {manifest_version} has no RECORDED or CORRECTED pickup custody "
                    f"to void.",
                    "manifest_id",
                )
            live = self._live_confirmation_for(manifest_id, manifest_version)
            if live is not None:
                raise _Refusal(
                    "live_delivery_confirmation",
                    f"Delivery confirmation {live.delivery_confirmation_id} version "
                    f"{live.delivery_confirmation_version} cites manifest {manifest_id} version {manifest_version}; "
                    f"void that confirmation first, then a fresh delivery_confirmation_id is required for any new "
                    f"confirmation.",
                    "manifest_id",
                )

            data = self._snapshot()
            rows = [
                row
                for row in data["pickup_custody_records"].values()
                if row["manifest_id"] == manifest_id and row["manifest_version"] == manifest_version
            ]
            rows.sort(key=lambda row: row["custody_version"])
            prior = rows[-1]
            key = self._custody_key(prior["pickup_custody_id"], prior["custody_version"] + 1)
            data["pickup_custody_records"][key] = {
                "pickup_custody_id": prior["pickup_custody_id"],
                "manifest_id": manifest_id,
                "manifest_version": manifest_version,
                "custody_version": prior["custody_version"] + 1,
                "pickup_at": prior["pickup_at"],
                "seal_number": prior["seal_number"],
                "package_count": prior["package_count"],
                "net_weight_grams": prior["net_weight_grams"],
                "status": "VOID",
                "supersedes_version": prior["custody_version"],
                "reason": reason,
                "recorded_at": self.config.current_time,
                "recorded_by_license_id": TRANSPORTER_LICENSE_ID,
            }
            self._commit(data)
            return self.config.pickup_custody_records[key].model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def export_delivery_confirmation(
        self,
        action: Literal["CREATE", "CORRECT", "VOID"],
        delivery_confirmation_id: str,
        manifest_id: Optional[str] = None,
        manifest_version: Optional[int] = None,
        delivered_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        package_count: Optional[int] = None,
        net_weight_grams: Optional[float] = None,
        condition: Optional[Literal["ACCEPTABLE", "EXCEPTION"]] = None,
        exception_code: Optional[Literal["SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE"]] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Create, correct or void the distributor's versioned delivery confirmation.

        CREATE needs an unused delivery_confirmation_id, the current manifest version with
        effective pickup custody and an ACTIVE locked assignment, delivered_at at or after the
        recorded pickup and not after current_time, and coherent condition and exception_code.
        ACCEPTABLE requires null exception_code and package_count and net_weight_grams equal to
        both the manifest and the pickup; WEIGHT_VARIANCE permits only net_weight_grams to
        differ from the pickup; SEAL_BROKEN and PACKAGE_DAMAGE retain the picked-up counts,
        weights and seal. CORRECT requires the current version to be non-void, requires a reason
        and at least one changed field, keeps manifest, transporter, destination, vehicle,
        driver, seal and pickup_at immutable, and cannot restate EXCEPTION as ACCEPTABLE. VOID
        requires a reason, restates no delivery field and is terminal for that ID.

        Args:
            action: CREATE, CORRECT or VOID.
            delivery_confirmation_id: Distributor's exact confirmation ID; unused for CREATE.
            manifest_id: Required for CREATE; for CORRECT or VOID omit or supply the existing ID.
            manifest_version: Required for CREATE; for CORRECT or VOID omit or supply the existing version.
            delivered_at: Delivery instant, ISO 8601 with a UTC offset; required for CREATE.
            package_count: Integer package count delivered; required for CREATE.
            net_weight_grams: Decimal grams delivered; required for CREATE.
            condition: ACCEPTABLE or EXCEPTION; required for CREATE.
            exception_code: SEAL_BROKEN, WEIGHT_VARIANCE or PACKAGE_DAMAGE; null only when ACCEPTABLE.
            reason: Required for CORRECT or VOID, null for CREATE; local audit text never sent on the wire.

        Returns:
            The exported confirmation wire record with delivery_confirmation_id, version,
            manifest reference, seal, pickup_at, delivered_at, counts/weights, condition,
            exception_code, status and supersedes_version.
        """
        try:
            action = _as_enum(action, ("CREATE", "CORRECT", "VOID"), "action")
            confirmation_id = _as_str(delivery_confirmation_id, "delivery_confirmation_id")
            current = self._current_confirmation(confirmation_id)
            now_dt = self._now()

            if action == "CREATE":
                if current is not None:
                    raise _Refusal(
                        "duplicate_delivery_confirmation_id",
                        f"Delivery confirmation {confirmation_id} already exists at version "
                        f"{current.delivery_confirmation_version}; use action CORRECT or VOID, or a new "
                        f"delivery_confirmation_id.",
                        "delivery_confirmation_id",
                    )
                if manifest_id is None or manifest_version is None:
                    raise _Refusal(
                        "missing_manifest_reference",
                        "action CREATE requires manifest_id and manifest_version.",
                        "manifest_id",
                    )
                mid = _as_str(manifest_id, "manifest_id")
                mver = _as_int(manifest_version, "manifest_version", minimum=1)
                if reason is not None:
                    raise _Refusal(
                        "field_not_allowed",
                        "action CREATE does not accept reason; omit it or pass null and use CORRECT later.",
                        "reason",
                    )
                record = self._require_manifest(mid, mver)
                current_manifest = self._current_manifest(mid)
                if current_manifest is None or current_manifest.manifest_version != mver:
                    raise _Refusal(
                        "manifest_not_current",
                        f"Manifest {mid} version {mver} is not current; the current version is "
                        f"{current_manifest.manifest_version if current_manifest else 'unknown'}.",
                        "manifest_version",
                    )
                pickup = self._effective_custody(mid, mver)
                if pickup is None:
                    raise _Refusal(
                        "pickup_not_recorded",
                        f"No effective pickup custody is recorded for manifest {mid} version {mver}; call "
                        f"record_pickup before exporting a delivery confirmation.",
                        "manifest_id",
                    )
                assignment = self._active_assignment(mid, mver)
                if assignment is None:
                    raise _Refusal(
                        "dispatch_assignment_missing",
                        f"Manifest {mid} version {mver} has no ACTIVE locked dispatch assignment; the delivery "
                        f"confirmation needs a vehicle and driver.",
                        "manifest_id",
                    )
                live = self._live_confirmation_for(mid, mver)
                if live is not None:
                    raise _Refusal(
                        "manifest_version_already_confirmed",
                        f"Delivery confirmation {live.delivery_confirmation_id} version "
                        f"{live.delivery_confirmation_version} is live for manifest {mid} version {mver}; correct "
                        f"or void it instead of creating another.",
                        "manifest_id",
                    )
                if delivered_at is None:
                    raise _Refusal("missing_field", "action CREATE requires delivered_at.", "delivered_at")
                if package_count is None:
                    raise _Refusal("missing_field", "action CREATE requires package_count.", "package_count")
                if net_weight_grams is None:
                    raise _Refusal("missing_field", "action CREATE requires net_weight_grams.", "net_weight_grams")
                if condition is None:
                    raise _Refusal("missing_field", "action CREATE requires condition.", "condition")

                delivered_dt = _parse_instant(delivered_at, "delivered_at")
                delivered_count = _as_int(package_count, "package_count", minimum=0)
                delivered_weight = _as_number(net_weight_grams, "net_weight_grams", minimum=0.0)
                delivery_condition = _as_enum(condition, CONDITIONS, "condition")
                code = None
                if exception_code is not None:
                    code = _as_enum(exception_code, EXCEPTION_CODES, "exception_code")

                pickup_dt = _parse_instant(pickup.pickup_at, "pickup_at")
                if delivered_dt < pickup_dt:
                    raise _Refusal(
                        "delivered_before_pickup",
                        f"delivered_at {_norm_instant(delivered_dt)} precedes the recorded pickup "
                        f"{pickup.pickup_at}.",
                        "delivered_at",
                    )
                if delivered_dt > now_dt:
                    raise _Refusal(
                        "delivery_in_future",
                        f"delivered_at {_norm_instant(delivered_dt)} is after current_time "
                        f"{self.config.current_time}.",
                        "delivered_at",
                    )
                errors = self._delivery_value_errors(
                    record, pickup, delivered_count, delivered_weight, delivery_condition, code
                )
                if errors:
                    raise _Refusal("delivery_condition_mismatch", "; ".join(errors), "condition")

                data = self._snapshot()
                key = self._confirmation_key(confirmation_id, 1)
                data["delivery_confirmations"][key] = {
                    "delivery_confirmation_id": confirmation_id,
                    "delivery_confirmation_version": 1,
                    "manifest_id": record.manifest_id,
                    "manifest_version": record.manifest_version,
                    "transporter_license_id": record.transporter_license_id,
                    "destination_license_id": record.destination_license_id,
                    "vehicle_id": assignment.vehicle_id,
                    "driver_id": assignment.driver_id,
                    "seal_number": pickup.seal_number,
                    "pickup_at": pickup.pickup_at,
                    "delivered_at": _norm_instant(delivered_dt),
                    "package_count": delivered_count,
                    "net_weight_grams": delivered_weight,
                    "condition": delivery_condition,
                    "exception_code": code,
                    "status": "DELIVERED",
                    "supersedes_version": None,
                    "exported_at": self.config.current_time,
                    "reason": None,
                }
                self._commit(data)
                return _confirmation_wire(self.config.delivery_confirmations[key])

            # CORRECT and VOID both need a live current version and a reason.
            if current is None:
                raise _Refusal(
                    "unknown_delivery_confirmation",
                    f"Delivery confirmation {confirmation_id} is not held; use action CREATE with manifest_id and "
                    f"manifest_version first.",
                    "delivery_confirmation_id",
                )
            if current.status == "VOID":
                raise _Refusal(
                    "confirmation_void",
                    f"Delivery confirmation {confirmation_id} version "
                    f"{current.delivery_confirmation_version} is VOID and terminal; a fresh "
                    f"delivery_confirmation_id is required.",
                    "delivery_confirmation_id",
                )
            if reason is None:
                raise _Refusal("missing_reason", f"action {action} requires reason.", "reason")
            reason_text = _as_str(reason, "reason")
            if not reason_text.strip():
                raise _Refusal("missing_reason", f"action {action} requires a non-empty reason.", "reason")
            if manifest_id is not None:
                supplied_id = _as_str(manifest_id, "manifest_id")
                if supplied_id != current.manifest_id:
                    raise _Refusal(
                        "immutable_field",
                        f"Delivery confirmation {confirmation_id} cites manifest {current.manifest_id}; "
                        f"manifest_id cannot be changed to {supplied_id}.",
                        "manifest_id",
                    )
            if manifest_version is not None:
                supplied_version = _as_int(manifest_version, "manifest_version", minimum=1)
                if supplied_version != current.manifest_version:
                    raise _Refusal(
                        "immutable_field",
                        f"Delivery confirmation {confirmation_id} cites manifest version "
                        f"{current.manifest_version}; manifest_version cannot be changed to {supplied_version}.",
                        "manifest_version",
                    )

            if action == "VOID":
                for field_name, supplied in (
                    ("delivered_at", delivered_at),
                    ("package_count", package_count),
                    ("net_weight_grams", net_weight_grams),
                    ("condition", condition),
                    ("exception_code", exception_code),
                ):
                    if supplied is not None:
                        raise _Refusal(
                            "field_not_allowed",
                            f"action VOID restates no delivery field; {field_name} must be omitted or null.",
                            field_name,
                        )
                data = self._snapshot()
                key = self._confirmation_key(
                    current.delivery_confirmation_id, current.delivery_confirmation_version + 1
                )
                data["delivery_confirmations"][key] = {
                    "delivery_confirmation_id": current.delivery_confirmation_id,
                    "delivery_confirmation_version": current.delivery_confirmation_version + 1,
                    "manifest_id": current.manifest_id,
                    "manifest_version": current.manifest_version,
                    "transporter_license_id": current.transporter_license_id,
                    "destination_license_id": current.destination_license_id,
                    "vehicle_id": current.vehicle_id,
                    "driver_id": current.driver_id,
                    "seal_number": current.seal_number,
                    "pickup_at": current.pickup_at,
                    "delivered_at": current.delivered_at,
                    "package_count": current.package_count,
                    "net_weight_grams": current.net_weight_grams,
                    "condition": current.condition,
                    "exception_code": current.exception_code,
                    "status": "VOID",
                    "supersedes_version": current.delivery_confirmation_version,
                    "exported_at": self.config.current_time,
                    "reason": reason_text,
                }
                self._commit(data)
                return _confirmation_wire(self.config.delivery_confirmations[key])

            # action == "CORRECT"
            record = self._require_manifest(current.manifest_id, current.manifest_version)
            pickup = self._effective_custody(current.manifest_id, current.manifest_version)
            if pickup is None:
                raise _Refusal(
                    "pickup_not_recorded",
                    f"Manifest {current.manifest_id} version {current.manifest_version} has no effective pickup "
                    f"custody to evidence.",
                    "manifest_id",
                )
            new_delivered = (
                current.delivered_at if delivered_at is None else _norm_instant(_parse_instant(delivered_at, "delivered_at"))
            )
            new_count = current.package_count if package_count is None else _as_int(package_count, "package_count", minimum=0)
            new_weight = (
                current.net_weight_grams
                if net_weight_grams is None
                else _as_number(net_weight_grams, "net_weight_grams", minimum=0.0)
            )
            new_condition = current.condition if condition is None else _as_enum(condition, CONDITIONS, "condition")
            if exception_code is None:
                new_code = current.exception_code
            else:
                new_code = _as_enum(exception_code, EXCEPTION_CODES, "exception_code")
            if current.condition == "EXCEPTION" and new_condition == "ACCEPTABLE":
                raise _Refusal(
                    "exception_cannot_be_cleared",
                    f"Delivery confirmation {confirmation_id} records condition EXCEPTION; a correction cannot "
                    f"restate it as ACCEPTABLE. Void it and export a fresh confirmation ID if the evidence changed.",
                    "condition",
                )

            delivered_dt = _parse_instant(new_delivered, "delivered_at")
            pickup_dt = _parse_instant(pickup.pickup_at, "pickup_at")
            if delivered_dt < pickup_dt:
                raise _Refusal(
                    "delivered_before_pickup",
                    f"delivered_at {_norm_instant(delivered_dt)} precedes the recorded pickup {pickup.pickup_at}.",
                    "delivered_at",
                )
            if delivered_dt > now_dt:
                raise _Refusal(
                    "delivery_in_future",
                    f"delivered_at {_norm_instant(delivered_dt)} is after current_time {self.config.current_time}.",
                    "delivered_at",
                )
            errors = self._delivery_value_errors(record, pickup, new_count, new_weight, new_condition, new_code)
            if errors:
                raise _Refusal("delivery_condition_mismatch", "; ".join(errors), "condition")

            changed = (
                new_delivered != current.delivered_at
                or new_count != current.package_count
                or not _dec_eq(new_weight, current.net_weight_grams)
                or new_condition != current.condition
                or new_code != current.exception_code
            )
            if not changed:
                raise _Refusal(
                    "no_changes",
                    f"Delivery confirmation {confirmation_id} version {current.delivery_confirmation_version} would "
                    f"not change; supply at least one changed delivery field for CORRECT.",
                    "delivery_confirmation_id",
                )

            data = self._snapshot()
            key = self._confirmation_key(current.delivery_confirmation_id, current.delivery_confirmation_version + 1)
            data["delivery_confirmations"][key] = {
                "delivery_confirmation_id": current.delivery_confirmation_id,
                "delivery_confirmation_version": current.delivery_confirmation_version + 1,
                "manifest_id": current.manifest_id,
                "manifest_version": current.manifest_version,
                "transporter_license_id": current.transporter_license_id,
                "destination_license_id": current.destination_license_id,
                "vehicle_id": current.vehicle_id,
                "driver_id": current.driver_id,
                "seal_number": current.seal_number,
                "pickup_at": current.pickup_at,
                "delivered_at": new_delivered,
                "package_count": new_count,
                "net_weight_grams": new_weight,
                "condition": new_condition,
                "exception_code": new_code,
                "status": "CORRECTED",
                "supersedes_version": current.delivery_confirmation_version,
                "exported_at": self.config.current_time,
                "reason": reason_text,
            }
            self._commit(data)
            return _confirmation_wire(self.config.delivery_confirmations[key])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_delivery_confirmations(
        self,
        delivery_confirmation_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        current_only: bool = False,
        status: Optional[Literal["DELIVERED", "CORRECTED", "VOID"]] = None,
    ) -> dict:
        """List exported delivery-confirmation versions with local correction reasons.

        Read-only. Rows are sorted by delivery_confirmation_id then version and carry every wire
        field plus exported_at, is_current and the local reason.

        Args:
            delivery_confirmation_id: Optional exact confirmation ID filter.
            manifest_id: Optional exact manifest ID filter.
            current_only: If true, return only the highest delivery_confirmation_version per ID.
            status: Optional status filter: DELIVERED, CORRECTED or VOID.

        Returns:
            A delivery_confirmations array; use delivery_confirmation_id with
            export_delivery_confirmation to correct or void, and the manifest fields to reconcile
            against list_transfer_manifests.
        """
        try:
            if delivery_confirmation_id is not None:
                delivery_confirmation_id = _as_str(delivery_confirmation_id, "delivery_confirmation_id")
            if manifest_id is not None:
                manifest_id = _as_str(manifest_id, "manifest_id")
            if status is not None:
                status = _as_enum(status, DELIVERY_STATUSES, "status")
            flag = bool(current_only) if current_only is not None else False

            records = sorted(
                self.config.delivery_confirmations.values(),
                key=lambda c: (c.delivery_confirmation_id, c.delivery_confirmation_version),
            )
            current_map = self._current_confirmation_map()
            rows = []
            for record in records:
                if delivery_confirmation_id is not None and record.delivery_confirmation_id != delivery_confirmation_id:
                    continue
                if manifest_id is not None and record.manifest_id != manifest_id:
                    continue
                if status is not None and record.status != status:
                    continue
                is_current = (
                    current_map.get(record.delivery_confirmation_id) is not None
                    and current_map[record.delivery_confirmation_id].delivery_confirmation_version
                    == record.delivery_confirmation_version
                )
                if flag and not is_current:
                    continue
                row = _confirmation_wire(record)
                row["exported_at"] = record.exported_at
                row["is_current"] = is_current
                row["reason"] = record.reason
                rows.append(row)
            return {"delivery_confirmations": rows}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_license_references(self) -> dict:
        """List the shared license and facility rows used for import validation and pickup gating.

        Read-only. Returns the four held rows (CUL-0142, LAB-0087, TRA-0214, RET-0311) in stable
        license_id order with legal name, facility, license type, status and valid_until.

        Returns:
            A licenses array; each row carries license_id, legal_name, facility_id, license_type,
            status and valid_until for use with import_transfer_manifest and preflight_pickup.
        """
        rows = [self.config.license_references[key].model_dump() for key in sorted(self.config.license_references)]
        return {"licenses": rows}

    @tool
    def list_fleet_resources(self) -> dict:
        """List local fleet vehicles and drivers for assignment discovery and eligibility checks.

        Read-only. Vehicles carry status and compliance_expires_on; drivers carry status, agent
        registration status and registration expiry.

        Returns:
            A vehicles array and a drivers array; pass vehicle_id and driver_id to
            assign_dispatch and check eligibility with preflight_pickup.
        """
        vehicles = [self.config.vehicles[key].model_dump() for key in sorted(self.config.vehicles)]
        drivers = [self.config.drivers[key].model_dump() for key in sorted(self.config.drivers)]
        return {"vehicles": vehicles, "drivers": drivers}


TOOL_CLASS = ValleyCannabisDistribution
