"""ColdRouteCarrier dispatch desk for the HarvestBend food-rescue network.

The carrier imports versioned transport_request wires from Harvest Bend Food Bank,
dispatches compliant vehicles and drivers, records immutable pickup and delivery
custody evidence (timestamps, seals, temperatures, condition) and exports versioned
delivery_confirmation wires to the food bank or the pantry.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time as time_of_day, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - availability depends on host tz database
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


WINDOW_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")

ZoneCode = Literal["REFRIGERATED", "FROZEN", "AMBIENT"]
ConditionCode = Literal["ACCEPTABLE", "ACCEPT_WITH_EXCEPTION", "REJECTED"]
RecipientCode = Literal["HarvestBendFoodBank", "CornerstonePantry"]


# --------------------------------------------------------------------------- #
# pure helpers
# --------------------------------------------------------------------------- #
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_one_decimal(value) -> bool:
    if not _is_number(value):
        return False
    try:
        as_float = float(value)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(as_float):
        return False
    try:
        dec = Decimal(str(value))
    except Exception:
        return False
    return -dec.as_tuple().exponent <= 1


def _parse_utc(value) -> Optional[datetime]:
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
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _parse_window(value) -> Optional[Tuple[time_of_day, time_of_day]]:
    if not isinstance(value, str):
        return None
    match = WINDOW_RE.match(value)
    if not match:
        return None
    start = time_of_day(int(match.group(1)), int(match.group(2)))
    end = time_of_day(int(match.group(3)), int(match.group(4)))
    if start >= end:
        return None
    return start, end


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def _central_offset_hours(instant: datetime) -> int:
    start = datetime.combine(_nth_sunday(instant.year, 3, 2), time_of_day(8, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(instant.year, 11, 1), time_of_day(7, 0), tzinfo=timezone.utc)
    return -5 if start <= instant < end else -6


def _local_time(instant: datetime, tz_name: str) -> datetime:
    if ZoneInfo is not None:
        try:
            return instant.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
    return instant.astimezone(timezone(timedelta(hours=_central_offset_hours(instant))))


# --------------------------------------------------------------------------- #
# reference models
# --------------------------------------------------------------------------- #
class Site(BaseModel):
    site_id: str = Field(default="", description="Stable site identifier such as HB-WAREHOUSE-01.")
    name: str = Field(default="", description="Human-readable site name.")
    site_type: Literal["DONOR_STORE", "FOOD_BANK_WAREHOUSE", "PANTRY"] = Field(
        default="DONOR_STORE", description="DONOR_STORE, FOOD_BANK_WAREHOUSE or PANTRY."
    )


class Vehicle(BaseModel):
    vehicle_id: str = Field(default="", description="Stable carrier vehicle identifier.")
    description: str = Field(default="", description="Vehicle body and equipment description.")
    supported_temperature_zones: List[ZoneCode] = Field(
        default_factory=list, description="Zone codes the vehicle can carry."
    )


class Driver(BaseModel):
    driver_id: str = Field(default="", description="Stable carrier driver identifier.")
    name: str = Field(default="", description="Driver name.")
    cdl_expires_on: str = Field(default="", description="CDL expiry date (YYYY-MM-DD).")


class SealStock(BaseModel):
    seal_id: str = Field(default="", description="Pre-numbered seal serial.")
    status: Literal["AVAILABLE", "APPLIED"] = Field(
        default="AVAILABLE", description="AVAILABLE or APPLIED; APPLIED is terminal."
    )


class TemperatureZoneStandard(BaseModel):
    zone_code: ZoneCode = Field(default="REFRIGERATED", description="REFRIGERATED, FROZEN or AMBIENT.")
    min_f: Optional[float] = Field(
        default=None, description="Inclusive lower acceptance bound in Fahrenheit; null when the zone has none."
    )
    max_f: Optional[float] = Field(
        default=None, description="Inclusive upper acceptance bound in Fahrenheit."
    )


# --------------------------------------------------------------------------- #
# wire / dispatch / custody models
# --------------------------------------------------------------------------- #
class TransportRequestVersion(BaseModel):
    transport_id: str = Field(default="", description="Fixed peer business identifier for the transport request.")
    version: int = Field(default=1, ge=1, description="Positive integer version.")
    previous_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    status: Literal["REQUESTED", "CANCELLED"] = Field(default="REQUESTED", description="REQUESTED or CANCELLED.")
    purpose: Literal["DONATION_PICKUP", "AGENCY_DELIVERY"] = Field(
        default="DONATION_PICKUP", description="DONATION_PICKUP or AGENCY_DELIVERY."
    )
    pickup_site_id: str = Field(default="", description="Site identifier from Site reference data.")
    pickup_date: str = Field(default="", description="Pickup calendar date in America/Chicago.")
    pickup_window: str = Field(default="", description="Local appointment window HH:MM-HH:MM, America/Chicago.")
    delivery_site_id: str = Field(default="", description="Site identifier from Site reference data.")
    temperature_zone: ZoneCode = Field(default="REFRIGERATED", description="REFRIGERATED, FROZEN or AMBIENT.")
    estimated_pounds: int = Field(default=0, ge=0, description="Whole-pound planning estimate.")
    source_type: Literal["DONATION_OFFER", "AGENCY_ORDER"] = Field(
        default="DONATION_OFFER", description="Upstream peer record type; stored verbatim, not adjudicated."
    )
    source_id: str = Field(default="", description="Peer business identifier of the upstream source record.")
    source_version: int = Field(default=1, ge=1, description="Version of the upstream source record.")


class CarrierDispatch(BaseModel):
    dispatch_id: str = Field(default="", description="Local unique dispatch identifier.")
    transport_id: str = Field(default="", description="Transport request business identifier being executed.")
    transport_version: int = Field(default=1, ge=1, description="Pinned transport request version.")
    vehicle_id: str = Field(default="", description="Vehicle reference identifier.")
    driver_id: str = Field(default="", description="Driver reference identifier.")
    planned_precool_f: float = Field(default=0.0, description="Planned pre-cool set-point in Fahrenheit, one decimal.")
    status: Literal["ASSIGNED", "EXECUTED", "CANCELLED"] = Field(
        default="ASSIGNED", description="ASSIGNED, EXECUTED or CANCELLED."
    )
    window_exception_reason: Optional[str] = Field(
        default=None, description="Local text set when pickup fell outside the request pickup window."
    )


class PickupCustody(BaseModel):
    custody_id: str = Field(default="", description="Local unique pickup custody identifier.")
    version: int = Field(default=1, ge=1, description="Positive integer version; each correction increments by one.")
    previous_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior pickup custody version."
    )
    dispatch_id: str = Field(default="", description="Dispatch being executed.")
    transport_id: str = Field(default="", description="Transport request business identifier.")
    transport_version: int = Field(default=1, ge=1, description="Pinned transport request version.")
    picked_up_at: str = Field(default="", description="ISO 8601 UTC pickup timestamp.")
    seal_applied: str = Field(default="", description="Seal serial applied at pickup.")
    temperature_f: float = Field(default=0.0, description="Loading temperature in Fahrenheit, one decimal.")
    precool_verified: bool = Field(default=False, description="True when pre-cool was verified before loading.")
    sanitary_check_passed: bool = Field(default=False, description="True when the vehicle sanitary check passed.")
    window_exception_reason: Optional[str] = Field(
        default=None, description="Local text set when the pickup time is outside the request pickup window."
    )


class DeliveryCustody(BaseModel):
    custody_id: str = Field(default="", description="Local unique delivery custody identifier.")
    version: int = Field(default=1, ge=1, description="Positive integer version; each correction increments by one.")
    previous_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior delivery custody version."
    )
    dispatch_id: str = Field(default="", description="Dispatch being completed.")
    transport_id: str = Field(default="", description="Transport request business identifier.")
    transport_version: int = Field(default=1, ge=1, description="Pinned transport request version.")
    delivered_at: str = Field(default="", description="ISO 8601 UTC delivery timestamp.")
    received_pounds: int = Field(default=0, ge=0, description="Whole pounds actually handed over.")
    temperature_f: float = Field(default=0.0, description="Unloading temperature in Fahrenheit, one decimal.")
    condition: ConditionCode = Field(default="ACCEPTABLE", description="Observed receiving condition.")
    seal_found: str = Field(default="", description="Seal serial verified at delivery.")
    seal_intact: bool = Field(default=True, description="True when the delivery seal was intact.")


class DeliveryConfirmation(BaseModel):
    confirmation_id: str = Field(default="", description="DEL-YYYY-NNNN carrier business identifier.")
    version: int = Field(default=1, ge=1, description="Positive integer version.")
    previous_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    status: Literal["DELIVERED", "VOID"] = Field(default="DELIVERED", description="DELIVERED or VOID.")
    transport_id: str = Field(default="", description="Frozen transport request business identifier.")
    transport_version: int = Field(default=1, ge=1, description="Frozen transport request version.")
    delivered_at: str = Field(default="", description="ISO 8601 UTC delivery timestamp.")
    received_pounds: int = Field(default=0, ge=0, description="Whole pounds handed over.")
    temperature_f: float = Field(default=0.0, description="Unloading temperature in Fahrenheit, one decimal.")
    condition: ConditionCode = Field(default="ACCEPTABLE", description="Observed receiving condition.")
    seal_id: str = Field(default="", description="Seal serial verified at delivery.")
    recipient: RecipientCode = Field(
        default="HarvestBendFoodBank", description="Local routing metadata; never part of the wire payload."
    )


# --------------------------------------------------------------------------- #
# seeds
# --------------------------------------------------------------------------- #
def _default_sites() -> Dict[str, Site]:
    rows = [
        Site(site_id="HB-WAREHOUSE-01", name="Harvest Bend Food Bank Warehouse", site_type="FOOD_BANK_WAREHOUSE"),
        Site(site_id="NG-MADISON-03", name="Northfield Grocers Madison Store", site_type="DONOR_STORE"),
        Site(site_id="NG-JANESVILLE-01", name="Northfield Grocers Janesville Store", site_type="DONOR_STORE"),
        Site(site_id="CP-003", name="Cornerstone Pantry", site_type="PANTRY"),
    ]
    return {row.site_id: row for row in rows}


def _default_vehicles() -> Dict[str, Vehicle]:
    rows = [
        Vehicle(
            vehicle_id="CRV-101",
            description="Two-temperature reefer body with 35-41 F and 0 F compartments",
            supported_temperature_zones=["REFRIGERATED", "FROZEN"],
        ),
        Vehicle(
            vehicle_id="CRV-102",
            description="Single-compartment refrigerated van",
            supported_temperature_zones=["REFRIGERATED"],
        ),
        Vehicle(
            vehicle_id="CRV-103",
            description="Insulated ambient box truck",
            supported_temperature_zones=["AMBIENT"],
        ),
        Vehicle(
            vehicle_id="CRV-104",
            description="Multi-temperature reefer trailer with refrigerated, frozen and ambient compartments",
            supported_temperature_zones=["REFRIGERATED", "FROZEN", "AMBIENT"],
        ),
    ]
    return {row.vehicle_id: row for row in rows}


def _default_drivers() -> Dict[str, Driver]:
    rows = [
        Driver(driver_id="DRV-07", name="Marcus Holloway", cdl_expires_on="2027-08-31"),
        Driver(driver_id="DRV-12", name="Priya Raman", cdl_expires_on="2026-06-30"),
        Driver(driver_id="DRV-19", name="Tyrell Banks", cdl_expires_on="2028-02-28"),
    ]
    return {row.driver_id: row for row in rows}


def _default_seals() -> Dict[str, SealStock]:
    rows = [
        SealStock(seal_id="SL-884211", status="AVAILABLE"),
        SealStock(seal_id="SL-884212", status="AVAILABLE"),
        SealStock(seal_id="SL-884213", status="AVAILABLE"),
        SealStock(seal_id="SL-884307", status="AVAILABLE"),
        SealStock(seal_id="SL-884308", status="AVAILABLE"),
    ]
    return {row.seal_id: row for row in rows}


def _default_zones() -> Dict[str, TemperatureZoneStandard]:
    rows = [
        TemperatureZoneStandard(zone_code="REFRIGERATED", min_f=None, max_f=41.0),
        TemperatureZoneStandard(zone_code="FROZEN", min_f=None, max_f=0.0),
        TemperatureZoneStandard(zone_code="AMBIENT", min_f=50.0, max_f=70.0),
    ]
    return {row.zone_code: row for row in rows}


# --------------------------------------------------------------------------- #
# main state model
# --------------------------------------------------------------------------- #
class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-03-02T14:00:00+00:00", description="Runtime clock; the only 'now' of the carrier desk."
    )
    time_zone: str = Field(default="America/Chicago", description="IANA time zone for every local calendar date.")
    transport_requests: Dict[str, TransportRequestVersion] = Field(
        default_factory=dict, description="Every received transport_request version, keyed '<transport_id>|<version>'."
    )
    dispatches: Dict[str, CarrierDispatch] = Field(default_factory=dict, description="Local dispatches by dispatch_id.")
    pickup_custodies: Dict[str, PickupCustody] = Field(
        default_factory=dict,
        description="Append-only pickup custody versions keyed '<custody_id>|<version>'; highest version is current.",
    )
    delivery_custodies: Dict[str, DeliveryCustody] = Field(
        default_factory=dict,
        description="Append-only delivery custody versions keyed '<custody_id>|<version>'; highest version is current.",
    )
    confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Append-only delivery_confirmation versions keyed '<confirmation_id>|<version>'; highest version is current.",
    )
    sites: Dict[str, Site] = Field(default_factory=_default_sites, description="Carrier site reference data.")
    vehicles: Dict[str, Vehicle] = Field(default_factory=_default_vehicles, description="Carrier vehicle reference data.")
    drivers: Dict[str, Driver] = Field(default_factory=_default_drivers, description="Carrier driver reference data.")
    seals: Dict[str, SealStock] = Field(default_factory=_default_seals, description="Pre-numbered seal stock.")
    temperature_zones: Dict[str, TemperatureZoneStandard] = Field(
        default_factory=_default_zones, description="Acceptance bounds per temperature zone."
    )


AUTHORING_POLICY = {
    "seed": ["/sites", "/vehicles", "/drivers", "/seals", "/temperature_zones", "/time_zone"],
    "advance": ["/current_time"],
    "protected": [],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check carrier-domain invariants for Seed/Advance authoring without mutating either state."""
    after_requests = after.get("transport_requests", {}) or {}

    request_groups: Dict[str, List[dict]] = {}
    for key, row in after_requests.items():
        transport_id = row.get("transport_id")
        version = row.get("version")
        if key != f"{transport_id}|{version}":
            raise ValueError(
                f"Transport request row {key!r} must be keyed '<transport_id>|<version>'; expected key {transport_id}|{version}."
            )
        if not _is_int(version) or version < 1:
            raise ValueError(
                f"Transport request {transport_id!r} field 'version' must be a positive integer; got {version!r}."
            )
        request_groups.setdefault(transport_id, []).append(row)

    for transport_id, rows in request_groups.items():
        rows.sort(key=lambda item: item.get("version") or 0)
        for index, row in enumerate(rows):
            expected_version = index + 1
            if row.get("version") != expected_version:
                raise ValueError(
                    f"Transport request {transport_id!r} field 'version' must run 1..{len(rows)} without gaps; found {row.get('version')!r}."
                )
            expected_previous = None if index == 0 else index
            if row.get("previous_version") != expected_previous:
                raise ValueError(
                    f"Transport request {transport_id!r} version {expected_version} field 'previous_version' must be {expected_previous!r}; got {row.get('previous_version')!r}."
                )

    if mode == "advance":
        for collection in ("transport_requests", "pickup_custodies", "delivery_custodies", "confirmations"):
            before_rows = before.get(collection, {}) or {}
            after_rows = after.get(collection, {}) or {}
            for key, row in before_rows.items():
                if key not in after_rows:
                    raise ValueError(
                        f"Committed {collection} record {key!r} cannot be removed; append a higher version instead."
                    )
                if after_rows[key] != row:
                    raise ValueError(
                        f"Committed {collection} record {key!r} cannot be changed; append a higher version instead."
                    )

    dispatches = after.get("dispatches", {}) or {}
    seen_pairs = set()
    for dispatch_id, row in dispatches.items():
        pair = (row.get("transport_id"), row.get("transport_version"))
        if pair in seen_pairs:
            raise ValueError(
                f"Dispatch {dispatch_id!r} duplicates transport {pair[0]!r} version {pair[1]!r}; one dispatch per transport version is allowed."
            )
        seen_pairs.add(pair)
        if f"{pair[0]}|{pair[1]}" not in after_requests:
            raise ValueError(
                f"Dispatch {dispatch_id!r} field 'transport_version' cites transport {pair[0]!r} version {pair[1]!r}, which has not been imported."
            )

    for collection, key_field, label in (
        ("pickup_custodies", "custody_id", "Pickup custody"),
        ("delivery_custodies", "custody_id", "Delivery custody"),
        ("confirmations", "confirmation_id", "Delivery confirmation"),
    ):
        groups: Dict[str, List[dict]] = {}
        for key, row in (after.get(collection, {}) or {}).items():
            identifier = row.get(key_field)
            expected_key = f"{identifier}|{row.get('version')}"
            if key != expected_key:
                raise ValueError(
                    f"{label} row {key!r} must be keyed '<{key_field}>|<version>'; expected key {expected_key!r}."
                )
            if collection != "confirmations" and row.get("dispatch_id") not in dispatches:
                raise ValueError(
                    f"{label} {key!r} field 'dispatch_id' cites dispatch {row.get('dispatch_id')!r}, which does not exist."
                )
            groups.setdefault(identifier, []).append(row)

        for identifier, rows in groups.items():
            rows.sort(key=lambda item: item.get("version") or 0)
            for index, row in enumerate(rows):
                expected_version = index + 1
                if row.get("version") != expected_version:
                    raise ValueError(
                        f"{label} {identifier!r} field 'version' must run 1..{len(rows)} without gaps; found {row.get('version')!r}."
                    )
                expected_previous = None if index == 0 else index
                if row.get("previous_version") != expected_previous:
                    raise ValueError(
                        f"{label} {identifier!r} version {expected_version} field 'previous_version' must be {expected_previous!r}; got {row.get('previous_version')!r}."
                    )
            if collection == "confirmations":
                first_transport = (rows[0].get("transport_id"), rows[0].get("transport_version"))
                for row in rows:
                    if (row.get("transport_id"), row.get("transport_version")) != first_transport:
                        raise ValueError(
                            f"Delivery confirmation {identifier!r} fields 'transport_id'/'transport_version' are frozen at {first_transport[0]!r} version {first_transport[1]!r}."
                        )
                if f"{first_transport[0]}|{first_transport[1]}" not in after_requests:
                    raise ValueError(
                        f"Delivery confirmation {identifier!r} cites transport {first_transport[0]!r} version {first_transport[1]!r}, which has not been imported."
                    )
                for row in rows[:-1]:
                    if row.get("status") == "VOID":
                        raise ValueError(
                            f"Delivery confirmation {identifier!r} version {row.get('version')} is VOID and terminal; no later version may be appended."
                        )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class ColdRouteCarrier:
    """Refrigerated-carrier dispatch desk: transport requests, dispatch, custody and confirmations."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        payload = {"code": code, "message": message}
        if field is not None:
            payload["field"] = field
        return {"error": payload, "success": False}

    def _year(self) -> int:
        parsed = _parse_utc(self.config.current_time)
        return parsed.year if parsed is not None else 2026

    def _now(self) -> Optional[datetime]:
        return _parse_utc(self.config.current_time)

    def _versions(self, transport_id: str) -> List[TransportRequestVersion]:
        rows = [row for row in self.config.transport_requests.values() if row.transport_id == transport_id]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_row(self, transport_id: str) -> Optional[TransportRequestVersion]:
        rows = self._versions(transport_id)
        return rows[-1] if rows else None

    def _request_row(self, transport_id: str, version: int) -> Optional[TransportRequestVersion]:
        return self.config.transport_requests.get(f"{transport_id}|{version}")

    def _wire(self, row: TransportRequestVersion) -> dict:
        return {
            "transport_id": row.transport_id,
            "version": row.version,
            "previous_version": row.previous_version,
            "status": row.status,
            "purpose": row.purpose,
            "pickup_site_id": row.pickup_site_id,
            "pickup_date": row.pickup_date,
            "pickup_window": row.pickup_window,
            "delivery_site_id": row.delivery_site_id,
            "temperature_zone": row.temperature_zone,
            "estimated_pounds": row.estimated_pounds,
            "source_type": row.source_type,
            "source_id": row.source_id,
            "source_version": row.source_version,
        }

    def _confirmation_wire(self, row: DeliveryConfirmation) -> dict:
        return {
            "confirmation_id": row.confirmation_id,
            "version": row.version,
            "previous_version": row.previous_version,
            "status": row.status,
            "transport_id": row.transport_id,
            "transport_version": row.transport_version,
            "delivered_at": row.delivered_at,
            "received_pounds": row.received_pounds,
            "temperature_f": float(row.temperature_f),
            "condition": row.condition,
            "seal_id": row.seal_id,
        }

    def _dispatch_view(self, row: CarrierDispatch) -> dict:
        view = {
            "dispatch_id": row.dispatch_id,
            "transport_id": row.transport_id,
            "transport_version": row.transport_version,
            "vehicle_id": row.vehicle_id,
            "driver_id": row.driver_id,
            "planned_precool_f": float(row.planned_precool_f),
            "status": row.status,
        }
        if row.window_exception_reason is not None:
            view["window_exception_reason"] = row.window_exception_reason
        return view

    def _dispatch_for_version(self, transport_id: str, transport_version: int) -> Optional[CarrierDispatch]:
        for row in self.config.dispatches.values():
            if row.transport_id == transport_id and row.transport_version == transport_version:
                return row
        return None

    def _current_pickup(self, custody_id: str) -> Optional[PickupCustody]:
        rows = [row for row in self.config.pickup_custodies.values() if row.custody_id == custody_id]
        if not rows:
            return None
        rows.sort(key=lambda row: row.version)
        return rows[-1]

    def _current_delivery(self, custody_id: str) -> Optional[DeliveryCustody]:
        rows = [row for row in self.config.delivery_custodies.values() if row.custody_id == custody_id]
        if not rows:
            return None
        rows.sort(key=lambda row: row.version)
        return rows[-1]

    def _pickup_versions(self, dispatch_id: str) -> List[PickupCustody]:
        rows = [row for row in self.config.pickup_custodies.values() if row.dispatch_id == dispatch_id]
        rows.sort(key=lambda row: row.version)
        return rows

    def _delivery_versions(self, dispatch_id: str) -> List[DeliveryCustody]:
        rows = [row for row in self.config.delivery_custodies.values() if row.dispatch_id == dispatch_id]
        rows.sort(key=lambda row: row.version)
        return rows

    def _pickup_for_dispatch(self, dispatch_id: str) -> Optional[PickupCustody]:
        rows = self._pickup_versions(dispatch_id)
        return rows[-1] if rows else None

    def _delivery_for_dispatch(self, dispatch_id: str) -> Optional[DeliveryCustody]:
        rows = self._delivery_versions(dispatch_id)
        return rows[-1] if rows else None

    def _pickup_view(self, row: PickupCustody) -> dict:
        return {
            "custody_id": row.custody_id,
            "version": row.version,
            "previous_version": row.previous_version,
            "picked_up_at": row.picked_up_at,
            "seal_applied": row.seal_applied,
            "temperature_f": float(row.temperature_f),
            "precool_verified": row.precool_verified,
            "sanitary_check_passed": row.sanitary_check_passed,
            "window_exception_reason": row.window_exception_reason,
        }

    def _delivery_view(self, row: DeliveryCustody) -> dict:
        return {
            "custody_id": row.custody_id,
            "version": row.version,
            "previous_version": row.previous_version,
            "delivered_at": row.delivered_at,
            "received_pounds": row.received_pounds,
            "temperature_f": float(row.temperature_f),
            "condition": row.condition,
            "seal_found": row.seal_found,
            "seal_intact": row.seal_intact,
        }

    def _locked_by_confirmation(self, transport_id: str, transport_version: int) -> Optional[DeliveryConfirmation]:
        for identifier in sorted({row.confirmation_id for row in self.config.confirmations.values()}):
            head = self._current_confirmation(identifier)
            if head is None:
                continue
            if (
                head.transport_id == transport_id
                and head.transport_version == transport_version
                and head.status != "VOID"
            ):
                return head
        return None

    def _condition_error(
        self,
        zone_code: str,
        reading: float,
        seal_value: str,
        seal_intact: bool,
        pickup_seal: Optional[str],
    ) -> Optional[dict]:
        within_zone = self._within_zone(zone_code, reading)
        seal_ok = bool(seal_intact) and (pickup_seal is None or seal_value == pickup_seal)
        if within_zone and seal_ok:
            return None
        low, high = self._zone_bounds(zone_code)
        return self._error(
            "CONDITION_EVIDENCE_CONFLICT",
            (
                f"condition ACCEPTABLE requires a {zone_code} reading within {low}..{high} F (recorded {reading}) "
                f"and an intact seal matching the current pickup seal {pickup_seal if pickup_seal else 'n/a'} "
                f"(found {seal_value}, intact {seal_intact}); use ACCEPT_WITH_EXCEPTION or REJECTED."
            ),
            "condition",
        )

    def _zone_bounds(self, zone_code: str) -> Tuple[Optional[float], Optional[float]]:
        standard = self.config.temperature_zones.get(zone_code)
        if standard is None:
            return (None, None)
        return (standard.min_f, standard.max_f)

    def _within_zone(self, zone_code: str, temperature_f: float) -> bool:
        low, high = self._zone_bounds(zone_code)
        if high is not None and temperature_f > high:
            return False
        if low is not None and temperature_f < low:
            return False
        return True

    def _next_id(self, prefix: str, taken) -> str:
        year = self._year()
        head = f"{prefix}-{year}-"
        top = 0
        for identifier in taken:
            if identifier.startswith(head):
                suffix = identifier[len(head):]
                if suffix.isdigit():
                    top = max(top, int(suffix))
        return f"{head}{top + 1:04d}"

    def _recipient_for(self, row: TransportRequestVersion) -> Optional[str]:
        site = self.config.sites.get(row.delivery_site_id)
        if site is None:
            return None
        if row.purpose == "DONATION_PICKUP" and site.site_type == "FOOD_BANK_WAREHOUSE":
            return "HarvestBendFoodBank"
        if row.purpose == "AGENCY_DELIVERY" and site.site_type == "PANTRY":
            return "CornerstonePantry"
        return None

    def _install(self, work: MainModel) -> MainModel:
        validated = MainModel(**work.model_dump())
        self.config = validated
        return validated

    # ------------------------------------------------------------------ #
    # tools
    # ------------------------------------------------------------------ #
    @tool
    def import_transport_request(
        self,
        transport_id: str,
        version: int,
        previous_version: Optional[int],
        status: str,
        purpose: str,
        pickup_site_id: str,
        pickup_date: str,
        pickup_window: str,
        delivery_site_id: str,
        temperature_zone: str,
        estimated_pounds: int,
        source_type: str,
        source_id: str,
        source_version: int,
    ) -> dict:
        """Import one version of a Harvest Bend Food Bank transport_request wire exactly as produced by export_transport_request.

        Args:
            transport_id: Fixed peer business identifier of the transport request.
            version: Positive integer version; the first version is 1 and each later version is the prior version plus 1.
            previous_version: Null only when version is 1; otherwise the immediately prior version (version minus 1).
            status: REQUESTED or CANCELLED.
            purpose: DONATION_PICKUP or AGENCY_DELIVERY.
            pickup_site_id: Pickup site identifier present in carrier site reference data.
            pickup_date: Pickup calendar date (YYYY-MM-DD) in America/Chicago.
            pickup_window: Local appointment window HH:MM-HH:MM in America/Chicago with start before end.
            delivery_site_id: Delivery site identifier present in carrier site reference data.
            temperature_zone: REFRIGERATED, FROZEN or AMBIENT.
            estimated_pounds: Whole-pound planning estimate, integer greater than or equal to 0.
            source_type: DONATION_OFFER or AGENCY_ORDER; stored verbatim and not adjudicated.
            source_id: Upstream peer business identifier; stored verbatim.
            source_version: Upstream record version, positive integer; stored verbatim.

        Returns:
            The accepted transport_request wire object with all fourteen keys. On refusal returns an error envelope with code and message and writes nothing; use list_transport_requests to see every retained version.
        """
        for field, value in (
            ("transport_id", transport_id),
            ("status", status),
            ("purpose", purpose),
            ("pickup_site_id", pickup_site_id),
            ("pickup_date", pickup_date),
            ("pickup_window", pickup_window),
            ("delivery_site_id", delivery_site_id),
            ("temperature_zone", temperature_zone),
            ("source_type", source_type),
            ("source_id", source_id),
        ):
            if not isinstance(value, str) or value == "":
                return self._error("INVALID_TYPE", f"{field} must be a non-empty string.", field)

        if not _is_int(version) or version < 1:
            return self._error("INVALID_VERSION", "version must be a positive integer.", "version")
        if previous_version is not None and (not _is_int(previous_version) or previous_version < 1):
            return self._error(
                "INVALID_PREVIOUS_VERSION", "previous_version must be null or a positive integer.", "previous_version"
            )
        if version == 1 and previous_version is not None:
            return self._error("INVALID_PREVIOUS_VERSION", "previous_version must be null on version 1.", "previous_version")
        if version > 1 and previous_version != version - 1:
            return self._error(
                "INVALID_PREVIOUS_VERSION",
                f"version {version} must carry previous_version {version - 1}.",
                "previous_version",
            )

        if status not in ("REQUESTED", "CANCELLED"):
            return self._error("INVALID_STATUS", f"status {status!r} is not accepted.", "status")
        if purpose not in ("DONATION_PICKUP", "AGENCY_DELIVERY"):
            return self._error("INVALID_PURPOSE", f"purpose {purpose!r} is not accepted.", "purpose")
        if temperature_zone not in ("REFRIGERATED", "FROZEN", "AMBIENT"):
            return self._error(
                "INVALID_TEMPERATURE_ZONE", f"temperature_zone {temperature_zone!r} is not accepted.", "temperature_zone"
            )
        if source_type not in ("DONATION_OFFER", "AGENCY_ORDER"):
            return self._error("INVALID_SOURCE_TYPE", f"source_type {source_type!r} is not accepted.", "source_type")

        if pickup_site_id not in self.config.sites:
            return self._error(
                "UNKNOWN_SITE",
                f"pickup_site_id {pickup_site_id!r} is not in carrier site reference data: {sorted(self.config.sites)}.",
                "pickup_site_id",
            )
        if delivery_site_id not in self.config.sites:
            return self._error(
                "UNKNOWN_SITE",
                f"delivery_site_id {delivery_site_id!r} is not in carrier site reference data: {sorted(self.config.sites)}.",
                "delivery_site_id",
            )
        if _parse_date(pickup_date) is None:
            return self._error("INVALID_PICKUP_DATE", "pickup_date must be a calendar date formatted YYYY-MM-DD.", "pickup_date")
        if _parse_window(pickup_window) is None:
            return self._error(
                "INVALID_PICKUP_WINDOW",
                "pickup_window must be HH:MM-HH:MM in America/Chicago with the start time before the end time.",
                "pickup_window",
            )
        if not _is_int(estimated_pounds) or estimated_pounds < 0:
            return self._error("INVALID_ESTIMATED_POUNDS", "estimated_pounds must be an integer greater than or equal to 0.", "estimated_pounds")
        if not _is_int(source_version) or source_version < 1:
            return self._error("INVALID_SOURCE_VERSION", "source_version must be a positive integer.", "source_version")

        candidate = TransportRequestVersion(
            transport_id=transport_id,
            version=version,
            previous_version=previous_version,
            status=status,
            purpose=purpose,
            pickup_site_id=pickup_site_id,
            pickup_date=pickup_date,
            pickup_window=pickup_window,
            delivery_site_id=delivery_site_id,
            temperature_zone=temperature_zone,
            estimated_pounds=estimated_pounds,
            source_type=source_type,
            source_id=source_id,
            source_version=source_version,
        )
        candidate_values = candidate.model_dump()

        existing = self._versions(transport_id)
        if existing:
            highest = existing[-1]
            same_version = next((row for row in existing if row.version == version), None)
            if same_version is not None:
                if same_version.model_dump() == candidate_values:
                    return self._error(
                        "DUPLICATE_IMPORT",
                        f"Transport request {transport_id} version {version} already exists with identical values.",
                        "version",
                    )
                return self._error(
                    "VERSION_CONFLICT",
                    f"Transport request {transport_id} version {version} already exists with different values; send a new version {highest.version + 1} with previous_version {highest.version}.",
                    "version",
                )
            if version < highest.version:
                return self._error(
                    "STALE_VERSION",
                    f"Transport request {transport_id} version {version} is older than the current version {highest.version}; only version {highest.version + 1} can be accepted next.",
                    "version",
                )
            if version > highest.version + 1:
                return self._error(
                    "MISSING_PREDECESSOR",
                    f"Transport request {transport_id} version {version} skips version {highest.version + 1}; the next acceptable version is {highest.version + 1}.",
                    "version",
                )
        else:
            if version != 1:
                return self._error(
                    "MISSING_PREDECESSOR",
                    f"Transport request {transport_id} has no imported version; the first accepted version must be 1, not {version}.",
                    "version",
                )

        work = self.config.model_copy(deep=True)
        work.transport_requests[f"{transport_id}|{version}"] = candidate
        self._install(work)
        return self._wire(candidate)

    @tool
    def list_transport_requests(self, transport_id: Optional[str] = None) -> dict:
        """List received transport_request versions grouped per transport_id, newest version first.

        Args:
            transport_id: Optional transport request business identifier; omit to list every stored transport request.

        Returns:
            An object with transport_requests, one group per transport_id sorted by transport_id, each holding transport_id, current_version (the highest positive version) and versions, the exact stored wire objects in descending version order. No pagination.
        """
        if transport_id is not None and not isinstance(transport_id, str):
            return self._error("INVALID_TYPE", "transport_id must be a string when provided.", "transport_id")

        identifiers = sorted({row.transport_id for row in self.config.transport_requests.values()})
        if transport_id is not None:
            identifiers = [identifier for identifier in identifiers if identifier == transport_id]

        groups = []
        for identifier in identifiers:
            versions = self._versions(identifier)
            versions.reverse()
            groups.append(
                {
                    "transport_id": identifier,
                    "current_version": versions[0].version,
                    "versions": [self._wire(row) for row in versions],
                }
            )
        return {"transport_requests": groups}

    @tool
    def assign_dispatch(
        self,
        transport_id: str,
        transport_version: int,
        vehicle_id: str,
        driver_id: str,
        planned_precool_f: float,
    ) -> dict:
        """Create or replan the carrier dispatch for the current, non-cancelled transport request version.

        Args:
            transport_id: Transport request business identifier from list_transport_requests.
            transport_version: Current transport request version to dispatch.
            vehicle_id: Vehicle identifier from list_reference_data with resource_type vehicles; it must support the request temperature_zone.
            driver_id: Driver identifier from list_reference_data with resource_type drivers; the CDL must expire on or after the request pickup_date.
            planned_precool_f: Planned pre-cool set-point in degrees Fahrenheit to one decimal place, within the zone acceptance bounds (not rounded).

        Returns:
            The dispatch object with dispatch_id, transport_id, transport_version, vehicle_id, driver_id, planned_precool_f and status, plus window_exception_reason when set. Pass dispatch_id to record_pickup_custody; a refused assignment writes nothing.
        """
        if not isinstance(transport_id, str) or transport_id == "":
            return self._error("INVALID_TYPE", "transport_id must be a non-empty string.", "transport_id")
        if not _is_int(transport_version) or transport_version < 1:
            return self._error("INVALID_VERSION", "transport_version must be a positive integer.", "transport_version")

        versions = self._versions(transport_id)
        if not versions:
            return self._error(
                "TRANSPORT_NOT_FOUND",
                f"Transport request {transport_id} has not been imported; import its transport_request wire first.",
                "transport_id",
            )
        row = self._request_row(transport_id, transport_version)
        if row is None:
            return self._error(
                "VERSION_NOT_FOUND",
                f"Transport request {transport_id} has no imported version {transport_version}; imported versions are {[item.version for item in versions]}.",
                "transport_version",
            )
        current = versions[-1]
        if row.version != current.version:
            return self._error(
                "STALE_VERSION",
                f"Transport request {transport_id} version {row.version} is not the current version {current.version}; assign the dispatch to version {current.version}.",
                "transport_version",
            )
        if row.status == "CANCELLED":
            return self._error(
                "REQUEST_CANCELLED",
                f"Transport request {transport_id} version {row.version} is CANCELLED and cannot be dispatched.",
                "transport_version",
            )

        vehicle = self.config.vehicles.get(vehicle_id) if isinstance(vehicle_id, str) else None
        if vehicle is None:
            return self._error(
                "VEHICLE_NOT_FOUND",
                f"vehicle_id {vehicle_id!r} is not in carrier vehicle reference data: {sorted(self.config.vehicles)}.",
                "vehicle_id",
            )
        if row.temperature_zone not in vehicle.supported_temperature_zones:
            capable = sorted(
                item.vehicle_id
                for item in self.config.vehicles.values()
                if row.temperature_zone in item.supported_temperature_zones
            )
            return self._error(
                "VEHICLE_ZONE_MISMATCH",
                f"Vehicle {vehicle_id} does not support temperature zone {row.temperature_zone}; zone-capable vehicles are {capable}.",
                "vehicle_id",
            )

        driver = self.config.drivers.get(driver_id) if isinstance(driver_id, str) else None
        if driver is None:
            return self._error(
                "DRIVER_NOT_FOUND",
                f"driver_id {driver_id!r} is not in carrier driver reference data: {sorted(self.config.drivers)}.",
                "driver_id",
            )
        pickup_date = _parse_date(row.pickup_date)
        cdl_expires = _parse_date(driver.cdl_expires_on)
        if pickup_date is None or cdl_expires is None or cdl_expires < pickup_date:
            return self._error(
                "DRIVER_CDL_EXPIRED",
                f"Driver {driver_id} has CDL expiry {driver.cdl_expires_on}, which is before the pickup date {row.pickup_date}.",
                "driver_id",
            )

        if not _is_one_decimal(planned_precool_f):
            return self._error(
                "INVALID_PRECOOL",
                "planned_precool_f must be a finite temperature in degrees Fahrenheit with at most one decimal place.",
                "planned_precool_f",
            )
        precool = float(planned_precool_f)
        low, high = self._zone_bounds(row.temperature_zone)
        if high is not None and precool > high:
            return self._error(
                "PRECOOL_OUT_OF_ZONE",
                f"planned_precool_f {precool} is above the {row.temperature_zone} upper bound {high} F.",
                "planned_precool_f",
            )
        if low is not None and precool < low:
            return self._error(
                "PRECOOL_OUT_OF_ZONE",
                f"planned_precool_f {precool} is below the {row.temperature_zone} lower bound {low} F.",
                "planned_precool_f",
            )

        existing = self._dispatch_for_version(transport_id, transport_version)
        work = self.config.model_copy(deep=True)
        if existing is not None:
            if existing.status == "CANCELLED":
                return self._error(
                    "DISPATCH_CANCELLED",
                    f"Dispatch {existing.dispatch_id} is CANCELLED and terminal for transport {transport_id} version {transport_version}; a higher transport version is required.",
                    "transport_version",
                )
            if existing.status == "EXECUTED" or self._pickup_for_dispatch(existing.dispatch_id) is not None:
                return self._error(
                    "DISPATCH_EXECUTED",
                    f"Dispatch {existing.dispatch_id} already has pickup custody and cannot be replanned.",
                    "transport_version",
                )
            dispatch = work.dispatches[existing.dispatch_id]
            dispatch.vehicle_id = vehicle.vehicle_id
            dispatch.driver_id = driver.driver_id
            dispatch.planned_precool_f = precool
            self._install(work)
            return self._dispatch_view(self.config.dispatches[existing.dispatch_id])

        dispatch_id = self._next_id("DSP", list(self.config.dispatches.keys()))
        created = CarrierDispatch(
            dispatch_id=dispatch_id,
            transport_id=transport_id,
            transport_version=transport_version,
            vehicle_id=vehicle.vehicle_id,
            driver_id=driver.driver_id,
            planned_precool_f=precool,
            status="ASSIGNED",
            window_exception_reason=None,
        )
        work.dispatches[dispatch_id] = created
        self._install(work)
        return self._dispatch_view(self.config.dispatches[dispatch_id])

    @tool
    def cancel_dispatch(self, dispatch_id: str) -> dict:
        """Cancel an uncompleted carrier dispatch locally; no outbound wire is produced.

        Args:
            dispatch_id: Dispatch identifier from assign_dispatch.

        Returns:
            The dispatch object with status CANCELLED. Retrying the same transport version requires a higher transport version imported through import_transport_request; an already cancelled dispatch or one with delivery custody is refused and nothing is written.
        """
        if not isinstance(dispatch_id, str) or dispatch_id == "":
            return self._error("INVALID_TYPE", "dispatch_id must be a non-empty string.", "dispatch_id")
        dispatch = self.config.dispatches.get(dispatch_id)
        if dispatch is None:
            return self._error(
                "DISPATCH_NOT_FOUND",
                f"Dispatch {dispatch_id!r} does not exist; dispatch identifiers are {sorted(self.config.dispatches)}.",
                "dispatch_id",
            )
        if dispatch.status == "CANCELLED":
            return self._error(
                "DISPATCH_ALREADY_CANCELLED",
                f"Dispatch {dispatch_id} is already CANCELLED and terminal.",
                "dispatch_id",
            )
        if self._delivery_for_dispatch(dispatch_id) is not None:
            return self._error(
                "DELIVERY_ALREADY_RECORDED",
                f"Dispatch {dispatch_id} already has delivery custody; export its delivery confirmation instead of cancelling.",
                "dispatch_id",
            )
        work = self.config.model_copy(deep=True)
        work.dispatches[dispatch_id].status = "CANCELLED"
        self._install(work)
        return self._dispatch_view(self.config.dispatches[dispatch_id])

    @tool
    def record_pickup_custody(
        self,
        dispatch_id: str,
        picked_up_at: str,
        seal_id: str,
        temperature_f: float,
        precool_verified: bool,
        sanitary_check_passed: bool,
        window_exception_reason: Optional[str] = None,
    ) -> dict:
        """Record immutable pickup custody for an assigned dispatch and consume the applied seal.

        Args:
            dispatch_id: Dispatch identifier from assign_dispatch.
            picked_up_at: ISO 8601 UTC pickup timestamp with an explicit offset; at or before current_time and on the request pickup_date in America/Chicago.
            seal_id: Available seal serial from list_reference_data with resource_type seals; it becomes APPLIED and cannot be reused.
            temperature_f: Loading temperature in degrees Fahrenheit with at most one decimal place, not rounded.
            precool_verified: Must be true, meaning the planned pre-cool set-point was verified before loading.
            sanitary_check_passed: Must be true, meaning the vehicle sanitary-condition check passed.
            window_exception_reason: Required only when the local pickup time falls outside the request pickup_window; it is stored on the dispatch and must be omitted inside the window.

        Returns:
            The pickup custody record with custody_id, dispatch_id, transport_id, transport_version, picked_up_at, seal_applied, temperature_f, precool_verified and sanitary_check_passed. Record delivery custody next.
        """
        if not isinstance(dispatch_id, str) or dispatch_id == "":
            return self._error("INVALID_TYPE", "dispatch_id must be a non-empty string.", "dispatch_id")
        dispatch = self.config.dispatches.get(dispatch_id)
        if dispatch is None:
            return self._error(
                "DISPATCH_NOT_FOUND",
                f"Dispatch {dispatch_id!r} does not exist; dispatch identifiers are {sorted(self.config.dispatches)}.",
                "dispatch_id",
            )
        if self._pickup_for_dispatch(dispatch_id) is not None:
            return self._error(
                "PICKUP_ALREADY_RECORDED",
                f"Dispatch {dispatch_id} already has pickup custody; a transport version is picked up once.",
                "dispatch_id",
            )
        for existing in self.config.pickup_custodies.values():
            if existing.transport_id == dispatch.transport_id and existing.transport_version == dispatch.transport_version:
                return self._error(
                    "PICKUP_ALREADY_RECORDED",
                    f"Transport {dispatch.transport_id} version {dispatch.transport_version} already has pickup custody {existing.custody_id}.",
                    "dispatch_id",
                )
        if dispatch.status == "CANCELLED":
            return self._error(
                "DISPATCH_CANCELLED",
                f"Dispatch {dispatch_id} is CANCELLED and cannot record pickup custody.",
                "dispatch_id",
            )
        if dispatch.status != "ASSIGNED":
            return self._error(
                "DISPATCH_NOT_ASSIGNED",
                f"Dispatch {dispatch_id} has status {dispatch.status}; only an ASSIGNED dispatch can record pickup custody.",
                "dispatch_id",
            )

        row = self._request_row(dispatch.transport_id, dispatch.transport_version)
        if row is None:
            return self._error(
                "TRANSPORT_NOT_FOUND",
                f"Transport request {dispatch.transport_id} version {dispatch.transport_version} is missing from state.",
                "dispatch_id",
            )
        current = self._current_row(dispatch.transport_id)
        if current is not None and current.version != dispatch.transport_version:
            return self._error(
                "STALE_DISPATCH",
                f"Dispatch {dispatch_id} pins transport {dispatch.transport_id} version {dispatch.transport_version} but version {current.version} is current; assign_dispatch for version {current.version} and record its pickup instead.",
                "dispatch_id",
            )
        if row.status == "CANCELLED":
            return self._error(
                "REQUEST_CANCELLED",
                f"Transport request {dispatch.transport_id} version {dispatch.transport_version} is CANCELLED; record no pickup for it.",
                "dispatch_id",
            )

        picked_up = _parse_utc(picked_up_at)
        if picked_up is None:
            return self._error(
                "INVALID_TIMESTAMP",
                "picked_up_at must be an ISO 8601 UTC timestamp with an explicit offset, for example 2026-03-04T14:02:00Z.",
                "picked_up_at",
            )
        now = self._now()
        if now is not None and picked_up > now:
            return self._error(
                "FUTURE_TIMESTAMP",
                f"picked_up_at {picked_up_at} is after current_time {self.config.current_time}; pickup cannot be recorded before it happens.",
                "picked_up_at",
            )
        local = _local_time(picked_up, self.config.time_zone)
        if local.date().isoformat() != row.pickup_date:
            return self._error(
                "PICKUP_DATE_MISMATCH",
                f"picked_up_at {picked_up_at} is {local.date().isoformat()} in {self.config.time_zone} but the request pickup_date is {row.pickup_date}.",
                "picked_up_at",
            )

        window = _parse_window(row.pickup_window)
        inside_window = False
        if window is not None:
            clock = local.replace(tzinfo=None).time()
            inside_window = window[0] <= clock <= window[1]
        if inside_window and window_exception_reason is not None:
            return self._error(
                "WINDOW_REASON_NOT_ALLOWED",
                f"Pickup at {local.strftime('%H:%M')} is inside the request window {row.pickup_window}; omit window_exception_reason.",
                "window_exception_reason",
            )
        if not inside_window:
            if not isinstance(window_exception_reason, str) or window_exception_reason.strip() == "":
                return self._error(
                    "WINDOW_EXCEPTION_REASON_REQUIRED",
                    f"Pickup at {local.strftime('%H:%M')} is outside the request window {row.pickup_window}; provide a non-empty window_exception_reason.",
                    "window_exception_reason",
                )

        if precool_verified is not True:
            return self._error("PRECOOL_NOT_VERIFIED", "precool_verified must be true; pre-cooling is verified before loading.", "precool_verified")
        if sanitary_check_passed is not True:
            return self._error("SANITARY_CHECK_FAILED", "sanitary_check_passed must be true; the vehicle sanitary check must pass before loading.", "sanitary_check_passed")

        if not isinstance(seal_id, str) or seal_id == "":
            return self._error("INVALID_TYPE", "seal_id must be a non-empty string.", "seal_id")
        seal = self.config.seals.get(seal_id)
        if seal is None:
            return self._error(
                "SEAL_NOT_FOUND",
                f"seal_id {seal_id!r} is not in seal stock; available seals are {sorted(s for s, r in self.config.seals.items() if r.status == 'AVAILABLE')}.",
                "seal_id",
            )
        if seal.status != "AVAILABLE":
            return self._error(
                "SEAL_NOT_AVAILABLE",
                f"Seal {seal_id} is already APPLIED and cannot be reused; available seals are {sorted(s for s, r in self.config.seals.items() if r.status == 'AVAILABLE')}.",
                "seal_id",
            )

        if not _is_one_decimal(temperature_f):
            return self._error(
                "INVALID_TEMPERATURE",
                "temperature_f must be a finite temperature in degrees Fahrenheit with at most one decimal place.",
                "temperature_f",
            )

        custody_id = self._next_id("PUC", {row.custody_id for row in self.config.pickup_custodies.values()})
        recorded_reason = window_exception_reason if not inside_window else None
        custody = PickupCustody(
            custody_id=custody_id,
            version=1,
            previous_version=None,
            dispatch_id=dispatch_id,
            transport_id=dispatch.transport_id,
            transport_version=dispatch.transport_version,
            picked_up_at=picked_up_at,
            seal_applied=seal_id,
            temperature_f=float(temperature_f),
            precool_verified=True,
            sanitary_check_passed=True,
            window_exception_reason=recorded_reason,
        )
        key = f"{custody_id}|1"
        work = self.config.model_copy(deep=True)
        work.pickup_custodies[key] = custody
        work.seals[seal_id].status = "APPLIED"
        work.dispatches[dispatch_id].status = "EXECUTED"
        work.dispatches[dispatch_id].window_exception_reason = recorded_reason
        self._install(work)
        return self.config.pickup_custodies[key].model_dump()

    @tool
    def correct_pickup_custody(
        self,
        custody_id: str,
        picked_up_at: Optional[str] = None,
        seal_id: Optional[str] = None,
        temperature_f: Optional[float] = None,
        window_exception_reason: Optional[str] = None,
    ) -> dict:
        """Correct pickup custody evidence by appending a higher version while no non-void delivery confirmation exists.

        Args:
            custody_id: Pickup custody identifier from record_pickup_custody or get_transport_status.
            picked_up_at: Optional corrected ISO 8601 UTC pickup timestamp with an explicit offset; at or before current_time, on the request pickup_date in America/Chicago, and not after any current delivery time.
            seal_id: Optional corrected seal serial; when it differs the superseded seal returns to AVAILABLE and the replacement must be AVAILABLE, becoming APPLIED.
            temperature_f: Optional corrected loading temperature in degrees Fahrenheit with at most one decimal place, not rounded.
            window_exception_reason: Optional non-empty reason, required when the corrected pickup time falls outside the request pickup window; it becomes null when the time is inside the window.

        Returns:
            The new pickup custody version with custody_id, version, previous_version, dispatch_id, transport_id, transport_version and every corrected evidence field. The superseded version and its seal history stay readable through get_transport_status.
        """
        if not isinstance(custody_id, str) or custody_id == "":
            return self._error("INVALID_TYPE", "custody_id must be a non-empty string.", "custody_id")
        current = self._current_pickup(custody_id)
        if current is None:
            return self._error(
                "CUSTODY_NOT_FOUND",
                f"Pickup custody {custody_id!r} does not exist; identifiers are {sorted({row.custody_id for row in self.config.pickup_custodies.values()})}.",
                "custody_id",
            )
        locked = self._locked_by_confirmation(current.transport_id, current.transport_version)
        if locked is not None:
            return self._error(
                "CUSTODY_LOCKED",
                f"Pickup custody {custody_id} is locked by delivery confirmation {locked.confirmation_id} version {locked.version}; void that confirmation before correcting custody.",
                "custody_id",
            )
        dispatch = self.config.dispatches.get(current.dispatch_id)
        row = self._request_row(current.transport_id, current.transport_version)
        if dispatch is None or row is None:
            return self._error(
                "CUSTODY_NOT_FOUND",
                f"Pickup custody {custody_id} has no dispatch or transport version {current.transport_version} on record.",
                "custody_id",
            )
        delivery = self._delivery_for_dispatch(current.dispatch_id)

        next_time = current.picked_up_at
        if picked_up_at is not None:
            parsed = _parse_utc(picked_up_at)
            if parsed is None:
                return self._error(
                    "INVALID_TIMESTAMP",
                    "picked_up_at must be an ISO 8601 UTC timestamp with an explicit offset, for example 2026-03-04T14:02:00Z.",
                    "picked_up_at",
                )
            now = self._now()
            if now is not None and parsed > now:
                return self._error(
                    "FUTURE_TIMESTAMP",
                    f"picked_up_at {picked_up_at} is after current_time {self.config.current_time}; pickup cannot be recorded before it happens.",
                    "picked_up_at",
                )
            local = _local_time(parsed, self.config.time_zone)
            if local.date().isoformat() != row.pickup_date:
                return self._error(
                    "PICKUP_DATE_MISMATCH",
                    f"picked_up_at {picked_up_at} is {local.date().isoformat()} in {self.config.time_zone} but the request pickup_date is {row.pickup_date}.",
                    "picked_up_at",
                )
            if delivery is not None:
                delivered = _parse_utc(delivery.delivered_at)
                if delivered is not None and parsed > delivered:
                    return self._error(
                        "PICKUP_AFTER_DELIVERY",
                        f"picked_up_at {picked_up_at} is after the delivery time {delivery.delivered_at}.",
                        "picked_up_at",
                    )
            next_time = picked_up_at

        parsed_next = _parse_utc(next_time)
        local_next = _local_time(parsed_next, self.config.time_zone) if parsed_next is not None else None
        window = _parse_window(row.pickup_window)
        inside_window = False
        if window is not None and local_next is not None:
            clock = local_next.replace(tzinfo=None).time()
            inside_window = window[0] <= clock <= window[1]
        if inside_window:
            next_reason: Optional[str] = None
        else:
            candidate = window_exception_reason if window_exception_reason is not None else current.window_exception_reason
            if not isinstance(candidate, str) or candidate.strip() == "":
                return self._error(
                    "WINDOW_EXCEPTION_REASON_REQUIRED",
                    f"Pickup time is outside the request window {row.pickup_window}; provide a non-empty window_exception_reason.",
                    "window_exception_reason",
                )
            next_reason = candidate

        next_seal = current.seal_applied
        if seal_id is not None:
            if not isinstance(seal_id, str) or seal_id == "":
                return self._error("INVALID_TYPE", "seal_id must be a non-empty seal serial.", "seal_id")
            next_seal = seal_id

        next_temperature = float(current.temperature_f)
        if temperature_f is not None:
            if not _is_one_decimal(temperature_f):
                return self._error(
                    "INVALID_TEMPERATURE",
                    "temperature_f must be a finite temperature in degrees Fahrenheit with at most one decimal place.",
                    "temperature_f",
                )
            next_temperature = float(temperature_f)

        if (
            next_time == current.picked_up_at
            and next_seal == current.seal_applied
            and next_temperature == float(current.temperature_f)
            and next_reason == current.window_exception_reason
        ):
            return self._error(
                "NO_CHANGE",
                f"Pickup custody {custody_id} version {current.version} already holds these values; supply at least one corrected field.",
                "custody_id",
            )

        seal_changed = next_seal != current.seal_applied
        if seal_changed:
            replacement = self.config.seals.get(next_seal)
            if replacement is None:
                return self._error(
                    "SEAL_NOT_FOUND",
                    f"seal_id {next_seal!r} is not in seal stock; available seals are {sorted(s for s, r in self.config.seals.items() if r.status == 'AVAILABLE')}.",
                    "seal_id",
                )
            if replacement.status != "AVAILABLE":
                return self._error(
                    "SEAL_NOT_AVAILABLE",
                    f"Seal {next_seal} is already APPLIED and cannot be reused; available seals are {sorted(s for s, r in self.config.seals.items() if r.status == 'AVAILABLE')}.",
                    "seal_id",
                )

        new_version = current.version + 1
        corrected = PickupCustody(
            custody_id=current.custody_id,
            version=new_version,
            previous_version=current.version,
            dispatch_id=current.dispatch_id,
            transport_id=current.transport_id,
            transport_version=current.transport_version,
            picked_up_at=next_time,
            seal_applied=next_seal,
            temperature_f=next_temperature,
            precool_verified=current.precool_verified,
            sanitary_check_passed=current.sanitary_check_passed,
            window_exception_reason=next_reason,
        )
        key = f"{custody_id}|{new_version}"
        work = self.config.model_copy(deep=True)
        if seal_changed:
            if current.seal_applied in work.seals:
                work.seals[current.seal_applied].status = "AVAILABLE"
            work.seals[next_seal].status = "APPLIED"
        work.pickup_custodies[key] = corrected
        work.dispatches[current.dispatch_id].window_exception_reason = next_reason
        self._install(work)
        return self.config.pickup_custodies[key].model_dump()

    @tool
    def record_delivery_custody(
        self,
        dispatch_id: str,
        delivered_at: str,
        received_pounds: int,
        temperature_f: float,
        condition: str,
        seal_found: str,
        seal_intact: bool,
    ) -> dict:
        """Record immutable delivery custody at the receiving dock for a picked-up dispatch.

        Args:
            dispatch_id: Dispatch identifier from assign_dispatch that has pickup custody.
            delivered_at: ISO 8601 UTC delivery timestamp with an explicit offset; at or after the pickup time and at or before current_time.
            received_pounds: Whole pounds actually handed over, integer greater than or equal to 0; it need not equal estimated_pounds.
            temperature_f: Unloading temperature in degrees Fahrenheit with at most one decimal place, not rounded.
            condition: ACCEPTABLE, ACCEPT_WITH_EXCEPTION or REJECTED.
            seal_found: Seal serial verified on the trailer at delivery.
            seal_intact: True when the delivery seal was intact; false forces a non-ACCEPTABLE condition.

        Returns:
            The delivery custody record with custody_id, dispatch_id, transport_id, transport_version, delivered_at, received_pounds, temperature_f, condition, seal_found and seal_intact. Call export_delivery_confirmation next to produce the wire.
        """
        if not isinstance(dispatch_id, str) or dispatch_id == "":
            return self._error("INVALID_TYPE", "dispatch_id must be a non-empty string.", "dispatch_id")
        dispatch = self.config.dispatches.get(dispatch_id)
        if dispatch is None:
            return self._error(
                "DISPATCH_NOT_FOUND",
                f"Dispatch {dispatch_id!r} does not exist; dispatch identifiers are {sorted(self.config.dispatches)}.",
                "dispatch_id",
            )
        if self._delivery_for_dispatch(dispatch_id) is not None:
            return self._error(
                "DELIVERY_ALREADY_RECORDED",
                f"Dispatch {dispatch_id} already has delivery custody; correct the confirmation version instead.",
                "dispatch_id",
            )
        if dispatch.status == "CANCELLED":
            return self._error(
                "DISPATCH_CANCELLED",
                f"Dispatch {dispatch_id} is CANCELLED and cannot record delivery custody.",
                "dispatch_id",
            )
        pickup = self._pickup_for_dispatch(dispatch_id)
        if pickup is None:
            return self._error(
                "PICKUP_NOT_RECORDED",
                f"Dispatch {dispatch_id} has no pickup custody; record_pickup_custody is required first.",
                "dispatch_id",
            )

        row = self._request_row(dispatch.transport_id, dispatch.transport_version)
        if row is None:
            return self._error(
                "TRANSPORT_NOT_FOUND",
                f"Transport request {dispatch.transport_id} version {dispatch.transport_version} is missing from state.",
                "dispatch_id",
            )

        delivered = _parse_utc(delivered_at)
        if delivered is None:
            return self._error(
                "INVALID_TIMESTAMP",
                "delivered_at must be an ISO 8601 UTC timestamp with an explicit offset, for example 2026-03-04T16:12:00Z.",
                "delivered_at",
            )
        picked_up = _parse_utc(pickup.picked_up_at)
        if picked_up is not None and delivered < picked_up:
            return self._error(
                "DELIVERY_BEFORE_PICKUP",
                f"delivered_at {delivered_at} is before the pickup time {pickup.picked_up_at}.",
                "delivered_at",
            )
        now = self._now()
        if now is not None and delivered > now:
            return self._error(
                "FUTURE_TIMESTAMP",
                f"delivered_at {delivered_at} is after current_time {self.config.current_time}; delivery cannot be recorded before it happens.",
                "delivered_at",
            )

        if not _is_int(received_pounds) or received_pounds < 0:
            return self._error(
                "INVALID_POUNDS", "received_pounds must be a whole-pound integer greater than or equal to 0.", "received_pounds"
            )
        if not _is_one_decimal(temperature_f):
            return self._error(
                "INVALID_TEMPERATURE",
                "temperature_f must be a finite temperature in degrees Fahrenheit with at most one decimal place.",
                "temperature_f",
            )
        if condition not in ("ACCEPTABLE", "ACCEPT_WITH_EXCEPTION", "REJECTED"):
            return self._error(
                "INVALID_CONDITION",
                f"condition {condition!r} is not accepted; use ACCEPTABLE, ACCEPT_WITH_EXCEPTION or REJECTED.",
                "condition",
            )
        if not isinstance(seal_found, str) or seal_found == "":
            return self._error("INVALID_TYPE", "seal_found must be a non-empty seal serial.", "seal_found")
        if not isinstance(seal_intact, bool):
            return self._error("INVALID_TYPE", "seal_intact must be a boolean.", "seal_intact")

        reading = float(temperature_f)
        seal_ok = seal_intact and seal_found == pickup.seal_applied
        if condition == "ACCEPTABLE" and not (seal_ok and self._within_zone(row.temperature_zone, reading)):
            low, high = self._zone_bounds(row.temperature_zone)
            return self._error(
                "CONDITION_EVIDENCE_CONFLICT",
                (
                    f"condition ACCEPTABLE requires a {row.temperature_zone} reading within {low}..{high} F (recorded {reading}) "
                    f"and the pickup seal {pickup.seal_applied} intact (found {seal_found}, intact {seal_intact}); "
                    "use ACCEPT_WITH_EXCEPTION or REJECTED."
                ),
                "condition",
            )

        custody_id = self._next_id("DEC", {row.custody_id for row in self.config.delivery_custodies.values()})
        custody = DeliveryCustody(
            custody_id=custody_id,
            version=1,
            previous_version=None,
            dispatch_id=dispatch_id,
            transport_id=dispatch.transport_id,
            transport_version=dispatch.transport_version,
            delivered_at=delivered_at,
            received_pounds=received_pounds,
            temperature_f=reading,
            condition=condition,
            seal_found=seal_found,
            seal_intact=seal_intact,
        )
        key = f"{custody_id}|1"
        work = self.config.model_copy(deep=True)
        work.delivery_custodies[key] = custody
        self._install(work)
        return self.config.delivery_custodies[key].model_dump()

    @tool
    def correct_delivery_custody(
        self,
        custody_id: str,
        delivered_at: Optional[str] = None,
        received_pounds: Optional[int] = None,
        temperature_f: Optional[float] = None,
        condition: Optional[str] = None,
        seal_found: Optional[str] = None,
        seal_intact: Optional[bool] = None,
    ) -> dict:
        """Correct delivery custody evidence by appending a higher version while no non-void delivery confirmation exists.

        Args:
            custody_id: Delivery custody identifier from record_delivery_custody or get_transport_status.
            delivered_at: Optional corrected ISO 8601 UTC delivery timestamp with an explicit offset; at or after the current pickup time and at or before current_time.
            received_pounds: Optional corrected whole pounds handed over, integer greater than or equal to 0.
            temperature_f: Optional corrected unloading temperature in degrees Fahrenheit with at most one decimal place, not rounded.
            condition: Optional corrected ACCEPTABLE, ACCEPT_WITH_EXCEPTION or REJECTED; ACCEPTABLE needs an in-zone reading and an intact seal matching the current pickup seal.
            seal_found: Optional corrected delivery seal serial; must be non-empty.
            seal_intact: Optional corrected seal-intact flag.

        Returns:
            The new delivery custody version with custody_id, version, previous_version, dispatch_id, transport_id, transport_version and every corrected evidence field; the earlier versions stay readable. Call export_delivery_confirmation afterwards to send the corrected wire.
        """
        if not isinstance(custody_id, str) or custody_id == "":
            return self._error("INVALID_TYPE", "custody_id must be a non-empty string.", "custody_id")
        current = self._current_delivery(custody_id)
        if current is None:
            return self._error(
                "CUSTODY_NOT_FOUND",
                f"Delivery custody {custody_id!r} does not exist; identifiers are {sorted({row.custody_id for row in self.config.delivery_custodies.values()})}.",
                "custody_id",
            )
        locked = self._locked_by_confirmation(current.transport_id, current.transport_version)
        if locked is not None:
            return self._error(
                "CUSTODY_LOCKED",
                f"Delivery custody {custody_id} is locked by delivery confirmation {locked.confirmation_id} version {locked.version}; void that confirmation before correcting custody.",
                "custody_id",
            )
        dispatch = self.config.dispatches.get(current.dispatch_id)
        pickup = self._pickup_for_dispatch(current.dispatch_id)
        row = self._request_row(current.transport_id, current.transport_version)
        if dispatch is None or pickup is None or row is None:
            return self._error(
                "CUSTODY_NOT_FOUND",
                f"Delivery custody {custody_id} has no dispatch, pickup custody or transport version {current.transport_version} on record.",
                "custody_id",
            )

        next_delivered_at = current.delivered_at
        if delivered_at is not None:
            parsed = _parse_utc(delivered_at)
            if parsed is None:
                return self._error(
                    "INVALID_TIMESTAMP",
                    "delivered_at must be an ISO 8601 UTC timestamp with an explicit offset, for example 2026-03-04T16:12:00Z.",
                    "delivered_at",
                )
            picked_up = _parse_utc(pickup.picked_up_at)
            if picked_up is not None and parsed < picked_up:
                return self._error(
                    "DELIVERY_BEFORE_PICKUP",
                    f"delivered_at {delivered_at} is before the pickup time {pickup.picked_up_at}.",
                    "delivered_at",
                )
            now = self._now()
            if now is not None and parsed > now:
                return self._error(
                    "FUTURE_TIMESTAMP",
                    f"delivered_at {delivered_at} is after current_time {self.config.current_time}.",
                    "delivered_at",
                )
            next_delivered_at = delivered_at

        next_pounds = current.received_pounds
        if received_pounds is not None:
            if not _is_int(received_pounds) or received_pounds < 0:
                return self._error(
                    "INVALID_POUNDS",
                    "received_pounds must be a whole-pound integer greater than or equal to 0.",
                    "received_pounds",
                )
            next_pounds = received_pounds

        next_temperature = float(current.temperature_f)
        if temperature_f is not None:
            if not _is_one_decimal(temperature_f):
                return self._error(
                    "INVALID_TEMPERATURE",
                    "temperature_f must be a finite temperature in degrees Fahrenheit with at most one decimal place.",
                    "temperature_f",
                )
            next_temperature = float(temperature_f)

        next_condition = current.condition
        if condition is not None:
            if condition not in ("ACCEPTABLE", "ACCEPT_WITH_EXCEPTION", "REJECTED"):
                return self._error(
                    "INVALID_CONDITION",
                    f"condition {condition!r} is not accepted; use ACCEPTABLE, ACCEPT_WITH_EXCEPTION or REJECTED.",
                    "condition",
                )
            next_condition = condition

        next_seal = current.seal_found
        if seal_found is not None:
            if not isinstance(seal_found, str) or seal_found == "":
                return self._error("INVALID_TYPE", "seal_found must be a non-empty seal serial.", "seal_found")
            next_seal = seal_found

        next_intact = current.seal_intact
        if seal_intact is not None:
            if not isinstance(seal_intact, bool):
                return self._error("INVALID_TYPE", "seal_intact must be a boolean.", "seal_intact")
            next_intact = seal_intact

        if (
            next_delivered_at == current.delivered_at
            and next_pounds == current.received_pounds
            and next_temperature == float(current.temperature_f)
            and next_condition == current.condition
            and next_seal == current.seal_found
            and next_intact == current.seal_intact
        ):
            return self._error(
                "NO_CHANGE",
                f"Delivery custody {custody_id} version {current.version} already holds these values; supply at least one corrected field.",
                "custody_id",
            )

        if next_condition == "ACCEPTABLE":
            conflict = self._condition_error(
                row.temperature_zone, next_temperature, next_seal, next_intact, pickup.seal_applied
            )
            if conflict is not None:
                return conflict

        new_version = current.version + 1
        corrected = DeliveryCustody(
            custody_id=current.custody_id,
            version=new_version,
            previous_version=current.version,
            dispatch_id=current.dispatch_id,
            transport_id=current.transport_id,
            transport_version=current.transport_version,
            delivered_at=next_delivered_at,
            received_pounds=next_pounds,
            temperature_f=next_temperature,
            condition=next_condition,
            seal_found=next_seal,
            seal_intact=next_intact,
        )
        key = f"{custody_id}|{new_version}"
        work = self.config.model_copy(deep=True)
        work.delivery_custodies[key] = corrected
        self._install(work)
        return self.config.delivery_custodies[key].model_dump()

    @tool
    def export_delivery_confirmation(
        self,
        confirmation_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        status: Optional[str] = "DELIVERED",
        delivered_at: Optional[str] = None,
        received_pounds: Optional[int] = None,
        temperature_f: Optional[float] = None,
        condition: Optional[str] = None,
        seal_id: Optional[str] = None,
    ) -> dict:
        """Export the delivery_confirmation wire from recorded delivery custody, or emit a correction or void version.

        Args:
            confirmation_id: Omit for the first export; required to correct or void an existing confirmation.
            dispatch_id: Required for the first export and omitted for corrections or voids; the dispatch must have delivery custody.
            status: DELIVERED or VOID; defaults to DELIVERED. A correction (DELIVERED or omitted) needs at least one changed correction field; VOID is terminal and accepts no correction fields.
            delivered_at: Optional corrected ISO 8601 UTC delivery timestamp, at or after the pickup time and at or before current_time.
            received_pounds: Optional corrected whole pounds handed over, integer greater than or equal to 0.
            temperature_f: Optional corrected unloading temperature in degrees Fahrenheit with at most one decimal place.
            condition: Optional corrected ACCEPTABLE, ACCEPT_WITH_EXCEPTION or REJECTED; ACCEPTABLE needs an in-zone reading and an intact seal matching the pickup seal.
            seal_id: Optional corrected delivery seal serial; it must be a non-empty string.

        Returns:
            The exact eleven-key delivery_confirmation wire object (confirmation_id, version, previous_version, status, transport_id, transport_version, delivered_at, received_pounds, temperature_f, condition, seal_id). The local recipient is stored for readback with list_delivery_confirmations and never appears in the payload.
        """
        if confirmation_id is not None and not isinstance(confirmation_id, str):
            return self._error("INVALID_TYPE", "confirmation_id must be a string when provided.", "confirmation_id")
        if dispatch_id is not None and not isinstance(dispatch_id, str):
            return self._error("INVALID_TYPE", "dispatch_id must be a string when provided.", "dispatch_id")
        if status is None:
            status = "DELIVERED"
        if not isinstance(status, str):
            return self._error("INVALID_TYPE", "status must be DELIVERED or VOID.", "status")
        if status not in ("DELIVERED", "VOID"):
            return self._error("INVALID_STATUS", f"status {status!r} is not accepted; use DELIVERED or VOID.", "status")

        corrections_offered = any(
            value is not None for value in (delivered_at, received_pounds, temperature_f, condition, seal_id)
        )

        if confirmation_id is not None and dispatch_id is not None:
            return self._error(
                "INVALID_ARGUMENT",
                "Provide either confirmation_id (correction or void) or dispatch_id (initial export), not both.",
                "confirmation_id",
            )
        if confirmation_id is None and dispatch_id is None:
            return self._error(
                "INVALID_ARGUMENT",
                "dispatch_id is required for an initial export, or confirmation_id for a correction or void.",
                "dispatch_id",
            )

        if confirmation_id is None:
            return self._export_initial(dispatch_id, status, corrections_offered)
        return self._export_revision(
            confirmation_id, status, corrections_offered, delivered_at, received_pounds, temperature_f, condition, seal_id
        )

    def _export_initial(self, dispatch_id: str, status: str, corrections_offered: bool) -> dict:
        if corrections_offered:
            return self._error(
                "CORRECTION_FIELDS_NOT_ALLOWED",
                "An initial export copies every field from delivery custody; omit delivered_at, received_pounds, temperature_f, condition and seal_id.",
                "dispatch_id",
            )
        if status == "VOID":
            return self._error(
                "INVALID_STATUS",
                "A new delivery confirmation cannot be created as VOID; export it as DELIVERED and void a later version if needed.",
                "status",
            )
        dispatch = self.config.dispatches.get(dispatch_id)
        if dispatch is None:
            return self._error(
                "DISPATCH_NOT_FOUND",
                f"Dispatch {dispatch_id!r} does not exist; dispatch identifiers are {sorted(self.config.dispatches)}.",
                "dispatch_id",
            )
        custody = self._delivery_for_dispatch(dispatch_id)
        if custody is None:
            return self._error(
                "DELIVERY_NOT_RECORDED",
                f"Dispatch {dispatch_id} has no delivery custody; record_delivery_custody is required first.",
                "dispatch_id",
            )
        row = self._request_row(dispatch.transport_id, dispatch.transport_version)
        if row is None:
            return self._error(
                "TRANSPORT_NOT_FOUND",
                f"Transport request {dispatch.transport_id} version {dispatch.transport_version} is missing from state.",
                "dispatch_id",
            )
        recipient = self._recipient_for(row)
        if recipient is None:
            return self._error(
                "RECIPIENT_MISMATCH",
                (
                    f"Transport {row.transport_id} version {row.version} has purpose {row.purpose} and delivery site "
                    f"{row.delivery_site_id}; only a DONATION_PICKUP to HB-WAREHOUSE-01 (HarvestBendFoodBank) or an "
                    "AGENCY_DELIVERY to CP-003 (CornerstonePantry) can be confirmed."
                ),
                "dispatch_id",
            )
        for identifier in sorted({row.confirmation_id for row in self.config.confirmations.values()}):
            head = self._current_confirmation(identifier)
            if head is None:
                continue
            if (
                head.transport_id == dispatch.transport_id
                and head.transport_version == dispatch.transport_version
                and head.status != "VOID"
            ):
                return self._error(
                    "CONFIRMATION_EXISTS",
                    f"Transport {dispatch.transport_id} version {dispatch.transport_version} already has current confirmation {head.confirmation_id} version {head.version}; correct or void it instead.",
                    "dispatch_id",
                )

        confirmation_id = self._next_id(
            "DEL", {row.confirmation_id for row in self.config.confirmations.values()}
        )
        created = DeliveryConfirmation(
            confirmation_id=confirmation_id,
            version=1,
            previous_version=None,
            status="DELIVERED",
            transport_id=custody.transport_id,
            transport_version=custody.transport_version,
            delivered_at=custody.delivered_at,
            received_pounds=custody.received_pounds,
            temperature_f=float(custody.temperature_f),
            condition=custody.condition,
            seal_id=custody.seal_found,
            recipient=recipient,
        )
        key = f"{confirmation_id}|1"
        work = self.config.model_copy(deep=True)
        work.confirmations[key] = created
        self._install(work)
        return self._confirmation_wire(self.config.confirmations[key])

    def _current_confirmation(self, confirmation_id: str) -> Optional[DeliveryConfirmation]:
        rows = [row for row in self.config.confirmations.values() if row.confirmation_id == confirmation_id]
        if not rows:
            return None
        rows.sort(key=lambda row: row.version)
        return rows[-1]

    def _export_revision(
        self,
        confirmation_id: str,
        status: str,
        corrections_offered: bool,
        delivered_at: Optional[str],
        received_pounds: Optional[int],
        temperature_f: Optional[float],
        condition: Optional[str],
        seal_id: Optional[str],
    ) -> dict:
        current = self._current_confirmation(confirmation_id)
        if current is None:
            return self._error(
                "CONFIRMATION_NOT_FOUND",
                f"Delivery confirmation {confirmation_id!r} does not exist; identifiers are {sorted(set(c.confirmation_id for c in self.config.confirmations.values()))}.",
                "confirmation_id",
            )
        if current.status == "VOID":
            return self._error(
                "VOID_TERMINAL",
                f"Delivery confirmation {confirmation_id} version {current.version} is VOID and terminal; issue a new confirmation for a fresh export.",
                "confirmation_id",
            )

        if status == "VOID":
            if corrections_offered:
                return self._error(
                    "VOID_WITH_CORRECTIONS",
                    "A void version carries the full current values unchanged; omit delivered_at, received_pounds, temperature_f, condition and seal_id.",
                    "status",
                )
            voided = DeliveryConfirmation(
                confirmation_id=current.confirmation_id,
                version=current.version + 1,
                previous_version=current.version,
                status="VOID",
                transport_id=current.transport_id,
                transport_version=current.transport_version,
                delivered_at=current.delivered_at,
                received_pounds=current.received_pounds,
                temperature_f=float(current.temperature_f),
                condition=current.condition,
                seal_id=current.seal_id,
                recipient=current.recipient,
            )
            key = f"{voided.confirmation_id}|{voided.version}"
            work = self.config.model_copy(deep=True)
            work.confirmations[key] = voided
            self._install(work)
            return self._confirmation_wire(self.config.confirmations[key])

        next_delivered_at = current.delivered_at
        if delivered_at is not None:
            parsed = _parse_utc(delivered_at)
            if parsed is None:
                return self._error(
                    "INVALID_TIMESTAMP",
                    "delivered_at must be an ISO 8601 UTC timestamp with an explicit offset, for example 2026-03-04T16:12:00Z.",
                    "delivered_at",
                )
            now = self._now()
            if now is not None and parsed > now:
                return self._error(
                    "FUTURE_TIMESTAMP",
                    f"delivered_at {delivered_at} is after current_time {self.config.current_time}.",
                    "delivered_at",
                )
            pickup = self._pickup_for_confirmation(current)
            if pickup is not None:
                picked_up = _parse_utc(pickup.picked_up_at)
                if picked_up is not None and parsed < picked_up:
                    return self._error(
                        "DELIVERY_BEFORE_PICKUP",
                        f"delivered_at {delivered_at} is before the pickup time {pickup.picked_up_at}.",
                        "delivered_at",
                    )
            next_delivered_at = delivered_at

        next_pounds = current.received_pounds
        if received_pounds is not None:
            if not _is_int(received_pounds) or received_pounds < 0:
                return self._error(
                    "INVALID_POUNDS",
                    "received_pounds must be a whole-pound integer greater than or equal to 0.",
                    "received_pounds",
                )
            next_pounds = received_pounds

        next_temperature = float(current.temperature_f)
        if temperature_f is not None:
            if not _is_one_decimal(temperature_f):
                return self._error(
                    "INVALID_TEMPERATURE",
                    "temperature_f must be a finite temperature in degrees Fahrenheit with at most one decimal place.",
                    "temperature_f",
                )
            next_temperature = float(temperature_f)

        next_condition = current.condition
        if condition is not None:
            if condition not in ("ACCEPTABLE", "ACCEPT_WITH_EXCEPTION", "REJECTED"):
                return self._error(
                    "INVALID_CONDITION",
                    f"condition {condition!r} is not accepted; use ACCEPTABLE, ACCEPT_WITH_EXCEPTION or REJECTED.",
                    "condition",
                )
            next_condition = condition

        next_seal = current.seal_id
        if seal_id is not None:
            if not isinstance(seal_id, str) or seal_id == "":
                return self._error("INVALID_TYPE", "seal_id must be a non-empty seal serial.", "seal_id")
            next_seal = seal_id

        unchanged = (
            next_delivered_at == current.delivered_at
            and next_pounds == current.received_pounds
            and next_temperature == float(current.temperature_f)
            and next_condition == current.condition
            and next_seal == current.seal_id
        )
        if unchanged:
            return self._error(
                "NO_CHANGE",
                f"Delivery confirmation {confirmation_id} version {current.version} already holds these values; supply at least one corrected field or status VOID.",
                "confirmation_id",
            )

        row = self._request_row(current.transport_id, current.transport_version)
        if row is None:
            return self._error(
                "TRANSPORT_NOT_FOUND",
                f"Transport request {current.transport_id} version {current.transport_version} is missing from state.",
                "confirmation_id",
            )
        pickup = self._pickup_for_confirmation(current)
        delivery = self._delivery_custody_for_confirmation(current)
        if next_condition == "ACCEPTABLE":
            conflict = self._condition_error(
                row.temperature_zone,
                next_temperature,
                next_seal,
                delivery.seal_intact if delivery is not None else True,
                pickup.seal_applied if pickup is not None else None,
            )
            if conflict is not None:
                return conflict

        corrected = DeliveryConfirmation(
            confirmation_id=current.confirmation_id,
            version=current.version + 1,
            previous_version=current.version,
            status="DELIVERED",
            transport_id=current.transport_id,
            transport_version=current.transport_version,
            delivered_at=next_delivered_at,
            received_pounds=next_pounds,
            temperature_f=next_temperature,
            condition=next_condition,
            seal_id=next_seal,
            recipient=current.recipient,
        )
        key = f"{corrected.confirmation_id}|{corrected.version}"
        work = self.config.model_copy(deep=True)
        work.confirmations[key] = corrected
        self._install(work)
        return self._confirmation_wire(self.config.confirmations[key])

    def _pickup_for_confirmation(self, row: DeliveryConfirmation) -> Optional[PickupCustody]:
        dispatch = self._dispatch_for_version(row.transport_id, row.transport_version)
        if dispatch is None:
            return None
        return self._pickup_for_dispatch(dispatch.dispatch_id)

    def _delivery_custody_for_confirmation(self, row: DeliveryConfirmation) -> Optional[DeliveryCustody]:
        dispatch = self._dispatch_for_version(row.transport_id, row.transport_version)
        if dispatch is None:
            return None
        return self._delivery_for_dispatch(dispatch.dispatch_id)

    @tool
    def list_delivery_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        transport_id: Optional[str] = None,
        recipient: Optional[str] = None,
    ) -> dict:
        """Read delivery_confirmation history by confirmation_id, transport_id or recipient.

        Args:
            confirmation_id: Optional DEL-YYYY-NNNN confirmation identifier.
            transport_id: Optional transport request business identifier cited by the confirmation.
            recipient: Optional local routing recipient, HarvestBendFoodBank or CornerstonePantry.

        Returns:
            An object with confirmations, one group per confirmation_id sorted by confirmation_id, each holding confirmation_id, recipient, current_version, current_status and versions, the exact wire objects in descending version order. Filters combine with AND and an unmatched filter yields an empty array.
        """
        for field, value in (
            ("confirmation_id", confirmation_id),
            ("transport_id", transport_id),
            ("recipient", recipient),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("INVALID_TYPE", f"{field} must be a string when provided.", field)

        identifiers = sorted({row.confirmation_id for row in self.config.confirmations.values()})
        groups = []
        for identifier in identifiers:
            rows = [row for row in self.config.confirmations.values() if row.confirmation_id == identifier]
            rows.sort(key=lambda row: row.version, reverse=True)
            top = rows[0]
            if confirmation_id is not None and identifier != confirmation_id:
                continue
            if transport_id is not None and top.transport_id != transport_id:
                continue
            if recipient is not None and top.recipient != recipient:
                continue
            groups.append(
                {
                    "confirmation_id": identifier,
                    "recipient": top.recipient,
                    "current_version": top.version,
                    "current_status": top.status,
                    "versions": [self._confirmation_wire(row) for row in rows],
                }
            )
        return {"confirmations": groups}

    @tool
    def get_transport_status(self, transport_id: str) -> dict:
        """Read the carrier-local execution state for one transport request.

        Args:
            transport_id: Transport request business identifier from list_transport_requests.

        Returns:
            An object with transport_id, current_request_version, current_request_status and dispatches sorted by transport_version then dispatch_id; each dispatch holds dispatch_id, transport_version, vehicle_id, driver_id, planned_precool_f, status, window_exception_reason when set, its pickup_custody and delivery_custody or null, and confirmation summaries with confirmation_id, current_version, current_status and recipient.
        """
        if not isinstance(transport_id, str) or transport_id == "":
            return self._error("INVALID_TYPE", "transport_id must be a non-empty string.", "transport_id")
        versions = self._versions(transport_id)
        if not versions:
            return self._error(
                "NOT_FOUND",
                f"Transport request {transport_id!r} has not been imported; imported identifiers are {sorted({row.transport_id for row in self.config.transport_requests.values()})}.",
                "transport_id",
            )
        current = versions[-1]
        dispatches = [row for row in self.config.dispatches.values() if row.transport_id == transport_id]
        dispatches.sort(key=lambda row: (row.transport_version, row.dispatch_id))

        entries = []
        for dispatch in dispatches:
            pickup_rows = self._pickup_versions(dispatch.dispatch_id)
            delivery_rows = self._delivery_versions(dispatch.dispatch_id)
            pickup = pickup_rows[-1] if pickup_rows else None
            delivery = delivery_rows[-1] if delivery_rows else None
            summaries = []
            for identifier in sorted({row.confirmation_id for row in self.config.confirmations.values()}):
                head = self._current_confirmation(identifier)
                if head is None:
                    continue
                if head.transport_id != dispatch.transport_id or head.transport_version != dispatch.transport_version:
                    continue
                summaries.append(
                    {
                        "confirmation_id": head.confirmation_id,
                        "current_version": head.version,
                        "current_status": head.status,
                        "recipient": head.recipient,
                    }
                )
            entry = {
                "dispatch_id": dispatch.dispatch_id,
                "transport_version": dispatch.transport_version,
                "vehicle_id": dispatch.vehicle_id,
                "driver_id": dispatch.driver_id,
                "planned_precool_f": float(dispatch.planned_precool_f),
                "status": dispatch.status,
                "pickup_custody": self._pickup_view(pickup) if pickup is not None else None,
                "previous_pickup_custody_versions": [
                    self._pickup_view(row) for row in reversed(pickup_rows[:-1])
                ],
                "delivery_custody": self._delivery_view(delivery) if delivery is not None else None,
                "previous_delivery_custody_versions": [
                    self._delivery_view(row) for row in reversed(delivery_rows[:-1])
                ],
                "confirmations": summaries,
            }
            if dispatch.window_exception_reason is not None:
                entry["window_exception_reason"] = dispatch.window_exception_reason
            entries.append(entry)

        return {
            "transport_id": transport_id,
            "current_request_version": current.version,
            "current_request_status": current.status,
            "dispatches": entries,
        }

    @tool
    def list_reference_data(self, resource_type: str) -> dict:
        """List carrier reference rows needed to choose and validate dispatch and custody inputs.

        Args:
            resource_type: sites, vehicles, drivers, seals or temperature_zones.

        Returns:
            An object with resource_type and items, sorted by identifier; vehicles carry supported_temperature_zones, drivers carry cdl_expires_on, seals carry AVAILABLE or APPLIED status and temperature_zones carry min_f and max_f Fahrenheit bounds. An unknown resource_type is refused with no write.
        """
        if not isinstance(resource_type, str):
            return self._error("INVALID_TYPE", "resource_type must be a non-empty string.", "resource_type")
        if resource_type == "sites":
            items = [self.config.sites[key].model_dump() for key in sorted(self.config.sites)]
        elif resource_type == "vehicles":
            items = [self.config.vehicles[key].model_dump() for key in sorted(self.config.vehicles)]
        elif resource_type == "drivers":
            items = [self.config.drivers[key].model_dump() for key in sorted(self.config.drivers)]
        elif resource_type == "seals":
            items = [self.config.seals[key].model_dump() for key in sorted(self.config.seals)]
        elif resource_type == "temperature_zones":
            items = [self.config.temperature_zones[key].model_dump() for key in sorted(self.config.temperature_zones)]
        else:
            return self._error(
                "INVALID_RESOURCE_TYPE",
                f"resource_type {resource_type!r} is not accepted; use sites, vehicles, drivers, seals or temperature_zones.",
                "resource_type",
            )
        return {"resource_type": resource_type, "items": items}

    @tool
    def add_seal_stock(self, seal_ids: List[str]) -> dict:
        """Add new pre-numbered seals to the carrier's available stock; no wire is produced.

        Args:
            seal_ids: Non-empty list of unique seal serial strings; each is added with status AVAILABLE.

        Returns:
            An object with added, the seal rows in the order supplied, each holding seal_id and status AVAILABLE. A duplicate within the request or an existing serial is refused and nothing is written; already APPLIED seals keep their status.
        """
        if not isinstance(seal_ids, list) or not seal_ids:
            return self._error("INVALID_SEAL_IDS", "seal_ids must be a non-empty list of seal serial strings.", "seal_ids")
        seen: List[str] = []
        for index, seal_id in enumerate(seal_ids):
            if not isinstance(seal_id, str) or seal_id == "":
                return self._error(
                    "INVALID_SEAL_IDS",
                    f"seal_ids[{index}] must be a non-empty seal serial string.",
                    "seal_ids",
                )
            if seal_id in seen:
                return self._error(
                    "DUPLICATE_SEAL_ID",
                    f"Seal {seal_id!r} appears more than once in this request; each serial can be added once.",
                    "seal_ids",
                )
            if seal_id in self.config.seals:
                return self._error(
                    "DUPLICATE_SEAL_ID",
                    f"Seal {seal_id!r} already exists in seal stock with status {self.config.seals[seal_id].status}.",
                    "seal_ids",
                )
            seen.append(seal_id)

        work = self.config.model_copy(deep=True)
        for seal_id in seen:
            work.seals[seal_id] = SealStock(seal_id=seal_id, status="AVAILABLE")
        self._install(work)
        return {"added": [self.config.seals[seal_id].model_dump() for seal_id in seen]}


DATABASE_SCHEMA = [
    Site,
    Vehicle,
    Driver,
    SealStock,
    TemperatureZoneStandard,
    TransportRequestVersion,
    CarrierDispatch,
    PickupCustody,
    DeliveryCustody,
    DeliveryConfirmation,
    MainModel,
]

TOOL_CLASS = ColdRouteCarrier
