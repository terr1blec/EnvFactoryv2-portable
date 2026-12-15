"""BenchBook: WorkshopHire's hire-coordinator booking desk.

State module for the WorkshopHire BenchBook environment. It owns clients, sites,
the category rate card, numbered immutable booking versions and the local
receipts of dispatch and deposit standing published by peers.
"""

from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CATEGORY_CODES = ("SCAFF", "POWER", "LIGHT")
DISPATCH_STATES = ("RELEASED", "DELIVERED", "COLLECTED", "BLOCKED")
RETURN_CONDITIONS = ("CLEAN", "WORN", "DAMAGED", "MISSING")
DEPOSIT_STANDINGS = ("HELD", "RELEASED", "DEDUCTED")
CANCELLATION_REASONS = ("CLIENT_REQUEST", "ACCESS_DENIED", "EQUIPMENT_UNAVAILABLE")
REVISION_REASONS = ("SITE_ACCESS_COMPLETED", "WINDOW_AMENDED", "ACCESS_CORRECTED")

DEPOSIT_USD = 500.0
OPENS_AT = dtime(7, 30)
CLOSES_AT = dtime(17, 0)
_LOCAL_TZ = timezone(timedelta(hours=-4))


class _Refusal(Exception):
    """Internal control-flow refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return _err(self.code, self.message, self.field)


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field:
        body["field"] = field
    return {"error": body}


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 timestamp that must carry an offset."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    text = value.strip()
    if not text:
        raise ValueError("timestamp must not be blank")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed


def _localize(value: datetime) -> datetime:
    """Render an instant on the America/New_York (EDT) wall clock."""
    return value.astimezone(_LOCAL_TZ)


def _money_eq(left: Optional[float], right: Optional[float]) -> bool:
    if left is None or right is None:
        return False
    return abs(float(left) - float(right)) < 0.005


class Client(BaseModel):
    """A hiring party in BenchBook's client register."""

    client_id: str = Field(description="Local client identifier such as CL-1001.")
    name: str = Field(description="Legal or trading name, e.g. Riverside Renovations.")
    contact_name: str = Field(description="Named person at the client for hire correspondence.")
    phone: str = Field(description="Client contact telephone.")
    billing_reference: str = Field(description="Billing reference copied into every published version.")


class Site(BaseModel):
    """A registered place of use under a client."""

    site_id: str = Field(description="Local site identifier such as STE-2001.")
    client_id: str = Field(description="Owning client; a booking may only use its own client's site.")
    label: str = Field(description="Short place name such as St. Agnes Lofts.")
    address: str = Field(description="Full postal address preserved exactly.")
    default_contact_name: Optional[str] = Field(default=None, description="Optional default site contact for a new booking draft.")
    default_contact_phone: Optional[str] = Field(default=None, description="Optional default site telephone for a new booking draft.")
    default_gate_code: Optional[str] = Field(default=None, description="Optional default gate or lock code for a new booking draft.")


class EquipmentCategory(BaseModel):
    """Reference rate-card and fleet record for one shared equipment category."""

    category_code: Literal["SCAFF", "POWER", "LIGHT"] = Field(description="Shared category code.")
    name: str = Field(description="Display name of the category.")
    day_rate_usd: float = Field(ge=0, description="USD per unit per billable day.")
    fleet_units: int = Field(ge=0, description="Total owned units available for hire.")


class EquipmentLine(BaseModel):
    """A category line inside a booking draft or published version."""

    category_code: Literal["SCAFF", "POWER", "LIGHT"] = Field(description="Shared category code.")
    description: str = Field(description="Human description carrying the equipment attribute.")
    quantity: int = Field(ge=1, description="Number of units of this category, at least 1.")


class BookingVersion(BaseModel):
    """An immutable published basis that dispatch and accounts key their records to."""

    version_ref: str = Field(description="Stable opaque identity such as WH-2026-0718-V1.")
    booking_ref: str = Field(description="Business booking reference this version belongs to.")
    revision_reason: Literal["SITE_ACCESS_COMPLETED", "WINDOW_AMENDED", "ACCESS_CORRECTED"] = Field(description="Why the version was published.")
    issued_at: str = Field(description="UTC instant of publication.")
    supersedes_version_ref: Optional[str] = Field(default=None, description="The immediately preceding version, or null for the first.")
    superseded_by_version_ref: Optional[str] = Field(default=None, description="The successor version, or null while current.")
    start_local: str = Field(description="Snapshot hire start with the -04:00 offset.")
    end_local: str = Field(description="Snapshot hire end with the -04:00 offset.")
    equipment_lines: List[EquipmentLine] = Field(description="Complete equipment-line snapshots.")
    deposit_amount_usd: float = Field(description="Refundable deposit snapshot in USD, carried unchanged.")
    hire_charge_usd: float = Field(description="The single charge basis for this version.")
    site_contact_name: str = Field(description="Published site access contact.")
    site_contact_phone: str = Field(description="Published site access telephone.")
    gate_code: str = Field(description="Published gate or lock code.")
    client_name: str = Field(description="Client trading-name snapshot.")
    client_billing_reference: str = Field(description="Client billing-reference snapshot.")
    site_label: str = Field(description="Place-name snapshot.")
    site_address: str = Field(description="Full address snapshot.")


class Booking(BaseModel):
    """The hire case identified publicly by booking_ref."""

    booking_ref: str = Field(description="Public business reference in the form WH-YYYY-NNNN.")
    client_id: str = Field(description="Client owning the hire; fixed at creation.")
    site_id: str = Field(description="Place of use; fixed at creation.")
    draft_start_local: str = Field(description="Hire start held in the draft and snapshotted on publication.")
    draft_end_local: str = Field(description="Hire end held in the draft and snapshotted on publication.")
    draft_equipment_lines: List[EquipmentLine] = Field(description="Equipment lines forming the draft basis.")
    deposit_amount_usd: float = Field(description="Refundable security deposit in USD, fixed at 500.00.")
    hire_charge_usd: float = Field(description="Single agreed hire charge in USD for the draft window.")
    draft_site_contact_name: Optional[str] = Field(default=None, description="Site access contact for this hire.")
    draft_site_contact_phone: Optional[str] = Field(default=None, description="Site access telephone for this hire.")
    draft_gate_code: Optional[str] = Field(default=None, description="Site gate or lock code for this hire.")
    current_version_ref: Optional[str] = Field(default=None, description="The one current confirmed version, or null before issue.")
    created_at: str = Field(description="UTC instant the booking was opened.")
    cancelled_at: Optional[str] = Field(default=None, description="UTC instant of cancellation, or null while live.")
    cancellation_reason: Optional[Literal["CLIENT_REQUEST", "ACCESS_DENIED", "EQUIPMENT_UNAVAILABLE"]] = Field(default=None, description="Reason retained with a cancelled booking.")


class StandingObservation(BaseModel):
    """BenchBook's immutable receipt of a peer publication about one booking version."""

    observation_seq: int = Field(ge=0, description="Monotonic local receipt sequence.")
    observation_id: str = Field(description="Local receipt identifier such as OBS-0001.")
    booking_ref: str = Field(description="Booking the observation describes.")
    source_member: Literal["YARDDISPATCH", "DEPOSITLEDGER"] = Field(description="Publishing member.")
    version_ref: str = Field(description="Exact published version the peer observed.")
    dispatch_state: Optional[Literal["RELEASED", "DELIVERED", "COLLECTED", "BLOCKED"]] = Field(default=None, description="Dispatch state for a YardDispatch observation.")
    return_condition: Optional[Literal["CLEAN", "WORN", "DAMAGED", "MISSING"]] = Field(default=None, description="Return condition, present exactly when a dispatch observation is COLLECTED.")
    deposit_standing: Optional[Literal["HELD", "RELEASED", "DEDUCTED"]] = Field(default=None, description="Deposit standing for a DepositLedger observation.")
    settled_charge_usd: Optional[float] = Field(default=None, description="USD amount of the settled hire charge reported by DepositLedger.")
    settled_charge_count: Optional[int] = Field(default=None, ge=0, description="Number of settled hire charges reported by DepositLedger.")
    observed_at: str = Field(description="Peer event instant in UTC.")
    applies_to_current_version: bool = Field(default=False, description="Whether version_ref is the booking's current version.")


def _seed_clients() -> Dict[str, Client]:
    rows = [
        Client(
            client_id="CL-1001",
            name="Riverside Renovations",
            contact_name="Dana Whitfield",
            phone="+1-518-555-0101",
            billing_reference="RR-AGNES-26",
        ),
        Client(
            client_id="CL-1002",
            name="Riverside Restoration LLC",
            contact_name="Ellis Moore",
            phone="+1-518-555-0177",
            billing_reference="RST-2026-04",
        ),
        Client(
            client_id="CL-1003",
            name="Hudson Valley Mechanical",
            contact_name="Priya Raman",
            phone="+1-518-555-0122",
            billing_reference="HVM-4410",
        ),
        Client(
            client_id="CL-1004",
            name="Capital City Electrical",
            contact_name="Tomas Vega",
            phone="+1-518-555-0163",
            billing_reference="CCE-7781",
        ),
    ]
    return {row.client_id: row for row in rows}


def _seed_sites() -> Dict[str, Site]:
    rows = [
        Site(
            site_id="STE-2001",
            client_id="CL-1001",
            label="St. Agnes Lofts",
            address="8 State Street, Troy, New York, USA",
        ),
        Site(
            site_id="STE-2002",
            client_id="CL-1002",
            label="Riverside Restoration Depot",
            address="61 River Street, Troy, New York, USA",
            default_contact_name="Ellis Moore",
            default_contact_phone="+1-518-555-0177",
            default_gate_code="2210",
        ),
        Site(
            site_id="STE-2003",
            client_id="CL-1003",
            label="Riverfront Warehouse",
            address="22 Front Street, Troy, New York, USA",
            default_contact_name="Priya Raman",
            default_contact_phone="+1-518-555-0122",
            default_gate_code="3140",
        ),
        Site(
            site_id="STE-2004",
            client_id="CL-1004",
            label="Rensselaer Rail Yard",
            address="5 Partition Street, Rensselaer, New York, USA",
            default_contact_name="Tomas Vega",
            default_contact_phone="+1-518-555-0163",
            default_gate_code="9082",
        ),
    ]
    return {row.site_id: row for row in rows}


