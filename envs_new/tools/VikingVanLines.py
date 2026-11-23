"""VikingVanLines - linehaul dispatcher console for the 2026 MSP -> Madison season."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database is present on normal hosts
    LOCAL_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    LOCAL_TZ = timezone(timedelta(hours=-6))

OPENING_TIME = "2026-06-15T13:00:00+00:00"

DATETIME_ANNOTATION = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DATE_ANNOTATION = Annotated[str, Field(json_schema_extra={"format": "date"})]


class _Refusal(Exception):
    """Controlled refusal that leaves state untouched."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def to_dict(self) -> dict:
        error: dict = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class InventoryItem(BaseModel):
    item_id: str = Field(description="Origin agent article identification number, preserved exactly.")
    description: str = Field(description="Article description carried forward verbatim.")
    condition: Literal["GOOD", "DAMAGED", "MISSING"] = Field(description="Article condition at origin load.")
    pieces: int = Field(ge=1, description="Positive integer piece count for this article.")


class OriginLoadReportVersion(BaseModel):
    load_report_id: str = Field(description="MillCityMoving load-report business ID.")
    version: int = Field(ge=1, description="Positive integer version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null on a first version, else the cited prior version.")
    move_id: str = Field(description="Shared move business ID.")
    move_version: int = Field(ge=1, description="Move-order version cited by the load report.")
    origin_site_id: str = Field(description="Origin site code of the shared move.")
    packed_at: str = Field(description="Instant packing completed.")
    loaded_at: str = Field(description="Instant origin loading completed.")
    piece_count: int = Field(ge=1, description="Advisory origin piece count.")
    volume_cuft: int = Field(ge=1, description="Advisory origin volume in cubic feet.")
    shipment_weight_lb: int = Field(ge=1, description="Advisory origin weight in integer pounds.")
    inventory: List[InventoryItem] = Field(description="Itemised inventory carried forward to dispatch.")
    status: Literal["FINAL", "VOID"] = Field(description="FINAL authorises custody; VOID is terminal for the ID.")
    received_at: str = Field(description="Local instant the version was stored.")


class PickupCustodyRecord(BaseModel):
    custody_id: str = Field(description="VikingVanLines custody business ID.")
    move_id: str = Field(description="Move business ID derived from the load report.")
    move_version: int = Field(ge=1, description="Move-order version derived from the load report.")
    load_report_id: str = Field(description="Load report business ID covered by the signature.")
    load_report_version: int = Field(ge=1, description="Exact load report version covered by the signature.")
    driver_id: str = Field(description="Driver reference ID assigned to the pickup.")
    tractor_id: str = Field(description="Tractor reference ID assigned to the pickup.")
    trailer_id: str = Field(description="Trailer reference ID assigned to the pickup.")
    signer_name: str = Field(description="Person signing for origin custody.")
    signed_at: str = Field(description="Instant of signed origin custody.")
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE while the signature stands.")
    void_reason: Optional[str] = Field(default=None, description="Reason stored when status is VOID.")
    recorded_at: str = Field(description="Local instant the custody row was recorded.")


class CertifiedWeighing(BaseModel):
    weighing_id: str = Field(description="VikingVanLines weighing business ID.")
    move_id: str = Field(description="Move business ID derived from the custody record.")
    move_version: int = Field(ge=1, description="Move-order version derived from the custody record.")
    load_report_id: str = Field(description="Load report business ID derived from the custody record.")
    load_report_version: int = Field(ge=1, description="Load report version derived from the custody record.")
    method: Literal["ORIGIN_WEIGH"] = Field(description="Supported weighing method.")
    tare_weight_lb: int = Field(ge=0, description="Integer pounds of the configured empty vehicle.")
    gross_weight_lb: int = Field(ge=0, description="Integer pounds of the loaded vehicle on the certified scale.")
    net_weight_lb: int = Field(ge=1, description="Derived integer pounds: gross minus tare.")
    scale_id: str = Field(description="Certified scale reference ID used.")
    weighed_at: str = Field(description="Instant of the loaded gross weighing.")
    weighmaster_name: str = Field(description="Weighmaster signature name from the scale reference.")
    weighmaster_license_no: str = Field(description="Weighmaster license number from the scale reference.")
    tractor_id: str = Field(description="Tractor identification from custody.")
    trailer_id: str = Field(description="Trailer identification from custody.")
    shipper_last_name: str = Field(description="Shipper last name as shown on the bill of lading.")
    equipment_loaded: bool = Field(description="Attestation that pads, dollies and ramps were loaded.")
    driver_off_scale: bool = Field(description="Attestation that the driver was off the vehicle.")
    fuel_condition: Literal["FULL_AT_EACH_WEIGHING", "NO_FUEL_ADDED_BETWEEN_WEIGHINGS"] = Field(
        description="Fuel condition attested for the weighing pair."
    )
    shipper_observed: bool = Field(description="Whether the shipper or paying party observed the weighing.")
    shipper_waiver_reference: Optional[str] = Field(default=None, description="Waiver reference when not observed.")
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE while the reading stands.")
    void_reason: Optional[str] = Field(default=None, description="Reason stored when status is VOID.")
    recorded_at: str = Field(description="Local instant the weighing row was recorded.")


class WeightTicketVersion(BaseModel):
    weight_ticket_id: str = Field(description="VikingVanLines weight-ticket business ID.")
    version: int = Field(ge=1, description="Positive integer version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null on a first version, else the cited prior version.")
    move_id: str = Field(description="Move business ID from the source weighing.")
    move_version: int = Field(ge=1, description="Move-order version from the source weighing.")
    weighed_at: str = Field(description="Instant from the source weighing.")
    gross_vehicle_weight_lb: int = Field(ge=1, description="Loaded vehicle gross weight in integer pounds.")
    tare_weight_lb: int = Field(ge=0, description="Configured vehicle tare weight in integer pounds.")
    shipment_weight_lb: int = Field(ge=1, description="Certified net shipment weight in integer pounds.")
    scale_location: str = Field(description="Exact scale location label from the scale reference.")
    status: Literal["FINAL", "VOID"] = Field(description="FINAL determination or terminal VOID withdrawal.")
    weighing_id: str = Field(description="Local source weighing ID.")
    weighmaster_name: str = Field(description="Local weighmaster signature name.")
    weighmaster_license_no: str = Field(description="Local weighmaster license number.")
    tractor_id: str = Field(description="Local tractor identification.")
    trailer_id: str = Field(description="Local trailer identification.")
    exported_at: str = Field(description="Local instant the version was exported.")
    void_reason: Optional[str] = Field(default=None, description="Reason stored when status is VOID.")


class LinehaulDispatchVersion(BaseModel):
    dispatch_id: str = Field(description="VikingVanLines dispatch business ID.")
    version: int = Field(ge=1, description="Positive integer version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null on a first version, else the cited prior version.")
    move_id: str = Field(description="Move business ID from the cited load report.")
    move_version: int = Field(ge=1, description="Move-order version from the cited load report.")
    load_report_id: str = Field(description="Exact load report business ID cited.")
    load_report_version: int = Field(ge=1, description="Exact load report version cited.")
    driver_id: str = Field(description="Driver reference ID assigned to the haul.")
    tractor_id: str = Field(description="Tractor reference ID assigned to the haul.")
    trailer_id: str = Field(description="Trailer reference ID assigned to the haul.")
    pickup_at: str = Field(description="Instant the loaded vehicle left origin.")
    estimated_delivery_date: str = Field(description="Date-only estimated delivery date in America/Chicago.")
    shipment_weight_lb: int = Field(ge=1, description="Certified shipment weight from the cited weight ticket.")
    weight_ticket_id: str = Field(description="Exact weight ticket business ID cited.")
    weight_ticket_version: int = Field(ge=1, description="Exact weight ticket version cited.")
    inventory: List[InventoryItem] = Field(description="Inventory copied exactly from the cited load report version.")
    status: Literal["DISPATCHED", "IN_TRANSIT", "CANCELLED"] = Field(description="Road-haul authorisation status.")
    custody_id: str = Field(description="Local custody record supporting this version.")
    weighing_id: str = Field(description="Local weighing behind the cited weight ticket.")
    exported_at: str = Field(description="Local instant the version was exported.")
    cancel_reason: Optional[str] = Field(default=None, description="Reason stored on a CANCELLED version.")


class MoveReference(BaseModel):
    move_id: str = Field(description="Shared move ID.")
    client_id: str = Field(description="Client ID.")
    employee_id: str = Field(description="Pseudonymous employee ID.")
    origin_site_id: str = Field(description="Origin site code.")
    destination_site_id: str = Field(description="Destination site code.")


class SiteReference(BaseModel):
    site_id: str = Field(description="Site code.")
    city: str = Field(description="City name.")
    state: str = Field(description="Two-letter state code.")
    site_type: str = Field(description="Site type, such as APARTMENT.")
    access_note: str = Field(description="Access or dock note used for lane planning.")


