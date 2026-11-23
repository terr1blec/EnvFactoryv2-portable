"""Golden Valley Apiaries migratory-beekeeper console for the 2026 Stanislaus almond bloom.

Imports cooperative pollination orders, manages apiary lots and local hive inventory,
drafts and exports versioned hive placements to the cooperative and the county apiary
office, and receives county inspection certificates and cooperative service acceptances.
Hives remain in Golden Valley custody throughout; this member issues no certificates,
laboratory reports, orders or acceptances.
"""

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, TypeVar, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database is present in the target runtime
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover - fallback keeps every date deterministic
    LOCAL_TZ = timezone(timedelta(hours=-8))

UTC = timezone.utc

PestFinding = Literal[
    "VARROA_ABOVE_THRESHOLD",
    "NOSEMA_ABOVE_THRESHOLD",
    "PESTICIDE_RESIDUE_DETECTED",
    "AMERICAN_FOULBROOD_SUSPECTED",
]
PEST_FINDING_CODES: Tuple[str, ...] = (
    "VARROA_ABOVE_THRESHOLD",
    "NOSEMA_ABOVE_THRESHOLD",
    "PESTICIDE_RESIDUE_DETECTED",
    "AMERICAN_FOULBROOD_SUSPECTED",
)
InboundKind = Literal["POLLINATION_ORDER", "INSPECTION_CERTIFICATE", "SERVICE_ACCEPTANCE"]
ReasonCode = Literal[
    "COLONY_STRENGTH_BELOW_MINIMUM",
    "PEST_FINDING_UNRESOLVED",
    "PLACEMENT_INCOMPLETE",
    "PESTICIDE_RESTRICTION_BREACH",
]
REASON_CODES: Tuple[str, ...] = (
    "COLONY_STRENGTH_BELOW_MINIMUM",
    "PEST_FINDING_UNRESOLVED",
    "PLACEMENT_INCOMPLETE",
    "PESTICIDE_RESTRICTION_BREACH",
)
ReferenceStatus = Literal[
    "VERIFIED",
    "UNRESOLVED_CERTIFICATE",
    "STALE_CERTIFICATE_REFERENCE",
    "CERTIFICATE_VOIDED",
    "CERTIFICATE_PLACEMENT_MISMATCH",
    "NOT_APPLICABLE",
]

T = TypeVar("T")


# --------------------------------------------------------------------------------------
# Refusals and input decoding
# --------------------------------------------------------------------------------------
class ToolRefusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_response(self) -> Dict[str, Union[str, bool, Dict[str, str]]]:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise ToolRefusal(code, message, field)


def _need_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse("INVALID_ARGUMENT", field + " must be a non-empty string.", field)
    return value.strip()


def _need_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        _refuse("INVALID_ARGUMENT", field + " must be a boolean.", field)
    return value


def _need_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_ARGUMENT", field + " must be an integer.", field)
    if minimum is not None and value < minimum:
        _refuse("INVALID_ARGUMENT", field + " must be >= " + str(minimum) + ".", field)
    return value


def _need_number(value: object, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("INVALID_ARGUMENT", field + " must be a finite number.", field)
    number = float(value)
    if not math.isfinite(number):
        _refuse("INVALID_ARGUMENT", field + " must be a finite number.", field)
    if minimum is not None and number < minimum:
        _refuse("INVALID_ARGUMENT", field + " must be >= " + str(minimum) + ".", field)
    return number


def _need_enum(value: object, field: str, allowed: Tuple[str, ...]) -> str:
    if not isinstance(value, str) or value not in allowed:
        _refuse("INVALID_ARGUMENT", field + " must be one of " + ", ".join(allowed) + ".", field)
    return value


def _need_date(value: object, field: str) -> Tuple[str, date]:
    if not isinstance(value, str):
        _refuse("INVALID_DATE", field + " must be a local calendar date in YYYY-MM-DD form.", field)
    text = value.strip()
    if len(text) != 10:
        _refuse("INVALID_DATE", field + " must be a calendar date in YYYY-MM-DD form (America/Los_Angeles).", field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        _refuse("INVALID_DATE", field + " is not a real calendar date: " + text + ".", field)
    return text, parsed


def _need_ts(value: object, field: str) -> Tuple[datetime, str]:
    if not isinstance(value, str) or not value.strip():
        _refuse("INVALID_TIMESTAMP", field + " must be an ISO 8601 UTC timestamp.", field)
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        _refuse("INVALID_TIMESTAMP", field + " is not an ISO 8601 timestamp: " + text + ".", field)
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        _refuse("INVALID_TIMESTAMP", field + " must be ISO 8601 UTC (suffix Z or offset +00:00).", field)
    return parsed.astimezone(UTC), text


def _parse_ts(text: str) -> datetime:
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _local_date_of(text: str) -> date:
    return _parse_ts(text).astimezone(LOCAL_TZ).date()


def _now_dt(cfg: "MainModel") -> datetime:
    return _parse_ts(cfg.current_time)


# --------------------------------------------------------------------------------------
# Wire serializers (public contract only, no local metadata)
# --------------------------------------------------------------------------------------
def _order_wire(rec: "PollinationOrder") -> Dict[str, Union[str, int, float, None]]:
    return {
        "order_id": rec.order_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "grower_id": rec.grower_id,
        "block_id": rec.block_id,
        "acres": rec.acres,
        "hives_required": rec.hives_required,
        "hive_density_per_acre": rec.hive_density_per_acre,
        "placement_window_start": rec.placement_window_start,
        "placement_window_end": rec.placement_window_end,
        "pesticide_restriction_start": rec.pesticide_restriction_start,
        "pesticide_restriction_end": rec.pesticide_restriction_end,
        "order_status": rec.order_status,
        "issued_at": rec.issued_at,
    }


def _placement_wire(rec: "PlacementConfirmation") -> Dict[str, Union[str, int, float, None]]:
    return {
        "placement_id": rec.placement_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "order_id": rec.order_id,
        "order_version": rec.order_version,
        "grower_id": rec.grower_id,
        "block_id": rec.block_id,
        "apiary_registration_id": rec.apiary_registration_id,
        "apiary_lot_id": rec.apiary_lot_id,
        "hives_placed": rec.hives_placed,
        "placed_at": rec.placed_at,
        "placement_status": rec.placement_status,
    }


def _certificate_wire(rec: "InspectionCertificate") -> Dict[str, Union[str, int, float, None, List[str]]]:
    return {
        "certificate_id": rec.certificate_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "placement_id": rec.placement_id,
        "placement_version": rec.placement_version,
        "order_id": rec.order_id,
        "order_version": rec.order_version,
        "apiary_registration_id": rec.apiary_registration_id,
        "apiary_lot_id": rec.apiary_lot_id,
        "inspection_date": rec.inspection_date,
        "colony_strength_avg": rec.colony_strength_avg,
        "pest_findings": list(rec.pest_findings),
        "certificate_status": rec.certificate_status,
        "valid_until": rec.valid_until,
        "next_action": rec.next_action,
        "lab_report_id": rec.lab_report_id,
        "issued_at": rec.issued_at,
    }


def _acceptance_wire(rec: "ServiceAcceptance") -> Dict[str, Union[str, int, float, None, List[str]]]:
    return {
        "acceptance_id": rec.acceptance_id,
        "version": rec.version,
        "supersedes_version": rec.supersedes_version,
        "order_id": rec.order_id,
        "order_version": rec.order_version,
        "placement_id": rec.placement_id,
        "placement_version": rec.placement_version,
        "certificate_id": rec.certificate_id,
        "certificate_version": rec.certificate_version,
        "decision": rec.decision,
        "reason_code": rec.reason_code,
        "reinspection_required_by": rec.reinspection_required_by,
        "acceptance_status": rec.acceptance_status,
        "decided_at": rec.decided_at,
    }


def _draft_dict(rec: "PlacementDraft") -> Dict[str, Union[str, int, None]]:
    return {
        "draft_id": rec.draft_id,
        "draft_type": rec.draft_type,
        "draft_status": rec.draft_status,
        "target_placement_id": rec.target_placement_id,
        "base_version": rec.base_version,
        "order_id": rec.order_id,
        "order_version": rec.order_version,
        "grower_id": rec.grower_id,
        "block_id": rec.block_id,
        "apiary_registration_id": rec.apiary_registration_id,
        "apiary_lot_id": rec.apiary_lot_id,
        "hives_placed": rec.hives_placed,
        "placed_at": rec.placed_at,
        "placement_status": rec.placement_status,
        "created_at": rec.created_at,
        "updated_at": rec.updated_at,
    }


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------
class ApiaryRegistrationReference(BaseModel):
    """Read-only county-held apiary registration cited by Golden Valley lots and placements."""

    apiary_registration_id: str = Field(
        description="Shared county apiary registration identifier, API-SC-2026-0148."
    )
    display_name: str = Field(
        default="",
        description="Exact display name: Golden Valley Apiaries Stanislaus apiary registration.",
    )
    authority: str = Field(
        default="StanislausApiaryOffice",
        description="Owning authority of the registration; Golden Valley never amends it.",
    )


class ApiaryLot(BaseModel):
    """Golden Valley inventory and source group for hive placements."""

    apiary_lot_id: str = Field(description="Shared apiary lot identifier, LOT-GV-07.")
    display_name: str = Field(default="", description="Exact display name: Golden Valley Lot 07.")
    apiary_registration_id: str = Field(
        default="API-SC-2026-0148",
        description="County apiary registration this lot maps to.",
    )


class HiveRecord(BaseModel):
    """A local hive inventory unit, never transmitted individually to a peer."""

    hive_id: str = Field(description="Local hive identifier, unique within Golden Valley.")
    apiary_lot_id: str = Field(description="Owning apiary lot.")
    serviceable: bool = Field(
        default=True, description="True when the hive may be counted toward placements."
    )


class InboundItem(BaseModel):
    """Local inbox and audit record holding an exact producer handoff wire."""

    item_id: str = Field(description="Local inbox identifier, independent of any wire business ID.")
    kind: InboundKind = Field(description="POLLINATION_ORDER, INSPECTION_CERTIFICATE or SERVICE_ACCEPTANCE.")
    business_id: str = Field(description="Wire business ID from the payload.")
    version: int = Field(ge=1, description="Wire version of the received payload.")
    status: Literal["PENDING", "IMPORTED"] = Field(
        default="PENDING", description="PENDING until imported, then IMPORTED."
    )
    payload: Dict[str, Union[str, int, float, None, List[str]]] = Field(
        description="Complete received wire object with every producer key and value unchanged."
    )
    received_at: str = Field(description="UTC timestamp when the item became available locally.")
    imported_at: Optional[str] = Field(
        default=None, description="UTC timestamp when the matching import succeeded; null while PENDING."
    )


class PollinationOrder(BaseModel):
    """A versioned cooperative pollination order received by Golden Valley."""

    order_id: str = Field(description="Cooperative business identifier preserved from the wire.")
    version: int = Field(ge=1, description="Positive version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately preceding version."
    )
    grower_id: str = Field(description="Grower identity from the wire; immutable within the order_id.")
    block_id: str = Field(description="Block identity from the wire; immutable within the order_id.")
    acres: float = Field(ge=0, description="Ordered acres, preserved unrounded.")
    hives_required: int = Field(ge=0, description="Ordered hive demand; not a placement equality rule.")
    hive_density_per_acre: float = Field(
        ge=0, description="Hives per acre as supplied by the cooperative; not recomputed locally."
    )
    placement_window_start: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Inclusive local date in America/Los_Angeles."
    )
    placement_window_end: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Inclusive local date in America/Los_Angeles."
    )
    pesticide_restriction_start: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Inclusive local date of the grower pesticide commitment; not a placement blackout.",
    )
    pesticide_restriction_end: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Inclusive local date of the grower pesticide commitment; not a placement blackout.",
    )
    order_status: Literal["ISSUED", "CANCELLED"] = Field(description="ISSUED or CANCELLED.")
    issued_at: str = Field(description="ISO 8601 UTC issuance timestamp from the cooperative.")
    received_at: str = Field(description="Local UTC receipt timestamp added when the version is imported.")