def _seed_categories() -> Dict[str, EquipmentCategory]:
    rows = [
        EquipmentCategory(category_code="SCAFF", name="Scaffold towers and access", day_rate_usd=65.0, fleet_units=4),
        EquipmentCategory(category_code="POWER", name="Generators and distribution", day_rate_usd=20.0, fleet_units=6),
        EquipmentCategory(category_code="LIGHT", name="Lighting towers", day_rate_usd=15.0, fleet_units=8),
    ]
    return {row.category_code: row for row in rows}


def _seed_bookings() -> Dict[str, Booking]:
    rows = [
        Booking(
            booking_ref="WH-2026-0718",
            client_id="CL-1001",
            site_id="STE-2001",
            draft_start_local="2026-07-21T08:00:00-04:00",
            draft_end_local="2026-07-24T16:00:00-04:00",
            draft_equipment_lines=[
                EquipmentLine(category_code="SCAFF", description="6.0 m alloy scaffold tower", quantity=1),
                EquipmentLine(category_code="POWER", description="3.5 kVA generator", quantity=1),
            ],
            deposit_amount_usd=500.0,
            hire_charge_usd=340.0,
            current_version_ref=None,
            created_at="2026-07-18T16:05:00+00:00",
        ),
        Booking(
            booking_ref="WH-2026-0712",
            client_id="CL-1003",
            site_id="STE-2003",
            draft_start_local="2026-07-20T09:00:00-04:00",
            draft_end_local="2026-07-23T16:00:00-04:00",
            draft_equipment_lines=[
                EquipmentLine(category_code="SCAFF", description="6.0 m alloy scaffold tower", quantity=2),
            ],
            deposit_amount_usd=500.0,
            hire_charge_usd=520.0,
            draft_site_contact_name="Priya Raman",
            draft_site_contact_phone="+1-518-555-0122",
            draft_gate_code="3140",
            current_version_ref="WH-2026-0712-V1",
            created_at="2026-07-15T13:30:00+00:00",
        ),
        Booking(
            booking_ref="WH-2026-0715",
            client_id="CL-1004",
            site_id="STE-2004",
            draft_start_local="2026-07-21T07:30:00-04:00",
            draft_end_local="2026-07-24T12:00:00-04:00",
            draft_equipment_lines=[
                EquipmentLine(category_code="SCAFF", description="4.0 m alloy scaffold tower", quantity=1),
                EquipmentLine(category_code="POWER", description="3.5 kVA generator", quantity=2),
            ],
            deposit_amount_usd=500.0,
            hire_charge_usd=420.0,
            draft_site_contact_name="Tomas Vega",
            draft_site_contact_phone="+1-518-555-0163",
            draft_gate_code="9082",
            current_version_ref="WH-2026-0715-V1",
            created_at="2026-07-17T14:00:00+00:00",
        ),
    ]
    return {row.booking_ref: row for row in rows}


def _seed_versions() -> Dict[str, BookingVersion]:
    rows = [
        BookingVersion(
            version_ref="WH-2026-0712-V1",
            booking_ref="WH-2026-0712",
            revision_reason="SITE_ACCESS_COMPLETED",
            issued_at="2026-07-16T14:00:00+00:00",
            start_local="2026-07-20T09:00:00-04:00",
            end_local="2026-07-23T16:00:00-04:00",
            equipment_lines=[
                EquipmentLine(category_code="SCAFF", description="6.0 m alloy scaffold tower", quantity=2),
            ],
            deposit_amount_usd=500.0,
            hire_charge_usd=520.0,
            site_contact_name="Priya Raman",
            site_contact_phone="+1-518-555-0122",
            gate_code="3140",
            client_name="Hudson Valley Mechanical",
            client_billing_reference="HVM-4410",
            site_label="Riverfront Warehouse",
            site_address="22 Front Street, Troy, New York, USA",
        ),
        BookingVersion(
            version_ref="WH-2026-0715-V1",
            booking_ref="WH-2026-0715",
            revision_reason="SITE_ACCESS_COMPLETED",
            issued_at="2026-07-17T15:30:00+00:00",
            start_local="2026-07-21T07:30:00-04:00",
            end_local="2026-07-24T12:00:00-04:00",
            equipment_lines=[
                EquipmentLine(category_code="SCAFF", description="4.0 m alloy scaffold tower", quantity=1),
                EquipmentLine(category_code="POWER", description="3.5 kVA generator", quantity=2),
            ],
            deposit_amount_usd=500.0,
            hire_charge_usd=420.0,
            site_contact_name="Tomas Vega",
            site_contact_phone="+1-518-555-0163",
            gate_code="9082",
            client_name="Capital City Electrical",
            client_billing_reference="CCE-7781",
            site_label="Rensselaer Rail Yard",
            site_address="5 Partition Street, Rensselaer, New York, USA",
        ),
    ]
    return {row.version_ref: row for row in rows}


class MainModel(BaseModel):
    """Complete BenchBook state; an empty dict yields the opening world."""

    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Runtime-owned UTC clock; tools stamp writes with it.")
    clients: Dict[str, Client] = Field(default_factory=_seed_clients, description="Client register keyed by client_id.")
    sites: Dict[str, Site] = Field(default_factory=_seed_sites, description="Site register keyed by site_id.")
    categories: Dict[str, EquipmentCategory] = Field(default_factory=_seed_categories, description="Category rate card keyed by category_code.")
    bookings: Dict[str, Booking] = Field(default_factory=_seed_bookings, description="Hire cases keyed by booking_ref.")
    versions: Dict[str, BookingVersion] = Field(default_factory=_seed_versions, description="Published booking versions keyed by version_ref.")
    observations: Dict[str, StandingObservation] = Field(default_factory=dict, description="Peer standing receipts keyed by observation_id.")
    booking_seq: int = Field(default=718, ge=0, description="Last issued booking reference number.")
    observation_seq: int = Field(default=0, ge=0, description="Last issued standing observation sequence.")


DATABASE_SCHEMA = [Client, Site, EquipmentCategory, EquipmentLine, BookingVersion, Booking, StandingObservation, MainModel]