class DriverReference(BaseModel):
    driver_id: str = Field(description="Driver ID.")
    name: str = Field(description="Driver name.")
    cdl_class: str = Field(description="Commercial driver licence class.")
    license_state: str = Field(description="Two-letter licence state.")
    medical_card_expires_on: str = Field(description="Date-only medical card expiry in America/Chicago.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="Roster status.")


class VehicleReference(BaseModel):
    vehicle_id: str = Field(description="Tractor or trailer ID.")
    vehicle_type: Literal["TRACTOR", "TRAILER"] = Field(description="Equipment class.")
    unit_no: str = Field(description="Fleet unit number.")
    plate_state: str = Field(description="Two-letter plate state.")
    equipment_note: str = Field(description="Equipment description.")
    status: Literal["ACTIVE", "IN_SHOP"] = Field(description="Fleet availability.")


class ScaleReference(BaseModel):
    scale_id: str = Field(description="Certified scale ID.")
    location_label: str = Field(description="Exact location string used as the wire scale_location.")
    city: str = Field(description="Scale city.")
    state: str = Field(description="Two-letter scale state.")
    platform_ft: int = Field(ge=0, description="Platform length in feet.")
    certificate_expires_on: str = Field(description="Date-only certificate expiry in America/Chicago.")
    weighmaster_name: str = Field(description="Weighmaster name.")
    weighmaster_license_no: str = Field(description="Weighmaster licence number.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="Scale availability.")


def _default_moves() -> Dict[str, MoveReference]:
    return {
        "MOVE-2026-0142": MoveReference(
            move_id="MOVE-2026-0142",
            client_id="MER-0142",
            employee_id="EMP-0142",
            origin_site_id="ORIGIN-MN-0142",
            destination_site_id="DEST-WI-0142",
        )
    }


def _default_sites() -> Dict[str, SiteReference]:
    return {
        "ORIGIN-MN-0142": SiteReference(
            site_id="ORIGIN-MN-0142",
            city="Minneapolis",
            state="MN",
            site_type="APARTMENT",
            access_note="Street-level load; curbside staging, elevator reserved 08:00-12:00.",
        ),
        "DEST-WI-0142": SiteReference(
            site_id="DEST-WI-0142",
            city="Madison",
            state="WI",
            site_type="APARTMENT",
            access_note="Second-floor walk-up; street permit required, elevator reserved on arrival.",
        ),
    }


def _default_drivers() -> Dict[str, DriverReference]:
    return {
        "DRV-0142": DriverReference(
            driver_id="DRV-0142",
            name="A. Kowalski",
            cdl_class="A",
            license_state="MN",
            medical_card_expires_on="2027-03-31",
            status="ACTIVE",
        ),
        "DRV-0157": DriverReference(
            driver_id="DRV-0157",
            name="J. Okafor",
            cdl_class="A",
            license_state="WI",
            medical_card_expires_on="2027-01-31",
            status="ACTIVE",
        ),
        "DRV-0198": DriverReference(
            driver_id="DRV-0198",
            name="L. Petrov",
            cdl_class="A",
            license_state="MN",
            medical_card_expires_on="2026-04-30",
            status="INACTIVE",
        ),
    }


def _default_vehicles() -> Dict[str, VehicleReference]:
    return {
        "TRC-0142": VehicleReference(
            vehicle_id="TRC-0142",
            vehicle_type="TRACTOR",
            unit_no="142",
            plate_state="MN",
            equipment_note="Tandem-axle sleeper tractor.",
            status="ACTIVE",
        ),
        "TRC-0155": VehicleReference(
            vehicle_id="TRC-0155",
            vehicle_type="TRACTOR",
            unit_no="155",
            plate_state="MN",
            equipment_note="Tandem-axle day cab.",
            status="ACTIVE",
        ),
        "TRL-0142": VehicleReference(
            vehicle_id="TRL-0142",
            vehicle_type="TRAILER",
            unit_no="142",
            plate_state="MN",
            equipment_note="53 ft air-ride van trailer.",
            status="ACTIVE",
        ),
        "TRL-0161": VehicleReference(
            vehicle_id="TRL-0161",
            vehicle_type="TRAILER",
            unit_no="161",
            plate_state="MN",
            equipment_note="53 ft air-ride van trailer, kingpin repair.",
            status="IN_SHOP",
        ),
    }


def _default_scales() -> Dict[str, ScaleReference]:
    return {
        "SCALE-MN-0142": ScaleReference(
            scale_id="SCALE-MN-0142",
            location_label="Origin scale, Minneapolis, MN",
            city="Minneapolis",
            state="MN",
            platform_ft=70,
            certificate_expires_on="2026-11-30",
            weighmaster_name="R. Lindgren",
            weighmaster_license_no="MN-PW-0142",
            status="ACTIVE",
        ),
        "SCALE-WI-0142": ScaleReference(
            scale_id="SCALE-WI-0142",
            location_label="Destination scale, Madison, WI",
            city="Madison",
            state="WI",
            platform_ft=60,
            certificate_expires_on="2026-05-31",
            weighmaster_name="K. Alvarado",
            weighmaster_license_no="WI-PW-0207",
            status="ACTIVE",
        ),
    }


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned current instant in state.")
    moves: Dict[str, MoveReference] = Field(default_factory=_default_moves, description="Shared move identities.")
    sites: Dict[str, SiteReference] = Field(default_factory=_default_sites, description="Site reference rows.")
    drivers: Dict[str, DriverReference] = Field(default_factory=_default_drivers, description="Driver roster.")
    vehicles: Dict[str, VehicleReference] = Field(default_factory=_default_vehicles, description="Tractor and trailer roster.")
    scales: Dict[str, ScaleReference] = Field(default_factory=_default_scales, description="Certified scale roster.")
    origin_load_reports: Dict[str, OriginLoadReportVersion] = Field(
        default_factory=dict, description="Received load-report versions keyed by '<load_report_id>#<version>'."
    )
    custody_records: Dict[str, PickupCustodyRecord] = Field(default_factory=dict, description="Signed custody rows by custody_id.")
    weighings: Dict[str, CertifiedWeighing] = Field(default_factory=dict, description="Certified weighing rows by weighing_id.")
    weight_tickets: Dict[str, WeightTicketVersion] = Field(
        default_factory=dict, description="Weight-ticket versions keyed by '<weight_ticket_id>#<version>'."
    )
    dispatches: Dict[str, LinehaulDispatchVersion] = Field(
        default_factory=dict, description="Dispatch versions keyed by '<dispatch_id>#<version>'."
    )
    custody_seq: int = Field(default=0, ge=0, description="Last issued custody sequence number.")
    weighing_seq: int = Field(default=0, ge=0, description="Last issued weighing sequence number.")
    weight_ticket_seq: int = Field(default=0, ge=0, description="Last issued weight-ticket sequence number.")
    dispatch_seq: int = Field(default=0, ge=0, description="Last issued dispatch sequence number.")


# --------------------------------------------------------------------------- #
# Authoring policy and invariants
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/origin_load_reports",
        "/custody_records",
        "/weighings",
        "/weight_tickets",
        "/dispatches",
    ],
    "advance": [],
    "protected": [
        "/moves",
        "/sites",
        "/drivers",
        "/vehicles",
        "/scales",
        "/current_time",
        "/custody_seq",
        "/weighing_seq",
        "/weight_ticket_seq",
        "/dispatch_seq",
    ],
    "collections": {
        "/custody_records": {"key": "custody_id", "counter": "/custody_seq", "counter_prefix": "CUS-2026-"},
        "/weighings": {"key": "weighing_id", "counter": "/weighing_seq", "counter_prefix": "WGH-2026-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; path permissions stay with the host."""

    reports = after.get("origin_load_reports") or {}
    custody = after.get("custody_records") or {}
    weighings = after.get("weighings") or {}
    tickets = after.get("weight_tickets") or {}
    dispatches = after.get("dispatches") or {}

    for key, row in reports.items():
        expected = f"{row['load_report_id']}#{row['version']}"
        if key != expected:
            raise ValueError(
                f"origin_load_reports[{key!r}] holds {row['load_report_id']} version {row['version']}; "
                f"store it under the key {expected!r}."
            )

    for key, row in custody.items():
        if row["custody_id"] != key:
            raise ValueError(f"custody_records[{key!r}] holds custody_id {row['custody_id']!r}; the key must equal the custody_id.")
        report = reports.get(f"{row['load_report_id']}#{row['load_report_version']}")
        if report is None:
            raise ValueError(
                f"custody {key} cites load report {row['load_report_id']} version {row['load_report_version']} "
                f"which is absent; import that load-report version first."
            )
        if report["move_id"] != row["move_id"] or report["move_version"] != row["move_version"]:
            raise ValueError(
                f"custody {key} stores move {row['move_id']} v{row['move_version']} but its load report cites "
                f"move {report['move_id']} v{report['move_version']}; copy the load-report values."
            )

    for key, row in weighings.items():
        if row["weighing_id"] != key:
            raise ValueError(f"weighings[{key!r}] holds weighing_id {row['weighing_id']!r}; the key must equal the weighing_id.")
        if row["gross_weight_lb"] <= row["tare_weight_lb"]:
            raise ValueError(
                f"weighing {key} has gross {row['gross_weight_lb']} lb and tare {row['tare_weight_lb']} lb; "
                f"gross must exceed tare."
            )
        if row["net_weight_lb"] != row["gross_weight_lb"] - row["tare_weight_lb"]:
            raise ValueError(
                f"weighing {key} stores net {row['net_weight_lb']} lb; it must equal gross "
                f"{row['gross_weight_lb']} minus tare {row['tare_weight_lb']} = "
                f"{row['gross_weight_lb'] - row['tare_weight_lb']}."
            )
        report = reports.get(f"{row['load_report_id']}#{row['load_report_version']}")
        if report is None:
            raise ValueError(
                f"weighing {key} cites load report {row['load_report_id']} version {row['load_report_version']} "
                f"which is absent; import that load-report version first."
            )
        if report["move_id"] != row["move_id"] or report["move_version"] != row["move_version"]:
            raise ValueError(
                f"weighing {key} stores move {row['move_id']} v{row['move_version']} but its load report cites "
                f"move {report['move_id']} v{report['move_version']}; copy the load-report values."
            )

    for key, row in tickets.items():
        expected = f"{row['weight_ticket_id']}#{row['version']}"
        if key != expected:
            raise ValueError(
                f"weight_tickets[{key!r}] holds {row['weight_ticket_id']} version {row['version']}; "
                f"store it under the key {expected!r}."
            )
        if row["shipment_weight_lb"] != row["gross_vehicle_weight_lb"] - row["tare_weight_lb"]:
            raise ValueError(
                f"weight ticket {key} stores shipment weight {row['shipment_weight_lb']} lb; it must equal gross "
                f"{row['gross_vehicle_weight_lb']} minus tare {row['tare_weight_lb']} = "
                f"{row['gross_vehicle_weight_lb'] - row['tare_weight_lb']}."
            )
        weighing = weighings.get(row["weighing_id"])
        if weighing is None:
            raise ValueError(
                f"weight ticket {key} cites weighing {row['weighing_id']} which is absent; record the weighing first."
            )
        if row["shipment_weight_lb"] != weighing["net_weight_lb"]:
            raise ValueError(
                f"weight ticket {key} stores shipment weight {row['shipment_weight_lb']} lb but weighing "
                f"{row['weighing_id']} has net {weighing['net_weight_lb']} lb; copy the weighed net weight."
            )
        if row["version"] == 1 and row["supersedes_version"] is not None:
            raise ValueError(
                f"weight ticket {key} is version 1 but cites supersedes_version {row['supersedes_version']}; "
                f"a first version cites null."
            )
        if row["version"] > 1 and row["supersedes_version"] != row["version"] - 1:
            raise ValueError(
                f"weight ticket {key} cites supersedes_version {row['supersedes_version']}; "
                f"a correction must cite {row['version'] - 1}."
            )

    for key, row in dispatches.items():
        expected = f"{row['dispatch_id']}#{row['version']}"
        if key != expected:
            raise ValueError(
                f"dispatches[{key!r}] holds {row['dispatch_id']} version {row['version']}; "
                f"store it under the key {expected!r}."
            )
        report = reports.get(f"{row['load_report_id']}#{row['load_report_version']}")
        if report is None:
            raise ValueError(
                f"dispatch {key} cites load report {row['load_report_id']} version {row['load_report_version']} "
                f"which is absent; import that load-report version first."
            )
        if report["move_id"] != row["move_id"] or report["move_version"] != row["move_version"]:
            raise ValueError(
                f"dispatch {key} stores move {row['move_id']} v{row['move_version']} but its load report cites "
                f"move {report['move_id']} v{report['move_version']}; copy the load-report values."
            )
        if row["custody_id"] not in custody:
            raise ValueError(
                f"dispatch {key} cites custody {row['custody_id']} which is absent; record that custody first."
            )
        ticket = tickets.get(f"{row['weight_ticket_id']}#{row['weight_ticket_version']}")
        if ticket is None:
            raise ValueError(
                f"dispatch {key} cites weight ticket {row['weight_ticket_id']} version "
                f"{row['weight_ticket_version']} which is absent; export that ticket version first."
            )
        if ticket["shipment_weight_lb"] != row["shipment_weight_lb"]:
            raise ValueError(
                f"dispatch {key} stores shipment weight {row['shipment_weight_lb']} lb but ticket "
                f"{row['weight_ticket_id']} v{row['weight_ticket_version']} certifies "
                f"{ticket['shipment_weight_lb']} lb; copy the certified weight."
            )
        if row["inventory"] != report["inventory"]:
            raise ValueError(
                f"dispatch {key} carries an inventory that differs from load report {row['load_report_id']} "
                f"version {row['load_report_version']}; copy the load-report inventory exactly."
            )
        if row["version"] == 1 and row["supersedes_version"] is not None:
            raise ValueError(
                f"dispatch {key} is version 1 but cites supersedes_version {row['supersedes_version']}; "
                f"a first version cites null."
            )
        if row["version"] > 1 and row["supersedes_version"] != row["version"] - 1:
            raise ValueError(
                f"dispatch {key} cites supersedes_version {row['supersedes_version']}; "
                f"a later version must cite {row['version'] - 1}."
            )


# --------------------------------------------------------------------------- #
# Validation and serialisation helpers
# --------------------------------------------------------------------------- #


def _req_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_input", f"{field} must be a string; received {type(value).__name__}.", field)
    if not value.strip():
        raise _Refusal("invalid_input", f"{field} must be a non-empty string.", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_input", f"{field} must be an integer; received {type(value).__name__}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_input", f"{field} must be at least {minimum}; received {value}.", field)
    if maximum is not None and value > maximum:
        raise _Refusal("invalid_input", f"{field} must be at most {maximum}; received {value}.", field)
    return value


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_input", f"{field} must be a boolean; received {type(value).__name__}.", field)
    return value


def _req_enum(value, field: str, allowed: tuple, code: str = "invalid_input") -> str:
    if not isinstance(value, str):
        raise _Refusal(code, f"{field} must be one of {', '.join(allowed)}; received {type(value).__name__}.", field)
    if value not in allowed:
        raise _Refusal(code, f"{field} must be one of {', '.join(allowed)}; received {value!r}.", field)
    return value


def _req_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_input",
            f"{field} must be a timezone-aware ISO 8601 instant string; received {type(value).__name__}.",
            field,
        )
    text = value.strip()
    if not text:
        raise _Refusal("invalid_input", f"{field} must be a timezone-aware ISO 8601 instant string.", field)
    normalised = text[:-1] + "+00:00" if text[-1] in ("Z", "z") else text
    try:
        parsed = datetime.fromisoformat(normalised)
    except ValueError:
        raise _Refusal(
            "invalid_input",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-06-23T14:10:00Z; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "invalid_input",
            f"{field} must include a UTC offset (for example 2026-06-23T14:10:00Z); received {value!r}.",
            field,
        )
    return parsed


def _req_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_input", f"{field} must be a date-only string; received {type(value).__name__}.", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal(
            "invalid_input",
            f"{field} must be a date-only value in YYYY-MM-DD form; received {value!r}.",
            field,
        )


def _local_date(instant: datetime) -> date:
    return instant.astimezone(LOCAL_TZ).date()


def _parse_inventory(value) -> List[InventoryItem]:
    if not isinstance(value, list):
        raise _Refusal("invalid_input", "inventory must be an array of item objects.", "inventory")
    items: List[InventoryItem] = []
    seen: List[str] = []
    for index, raw in enumerate(value):
        if not isinstance(raw, dict):
            raise _Refusal("invalid_input", f"inventory[{index}] must be an object.", "inventory")
        item_id = _req_str(raw.get("item_id"), f"inventory[{index}].item_id")
        if item_id in seen:
            raise _Refusal(
                "invalid_input",
                f"inventory[{index}].item_id {item_id!r} is duplicated; every article ID must appear once.",
                "inventory",
            )
        seen.append(item_id)
        description = _req_str(raw.get("description"), f"inventory[{index}].description")
        condition = _req_enum(raw.get("condition"), f"inventory[{index}].condition", ("GOOD", "DAMAGED", "MISSING"))
        pieces = _req_int(raw.get("pieces"), f"inventory[{index}].pieces", minimum=1)
        items.append(InventoryItem(item_id=item_id, description=description, condition=condition, pieces=pieces))
    return items


def _current_load_report(state: MainModel, load_report_id: str) -> Optional[OriginLoadReportVersion]:
    versions = [row for row in state.origin_load_reports.values() if row.load_report_id == load_report_id]
    if not versions:
        return None
    return max(versions, key=lambda row: row.version)


def _current_ticket(state: MainModel, weight_ticket_id: str) -> Optional[WeightTicketVersion]:
    versions = [row for row in state.weight_tickets.values() if row.weight_ticket_id == weight_ticket_id]
    if not versions:
        return None
    return max(versions, key=lambda row: row.version)


def _current_dispatch(state: MainModel, dispatch_id: str) -> Optional[LinehaulDispatchVersion]:
    versions = [row for row in state.dispatches.values() if row.dispatch_id == dispatch_id]
    if not versions:
        return None
    return max(versions, key=lambda row: row.version)


def _active_custody(state: MainModel, load_report_id: str, load_report_version: int) -> Optional[PickupCustodyRecord]:
    for row in state.custody_records.values():
        if (
            row.load_report_id == load_report_id
            and row.load_report_version == load_report_version
            and row.status == "ACTIVE"
        ):
            return row
    return None


def _current_final_tickets(state: MainModel, move_id: str, move_version: int) -> List[WeightTicketVersion]:
    found: List[WeightTicketVersion] = []
    for ticket_id in sorted({row.weight_ticket_id for row in state.weight_tickets.values()}):
        current = _current_ticket(state, ticket_id)
        if current is None:
            continue
        if current.move_id == move_id and current.move_version == move_version and current.status == "FINAL":
            found.append(current)
    return found


def _next_id(state: MainModel, kind: str) -> str:
    if kind == "custody":
        seq = state.custody_seq
        while True:
            seq += 1
            candidate = f"CUS-2026-{seq:04d}"
            if not any(row.custody_id == candidate for row in state.custody_records.values()):
                break
        state.custody_seq = seq
        return candidate
    if kind == "weighing":
        seq = state.weighing_seq
        while True:
            seq += 1
            candidate = f"WGH-2026-{seq:04d}"
            if not any(row.weighing_id == candidate for row in state.weighings.values()):
                break
        state.weighing_seq = seq
        return candidate
    if kind == "weight_ticket":
        seq = state.weight_ticket_seq
        while True:
            seq += 1
            candidate = f"WT-2026-{seq:04d}"
            if not any(row.weight_ticket_id == candidate for row in state.weight_tickets.values()):
                break
        state.weight_ticket_seq = seq
        return candidate
    seq = state.dispatch_seq
    while True:
        seq += 1
        candidate = f"DSP-2026-{seq:04d}"
        if not any(row.dispatch_id == candidate for row in state.dispatches.values()):
            break
    state.dispatch_seq = seq
    return candidate


def _page(rows: List[dict], limit, offset):
    lim = _req_int(limit, "limit", minimum=1, maximum=200)
    off = _req_int(offset, "offset", minimum=0)
    total = len(rows)
    window = rows[off : off + lim]
    next_offset = off + len(window) if off + len(window) < total else None
    return window, total, next_offset


def _wire_load_report(row: OriginLoadReportVersion, current_version: int) -> dict:
    return {
        "load_report_id": row.load_report_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "move_id": row.move_id,
        "move_version": row.move_version,
        "origin_site_id": row.origin_site_id,
        "packed_at": row.packed_at,
        "loaded_at": row.loaded_at,
        "piece_count": row.piece_count,
        "volume_cuft": row.volume_cuft,
        "shipment_weight_lb": row.shipment_weight_lb,
        "inventory": [item.model_dump() for item in row.inventory],
        "status": row.status,
        "received_at": row.received_at,
        "is_current": row.version == current_version,
    }


def _custody_dict(row: PickupCustodyRecord) -> dict:
    return row.model_dump()


def _weighing_dict(row: CertifiedWeighing) -> dict:
    return row.model_dump()


def _wire_weight_ticket(row: WeightTicketVersion) -> dict:
    return {
        "weight_ticket_id": row.weight_ticket_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "move_id": row.move_id,
        "move_version": row.move_version,
        "weighed_at": row.weighed_at,
        "gross_vehicle_weight_lb": row.gross_vehicle_weight_lb,
        "tare_weight_lb": row.tare_weight_lb,
        "shipment_weight_lb": row.shipment_weight_lb,
        "scale_location": row.scale_location,
        "status": row.status,
    }


def _wire_dispatch(row: LinehaulDispatchVersion) -> dict:
    return {
        "dispatch_id": row.dispatch_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "move_id": row.move_id,
        "move_version": row.move_version,
        "load_report_id": row.load_report_id,
        "load_report_version": row.load_report_version,
        "driver_id": row.driver_id,
        "tractor_id": row.tractor_id,
        "trailer_id": row.trailer_id,
        "pickup_at": row.pickup_at,
        "estimated_delivery_date": row.estimated_delivery_date,
        "shipment_weight_lb": row.shipment_weight_lb,
        "weight_ticket_id": row.weight_ticket_id,
        "weight_ticket_version": row.weight_ticket_version,
        "inventory": [item.model_dump() for item in row.inventory],
        "status": row.status,
    }


def _dispatch_authority_valid(state: MainModel, row: LinehaulDispatchVersion) -> bool:
    if row.status == "CANCELLED":
        return False
    report = state.origin_load_reports.get(f"{row.load_report_id}#{row.load_report_version}")
    if report is None or report.status != "FINAL":
        return False
    if any(
        other.load_report_id == row.load_report_id and other.version > row.load_report_version and other.status == "VOID"
        for other in state.origin_load_reports.values()
    ):
        return False
    custody = state.custody_records.get(row.custody_id)
    if custody is None or custody.status != "ACTIVE":
        return False
    if custody.load_report_id != row.load_report_id or custody.load_report_version != row.load_report_version:
        return False
    ticket = state.weight_tickets.get(f"{row.weight_ticket_id}#{row.weight_ticket_version}")
    if ticket is None or ticket.status != "FINAL":
        return False
    if any(
        other.weight_ticket_id == row.weight_ticket_id
        and other.version > row.weight_ticket_version
        and other.status == "VOID"
        for other in state.weight_tickets.values()
    ):
        return False
    weighing = state.weighings.get(ticket.weighing_id)
    if weighing is None or weighing.status != "ACTIVE":
        return False
    return True


def _require_active_driver(state: MainModel, driver_id: str, pickup_at: datetime) -> DriverReference:
    driver = state.drivers.get(driver_id)
    if driver is None:
        raise _Refusal(
            "unknown_reference",
            f"Driver {driver_id!r} is not in the driver roster; use list_reference_data with ref_type DRIVER.",
            "driver_id",
        )
    if driver.status != "ACTIVE":
        raise _Refusal(
            "inactive_reference",
            f"Driver {driver_id} has roster status {driver.status}; assign an ACTIVE driver.",
            "driver_id",
        )
    if _req_date(driver.medical_card_expires_on, "medical_card_expires_on") < _local_date(pickup_at):
        raise _Refusal(
            "inactive_reference",
            f"Driver {driver_id} has a medical card expiring {driver.medical_card_expires_on}, "
            f"before the pickup date {_local_date(pickup_at).isoformat()}.",
            "driver_id",
        )
    return driver


def _require_active_vehicle(state: MainModel, vehicle_id: str, expected: str, field: str) -> VehicleReference:
    vehicle = state.vehicles.get(vehicle_id)
    if vehicle is None:
        raise _Refusal(
            "unknown_reference",
            f"{field} {vehicle_id!r} is not in the fleet roster; use list_reference_data with ref_type VEHICLE.",
            field,
        )
    if vehicle.vehicle_type != expected:
        raise _Refusal(
            "inactive_reference",
            f"{field} {vehicle_id} is a {vehicle.vehicle_type}; assign a {expected} instead.",
            field,
        )
    if vehicle.status != "ACTIVE":
        raise _Refusal(
            "inactive_reference",
            f"{field} {vehicle_id} has fleet status {vehicle.status}; assign ACTIVE equipment.",
            field,
        )
    return vehicle


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class VikingVanLines:
    """Linehaul dispatcher console for the interstate van line."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- imports

    @tool
    def import_origin_load_report(
        self,
        load_report_id: str,
        version: int,
        supersedes_version: Optional[int],
        move_id: str,
        move_version: int,
        origin_site_id: str,
        packed_at: DATETIME_ANNOTATION,
        loaded_at: DATETIME_ANNOTATION,
        piece_count: int,
        volume_cuft: int,
        shipment_weight_lb: int,
        inventory: List[Dict[str, Union[str, int]]],
        status: Literal["FINAL", "VOID"],
    ) -> dict:
        """Import one MillCityMoving origin load-report version verbatim into VikingVanLines.

        A first version carries supersedes_version null; a later version must be higher than the
        current version and must cite that exact current version. A VOID version is a terminal
        withdrawal for the load_report_id and blocks further versions. An exact duplicate or a
        same-version conflict is refused with no write.

        Args:
            load_report_id: Producer business ID, preserved exactly.
            version: Positive integer version; the highest version per load_report_id is current.
            supersedes_version: Null on a first version, otherwise the exact current prior version.
            move_id: Shared move ID that must exist in the move reference rows.
            move_version: Positive move-order version cited by the producer.
            origin_site_id: Origin site code; must equal the referenced move's origin site.
            packed_at: Timezone-aware ISO 8601 instant packing completed.
            loaded_at: Timezone-aware ISO 8601 instant loading completed; at or after packed_at and not after current_time.
            piece_count: Positive integer advisory piece count.
            volume_cuft: Positive integer advisory volume in cubic feet.
            shipment_weight_lb: Positive integer advisory origin weight in pounds.
            inventory: Array of objects with item_id, description, condition (GOOD, DAMAGED or MISSING)
                and positive integer pieces; item_id values must be unique.
            status: FINAL to authorise custody, VOID to withdraw the load report terminally.

        Returns:
            The stored version with every wire field plus received_at and is_current.
        """
        try:
            state = self.config.model_copy(deep=True)
            lr_id = _req_str(load_report_id, "load_report_id")
            ver = _req_int(version, "version", minimum=1)
            sup = None if supersedes_version is None else _req_int(supersedes_version, "supersedes_version", minimum=1)
            st = _req_enum(status, "status", ("FINAL", "VOID"))
            mv = _req_str(move_id, "move_id")
            mver = _req_int(move_version, "move_version", minimum=1)
            site = _req_str(origin_site_id, "origin_site_id")
            packed = _req_instant(packed_at, "packed_at")
            loaded = _req_instant(loaded_at, "loaded_at")
            now = _req_instant(state.current_time, "current_time")
            pieces = _req_int(piece_count, "piece_count", minimum=1)
            volume = _req_int(volume_cuft, "volume_cuft", minimum=1)
            weight = _req_int(shipment_weight_lb, "shipment_weight_lb", minimum=1)
            items = _parse_inventory(inventory)

            move = state.moves.get(mv)
            if move is None:
                raise _Refusal(
                    "unknown_move",
                    f"Move {mv!r} is not in the move reference rows; use list_reference_data with ref_type MOVE.",
                    "move_id",
                )
            if site != move.origin_site_id:
                raise _Refusal(
                    "origin_site_mismatch",
                    f"Move {mv} loads at origin site {move.origin_site_id}; received origin_site_id {site!r}.",
                    "origin_site_id",
                )
            if loaded < packed:
                raise _Refusal(
                    "invalid_timestamp_order",
                    f"loaded_at {loaded_at} is earlier than packed_at {packed_at}; loading cannot precede packing.",
                    "loaded_at",
                )
            if loaded > now:
                raise _Refusal(
                    "invalid_timestamp_order",
                    f"loaded_at {loaded_at} is after current_time {state.current_time}; a completed load cannot be in the future.",
                    "loaded_at",
                )

            existing = [row for row in state.origin_load_reports.values() if row.load_report_id == lr_id]
            if any(row.version == ver for row in existing):
                raise _Refusal(
                    "duplicate_version",
                    f"Load report {lr_id} version {ver} already exists; no write occurred.",
                    "version",
                )
            if existing:
                current = max(existing, key=lambda row: row.version)
                if current.status == "VOID":
                    raise _Refusal(
                        "terminal_record",
                        f"Load report {lr_id} version {current.version} is VOID, which is terminal for {lr_id}; "
                        f"the origin agent must export a new load_report_id.",
                        "load_report_id",
                    )
                if ver <= current.version:
                    raise _Refusal(
                        "stale_version",
                        f"Load report {lr_id} version {ver} is not greater than the current version "
                        f"{current.version}; no write occurred.",
                        "version",
                    )
                if sup != current.version:
                    raise _Refusal(
                        "invalid_supersedes",
                        f"Load report {lr_id} version {ver} must cite supersedes_version {current.version} "
                        f"(the current version); received {sup}.",
                        "supersedes_version",
                    )
            elif sup is not None:
                raise _Refusal(
                    "invalid_supersedes",
                    f"Load report {lr_id} has no stored version, so version {ver} is a first version and must "
                    f"carry supersedes_version null; received {sup}.",
                    "supersedes_version",
                )

            row = OriginLoadReportVersion(
                load_report_id=lr_id,
                version=ver,
                supersedes_version=sup,
                move_id=mv,
                move_version=mver,
                origin_site_id=site,
                packed_at=packed_at,
                loaded_at=loaded_at,
                piece_count=pieces,
                volume_cuft=volume,
                shipment_weight_lb=weight,
                inventory=items,
                status=st,
                received_at=state.current_time,
            )
            state.origin_load_reports[f"{lr_id}#{ver}"] = row
            self.config = state
            return _wire_load_report(row, ver)
        except _Refusal as exc:
            return exc.to_dict()

    @tool
    def list_origin_load_reports(
        self,
        load_report_id: Optional[str] = None,
        move_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received origin load-report versions with every preserved wire value.

        Read-only. Ordering is by load_report_id then version; is_current is true only for the
        highest version of each load_report_id.

        Args:
            load_report_id: Optional exact load-report business ID filter.
            move_id: Optional move ID filter.
            version: Optional exact integer version filter.
            status: Optional FINAL or VOID filter.
            limit: Maximum rows to return; defaults to 50, maximum 200.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            An object with items (wire fields plus received_at and is_current), count of matching rows and
            next_offset, which is null when no further rows remain.
        """
        try:
            state = self.config
            lr_filter = None if load_report_id is None else _req_str(load_report_id, "load_report_id")
            mv_filter = None if move_id is None else _req_str(move_id, "move_id")
            ver_filter = None if version is None else _req_int(version, "version", minimum=1)
            st_filter = None if status is None else _req_enum(status, "status", ("FINAL", "VOID"), code="invalid_filter")

            rows = sorted(state.origin_load_reports.values(), key=lambda row: (row.load_report_id, row.version))
            current: Dict[str, int] = {}
            for row in rows:
                current[row.load_report_id] = max(current.get(row.load_report_id, 0), row.version)

            items = []
            for row in rows:
                if lr_filter is not None and row.load_report_id != lr_filter:
                    continue
                if mv_filter is not None and row.move_id != mv_filter:
                    continue
                if ver_filter is not None and row.version != ver_filter:
                    continue
                if st_filter is not None and row.status != st_filter:
                    continue
                items.append(_wire_load_report(row, current[row.load_report_id]))

            window, count, next_offset = _page(items, limit, offset)
            return {"items": window, "count": count, "next_offset": next_offset}
        except _Refusal as exc:
            return exc.to_dict()

    # ----------------------------------------------------------------- custody

    @tool
    def record_pickup_custody(
        self,
        load_report_id: str,
        load_report_version: int,
        driver_id: str,
        tractor_id: str,
        trailer_id: str,
        signer_name: str,
        signed_at: DATETIME_ANNOTATION,
    ) -> dict:
        """Record the signed origin-load receipt that transfers physical custody to the linehaul carrier.

        Requires the cited load report version to be the current FINAL version, no ACTIVE custody for
        that exact version, and ACTIVE driver, tractor and trailer reference rows. signed_at must be at
        or after the load report's loaded_at and not after current_time. A dispatch or weight ticket
        never creates custody.

        Args:
            load_report_id: Exact load-report business ID from list_origin_load_reports.
            load_report_version: Exact current FINAL load-report version.
            driver_id: ACTIVE driver reference ID from list_reference_data with ref_type DRIVER.
            tractor_id: ACTIVE tractor reference ID from list_reference_data with ref_type VEHICLE.
            trailer_id: ACTIVE trailer reference ID from list_reference_data with ref_type VEHICLE.
            signer_name: Name of the person signing for origin custody.
            signed_at: Timezone-aware ISO 8601 instant of the signature.

        Returns:
            The stored custody record with custody_id, status ACTIVE, signer, equipment and recorded_at.
        """
        try:
            state = self.config.model_copy(deep=True)
            lr_id = _req_str(load_report_id, "load_report_id")
            lr_ver = _req_int(load_report_version, "load_report_version", minimum=1)
            drv = _req_str(driver_id, "driver_id")
            trc = _req_str(tractor_id, "tractor_id")
            trl = _req_str(trailer_id, "trailer_id")
            signer = _req_str(signer_name, "signer_name")
            signed = _req_instant(signed_at, "signed_at")
            now = _req_instant(state.current_time, "current_time")

            report = state.origin_load_reports.get(f"{lr_id}#{lr_ver}")
            if report is None:
                raise _Refusal(
                    "unknown_reference",
                    f"Load report {lr_id} version {lr_ver} has not been imported; import it before recording custody.",
                    "load_report_version",
                )
            current = _current_load_report(state, lr_id)
            if current is None or current.version != lr_ver:
                raise _Refusal(
                    "load_report_not_current",
                    f"Load report {lr_id} version {lr_ver} is not current; the current version is "
                    f"{current.version if current else 'none'}.",
                    "load_report_version",
                )
            if report.status != "FINAL":
                raise _Refusal(
                    "load_report_not_final",
                    f"Load report {lr_id} version {lr_ver} has status {report.status}; only a FINAL version authorises custody.",
                    "load_report_version",
                )
            if _active_custody(state, lr_id, lr_ver) is not None:
                raise _Refusal(
                    "active_custody_exists",
                    f"An ACTIVE custody record already exists for load report {lr_id} version {lr_ver}; "
                    f"void it before signing a replacement.",
                    "load_report_version",
                )
            if state.drivers.get(drv) is None:
                raise _Refusal(
                    "unknown_reference",
                    f"Driver {drv!r} is not in the driver roster; use list_reference_data with ref_type DRIVER.",
                    "driver_id",
                )
            if state.drivers[drv].status != "ACTIVE":
                raise _Refusal(
                    "inactive_reference",
                    f"Driver {drv} has roster status {state.drivers[drv].status}; assign an ACTIVE driver.",
                    "driver_id",
                )
            _require_active_vehicle(state, trc, "TRACTOR", "tractor_id")
            _require_active_vehicle(state, trl, "TRAILER", "trailer_id")

            loaded = _req_instant(report.loaded_at, "loaded_at")
            if signed < loaded:
                raise _Refusal(
                    "invalid_timestamp_order",
                    f"signed_at {signed_at} is earlier than the load report loaded_at {report.loaded_at}; "
                    f"custody cannot precede the completed origin load.",
                    "signed_at",
                )
            if signed > now:
                raise _Refusal(
                    "invalid_timestamp_order",
                    f"signed_at {signed_at} is after current_time {state.current_time}.",
                    "signed_at",
                )

            custody_id = _next_id(state, "custody")
            row = PickupCustodyRecord(
                custody_id=custody_id,
                move_id=report.move_id,
                move_version=report.move_version,
                load_report_id=lr_id,
                load_report_version=lr_ver,
                driver_id=drv,
                tractor_id=trc,
                trailer_id=trl,
                signer_name=signer,
                signed_at=signed_at,
                status="ACTIVE",
                void_reason=None,
                recorded_at=state.current_time,
            )
            state.custody_records[custody_id] = row
            self.config = state
            return _custody_dict(row)
        except _Refusal as exc:
            return exc.to_dict()

    @tool
    def void_pickup_custody(self, custody_id: str, void_reason: str) -> dict:
        """Void an ACTIVE custody signature taken in error while keeping the row readable.

        The row stays in state with status VOID and the stored reason; a replacement ACTIVE custody may
        then be recorded for the same load-report version. Any dispatch citing the voided custody reads
        authority_valid false and must be superseded or cancelled.

        Args:
            custody_id: Custody ID from list_pickup_custody.
            void_reason: Non-empty reason for retiring the signature.

        Returns:
            The updated custody record with status VOID, signer, equipment and stored void_reason.
        """
        try:
            state = self.config.model_copy(deep=True)
            cid = _req_str(custody_id, "custody_id")
            reason = _req_str(void_reason, "void_reason")
            row = state.custody_records.get(cid)
            if row is None:
                raise _Refusal(
                    "not_found",
                    f"Custody {cid!r} does not exist; use list_pickup_custody to find custody IDs.",
                    "custody_id",
                )
            if row.status != "ACTIVE":
                raise _Refusal("invalid_state", "Only an ACTIVE custody record can be voided.", "custody_id")
            row.status = "VOID"
            row.void_reason = reason
            state.custody_records[cid] = row
            self.config = state
            return _custody_dict(row)
        except _Refusal as exc:
            return exc.to_dict()

    @tool
    def list_pickup_custody(
        self,
        custody_id: Optional[str] = None,
        load_report_id: Optional[str] = None,
        move_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List signed custody records with signer, equipment, timestamps and ACTIVE or VOID state.

        Read-only. Ordering is by custody_id.

        Args:
            custody_id: Optional exact custody ID filter.
            load_report_id: Optional load-report ID filter.
            move_id: Optional move ID filter.
            status: Optional ACTIVE or VOID filter.
            limit: Maximum rows to return; defaults to 50, maximum 200.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            An object with items (full custody records), count of matching rows and next_offset, which is
            null when no further rows remain.
        """
        try:
            state = self.config
            cid_filter = None if custody_id is None else _req_str(custody_id, "custody_id")
            lr_filter = None if load_report_id is None else _req_str(load_report_id, "load_report_id")
            mv_filter = None if move_id is None else _req_str(move_id, "move_id")
            st_filter = None if status is None else _req_enum(status, "status", ("ACTIVE", "VOID"), code="invalid_filter")

            rows = sorted(state.custody_records.values(), key=lambda row: row.custody_id)
            items = []
            for row in rows:
                if cid_filter is not None and row.custody_id != cid_filter:
                    continue
                if lr_filter is not None and row.load_report_id != lr_filter:
                    continue
                if mv_filter is not None and row.move_id != mv_filter:
                    continue
                if st_filter is not None and row.status != st_filter:
                    continue
                items.append(_custody_dict(row))

            window, count, next_offset = _page(items, limit, offset)
            return {"items": window, "count": count, "next_offset": next_offset}
        except _Refusal as exc:
            return exc.to_dict()

    # ---------------------------------------------------------------- weighing

    @tool
    def record_certified_weighing(
        self,
        custody_id: str,
        scale_id: str,
        tare_weight_lb: int,
        gross_weight_lb: int,
        weighed_at: DATETIME_ANNOTATION,
        shipper_last_name: str,
        equipment_loaded: bool,
        driver_off_scale: bool,
        fuel_condition: Literal["FULL_AT_EACH_WEIGHING", "NO_FUEL_ADDED_BETWEEN_WEIGHINGS"],
        shipper_observed: bool,
        shipper_waiver_reference: Optional[str] = None,
    ) -> dict:
        """Record certified-scale evidence for an ACTIVE custody record.

        The weighing derives move, load report, tractor and trailer from the custody record and the
        weighmaster name, licence and scale location from the scale reference. The scale must be ACTIVE
        with a certificate valid on the America/Chicago date of weighed_at; gross_weight_lb must exceed
        tare_weight_lb and net_weight_lb is stored as gross minus tare in integer pounds. weighed_at must
        be at or after the custody signature and not after current_time. Either the shipper observed the
        weighing or a non-empty waiver reference is required.

        Args:
            custody_id: ACTIVE custody ID from list_pickup_custody.
            scale_id: ACTIVE certified scale ID from list_reference_data with ref_type SCALE.
            tare_weight_lb: Integer pounds of the configured empty vehicle or trailer.
            gross_weight_lb: Integer pounds of the loaded vehicle; must exceed tare_weight_lb.
            weighed_at: Timezone-aware ISO 8601 instant of the loaded gross weighing.
            shipper_last_name: Shipper last name as it appears on the bill of lading.
            equipment_loaded: Must be true; pads, dollies, hand trucks and ramps were loaded.
            driver_off_scale: Must be true; the driver and other persons were off the vehicle.
            fuel_condition: FULL_AT_EACH_WEIGHING or NO_FUEL_ADDED_BETWEEN_WEIGHINGS.
            shipper_observed: Whether the shipper or paying party observed the weighing.
            shipper_waiver_reference: Required non-empty when shipper_observed is false; null otherwise.

        Returns:
            The stored weighing record with weighing_id, derived net_weight_lb, weighmaster signature,
            vehicle, attestations and recorded_at.
        """
        try:
            state = self.config.model_copy(deep=True)
            cid = _req_str(custody_id, "custody_id")
            sid = _req_str(scale_id, "scale_id")
            tare = _req_int(tare_weight_lb, "tare_weight_lb", minimum=0)
            gross = _req_int(gross_weight_lb, "gross_weight_lb", minimum=0)
            weighed = _req_instant(weighed_at, "weighed_at")
            shipper = _req_str(shipper_last_name, "shipper_last_name")
            equipped = _req_bool(equipment_loaded, "equipment_loaded")
            driver_off = _req_bool(driver_off_scale, "driver_off_scale")
            fuel = _req_enum(
                fuel_condition,
                "fuel_condition",
                ("FULL_AT_EACH_WEIGHING", "NO_FUEL_ADDED_BETWEEN_WEIGHINGS"),
            )
            observed = _req_bool(shipper_observed, "shipper_observed")
            waiver = None
            if shipper_waiver_reference is not None:
                waiver = _req_str(shipper_waiver_reference, "shipper_waiver_reference")
            now = _req_instant(state.current_time, "current_time")

            custody = state.custody_records.get(cid)
            if custody is None:
                raise _Refusal(
                    "not_found",
                    f"Custody {cid!r} does not exist; use list_pickup_custody to find custody IDs.",
                    "custody_id",
                )
            if custody.status != "ACTIVE":
                raise _Refusal(
                    "invalid_state",
                    f"Custody {cid} is {custody.status}; weighing requires an ACTIVE custody record.",
                    "custody_id",
                )
            scale = state.scales.get(sid)
            if scale is None:
                raise _Refusal(
                    "unknown_reference",
                    f"Scale {sid!r} is not in the certified scale roster; use list_reference_data with ref_type SCALE.",
                    "scale_id",
                )
            if scale.status != "ACTIVE":
                raise _Refusal(
                    "inactive_reference",
                    f"Scale {sid} has status {scale.status}; weighing requires an ACTIVE certified scale.",
                    "scale_id",
                )
            if _req_date(scale.certificate_expires_on, "certificate_expires_on") < _local_date(weighed):
                raise _Refusal(
                    "expired_scale_certificate",
                    f"Scale {sid} was not certified on the America/Chicago date of the requested weighing "
                    f"{_local_date(weighed).isoformat()}; its certificate expired {scale.certificate_expires_on}.",
                    "scale_id",
                )
            if not equipped:
                raise _Refusal(
                    "invalid_attestation",
                    "equipment_loaded must be true: pads, dollies, hand trucks and ramps must be loaded for both weighings.",
                    "equipment_loaded",
                )
            if not driver_off:
                raise _Refusal(
                    "invalid_attestation",
                    "driver_off_scale must be true: the driver and other persons must be off the vehicle during weighing.",
                    "driver_off_scale",
                )
            if not observed and waiver is None:
                raise _Refusal(
                    "shipper_waiver_required",
                    "shipper_observed is false, so a non-empty shipper_waiver_reference is required.",
                    "shipper_waiver_reference",
                )
            if observed and waiver is not None:
                raise _Refusal(
                    "invalid_input",
                    "shipper_waiver_reference must be null when the shipper observed the weighing.",
                    "shipper_waiver_reference",
                )
            if gross <= tare:
                raise _Refusal(
                    "invalid_weight",
                    f"gross_weight_lb {gross} must exceed tare_weight_lb {tare} for a positive net shipment weight.",
                    "gross_weight_lb",
                )
            signed = _req_instant(custody.signed_at, "signed_at")
            if weighed < signed:
                raise _Refusal(
                    "invalid_timestamp_order",
                    f"weighed_at {weighed_at} is earlier than the custody signature {custody.signed_at}; "
                    f"the certified weighing follows signed origin pickup.",
                    "weighed_at",
                )
            if weighed > now:
                raise _Refusal(
                    "invalid_timestamp_order",
                    f"weighed_at {weighed_at} is after current_time {state.current_time}.",
                    "weighed_at",
                )

            weighing_id = _next_id(state, "weighing")
            row = CertifiedWeighing(
                weighing_id=weighing_id,
                move_id=custody.move_id,
                move_version=custody.move_version,
                load_report_id=custody.load_report_id,
                load_report_version=custody.load_report_version,
                method="ORIGIN_WEIGH",
                tare_weight_lb=tare,
                gross_weight_lb=gross,
                net_weight_lb=gross - tare,
                scale_id=sid,
                weighed_at=weighed_at,
                weighmaster_name=scale.weighmaster_name,
                weighmaster_license_no=scale.weighmaster_license_no,
                tractor_id=custody.tractor_id,
                trailer_id=custody.trailer_id,
                shipper_last_name=shipper,
                equipment_loaded=equipped,
                driver_off_scale=driver_off,
                fuel_condition=fuel,
                shipper_observed=observed,
                shipper_waiver_reference=waiver,
                status="ACTIVE",
                void_reason=None,
                recorded_at=state.current_time,
            )
            state.weighings[weighing_id] = row
            self.config = state
            return _weighing_dict(row)
        except _Refusal as exc:
            return exc.to_dict()

    @tool
    def void_certified_weighing(self, weighing_id: str, void_reason: str) -> dict:
        """Void an ACTIVE weighing taken in error while keeping the reading readable.

        Weight tickets citing the voided weighing read source_weighing_status VOID and any dispatch
        relying on them reads authority_valid false; a replacement determination needs a fresh ACTIVE
        weighing and a new weight-ticket ID after a VOID ticket.

        Args:
            weighing_id: Weighing ID from list_certified_weighings.
            void_reason: Non-empty reason for retiring the reading.

        Returns:
            The updated weighing record with status VOID, derived net_weight_lb and stored void_reason.
        """
        try:
            state = self.config.model_copy(deep=True)
            wid = _req_str(weighing_id, "weighing_id")
            reason = _req_str(void_reason, "void_reason")
            row = state.weighings.get(wid)
            if row is None:
                raise _Refusal(
                    "not_found",
                    f"Weighing {wid!r} does not exist; use list_certified_weighings to find weighing IDs.",
                    "weighing_id",
                )
            if row.status != "ACTIVE":
                raise _Refusal("invalid_state", "Only an ACTIVE weighing can be voided.", "weighing_id")
            row.status = "VOID"
            row.void_reason = reason
            state.weighings[wid] = row
            self.config = state
            return _weighing_dict(row)
        except _Refusal as exc:
            return exc.to_dict()

    @tool
    def list_certified_weighings(
        self,
        weighing_id: Optional[str] = None,
        move_id: Optional[str] = None,
        load_report_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List certified weighing evidence with derived net weight and the statutory attestations.

        Read-only. Ordering is by weighing_id.

        Args:
            weighing_id: Optional exact weighing ID filter.
            move_id: Optional move ID filter.
            load_report_id: Optional load-report ID filter.
            status: Optional ACTIVE or VOID filter.
            limit: Maximum rows to return; defaults to 50, maximum 200.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            An object with items (full weighing records including net_weight_lb), count of matching rows
            and next_offset, which is null when no further rows remain.
        """
        try:
            state = self.config
            wid_filter = None if weighing_id is None else _req_str(weighing_id, "weighing_id")
            mv_filter = None if move_id is None else _req_str(move_id, "move_id")
            lr_filter = None if load_report_id is None else _req_str(load_report_id, "load_report_id")
            st_filter = None if status is None else _req_enum(status, "status", ("ACTIVE", "VOID"), code="invalid_filter")

            rows = sorted(state.weighings.values(), key=lambda row: row.weighing_id)
            items = []
            for row in rows:
                if wid_filter is not None and row.weighing_id != wid_filter:
                    continue
                if mv_filter is not None and row.move_id != mv_filter:
                    continue
                if lr_filter is not None and row.load_report_id != lr_filter:
                    continue
                if st_filter is not None and row.status != st_filter:
                    continue
                items.append(_weighing_dict(row))

            window, count, next_offset = _page(items, limit, offset)
            return {"items": window, "count": count, "next_offset": next_offset}
        except _Refusal as exc:
            return exc.to_dict()

    # ----------------------------------------------------------- weight tickets

    @tool
    def export_weight_ticket(
        self,
        status: Literal["FINAL", "VOID"],
        weighing_id: Optional[str] = None,
        weight_ticket_id: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Export a versioned certified weight ticket to RelocationDesk in the shared wire shape.

        For status FINAL the weighing must be ACTIVE on a current FINAL load report with ACTIVE custody.
        Omit weight_ticket_id to start a new ticket, which is refused while a current FINAL ticket already
        exists for the same move and move version; supply weight_ticket_id to issue the next version from
        a fresh weighing. For status VOID supply weight_ticket_id and void_reason and omit weighing_id:
        the VOID version copies the prior wire values and is terminal for that weight_ticket_id, so a
        replacement determination needs a new weight_ticket_id from a fresh ACTIVE weighing.

        Args:
            status: FINAL to issue a certified determination, VOID to withdraw the current FINAL ticket.
            weighing_id: ACTIVE weighing ID from list_certified_weighings; required for FINAL, forbidden for VOID.
            weight_ticket_id: Existing ticket ID from list_weight_tickets; required for VOID, optional for a FINAL correction.
            void_reason: Reason for a VOID withdrawal; stored locally and returned by list_weight_tickets.

        Returns:
            The wire object with weight_ticket_id, version, supersedes_version, move_id, move_version,
            weighed_at, gross and tare and shipment weights, scale_location and status; local weighmaster
            and vehicle links stay on list_weight_tickets.
        """
        try:
            state = self.config.model_copy(deep=True)
            st = _req_enum(status, "status", ("FINAL", "VOID"))
            wid = None if weighing_id is None else _req_str(weighing_id, "weighing_id")
            tid = None if weight_ticket_id is None else _req_str(weight_ticket_id, "weight_ticket_id")
            reason = None if void_reason is None else _req_str(void_reason, "void_reason")

            if st == "FINAL":
                if wid is None:
                    raise _Refusal(
                        "missing_parameter",
                        "weighing_id is required when exporting a FINAL weight ticket.",
                        "weighing_id",
                    )
                weighing = state.weighings.get(wid)
                if weighing is None:
                    raise _Refusal(
                        "not_found",
                        f"Weighing {wid!r} does not exist; use list_certified_weighings to find weighing IDs.",
                        "weighing_id",
                    )
                if weighing.status != "ACTIVE":
                    raise _Refusal(
                        "invalid_state",
                        f"A FINAL weight ticket cannot be exported from a {weighing.status} weighing.",
                        "weighing_id",
                    )
                report = state.origin_load_reports.get(
                    f"{weighing.load_report_id}#{weighing.load_report_version}"
                )
                if report is None:
                    raise _Refusal(
                        "load_report_not_current",
                        f"Weighing {wid} cites load report {weighing.load_report_id} version "
                        f"{weighing.load_report_version}, which is not stored.",
                        "weighing_id",
                    )
                current_report = _current_load_report(state, weighing.load_report_id)
                if current_report is None or current_report.version != weighing.load_report_version:
                    raise _Refusal(
                        "load_report_not_current",
                        f"Weighing {wid} cites load report {weighing.load_report_id} version "
                        f"{weighing.load_report_version}; the current version is "
                        f"{current_report.version if current_report else 'none'}.",
                        "weighing_id",
                    )
                if report.status != "FINAL":
                    raise _Refusal(
                        "load_report_not_final",
                        f"Weighing {wid} cites load report {weighing.load_report_id} version "
                        f"{weighing.load_report_version} with status {report.status}; only FINAL evidence is certifiable.",
                        "weighing_id",
                    )
                custody = _active_custody(state, weighing.load_report_id, weighing.load_report_version)
                if custody is None:
                    raise _Refusal(
                        "custody_missing",
                        f"Weighing {wid} has no ACTIVE custody for load report {weighing.load_report_id} "
                        f"version {weighing.load_report_version}; record custody before certifying the weight.",
                        "weighing_id",
                    )
                scale = state.scales.get(weighing.scale_id)
                if scale is None:
                    raise _Refusal(
                        "unknown_reference",
                        f"Weighing {wid} cites scale {weighing.scale_id!r}, which is not in the roster.",
                        "weighing_id",
                    )

                if tid is None:
                    if _current_final_tickets(state, weighing.move_id, weighing.move_version):
                        raise _Refusal(
                            "ambiguous_weight_ticket",
                            f"A current FINAL weight ticket already exists for move {weighing.move_id} "
                            f"version {weighing.move_version}; supply weight_ticket_id to correct it, or void it first.",
                            "weight_ticket_id",
                        )
                    if any(row.weighing_id == wid for row in state.weight_tickets.values()):
                        raise _Refusal(
                            "invalid_state",
                            f"Weighing {wid} is already cited by an existing weight ticket; record a fresh weighing.",
                            "weighing_id",
                        )
                    ticket_id = _next_id(state, "weight_ticket")
                    version = 1
                    supersedes = None
                else:
                    current = _current_ticket(state, tid)
                    if current is None:
                        raise _Refusal(
                            "not_found",
                            f"Weight ticket {tid!r} does not exist; omit weight_ticket_id to start a new ticket.",
                            "weight_ticket_id",
                        )
                    if current.status == "VOID":
                        raise _Refusal(
                            "terminal_record",
                            f"Weight ticket {tid} version {current.version} is VOID, which is terminal for {tid}; "
                            f"a replacement determination needs a new weight_ticket_id.",
                            "weight_ticket_id",
                        )
                    if current.move_id != weighing.move_id or current.move_version != weighing.move_version:
                        raise _Refusal(
                            "authority_chain_incomplete",
                            f"Ticket {tid} covers move {current.move_id} v{current.move_version} but weighing {wid} "
                            f"covers move {weighing.move_id} v{weighing.move_version}.",
                            "weight_ticket_id",
                        )
                    versions = [row for row in state.weight_tickets.values() if row.weight_ticket_id == tid]
                    if any(row.weighing_id == wid for row in versions):
                        raise _Refusal(
                            "invalid_state",
                            f"Weighing {wid} is already cited by ticket {tid}; a correction needs a fresh ACTIVE weighing.",
                            "weighing_id",
                        )
                    ticket_id = tid
                    version = current.version + 1
                    supersedes = current.version

                row = WeightTicketVersion(
                    weight_ticket_id=ticket_id,
                    version=version,
                    supersedes_version=supersedes,
                    move_id=weighing.move_id,
                    move_version=weighing.move_version,
                    weighed_at=weighing.weighed_at,
                    gross_vehicle_weight_lb=weighing.gross_weight_lb,
                    tare_weight_lb=weighing.tare_weight_lb,
                    shipment_weight_lb=weighing.net_weight_lb,
                    scale_location=scale.location_label,
                    status="FINAL",
                    weighing_id=weighing.weighing_id,
                    weighmaster_name=weighing.weighmaster_name,
                    weighmaster_license_no=weighing.weighmaster_license_no,
                    tractor_id=weighing.tractor_id,
                    trailer_id=weighing.trailer_id,
                    exported_at=state.current_time,
                    void_reason=None,
                )
                state.weight_tickets[f"{ticket_id}#{version}"] = row
                self.config = state
                return _wire_weight_ticket(row)

            if wid is not None:
                raise _Refusal(
                    "invalid_input",
                    "weighing_id must be omitted when withdrawing a weight ticket with status VOID.",
                    "weighing_id",
                )
            if tid is None:
                raise _Refusal(
                    "missing_parameter",
                    "weight_ticket_id is required when withdrawing a weight ticket.",
                    "weight_ticket_id",
                )
            if reason is None:
                raise _Refusal(
                    "missing_parameter",
                    "void_reason is required when withdrawing a weight ticket.",
                    "void_reason",
                )
            current = _current_ticket(state, tid)
            if current is None:
                raise _Refusal(
                    "not_found",
                    f"Weight ticket {tid!r} does not exist; use list_weight_tickets to find ticket IDs.",
                    "weight_ticket_id",
                )
            if current.status == "VOID":
                raise _Refusal(
                    "terminal_record",
                    f"Weight ticket {tid} version {current.version} is already VOID; a VOID ticket cannot be versioned again.",
                    "weight_ticket_id",
                )
            row = WeightTicketVersion(
                weight_ticket_id=tid,
                version=current.version + 1,
                supersedes_version=current.version,
                move_id=current.move_id,
                move_version=current.move_version,
                weighed_at=current.weighed_at,
                gross_vehicle_weight_lb=current.gross_vehicle_weight_lb,
                tare_weight_lb=current.tare_weight_lb,
                shipment_weight_lb=current.shipment_weight_lb,
                scale_location=current.scale_location,
                status="VOID",
                weighing_id=current.weighing_id,
                weighmaster_name=current.weighmaster_name,
                weighmaster_license_no=current.weighmaster_license_no,
                tractor_id=current.tractor_id,
                trailer_id=current.trailer_id,
                exported_at=state.current_time,
                void_reason=reason,
            )
            state.weight_tickets[f"{tid}#{row.version}"] = row
            self.config = state
            return _wire_weight_ticket(row)
        except _Refusal as exc:
            return exc.to_dict()

    @tool
    def list_weight_tickets(
        self,
        weight_ticket_id: Optional[str] = None,
        move_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List weight-ticket versions with every wire value plus local weighmaster and vehicle detail.

        Read-only. Ordering is by weight_ticket_id then version; is_current is true only for the highest
        version of each ticket.

        Args:
            weight_ticket_id: Optional exact weight-ticket ID filter.
            move_id: Optional move ID filter.
            version: Optional exact integer version filter.
            status: Optional FINAL or VOID filter.
            limit: Maximum rows to return; defaults to 50, maximum 200.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            An object with items (wire fields plus weighing_id, weighmaster, vehicle, exported_at,
            void_reason, is_current and source_weighing_status), count of matching rows and next_offset,
            which is null when no further rows remain.
        """
        try:
            state = self.config
            tid_filter = None if weight_ticket_id is None else _req_str(weight_ticket_id, "weight_ticket_id")
            mv_filter = None if move_id is None else _req_str(move_id, "move_id")
            ver_filter = None if version is None else _req_int(version, "version", minimum=1)
            st_filter = None if status is None else _req_enum(status, "status", ("FINAL", "VOID"), code="invalid_filter")

            rows = sorted(state.weight_tickets.values(), key=lambda row: (row.weight_ticket_id, row.version))
            current: Dict[str, int] = {}
            for row in rows:
                current[row.weight_ticket_id] = max(current.get(row.weight_ticket_id, 0), row.version)

            items = []
            for row in rows:
                if tid_filter is not None and row.weight_ticket_id != tid_filter:
                    continue
                if mv_filter is not None and row.move_id != mv_filter:
                    continue
                if ver_filter is not None and row.version != ver_filter:
                    continue
                if st_filter is not None and row.status != st_filter:
                    continue
                weighing = state.weighings.get(row.weighing_id)
                payload = _wire_weight_ticket(row)
                payload.update(
                    {
                        "weighing_id": row.weighing_id,
                        "weighmaster_name": row.weighmaster_name,
                        "weighmaster_license_no": row.weighmaster_license_no,
                        "tractor_id": row.tractor_id,
                        "trailer_id": row.trailer_id,
                        "exported_at": row.exported_at,
                        "void_reason": row.void_reason,
                        "is_current": row.version == current[row.weight_ticket_id],
                        "source_weighing_status": weighing.status if weighing is not None else None,
                    }
                )
                items.append(payload)

            window, count, next_offset = _page(items, limit, offset)
            return {"items": window, "count": count, "next_offset": next_offset}
        except _Refusal as exc:
            return exc.to_dict()

    # ---------------------------------------------------------------- dispatch

    @tool
    def export_linehaul_dispatch(
        self,
        load_report_id: str,
        load_report_version: int,
        driver_id: str,
        tractor_id: str,
        trailer_id: str,
        pickup_at: DATETIME_ANNOTATION,
        estimated_delivery_date: DATE_ANNOTATION,
        status: Literal["DISPATCHED", "IN_TRANSIT", "CANCELLED"],
        dispatch_id: Optional[str] = None,
        cancel_reason: Optional[str] = None,
    ) -> dict:
        """Export a versioned linehaul dispatch to CapitolMoving in the shared wire shape.

        Omit dispatch_id for the first version, which must have status DISPATCHED. A non-CANCELLED
        export requires the cited load_report_version to be current FINAL, an ACTIVE custody for that
        exact version, exactly one current FINAL weight ticket for the same move and move version with an
        ACTIVE source weighing, ACTIVE driver, tractor and trailer rows, a driver medical card valid on
        the pickup date, and loaded_at <= signed custody <= weighed_at <= pickup_at <= current_time.
        The shipment weight, ticket citation and inventory are derived, never accepted from the caller.
        A later version must cite the current dispatch: from DISPATCHED it may issue DISPATCHED,
        IN_TRANSIT or CANCELLED; from IN_TRANSIT only CANCELLED with a reason. CANCELLED is terminal and a
        re-dispatch needs a new dispatch_id. A dispatch never proves delivery.

        Args:
            load_report_id: Exact load-report business ID to cite.
            load_report_version: Exact load-report version to cite; must be current FINAL for a live haul.
            driver_id: ACTIVE driver reference ID from list_reference_data with ref_type DRIVER.
            tractor_id: ACTIVE tractor reference ID from list_reference_data with ref_type VEHICLE.
            trailer_id: ACTIVE trailer reference ID from list_reference_data with ref_type VEHICLE.
            pickup_at: Timezone-aware ISO 8601 instant the loaded vehicle left origin.
            estimated_delivery_date: Date-only YYYY-MM-DD estimated delivery date in America/Chicago.
            status: DISPATCHED, IN_TRANSIT or CANCELLED; a first version must be DISPATCHED.
            dispatch_id: Existing dispatch ID from list_linehaul_dispatches; omit for a first version.
            cancel_reason: Required when status is CANCELLED; stored locally and returned by list_linehaul_dispatches.

        Returns:
            The wire object with dispatch_id, version, supersedes_version, move and load-report citations,
            driver and equipment, pickup_at, estimated_delivery_date, certified shipment_weight_lb, the
            cited weight ticket, the carried inventory and status.
        """
        try:
            state = self.config.model_copy(deep=True)
            lr_id = _req_str(load_report_id, "load_report_id")
            lr_ver = _req_int(load_report_version, "load_report_version", minimum=1)
            drv = _req_str(driver_id, "driver_id")
            trc = _req_str(tractor_id, "tractor_id")
            trl = _req_str(trailer_id, "trailer_id")
            pickup = _req_instant(pickup_at, "pickup_at")
            edd = _req_date(estimated_delivery_date, "estimated_delivery_date")
            st = _req_enum(status, "status", ("DISPATCHED", "IN_TRANSIT", "CANCELLED"))
            did = None if dispatch_id is None else _req_str(dispatch_id, "dispatch_id")
            reason = None if cancel_reason is None else _req_str(cancel_reason, "cancel_reason")
            now = _req_instant(state.current_time, "current_time")

            report = state.origin_load_reports.get(f"{lr_id}#{lr_ver}")
            if report is None:
                raise _Refusal(
                    "authority_chain_incomplete",
                    f"Load report {lr_id} version {lr_ver} has not been imported; import it before dispatching.",
                    "load_report_version",
                )

            version_no = 1
            supersedes = None
            if did is None:
                if st != "DISPATCHED":
                    raise _Refusal(
                        "invalid_state",
                        f"A first dispatch version must have status DISPATCHED; received {st}.",
                        "status",
                    )
                for other_id in sorted({row.dispatch_id for row in state.dispatches.values()}):
                    other = _current_dispatch(state, other_id)
                    if other is None or other.status == "CANCELLED":
                        continue
                    if other.move_id == report.move_id and other.move_version == report.move_version:
                        raise _Refusal(
                            "invalid_state",
                            f"Dispatch {other.dispatch_id} version {other.version} is already {other.status} for "
                            f"move {report.move_id} version {report.move_version}; correct or cancel it, or use a "
                            f"new dispatch after cancellation.",
                            "dispatch_id",
                        )
            else:
                current = _current_dispatch(state, did)
                if current is None:
                    raise _Refusal(
                        "not_found",
                        f"Dispatch {did!r} does not exist; omit dispatch_id to start a new dispatch.",
                        "dispatch_id",
                    )
                if current.status == "CANCELLED":
                    raise _Refusal(
                        "terminal_record",
                        f"Dispatch {did} version {current.version} is CANCELLED, which is terminal for {did}; "
                        f"a re-dispatch needs a new dispatch_id.",
                        "dispatch_id",
                    )
                if current.status == "IN_TRANSIT" and st != "CANCELLED":
                    raise _Refusal(
                        "invalid_state",
                        f"Dispatch {did} version {current.version} is IN_TRANSIT; the only further version is CANCELLED.",
                        "status",
                    )
                if current.move_id != report.move_id:
                    raise _Refusal(
                        "authority_chain_incomplete",
                        f"Dispatch {did} covers move {current.move_id} but load report {lr_id} version {lr_ver} "
                        f"covers move {report.move_id}; a new version must cite the same move.",
                        "load_report_id",
                    )
                version_no = current.version + 1
                supersedes = current.version

            if st == "CANCELLED":
                if reason is None:
                    raise _Refusal(
                        "missing_parameter",
                        "cancel_reason is required when canceling a dispatch.",
                        "cancel_reason",
                    )
                if state.drivers.get(drv) is None:
                    raise _Refusal(
                        "unknown_reference",
                        f"Driver {drv!r} is not in the driver roster; use list_reference_data with ref_type DRIVER.",
                        "driver_id",
                    )
                if state.vehicles.get(trc) is None or state.vehicles[trc].vehicle_type != "TRACTOR":
                    raise _Refusal(
                        "unknown_reference",
                        f"tractor_id {trc!r} is not a tractor in the fleet roster.",
                        "tractor_id",
                    )
                if state.vehicles.get(trl) is None or state.vehicles[trl].vehicle_type != "TRAILER":
                    raise _Refusal(
                        "unknown_reference",
                        f"trailer_id {trl!r} is not a trailer in the fleet roster.",
                        "trailer_id",
                    )
                prior = _current_dispatch(state, did) if did is not None else None
                if prior is None:
                    raise _Refusal(
                        "authority_chain_incomplete",
                        "A cancellation must cite an existing dispatch version; omit nothing else.",
                        "dispatch_id",
                    )
                ticket_id = prior.weight_ticket_id
                ticket_version = prior.weight_ticket_version
                shipment_weight = prior.shipment_weight_lb
                weighing_id = prior.weighing_id
                custody_id = prior.custody_id
                inventory = [item.model_copy(deep=True) for item in report.inventory]
            else:
                if report.status != "FINAL":
                    raise _Refusal(
                        "authority_chain_incomplete",
                        f"Load report {lr_id} version {lr_ver} has status {report.status}; a voided load report authorises no haul.",
                        "load_report_version",
                    )
                current_report = _current_load_report(state, lr_id)
                if current_report is None or current_report.version != lr_ver:
                    raise _Refusal(
                        "authority_chain_incomplete",
                        f"Load report {lr_id} version {lr_ver} is not current; the current version is "
                        f"{current_report.version if current_report else 'none'}.",
                        "load_report_version",
                    )
                custody = _active_custody(state, lr_id, lr_ver)
                if custody is None:
                    raise _Refusal(
                        "authority_chain_incomplete",
                        f"No ACTIVE signed custody exists for load report {lr_id} version {lr_ver}; record custody first.",
                        "load_report_version",
                    )
                tickets = _current_final_tickets(state, report.move_id, report.move_version)
                if len(tickets) != 1:
                    raise _Refusal(
                        "authority_chain_incomplete",
                        f"Move {report.move_id} version {report.move_version} has {len(tickets)} current FINAL weight "
                        f"tickets; exactly one certified ticket is required to authorise the haul.",
                        "load_report_version",
                    )
                ticket = tickets[0]
                weighing = state.weighings.get(ticket.weighing_id)
                if weighing is None or weighing.status != "ACTIVE":
                    raise _Refusal(
                        "authority_chain_incomplete",
                        f"Weight ticket {ticket.weight_ticket_id} version {ticket.version} cites weighing "
                        f"{ticket.weighing_id}, which is not ACTIVE; certify a fresh weight ticket.",
                        "load_report_version",
                    )
                _require_active_driver(state, drv, pickup)
                _require_active_vehicle(state, trc, "TRACTOR", "tractor_id")
                _require_active_vehicle(state, trl, "TRAILER", "trailer_id")

                loaded = _req_instant(report.loaded_at, "loaded_at")
                signed = _req_instant(custody.signed_at, "signed_at")
                weighed = _req_instant(weighing.weighed_at, "weighed_at")
                if pickup < loaded:
                    raise _Refusal(
                        "invalid_timestamp_order",
                        f"pickup_at {pickup_at} is earlier than load report loaded_at {report.loaded_at}.",
                        "pickup_at",
                    )
                if pickup < signed:
                    raise _Refusal(
                        "invalid_timestamp_order",
                        f"pickup_at {pickup_at} is earlier than the custody signature {custody.signed_at}.",
                        "pickup_at",
                    )
                if pickup < weighed:
                    raise _Refusal(
                        "invalid_timestamp_order",
                        f"pickup_at {pickup_at} is earlier than the certified weighing {weighing.weighed_at}.",
                        "pickup_at",
                    )
                if pickup > now:
                    raise _Refusal(
                        "invalid_timestamp_order",
                        f"pickup_at {pickup_at} is after current_time {state.current_time}.",
                        "pickup_at",
                    )
                if edd < _local_date(pickup):
                    raise _Refusal(
                        "invalid_estimated_delivery_date",
                        f"estimated_delivery_date {estimated_delivery_date} is before the America/Chicago pickup "
                        f"date {_local_date(pickup).isoformat()}.",
                        "estimated_delivery_date",
                    )
                ticket_id = ticket.weight_ticket_id
                ticket_version = ticket.version
                shipment_weight = ticket.shipment_weight_lb
                weighing_id = ticket.weighing_id
                custody_id = custody.custody_id
                inventory = [item.model_copy(deep=True) for item in report.inventory]

            dispatch_id_final = did if did is not None else _next_id(state, "dispatch")
            row = LinehaulDispatchVersion(
                dispatch_id=dispatch_id_final,
                version=version_no,
                supersedes_version=supersedes,
                move_id=report.move_id,
                move_version=report.move_version,
                load_report_id=lr_id,
                load_report_version=lr_ver,
                driver_id=drv,
                tractor_id=trc,
                trailer_id=trl,
                pickup_at=pickup_at,
                estimated_delivery_date=estimated_delivery_date.strip(),
                shipment_weight_lb=shipment_weight,
                weight_ticket_id=ticket_id,
                weight_ticket_version=ticket_version,
                inventory=inventory,
                status=st,
                custody_id=custody_id,
                weighing_id=weighing_id,
                exported_at=state.current_time,
                cancel_reason=reason if st == "CANCELLED" else None,
            )
            state.dispatches[f"{dispatch_id_final}#{version_no}"] = row
            self.config = state
            return _wire_dispatch(row)
        except _Refusal as exc:
            return exc.to_dict()

    @tool
    def list_linehaul_dispatches(
        self,
        dispatch_id: Optional[str] = None,
        move_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List dispatch versions with wire values, local audit links and computed authority validity.

        Read-only. Ordering is by dispatch_id then version; is_current is true only for the highest
        version of each dispatch. authority_valid is true only for a non-CANCELLED version whose cited
        load-report version is FINAL with no later VOID, whose linked custody is ACTIVE for that exact
        version, and whose cited weight-ticket version is FINAL with an ACTIVE source weighing and no
        later VOID.

        Args:
            dispatch_id: Optional exact dispatch ID filter.
            move_id: Optional move ID filter.
            version: Optional exact integer version filter.
            status: Optional DISPATCHED, IN_TRANSIT or CANCELLED filter.
            limit: Maximum rows to return; defaults to 50, maximum 200.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            An object with items (wire fields plus custody_id, weighing_id, exported_at, cancel_reason,
            is_current and authority_valid), count of matching rows and next_offset, which is null when no
            further rows remain.
        """
        try:
            state = self.config
            did_filter = None if dispatch_id is None else _req_str(dispatch_id, "dispatch_id")
            mv_filter = None if move_id is None else _req_str(move_id, "move_id")
            ver_filter = None if version is None else _req_int(version, "version", minimum=1)
            st_filter = None if status is None else _req_enum(
                status, "status", ("DISPATCHED", "IN_TRANSIT", "CANCELLED"), code="invalid_filter"
            )

            rows = sorted(state.dispatches.values(), key=lambda row: (row.dispatch_id, row.version))
            current: Dict[str, int] = {}
            for row in rows:
                current[row.dispatch_id] = max(current.get(row.dispatch_id, 0), row.version)

            items = []
            for row in rows:
                if did_filter is not None and row.dispatch_id != did_filter:
                    continue
                if mv_filter is not None and row.move_id != mv_filter:
                    continue
                if ver_filter is not None and row.version != ver_filter:
                    continue
                if st_filter is not None and row.status != st_filter:
                    continue
                payload = _wire_dispatch(row)
                payload.update(
                    {
                        "custody_id": row.custody_id,
                        "weighing_id": row.weighing_id,
                        "exported_at": row.exported_at,
                        "cancel_reason": row.cancel_reason,
                        "is_current": row.version == current[row.dispatch_id],
                        "authority_valid": _dispatch_authority_valid(state, row),
                    }
                )
                items.append(payload)

            window, count, next_offset = _page(items, limit, offset)
            return {"items": window, "count": count, "next_offset": next_offset}
        except _Refusal as exc:
            return exc.to_dict()

    # --------------------------------------------------------------- reference

    @tool
    def list_reference_data(
        self,
        ref_type: Literal["MOVE", "SITE", "DRIVER", "VEHICLE", "SCALE"],
        ref_id: Optional[str] = None,
        include_inactive: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List one reference table so valid move, site, driver, vehicle and certified-scale IDs can be found.

        Read-only. Rows carry ref_type, ref_id, label, status (null where not applicable) and a details
        object. include_inactive defaults false and hides non-ACTIVE DRIVER, VEHICLE and SCALE rows, so an
        in-shop trailer or an inactive driver is only visible when requested.

        Args:
            ref_type: MOVE, SITE, DRIVER, VEHICLE or SCALE.
            ref_id: Optional exact reference ID filter.
            include_inactive: True to include INACTIVE drivers, IN_SHOP vehicles and INACTIVE scales.
            limit: Maximum rows to return; defaults to 50, maximum 200.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            An object with items (ref_type, ref_id, label, status and details), count of matching rows and
            next_offset, which is null when no further rows remain.
        """
        try:
            state = self.config
            kind = _req_enum(ref_type, "ref_type", ("MOVE", "SITE", "DRIVER", "VEHICLE", "SCALE"), code="invalid_ref_type")
            rid = None if ref_id is None else _req_str(ref_id, "ref_id")
            with_inactive = _req_bool(include_inactive, "include_inactive")

            items: List[dict] = []
            if kind == "MOVE":
                for row in sorted(state.moves.values(), key=lambda item: item.move_id):
                    if rid is not None and row.move_id != rid:
                        continue
                    items.append(
                        {
                            "ref_type": "MOVE",
                            "ref_id": row.move_id,
                            "label": row.move_id,
                            "status": None,
                            "details": {
                                "client_id": row.client_id,
                                "employee_id": row.employee_id,
                                "origin_site_id": row.origin_site_id,
                                "destination_site_id": row.destination_site_id,
                            },
                        }
                    )
            elif kind == "SITE":
                for row in sorted(state.sites.values(), key=lambda item: item.site_id):
                    if rid is not None and row.site_id != rid:
                        continue
                    items.append(
                        {
                            "ref_type": "SITE",
                            "ref_id": row.site_id,
                            "label": f"{row.city}, {row.state}",
                            "status": None,
                            "details": {
                                "city": row.city,
                                "state": row.state,
                                "site_type": row.site_type,
                                "access_note": row.access_note,
                            },
                        }
                    )
            elif kind == "DRIVER":
                for row in sorted(state.drivers.values(), key=lambda item: item.driver_id):
                    if rid is not None and row.driver_id != rid:
                        continue
                    if row.status != "ACTIVE" and not with_inactive:
                        continue
                    items.append(
                        {
                            "ref_type": "DRIVER",
                            "ref_id": row.driver_id,
                            "label": row.name,
                            "status": row.status,
                            "details": {
                                "name": row.name,
                                "cdl_class": row.cdl_class,
                                "license_state": row.license_state,
                                "medical_card_expires_on": row.medical_card_expires_on,
                            },
                        }
                    )
            elif kind == "VEHICLE":
                for row in sorted(state.vehicles.values(), key=lambda item: item.vehicle_id):
                    if rid is not None and row.vehicle_id != rid:
                        continue
                    if row.status != "ACTIVE" and not with_inactive:
                        continue
                    items.append(
                        {
                            "ref_type": "VEHICLE",
                            "ref_id": row.vehicle_id,
                            "label": f"{row.vehicle_type.title()} {row.unit_no}",
                            "status": row.status,
                            "details": {
                                "vehicle_type": row.vehicle_type,
                                "unit_no": row.unit_no,
                                "plate_state": row.plate_state,
                                "equipment_note": row.equipment_note,
                            },
                        }
                    )
            else:
                for row in sorted(state.scales.values(), key=lambda item: item.scale_id):
                    if rid is not None and row.scale_id != rid:
                        continue
                    if row.status != "ACTIVE" and not with_inactive:
                        continue
                    items.append(
                        {
                            "ref_type": "SCALE",
                            "ref_id": row.scale_id,
                            "label": row.location_label,
                            "status": row.status,
                            "details": {
                                "location_label": row.location_label,
                                "city": row.city,
                                "state": row.state,
                                "platform_ft": row.platform_ft,
                                "certificate_expires_on": row.certificate_expires_on,
                                "weighmaster_name": row.weighmaster_name,
                                "weighmaster_license_no": row.weighmaster_license_no,
                            },
                        }
                    )

            window, count, next_offset = _page(items, limit, offset)
            return {"items": window, "count": count, "next_offset": next_offset}
        except _Refusal as exc:
            return exc.to_dict()


DATABASE_SCHEMA = [
    MoveReference,
    SiteReference,
    DriverReference,
    VehicleReference,
    ScaleReference,
    InventoryItem,
    OriginLoadReportVersion,
    PickupCustodyRecord,
    CertifiedWeighing,
    WeightTicketVersion,
    LinehaulDispatchVersion,
    MainModel,
]

TOOL_CLASS = VikingVanLines