class PlacementDraft(BaseModel):
    """Unsent local draft for a new placement, hive-count correction or status withdrawal."""

    draft_id: str = Field(description="Local draft identifier.")
    draft_type: Literal["NEW", "CORRECTION", "WITHDRAWAL"] = Field(
        description="NEW, CORRECTION or WITHDRAWAL."
    )
    draft_status: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(
        default="DRAFT", description="DRAFT while unsent; EXPORTED once a peer wire is emitted."
    )
    target_placement_id: Optional[str] = Field(
        default=None, description="Existing placement lineage for CORRECTION or WITHDRAWAL; null for NEW."
    )
    base_version: Optional[int] = Field(
        default=None, description="Current placement version the draft was built from; null for NEW."
    )
    order_id: str = Field(description="Order identity consumed by the placement.")
    order_version: int = Field(ge=1, description="Exact order version consumed by the placement.")
    grower_id: str = Field(description="Grower identity derived from the consuming order.")
    block_id: str = Field(description="Block identity derived from the consuming order.")
    apiary_registration_id: str = Field(description="Registration derived from the lot.")
    apiary_lot_id: str = Field(description="Golden Valley lot supplying the hives.")
    hives_placed: int = Field(ge=1, description="Positive hive count planned for the placement.")
    placed_at: str = Field(description="ISO 8601 UTC placement event timestamp.")
    placement_status: Literal["ACTIVE", "WITHDRAWN"] = Field(
        description="ACTIVE for new or corrected drafts; WITHDRAWN for withdrawal drafts."
    )
    created_at: str = Field(description="UTC draft creation timestamp.")
    updated_at: str = Field(description="UTC timestamp of the last draft change.")


class PlacementConfirmation(BaseModel):
    """A versioned placement assertion sent to the cooperative and the county office."""

    placement_id: str = Field(description="Golden Valley placement business identifier.")
    version: int = Field(ge=1, description="Positive version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately preceding version."
    )
    order_id: str = Field(description="Order identity consumed by the placement.")
    order_version: int = Field(ge=1, description="Exact order version consumed at placed_at.")
    grower_id: str = Field(description="Grower identity from the consumed order.")
    block_id: str = Field(description="Block identity from the consumed order.")
    apiary_registration_id: str = Field(description="County registration the lot maps to.")
    apiary_lot_id: str = Field(description="Golden Valley lot supplying the hives.")
    hives_placed: int = Field(ge=1, description="Integer hive count, not required to equal the demand.")
    placed_at: str = Field(description="ISO 8601 UTC placement event timestamp; frozen per lineage.")
    placement_status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="ACTIVE or WITHDRAWN.")
    exported_at: str = Field(description="Local UTC timestamp when this version was sent.")
    coop_delivery_status: Literal["SENT"] = Field(
        default="SENT", description="Delivery status to StanislausOrchardCoop."
    )
    county_delivery_status: Literal["SENT"] = Field(
        default="SENT", description="Delivery status to StanislausApiaryOffice."
    )


class InspectionCertificate(BaseModel):
    """A versioned county inspection certificate received for a Golden Valley placement."""

    certificate_id: str = Field(description="County certificate business identifier.")
    version: int = Field(ge=1, description="Positive version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately preceding version."
    )
    placement_id: str = Field(description="Placement lineage cited by the certificate.")
    placement_version: int = Field(ge=1, description="Exact placement version consumed.")
    order_id: str = Field(description="Order identity cited by the certificate.")
    order_version: int = Field(ge=1, description="Exact order version cited by the certificate.")
    apiary_registration_id: str = Field(description="Registration cited by the certificate.")
    apiary_lot_id: str = Field(description="Golden Valley lot cited by the certificate.")
    inspection_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Local inspection date in America/Los_Angeles."
    )
    colony_strength_avg: float = Field(
        ge=0, description="Decimal frames of adult bees; non-null on an issued certificate."
    )
    pest_findings: List[PestFinding] = Field(
        default_factory=list, description="Empty array means no finding."
    )
    certificate_status: Literal["PASS", "CONDITIONAL", "FAIL", "VOIDED"] = Field(
        description="PASS, CONDITIONAL, FAIL or VOIDED."
    )
    valid_until: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Local validity date; expiry alone does not void the certificate.",
    )
    next_action: Literal["NONE", "TREAT_AND_REINSPECT", "REPLACE_HIVES", "REMOVE_HIVES"] = Field(
        description="NONE, TREAT_AND_REINSPECT, REPLACE_HIVES or REMOVE_HIVES."
    )
    lab_report_id: Optional[str] = Field(
        default=None, description="Opaque cited laboratory report string, or null when none is cited."
    )
    issued_at: str = Field(description="ISO 8601 UTC certificate issuance timestamp.")
    received_at: str = Field(description="Local UTC receipt timestamp added on import.")


class ServiceAcceptance(BaseModel):
    """A versioned cooperative service decision; not payment and not a hive transfer."""

    acceptance_id: str = Field(description="Cooperative acceptance business identifier.")
    version: int = Field(ge=1, description="Positive version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for version 1, otherwise the immediately preceding version."
    )
    order_id: str = Field(description="Order identity cited; immutable within the acceptance_id.")
    order_version: int = Field(ge=1, description="Exact order version cited; immutable.")
    placement_id: str = Field(description="Placement identity cited; immutable.")
    placement_version: int = Field(ge=1, description="Exact placement version cited; immutable.")
    certificate_id: str = Field(description="Certificate identity cited by the acceptance.")
    certificate_version: int = Field(ge=1, description="Exact certificate version cited.")
    decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED"] = Field(
        description="ACCEPTED, ACCEPTED_WITH_CONDITIONS or REJECTED."
    )
    reason_code: Optional[ReasonCode] = Field(
        default=None, description="Null only for ACCEPTED; otherwise a closed reason code."
    )
    reinspection_required_by: Optional[str] = Field(
        default=None, description="Local date only for ACCEPTED_WITH_CONDITIONS; otherwise null."
    )
    acceptance_status: Literal["FINAL", "VOIDED"] = Field(description="FINAL or VOIDED.")
    decided_at: str = Field(description="ISO 8601 UTC decision timestamp.")
    received_at: str = Field(description="Local UTC receipt timestamp added on import.")
    reference_status: ReferenceStatus = Field(
        default="NOT_APPLICABLE",
        description="Local verification of the cited certificate; NOT_APPLICABLE for VOIDED acceptances.",
    )


OPENING_ORDER_WIRE: Dict[str, Union[str, int, float, None, List[str]]] = {
    "order_id": "ORD-2026-014",
    "version": 1,
    "supersedes_version": None,
    "grower_id": "GROWER-SC-014",
    "block_id": "BLOCK-SC-221",
    "acres": 38.5,
    "hives_required": 77,
    "hive_density_per_acre": 2.0,
    "placement_window_start": "2026-02-20",
    "placement_window_end": "2026-02-26",
    "pesticide_restriction_start": "2026-02-19",
    "pesticide_restriction_end": "2026-03-15",
    "order_status": "ISSUED",
    "issued_at": "2026-02-18T15:30:00Z",
}


def _seed_registrations() -> Dict[str, ApiaryRegistrationReference]:
    reference = ApiaryRegistrationReference(
        apiary_registration_id="API-SC-2026-0148",
        display_name="Golden Valley Apiaries Stanislaus apiary registration",
        authority="StanislausApiaryOffice",
    )
    return {reference.apiary_registration_id: reference}


def _seed_lots() -> Dict[str, ApiaryLot]:
    lot = ApiaryLot(
        apiary_lot_id="LOT-GV-07",
        display_name="Golden Valley Lot 07",
        apiary_registration_id="API-SC-2026-0148",
    )
    return {lot.apiary_lot_id: lot}


def _seed_hives() -> Dict[str, HiveRecord]:
    hives: Dict[str, HiveRecord] = {}
    for index in range(1, 101):
        hive = HiveRecord(
            hive_id="HIVE-GV-07-" + str(index).zfill(3),
            apiary_lot_id="LOT-GV-07",
            serviceable=True,
        )
        hives[hive.hive_id] = hive
    return hives


def _seed_inbound_items() -> Dict[str, InboundItem]:
    item = InboundItem(
        item_id="INB-0001",
        kind="POLLINATION_ORDER",
        business_id="ORD-2026-014",
        version=1,
        status="PENDING",
        payload=dict(OPENING_ORDER_WIRE),
        received_at="2026-02-18T16:00:00Z",
        imported_at=None,
    )
    return {item.item_id: item}


class MainModel(BaseModel):
    """Complete Golden Valley Apiaries state."""

    current_time: str = Field(
        default="2026-02-18T16:00:00+00:00",
        description="Runtime-owned current instant in ISO 8601 UTC; all wire timestamps compare to it.",
    )
    apiary_registrations: Dict[str, ApiaryRegistrationReference] = Field(
        default_factory=_seed_registrations, description="Read-only county registration references."
    )
    apiary_lots: Dict[str, ApiaryLot] = Field(
        default_factory=_seed_lots, description="Golden Valley apiary lots keyed by apiary_lot_id."
    )
    hives: Dict[str, HiveRecord] = Field(
        default_factory=_seed_hives, description="Local hive records keyed by hive_id."
    )
    inbound_items: Dict[str, InboundItem] = Field(
        default_factory=_seed_inbound_items, description="Inbound handoff inbox keyed by item_id."
    )
    pollination_orders: Dict[str, PollinationOrder] = Field(
        default_factory=dict, description="Imported order versions keyed by order_id and version."
    )
    placement_drafts: Dict[str, PlacementDraft] = Field(
        default_factory=dict, description="Local placement drafts keyed by draft_id."
    )
    placements: Dict[str, PlacementConfirmation] = Field(
        default_factory=dict, description="Exported placement versions keyed by placement_id and version."
    )
    certificates: Dict[str, InspectionCertificate] = Field(
        default_factory=dict,
        description="Imported inspection certificate versions keyed by certificate_id and version.",
    )
    acceptances: Dict[str, ServiceAcceptance] = Field(
        default_factory=dict,
        description="Imported service acceptance versions keyed by acceptance_id and version.",
    )
    draft_seq: int = Field(default=0, ge=0, description="Last issued local draft number.")
    inbound_seq: int = Field(default=1, ge=0, description="Last issued local inbox item number.")
    placement_seq: int = Field(default=30, ge=0, description="Last issued placement business ID number.")