AUTHORING_POLICY = {
    "seed": ["/clients", "/sites", "/categories", "/bookings", "/versions"],
    "advance": [],
    "protected": ["/current_time", "/observations", "/booking_seq", "/observation_seq"],
    "collections": {
        "/clients": {"key": "client_id"},
        "/sites": {"key": "site_id"},
        "/categories": {"key": "category_code"},
        "/bookings": {"key": "booking_ref", "counter": "/booking_seq", "counter_prefix": "WH-2026-", "counter_offset": 0},
        "/versions": {"key": "version_ref"},
        "/observations": {"key": "observation_id", "counter": "/observation_seq", "counter_prefix": "OBS-", "counter_offset": 0},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits that the host cannot see."""
    clients = after.get("clients", {})
    sites = after.get("sites", {})
    bookings = after.get("bookings", {})
    versions = after.get("versions", {})
    observations = after.get("observations", {})

    for booking_ref, booking in bookings.items():
        client_id = booking.get("client_id")
        if client_id not in clients:
            raise ValueError(
                f"booking {booking_ref}: client_id {client_id!r} is not a registered client; add that client row or use one of {sorted(clients)}"
            )
        site = sites.get(booking.get("site_id"))
        if site is None:
            raise ValueError(
                f"booking {booking_ref}: site_id {booking.get('site_id')!r} is not a registered site; add that site row or use one of {sorted(sites)}"
            )
        if site.get("client_id") != client_id:
            raise ValueError(
                f"booking {booking_ref}: site_id {site.get('site_id')} belongs to client {site.get('client_id')!r}, not {client_id!r}"
            )
        current = booking.get("current_version_ref")
        if current is not None:
            version = versions.get(current)
            if version is None:
                raise ValueError(f"booking {booking_ref}: current_version_ref {current!r} is not a published version")
            if version.get("booking_ref") != booking_ref:
                raise ValueError(
                    f"booking {booking_ref}: current_version_ref {current!r} belongs to booking {version.get('booking_ref')!r}"
                )
        if (booking.get("cancelled_at") is None) != (booking.get("cancellation_reason") is None):
            raise ValueError(
                f"booking {booking_ref}: cancellation_reason and cancelled_at must be set together, or both be null"
            )
        reason = booking.get("cancellation_reason")
        if reason is not None and reason not in CANCELLATION_REASONS:
            raise ValueError(f"booking {booking_ref}: cancellation_reason {reason!r} is not one of {list(CANCELLATION_REASONS)}")
        if round(float(booking.get("deposit_amount_usd", 0.0)) * 100) != 50000:
            raise ValueError(f"booking {booking_ref}: deposit_amount_usd must stay 500.0")
        for line in booking.get("draft_equipment_lines", []):
            if line.get("category_code") not in CATEGORY_CODES:
                raise ValueError(
                    f"booking {booking_ref}: draft line category_code {line.get('category_code')!r} is not one of {list(CATEGORY_CODES)}"
                )

    for version_ref, version in versions.items():
        booking_ref = version.get("booking_ref")
        if booking_ref not in bookings:
            raise ValueError(f"version {version_ref}: booking_ref {booking_ref!r} is not a registered booking")
        previous = version.get("supersedes_version_ref")
        if previous is not None and versions.get(previous, {}).get("booking_ref") != booking_ref:
            raise ValueError(
                f"version {version_ref}: supersedes_version_ref {previous!r} must be a retained version of booking {booking_ref}"
            )
        successor = version.get("superseded_by_version_ref")
        if successor is not None and versions.get(successor, {}).get("booking_ref") != booking_ref:
            raise ValueError(
                f"version {version_ref}: superseded_by_version_ref {successor!r} must be a version of booking {booking_ref}"
            )
        if round(float(version.get("deposit_amount_usd", 0.0)) * 100) != 50000:
            raise ValueError(f"version {version_ref}: deposit_amount_usd must stay 500.0 across successors")
        for field in ("site_contact_name", "site_contact_phone", "gate_code"):
            if not str(version.get(field) or "").strip():
                raise ValueError(
                    f"version {version_ref}: {field} must be non-blank on a published version"
                )
        for line in version.get("equipment_lines", []):
            if line.get("category_code") not in CATEGORY_CODES:
                raise ValueError(
                    f"version {version_ref}: line category_code {line.get('category_code')!r} is not one of {list(CATEGORY_CODES)}"
                )

    for observation_id, observation in observations.items():
        booking_ref = observation.get("booking_ref")
        if booking_ref not in bookings:
            raise ValueError(f"observation {observation_id}: booking_ref {booking_ref!r} is not a registered booking")
        if versions.get(observation.get("version_ref"), {}).get("booking_ref") != booking_ref:
            raise ValueError(
                f"observation {observation_id}: version_ref {observation.get('version_ref')!r} must be a version of booking {booking_ref}"
            )


class BenchBook:
    """WorkshopHire hire-coordinator booking desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ clock
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time)
        except (ValueError, TypeError):
            return _parse_instant("2026-07-20T13:00:00+00:00")

    def _commit(self, candidate: MainModel) -> None:
        self.config = MainModel.model_validate(candidate.model_dump())

    # ------------------------------------------------------------- lookups
    def _booking(self, state: MainModel, booking_ref: str) -> Booking:
        if not isinstance(booking_ref, str) or not booking_ref.strip():
            raise _Refusal("BOOKING_NOT_FOUND", "A booking_ref such as WH-2026-0718 is required.", "booking_ref")
        booking = state.bookings.get(booking_ref.strip())
        if booking is None:
            raise _Refusal(
                "BOOKING_NOT_FOUND",
                f"No booking matches the reference {booking_ref!r}; search_bookings lists a client's references.",
                "booking_ref",
            )
        return booking

    def _access_complete(self, booking: Booking) -> bool:
        return all(
            isinstance(value, str) and value.strip()
            for value in (booking.draft_site_contact_name, booking.draft_site_contact_phone, booking.draft_gate_code)
        )

    def _pending_basis(self, booking: Booking) -> dict:
        return {
            "start_local": booking.draft_start_local,
            "end_local": booking.draft_end_local,
            "equipment_lines": [line.model_dump() for line in booking.draft_equipment_lines],
            "deposit_amount_usd": booking.deposit_amount_usd,
            "hire_charge_usd": booking.hire_charge_usd,
            "site_contact_name": booking.draft_site_contact_name,
            "site_contact_phone": booking.draft_site_contact_phone,
            "gate_code": booking.draft_gate_code,
        }

    def _version_view(self, version: BookingVersion, current_ref: Optional[str]) -> dict:
        return {
            "version_ref": version.version_ref,
            "revision_reason": version.revision_reason,
            "issued_at": version.issued_at,
            "supersedes_version_ref": version.supersedes_version_ref,
            "superseded_by_version_ref": version.superseded_by_version_ref,
            "current": version.version_ref == current_ref,
            "hire_window": {"start_local": version.start_local, "end_local": version.end_local},
            "equipment_lines": [line.model_dump() for line in version.equipment_lines],
            "deposit_amount_usd": version.deposit_amount_usd,
            "hire_charge_usd": version.hire_charge_usd,
            "client": {"name": version.client_name, "billing_reference": version.client_billing_reference},
            "site": {
                "label": version.site_label,
                "address": version.site_address,
                "contact_name": version.site_contact_name,
                "contact_phone": version.site_contact_phone,
                "gate_code": version.gate_code,
            },
        }

    def _basis_payload(self, version: BookingVersion) -> dict:
        return {
            "booking_ref": version.booking_ref,
            "version_ref": version.version_ref,
            "revision_reason": version.revision_reason,
            "supersedes_version_ref": version.supersedes_version_ref,
            "issued_at": version.issued_at,
            "hire_window": {"start_local": version.start_local, "end_local": version.end_local},
            "equipment_lines": [line.model_dump() for line in version.equipment_lines],
            "deposit_amount_usd": version.deposit_amount_usd,
            "hire_charge_usd": version.hire_charge_usd,
            "client": {"name": version.client_name, "billing_reference": version.client_billing_reference},
            "site": {
                "label": version.site_label,
                "address": version.site_address,
                "contact_name": version.site_contact_name,
                "contact_phone": version.site_contact_phone,
                "gate_code": version.gate_code,
            },
        }

    def _obs_view(self, observation: StandingObservation, current_ref: Optional[str]) -> dict:
        return {
            "source_member": observation.source_member,
            "version_ref": observation.version_ref,
            "dispatch_state": observation.dispatch_state,
            "return_condition": observation.return_condition,
            "deposit_standing": observation.deposit_standing,
            "settled_charge_usd": observation.settled_charge_usd,
            "settled_charge_count": observation.settled_charge_count,
            "observed_at": observation.observed_at,
            "applies_to_current_version": observation.version_ref == current_ref,
        }

    def _observations_for(
        self,
        state: MainModel,
        booking_ref: str,
        source: Optional[str] = None,
        version_ref: Optional[str] = None,
    ) -> List[StandingObservation]:
        rows = [
            observation
            for observation in state.observations.values()
            if observation.booking_ref == booking_ref
            and (source is None or observation.source_member == source)
            and (version_ref is None or observation.version_ref == version_ref)
        ]
        rows.sort(key=lambda observation: observation.observation_seq)
        return rows

    def _latest_obs(
        self,
        state: MainModel,
        booking_ref: str,
        source: str,
        version_ref: Optional[str],
    ) -> Optional[StandingObservation]:
        if version_ref is None:
            return None
        rows = self._observations_for(state, booking_ref, source, version_ref)
        return rows[-1] if rows else None

    def _dispatch_state(self, state: MainModel, booking: Booking) -> Optional[str]:
        observation = self._latest_obs(state, booking.booking_ref, "YARDDISPATCH", booking.current_version_ref)
        return observation.dispatch_state if observation is not None else None

    def _deposit_standing(self, state: MainModel, booking: Booking) -> Optional[str]:
        observation = self._latest_obs(state, booking.booking_ref, "DEPOSITLEDGER", booking.current_version_ref)
        return observation.deposit_standing if observation is not None else None

    def _derive_standing(self, state: MainModel, booking: Booking) -> dict:
        current_ref = booking.current_version_ref
        version = state.versions.get(current_ref) if current_ref else None
        dispatch_obs = self._latest_obs(state, booking.booking_ref, "YARDDISPATCH", current_ref)
        deposit_obs = self._latest_obs(state, booking.booking_ref, "DEPOSITLEDGER", current_ref)
        dispatch_view = self._obs_view(dispatch_obs, current_ref) if dispatch_obs is not None else None
        deposit_view = self._obs_view(deposit_obs, current_ref) if deposit_obs is not None else None

        if booking.cancelled_at is not None:
            return {
                "standing": "CANCELLED",
                "dispatch": dispatch_view,
                "deposit": deposit_view,
                "closure_blocker": "BOOKING_CANCELLED",
            }
        if version is None:
            return {
                "standing": "AWAITING_ACCESS",
                "dispatch": None,
                "deposit": None,
                "closure_blocker": "NO_CONFIRMED_VERSION",
            }

        collected = (
            dispatch_obs is not None
            and dispatch_obs.dispatch_state == "COLLECTED"
            and bool(dispatch_obs.return_condition)
        )
        settled = deposit_obs is not None and deposit_obs.deposit_standing in ("RELEASED", "DEDUCTED")
        blocker: Optional[str]
        if collected and settled:
            count = deposit_obs.settled_charge_count or 0
            if count < 1:
                blocker = "CHARGE_NOT_SETTLED"
            elif count > 1:
                blocker = "MULTIPLE_SETTLED_CHARGES"
            elif not _money_eq(deposit_obs.settled_charge_usd, version.hire_charge_usd):
                blocker = "SETTLED_CHARGE_MISMATCH"
            else:
                return {"standing": "CLOSED", "dispatch": dispatch_view, "deposit": deposit_view, "closure_blocker": None}
        elif not collected:
            blocker = "MISSING_COLLECTION"
        else:
            blocker = "DEPOSIT_NOT_SETTLED"

        if dispatch_obs is not None:
            standing = "DISPATCHED"
        elif version.revision_reason != "SITE_ACCESS_COMPLETED":
            standing = "AMENDED"
        else:
            standing = "CONFIRMED"
        return {"standing": standing, "dispatch": dispatch_view, "deposit": deposit_view, "closure_blocker": blocker}

    # ------------------------------------------------------------- windows
    def _window(
        self,
        start_value: str,
        end_value: str,
        *,
        check_hours: bool = True,
        require_start_future: bool = False,
        require_end_future: bool = False,
        field: str = "window",
    ) -> tuple:
        try:
            start = _parse_instant(start_value)
            end = _parse_instant(end_value)
        except (ValueError, TypeError):
            raise _Refusal(
                "WINDOW_INVALID",
                "start_local and end_local must be ISO wall-clock timestamps carrying the -04:00 offset.",
                field,
            )
        if not start < end:
            raise _Refusal("WINDOW_INVALID", "The hire window must start strictly before it ends.", field)
        start_local = _localize(start)
        end_local = _localize(end)
        if check_hours:
            for label, moment in (("start_local", start_local), ("end_local", end_local)):
                if moment.weekday() == 6:
                    raise _Refusal(
                        "WINDOW_OUTSIDE_HOURS",
                        f"The {label} falls on a Sunday; the counter and yard are closed on Sundays.",
                        field,
                    )
                if moment.time() < OPENS_AT or moment.time() > CLOSES_AT:
                    raise _Refusal(
                        "WINDOW_OUTSIDE_HOURS",
                        f"The {label} must fall within 07:30-17:00 local America/New_York on a Monday to Saturday.",
                        field,
                    )
        now = self._now_dt()
        if require_start_future and start < now:
            raise _Refusal(
                "WINDOW_INVALID",
                "The hire start must not be earlier than the current local time.",
                "start_local",
            )
        if require_end_future and end < now:
            raise _Refusal(
                "WINDOW_INVALID",
                "The hire end must not be earlier than the current local time.",
                "end_local",
            )
        return start, end

    def _billable_days(self, start_local: str, end_local: str) -> int:
        start = _localize(_parse_instant(start_local)).date()
        end = _localize(_parse_instant(end_local)).date()
        return (end - start).days + 1

    def _charge_for(self, state: MainModel, lines: List[EquipmentLine], start_local: str, end_local: str) -> tuple:
        days = self._billable_days(start_local, end_local)
        total = Decimal("0")
        for line in lines:
            category = state.categories[line.category_code]
            total += Decimal(str(category.day_rate_usd)) * Decimal(line.quantity)
        total = (total * days).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return float(total), days

    # ------------------------------------------------------------ capacity
    def _overlaps(self, start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
        try:
            a_start, a_end = _parse_instant(start_a), _parse_instant(end_a)
            b_start, b_end = _parse_instant(start_b), _parse_instant(end_b)
        except (ValueError, TypeError):
            return False
        return a_start < b_end and b_start < a_end

    def _committed_units(
        self,
        state: MainModel,
        category_code: str,
        start_local: str,
        end_local: str,
        exclude_booking_ref: Optional[str] = None,
    ) -> int:
        total = 0
        for booking in state.bookings.values():
            if exclude_booking_ref is not None and booking.booking_ref == exclude_booking_ref:
                continue
            if booking.cancelled_at is not None or not booking.current_version_ref:
                continue
            version = state.versions.get(booking.current_version_ref)
            if version is None:
                continue
            if not self._overlaps(version.start_local, version.end_local, start_local, end_local):
                continue
            for line in version.equipment_lines:
                if line.category_code == category_code:
                    total += line.quantity
        return total

    def _check_capacity(
        self,
        state: MainModel,
        lines: List[EquipmentLine],
        start_local: str,
        end_local: str,
        exclude_booking_ref: Optional[str] = None,
    ) -> None:
        for line in lines:
            category = state.categories[line.category_code]
            committed = self._committed_units(state, line.category_code, start_local, end_local, exclude_booking_ref)
            if committed + line.quantity > category.fleet_units:
                raise _Refusal(
                    "CAPACITY_UNAVAILABLE",
                    f"{line.category_code} has {category.fleet_units} fleet units and {committed} are already committed over the proposed window; the requested {line.quantity} cannot be met.",
                    "lines",
                )

    def _validate_lines(self, lines) -> List[EquipmentLine]:
        if not isinstance(lines, list) or not lines:
            raise _Refusal(
                "LINES_INVALID",
                "lines must be a non-empty array of {category_code, description, quantity} objects.",
                "lines",
            )
        parsed: List[EquipmentLine] = []
        for raw in lines:
            if not isinstance(raw, dict):
                raise _Refusal(
                    "LINES_INVALID",
                    "Each line must be an object with category_code, description and quantity.",
                    "lines",
                )
            code = raw.get("category_code")
            description = raw.get("description")
            quantity = raw.get("quantity")
            if not isinstance(code, str) or code not in CATEGORY_CODES:
                raise _Refusal(
                    "CATEGORY_INVALID",
                    f"category_code {code!r} must be one of SCAFF, POWER, LIGHT.",
                    "lines",
                )
            if not isinstance(description, str) or not description.strip():
                raise _Refusal(
                    "LINES_INVALID",
                    "Each line needs a non-blank description carrying the equipment attribute.",
                    "lines",
                )
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
                raise _Refusal("LINES_INVALID", "quantity must be an integer of at least 1.", "lines")
            parsed.append(EquipmentLine(category_code=code, description=description.strip(), quantity=quantity))
        return parsed

    # ------------------------------------------------------------- versions
    def _basis_key(self, booking: Booking) -> tuple:
        return (
            booking.draft_start_local,
            booking.draft_end_local,
            tuple((line.category_code, line.description, line.quantity) for line in booking.draft_equipment_lines),
            round(float(booking.deposit_amount_usd) * 100),
            round(float(booking.hire_charge_usd) * 100),
            (booking.draft_site_contact_name or "").strip(),
            (booking.draft_site_contact_phone or "").strip(),
            (booking.draft_gate_code or "").strip(),
        )

    def _version_key(self, version: BookingVersion) -> tuple:
        return (
            version.start_local,
            version.end_local,
            tuple((line.category_code, line.description, line.quantity) for line in version.equipment_lines),
            round(float(version.deposit_amount_usd) * 100),
            round(float(version.hire_charge_usd) * 100),
            version.site_contact_name.strip(),
            version.site_contact_phone.strip(),
            version.gate_code.strip(),
        )

    def _next_version_ref(self, state: MainModel, booking_ref: str) -> str:
        number = 0
        for version in state.versions.values():
            if version.booking_ref != booking_ref:
                continue
            try:
                number = max(number, int(version.version_ref.rsplit("-V", 1)[1]))
            except (IndexError, ValueError):
                continue
        while True:
            number += 1
            candidate = f"{booking_ref}-V{number}"
            if candidate not in state.versions:
                return candidate

    def _publish_version(
        self,
        state: MainModel,
        booking: Booking,
        reason: str,
        start_local: str,
        end_local: str,
        lines: List[EquipmentLine],
        charge: float,
        contact_name: str,
        contact_phone: str,
        gate_code: str,
    ) -> BookingVersion:
        previous_ref = booking.current_version_ref
        version_ref = self._next_version_ref(state, booking.booking_ref)
        client = state.clients[booking.client_id]
        site = state.sites[booking.site_id]
        version = BookingVersion(
            version_ref=version_ref,
            booking_ref=booking.booking_ref,
            revision_reason=reason,
            issued_at=state.current_time,
            supersedes_version_ref=previous_ref,
            superseded_by_version_ref=None,
            start_local=start_local,
            end_local=end_local,
            equipment_lines=[EquipmentLine(**line.model_dump()) for line in lines],
            deposit_amount_usd=booking.deposit_amount_usd,
            hire_charge_usd=charge,
            site_contact_name=contact_name,
            site_contact_phone=contact_phone,
            gate_code=gate_code,
            client_name=client.name,
            client_billing_reference=client.billing_reference,
            site_label=site.label,
            site_address=site.address,
        )
        state.versions[version_ref] = version
        if previous_ref and previous_ref in state.versions:
            state.versions[previous_ref].superseded_by_version_ref = version_ref
        booking.current_version_ref = version_ref
        for observation in state.observations.values():
            if observation.booking_ref == booking.booking_ref:
                observation.applies_to_current_version = observation.version_ref == version_ref
        return version

    # ---------------------------------------------------------------- reads
    @tool
    def search_clients(self, query: str) -> dict:
        """Find hiring parties by trading-name fragment before booking.

        Args:
            query: Case-insensitive name fragment such as Riverside; a blank query is refused because an unscoped client dump is not offered.

        Returns:
            A dict with a clients array (at most 20 rows ordered by name) of client_id, name, contact_name, phone and billing_reference; an unmatched query returns an empty array.
        """
        if not isinstance(query, str) or not query.strip():
            return _err("EMPTY_QUERY", "A non-blank client name fragment is required.", "query")
        needle = query.strip().lower()
        rows = [
            {
                "client_id": client.client_id,
                "name": client.name,
                "contact_name": client.contact_name,
                "phone": client.phone,
                "billing_reference": client.billing_reference,
            }
            for client in self.config.clients.values()
            if needle in client.name.lower()
        ]
        rows.sort(key=lambda row: (row["name"].lower(), row["client_id"]))
        return {"clients": rows[:20]}

    @tool
    def list_client_sites(self, client_id: str) -> dict:
        """List one client's registered places of use for opening a booking.

        Args:
            client_id: Client identifier returned by search_clients, e.g. CL-1001.

        Returns:
            A dict with client_id and a sites array ordered by label, each row carrying site_id, label, address and the optional default access values that seed a new booking draft.
        """
        if not isinstance(client_id, str) or client_id.strip() not in self.config.clients:
            raise_refusal = _err(
                "CLIENT_NOT_FOUND",
                "No client matches the supplied client_id; search_clients returns valid identifiers.",
                "client_id",
            )
            return raise_refusal
        key = client_id.strip()
        rows = [
            {
                "site_id": site.site_id,
                "label": site.label,
                "address": site.address,
                "default_contact_name": site.default_contact_name,
                "default_contact_phone": site.default_contact_phone,
                "default_gate_code": site.default_gate_code,
            }
            for site in self.config.sites.values()
            if site.client_id == key
        ]
        rows.sort(key=lambda row: (row["label"].lower(), row["site_id"]))
        return {"client_id": key, "sites": rows}

    @tool
    def search_bookings(self, client_id: str, booking_ref_prefix: Optional[str] = None) -> dict:
        """Find one client's booking references and derived standing.

        Args:
            client_id: Client identifier returned by search_clients; the search is scoped to that client.
            booking_ref_prefix: Optional case-insensitive booking_ref prefix such as WH-2026-07; omit to list every booking of that client.

        Returns:
            A dict with a bookings array newest first and capped at 50, each row giving booking_ref, standing, current_version_ref, start_local, end_local and cancelled; no peer records are included.
        """
        if not isinstance(client_id, str) or client_id.strip() not in self.config.clients:
            return _err(
                "CLIENT_NOT_FOUND",
                "No client matches the supplied client_id; search_clients returns valid identifiers.",
                "client_id",
            )
        key = client_id.strip()
        prefix = booking_ref_prefix.strip().lower() if isinstance(booking_ref_prefix, str) else ""
        rows = []
        for booking in self.config.bookings.values():
            if booking.client_id != key:
                continue
            if prefix and not booking.booking_ref.lower().startswith(prefix):
                continue
            rows.append(
                {
                    "booking_ref": booking.booking_ref,
                    "standing": self._derive_standing(self.config, booking)["standing"],
                    "current_version_ref": booking.current_version_ref,
                    "start_local": booking.draft_start_local,
                    "end_local": booking.draft_end_local,
                    "cancelled": booking.cancelled_at is not None,
                    "created_at": booking.created_at,
                }
            )
        rows.sort(key=lambda row: (row["created_at"], row["booking_ref"]), reverse=True)
        for row in rows:
            row.pop("created_at")
        return {"bookings": rows[:50]}

    @tool
    def read_booking(self, booking_ref: str) -> dict:
        """Read one hire case: draft/current basis, access completeness, peer standing and closure.

        Args:
            booking_ref: Public booking reference such as WH-2026-0718, normally obtained from search_bookings; unknown references are refused rather than fuzzy-matched by client name.

        Returns:
            A dict with booking_ref, derived standing, access_complete, current_version_ref, client and site identity, pending_basis, the latest dispatch and deposit standing for the current version (null before any peer records), closure_blocker, standing_history newest first and any cancellation fields.
        """
        try:
            booking = self._booking(self.config, booking_ref)
        except _Refusal as refusal:
            return refusal.envelope()
        state = self.config
        standing = self._derive_standing(state, booking)
        client = state.clients.get(booking.client_id)
        site = state.sites.get(booking.site_id)
        history = []
        for observation in reversed(self._observations_for(state, booking.booking_ref)):
            row = self._obs_view(observation, booking.current_version_ref)
            row["observation_id"] = observation.observation_id
            row["observation_seq"] = observation.observation_seq
            row["booking_ref"] = observation.booking_ref
            history.append(row)
        return {
            "booking_ref": booking.booking_ref,
            "standing": standing["standing"],
            "access_complete": self._access_complete(booking),
            "current_version_ref": booking.current_version_ref,
            "client": {"client_id": booking.client_id, "name": client.name if client else None},
            "site": {
                "site_id": booking.site_id,
                "label": site.label if site else None,
                "address": site.address if site else None,
            },
            "pending_basis": self._pending_basis(booking),
            "dispatch": standing["dispatch"],
            "deposit": standing["deposit"],
            "closure_blocker": standing["closure_blocker"],
            "standing_history": history,
            "cancelled_at": booking.cancelled_at,
            "cancellation_reason": booking.cancellation_reason,
        }

    @tool
    def read_booking_basis(self, booking_ref: str) -> dict:
        """Return the exact current published basis that dispatch and accounts key their records to.

        Args:
            booking_ref: Public booking reference such as WH-2026-0718; a booking still awaiting site access is refused with NO_CONFIRMED_VERSION.

        Returns:
            A dict with booking_ref, version_ref, revision_reason, supersedes_version_ref, issued_at, hire_window, complete equipment_lines, deposit_amount_usd, hire_charge_usd and the client and site-access snapshots including gate_code.
        """
        try:
            booking = self._booking(self.config, booking_ref)
        except _Refusal as refusal:
            return refusal.envelope()
        if not booking.current_version_ref:
            return _err(
                "NO_CONFIRMED_VERSION",
                "This booking has no confirmed version yet; complete site access and issue a version first.",
                "booking_ref",
            )
        version = self.config.versions.get(booking.current_version_ref)
        if version is None:
            return _err(
                "NO_CONFIRMED_VERSION",
                "This booking has no confirmed version yet; complete site access and issue a version first.",
                "booking_ref",
            )
        return self._basis_payload(version)

    @tool
    def list_booking_versions(self, booking_ref: str) -> dict:
        """Read the retained version history of one booking, newest first.

        Args:
            booking_ref: Public booking reference such as WH-2026-0718; unknown references are refused.

        Returns:
            A dict with a versions array newest first, each entry giving version_ref, revision_reason, issued_at, supersedes and superseded_by pointers, current flag, hire_window, equipment_lines, deposit, charge and client and site-access snapshots.
        """
        try:
            booking = self._booking(self.config, booking_ref)
        except _Refusal as refusal:
            return refusal.envelope()
        rows = [
            self._version_view(version, booking.current_version_ref)
            for version in self.config.versions.values()
            if version.booking_ref == booking.booking_ref
        ]
        rows.sort(key=lambda row: row["version_ref"], reverse=True)
        return {"booking_ref": booking.booking_ref, "versions": rows}

    @tool
    def check_availability(
        self,
        category_code: Literal["SCAFF", "POWER", "LIGHT"],
        window: Dict[str, str],
        exclude_booking_ref: Optional[str] = None,
    ) -> dict:
        """Check fleet capacity and the local day rate for one category over a proposed window.

        Args:
            category_code: Category to check: SCAFF, POWER or LIGHT.
            window: Object with required keys start_local and end_local, each an ISO wall-clock timestamp carrying the -04:00 offset; start must precede end.
            exclude_booking_ref: Optional booking_ref whose current version must not count as committed, used when testing a change to that same booking.

        Returns:
            A dict with category_code, name, day_rate_usd, fleet_units, the proposed window, committed_units from other live bookings' current versions, free_units, and next_free_local (the earliest overlapping end when free_units is below 1, else null).
        """
        if not isinstance(category_code, str) or category_code not in CATEGORY_CODES:
            return _err(
                "CATEGORY_INVALID",
                f"category_code {category_code!r} must be one of SCAFF, POWER, LIGHT.",
                "category_code",
            )
        category = self.config.categories[category_code]
        if not isinstance(window, dict):
            return _err(
                "WINDOW_INVALID",
                "window must be an object with start_local and end_local ISO timestamps carrying the -04:00 offset.",
                "window",
            )
        try:
            self._window(window.get("start_local"), window.get("end_local"), check_hours=False)
        except _Refusal as refusal:
            return refusal.envelope()
        start_local = window["start_local"].strip()
        end_local = window["end_local"].strip()
        exclude = exclude_booking_ref.strip() if isinstance(exclude_booking_ref, str) else None
        committed = self._committed_units(self.config, category_code, start_local, end_local, exclude)
        free = category.fleet_units - committed
        next_free: Optional[str] = None
        if free < 1:
            ends = []
            for booking in self.config.bookings.values():
                if exclude is not None and booking.booking_ref == exclude:
                    continue
                if booking.cancelled_at is not None or not booking.current_version_ref:
                    continue
                version = self.config.versions.get(booking.current_version_ref)
                if version is None:
                    continue
                if not any(line.category_code == category_code for line in version.equipment_lines):
                    continue
                if self._overlaps(version.start_local, version.end_local, start_local, end_local):
                    ends.append(_parse_instant(version.end_local))
            if ends:
                next_free = _localize(min(ends)).isoformat()
        return {
            "category_code": category.category_code,
            "name": category.name,
            "day_rate_usd": category.day_rate_usd,
            "fleet_units": category.fleet_units,
            "window": {"start_local": start_local, "end_local": end_local},
            "committed_units": committed,
            "free_units": free,
            "next_free_local": next_free,
        }

    @tool
    def create_booking(
        self,
        client_id: str,
        site_id: str,
        start_local: str,
        end_local: str,
        lines: List[Dict[str, Union[str, int]]],
    ) -> dict:
        """Open a fresh hire case holding a draft window, lines, deposit and derived charge.

        Args:
            client_id: Client identifier from search_clients, e.g. CL-1001.
            site_id: Site identifier from list_client_sites; it must belong to client_id.
            start_local: Hire start as an ISO wall-clock timestamp with the -04:00 offset, e.g. 2026-08-03T08:00:00-04:00, not before the current clock and within 07:30-17:00 Monday-Saturday.
            end_local: Hire end as an ISO wall-clock timestamp with the -04:00 offset, e.g. 2026-08-05T16:00:00-04:00, inside counter hours and after the start.
            lines: Non-empty array of {category_code, description, quantity} objects; category_code is SCAFF, POWER or LIGHT and quantity is an integer of at least 1.

        Returns:
            A dict with the new booking_ref (WH-2026-NNNN), standing AWAITING_ACCESS, access_complete, current_version_ref null, client and site identity and the pending_basis; no version or peer record is created.
        """
        try:
            if not isinstance(client_id, str) or client_id.strip() not in self.config.clients:
                raise _Refusal("CLIENT_NOT_FOUND", "No client matches the supplied client_id; search_clients returns valid identifiers.", "client_id")
            client = self.config.clients[client_id.strip()]
            if not isinstance(site_id, str) or site_id.strip() not in self.config.sites:
                raise _Refusal("SITE_NOT_FOUND", "No site matches the supplied site_id; list_client_sites returns valid identifiers.", "site_id")
            site = self.config.sites[site_id.strip()]
            if site.client_id != client.client_id:
                raise _Refusal(
                    "SITE_CLIENT_MISMATCH",
                    f"Site {site.site_id} belongs to client {site.client_id}, not {client.client_id}.",
                    "site_id",
                )
            self._window(start_local, end_local, require_start_future=True)
            parsed_lines = self._validate_lines(lines)
            self._check_capacity(self.config, parsed_lines, start_local.strip(), end_local.strip())
            charge, _days = self._charge_for(self.config, parsed_lines, start_local.strip(), end_local.strip())
        except _Refusal as refusal:
            return refusal.envelope()

        year = _localize(self._now_dt()).year
        sequence = self.config.booking_seq
        while True:
            sequence += 1
            booking_ref = f"WH-{year}-{sequence:04d}"
            if booking_ref not in self.config.bookings:
                break
        candidate = self.config.model_copy(deep=True)
        candidate.booking_seq = sequence
        candidate.bookings[booking_ref] = Booking(
            booking_ref=booking_ref,
            client_id=client.client_id,
            site_id=site.site_id,
            draft_start_local=start_local.strip(),
            draft_end_local=end_local.strip(),
            draft_equipment_lines=parsed_lines,
            deposit_amount_usd=DEPOSIT_USD,
            hire_charge_usd=charge,
            draft_site_contact_name=site.default_contact_name,
            draft_site_contact_phone=site.default_contact_phone,
            draft_gate_code=site.default_gate_code,
            current_version_ref=None,
            created_at=self._now(),
        )
        self._commit(candidate)
        booking = self.config.bookings[booking_ref]
        return {
            "booking_ref": booking.booking_ref,
            "standing": "AWAITING_ACCESS",
            "access_complete": self._access_complete(booking),
            "current_version_ref": None,
            "client": {"client_id": client.client_id, "name": client.name},
            "site": {"site_id": site.site_id, "label": site.label, "address": site.address},
            "pending_basis": self._pending_basis(booking),
        }

    # --------------------------------------------------------------- writes
    @tool
    def set_site_access(self, booking_ref: str, access: Dict[str, str]) -> dict:
        """Complete the missing site contact name, telephone and gate code on an unconfirmed booking.

        Args:
            booking_ref: Unconfirmed booking reference such as WH-2026-0718.
            access: Object with required non-blank string keys contact_name, contact_phone and gate_code; a whitespace-only gate code counts as missing.

        Returns:
            A dict with booking_ref, access_complete and the resulting pending_basis; no version, dispatch job, deposit hold or charge is created, and the register of sites is unchanged.
        """
        try:
            booking = self._booking(self.config, booking_ref)
            if booking.cancelled_at is not None:
                raise _Refusal("BOOKING_CANCELLED", "This booking is cancelled, so its access draft can no longer be edited.", "booking_ref")
            if booking.current_version_ref:
                raise _Refusal(
                    "BOOKING_ALREADY_CONFIRMED",
                    "A version has already been published for this booking; use correct_site_access to publish a corrected version.",
                    "booking_ref",
                )
            if not isinstance(access, dict):
                raise _Refusal("ACCESS_INCOMPLETE", "access must be an object with contact_name, contact_phone and gate_code.", "access")
            values = {}
            for key in ("contact_name", "contact_phone", "gate_code"):
                value = access.get(key)
                if not isinstance(value, str) or not value.strip():
                    raise _Refusal(
                        "ACCESS_INCOMPLETE",
                        "contact_name, contact_phone and gate_code must all be non-blank strings.",
                        "access",
                    )
                values[key] = value.strip()
        except _Refusal as refusal:
            return refusal.envelope()

        candidate = self.config.model_copy(deep=True)
        target = candidate.bookings[booking.booking_ref]
        target.draft_site_contact_name = values["contact_name"]
        target.draft_site_contact_phone = values["contact_phone"]
        target.draft_gate_code = values["gate_code"]
        self._commit(candidate)
        updated = self.config.bookings[booking.booking_ref]
        return {
            "booking_ref": updated.booking_ref,
            "access_complete": self._access_complete(updated),
            "pending_basis": self._pending_basis(updated),
        }

    @tool
    def issue_booking_version(self, booking_ref: str) -> dict:
        """Publish the completed basis as the numbered version that peers key records to.

        Args:
            booking_ref: Booking whose completed access draft and hire basis should be published, e.g. WH-2026-0718.

        Returns:
            A dict with booking_ref, version_ref, created, issued_at, revision_reason, supersedes_version_ref, hire_window, deposit_amount_usd, hire_charge_usd and derived standing; an identical existing basis is returned with created=false.
        """
        try:
            booking = self._booking(self.config, booking_ref)
            if booking.cancelled_at is not None:
                raise _Refusal("BOOKING_CANCELLED", "A cancelled booking cannot publish a version; open a fresh booking instead.", "booking_ref")
            if not self._access_complete(booking):
                raise _Refusal(
                    "ACCESS_INCOMPLETE",
                    "Site contact name, telephone and gate code must be non-blank before a version can be issued.",
                    "access",
                )
            self._window(booking.draft_start_local, booking.draft_end_local, require_start_future=True)
            self._check_capacity(
                self.config,
                booking.draft_equipment_lines,
                booking.draft_start_local,
                booking.draft_end_local,
                booking.booking_ref,
            )
            if booking.current_version_ref:
                current = self.config.versions[booking.current_version_ref]
                if self._basis_key(booking) == self._version_key(current):
                    standing = self._derive_standing(self.config, booking)
                    return {
                        "booking_ref": booking.booking_ref,
                        "version_ref": current.version_ref,
                        "created": False,
                        "issued_at": current.issued_at,
                        "revision_reason": current.revision_reason,
                        "supersedes_version_ref": current.supersedes_version_ref,
                        "hire_window": {"start_local": current.start_local, "end_local": current.end_local},
                        "deposit_amount_usd": current.deposit_amount_usd,
                        "hire_charge_usd": current.hire_charge_usd,
                        "standing": standing["standing"],
                    }
                raise _Refusal(
                    "BASIS_DIFFERS",
                    "The pending basis differs from the current version; use correct_site_access or amend_hire_end so the change supersedes rather than duplicates.",
                    "booking_ref",
                )
        except _Refusal as refusal:
            return refusal.envelope()

        candidate = self.config.model_copy(deep=True)
        target = candidate.bookings[booking.booking_ref]
        version = self._publish_version(
            candidate,
            target,
            "SITE_ACCESS_COMPLETED",
            target.draft_start_local,
            target.draft_end_local,
            target.draft_equipment_lines,
            target.hire_charge_usd,
            target.draft_site_contact_name.strip(),
            target.draft_site_contact_phone.strip(),
            target.draft_gate_code.strip(),
        )
        target.draft_site_contact_name = version.site_contact_name
        target.draft_site_contact_phone = version.site_contact_phone
        target.draft_gate_code = version.gate_code
        self._commit(candidate)
        updated = self.config.bookings[booking.booking_ref]
        standing = self._derive_standing(self.config, updated)
        return {
            "booking_ref": version.booking_ref,
            "version_ref": version.version_ref,
            "created": True,
            "issued_at": version.issued_at,
            "revision_reason": version.revision_reason,
            "supersedes_version_ref": version.supersedes_version_ref,
            "hire_window": {"start_local": version.start_local, "end_local": version.end_local},
            "deposit_amount_usd": version.deposit_amount_usd,
            "hire_charge_usd": version.hire_charge_usd,
            "standing": standing["standing"],
        }

    @tool
    def correct_site_access(self, booking_ref: str, corrections: Dict[str, str]) -> dict:
        """Publish a corrected site contact or gate code as a new superseding version.

        Args:
            booking_ref: Booking with a current published version, e.g. WH-2026-0718.
            corrections: Object whose keys contact_name, contact_phone and gate_code are each optional non-blank strings; at least one must be supplied and only supplied keys change.

        Returns:
            A dict with booking_ref, the new version_ref, created, revision_reason ACCESS_CORRECTED, supersedes_version_ref, the unchanged hire_window, deposit and charge, the corrected site snapshots and derived standing; unchanged values return the current version with created=false.
        """
        try:
            booking = self._booking(self.config, booking_ref)
            if booking.cancelled_at is not None:
                raise _Refusal("BOOKING_CANCELLED", "A cancelled booking cannot publish a corrected version; open a fresh booking instead.", "booking_ref")
            if not booking.current_version_ref:
                raise _Refusal(
                    "NO_CONFIRMED_VERSION",
                    "This booking has no confirmed version yet; complete site access and issue a version first.",
                    "booking_ref",
                )
            current = self.config.versions[booking.current_version_ref]
            if self._dispatch_state(self.config, booking) == "BLOCKED":
                raise _Refusal("DISPATCH_BLOCKED", "Dispatch reports BLOCKED for this version, so site access cannot be corrected.", "booking_ref")
            if self._dispatch_state(self.config, booking) == "COLLECTED":
                raise _Refusal("HIRE_COLLECTED", "The hire has already been collected, so site access cannot be corrected.", "booking_ref")
            if self._deposit_standing(self.config, booking) in ("RELEASED", "DEDUCTED"):
                raise _Refusal(
                    "DEPOSIT_SETTLED",
                    "Site access cannot be corrected after the deposit has been released or deducted.",
                    "booking_ref",
                )
            if not isinstance(corrections, dict):
                raise _Refusal("CORRECTION_REQUIRED", "corrections must be an object with at least one of contact_name, contact_phone and gate_code.", "corrections")
            supplied: Dict[str, str] = {}
            for key in ("contact_name", "contact_phone", "gate_code"):
                if key not in corrections or corrections[key] is None:
                    continue
                value = corrections[key]
                if not isinstance(value, str) or not value.strip():
                    raise _Refusal("CORRECTION_INVALID", f"{key} must be a non-blank string when supplied.", "corrections")
                supplied[key] = value.strip()
            if not supplied:
                raise _Refusal("CORRECTION_REQUIRED", "Supply at least one of contact_name, contact_phone and gate_code.", "corrections")
            new_name = supplied.get("contact_name", current.site_contact_name)
            new_phone = supplied.get("contact_phone", current.site_contact_phone)
            new_gate = supplied.get("gate_code", current.gate_code)
            if (new_name, new_phone, new_gate) == (current.site_contact_name, current.site_contact_phone, current.gate_code):
                standing = self._derive_standing(self.config, booking)
                return {
                    "booking_ref": booking.booking_ref,
                    "version_ref": current.version_ref,
                    "created": False,
                    "revision_reason": current.revision_reason,
                    "supersedes_version_ref": current.supersedes_version_ref,
                    "hire_window": {"start_local": current.start_local, "end_local": current.end_local},
                    "deposit_amount_usd": current.deposit_amount_usd,
                    "hire_charge_usd": current.hire_charge_usd,
                    "site": {
                        "contact_name": current.site_contact_name,
                        "contact_phone": current.site_contact_phone,
                        "gate_code": current.gate_code,
                    },
                    "standing": standing["standing"],
                }
        except _Refusal as refusal:
            return refusal.envelope()

        candidate = self.config.model_copy(deep=True)
        target = candidate.bookings[booking.booking_ref]
        version = self._publish_version(
            candidate,
            target,
            "ACCESS_CORRECTED",
            current.start_local,
            current.end_local,
            current.equipment_lines,
            current.hire_charge_usd,
            new_name,
            new_phone,
            new_gate,
        )
        target.draft_site_contact_name = version.site_contact_name
        target.draft_site_contact_phone = version.site_contact_phone
        target.draft_gate_code = version.gate_code
        self._commit(candidate)
        updated = self.config.bookings[booking.booking_ref]
        standing = self._derive_standing(self.config, updated)
        return {
            "booking_ref": version.booking_ref,
            "version_ref": version.version_ref,
            "created": True,
            "revision_reason": version.revision_reason,
            "supersedes_version_ref": version.supersedes_version_ref,
            "hire_window": {"start_local": version.start_local, "end_local": version.end_local},
            "deposit_amount_usd": version.deposit_amount_usd,
            "hire_charge_usd": version.hire_charge_usd,
            "site": {
                "contact_name": version.site_contact_name,
                "contact_phone": version.site_contact_phone,
                "gate_code": version.gate_code,
            },
            "standing": standing["standing"],
        }

    @tool
    def amend_hire_end(self, booking_ref: str, new_end_date: str) -> dict:
        """Change the hire end date by publishing one superseding version with a recomputed charge.

        Args:
            booking_ref: Booking with a current published version, e.g. WH-2026-0718.
            new_end_date: New end calendar date in YYYY-MM-DD form, e.g. 2026-07-25; the existing end time-of-day and -04:00 offset are carried.

        Returns:
            A dict with booking_ref, the new version_ref, created, revision_reason WINDOW_AMENDED, supersedes_version_ref, the amended hire_window, billable_days, hire_charge_usd, the carried deposit_amount_usd and derived standing; won't duplicate when the date is unchanged.
        """
        try:
            booking = self._booking(self.config, booking_ref)
            if not isinstance(new_end_date, str) or not new_end_date.strip():
                raise _Refusal("DATE_INVALID", "new_end_date must be a calendar date in YYYY-MM-DD form, e.g. 2026-07-25.", "new_end_date")
            text = new_end_date.strip()
            try:
                parsed_date = date.fromisoformat(text)
            except ValueError:
                raise _Refusal("DATE_INVALID", "new_end_date must be a calendar date in YYYY-MM-DD form, e.g. 2026-07-25.", "new_end_date")
            if parsed_date.isoformat() != text:
                raise _Refusal("DATE_INVALID", "new_end_date must be an exact zero-padded YYYY-MM-DD calendar date, e.g. 2026-07-25.", "new_end_date")
            if booking.cancelled_at is not None:
                raise _Refusal("BOOKING_CANCELLED", "A cancelled booking cannot be amended; open a fresh booking instead.", "booking_ref")
            if not booking.current_version_ref:
                raise _Refusal(
                    "NO_CONFIRMED_VERSION",
                    "This booking has no confirmed version yet; complete site access and issue a version first.",
                    "booking_ref",
                )
            current = self.config.versions[booking.current_version_ref]
            if self._dispatch_state(self.config, booking) == "BLOCKED":
                raise _Refusal("DISPATCH_BLOCKED", "Dispatch reports BLOCKED for this version, so its dates cannot be amended.", "booking_ref")
            if self._dispatch_state(self.config, booking) == "COLLECTED":
                raise _Refusal("HIRE_COLLECTED", "The hire has already been collected, so its dates cannot be amended.", "booking_ref")
            if self._deposit_standing(self.config, booking) in ("RELEASED", "DEDUCTED"):
                raise _Refusal("DEPOSIT_SETTLED", "The deposit is already settled, so the hire dates cannot be amended.", "booking_ref")
            current_end = _localize(_parse_instant(current.end_local))
            if parsed_date == current_end.date():
                standing = self._derive_standing(self.config, booking)
                return {
                    "booking_ref": booking.booking_ref,
                    "version_ref": current.version_ref,
                    "created": False,
                    "revision_reason": current.revision_reason,
                    "supersedes_version_ref": current.supersedes_version_ref,
                    "hire_window": {"start_local": current.start_local, "end_local": current.end_local},
                    "billable_days": self._billable_days(current.start_local, current.end_local),
                    "hire_charge_usd": current.hire_charge_usd,
                    "deposit_amount_usd": current.deposit_amount_usd,
                    "standing": standing["standing"],
                }
            new_end_local = current_end.replace(
                year=parsed_date.year, month=parsed_date.month, day=parsed_date.day
            ).isoformat()
            self._window(current.start_local, new_end_local, require_end_future=True, field="new_end_date")
            self._check_capacity(
                self.config,
                current.equipment_lines,
                current.start_local,
                new_end_local,
                booking.booking_ref,
            )
            charge, days = self._charge_for(self.config, current.equipment_lines, current.start_local, new_end_local)
        except _Refusal as refusal:
            return refusal.envelope()

        candidate = self.config.model_copy(deep=True)
        target = candidate.bookings[booking.booking_ref]
        version = self._publish_version(
            candidate,
            target,
            "WINDOW_AMENDED",
            current.start_local,
            new_end_local,
            current.equipment_lines,
            charge,
            current.site_contact_name,
            current.site_contact_phone,
            current.gate_code,
        )
        target.draft_end_local = new_end_local
        target.hire_charge_usd = charge
        self._commit(candidate)
        updated = self.config.bookings[booking.booking_ref]
        standing = self._derive_standing(self.config, updated)
        return {
            "booking_ref": version.booking_ref,
            "version_ref": version.version_ref,
            "created": True,
            "revision_reason": version.revision_reason,
            "supersedes_version_ref": version.supersedes_version_ref,
            "hire_window": {"start_local": version.start_local, "end_local": version.end_local},
            "billable_days": days,
            "hire_charge_usd": version.hire_charge_usd,
            "deposit_amount_usd": version.deposit_amount_usd,
            "standing": standing["standing"],
        }

    @tool
    def cancel_booking(
        self,
        booking_ref: str,
        reason: Literal["CLIENT_REQUEST", "ACCESS_DENIED", "EQUIPMENT_UNAVAILABLE"],
    ) -> dict:
        """Terminate a live hire so downstream peers release the deposit and capture no charge.

        Args:
            booking_ref: Live booking to cancel, e.g. WH-2026-0718.
            reason: Cancellation reason: CLIENT_REQUEST, ACCESS_DENIED or EQUIPMENT_UNAVAILABLE.

        Returns:
            A dict with booking_ref, standing CANCELLED, cancelled_at, cancellation_reason and the retained current_version_ref; cancellation is terminal and no new version is issued.
        """
        try:
            booking = self._booking(self.config, booking_ref)
            if not isinstance(reason, str) or reason not in CANCELLATION_REASONS:
                raise _Refusal("REASON_INVALID", "reason must be CLIENT_REQUEST, ACCESS_DENIED or EQUIPMENT_UNAVAILABLE.", "reason")
            if booking.cancelled_at is not None:
                raise _Refusal("BOOKING_ALREADY_CANCELLED", "This booking is already cancelled; open a fresh booking for a new reference.", "booking_ref")
            if self._dispatch_state(self.config, booking) == "COLLECTED":
                raise _Refusal("HIRE_COLLECTED", "A collected hire cannot be cancelled.", "booking_ref")
            if self._deposit_standing(self.config, booking) in ("RELEASED", "DEDUCTED"):
                raise _Refusal("DEPOSIT_SETTLED", "The deposit is already settled, so the hire cannot be cancelled.", "booking_ref")
        except _Refusal as refusal:
            return refusal.envelope()

        candidate = self.config.model_copy(deep=True)
        target = candidate.bookings[booking.booking_ref]
        target.cancelled_at = self._now()
        target.cancellation_reason = reason
        self._commit(candidate)
        updated = self.config.bookings[booking.booking_ref]
        return {
            "booking_ref": updated.booking_ref,
            "standing": "CANCELLED",
            "cancelled_at": updated.cancelled_at,
            "cancellation_reason": updated.cancellation_reason,
            "current_version_ref": updated.current_version_ref,
        }

    # ------------------------------------------------------- peer receipts
    @tool
    def record_dispatch_standing(self, booking_ref: str, dispatch: Dict[str, Optional[str]]) -> dict:
        """Receive YardDispatch's publication of a dispatch state and return condition for one version.

        Args:
            booking_ref: Booking the peer observed, e.g. WH-2026-0718.
            dispatch: Object with required version_ref, state (RELEASED, DELIVERED, COLLECTED or BLOCKED) and observed_at (UTC instant), plus return_condition (CLEAN, WORN, DAMAGED or MISSING) required exactly when state is COLLECTED.

        Returns:
            A dict with booking_ref, the stored observation (source_member YARDDISPATCH, its version, state, return condition, observed_at, applies_to_current_version) plus recomputed standing and closure_blocker.
        """
        try:
            booking = self._booking(self.config, booking_ref)
            if not isinstance(dispatch, dict):
                raise _Refusal(
                    "DISPATCH_PAYLOAD_INVALID",
                    "dispatch must be an object with version_ref, state, observed_at and, when COLLECTED, return_condition.",
                    "dispatch",
                )
            version_ref = dispatch.get("version_ref")
            state = dispatch.get("state")
            observed_at = dispatch.get("observed_at")
            condition = dispatch.get("return_condition")
            for name, value in (("version_ref", version_ref), ("state", state), ("observed_at", observed_at)):
                if not isinstance(value, str) or not value.strip():
                    raise _Refusal("DISPATCH_PAYLOAD_INVALID", f"dispatch.{name} must be a non-blank string.", f"dispatch.{name}")
            if condition is not None and not isinstance(condition, str):
                raise _Refusal("RETURN_CONDITION_INVALID", "dispatch.return_condition must be a string or null.", "dispatch.return_condition")
            if state not in DISPATCH_STATES:
                raise _Refusal(
                    "DISPATCH_STATE_INVALID",
                    f"state {state!r} must be one of RELEASED, DELIVERED, COLLECTED, BLOCKED.",
                    "dispatch.state",
                )
            version = self.config.versions.get(version_ref.strip())
            if version is None or version.booking_ref != booking.booking_ref:
                raise _Refusal(
                    "VERSION_NOT_FOUND",
                    "version_ref must name a published version of this booking; read_booking_basis returns the current one.",
                    "dispatch.version_ref",
                )
            try:
                observed_dt = _parse_instant(observed_at)
            except (ValueError, TypeError):
                raise _Refusal("OBSERVED_AT_INVALID", "observed_at must be an ISO-8601 UTC instant carrying an offset.", "dispatch.observed_at")
            issued_dt = _parse_instant(version.issued_at)
            if observed_dt < issued_dt:
                raise _Refusal(
                    "OBSERVED_AT_INVALID",
                    f"observed_at must not precede the version's issued_at {version.issued_at}.",
                    "dispatch.observed_at",
                )
            if observed_dt > self._now_dt():
                raise _Refusal(
                    "OBSERVED_AT_INVALID",
                    f"observed_at must not be later than the current clock {self._now()}.",
                    "dispatch.observed_at",
                )
            prior = self._observations_for(self.config, booking.booking_ref, "YARDDISPATCH", version.version_ref)
            latest = prior[-1] if prior else None
            ranks = {"RELEASED": 1, "DELIVERED": 2, "COLLECTED": 3}
            if latest is not None and latest.dispatch_state == "BLOCKED":
                raise _Refusal("DISPATCH_BLOCKED_TERMINAL", "A BLOCKED dispatch state is terminal for this version.", "dispatch.state")
            if latest is not None and latest.dispatch_state == state:
                raise _Refusal(
                    "DISPATCH_STATE_DUPLICATE",
                    f"{state} has already been recorded for version {version.version_ref}.",
                    "dispatch.state",
                )
            if state == "BLOCKED":
                if latest is not None and ranks[latest.dispatch_state] >= 2:
                    raise _Refusal("DISPATCH_STATE_INVALID", "BLOCKED is allowed only before DELIVERED.", "dispatch.state")
            elif latest is not None and ranks[state] < ranks[latest.dispatch_state]:
                raise _Refusal(
                    "DISPATCH_STATE_REGRESSION",
                    f"Dispatch for version {version.version_ref} is already {latest.dispatch_state}; it cannot move back to {state}.",
                    "dispatch.state",
                )
            if state == "COLLECTED":
                if not condition or not condition.strip():
                    raise _Refusal(
                        "RETURN_CONDITION_REQUIRED",
                        "A COLLECTED dispatch observation requires one return condition.",
                        "dispatch.return_condition",
                    )
                if condition.strip() not in RETURN_CONDITIONS:
                    raise _Refusal(
                        "RETURN_CONDITION_INVALID",
                        f"return_condition {condition!r} must be one of CLEAN, WORN, DAMAGED, MISSING.",
                        "dispatch.return_condition",
                    )
            elif condition is not None:
                raise _Refusal(
                    "RETURN_CONDITION_UNEXPECTED",
                    "A return condition belongs only on a COLLECTED observation.",
                    "dispatch.return_condition",
                )
        except _Refusal as refusal:
            return refusal.envelope()

        candidate = self.config.model_copy(deep=True)
        sequence = candidate.observation_seq
        while True:
            sequence += 1
            observation_id = f"OBS-{sequence:04d}"
            if observation_id not in candidate.observations:
                break
        candidate.observation_seq = sequence
        observation = StandingObservation(
            observation_seq=sequence,
            observation_id=observation_id,
            booking_ref=booking.booking_ref,
            source_member="YARDDISPATCH",
            version_ref=version.version_ref,
            dispatch_state=state,
            return_condition=condition.strip() if state == "COLLECTED" else None,
            deposit_standing=None,
            settled_charge_usd=None,
            settled_charge_count=None,
            observed_at=observed_at.strip(),
            applies_to_current_version=version.version_ref == candidate.bookings[booking.booking_ref].current_version_ref,
        )
        candidate.observations[observation_id] = observation
        self._commit(candidate)
        target = self.config.bookings[booking.booking_ref]
        standing = self._derive_standing(self.config, target)
        return {
            "booking_ref": target.booking_ref,
            "observation": self._obs_view(self.config.observations[observation_id], target.current_version_ref),
            "standing": standing["standing"],
            "closure_blocker": standing["closure_blocker"],
        }

    @tool
    def record_deposit_standing(
        self,
        booking_ref: str,
        deposit: Dict[str, Union[str, int, float, None]],
    ) -> dict:
        """Receive DepositLedger's publication of deposit standing and settled charges for one version.

        Args:
            booking_ref: Booking the peer observed, e.g. WH-2026-0718.
            deposit: Object with required version_ref, standing (HELD, RELEASED or DEDUCTED), settled_charge_count (integer) and observed_at (UTC instant), plus settled_charge_usd required when the count is at least 1.

        Returns:
            A dict with booking_ref, the stored observation (source_member DEPOSITLEDGER, its version, standing, settled charge amount and count, observed_at, applies_to_current_version) plus recomputed standing and closure_blocker.
        """
        try:
            booking = self._booking(self.config, booking_ref)
            if not isinstance(deposit, dict):
                raise _Refusal(
                    "DEPOSIT_PAYLOAD_INVALID",
                    "deposit must be an object with version_ref, standing, settled_charge_count and observed_at.",
                    "deposit",
                )
            version_ref = deposit.get("version_ref")
            standing_value = deposit.get("standing")
            observed_at = deposit.get("observed_at")
            for name, value in (("version_ref", version_ref), ("standing", standing_value), ("observed_at", observed_at)):
                if not isinstance(value, str) or not value.strip():
                    raise _Refusal("DEPOSIT_PAYLOAD_INVALID", f"deposit.{name} must be a non-blank string.", f"deposit.{name}")
            if "settled_charge_count" not in deposit:
                raise _Refusal(
                    "DEPOSIT_CHARGE_INVALID",
                    "deposit.settled_charge_count is required and must be an integer, 0 while the deposit is held.",
                    "deposit.settled_charge_count",
                )
            count = deposit.get("settled_charge_count")
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise _Refusal(
                    "DEPOSIT_CHARGE_INVALID",
                    "deposit.settled_charge_count must be an integer of at least 0.",
                    "deposit.settled_charge_count",
                )
            amount = deposit.get("settled_charge_usd")
            if amount is not None:
                if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                    raise _Refusal(
                        "DEPOSIT_CHARGE_INVALID",
                        "deposit.settled_charge_usd must be a number or null.",
                        "deposit.settled_charge_usd",
                    )
                if amount != amount or amount in (float("inf"), float("-inf")) or amount < 0:
                    raise _Refusal(
                        "DEPOSIT_CHARGE_INVALID",
                        "deposit.settled_charge_usd must be a finite non-negative amount in USD.",
                        "deposit.settled_charge_usd",
                    )
            if standing_value not in DEPOSIT_STANDINGS:
                raise _Refusal(
                    "DEPOSIT_STANDING_INVALID",
                    f"standing {standing_value!r} must be one of HELD, RELEASED, DEDUCTED.",
                    "deposit.standing",
                )
            version = self.config.versions.get(version_ref.strip())
            if version is None or version.booking_ref != booking.booking_ref:
                raise _Refusal(
                    "VERSION_NOT_FOUND",
                    "version_ref must name a published version of this booking; read_booking_basis returns the current one.",
                    "deposit.version_ref",
                )
            try:
                observed_dt = _parse_instant(observed_at)
            except (ValueError, TypeError):
                raise _Refusal("OBSERVED_AT_INVALID", "observed_at must be an ISO-8601 UTC instant carrying an offset.", "deposit.observed_at")
            issued_dt = _parse_instant(version.issued_at)
            if observed_dt < issued_dt:
                raise _Refusal(
                    "OBSERVED_AT_INVALID",
                    f"observed_at must not precede the version's issued_at {version.issued_at}.",
                    "deposit.observed_at",
                )
            if observed_dt > self._now_dt():
                raise _Refusal(
                    "OBSERVED_AT_INVALID",
                    f"observed_at must not be later than the current clock {self._now()}.",
                    "deposit.observed_at",
                )
            if standing_value == "HELD":
                if count != 0 or amount is not None:
                    raise _Refusal(
                        "DEPOSIT_CHARGE_INVALID",
                        "A HELD deposit reports settled_charge_count 0 and a null settled_charge_usd.",
                        "deposit.settled_charge_count",
                    )
            elif standing_value == "RELEASED":
                if count == 0 and amount is not None:
                    raise _Refusal(
                        "DEPOSIT_CHARGE_INVALID",
                        "settled_charge_usd must be null when no charge was settled.",
                        "deposit.settled_charge_usd",
                    )
                if count > 0 and (amount is None or amount <= 0):
                    raise _Refusal(
                        "DEPOSIT_CHARGE_INVALID",
                        "A settled charge needs a positive settled_charge_usd amount.",
                        "deposit.settled_charge_usd",
                    )
            else:
                if count < 1 or amount is None or amount <= 0:
                    raise _Refusal(
                        "DEPOSIT_CHARGE_INVALID",
                        "A DEDUCTED deposit requires a count of at least 1 and a positive settled_charge_usd amount.",
                        "deposit.settled_charge_usd",
                    )
            dispatch_obs = self._latest_obs(self.config, booking.booking_ref, "YARDDISPATCH", version.version_ref)
            if standing_value == "DEDUCTED":
                if dispatch_obs is None or dispatch_obs.dispatch_state != "COLLECTED" or not dispatch_obs.return_condition:
                    raise _Refusal(
                        "DEDUCTION_BEFORE_COLLECTION",
                        "A deposit deduction requires a COLLECTED dispatch observation for the same version.",
                        "deposit.standing",
                    )
            if count > 0 and dispatch_obs is not None and dispatch_obs.dispatch_state == "BLOCKED":
                raise _Refusal(
                    "CHARGE_BLOCKED",
                    "Dispatch reports BLOCKED for this version, so no hire charge may be settled.",
                    "deposit.settled_charge_count",
                )
            prior = self._observations_for(self.config, booking.booking_ref, "DEPOSITLEDGER", version.version_ref)
            for earlier in prior:
                if earlier.deposit_standing in ("RELEASED", "DEDUCTED"):
                    raise _Refusal(
                        "DEPOSIT_ALREADY_SETTLED",
                        f"Deposit standing {earlier.deposit_standing} is already terminal for version {version.version_ref}.",
                        "deposit.standing",
                    )
            if standing_value == "HELD" and any(earlier.deposit_standing == "HELD" for earlier in prior):
                raise _Refusal(
                    "DEPOSIT_HELD_REPEATED",
                    f"A HELD deposit is already recorded for version {version.version_ref}.",
                    "deposit.standing",
                )
        except _Refusal as refusal:
            return refusal.envelope()

        candidate = self.config.model_copy(deep=True)
        sequence = candidate.observation_seq
        while True:
            sequence += 1
            observation_id = f"OBS-{sequence:04d}"
            if observation_id not in candidate.observations:
                break
        candidate.observation_seq = sequence
        observation = StandingObservation(
            observation_seq=sequence,
            observation_id=observation_id,
            booking_ref=booking.booking_ref,
            source_member="DEPOSITLEDGER",
            version_ref=version.version_ref,
            dispatch_state=None,
            return_condition=None,
            deposit_standing=standing_value,
            settled_charge_usd=float(amount) if amount is not None else None,
            settled_charge_count=count,
            observed_at=observed_at.strip(),
            applies_to_current_version=version.version_ref == candidate.bookings[booking.booking_ref].current_version_ref,
        )
        candidate.observations[observation_id] = observation
        self._commit(candidate)
        target = self.config.bookings[booking.booking_ref]
        derived = self._derive_standing(self.config, target)
        return {
            "booking_ref": target.booking_ref,
            "observation": self._obs_view(self.config.observations[observation_id], target.current_version_ref),
            "standing": derived["standing"],
            "closure_blocker": derived["closure_blocker"],
        }


TOOL_CLASS = BenchBook