DATABASE_SCHEMA = [
    ApiaryRegistrationReference,
    ApiaryLot,
    HiveRecord,
    InboundItem,
    PollinationOrder,
    PlacementDraft,
    PlacementConfirmation,
    InspectionCertificate,
    ServiceAcceptance,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/apiary_registrations",
        "/apiary_lots",
        "/hives",
        "/inbound_items",
        "/pollination_orders",
        "/placement_drafts",
        "/placements",
        "/certificates",
        "/acceptances",
        "/draft_seq",
        "/inbound_seq",
        "/placement_seq",
    ],
    "advance": [],
    "protected": [
        "/apiary_registrations/*/apiary_registration_id",
        "/apiary_lots/*/apiary_lot_id",
        "/hives/*/hive_id",
    ],
    "collections": {
        "/apiary_registrations": {"key": "apiary_registration_id"},
        "/apiary_lots": {"key": "apiary_lot_id"},
        "/hives": {"key": "hive_id"},
        "/inbound_items": {
            "key": "item_id",
            "counter": "/inbound_seq",
            "counter_prefix": "INB-",
            "counter_offset": 0,
        },
        "/placement_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DFT-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cross-record links a Seed or Advance write could break; never mutates."""

    lots = after.get("apiary_lots") or {}
    registrations = after.get("apiary_registrations") or {}
    hives = after.get("hives") or {}
    orders = after.get("pollination_orders") or {}
    placements = after.get("placements") or {}
    certificates = after.get("certificates") or {}
    acceptances = after.get("acceptances") or {}
    drafts = after.get("placement_drafts") or {}

    for hive_key, hive in hives.items():
        lot_id = hive.get("apiary_lot_id")
        if lot_id not in lots:
            raise ValueError(
                "hive " + str(hive_key) + " cites apiary_lot_id " + str(lot_id)
                + " which is not present; add that apiary lot first"
            )

    for lot_key, lot in lots.items():
        registration_id = lot.get("apiary_registration_id")
        if registration_id not in registrations:
            raise ValueError(
                "apiary lot " + str(lot_key) + " cites apiary_registration_id " + str(registration_id)
                + " which is not present; add that registration reference first"
            )

    order_keys = set()
    for order in orders.values():
        order_keys.add((order.get("order_id"), order.get("version")))

    placement_keys = set()
    for key, placement in placements.items():
        placement_keys.add((placement.get("placement_id"), placement.get("version")))
        link = (placement.get("order_id"), placement.get("order_version"))
        if link not in order_keys:
            raise ValueError(
                "placement " + str(placement.get("placement_id")) + " version " + str(placement.get("version"))
                + " cites order " + str(link[0]) + " version " + str(link[1])
                + " which is not present; add that order version first"
            )
        if placement.get("apiary_lot_id") not in lots:
            raise ValueError(
                "placement " + str(placement.get("placement_id")) + " version " + str(placement.get("version"))
                + " cites apiary_lot_id " + str(placement.get("apiary_lot_id"))
                + " which is not present; add that apiary lot first"
            )

    for certificate in certificates.values():
        link = (certificate.get("placement_id"), certificate.get("placement_version"))
        if link not in placement_keys:
            raise ValueError(
                "certificate " + str(certificate.get("certificate_id")) + " version "
                + str(certificate.get("version")) + " cites placement " + str(link[0])
                + " version " + str(link[1]) + " which is not present; add that placement version first"
            )

    for acceptance in acceptances.values():
        link = (acceptance.get("placement_id"), acceptance.get("placement_version"))
        if link not in placement_keys:
            raise ValueError(
                "acceptance " + str(acceptance.get("acceptance_id")) + " version "
                + str(acceptance.get("version")) + " cites placement " + str(link[0])
                + " version " + str(link[1]) + " which is not present; add that placement version first"
            )
        order_link = (acceptance.get("order_id"), acceptance.get("order_version"))
        if order_link not in order_keys:
            raise ValueError(
                "acceptance " + str(acceptance.get("acceptance_id")) + " version "
                + str(acceptance.get("version")) + " cites order " + str(order_link[0])
                + " version " + str(order_link[1]) + " which is not present; add that order version first"
            )

    for draft in drafts.values():
        target = draft.get("target_placement_id")
        if target is not None:
            matching = [p for p in placements.values() if p.get("placement_id") == target]
            if not matching:
                raise ValueError(
                    "placement draft " + str(draft.get("draft_id")) + " targets placement " + str(target)
                    + " which is not present; add that placement version first"
                )

    for collection, id_field in (
        (orders, "order_id"),
        (placements, "placement_id"),
        (certificates, "certificate_id"),
        (acceptances, "acceptance_id"),
    ):
        seen: Dict[str, List[int]] = {}
        for record in collection.values():
            business_id = record.get(id_field)
            version = record.get("version")
            supersedes = record.get("supersedes_version")
            if not isinstance(version, int) or version < 1:
                raise ValueError(str(id_field) + " " + str(business_id) + " has a non-positive version")
            expected = None if version == 1 else version - 1
            if supersedes != expected:
                raise ValueError(
                    str(id_field) + " " + str(business_id) + " version " + str(version)
                    + " must carry supersedes_version " + str(expected) + ", not " + str(supersedes)
                )
            seen.setdefault(str(business_id), []).append(version)
        for business_id, versions in seen.items():
            if len(set(versions)) != len(versions):
                raise ValueError(str(id_field) + " " + business_id + " stores a duplicate version")


# --------------------------------------------------------------------------------------
# Derived value helpers shared by reads and writes
# --------------------------------------------------------------------------------------
def _current_versions(records: Dict[str, T], id_attr: str) -> Dict[str, T]:
    latest: Dict[str, T] = {}
    for record in records.values():
        business_id = getattr(record, id_attr)
        current = latest.get(business_id)
        if current is None or getattr(record, "version") > getattr(current, "version"):
            latest[business_id] = record
    return latest


def _serviceable_hives(cfg: MainModel, lot_id: str) -> int:
    return sum(1 for hive in cfg.hives.values() if hive.apiary_lot_id == lot_id and hive.serviceable)


def _committed_hives(cfg: MainModel, lot_id: str, exclude_placement_id: Optional[str] = None) -> int:
    total = 0
    for placement_id, placement in _current_versions(cfg.placements, "placement_id").items():
        if placement.apiary_lot_id != lot_id:
            continue
        if placement.placement_status != "ACTIVE":
            continue
        if exclude_placement_id is not None and placement_id == exclude_placement_id:
            continue
        total += placement.hives_placed
    return total


def _find_order(cfg: MainModel, order_id: str, version: int) -> Optional[PollinationOrder]:
    for order in cfg.pollination_orders.values():
        if order.order_id == order_id and order.version == version:
            return order
    return None


def _find_placement(cfg: MainModel, placement_id: str, version: int) -> Optional[PlacementConfirmation]:
    for placement in cfg.placements.values():
        if placement.placement_id == placement_id and placement.version == version:
            return placement
    return None


def _find_certificate(cfg: MainModel, certificate_id: str, version: int) -> Optional[InspectionCertificate]:
    for certificate in cfg.certificates.values():
        if certificate.certificate_id == certificate_id and certificate.version == version:
            return certificate
    return None


def _reference_status_for(acceptance: ServiceAcceptance, cfg: MainModel) -> str:
    """Local verification of an acceptance's cited certificate version, computed from evidence."""
    if acceptance.acceptance_status == "VOIDED":
        return "NOT_APPLICABLE"
    cited = _find_certificate(cfg, acceptance.certificate_id, acceptance.certificate_version)
    if cited is None:
        return "UNRESOLVED_CERTIFICATE"
    if cited.placement_id != acceptance.placement_id or cited.order_id != acceptance.order_id:
        return "CERTIFICATE_PLACEMENT_MISMATCH"
    decided = _parse_ts(acceptance.decided_at)
    best: Optional[InspectionCertificate] = None
    for certificate in cfg.certificates.values():
        if certificate.certificate_id != acceptance.certificate_id:
            continue
        if _parse_ts(certificate.issued_at) <= decided:
            if best is None or certificate.version > best.version:
                best = certificate
    if best is None or best.version != acceptance.certificate_version:
        return "STALE_CERTIFICATE_REFERENCE"
    if cited.certificate_status == "VOIDED":
        return "CERTIFICATE_VOIDED"
    return "VERIFIED"


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class GoldenValleyApiaries:
    """Migratory beekeeper operations console for the 2026 Stanislaus almond bloom."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- internal helpers
    def _commit(self, candidate: MainModel) -> None:
        self.config = MainModel.model_validate(candidate.model_dump())

    def _new_draft_id(self, cfg: MainModel) -> str:
        seq = cfg.draft_seq
        while True:
            seq += 1
            draft_id = "DFT-" + str(seq).zfill(4)
            if draft_id not in cfg.placement_drafts:
                cfg.draft_seq = seq
                return draft_id

    def _new_inbound_id(self, cfg: MainModel) -> str:
        seq = cfg.inbound_seq
        while True:
            seq += 1
            item_id = "INB-" + str(seq).zfill(4)
            if item_id not in cfg.inbound_items:
                cfg.inbound_seq = seq
                return item_id

    def _new_placement_id(self, cfg: MainModel) -> str:
        seq = cfg.placement_seq
        while True:
            seq += 1
            placement_id = "PLC-2026-" + str(seq).zfill(4)
            taken = any(p.placement_id == placement_id for p in cfg.placements.values())
            if not taken:
                cfg.placement_seq = seq
                return placement_id

    def _record_inbound(
        self,
        cfg: MainModel,
        kind: str,
        business_id: str,
        version: int,
        wire: Dict[str, Union[str, int, float, None, List[str]]],
        now_text: str,
    ) -> None:
        for item in cfg.inbound_items.values():
            if (
                item.kind == kind
                and item.business_id == business_id
                and item.version == version
                and item.status == "PENDING"
            ):
                item.status = "IMPORTED"
                item.imported_at = now_text
                return
        item_id = self._new_inbound_id(cfg)
        cfg.inbound_items[item_id] = InboundItem(
            item_id=item_id,
            kind=kind,
            business_id=business_id,
            version=version,
            status="IMPORTED",
            payload=dict(wire),
            received_at=now_text,
            imported_at=now_text,
        )

    def _check_new_placement(
        self,
        cfg: MainModel,
        order_id: str,
        order_version: int,
        lot_id: str,
        hives_placed: int,
        placed_text: str,
        placed_dt: datetime,
        now_dt: datetime,
    ) -> PollinationOrder:
        order = _find_order(cfg, order_id, order_version)
        if order is None:
            _refuse(
                "UNKNOWN_ORDER_VERSION",
                "Order " + order_id + " version " + str(order_version)
                + " has not been imported; import the order wire first.",
                "order_version",
            )
        if order.order_status != "ISSUED":
            _refuse(
                "ORDER_NOT_ISSUED",
                "Order " + order_id + " version " + str(order_version) + " is "
                + order.order_status + "; only an ISSUED order authorizes a placement.",
                "order_version",
            )
        lot = cfg.apiary_lots.get(lot_id)
        if lot is None:
            _refuse(
                "UNKNOWN_APIARY_LOT",
                "Apiary lot " + lot_id + " is not owned by Golden Valley; use an existing apiary_lot_id.",
                "apiary_lot_id",
            )
        if lot.apiary_registration_id not in cfg.apiary_registrations:
            _refuse(
                "UNKNOWN_APIARY_REGISTRATION",
                "Apiary lot " + lot_id + " maps to unknown registration "
                + lot.apiary_registration_id + ".",
                "apiary_lot_id",
            )
        if _parse_ts(order.issued_at) > placed_dt:
            _refuse(
                "ORDER_ISSUED_AFTER_PLACEMENT",
                "Order " + order_id + " version " + str(order_version) + " was issued at "
                + order.issued_at + ", after placed_at " + placed_text + ".",
                "placed_at",
            )
        window_start = date.fromisoformat(order.placement_window_start)
        window_end = date.fromisoformat(order.placement_window_end)
        local_date = _local_date_of(placed_text)
        if local_date < window_start or local_date > window_end:
            _refuse(
                "OUT_OF_PLACEMENT_WINDOW",
                "placed_at " + placed_text + " falls on local date " + str(local_date)
                + " outside the inclusive placement window "
                + order.placement_window_start + " to " + order.placement_window_end
                + " (America/Los_Angeles).",
                "placed_at",
            )
        if placed_dt <= now_dt:
            eligible = [
                other
                for other in cfg.pollination_orders.values()
                if other.order_id == order_id and _parse_ts(other.issued_at) <= placed_dt
            ]
            best = max(eligible, key=lambda other: other.version)
            if best.version != order_version:
                _refuse(
                    "ORDER_VERSION_NOT_CURRENT_AT_PLACED_AT",
                    "Order " + order_id + " version " + str(best.version) + " was the highest version issued"
                    " at or before " + placed_text + "; cite that version or correct placed_at.",
                    "order_version",
                )
        committed = _committed_hives(cfg, lot_id)
        serviceable = _serviceable_hives(cfg, lot_id)
        if committed + hives_placed > serviceable:
            _refuse(
                "INSUFFICIENT_HIVE_CAPACITY",
                "Lot " + lot_id + " has " + str(serviceable) + " serviceable hives and "
                + str(committed) + " already committed by current ACTIVE placements; "
                + str(hives_placed) + " cannot be placed.",
                "hives_placed",
            )
        return order

    # --------------------------------------------------------------------- inbound read
    @tool
    def list_inbound_items(
        self,
        kind: Optional[Literal["POLLINATION_ORDER", "INSPECTION_CERTIFICATE", "SERVICE_ACCEPTANCE"]] = None,
        status: Optional[Literal["PENDING", "IMPORTED"]] = None,
        business_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List the local inbound handoff inbox with each exact producer payload.

        Args:
            kind: Optional filter, one of POLLINATION_ORDER, INSPECTION_CERTIFICATE or SERVICE_ACCEPTANCE.
            status: Optional filter, PENDING or IMPORTED.
            business_id: Optional wire business ID (order_id, certificate_id or acceptance_id).
            version: Optional wire version to match.

        Returns:
            Dict with items (each item_id, kind, business_id, version, status, received_at, imported_at
            and the unchanged wire payload) sorted by received_at then item_id, plus total.
        """
        try:
            if kind is not None:
                _need_enum(kind, "kind", ("POLLINATION_ORDER", "INSPECTION_CERTIFICATE", "SERVICE_ACCEPTANCE"))
            if status is not None:
                _need_enum(status, "status", ("PENDING", "IMPORTED"))
            if business_id is not None:
                business_id = _need_text(business_id, "business_id")
            if version is not None:
                version = _need_int(version, "version", 1)
            rows = []
            for item in self.config.inbound_items.values():
                if kind is not None and item.kind != kind:
                    continue
                if status is not None and item.status != status:
                    continue
                if business_id is not None and item.business_id != business_id:
                    continue
                if version is not None and item.version != version:
                    continue
                rows.append(
                    {
                        "item_id": item.item_id,
                        "kind": item.kind,
                        "business_id": item.business_id,
                        "version": item.version,
                        "status": item.status,
                        "received_at": item.received_at,
                        "imported_at": item.imported_at,
                        "payload": dict(item.payload),
                    }
                )
            rows.sort(key=lambda row: (row["received_at"], row["item_id"]))
            return {"items": rows, "total": len(rows)}
        except ToolRefusal as refusal:
            return refusal.as_response()

    # ------------------------------------------------------------------ order handoff in
    @tool
    def import_pollination_order(
        self,
        order_id: str,
        version: int,
        supersedes_version: Optional[int],
        grower_id: str,
        block_id: str,
        acres: float,
        hives_required: int,
        hive_density_per_acre: float,
        placement_window_start: str,
        placement_window_end: str,
        pesticide_restriction_start: str,
        pesticide_restriction_end: str,
        order_status: Literal["ISSUED", "CANCELLED"],
        issued_at: str,
    ) -> dict:
        """Import one cooperative pollination-order version from the declared handoff.

        Args:
            order_id: Cooperative order business ID from the wire.
            version: Positive order version; version 1 carries a null predecessor.
            supersedes_version: Null for version 1, otherwise exactly version - 1.
            grower_id: Grower identity; must match every existing version of this order_id.
            block_id: Block identity; must match every existing version of this order_id.
            acres: Ordered acres as a decimal number.
            hives_required: Ordered hive demand as an integer.
            hive_density_per_acre: Hives per acre as a decimal number.
            placement_window_start: Inclusive local start date, YYYY-MM-DD, America/Los_Angeles.
            placement_window_end: Inclusive local end date, YYYY-MM-DD, America/Los_Angeles.
            pesticide_restriction_start: Inclusive local pesticide-commitment start date; not a blackout.
            pesticide_restriction_end: Inclusive local pesticide-commitment end date; not a blackout.
            order_status: ISSUED or CANCELLED.
            issued_at: ISO 8601 UTC issuance timestamp not later than the current instant.

        Returns:
            Dict with record (the imported wire values), received_at and is_current. An exact duplicate
            or conflicting same-version wire returns the error envelope and writes nothing.
        """
        try:
            order_id = _need_text(order_id, "order_id")
            version = _need_int(version, "version", 1)
            if supersedes_version is not None:
                supersedes_version = _need_int(supersedes_version, "supersedes_version", 1)
            if version == 1 and supersedes_version is not None:
                _refuse(
                    "VERSION_SEQUENCE",
                    "Order version 1 of " + order_id + " must carry supersedes_version null.",
                    "supersedes_version",
                )
            if version > 1 and supersedes_version != version - 1:
                _refuse(
                    "VERSION_SEQUENCE",
                    "Order " + order_id + " version " + str(version) + " must carry supersedes_version "
                    + str(version - 1) + ".",
                    "supersedes_version",
                )
            grower_id = _need_text(grower_id, "grower_id")
            block_id = _need_text(block_id, "block_id")
            acres = _need_number(acres, "acres", 0.0)
            hives_required = _need_int(hives_required, "hives_required", 0)
            hive_density_per_acre = _need_number(hive_density_per_acre, "hive_density_per_acre", 0.0)
            window_start, window_start_date = _need_date(placement_window_start, "placement_window_start")
            window_end, window_end_date = _need_date(placement_window_end, "placement_window_end")
            if window_start_date > window_end_date:
                _refuse(
                    "INVALID_DATE_ORDER",
                    "placement_window_start " + window_start + " is after placement_window_end "
                    + window_end + ".",
                    "placement_window_end",
                )
            restriction_start, restriction_start_date = _need_date(
                pesticide_restriction_start, "pesticide_restriction_start"
            )
            restriction_end, restriction_end_date = _need_date(
                pesticide_restriction_end, "pesticide_restriction_end"
            )
            if restriction_start_date > restriction_end_date:
                _refuse(
                    "INVALID_DATE_ORDER",
                    "pesticide_restriction_start " + restriction_start + " is after pesticide_restriction_end "
                    + restriction_end + ".",
                    "pesticide_restriction_end",
                )
            order_status = _need_enum(order_status, "order_status", ("ISSUED", "CANCELLED"))
            issued_dt, issued_text = _need_ts(issued_at, "issued_at")
            now_dt = _now_dt(self.config)
            if issued_dt > now_dt:
                _refuse(
                    "ISSUED_IN_FUTURE",
                    "issued_at " + issued_text + " is later than the current instant "
                    + self.config.current_time + ".",
                    "issued_at",
                )
            wire: Dict[str, Union[str, int, float, None, List[str]]] = {
                "order_id": order_id,
                "version": version,
                "supersedes_version": supersedes_version,
                "grower_id": grower_id,
                "block_id": block_id,
                "acres": acres,
                "hives_required": hives_required,
                "hive_density_per_acre": hive_density_per_acre,
                "placement_window_start": window_start,
                "placement_window_end": window_end,
                "pesticide_restriction_start": restriction_start,
                "pesticide_restriction_end": restriction_end,
                "order_status": order_status,
                "issued_at": issued_text,
            }
            existing_versions = [
                order for order in self.config.pollination_orders.values() if order.order_id == order_id
            ]
            for existing in existing_versions:
                if existing.grower_id != grower_id or existing.block_id != block_id:
                    _refuse(
                        "ORDER_IDENTITY_MISMATCH",
                        "Order " + order_id + " is already on file for grower_id " + existing.grower_id
                        + " and block_id " + existing.block_id + "; a different grower or block requires a new"
                        " order_id plus a CANCELLED version of this order.",
                        "block_id",
                    )
            for existing in existing_versions:
                if existing.version != version:
                    continue
                if _order_wire(existing) == wire:
                    _refuse(
                        "DUPLICATE_IMPORT",
                        "Order " + order_id + " version " + str(version)
                        + " has already been imported with identical values.",
                        "version",
                    )
                _refuse(
                    "VERSION_CONFLICT",
                    "Order " + order_id + " version " + str(version)
                    + " is already on file with different values; a correction needs the next version.",
                    "version",
                )
            for item in self.config.inbound_items.values():
                if (
                    item.kind == "POLLINATION_ORDER"
                    and item.business_id == order_id
                    and item.version == version
                    and item.status == "PENDING"
                ):
                    if dict(item.payload) != wire:
                        _refuse(
                            "PAYLOAD_MISMATCH",
                            "The pending inbox item " + item.item_id + " for order " + order_id + " version "
                            + str(version) + " holds different wire values; import that exact payload.",
                            "order_id",
                        )
            candidate = self.config.model_copy(deep=True)
            now_text = self.config.current_time
            record = PollinationOrder(received_at=now_text, **wire)
            candidate.pollination_orders[order_id + "|v" + str(version)] = record
            self._record_inbound(candidate, "POLLINATION_ORDER", order_id, version, wire, now_text)
            self._commit(candidate)
            current = _current_versions(self.config.pollination_orders, "order_id")[order_id]
            return {
                "record": _order_wire(record),
                "received_at": record.received_at,
                "is_current": current.version == version,
            }
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def list_pollination_orders(
        self,
        order_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported pollination-order versions with every wire field and currentness.

        Args:
            order_id: Optional order identifier to match.
            version: Optional exact version to match.
            current_only: When true, return only the highest version of each order_id; defaults to false.

        Returns:
            Dict with orders (every wire field plus received_at and is_current) sorted by order_id and
            version, plus total.
        """
        try:
            if order_id is not None:
                order_id = _need_text(order_id, "order_id")
            if version is not None:
                version = _need_int(version, "version", 1)
            current_only = _need_bool(current_only, "current_only")
            current_map = _current_versions(self.config.pollination_orders, "order_id")
            rows = []
            for record in self.config.pollination_orders.values():
                if order_id is not None and record.order_id != order_id:
                    continue
                if version is not None and record.version != version:
                    continue
                is_current = current_map[record.order_id].version == record.version
                if current_only and not is_current:
                    continue
                row = _order_wire(record)
                row["received_at"] = record.received_at
                row["is_current"] = is_current
                rows.append(row)
            rows.sort(key=lambda row: (str(row["order_id"]), int(row["version"])))
            return {"orders": rows, "total": len(rows)}
        except ToolRefusal as refusal:
            return refusal.as_response()

    # --------------------------------------------------------------------- local inventory
    @tool
    def list_apiary_lots(self) -> dict:
        """List Golden Valley apiary lots with registration mapping and derived hive capacity.

        Returns:
            Dict with lots (apiary_lot_id, display_name, apiary_registration_id,
            apiary_registration_name, serviceable_hives and committed_hives), plus total.
        """
        rows = []
        for lot in sorted(self.config.apiary_lots.values(), key=lambda item: item.apiary_lot_id):
            registration = self.config.apiary_registrations.get(lot.apiary_registration_id)
            rows.append(
                {
                    "apiary_lot_id": lot.apiary_lot_id,
                    "display_name": lot.display_name,
                    "apiary_registration_id": lot.apiary_registration_id,
                    "apiary_registration_name": registration.display_name if registration else "",
                    "serviceable_hives": _serviceable_hives(self.config, lot.apiary_lot_id),
                    "committed_hives": _committed_hives(self.config, lot.apiary_lot_id),
                }
            )
        return {"lots": rows, "total": len(rows)}

    @tool
    def list_hives(self, apiary_lot_id: Optional[str] = None, serviceable: Optional[bool] = None) -> dict:
        """List local hive records and their serviceability.

        Args:
            apiary_lot_id: Optional apiary lot identifier to match.
            serviceable: Optional serviceability filter.

        Returns:
            Dict with hives (hive_id, apiary_lot_id, serviceable) sorted by hive_id, plus total.
        """
        try:
            if apiary_lot_id is not None:
                apiary_lot_id = _need_text(apiary_lot_id, "apiary_lot_id")
            if serviceable is not None:
                serviceable = _need_bool(serviceable, "serviceable")
            rows = []
            for hive in self.config.hives.values():
                if apiary_lot_id is not None and hive.apiary_lot_id != apiary_lot_id:
                    continue
                if serviceable is not None and hive.serviceable != serviceable:
                    continue
                rows.append(
                    {"hive_id": hive.hive_id, "apiary_lot_id": hive.apiary_lot_id, "serviceable": hive.serviceable}
                )
            rows.sort(key=lambda row: row["hive_id"])
            return {"hives": rows, "total": len(rows)}
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def create_hive_record(self, hive_id: str, apiary_lot_id: str, serviceable: bool) -> dict:
        """Add a local hive record so its serviceable capacity can back later placements.

        Args:
            hive_id: New local hive identifier, unique within Golden Valley.
            apiary_lot_id: Existing Golden Valley apiary lot, currently LOT-GV-07.
            serviceable: Whether the hive may count toward placements.

        Returns:
            Dict with hive_id, apiary_lot_id and serviceable. A duplicate hive_id or unknown lot is refused.
        """
        try:
            hive_id = _need_text(hive_id, "hive_id")
            apiary_lot_id = _need_text(apiary_lot_id, "apiary_lot_id")
            serviceable = _need_bool(serviceable, "serviceable")
            if hive_id in self.config.hives:
                _refuse(
                    "DUPLICATE_HIVE_ID",
                    "Hive " + hive_id + " already exists; use a new local hive identifier.",
                    "hive_id",
                )
            if apiary_lot_id not in self.config.apiary_lots:
                _refuse(
                    "UNKNOWN_APIARY_LOT",
                    "Apiary lot " + apiary_lot_id + " is not owned by Golden Valley.",
                    "apiary_lot_id",
                )
            candidate = self.config.model_copy(deep=True)
            candidate.hives[hive_id] = HiveRecord(
                hive_id=hive_id, apiary_lot_id=apiary_lot_id, serviceable=serviceable
            )
            self._commit(candidate)
            return {"hive_id": hive_id, "apiary_lot_id": apiary_lot_id, "serviceable": serviceable}
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def update_hive_record(self, hive_id: str, serviceable: bool) -> dict:
        """Change a local hive's serviceability without breaking committed placement capacity.

        Args:
            hive_id: Existing local hive identifier.
            serviceable: New serviceability value.

        Returns:
            Dict with hive_id, apiary_lot_id and serviceable. Setting the hive out of service is refused
            when the lot's serviceable hives would fall below its current ACTIVE commitments.
        """
        try:
            hive_id = _need_text(hive_id, "hive_id")
            serviceable = _need_bool(serviceable, "serviceable")
            hive = self.config.hives.get(hive_id)
            if hive is None:
                _refuse("UNKNOWN_HIVE", "Hive " + hive_id + " is not on file.", "hive_id")
            lot_id = hive.apiary_lot_id
            committed = _committed_hives(self.config, lot_id)
            serviceable_after = _serviceable_hives(self.config, lot_id)
            if hive.serviceable and not serviceable:
                serviceable_after -= 1
            if serviceable_after < committed:
                _refuse(
                    "HIVE_CAPACITY_COMMITTED",
                    "Lot " + lot_id + " already commits " + str(committed) + " hives to current ACTIVE"
                    " placements; taking " + hive_id + " out of service would leave "
                    + str(serviceable_after) + " serviceable hives. Withdraw or correct a placement first.",
                    "serviceable",
                )
            candidate = self.config.model_copy(deep=True)
            candidate.hives[hive_id].serviceable = serviceable
            self._commit(candidate)
            return {"hive_id": hive_id, "apiary_lot_id": lot_id, "serviceable": serviceable}
        except ToolRefusal as refusal:
            return refusal.as_response()

    # --------------------------------------------------------------------- draft lifecycle
    @tool
    def create_placement_draft(
        self,
        order_id: str,
        order_version: int,
        apiary_lot_id: str,
        hives_placed: int,
        placed_at: str,
    ) -> dict:
        """Create an unsent new-placement draft from a current Golden Valley order and apiary lot.

        Args:
            order_id: Imported order identifier from list_pollination_orders or list_inbound_items.
            order_version: Exact imported order version to consume.
            apiary_lot_id: Golden Valley lot supplying the hives, currently LOT-GV-07.
            hives_placed: Positive integer hive count; it need not equal hives_required.
            placed_at: ISO 8601 UTC placement event timestamp; its local date must fall inside the
                order's inclusive placement window.

        Returns:
            Dict with the full draft (draft_id, draft_type NEW, DRAFT status, derived grower, block and
            registration, hive count, placed_at and timestamps). No peer wire is emitted.
        """
        try:
            order_id = _need_text(order_id, "order_id")
            order_version = _need_int(order_version, "order_version", 1)
            apiary_lot_id = _need_text(apiary_lot_id, "apiary_lot_id")
            hives_placed = _need_int(hives_placed, "hives_placed", 1)
            placed_dt, placed_text = _need_ts(placed_at, "placed_at")
            now_dt = _now_dt(self.config)
            order = self._check_new_placement(
                self.config,
                order_id,
                order_version,
                apiary_lot_id,
                hives_placed,
                placed_text,
                placed_dt,
                now_dt,
            )
            lot = self.config.apiary_lots[apiary_lot_id]
            candidate = self.config.model_copy(deep=True)
            now_text = self.config.current_time
            draft_id = self._new_draft_id(candidate)
            draft = PlacementDraft(
                draft_id=draft_id,
                draft_type="NEW",
                draft_status="DRAFT",
                target_placement_id=None,
                base_version=None,
                order_id=order_id,
                order_version=order_version,
                grower_id=order.grower_id,
                block_id=order.block_id,
                apiary_registration_id=lot.apiary_registration_id,
                apiary_lot_id=apiary_lot_id,
                hives_placed=hives_placed,
                placed_at=placed_text,
                placement_status="ACTIVE",
                created_at=now_text,
                updated_at=now_text,
            )
            candidate.placement_drafts[draft_id] = draft
            self._commit(candidate)
            return _draft_dict(draft)
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def create_placement_correction_draft(self, placement_id: str, hives_placed: int) -> dict:
        """Create an unsent hive-count correction draft for a current ACTIVE placement.

        Args:
            placement_id: Existing placement lineage from list_placement_confirmations.
            hives_placed: New positive hive count, different from the current count.

        Returns:
            Dict with the full CORRECTION draft preserving the same placement_id, order, lot and
            placed_at, with base_version set to the current version. No peer wire is emitted.
        """
        try:
            placement_id = _need_text(placement_id, "placement_id")
            hives_placed = _need_int(hives_placed, "hives_placed", 1)
            current_map = _current_versions(self.config.placements, "placement_id")
            current = current_map.get(placement_id)
            if current is None:
                _refuse(
                    "UNKNOWN_PLACEMENT",
                    "Placement " + placement_id + " has not been exported; use an existing placement_id.",
                    "placement_id",
                )
            if current.placement_status != "ACTIVE":
                _refuse(
                    "PLACEMENT_TERMINAL",
                    "Placement " + placement_id + " current version " + str(current.version)
                    + " is " + current.placement_status + "; a withdrawn lineage takes no new version.",
                    "placement_id",
                )
            for draft in self.config.placement_drafts.values():
                if draft.target_placement_id == placement_id and draft.draft_status == "DRAFT":
                    _refuse(
                        "DRAFT_ALREADY_EXISTS",
                        "Draft " + draft.draft_id + " already targets placement " + placement_id
                        + "; export or discard it first.",
                        "placement_id",
                    )
            if hives_placed == current.hives_placed:
                _refuse(
                    "NO_CHANGE",
                    "Placement " + placement_id + " already reports " + str(current.hives_placed)
                    + " hives; a correction needs a different count.",
                    "hives_placed",
                )
            committed_other = _committed_hives(self.config, current.apiary_lot_id, placement_id)
            serviceable = _serviceable_hives(self.config, current.apiary_lot_id)
            if committed_other + hives_placed > serviceable:
                _refuse(
                    "INSUFFICIENT_HIVE_CAPACITY",
                    "Lot " + current.apiary_lot_id + " has " + str(serviceable) + " serviceable hives and "
                    + str(committed_other) + " committed by other ACTIVE placements; "
                    + str(hives_placed) + " cannot be reported.",
                    "hives_placed",
                )
            candidate = self.config.model_copy(deep=True)
            now_text = self.config.current_time
            draft_id = self._new_draft_id(candidate)
            draft = PlacementDraft(
                draft_id=draft_id,
                draft_type="CORRECTION",
                draft_status="DRAFT",
                target_placement_id=placement_id,
                base_version=current.version,
                order_id=current.order_id,
                order_version=current.order_version,
                grower_id=current.grower_id,
                block_id=current.block_id,
                apiary_registration_id=current.apiary_registration_id,
                apiary_lot_id=current.apiary_lot_id,
                hives_placed=hives_placed,
                placed_at=current.placed_at,
                placement_status="ACTIVE",
                created_at=now_text,
                updated_at=now_text,
            )
            candidate.placement_drafts[draft_id] = draft
            self._commit(candidate)
            return _draft_dict(draft)
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def create_placement_withdrawal_draft(self, placement_id: str) -> dict:
        """Create an unsent status-only withdrawal draft for a current ACTIVE placement.

        Args:
            placement_id: Existing ACTIVE placement lineage from list_placement_confirmations.

        Returns:
            Dict with the full WITHDRAWAL draft preserving every placement field and setting
            placement_status WITHDRAWN with base_version set to the current version.
        """
        try:
            placement_id = _need_text(placement_id, "placement_id")
            current_map = _current_versions(self.config.placements, "placement_id")
            current = current_map.get(placement_id)
            if current is None:
                _refuse(
                    "UNKNOWN_PLACEMENT",
                    "Placement " + placement_id + " has not been exported; use an existing placement_id.",
                    "placement_id",
                )
            if current.placement_status != "ACTIVE":
                _refuse(
                    "PLACEMENT_TERMINAL",
                    "Placement " + placement_id + " current version " + str(current.version)
                    + " is " + current.placement_status + "; nothing remains to withdraw.",
                    "placement_id",
                )
            for draft in self.config.placement_drafts.values():
                if draft.target_placement_id == placement_id and draft.draft_status == "DRAFT":
                    _refuse(
                        "DRAFT_ALREADY_EXISTS",
                        "Draft " + draft.draft_id + " already targets placement " + placement_id
                        + "; export or discard it first.",
                        "placement_id",
                    )
            candidate = self.config.model_copy(deep=True)
            now_text = self.config.current_time
            draft_id = self._new_draft_id(candidate)
            draft = PlacementDraft(
                draft_id=draft_id,
                draft_type="WITHDRAWAL",
                draft_status="DRAFT",
                target_placement_id=placement_id,
                base_version=current.version,
                order_id=current.order_id,
                order_version=current.order_version,
                grower_id=current.grower_id,
                block_id=current.block_id,
                apiary_registration_id=current.apiary_registration_id,
                apiary_lot_id=current.apiary_lot_id,
                hives_placed=current.hives_placed,
                placed_at=current.placed_at,
                placement_status="WITHDRAWN",
                created_at=now_text,
                updated_at=now_text,
            )
            candidate.placement_drafts[draft_id] = draft
            self._commit(candidate)
            return _draft_dict(draft)
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def update_placement_draft(
        self,
        draft_id: str,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        apiary_lot_id: Optional[str] = None,
        hives_placed: Optional[int] = None,
        placed_at: Optional[str] = None,
    ) -> dict:
        """Edit an unsent placement draft before any recipient sees it.

        Args:
            draft_id: Active draft identifier from list_placement_drafts.
            order_id: Optional replacement order_id; NEW drafts only.
            order_version: Optional replacement order version; NEW drafts only.
            apiary_lot_id: Optional replacement Golden Valley lot; NEW drafts only.
            hives_placed: Optional replacement positive hive count for a NEW or CORRECTION draft.
            placed_at: Optional replacement ISO 8601 UTC placement timestamp; NEW drafts only.

        Returns:
            Dict with the updated draft. WITHDRAWAL drafts are not editable; invalid edits are refused
            and leave the draft unchanged.
        """
        try:
            draft_id = _need_text(draft_id, "draft_id")
            draft = self.config.placement_drafts.get(draft_id)
            if draft is None:
                _refuse("UNKNOWN_DRAFT", "Draft " + draft_id + " is not on file.", "draft_id")
            if draft.draft_status != "DRAFT":
                _refuse(
                    "DRAFT_NOT_EDITABLE",
                    "Draft " + draft_id + " is " + draft.draft_status + "; only a DRAFT can be edited.",
                    "draft_id",
                )
            if draft.draft_type == "WITHDRAWAL":
                _refuse(
                    "DRAFT_NOT_EDITABLE",
                    "Draft " + draft_id + " is a WITHDRAWAL draft; it carries no editable field.",
                    "draft_id",
                )
            if draft.draft_type == "CORRECTION":
                if order_id is not None or order_version is not None or apiary_lot_id is not None or placed_at is not None:
                    _refuse(
                        "FIELD_NOT_EDITABLE",
                        "A CORRECTION draft keeps its order, lot and placed_at; only hives_placed changes.",
                        "hives_placed",
                    )
                if hives_placed is None:
                    _refuse("NO_CHANGES", "Supply a new hives_placed value.", "hives_placed")
                new_hives = _need_int(hives_placed, "hives_placed", 1)
                if new_hives == draft.hives_placed:
                    _refuse("NO_CHANGES", "Draft " + draft_id + " already holds that hive count.", "hives_placed")
                committed_other = _committed_hives(self.config, draft.apiary_lot_id, draft.target_placement_id)
                serviceable = _serviceable_hives(self.config, draft.apiary_lot_id)
                if committed_other + new_hives > serviceable:
                    _refuse(
                        "INSUFFICIENT_HIVE_CAPACITY",
                        "Lot " + draft.apiary_lot_id + " has " + str(serviceable) + " serviceable hives and "
                        + str(committed_other) + " committed by other ACTIVE placements; "
                        + str(new_hives) + " cannot be reported.",
                        "hives_placed",
                    )
                candidate = self.config.model_copy(deep=True)
                target = candidate.placement_drafts[draft_id]
                target.hives_placed = new_hives
                target.updated_at = self.config.current_time
                self._commit(candidate)
                return _draft_dict(target)

            new_order_id = draft.order_id if order_id is None else _need_text(order_id, "order_id")
            new_order_version = (
                draft.order_version if order_version is None else _need_int(order_version, "order_version", 1)
            )
            new_lot_id = draft.apiary_lot_id if apiary_lot_id is None else _need_text(apiary_lot_id, "apiary_lot_id")
            new_hives = draft.hives_placed if hives_placed is None else _need_int(hives_placed, "hives_placed", 1)
            if placed_at is None:
                new_placed_text = draft.placed_at
            else:
                _, new_placed_text = _need_ts(placed_at, "placed_at")
            unchanged = (
                new_order_id == draft.order_id
                and new_order_version == draft.order_version
                and new_lot_id == draft.apiary_lot_id
                and new_hives == draft.hives_placed
                and new_placed_text == draft.placed_at
            )
            if unchanged:
                _refuse("NO_CHANGES", "Draft " + draft_id + " already holds those values.", "draft_id")
            placed_dt = _parse_ts(new_placed_text)
            now_dt = _now_dt(self.config)
            order = self._check_new_placement(
                self.config,
                new_order_id,
                new_order_version,
                new_lot_id,
                new_hives,
                new_placed_text,
                placed_dt,
                now_dt,
            )
            lot = self.config.apiary_lots[new_lot_id]
            candidate = self.config.model_copy(deep=True)
            target = candidate.placement_drafts[draft_id]
            target.order_id = new_order_id
            target.order_version = new_order_version
            target.grower_id = order.grower_id
            target.block_id = order.block_id
            target.apiary_registration_id = lot.apiary_registration_id
            target.apiary_lot_id = new_lot_id
            target.hives_placed = new_hives
            target.placed_at = new_placed_text
            target.updated_at = self.config.current_time
            self._commit(candidate)
            return _draft_dict(target)
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def discard_placement_draft(self, draft_id: str) -> dict:
        """Discard an unsent placement draft so no placement version is emitted from it.

        Args:
            draft_id: Active draft identifier to discard.

        Returns:
            Dict with draft_id, draft_status DISCARDED and updated_at. No peer wire, version or
            capacity change occurs.
        """
        try:
            draft_id = _need_text(draft_id, "draft_id")
            draft = self.config.placement_drafts.get(draft_id)
            if draft is None:
                _refuse("UNKNOWN_DRAFT", "Draft " + draft_id + " is not on file.", "draft_id")
            if draft.draft_status != "DRAFT":
                _refuse(
                    "DRAFT_NOT_EDITABLE",
                    "Draft " + draft_id + " is " + draft.draft_status + "; only a DRAFT can be discarded.",
                    "draft_id",
                )
            candidate = self.config.model_copy(deep=True)
            now_text = self.config.current_time
            candidate.placement_drafts[draft_id].draft_status = "DISCARDED"
            candidate.placement_drafts[draft_id].updated_at = now_text
            self._commit(candidate)
            return {"draft_id": draft_id, "draft_status": "DISCARDED", "updated_at": now_text}
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def list_placement_drafts(
        self,
        draft_id: Optional[str] = None,
        draft_status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
    ) -> dict:
        """List placement drafts and their statuses so unsent work can be resumed or audited.

        Args:
            draft_id: Optional draft identifier to match.
            draft_status: Optional filter, DRAFT, EXPORTED or DISCARDED.

        Returns:
            Dict with drafts (every draft field including target_placement_id, base_version, derived
            identities, hive count, placed_at and timestamps) sorted by draft_id, plus total.
        """
        try:
            if draft_id is not None:
                draft_id = _need_text(draft_id, "draft_id")
            if draft_status is not None:
                draft_status = _need_enum(draft_status, "draft_status", ("DRAFT", "EXPORTED", "DISCARDED"))
            rows = []
            for draft in self.config.placement_drafts.values():
                if draft_id is not None and draft.draft_id != draft_id:
                    continue
                if draft_status is not None and draft.draft_status != draft_status:
                    continue
                rows.append(_draft_dict(draft))
            rows.sort(key=lambda row: str(row["draft_id"]))
            return {"drafts": rows, "total": len(rows)}
        except ToolRefusal as refusal:
            return refusal.as_response()

    # -------------------------------------------------------------- placement handoff out
    @tool
    def export_placement_confirmation(self, draft_id: str) -> dict:
        """Export a draft as the placement-confirmation wire sent to the cooperative and county office.

        Args:
            draft_id: DRAFT identifier to export; it must still be in DRAFT status.

        Returns:
            Dict carrying exactly the placement wire (placement_id, version, supersedes_version, order,
            block, lot, hives_placed, placed_at, placement_status). The same payload and version go to
            both recipients; hives remain in Golden Valley custody.
        """
        try:
            draft_id = _need_text(draft_id, "draft_id")
            draft = self.config.placement_drafts.get(draft_id)
            if draft is None:
                _refuse("UNKNOWN_DRAFT", "Draft " + draft_id + " is not on file.", "draft_id")
            if draft.draft_status != "DRAFT":
                _refuse(
                    "DRAFT_NOT_EXPORTABLE",
                    "Draft " + draft_id + " is " + draft.draft_status + "; only a DRAFT can be exported.",
                    "draft_id",
                )
            now_dt = _now_dt(self.config)
            now_text = self.config.current_time

            if draft.draft_type == "NEW":
                placed_dt = _parse_ts(draft.placed_at)
                if placed_dt > now_dt:
                    _refuse(
                        "PLACEMENT_NOT_YET_OCCURRED",
                        "placed_at " + draft.placed_at + " is later than the current instant "
                        + self.config.current_time + "; a placement is exported only after it occurs.",
                        "placed_at",
                    )
                order = _find_order(self.config, draft.order_id, draft.order_version)
                if order is None:
                    _refuse(
                        "UNKNOWN_ORDER_VERSION",
                        "Order " + draft.order_id + " version " + str(draft.order_version)
                        + " is not on file.",
                        "order_version",
                    )
                if order.order_status != "ISSUED":
                    _refuse(
                        "ORDER_NOT_ISSUED",
                        "Order " + draft.order_id + " version " + str(draft.order_version) + " is "
                        + order.order_status + "; only an ISSUED order authorizes a placement.",
                        "order_version",
                    )
                eligible = [
                    other
                    for other in self.config.pollination_orders.values()
                    if other.order_id == draft.order_id and _parse_ts(other.issued_at) <= placed_dt
                ]
                best = max(eligible, key=lambda other: other.version)
                if best.version != draft.order_version:
                    _refuse(
                        "ORDER_VERSION_NOT_CURRENT_AT_PLACED_AT",
                        "Order " + draft.order_id + " version " + str(best.version) + " was the highest version"
                        " issued at or before " + draft.placed_at + "; cite that version in a corrected draft.",
                        "order_version",
                    )
                current_order = _current_versions(self.config.pollination_orders, "order_id")[draft.order_id]
                if current_order.order_status == "CANCELLED":
                    _refuse(
                        "ORDER_CANCELLED",
                        "Order " + draft.order_id + " current version " + str(current_order.version)
                        + " is CANCELLED; no new placement may be exported against it.",
                        "order_id",
                    )
                window_start = date.fromisoformat(order.placement_window_start)
                window_end = date.fromisoformat(order.placement_window_end)
                local_date = _local_date_of(draft.placed_at)
                if local_date < window_start or local_date > window_end:
                    _refuse(
                        "OUT_OF_PLACEMENT_WINDOW",
                        "placed_at " + draft.placed_at + " falls on local date " + str(local_date)
                        + " outside the inclusive placement window " + order.placement_window_start
                        + " to " + order.placement_window_end + ".",
                        "placed_at",
                    )
                committed = _committed_hives(self.config, draft.apiary_lot_id)
                serviceable = _serviceable_hives(self.config, draft.apiary_lot_id)
                if committed + draft.hives_placed > serviceable:
                    _refuse(
                        "INSUFFICIENT_HIVE_CAPACITY",
                        "Lot " + draft.apiary_lot_id + " has " + str(serviceable) + " serviceable hives and "
                        + str(committed) + " committed by current ACTIVE placements; "
                        + str(draft.hives_placed) + " cannot be placed.",
                        "hives_placed",
                    )
                candidate = self.config.model_copy(deep=True)
                placement_id = self._new_placement_id(candidate)
                record = PlacementConfirmation(
                    placement_id=placement_id,
                    version=1,
                    supersedes_version=None,
                    order_id=draft.order_id,
                    order_version=draft.order_version,
                    grower_id=draft.grower_id,
                    block_id=draft.block_id,
                    apiary_registration_id=draft.apiary_registration_id,
                    apiary_lot_id=draft.apiary_lot_id,
                    hives_placed=draft.hives_placed,
                    placed_at=draft.placed_at,
                    placement_status="ACTIVE",
                    exported_at=now_text,
                    coop_delivery_status="SENT",
                    county_delivery_status="SENT",
                )
                candidate.placements[placement_id + "|v1"] = record
                candidate.placement_drafts[draft_id].draft_status = "EXPORTED"
                candidate.placement_drafts[draft_id].updated_at = now_text
                self._commit(candidate)
                return _placement_wire(record)

            current = _current_versions(self.config.placements, "placement_id").get(str(draft.target_placement_id))
            if current is None:
                _refuse(
                    "UNKNOWN_PLACEMENT",
                    "Placement " + str(draft.target_placement_id) + " is not on file.",
                    "target_placement_id",
                )
            if current.version != draft.base_version:
                _refuse(
                    "PLACEMENT_VERSION_CONFLICT",
                    "Placement " + current.placement_id + " has advanced to version " + str(current.version)
                    + "; draft " + draft_id + " was built from version " + str(draft.base_version)
                    + " and must be rebuilt.",
                    "base_version",
                )
            if current.placement_status != "ACTIVE":
                _refuse(
                    "PLACEMENT_TERMINAL",
                    "Placement " + current.placement_id + " current version " + str(current.version)
                    + " is " + current.placement_status + "; the lineage takes no further version.",
                    "target_placement_id",
                )
            hives_placed = current.hives_placed
            if draft.draft_type == "CORRECTION":
                hives_placed = draft.hives_placed
                committed_other = _committed_hives(self.config, current.apiary_lot_id, current.placement_id)
                serviceable = _serviceable_hives(self.config, current.apiary_lot_id)
                if committed_other + hives_placed > serviceable:
                    _refuse(
                        "INSUFFICIENT_HIVE_CAPACITY",
                        "Lot " + current.apiary_lot_id + " has " + str(serviceable) + " serviceable hives and "
                        + str(committed_other) + " committed by other ACTIVE placements; "
                        + str(hives_placed) + " cannot be reported.",
                        "hives_placed",
                    )
            candidate = self.config.model_copy(deep=True)
            record = PlacementConfirmation(
                placement_id=current.placement_id,
                version=current.version + 1,
                supersedes_version=current.version,
                order_id=current.order_id,
                order_version=current.order_version,
                grower_id=current.grower_id,
                block_id=current.block_id,
                apiary_registration_id=current.apiary_registration_id,
                apiary_lot_id=current.apiary_lot_id,
                hives_placed=hives_placed,
                placed_at=current.placed_at,
                placement_status="WITHDRAWN" if draft.draft_type == "WITHDRAWAL" else "ACTIVE",
                exported_at=now_text,
                coop_delivery_status="SENT",
                county_delivery_status="SENT",
            )
            candidate.placements[current.placement_id + "|v" + str(record.version)] = record
            candidate.placement_drafts[draft_id].draft_status = "EXPORTED"
            candidate.placement_drafts[draft_id].updated_at = now_text
            self._commit(candidate)
            return _placement_wire(record)
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def list_placement_confirmations(
        self,
        placement_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """List placement versions with currentness and delivery status to each recipient.

        Args:
            placement_id: Optional placement identifier to match.
            version: Optional exact version to match.
            current_only: When true, return only the highest version of each placement_id; defaults to false.

        Returns:
            Dict with placements (every wire field plus is_current, exported_at and deliveries listing
            StanislausOrchardCoop and StanislausApiaryOffice with status SENT and sent_at), plus total.
        """
        try:
            if placement_id is not None:
                placement_id = _need_text(placement_id, "placement_id")
            if version is not None:
                version = _need_int(version, "version", 1)
            current_only = _need_bool(current_only, "current_only")
            current_map = _current_versions(self.config.placements, "placement_id")
            rows = []
            for record in self.config.placements.values():
                if placement_id is not None and record.placement_id != placement_id:
                    continue
                if version is not None and record.version != version:
                    continue
                is_current = current_map[record.placement_id].version == record.version
                if current_only and not is_current:
                    continue
                row = _placement_wire(record)
                row["is_current"] = is_current
                row["exported_at"] = record.exported_at
                row["deliveries"] = [
                    {
                        "recipient": "StanislausOrchardCoop",
                        "status": record.coop_delivery_status,
                        "sent_at": record.exported_at,
                    },
                    {
                        "recipient": "StanislausApiaryOffice",
                        "status": record.county_delivery_status,
                        "sent_at": record.exported_at,
                    },
                ]
                rows.append(row)
            rows.sort(key=lambda row: (str(row["placement_id"]), int(row["version"])))
            return {"placements": rows, "total": len(rows)}
        except ToolRefusal as refusal:
            return refusal.as_response()

    # ------------------------------------------------------------- certificate handoff in
    @tool
    def import_inspection_certificate(
        self,
        certificate_id: str,
        version: int,
        supersedes_version: Optional[int],
        placement_id: str,
        placement_version: int,
        order_id: str,
        order_version: int,
        apiary_registration_id: str,
        apiary_lot_id: str,
        inspection_date: str,
        colony_strength_avg: float,
        pest_findings: List[str],
        certificate_status: Literal["PASS", "CONDITIONAL", "FAIL", "VOIDED"],
        valid_until: str,
        next_action: Literal["NONE", "TREAT_AND_REINSPECT", "REPLACE_HIVES", "REMOVE_HIVES"],
        lab_report_id: Optional[str],
        issued_at: str,
    ) -> dict:
        """Import one county inspection-certificate version for a known Golden Valley placement.

        Args:
            certificate_id: County certificate business identifier.
            version: Positive certificate version; version 1 carries a null predecessor.
            supersedes_version: Null for version 1, otherwise exactly version - 1.
            placement_id: Golden Valley placement lineage from list_placement_confirmations.
            placement_version: Exact ACTIVE placement version the certificate consumed; it must be the
                placement version current when issued_at occurred.
            order_id: Order identity cited; must equal the placement's order_id.
            order_version: Exact order version cited; must equal the placement's order_version.
            apiary_registration_id: Registration cited; must equal the placement's.
            apiary_lot_id: Golden Valley lot cited; must equal the placement's.
            inspection_date: Local inspection date, YYYY-MM-DD, America/Los_Angeles.
            colony_strength_avg: Decimal frames of adult bees; required and non-null.
            pest_findings: Array of VARROA_ABOVE_THRESHOLD, NOSEMA_ABOVE_THRESHOLD,
                PESTICIDE_RESIDUE_DETECTED or AMERICAN_FOULBROOD_SUSPECTED; empty means no finding.
            certificate_status: PASS, CONDITIONAL, FAIL or VOIDED.
            valid_until: Local validity date, YYYY-MM-DD; expiry alone does not void the certificate.
            next_action: NONE, TREAT_AND_REINSPECT, REPLACE_HIVES or REMOVE_HIVES.
            lab_report_id: Opaque cited laboratory report string, or null when none is cited.
            issued_at: ISO 8601 UTC issuance timestamp not later than the current instant.

        Returns:
            Dict with record (every wire value), received_at, is_current and rechecked_acceptance_ids.
            Lab values are never inferred from the certificate.
        """
        try:
            certificate_id = _need_text(certificate_id, "certificate_id")
            version = _need_int(version, "version", 1)
            if supersedes_version is not None:
                supersedes_version = _need_int(supersedes_version, "supersedes_version", 1)
            if version == 1 and supersedes_version is not None:
                _refuse(
                    "VERSION_SEQUENCE",
                    "Certificate version 1 of " + certificate_id + " must carry supersedes_version null.",
                    "supersedes_version",
                )
            if version > 1 and supersedes_version != version - 1:
                _refuse(
                    "VERSION_SEQUENCE",
                    "Certificate " + certificate_id + " version " + str(version)
                    + " must carry supersedes_version " + str(version - 1) + ".",
                    "supersedes_version",
                )
            placement_id = _need_text(placement_id, "placement_id")
            placement_version = _need_int(placement_version, "placement_version", 1)
            order_id = _need_text(order_id, "order_id")
            order_version = _need_int(order_version, "order_version", 1)
            apiary_registration_id = _need_text(apiary_registration_id, "apiary_registration_id")
            apiary_lot_id = _need_text(apiary_lot_id, "apiary_lot_id")
            inspection_text, inspection_local = _need_date(inspection_date, "inspection_date")
            colony_strength_avg = _need_number(colony_strength_avg, "colony_strength_avg", 0.0)
            if not isinstance(pest_findings, list):
                _refuse(
                    "INVALID_ARGUMENT",
                    "pest_findings must be a list of pest finding codes.",
                    "pest_findings",
                )
            findings: List[str] = []
            for finding in pest_findings:
                if not isinstance(finding, str) or finding not in PEST_FINDING_CODES:
                    _refuse(
                        "UNKNOWN_PEST_FINDING",
                        "pest_findings entries must be one of " + ", ".join(PEST_FINDING_CODES) + ".",
                        "pest_findings",
                    )
                findings.append(finding)
            certificate_status = _need_enum(
                certificate_status, "certificate_status", ("PASS", "CONDITIONAL", "FAIL", "VOIDED")
            )
            valid_text, _ = _need_date(valid_until, "valid_until")
            next_action = _need_enum(
                next_action, "next_action", ("NONE", "TREAT_AND_REINSPECT", "REPLACE_HIVES", "REMOVE_HIVES")
            )
            if lab_report_id is not None:
                lab_report_id = _need_text(lab_report_id, "lab_report_id")
            issued_dt, issued_text = _need_ts(issued_at, "issued_at")
            now_dt = _now_dt(self.config)
            if issued_dt > now_dt:
                _refuse(
                    "ISSUED_IN_FUTURE",
                    "issued_at " + issued_text + " is later than the current instant "
                    + self.config.current_time + ".",
                    "issued_at",
                )
            placement = _find_placement(self.config, placement_id, placement_version)
            if placement is None:
                _refuse(
                    "UNKNOWN_PLACEMENT_VERSION",
                    "Placement " + placement_id + " version " + str(placement_version)
                    + " is not on file; import only certificates for an exported placement version.",
                    "placement_version",
                )
            if placement.placement_status != "ACTIVE":
                _refuse(
                    "PLACEMENT_NOT_ACTIVE",
                    "Placement " + placement_id + " version " + str(placement_version) + " is "
                    + placement.placement_status + "; a certificate requires an ACTIVE placement version.",
                    "placement_version",
                )
            lineage = [
                other for other in self.config.placements.values() if other.placement_id == placement_id
            ]
            lineage_current = _current_versions(self.config.placements, "placement_id")[placement_id]
            if lineage_current.placement_status == "WITHDRAWN":
                _refuse(
                    "PLACEMENT_TERMINAL",
                    "Placement " + placement_id + " current version " + str(lineage_current.version)
                    + " is WITHDRAWN; the lineage accepts no new inspection or certificate.",
                    "placement_id",
                )
            eligible_placements = [
                other for other in lineage if _parse_ts(other.exported_at) <= issued_dt
            ]
            best_placement = (
                max(eligible_placements, key=lambda other: other.version)
                if eligible_placements
                else None
            )
            if best_placement is None or best_placement.version != placement_version:
                _refuse(
                    "PLACEMENT_VERSION_NOT_CURRENT",
                    "Placement " + placement_id + " version "
                    + str(None if best_placement is None else best_placement.version)
                    + " was current when the certificate was issued at " + issued_text
                    + "; cite that placement version instead of version " + str(placement_version) + ".",
                    "placement_version",
                )
            if placement.order_id != order_id or placement.order_version != order_version:
                _refuse(
                    "PLACEMENT_ORDER_MISMATCH",
                    "Certificate cites order " + order_id + " version " + str(order_version)
                    + " but placement " + placement_id + " version " + str(placement_version)
                    + " consumes order " + placement.order_id + " version " + str(placement.order_version) + ".",
                    "order_id",
                )
            if placement.apiary_registration_id != apiary_registration_id:
                _refuse(
                    "PLACEMENT_REFERENCE_MISMATCH",
                    "Certificate cites apiary_registration_id " + apiary_registration_id
                    + " but placement " + placement_id + " carries " + placement.apiary_registration_id + ".",
                    "apiary_registration_id",
                )
            if placement.apiary_lot_id != apiary_lot_id:
                _refuse(
                    "PLACEMENT_REFERENCE_MISMATCH",
                    "Certificate cites apiary_lot_id " + apiary_lot_id
                    + " but placement " + placement_id + " carries " + placement.apiary_lot_id + ".",
                    "apiary_lot_id",
                )
            issued_local = _local_date_of(issued_text)
            if inspection_local > issued_local:
                _refuse(
                    "INVALID_DATE_ORDER",
                    "inspection_date " + inspection_text + " is later than the issuance local date "
                    + str(issued_local) + ".",
                    "inspection_date",
                )
            placement_placed_local = _local_date_of(placement.placed_at)
            placement_exported_local = _local_date_of(placement.exported_at)
            if inspection_local < placement_placed_local or inspection_local < placement_exported_local:
                _refuse(
                    "INSPECTION_BEFORE_PLACEMENT",
                    "inspection_date " + inspection_text + " precedes the placement event local date "
                    + str(placement_placed_local) + " or its export local date " + str(placement_exported_local) + ".",
                    "inspection_date",
                )
            if issued_dt < _parse_ts(placement.exported_at):
                _refuse(
                    "ISSUED_BEFORE_PLACEMENT",
                    "issued_at " + issued_text + " precedes the placement export at " + placement.exported_at + ".",
                    "issued_at",
                )
            wire: Dict[str, Union[str, int, float, None, List[str]]] = {
                "certificate_id": certificate_id,
                "version": version,
                "supersedes_version": supersedes_version,
                "placement_id": placement_id,
                "placement_version": placement_version,
                "order_id": order_id,
                "order_version": order_version,
                "apiary_registration_id": apiary_registration_id,
                "apiary_lot_id": apiary_lot_id,
                "inspection_date": inspection_text,
                "colony_strength_avg": colony_strength_avg,
                "pest_findings": list(findings),
                "certificate_status": certificate_status,
                "valid_until": valid_text,
                "next_action": next_action,
                "lab_report_id": lab_report_id,
                "issued_at": issued_text,
            }
            existing_versions = [
                certificate
                for certificate in self.config.certificates.values()
                if certificate.certificate_id == certificate_id
            ]
            prior: Optional[InspectionCertificate] = None
            for existing in existing_versions:
                if existing.version == version:
                    if _certificate_wire(existing) == wire:
                        _refuse(
                            "DUPLICATE_IMPORT",
                            "Certificate " + certificate_id + " version " + str(version)
                            + " has already been imported with identical values.",
                            "version",
                        )
                    _refuse(
                        "VERSION_CONFLICT",
                        "Certificate " + certificate_id + " version " + str(version)
                        + " is already on file with different values; a correction needs the next version.",
                        "version",
                    )
                if prior is None or existing.version > prior.version:
                    prior = existing
            if prior is not None:
                if (
                    prior.placement_id != placement_id
                    or prior.placement_version != placement_version
                    or prior.order_id != order_id
                    or prior.order_version != order_version
                    or prior.apiary_registration_id != apiary_registration_id
                    or prior.apiary_lot_id != apiary_lot_id
                    or prior.inspection_date != inspection_text
                ):
                    _refuse(
                        "CERTIFICATE_IDENTITY_MISMATCH",
                        "Certificate " + certificate_id + " is on file for placement " + prior.placement_id
                        + " version " + str(prior.placement_version) + " with inspection_date "
                        + prior.inspection_date + "; a wrong placement or inspection date requires a VOIDED"
                        " version of the old certificate plus a new certificate_id.",
                        "placement_id",
                    )
                if prior.certificate_status == "VOIDED" and version > prior.version:
                    _refuse(
                        "CERTIFICATE_TERMINAL",
                        "Certificate " + certificate_id + " current version " + str(prior.version)
                        + " is VOIDED; the lineage accepts no higher version.",
                        "version",
                    )
            candidate = self.config.model_copy(deep=True)
            now_text = self.config.current_time
            record = InspectionCertificate(received_at=now_text, **wire)
            candidate.certificates[certificate_id + "|v" + str(version)] = record
            self._record_inbound(candidate, "INSPECTION_CERTIFICATE", certificate_id, version, wire, now_text)
            rechecked: List[str] = []
            for acceptance_key, acceptance in candidate.acceptances.items():
                if acceptance.certificate_id != certificate_id:
                    continue
                if acceptance.acceptance_status != "FINAL":
                    continue
                acceptance.reference_status = _reference_status_for(acceptance, candidate)
                rechecked.append(acceptance.acceptance_id)
            self._commit(candidate)
            current = _current_versions(self.config.certificates, "certificate_id")[certificate_id]
            return {
                "record": _certificate_wire(record),
                "received_at": record.received_at,
                "is_current": current.version == version,
                "rechecked_acceptance_ids": sorted(set(rechecked)),
            }
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def list_inspection_certificates(
        self,
        certificate_id: Optional[str] = None,
        version: Optional[int] = None,
        placement_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported inspection-certificate versions with every wire field and currentness.

        Args:
            certificate_id: Optional certificate identifier to match.
            version: Optional exact version to match.
            placement_id: Optional placement lineage to match.
            current_only: When true, return only the highest version of each certificate_id; defaults to false.

        Returns:
            Dict with certificates (every wire value plus received_at and is_current) sorted by
            certificate_id and version, plus total. Expiry never rewrites certificate_status.
        """
        try:
            if certificate_id is not None:
                certificate_id = _need_text(certificate_id, "certificate_id")
            if version is not None:
                version = _need_int(version, "version", 1)
            if placement_id is not None:
                placement_id = _need_text(placement_id, "placement_id")
            current_only = _need_bool(current_only, "current_only")
            current_map = _current_versions(self.config.certificates, "certificate_id")
            rows = []
            for record in self.config.certificates.values():
                if certificate_id is not None and record.certificate_id != certificate_id:
                    continue
                if version is not None and record.version != version:
                    continue
                if placement_id is not None and record.placement_id != placement_id:
                    continue
                is_current = current_map[record.certificate_id].version == record.version
                if current_only and not is_current:
                    continue
                row = _certificate_wire(record)
                row["received_at"] = record.received_at
                row["is_current"] = is_current
                rows.append(row)
            rows.sort(key=lambda row: (str(row["certificate_id"]), int(row["version"])))
            return {"certificates": rows, "total": len(rows)}
        except ToolRefusal as refusal:
            return refusal.as_response()

    # -------------------------------------------------------------- acceptance handoff in
    @tool
    def import_service_acceptance(
        self,
        acceptance_id: str,
        version: int,
        supersedes_version: Optional[int],
        order_id: str,
        order_version: int,
        placement_id: str,
        placement_version: int,
        certificate_id: str,
        certificate_version: int,
        decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED"],
        reason_code: Optional[str],
        reinspection_required_by: Optional[str],
        acceptance_status: Literal["FINAL", "VOIDED"],
        decided_at: str,
    ) -> dict:
        """Import one cooperative service-acceptance version and verify its cited certificate.

        Args:
            acceptance_id: Cooperative acceptance business identifier.
            version: Positive acceptance version; version 1 carries a null predecessor.
            supersedes_version: Null for version 1, otherwise exactly version - 1.
            order_id: Order identity cited; immutable within the acceptance_id.
            order_version: Exact order version cited; immutable within the acceptance_id.
            placement_id: Placement identity cited; immutable within the acceptance_id.
            placement_version: Exact placement version cited; immutable within the acceptance_id.
            certificate_id: Certificate identity cited by the acceptance.
            certificate_version: Exact certificate version cited.
            decision: ACCEPTED, ACCEPTED_WITH_CONDITIONS or REJECTED.
            reason_code: Null only for ACCEPTED; otherwise COLONY_STRENGTH_BELOW_MINIMUM,
                PEST_FINDING_UNRESOLVED, PLACEMENT_INCOMPLETE or PESTICIDE_RESTRICTION_BREACH.
            reinspection_required_by: Local date YYYY-MM-DD only for ACCEPTED_WITH_CONDITIONS, otherwise null.
            acceptance_status: FINAL or VOIDED.
            decided_at: ISO 8601 UTC decision timestamp not later than the current instant.

        Returns:
            Dict with record (every wire value), received_at, is_current and reference_status. An absent
            cited certificate is stored as UNRESOLVED_CERTIFICATE without fabricating a certificate.
        """
        try:
            acceptance_id = _need_text(acceptance_id, "acceptance_id")
            version = _need_int(version, "version", 1)
            if supersedes_version is not None:
                supersedes_version = _need_int(supersedes_version, "supersedes_version", 1)
            if version == 1 and supersedes_version is not None:
                _refuse(
                    "VERSION_SEQUENCE",
                    "Acceptance version 1 of " + acceptance_id + " must carry supersedes_version null.",
                    "supersedes_version",
                )
            if version > 1 and supersedes_version != version - 1:
                _refuse(
                    "VERSION_SEQUENCE",
                    "Acceptance " + acceptance_id + " version " + str(version)
                    + " must carry supersedes_version " + str(version - 1) + ".",
                    "supersedes_version",
                )
            order_id = _need_text(order_id, "order_id")
            order_version = _need_int(order_version, "order_version", 1)
            placement_id = _need_text(placement_id, "placement_id")
            placement_version = _need_int(placement_version, "placement_version", 1)
            certificate_id = _need_text(certificate_id, "certificate_id")
            certificate_version = _need_int(certificate_version, "certificate_version", 1)
            decision = _need_enum(
                decision, "decision", ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED")
            )
            if reason_code is not None:
                reason_code = _need_enum(reason_code, "reason_code", REASON_CODES)
            if decision == "ACCEPTED" and reason_code is not None:
                _refuse(
                    "INVALID_REASON_CODE",
                    "reason_code must be null for an ACCEPTED decision.",
                    "reason_code",
                )
            if decision != "ACCEPTED" and reason_code is None:
                _refuse(
                    "INVALID_REASON_CODE",
                    "reason_code must be one of " + ", ".join(REASON_CODES) + " for decision "
                    + decision + ".",
                    "reason_code",
                )
            if reinspection_required_by is not None:
                reinspection_text, _ = _need_date(reinspection_required_by, "reinspection_required_by")
            else:
                reinspection_text = None
            if decision == "ACCEPTED_WITH_CONDITIONS" and reinspection_text is None:
                _refuse(
                    "INVALID_REINSPECTION_DATE",
                    "reinspection_required_by is required for ACCEPTED_WITH_CONDITIONS.",
                    "reinspection_required_by",
                )
            if decision != "ACCEPTED_WITH_CONDITIONS" and reinspection_text is not None:
                _refuse(
                    "INVALID_REINSPECTION_DATE",
                    "reinspection_required_by must be null for decision " + decision + ".",
                    "reinspection_required_by",
                )
            acceptance_status = _need_enum(acceptance_status, "acceptance_status", ("FINAL", "VOIDED"))
            decided_dt, decided_text = _need_ts(decided_at, "decided_at")
            now_dt = _now_dt(self.config)
            if decided_dt > now_dt:
                _refuse(
                    "DECIDED_IN_FUTURE",
                    "decided_at " + decided_text + " is later than the current instant "
                    + self.config.current_time + ".",
                    "decided_at",
                )
            if _find_order(self.config, order_id, order_version) is None:
                _refuse(
                    "UNKNOWN_ORDER_VERSION",
                    "Order " + order_id + " version " + str(order_version) + " is not on file.",
                    "order_version",
                )
            placement = _find_placement(self.config, placement_id, placement_version)
            if placement is None:
                _refuse(
                    "UNKNOWN_PLACEMENT_VERSION",
                    "Placement " + placement_id + " version " + str(placement_version) + " is not on file.",
                    "placement_version",
                )
            if placement.order_id != order_id or placement.order_version != order_version:
                _refuse(
                    "PLACEMENT_ORDER_MISMATCH",
                    "Acceptance cites order " + order_id + " version " + str(order_version)
                    + " but placement " + placement_id + " version " + str(placement_version)
                    + " consumes order " + placement.order_id + " version " + str(placement.order_version) + ".",
                    "order_id",
                )
            if decided_dt < _parse_ts(placement.exported_at):
                _refuse(
                    "DECISION_PRECEDES_PLACEMENT",
                    "decided_at " + decided_text + " precedes the placement export at "
                    + placement.exported_at + ".",
                    "decided_at",
                )
            wire: Dict[str, Union[str, int, float, None, List[str]]] = {
                "acceptance_id": acceptance_id,
                "version": version,
                "supersedes_version": supersedes_version,
                "order_id": order_id,
                "order_version": order_version,
                "placement_id": placement_id,
                "placement_version": placement_version,
                "certificate_id": certificate_id,
                "certificate_version": certificate_version,
                "decision": decision,
                "reason_code": reason_code,
                "reinspection_required_by": reinspection_text,
                "acceptance_status": acceptance_status,
                "decided_at": decided_text,
            }
            existing_versions = [
                acceptance
                for acceptance in self.config.acceptances.values()
                if acceptance.acceptance_id == acceptance_id
            ]
            prior: Optional[ServiceAcceptance] = None
            for existing in existing_versions:
                if existing.version == version:
                    if _acceptance_wire(existing) == wire:
                        _refuse(
                            "DUPLICATE_IMPORT",
                            "Acceptance " + acceptance_id + " version " + str(version)
                            + " has already been imported with identical values.",
                            "version",
                        )
                    _refuse(
                        "VERSION_CONFLICT",
                        "Acceptance " + acceptance_id + " version " + str(version)
                        + " is already on file with different values; a correction needs the next version.",
                        "version",
                    )
                if prior is None or existing.version > prior.version:
                    prior = existing
            if prior is not None:
                if (
                    prior.order_id != order_id
                    or prior.order_version != order_version
                    or prior.placement_id != placement_id
                    or prior.placement_version != placement_version
                ):
                    _refuse(
                        "ACCEPTANCE_IDENTITY_MISMATCH",
                        "Acceptance " + acceptance_id + " is on file for order " + prior.order_id
                        + " version " + str(prior.order_version) + " and placement " + prior.placement_id
                        + " version " + str(prior.placement_version)
                        + "; a wrong order or placement requires a VOIDED version of the old acceptance"
                        " plus a new acceptance_id.",
                        "placement_id",
                    )
                if prior.acceptance_status == "VOIDED" and version > prior.version:
                    _refuse(
                        "ACCEPTANCE_TERMINAL",
                        "Acceptance " + acceptance_id + " current version " + str(prior.version)
                        + " is VOIDED; the lineage accepts no higher version.",
                        "version",
                    )
            provisional = ServiceAcceptance(received_at=self.config.current_time, **wire)
            status = _reference_status_for(provisional, self.config)
            if status not in ("VERIFIED", "UNRESOLVED_CERTIFICATE", "NOT_APPLICABLE"):
                messages = {
                    "STALE_CERTIFICATE_REFERENCE": "Certificate " + certificate_id + " version "
                    + str(certificate_version) + " was not the highest version issued at or before "
                    + decided_text + "; the acceptance is stale and must be re-decided.",
                    "CERTIFICATE_VOIDED": "Certificate " + certificate_id + " version "
                    + str(certificate_version) + " is VOIDED and cannot support a FINAL acceptance.",
                    "CERTIFICATE_PLACEMENT_MISMATCH": "Certificate " + certificate_id + " version "
                    + str(certificate_version) + " does not cite this placement and order.",
                }
                _refuse(status, messages.get(status, "The cited certificate cannot support this acceptance."),
                        "certificate_version")
            provisional.reference_status = status
            candidate = self.config.model_copy(deep=True)
            candidate.acceptances[acceptance_id + "|v" + str(version)] = provisional
            self._record_inbound(
                candidate, "SERVICE_ACCEPTANCE", acceptance_id, version, wire, self.config.current_time
            )
            self._commit(candidate)
            current = _current_versions(self.config.acceptances, "acceptance_id")[acceptance_id]
            return {
                "record": _acceptance_wire(provisional),
                "received_at": provisional.received_at,
                "is_current": current.version == version,
                "reference_status": provisional.reference_status,
            }
        except ToolRefusal as refusal:
            return refusal.as_response()

    @tool
    def list_service_acceptances(
        self,
        acceptance_id: Optional[str] = None,
        version: Optional[int] = None,
        order_id: Optional[str] = None,
        placement_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported service-acceptance versions with their local certificate-reference status.

        Args:
            acceptance_id: Optional acceptance identifier to match.
            version: Optional exact version to match.
            order_id: Optional order identifier to match.
            placement_id: Optional placement identifier to match.
            current_only: When true, return only the highest version of each acceptance_id; defaults to false.

        Returns:
            Dict with acceptances (every wire value plus received_at, is_current and reference_status)
            sorted by acceptance_id and version, plus total. VOIDED acceptances report NOT_APPLICABLE.
        """
        try:
            if acceptance_id is not None:
                acceptance_id = _need_text(acceptance_id, "acceptance_id")
            if version is not None:
                version = _need_int(version, "version", 1)
            if order_id is not None:
                order_id = _need_text(order_id, "order_id")
            if placement_id is not None:
                placement_id = _need_text(placement_id, "placement_id")
            current_only = _need_bool(current_only, "current_only")
            current_map = _current_versions(self.config.acceptances, "acceptance_id")
            rows = []
            for record in self.config.acceptances.values():
                if acceptance_id is not None and record.acceptance_id != acceptance_id:
                    continue
                if version is not None and record.version != version:
                    continue
                if order_id is not None and record.order_id != order_id:
                    continue
                if placement_id is not None and record.placement_id != placement_id:
                    continue
                is_current = current_map[record.acceptance_id].version == record.version
                if current_only and not is_current:
                    continue
                row = _acceptance_wire(record)
                row["received_at"] = record.received_at
                row["is_current"] = is_current
                row["reference_status"] = _reference_status_for(record, self.config)
                rows.append(row)
            rows.sort(key=lambda row: (str(row["acceptance_id"]), int(row["version"])))
            return {"acceptances": rows, "total": len(rows)}
        except ToolRefusal as refusal:
            return refusal.as_response()


TOOL_CLASS = GoldenValleyApiaries
