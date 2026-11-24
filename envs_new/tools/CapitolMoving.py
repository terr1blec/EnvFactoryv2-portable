"""CapitolMoving — Madison destination agent console for the NorthStarRelocation network.

Imports versioned Viking Van Lines linehaul dispatches, records signed delivery
custody, unpacking and item exceptions, and exports versioned delivery
confirmations to RelocationDesk.
"""

import re
from datetime import date, datetime
from typing import Annotated, Dict, Iterable, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Refusal plumbing
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """Internal control-flow exception carrying the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.envelope: Dict[str, str] = {"error": code, "message": message}
        if field is not None:
            self.envelope["field"] = field


def _refuse(code, message, field=None):
    raise _Refusal(code, message, field)


def _error(code, message, field=None):
    body = {"error": code, "message": message}
    if field is not None:
        body["field"] = field
    return body


def _first_error(exc) -> str:
    try:
        errors = exc.errors()
    except Exception:  # pragma: no cover - defensive
        return "invalid input"
    if errors:
        return str(errors[0].get("msg", "invalid input"))
    return "invalid input"


# --------------------------------------------------------------------------- #
# Runtime argument helpers (the decorator does not validate or coerce)
# --------------------------------------------------------------------------- #
_RE_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_DATE_TIME_FORMAT = {"format": "date-time"}
_DATE_FORMAT = {"format": "date"}


def _as_text(value, field):
    if not isinstance(value, str):
        _refuse("INVALID_ARGUMENT", f"{field} must be a string.", field)
    return value


def _as_int_value(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    return value


def _as_positive_int(value, field):
    value = _as_int_value(value, field)
    if value < 1:
        _refuse("INVALID_ARGUMENT", f"{field} must be a positive integer.", field)
    return value


def _as_non_negative_int(value, field):
    value = _as_int_value(value, field)
    if value < 0:
        _refuse("INVALID_ARGUMENT", f"{field} must be zero or greater.", field)
    return value


def _as_bool_value(value, field):
    if not isinstance(value, bool):
        _refuse("INVALID_ARGUMENT", f"{field} must be a boolean.", field)
    return value


def _as_text_list(value, field):
    if value is None:
        return []
    if not isinstance(value, list):
        _refuse("INVALID_ARGUMENT", f"{field} must be an array of strings.", field)
    result = []
    for index, entry in enumerate(value):
        if not isinstance(entry, str):
            _refuse("INVALID_ARGUMENT", f"{field}[{index}] must be a string.", field)
        result.append(entry)
    return result


def _parse_instant(value, field):
    if not isinstance(value, str) or value.strip() == "":
        _refuse(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 date-time string.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _refuse(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 date-time such as 2026-06-26T16:45:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        _refuse("INVALID_ARGUMENT", f"{field} must include a timezone offset.", field)
    return parsed


def _parse_date_only(value, field):
    if not isinstance(value, str) or not _RE_DATE_ONLY.match(value):
        _refuse("INVALID_ARGUMENT", f"{field} must be a date-only value in YYYY-MM-DD format.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        _refuse("INVALID_ARGUMENT", f"{field} is not a valid calendar date.", field)


def _dispatch_key(dispatch_id, version):
    return f"{dispatch_id}#{version}"


def _confirmation_key(confirmation_id, version):
    return f"{confirmation_id}#{version}"


# --------------------------------------------------------------------------- #
# Database schema — Pydantic v2 models
# --------------------------------------------------------------------------- #
class InventoryItem(BaseModel):
    item_id: str = Field(description="Inventory item identifier, exact string.")
    description: str = Field(min_length=1, description="Item description as stated on the dispatch.")
    condition: Literal["GOOD", "DAMAGED", "MISSING"] = Field(
        description="Item condition carried on the dispatch."
    )
    pieces: int = Field(ge=1, description="Piece count for this item; positive integer.")


class DeliveryException(BaseModel):
    item_id: str = Field(description="Inventory item identifier the notation refers to.")
    exception_type: Literal["NONE", "SHORTAGE", "DAMAGE", "DELAY"] = Field(
        description="Noted exception type."
    )
    pieces: int = Field(ge=1, description="Pieces affected by this notation; positive integer.")
    note: str = Field(description="Exact notation text recorded at delivery.")


class ReceivedLinehaulDispatchVersion(BaseModel):
    dispatch_id: str = Field(description="Viking Van Lines dispatch business ID, exact string.")
    version: int = Field(ge=1, description="Positive dispatch version; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on a first version; exact prior integer on a correction."
    )
    move_id: str = Field(description="Move identifier carried on the dispatch.")
    move_version: int = Field(ge=1, description="Move-order version cited by the dispatch.")
    load_report_id: str = Field(description="Origin load-report identifier cited by the dispatch.")
    load_report_version: int = Field(ge=1, description="Origin load-report version cited.")
    driver_id: str = Field(description="Linehaul driver identifier.")
    tractor_id: str = Field(description="Linehaul tractor identifier.")
    trailer_id: str = Field(description="Linehaul trailer identifier.")
    pickup_at: str = Field(description="Origin pickup instant, timezone-aware ISO 8601.")
    estimated_delivery_date: str = Field(description="Date-only estimated delivery, America/Chicago.")
    shipment_weight_lb: int = Field(gt=0, description="Shipment weight in integer pounds.")
    weight_ticket_id: str = Field(description="Weight-ticket identifier cited by the dispatch.")
    weight_ticket_version: int = Field(ge=1, description="Weight-ticket version cited.")
    inventory: List[InventoryItem] = Field(description="Item list preserved verbatim from the dispatch.")
    status: Literal["DISPATCHED", "IN_TRANSIT", "CANCELLED"] = Field(
        description="Dispatch status; CANCELLED cannot ground custody or a confirmation."
    )
    received_at: str = Field(description="Local receipt instant; outside the wire.")

    @model_validator(mode="after")
    def _check_version_chain(self) -> "ReceivedLinehaulDispatchVersion":
        if self.version == 1:
            if self.supersedes_version is not None:
                raise ValueError("supersedes_version must be null on a first dispatch version")
        elif self.supersedes_version != self.version - 1:
            raise ValueError(
                f"supersedes_version must equal the prior version {self.version - 1}"
            )
        seen: List[str] = []
        for item in self.inventory:
            if item.item_id in seen:
                raise ValueError(f"inventory repeats item_id {item.item_id!r}")
            seen.append(item.item_id)
        return self


class DestinationSite(BaseModel):
    site_code: str = Field(description="Destination site code, exact string.")
    site_type: str = Field(description="Local site category.")
    city: str = Field(description="City name.")
    state: str = Field(description="State code.")
    floor: int = Field(description="Delivery floor number.")
    elevator: bool = Field(description="Whether an elevator is available.")
    stairs: bool = Field(description="Whether stairs are required.")
    dock: bool = Field(description="Whether a loading dock is available.")
    parking_note: str = Field(description="Local parking or access note.")
    usable_delivery_hours: str = Field(description="Local delivery-hours text, America/Chicago.")


class DestinationMoveBinding(BaseModel):
    move_id: str = Field(description="Move identifier, exact string.")
    destination_site_id: str = Field(description="Destination site code bound to the move.")


class DestinationCrew(BaseModel):
    crew_member_id: str = Field(description="Crew member identifier, exact string.")
    name: str = Field(description="Crew member name.")
    role: Literal["DELIVERY_LEAD", "HELPER"] = Field(description="Crew role.")


class DestinationEquipment(BaseModel):
    equipment_id: str = Field(description="Equipment identifier, exact string.")
    equipment_type: str = Field(description="Local equipment type.")
    description: str = Field(description="Human-readable equipment description.")


class Accessorial(BaseModel):
    code: str = Field(description="Accessorial service code.")
    label: str = Field(description="Human-readable service label.")


class DestinationWorkItem(BaseModel):
    work_item_id: str = Field(description="Local work-item identifier.")
    move_id: str = Field(description="Move identifier derived from the cited dispatch.")
    dispatch_id: str = Field(description="Cited received dispatch business ID.")
    dispatch_version: int = Field(ge=1, description="Cited received dispatch version, exact citation.")
    destination_site_id: str = Field(description="Madison destination site bound through the binding.")
    crew_lead_id: str = Field(description="Delivery lead crew member ID.")
    helper_ids: List[str] = Field(default_factory=list, description="Helper crew member IDs.")
    equipment_id: str = Field(description="Assigned delivery equipment ID.")
    requested_accessorials: List[Literal["UNPACK_CARTONS", "DEBRIS_REMOVAL"]] = Field(
        default_factory=list, description="Requested accessorial codes."
    )
    scheduled_delivery_date: str = Field(description="Date-only scheduled delivery date.")
    processed_at: str = Field(description="Instant the work item was created or last updated.")


class DeliveryCustodySignature(BaseModel):
    signature_id: str = Field(description="Local custody-signature identifier.")
    work_item_id: str = Field(description="Destination work item the signature was recorded against.")
    move_id: str = Field(description="Move identifier derived from the work item's dispatch.")
    dispatch_id: str = Field(description="Exact dispatch business ID cited.")
    dispatch_version: int = Field(ge=1, description="Exact dispatch version cited.")
    signer_name: str = Field(min_length=1, description="Non-empty shipper or representative name.")
    signer_capacity: Literal["SHIPPER", "AUTHORIZED_REPRESENTATIVE"] = Field(
        description="Signer capacity."
    )
    signed_at: str = Field(description="Signature instant, timezone-aware ISO 8601.")
    status: Literal["ACTIVE", "VOID"] = Field(description="Signature status.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when voided.")
    voided_at: Optional[str] = Field(default=None, description="Void instant; null while ACTIVE.")


class UnpackingRecord(BaseModel):
    unpacking_id: str = Field(description="Local unpacking-record identifier.")
    work_item_id: str = Field(description="Destination work item being unpacked.")
    dispatch_id: str = Field(description="Exact dispatch business ID cited through the work item.")
    dispatch_version: int = Field(ge=1, description="Exact dispatch version cited.")
    unpacked_at: str = Field(description="Unpacking instant, timezone-aware ISO 8601.")
    cartons_unpacked: int = Field(ge=0, description="Cartons or pieces unpacked; zero or greater.")
    debris_removed: bool = Field(description="Whether packing material or debris was removed.")
    crew_lead_id: str = Field(description="Delivery lead copied from the work item.")
    status: Literal["ACTIVE", "VOID"] = Field(description="Unpacking-record status.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when voided.")
    voided_at: Optional[str] = Field(default=None, description="Void instant; null while ACTIVE.")


class DeliveryDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier.")
    move_id: str = Field(description="Move identifier derived from the cited dispatch.")
    dispatch_id: str = Field(description="Cited received dispatch business ID.")
    dispatch_version: int = Field(ge=1, description="Cited received dispatch version.")
    delivered_at: str = Field(description="Delivery instant, timezone-aware ISO 8601.")
    piece_count_delivered: int = Field(ge=1, description="Pieces delivered; positive integer.")
    piece_count_missing: int = Field(ge=0, description="Pieces missing; zero or greater.")
    exceptions: List[DeliveryException] = Field(
        default_factory=list, description="Notations recorded at delivery; empty means none noted."
    )
    status: Literal["DELIVERED", "PARTIAL", "REFUSED"] = Field(description="Intended status.")
    created_at: str = Field(description="Draft creation instant.")
    updated_at: str = Field(description="Draft last-update instant.")


class DeliveryConfirmation(BaseModel):
    confirmation_id: str = Field(description="Delivery-confirmation business ID.")
    version: int = Field(ge=1, description="Positive version; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on a first version; exact prior integer on a correction."
    )
    move_id: str = Field(description="Move identifier copied from the cited dispatch.")
    move_version: int = Field(ge=1, description="Move-order version copied from the cited dispatch.")
    dispatch_id: str = Field(description="Exact dispatch business ID cited.")
    dispatch_version: int = Field(ge=1, description="Exact dispatch version cited.")
    delivered_at: str = Field(description="Delivery instant, timezone-aware ISO 8601.")
    piece_count_delivered: int = Field(ge=1, description="Pieces delivered; positive integer.")
    piece_count_missing: int = Field(ge=0, description="Pieces missing; zero or greater.")
    exceptions: List[DeliveryException] = Field(
        default_factory=list, description="Notations; empty array means no exception noted."
    )
    status: Literal["DELIVERED", "PARTIAL", "REFUSED", "VOID"] = Field(description="Confirmation status.")
    exported_at: str = Field(description="Local export instant; outside the wire.")
    custody_signature_id: Optional[str] = Field(
        default=None, description="Local custody signature supporting this confirmation."
    )
    source_draft_id: Optional[str] = Field(default=None, description="Local draft lineage.")


def _default_sites() -> Dict[str, DestinationSite]:
    return {
        "DEST-WI-0142": DestinationSite(
            site_code="DEST-WI-0142",
            site_type="APARTMENT",
            city="Madison",
            state="WI",
            floor=3,
            elevator=True,
            stairs=False,
            dock=False,
            parking_note="Street permit required",
            usable_delivery_hours="08:00-18:00",
        )
    }


def _default_bindings() -> Dict[str, DestinationMoveBinding]:
    return {
        "MOVE-2026-0142": DestinationMoveBinding(
            move_id="MOVE-2026-0142",
            destination_site_id="DEST-WI-0142",
        )
    }


def _default_crew() -> Dict[str, DestinationCrew]:
    rows = [
        DestinationCrew(crew_member_id="CREW-LEAD-01", name="Alex Rivera", role="DELIVERY_LEAD"),
        DestinationCrew(crew_member_id="CREW-LEAD-02", name="Dana Whitfield", role="DELIVERY_LEAD"),
        DestinationCrew(crew_member_id="CREW-HELP-01", name="Miguel Santos", role="HELPER"),
        DestinationCrew(crew_member_id="CREW-HELP-02", name="Tasha Brooks", role="HELPER"),
    ]
    return {row.crew_member_id: row for row in rows}


def _default_equipment() -> Dict[str, DestinationEquipment]:
    rows = [
        DestinationEquipment(
            equipment_id="TRUCK-01",
            equipment_type="TRUCK",
            description="26-foot box truck",
        ),
        DestinationEquipment(
            equipment_id="SHUTTLE-01",
            equipment_type="SHUTTLE",
            description="Shuttle van for restricted-access deliveries",
        ),
    ]
    return {row.equipment_id: row for row in rows}


def _default_accessorials() -> Dict[str, Accessorial]:
    rows = [
        Accessorial(code="UNPACK_CARTONS", label="Unpack cartons"),
        Accessorial(code="DEBRIS_REMOVAL", label="Remove packing debris"),
    ]
    return {row.code: row for row in rows}


class CapitolMovingConfig(BaseModel):
    current_time: str = Field(
        default="2026-06-15T13:00:00+00:00",
        description="Current instant, timezone-aware ISO 8601; runtime-owned clock.",
    )
    destination_sites: Dict[str, DestinationSite] = Field(default_factory=_default_sites)
    move_bindings: Dict[str, DestinationMoveBinding] = Field(default_factory=_default_bindings)
    crew_members: Dict[str, DestinationCrew] = Field(default_factory=_default_crew)
    equipment: Dict[str, DestinationEquipment] = Field(default_factory=_default_equipment)
    accessorials: Dict[str, Accessorial] = Field(default_factory=_default_accessorials)
    dispatches: Dict[str, ReceivedLinehaulDispatchVersion] = Field(
        default_factory=dict, description="Received dispatch versions keyed '<dispatch_id>#<version>'."
    )
    work_items: Dict[str, DestinationWorkItem] = Field(default_factory=dict)
    signatures: Dict[str, DeliveryCustodySignature] = Field(default_factory=dict)
    unpacking_records: Dict[str, UnpackingRecord] = Field(default_factory=dict)
    drafts: Dict[str, DeliveryDraft] = Field(default_factory=dict)
    confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict, description="Exported versions keyed '<confirmation_id>#<version>'."
    )
    work_item_seq: int = 0
    signature_seq: int = 0
    unpacking_seq: int = 0
    draft_seq: int = 0
    confirmation_seq: int = 0


DATABASE_SCHEMA = [
    InventoryItem,
    DeliveryException,
    ReceivedLinehaulDispatchVersion,
    DestinationSite,
    DestinationMoveBinding,
    DestinationCrew,
    DestinationEquipment,
    Accessorial,
    DestinationWorkItem,
    DeliveryCustodySignature,
    UnpackingRecord,
    DeliveryDraft,
    DeliveryConfirmation,
    CapitolMovingConfig,
]


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/destination_sites",
        "/move_bindings",
        "/crew_members",
        "/equipment",
        "/accessorials",
    ],
    "advance": [
        "/dispatches",
    ],
    "protected": [
        "/work_items",
        "/signatures",
        "/unpacking_records",
        "/drafts",
        "/confirmations",
    ],
    "collections": {
        "/work_items": {
            "key": "work_item_id",
            "counter": "/work_item_seq",
            "counter_prefix": "WORK-2026-",
        },
        "/signatures": {
            "key": "signature_id",
            "counter": "/signature_seq",
            "counter_prefix": "SIG-2026-",
        },
        "/unpacking_records": {
            "key": "unpacking_id",
            "counter": "/unpacking_seq",
            "counter_prefix": "UNP-2026-",
        },
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRAFT-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Pure domain checks for authored Seed/Advance states (no mutation)."""
    del before, mode  # links are checked on the resulting state only

    sites = after.get("destination_sites") or {}
    bindings = after.get("move_bindings") or {}
    crew = after.get("crew_members") or {}
    equipment = after.get("equipment") or {}
    dispatches = after.get("dispatches") or {}
    work_items = after.get("work_items") or {}
    signatures = after.get("signatures") or {}
    unpackings = after.get("unpacking_records") or {}
    drafts = after.get("drafts") or {}
    confirmations = after.get("confirmations") or {}

    for move_id, binding in bindings.items():
        site = binding.get("destination_site_id")
        if site not in sites:
            raise ValueError(
                f"move_bindings/{move_id}.destination_site_id {site!r} is not a destination site; "
                f"accepted values: {sorted(sites)}"
            )
        if binding.get("move_id") != move_id:
            raise ValueError(
                f"move_bindings/{move_id}.move_id is {binding.get('move_id')!r}; "
                f"a binding must be keyed by its own move_id"
            )

    for key, row in dispatches.items():
        dispatch_id = row.get("dispatch_id")
        version = row.get("version")
        if key != f"{dispatch_id}#{version}":
            raise ValueError(
                f"dispatches/{key} must be keyed '<dispatch_id>#<version>'; "
                f"expected key {dispatch_id!r}#{version!r}"
            )
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"dispatches/{key}.supersedes_version must be null on version 1; got {supersedes!r}"
            )
        if version != 1 and supersedes != version - 1:
            raise ValueError(
                f"dispatches/{key}.supersedes_version must equal {version - 1} "
                f"(the exact prior integer); got {supersedes!r}"
            )
        item_ids = [item.get("item_id") for item in row.get("inventory") or []]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError(
                f"dispatches/{key}.inventory repeats an item_id; each item may appear once: "
                f"{sorted(item_ids)}"
            )
        if row.get("move_id") not in bindings:
            raise ValueError(
                f"dispatches/{key}.move_id {row.get('move_id')!r} has no destination move binding; "
                f"bound moves: {sorted(bindings)}"
            )

    for work_item_id, item in work_items.items():
        citation = f"{item.get('dispatch_id')}#{item.get('dispatch_version')}"
        if citation not in dispatches:
            raise ValueError(
                f"work_items/{work_item_id} cites dispatch {citation!r}, which is not held; "
                f"held dispatch versions: {sorted(dispatches)}"
            )
        site = item.get("destination_site_id")
        if site not in sites:
            raise ValueError(
                f"work_items/{work_item_id}.destination_site_id {site!r} is not a destination site; "
                f"accepted values: {sorted(sites)}"
            )
        lead = crew.get(item.get("crew_lead_id"))
        if lead is None or lead.get("role") != "DELIVERY_LEAD":
            raise ValueError(
                f"work_items/{work_item_id}.crew_lead_id {item.get('crew_lead_id')!r} must be a crew "
                f"member with role DELIVERY_LEAD; accepted: "
                f"{sorted(k for k, v in crew.items() if v.get('role') == 'DELIVERY_LEAD')}"
            )
        for helper_id in item.get("helper_ids") or []:
            helper = crew.get(helper_id)
            if helper is None or helper.get("role") != "HELPER":
                raise ValueError(
                    f"work_items/{work_item_id}.helper_ids entry {helper_id!r} must be a crew member "
                    f"with role HELPER; accepted: "
                    f"{sorted(k for k, v in crew.items() if v.get('role') == 'HELPER')}"
                )
        if item.get("equipment_id") not in equipment:
            raise ValueError(
                f"work_items/{work_item_id}.equipment_id {item.get('equipment_id')!r} is not known; "
                f"accepted values: {sorted(equipment)}"
            )

    for signature_id, signature in signatures.items():
        work_item = work_items.get(signature.get("work_item_id"))
        if work_item is None:
            raise ValueError(
                f"signatures/{signature_id}.work_item_id {signature.get('work_item_id')!r} does not "
                f"exist; accepted values: {sorted(work_items)}"
            )
        signature_citation = (
            f"{signature.get('dispatch_id')}#{signature.get('dispatch_version')}"
        )
        if signature_citation not in dispatches:
            raise ValueError(
                f"signatures/{signature_id} cites dispatch {signature_citation!r}, which is not "
                f"held; held dispatch versions: {sorted(dispatches)}"
            )
        work_item_citation = (
            work_item.get("dispatch_id"),
            work_item.get("dispatch_version"),
        )
        if signature.get("status") == "ACTIVE" and (
            signature.get("dispatch_id"),
            signature.get("dispatch_version"),
        ) != work_item_citation:
            raise ValueError(
                f"signatures/{signature_id} is ACTIVE and cites dispatch "
                f"{signature.get('dispatch_id')!r} version {signature.get('dispatch_version')!r} "
                f"but its work item cites {work_item_citation[0]!r} version "
                f"{work_item_citation[1]!r}; an ACTIVE signature must cite its work item's "
                f"current citation, so void it before moving the work item citation or set its "
                f"citation to {work_item_citation[0]!r} version {work_item_citation[1]!r}"
            )

    for unpacking_id, row in unpackings.items():
        if row.get("work_item_id") not in work_items:
            raise ValueError(
                f"unpacking_records/{unpacking_id}.work_item_id {row.get('work_item_id')!r} does not "
                f"exist; accepted values: {sorted(work_items)}"
            )

    for draft_id, draft in drafts.items():
        citation = f"{draft.get('dispatch_id')}#{draft.get('dispatch_version')}"
        if citation not in dispatches:
            raise ValueError(
                f"drafts/{draft_id} cites dispatch {citation!r}, which is not held; "
                f"held dispatch versions: {sorted(dispatches)}"
            )

    for key, row in confirmations.items():
        confirmation_id = row.get("confirmation_id")
        version = row.get("version")
        if key != f"{confirmation_id}#{version}":
            raise ValueError(
                f"confirmations/{key} must be keyed '<confirmation_id>#<version>'; "
                f"expected key {confirmation_id!r}#{version!r}"
            )
        citation = f"{row.get('dispatch_id')}#{row.get('dispatch_version')}"
        if citation not in dispatches:
            raise ValueError(
                f"confirmations/{key} cites dispatch {citation!r}, which is not held; "
                f"held dispatch versions: {sorted(dispatches)}"
            )
        signature_id = row.get("custody_signature_id")
        if signature_id is not None and signature_id not in signatures:
            raise ValueError(
                f"confirmations/{key}.custody_signature_id {signature_id!r} does not exist; "
                f"accepted values: {sorted(signatures)}"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class CapitolMoving:
    """Destination moving supervisor console for the Madison destination agent."""

    def __init__(self, config: dict):
        self.config = CapitolMovingConfig(**config)

    # ----------------------------- helpers ----------------------------- #
    def _now_instant(self):
        return _parse_instant(self.config.current_time, "current_time")

    def _get_dispatch(self, dispatch_id, dispatch_version):
        return self.config.dispatches.get(_dispatch_key(dispatch_id, dispatch_version))

    def _held_dispatch_summary(self) -> List[str]:
        return sorted(f"{d.dispatch_id} v{d.version}" for d in self.config.dispatches.values())

    def _current_dispatch_version(self, dispatch_id):
        versions = [d.version for d in self.config.dispatches.values() if d.dispatch_id == dispatch_id]
        return max(versions) if versions else None

    def _is_current_dispatch(self, record) -> bool:
        return self._current_dispatch_version(record.dispatch_id) == record.version

    def _current_confirmation(self, confirmation_id):
        versions = [
            c for c in self.config.confirmations.values() if c.confirmation_id == confirmation_id
        ]
        if not versions:
            return None
        versions.sort(key=lambda c: c.version)
        return versions[-1]

    def _is_current_confirmation(self, record) -> bool:
        current = self._current_confirmation(record.confirmation_id)
        return current is not None and current.version == record.version

    def _current_confirmations(self) -> List[DeliveryConfirmation]:
        latest: Dict[str, DeliveryConfirmation] = {}
        for record in self.config.confirmations.values():
            kept = latest.get(record.confirmation_id)
            if kept is None or record.version > kept.version:
                latest[record.confirmation_id] = record
        return [latest[key] for key in sorted(latest)]

    def _find_active_signature(self, dispatch_id, dispatch_version):
        matches = [
            s
            for s in self.config.signatures.values()
            if s.dispatch_id == dispatch_id
            and s.dispatch_version == dispatch_version
            and s.status == "ACTIVE"
        ]
        if not matches:
            return None
        matches.sort(key=lambda s: s.signature_id)
        return matches[0]

    def _crew_ids(self, role) -> List[str]:
        return sorted(k for k, v in self.config.crew_members.items() if v.role == role)

    def _next_id(self, counter_field, prefix, existing) -> Tuple[str, int]:
        taken = set(existing)
        seq = getattr(self.config, counter_field)
        while True:
            seq += 1
            candidate = f"{prefix}{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _dispatch_readback(self, record) -> dict:
        payload = record.model_dump()
        payload["is_current"] = self._is_current_dispatch(record)
        return payload

    def _wire(self, record) -> dict:
        return {
            "confirmation_id": record.confirmation_id,
            "version": record.version,
            "supersedes_version": record.supersedes_version,
            "move_id": record.move_id,
            "move_version": record.move_version,
            "dispatch_id": record.dispatch_id,
            "dispatch_version": record.dispatch_version,
            "delivered_at": record.delivered_at,
            "piece_count_delivered": record.piece_count_delivered,
            "piece_count_missing": record.piece_count_missing,
            "exceptions": [item.model_dump() for item in record.exceptions],
            "status": record.status,
        }

    def _confirmation_readback(self, record) -> dict:
        signature = None
        if record.custody_signature_id is not None:
            signature = self.config.signatures.get(record.custody_signature_id)
        payload = self._wire(record)
        payload["exported_at"] = record.exported_at
        payload["custody_signature_id"] = record.custody_signature_id
        payload["custody_signature_status"] = signature.status if signature else None
        payload["custody_signer_name"] = signature.signer_name if signature else None
        payload["custody_signed_at"] = signature.signed_at if signature else None
        payload["source_draft_id"] = record.source_draft_id
        payload["is_current"] = self._is_current_confirmation(record)
        return payload

    def _clean_inventory(self, inventory) -> List[dict]:
        if not isinstance(inventory, list):
            _refuse(
                "INVALID_INVENTORY",
                "inventory must be an array of item objects with item_id, description, condition and pieces.",
                "inventory",
            )
        cleaned: List[dict] = []
        seen: List[str] = []
        for index, entry in enumerate(inventory):
            if not isinstance(entry, dict):
                _refuse(
                    "INVALID_INVENTORY",
                    f"inventory[{index}] must be an object with item_id, description, condition and pieces.",
                    "inventory",
                )
            item_id = _as_text(entry.get("item_id"), f"inventory[{index}].item_id")
            description = _as_text(entry.get("description"), f"inventory[{index}].description")
            if description.strip() == "":
                _refuse(
                    "INVALID_INVENTORY",
                    f"inventory[{index}].description must be a non-empty string.",
                    "inventory",
                )
            condition = entry.get("condition")
            if condition not in ("GOOD", "DAMAGED", "MISSING"):
                _refuse(
                    "INVALID_INVENTORY",
                    f"inventory[{index}].condition must be GOOD, DAMAGED or MISSING.",
                    "inventory",
                )
            pieces = _as_positive_int(entry.get("pieces"), f"inventory[{index}].pieces")
            if item_id in seen:
                _refuse(
                    "INVALID_INVENTORY",
                    f"inventory repeats item_id {item_id!r}; each item may appear once.",
                    "inventory",
                )
            seen.append(item_id)
            cleaned.append(
                {
                    "item_id": item_id,
                    "description": description,
                    "condition": condition,
                    "pieces": pieces,
                }
            )
        return cleaned

    def _clean_exceptions(self, exceptions, dispatch) -> List[dict]:
        if exceptions is None:
            return []
        if not isinstance(exceptions, list):
            _refuse(
                "INVALID_EXCEPTIONS",
                "exceptions must be an array of exception objects.",
                "exceptions",
            )
        items = {item.item_id: item for item in dispatch.inventory}
        per_item: Dict[str, int] = {}
        cleaned: List[dict] = []
        for index, entry in enumerate(exceptions):
            if not isinstance(entry, dict):
                _refuse(
                    "INVALID_EXCEPTIONS",
                    f"exceptions[{index}] must be an object with item_id, exception_type, pieces and note.",
                    "exceptions",
                )
            item_id = _as_text(entry.get("item_id"), f"exceptions[{index}].item_id")
            if item_id not in items:
                _refuse(
                    "UNKNOWN_EXCEPTION_ITEM",
                    f"exceptions[{index}].item_id {item_id!r} is not in dispatch "
                    f"{dispatch.dispatch_id!r} version {dispatch.version} inventory; "
                    f"known items: {sorted(items)}.",
                    "exceptions",
                )
            exception_type = entry.get("exception_type")
            if exception_type not in ("NONE", "SHORTAGE", "DAMAGE", "DELAY"):
                _refuse(
                    "INVALID_EXCEPTION_TYPE",
                    f"exceptions[{index}].exception_type must be NONE, SHORTAGE, DAMAGE or DELAY.",
                    "exceptions",
                )
            pieces = _as_positive_int(entry.get("pieces"), f"exceptions[{index}].pieces")
            note = _as_text(entry.get("note"), f"exceptions[{index}].note")
            used = per_item.get(item_id, 0) + pieces
            if used > items[item_id].pieces:
                _refuse(
                    "EXCEPTION_PIECES_EXCEEDED",
                    f"exception pieces for item {item_id!r} total {used}, exceeding the "
                    f"{items[item_id].pieces} pieces stated on the dispatch inventory.",
                    "exceptions",
                )
            per_item[item_id] = used
            cleaned.append(
                {
                    "item_id": item_id,
                    "exception_type": exception_type,
                    "pieces": pieces,
                    "note": note,
                }
            )
        return cleaned

    def _validate_delivery_facts(
        self,
        dispatch,
        delivered_at,
        piece_count_delivered,
        piece_count_missing,
        exceptions,
    ) -> List[dict]:
        now = self._now_instant()
        pickup = _parse_instant(dispatch.pickup_at, "pickup_at")
        delivered = _parse_instant(delivered_at, "delivered_at")
        if delivered < pickup:
            _refuse(
                "INVALID_DELIVERED_AT",
                f"delivered_at {delivered_at!r} cannot precede the dispatch pickup_at "
                f"{dispatch.pickup_at!r}.",
                "delivered_at",
            )
        if delivered > now:
            _refuse(
                "INVALID_DELIVERED_AT",
                f"delivered_at {delivered_at!r} must not follow current_time "
                f"{self.config.current_time!r}.",
                "delivered_at",
            )
        delivered_pieces = _as_positive_int(piece_count_delivered, "piece_count_delivered")
        missing_pieces = _as_non_negative_int(piece_count_missing, "piece_count_missing")
        total = sum(item.pieces for item in dispatch.inventory)
        if delivered_pieces + missing_pieces != total:
            _refuse(
                "PIECE_COUNT_MISMATCH",
                f"piece_count_delivered ({delivered_pieces}) plus piece_count_missing "
                f"({missing_pieces}) must equal the {total} pieces in dispatch "
                f"{dispatch.dispatch_id!r} version {dispatch.version} inventory.",
                "piece_count_delivered",
            )
        cleaned = self._clean_exceptions(exceptions, dispatch)
        shortage = sum(e["pieces"] for e in cleaned if e["exception_type"] == "SHORTAGE")
        if shortage > missing_pieces:
            _refuse(
                "SHORTAGE_EXCEEDS_MISSING",
                f"SHORTAGE exception pieces total {shortage}, exceeding piece_count_missing "
                f"{missing_pieces}.",
                "exceptions",
            )
        return cleaned

    def _check_pagination(self, limit, offset) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            _refuse("INVALID_ARGUMENT", "limit must be a positive integer.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            _refuse("INVALID_ARGUMENT", "offset must be zero or a positive integer.", "offset")

    # ----------------------------- tools ----------------------------- #
    @tool
    def import_linehaul_dispatch(
        self,
        dispatch_id: str,
        version: int,
        supersedes_version: Optional[int],
        move_id: str,
        move_version: int,
        load_report_id: str,
        load_report_version: int,
        driver_id: str,
        tractor_id: str,
        trailer_id: str,
        pickup_at: Annotated[str, Field(json_schema_extra=_DATE_TIME_FORMAT)],
        estimated_delivery_date: Annotated[str, Field(json_schema_extra=_DATE_FORMAT)],
        shipment_weight_lb: int,
        weight_ticket_id: str,
        weight_ticket_version: int,
        inventory: List[Dict[str, Union[str, int]]],
        status: str,
    ) -> dict:
        """Receive and preserve one exact Viking Van Lines linehaul dispatch version.

        The only inbound dispatch path and the source of destination inventory. An
        exact duplicate or a conflicting same-version payload is refused with no
        write; a lower version received later is retained as non-current.

        Args:
            dispatch_id: Viking Van Lines dispatch business ID, exact string.
            version: Positive dispatch version; the highest version per dispatch_id
                becomes current.
            supersedes_version: Null on a first version; on a correction the exact
                prior integer, which must equal version - 1.
            move_id: Move identifier; must already have a destination move binding
                from list_destination_references.
            move_version: Cited move-order version, positive integer.
            load_report_id: Cited origin load-report ID, exact string.
            load_report_version: Cited origin load-report version, positive integer.
            driver_id: Linehaul driver ID, exact string.
            tractor_id: Linehaul tractor ID, exact string.
            trailer_id: Linehaul trailer ID, exact string.
            pickup_at: Origin pickup instant, timezone-aware ISO 8601; must not
                follow current_time.
            estimated_delivery_date: Date-only estimate (YYYY-MM-DD), America/Chicago.
            shipment_weight_lb: Shipment weight in integer pounds; positive.
            weight_ticket_id: Cited weight-ticket ID, exact string.
            weight_ticket_version: Cited weight-ticket version, positive integer.
            inventory: Array of objects with item_id (string), description
                (non-empty string), condition (GOOD, DAMAGED or MISSING) and pieces
                (positive integer); item_ids must be unique.
            status: DISPATCHED, IN_TRANSIT or CANCELLED.

        Returns:
            The stored dispatch version with every wire field, received_at set from
            current_time and is_current reporting whether it is the highest version.
        """
        try:
            dispatch_id = _as_text(dispatch_id, "dispatch_id")
            move_id = _as_text(move_id, "move_id")
            load_report_id = _as_text(load_report_id, "load_report_id")
            driver_id = _as_text(driver_id, "driver_id")
            tractor_id = _as_text(tractor_id, "tractor_id")
            trailer_id = _as_text(trailer_id, "trailer_id")
            weight_ticket_id = _as_text(weight_ticket_id, "weight_ticket_id")
            version = _as_positive_int(version, "version")
            move_version = _as_positive_int(move_version, "move_version")
            load_report_version = _as_positive_int(load_report_version, "load_report_version")
            weight_ticket_version = _as_positive_int(weight_ticket_version, "weight_ticket_version")
            shipment_weight_lb = _as_positive_int(shipment_weight_lb, "shipment_weight_lb")
            if supersedes_version is not None:
                supersedes_version = _as_int_value(supersedes_version, "supersedes_version")
            if version == 1:
                if supersedes_version is not None:
                    _refuse(
                        "INVALID_SUPERSEDES",
                        "supersedes_version must be null on a first version (version 1).",
                        "supersedes_version",
                    )
            elif supersedes_version != version - 1:
                _refuse(
                    "INVALID_SUPERSEDES",
                    f"supersedes_version must equal the exact prior version {version - 1} "
                    f"for version {version}.",
                    "supersedes_version",
                )
            _parse_instant(pickup_at, "pickup_at")
            _parse_date_only(estimated_delivery_date, "estimated_delivery_date")
            if status not in ("DISPATCHED", "IN_TRANSIT", "CANCELLED"):
                _refuse(
                    "INVALID_STATUS",
                    "status must be DISPATCHED, IN_TRANSIT or CANCELLED.",
                    "status",
                )
            binding = self.config.move_bindings.get(move_id)
            if binding is None:
                _refuse(
                    "MOVE_NOT_BOUND",
                    f"move_id {move_id!r} has no destination move binding; bound moves: "
                    f"{sorted(self.config.move_bindings)}.",
                    "move_id",
                )
            if binding.destination_site_id not in self.config.destination_sites:
                _refuse(
                    "SITE_NOT_FOUND",
                    f"move_id {move_id!r} is bound to unknown destination site "
                    f"{binding.destination_site_id!r}; known sites: "
                    f"{sorted(self.config.destination_sites)}.",
                    "move_id",
                )
            items = self._clean_inventory(inventory)
            now = self._now_instant()
            if _parse_instant(pickup_at, "pickup_at") > now:
                _refuse(
                    "INVALID_PICKUP_TIME",
                    f"pickup_at {pickup_at!r} must not follow current_time "
                    f"{self.config.current_time!r}.",
                    "pickup_at",
                )
            candidate = ReceivedLinehaulDispatchVersion(
                dispatch_id=dispatch_id,
                version=version,
                supersedes_version=supersedes_version,
                move_id=move_id,
                move_version=move_version,
                load_report_id=load_report_id,
                load_report_version=load_report_version,
                driver_id=driver_id,
                tractor_id=tractor_id,
                trailer_id=trailer_id,
                pickup_at=pickup_at,
                estimated_delivery_date=estimated_delivery_date,
                shipment_weight_lb=shipment_weight_lb,
                weight_ticket_id=weight_ticket_id,
                weight_ticket_version=weight_ticket_version,
                inventory=[InventoryItem(**item) for item in items],
                status=status,
                received_at=self.config.current_time,
            )
            key = _dispatch_key(dispatch_id, version)
            existing = self.config.dispatches.get(key)
            if existing is not None:
                if existing.model_dump(exclude={"received_at"}) == candidate.model_dump(
                    exclude={"received_at"}
                ):
                    _refuse(
                        "DUPLICATE_DISPATCH",
                        f"dispatch {dispatch_id!r} version {version} is already held with identical "
                        f"values; no write performed.",
                        "version",
                    )
                _refuse(
                    "DISPATCH_VERSION_CONFLICT",
                    f"dispatch {dispatch_id!r} version {version} is already held with different "
                    f"values; export a higher version instead of re-sending this one.",
                    "version",
                )
            self.config.dispatches[key] = candidate
            return self._dispatch_readback(candidate)
        except _Refusal as exc:
            return exc.envelope
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", _first_error(exc))

    @tool
    def list_linehaul_dispatches(
        self,
        move_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = True,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List received linehaul dispatch versions with every wire value and currentness.

        Read-only.

        Args:
            move_id: Filter to dispatches for this move identifier.
            dispatch_id: Filter to this dispatch business ID.
            status: Filter by DISPATCHED, IN_TRANSIT or CANCELLED.
            current_only: When true (default) return only the highest version per
                dispatch_id; when false return every held version.
            limit: Page size, positive integer; defaults to 20.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            Object with items, total, limit and offset; items are ordered by
            dispatch_id and version ascending and each carries the wire fields plus
            received_at and is_current.
        """
        try:
            if move_id is not None:
                move_id = _as_text(move_id, "move_id")
            if dispatch_id is not None:
                dispatch_id = _as_text(dispatch_id, "dispatch_id")
            if status is not None:
                status = _as_text(status, "status")
                if status not in ("DISPATCHED", "IN_TRANSIT", "CANCELLED"):
                    _refuse(
                        "INVALID_STATUS",
                        "status must be DISPATCHED, IN_TRANSIT or CANCELLED.",
                        "status",
                    )
            current_only = _as_bool_value(current_only, "current_only")
            self._check_pagination(limit, offset)
            rows = sorted(
                self.config.dispatches.values(),
                key=lambda d: (d.dispatch_id, d.version),
            )
            selected = []
            for record in rows:
                if move_id is not None and record.move_id != move_id:
                    continue
                if dispatch_id is not None and record.dispatch_id != dispatch_id:
                    continue
                if status is not None and record.status != status:
                    continue
                if current_only and not self._is_current_dispatch(record):
                    continue
                selected.append(self._dispatch_readback(record))
            total = len(selected)
            return {
                "items": selected[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope

    @tool
    def list_destination_references(self, move_id: Optional[str] = None) -> dict:
        """Read the Madison destination site, move binding, crew, equipment and accessorial data.

        Read-only. Site attributes are local reference values and never appear on the
        delivery-confirmation wire.

        Args:
            move_id: Optional move identifier used to filter move_bindings; other
                arrays remain complete.

        Returns:
            Object with destination_sites, move_bindings, crew_members, equipment and
            accessorials arrays for staffing and validating a delivery.
        """
        try:
            if move_id is not None:
                move_id = _as_text(move_id, "move_id")
            sites = [self.config.destination_sites[k].model_dump() for k in sorted(self.config.destination_sites)]
            bindings = [
                self.config.move_bindings[k].model_dump()
                for k in sorted(self.config.move_bindings)
                if move_id is None or k == move_id
            ]
            crew = [self.config.crew_members[k].model_dump() for k in sorted(self.config.crew_members)]
            equipment = [self.config.equipment[k].model_dump() for k in sorted(self.config.equipment)]
            accessorials = [
                self.config.accessorials[k].model_dump() for k in sorted(self.config.accessorials)
            ]
            return {
                "destination_sites": sites,
                "move_bindings": bindings,
                "crew_members": crew,
                "equipment": equipment,
                "accessorials": accessorials,
            }
        except _Refusal as exc:
            return exc.envelope

    @tool
    def save_destination_work_item(
        self,
        dispatch_id: str,
        dispatch_version: int,
        destination_site_id: str,
        crew_lead_id: str,
        equipment_id: str,
        scheduled_delivery_date: Annotated[str, Field(json_schema_extra=_DATE_FORMAT)],
        work_item_id: Optional[str] = None,
        helper_ids: Optional[List[str]] = None,
        requested_accessorials: Optional[List[str]] = None,
    ) -> dict:
        """Create or update the work item binding a received dispatch version to site, crew and equipment.

        The cited dispatch version must be held and not CANCELLED, and the move must
        carry a destination binding equal to destination_site_id. The dispatch
        citation of an existing work item is locked while an ACTIVE custody signature
        exists for its current citation.

        Args:
            dispatch_id: Received dispatch business ID to process.
            dispatch_version: Exact received dispatch version to process.
            destination_site_id: Madison site code; must match the move binding.
            crew_lead_id: Crew member ID whose role is DELIVERY_LEAD.
            equipment_id: Delivery equipment ID from the equipment reference.
            scheduled_delivery_date: Date-only scheduled delivery date (YYYY-MM-DD),
                America/Chicago.
            work_item_id: Existing work-item ID to update; omit to create a new one.
            helper_ids: Crew member IDs whose role is HELPER; defaults to an empty
                array.
            requested_accessorials: Accessorial codes, UNPACK_CARTONS or
                DEBRIS_REMOVAL; defaults to an empty array.

        Returns:
            The work item with work_item_id, move_id, dispatch citation, site, crew,
            equipment, accessorials, scheduled_delivery_date and processed_at.
        """
        try:
            dispatch_id = _as_text(dispatch_id, "dispatch_id")
            dispatch_version = _as_positive_int(dispatch_version, "dispatch_version")
            destination_site_id = _as_text(destination_site_id, "destination_site_id")
            crew_lead_id = _as_text(crew_lead_id, "crew_lead_id")
            equipment_id = _as_text(equipment_id, "equipment_id")
            _parse_date_only(scheduled_delivery_date, "scheduled_delivery_date")
            if work_item_id is not None:
                work_item_id = _as_text(work_item_id, "work_item_id")
            helpers = _as_text_list(helper_ids, "helper_ids")
            accessorials = _as_text_list(requested_accessorials, "requested_accessorials")

            dispatch = self._get_dispatch(dispatch_id, dispatch_version)
            if dispatch is None:
                _refuse(
                    "DISPATCH_NOT_FOUND",
                    f"No received dispatch {dispatch_id!r} version {dispatch_version}; import it "
                    f"first. Held versions: {self._held_dispatch_summary()}.",
                    "dispatch_version",
                )
            if dispatch.status == "CANCELLED":
                _refuse(
                    "DISPATCH_CANCELLED",
                    f"dispatch {dispatch_id!r} version {dispatch_version} is CANCELLED and cannot "
                    f"ground destination work.",
                    "dispatch_id",
                )
            binding = self.config.move_bindings.get(dispatch.move_id)
            if binding is None:
                _refuse(
                    "MOVE_NOT_BOUND",
                    f"move_id {dispatch.move_id!r} has no destination move binding; bound moves: "
                    f"{sorted(self.config.move_bindings)}.",
                    "dispatch_id",
                )
            if destination_site_id not in self.config.destination_sites:
                _refuse(
                    "SITE_NOT_FOUND",
                    f"destination_site_id {destination_site_id!r} is not a destination site; known "
                    f"sites: {sorted(self.config.destination_sites)}.",
                    "destination_site_id",
                )
            if destination_site_id != binding.destination_site_id:
                _refuse(
                    "SITE_MISMATCH",
                    f"destination_site_id must be {binding.destination_site_id!r} for move "
                    f"{dispatch.move_id!r}.",
                    "destination_site_id",
                )
            lead = self.config.crew_members.get(crew_lead_id)
            if lead is None or lead.role != "DELIVERY_LEAD":
                _refuse(
                    "INVALID_CREW_LEAD",
                    f"crew_lead_id {crew_lead_id!r} must be a crew member with role DELIVERY_LEAD; "
                    f"accepted: {self._crew_ids('DELIVERY_LEAD')}.",
                    "crew_lead_id",
                )
            for helper_id in helpers:
                helper = self.config.crew_members.get(helper_id)
                if helper is None or helper.role != "HELPER":
                    _refuse(
                        "INVALID_HELPER",
                        f"helper_ids entry {helper_id!r} must be a crew member with role HELPER; "
                        f"accepted: {self._crew_ids('HELPER')}.",
                        "helper_ids",
                    )
            if equipment_id not in self.config.equipment:
                _refuse(
                    "EQUIPMENT_NOT_FOUND",
                    f"equipment_id {equipment_id!r} is not known; known equipment: "
                    f"{sorted(self.config.equipment)}.",
                    "equipment_id",
                )
            for code in accessorials:
                if code not in self.config.accessorials:
                    _refuse(
                        "INVALID_ACCESSORIAL",
                        f"requested_accessorials entry {code!r} is not a known accessorial; accepted: "
                        f"{sorted(self.config.accessorials)}.",
                        "requested_accessorials",
                    )
            now_text = self.config.current_time
            if work_item_id is None:
                new_id, seq = self._next_id(
                    "work_item_seq", "WORK-2026-", self.config.work_items.keys()
                )
                record = DestinationWorkItem(
                    work_item_id=new_id,
                    move_id=dispatch.move_id,
                    dispatch_id=dispatch.dispatch_id,
                    dispatch_version=dispatch.version,
                    destination_site_id=destination_site_id,
                    crew_lead_id=crew_lead_id,
                    helper_ids=helpers,
                    equipment_id=equipment_id,
                    requested_accessorials=accessorials,
                    scheduled_delivery_date=scheduled_delivery_date,
                    processed_at=now_text,
                )
                self.config.work_item_seq = seq
                self.config.work_items[new_id] = record
                return record.model_dump()
            existing = self.config.work_items.get(work_item_id)
            if existing is None:
                _refuse(
                    "WORK_ITEM_NOT_FOUND",
                    f"work_item_id {work_item_id!r} does not exist; omit it to create a new work "
                    f"item. Known work items: {sorted(self.config.work_items)}.",
                    "work_item_id",
                )
            if (existing.dispatch_id, existing.dispatch_version) != (
                dispatch.dispatch_id,
                dispatch.version,
            ):
                active = self._find_active_signature(
                    existing.dispatch_id, existing.dispatch_version
                )
                if active is not None:
                    _refuse(
                        "CITATION_LOCKED",
                        f"work item {work_item_id!r} cites dispatch {existing.dispatch_id!r} version "
                        f"{existing.dispatch_version}, which has ACTIVE custody signature "
                        f"{active.signature_id!r}; void that signature before changing the citation.",
                        "dispatch_version",
                    )
            record = DestinationWorkItem(
                work_item_id=work_item_id,
                move_id=dispatch.move_id,
                dispatch_id=dispatch.dispatch_id,
                dispatch_version=dispatch.version,
                destination_site_id=destination_site_id,
                crew_lead_id=crew_lead_id,
                helper_ids=helpers,
                equipment_id=equipment_id,
                requested_accessorials=accessorials,
                scheduled_delivery_date=scheduled_delivery_date,
                processed_at=now_text,
            )
            self.config.work_items[work_item_id] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", _first_error(exc))

    @tool
    def list_destination_work_items(
        self,
        move_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        dispatch_version: Optional[int] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List destination work items with their site, crew, equipment and scheduling fields.

        Read-only.

        Args:
            move_id: Filter to work items for this move identifier.
            dispatch_id: Filter to work items citing this dispatch business ID.
            dispatch_version: Filter to work items citing this exact dispatch version.
            limit: Page size, positive integer; defaults to 20.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            Object with items, total, limit and offset; items are ordered by
            work_item_id and carry the full work-item record.
        """
        try:
            if move_id is not None:
                move_id = _as_text(move_id, "move_id")
            if dispatch_id is not None:
                dispatch_id = _as_text(dispatch_id, "dispatch_id")
            if dispatch_version is not None:
                dispatch_version = _as_positive_int(dispatch_version, "dispatch_version")
            self._check_pagination(limit, offset)
            rows = [self.config.work_items[k] for k in sorted(self.config.work_items)]
            selected = []
            for record in rows:
                if move_id is not None and record.move_id != move_id:
                    continue
                if dispatch_id is not None and record.dispatch_id != dispatch_id:
                    continue
                if dispatch_version is not None and record.dispatch_version != dispatch_version:
                    continue
                selected.append(record.model_dump())
            total = len(selected)
            return {
                "items": selected[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope

    @tool
    def record_delivery_custody_signature(
        self,
        work_item_id: str,
        signer_name: str,
        signer_capacity: Literal["SHIPPER", "AUTHORIZED_REPRESENTATIVE"],
        signed_at: Annotated[str, Field(json_schema_extra=_DATE_TIME_FORMAT)],
    ) -> dict:
        """Record the shipper's signed delivery receipt; this is the custody transfer to CapitolMoving.

        The work item's cited dispatch must be held and not CANCELLED, signed_at must
        not precede that dispatch's pickup_at nor follow current_time, and only one
        ACTIVE signature may exist per dispatch version. A signature is required
        before a non-VOID delivery confirmation can be exported.

        Args:
            work_item_id: Destination work item whose dispatch citation is being signed.
            signer_name: Non-empty shipper or representative name.
            signer_capacity: SHIPPER or AUTHORIZED_REPRESENTATIVE.
            signed_at: Signature instant, timezone-aware ISO 8601.

        Returns:
            The ACTIVE signature with signature_id, work item, move, exact dispatch
            citation, signer, signed_at and void fields set to null.
        """
        try:
            work_item_id = _as_text(work_item_id, "work_item_id")
            signer_name = _as_text(signer_name, "signer_name")
            if signer_name.strip() == "":
                _refuse("INVALID_ARGUMENT", "signer_name must be a non-empty name.", "signer_name")
            if signer_capacity not in ("SHIPPER", "AUTHORIZED_REPRESENTATIVE"):
                _refuse(
                    "INVALID_SIGNER_CAPACITY",
                    "signer_capacity must be SHIPPER or AUTHORIZED_REPRESENTATIVE.",
                    "signer_capacity",
                )
            _parse_instant(signed_at, "signed_at")
            work_item = self.config.work_items.get(work_item_id)
            if work_item is None:
                _refuse(
                    "WORK_ITEM_NOT_FOUND",
                    f"work_item_id {work_item_id!r} does not exist; known work items: "
                    f"{sorted(self.config.work_items)}.",
                    "work_item_id",
                )
            dispatch = self._get_dispatch(work_item.dispatch_id, work_item.dispatch_version)
            if dispatch is None:
                _refuse(
                    "DISPATCH_NOT_FOUND",
                    f"work item {work_item_id!r} cites dispatch {work_item.dispatch_id!r} version "
                    f"{work_item.dispatch_version}, which is not held.",
                    "work_item_id",
                )
            if dispatch.status == "CANCELLED":
                _refuse(
                    "DISPATCH_CANCELLED",
                    f"dispatch {dispatch.dispatch_id!r} version {dispatch.version} is CANCELLED and "
                    f"cannot ground delivery custody.",
                    "work_item_id",
                )
            pickup = _parse_instant(dispatch.pickup_at, "pickup_at")
            signed = _parse_instant(signed_at, "signed_at")
            if signed < pickup:
                _refuse(
                    "INVALID_SIGNED_AT",
                    f"signed_at {signed_at!r} cannot precede the dispatch pickup_at "
                    f"{dispatch.pickup_at!r}.",
                    "signed_at",
                )
            if signed > self._now_instant():
                _refuse(
                    "INVALID_SIGNED_AT",
                    f"signed_at {signed_at!r} must not follow current_time "
                    f"{self.config.current_time!r}.",
                    "signed_at",
                )
            active = self._find_active_signature(dispatch.dispatch_id, dispatch.version)
            if active is not None:
                _refuse(
                    "SIGNATURE_EXISTS",
                    f"ACTIVE custody signature {active.signature_id!r} already covers dispatch "
                    f"{dispatch.dispatch_id!r} version {dispatch.version}; void it before recording a "
                    f"replacement.",
                    "work_item_id",
                )
            new_id, seq = self._next_id(
                "signature_seq", "SIG-2026-", self.config.signatures.keys()
            )
            record = DeliveryCustodySignature(
                signature_id=new_id,
                work_item_id=work_item.work_item_id,
                move_id=work_item.move_id,
                dispatch_id=work_item.dispatch_id,
                dispatch_version=work_item.dispatch_version,
                signer_name=signer_name,
                signer_capacity=signer_capacity,
                signed_at=signed_at,
                status="ACTIVE",
                void_reason=None,
                voided_at=None,
            )
            self.config.signature_seq = seq
            self.config.signatures[new_id] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", _first_error(exc))

    @tool
    def void_delivery_custody_signature(self, signature_id: str, reason: str) -> dict:
        """Void a signed delivery custody signature recorded in error.

        Blocked while the current version of any confirmation citing the signature is
        non-VOID; export a VOID version for that confirmation first.

        Args:
            signature_id: Custody signature ID to void.
            reason: Non-empty reason for voiding the signature.

        Returns:
            The signature with status VOID, void_reason and voided_at set from
            current_time.
        """
        try:
            signature_id = _as_text(signature_id, "signature_id")
            reason = _as_text(reason, "reason")
            if reason.strip() == "":
                _refuse(
                    "INVALID_ARGUMENT",
                    "reason must be a non-empty explanation for voiding the signature.",
                    "reason",
                )
            signature = self.config.signatures.get(signature_id)
            if signature is None:
                _refuse(
                    "SIGNATURE_NOT_FOUND",
                    f"signature_id {signature_id!r} does not exist; known signatures: "
                    f"{sorted(self.config.signatures)}.",
                    "signature_id",
                )
            if signature.status != "ACTIVE":
                _refuse(
                    "SIGNATURE_NOT_ACTIVE",
                    f"signature {signature_id!r} is already VOID (voided_at "
                    f"{signature.voided_at!r}).",
                    "signature_id",
                )
            blocking = [
                record
                for record in self._current_confirmations()
                if record.custody_signature_id == signature_id and record.status != "VOID"
            ]
            if blocking:
                labels = sorted(f"{r.confirmation_id} v{r.version}" for r in blocking)
                _refuse(
                    "SIGNATURE_IN_USE",
                    f"signature {signature_id!r} supports the current non-VOID confirmation(s) "
                    f"{labels}; export a VOID version for each before voiding the signature.",
                    "signature_id",
                )
            updated = DeliveryCustodySignature(
                **{
                    **signature.model_dump(),
                    "status": "VOID",
                    "void_reason": reason,
                    "voided_at": self.config.current_time,
                }
            )
            self.config.signatures[signature_id] = updated
            return updated.model_dump()
        except _Refusal as exc:
            return exc.envelope
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", _first_error(exc))

    @tool
    def list_delivery_custody_signatures(
        self,
        work_item_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        dispatch_version: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List custody signatures with signer, capacity, exact dispatch citation and void detail.

        Read-only.

        Args:
            work_item_id: Filter to signatures for this work item.
            dispatch_id: Filter to signatures citing this dispatch business ID.
            dispatch_version: Filter to signatures citing this exact dispatch version.
            status: Filter by ACTIVE or VOID.
            limit: Page size, positive integer; defaults to 20.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            Object with items, total, limit and offset; items are ordered by
            signature_id.
        """
        try:
            if work_item_id is not None:
                work_item_id = _as_text(work_item_id, "work_item_id")
            if dispatch_id is not None:
                dispatch_id = _as_text(dispatch_id, "dispatch_id")
            if dispatch_version is not None:
                dispatch_version = _as_positive_int(dispatch_version, "dispatch_version")
            if status is not None:
                status = _as_text(status, "status")
                if status not in ("ACTIVE", "VOID"):
                    _refuse("INVALID_STATUS", "status must be ACTIVE or VOID.", "status")
            self._check_pagination(limit, offset)
            rows = [self.config.signatures[k] for k in sorted(self.config.signatures)]
            selected = []
            for record in rows:
                if work_item_id is not None and record.work_item_id != work_item_id:
                    continue
                if dispatch_id is not None and record.dispatch_id != dispatch_id:
                    continue
                if dispatch_version is not None and record.dispatch_version != dispatch_version:
                    continue
                if status is not None and record.status != status:
                    continue
                selected.append(record.model_dump())
            total = len(selected)
            return {
                "items": selected[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope

    @tool
    def record_unpacking(
        self,
        work_item_id: str,
        unpacked_at: Annotated[str, Field(json_schema_extra=_DATE_TIME_FORMAT)],
        cartons_unpacked: int,
        debris_removed: bool,
    ) -> dict:
        """Record destination unpacking and debris removal after an active custody signature.

        Requires an ACTIVE custody signature for the work item's exact dispatch
        version; unpacked_at must not precede that signature nor follow current_time,
        and at most one ACTIVE record may exist per work item. This local record
        never changes a delivery-confirmation wire.

        Args:
            work_item_id: Destination work item being unpacked.
            unpacked_at: Unpacking instant, timezone-aware ISO 8601.
            cartons_unpacked: Cartons or pieces unpacked; zero or greater.
            debris_removed: Whether packing material or debris was removed.

        Returns:
            The ACTIVE unpacking record with unpacking_id, dispatch citation,
            unpacked_at, cartons_unpacked, debris_removed and crew_lead_id.
        """
        try:
            work_item_id = _as_text(work_item_id, "work_item_id")
            _parse_instant(unpacked_at, "unpacked_at")
            cartons_unpacked = _as_non_negative_int(cartons_unpacked, "cartons_unpacked")
            debris_removed = _as_bool_value(debris_removed, "debris_removed")
            work_item = self.config.work_items.get(work_item_id)
            if work_item is None:
                _refuse(
                    "WORK_ITEM_NOT_FOUND",
                    f"work_item_id {work_item_id!r} does not exist; known work items: "
                    f"{sorted(self.config.work_items)}.",
                    "work_item_id",
                )
            signature = self._find_active_signature(
                work_item.dispatch_id, work_item.dispatch_version
            )
            if signature is None:
                _refuse(
                    "CUSTODY_SIGNATURE_REQUIRED",
                    f"work item {work_item_id!r} has no ACTIVE custody signature for dispatch "
                    f"{work_item.dispatch_id!r} version {work_item.dispatch_version}; record the "
                    f"signed delivery receipt first.",
                    "work_item_id",
                )
            unpacked = _parse_instant(unpacked_at, "unpacked_at")
            signed = _parse_instant(signature.signed_at, "signed_at")
            if unpacked < signed:
                _refuse(
                    "INVALID_UNPACKED_AT",
                    f"unpacked_at {unpacked_at!r} cannot precede the active custody signature "
                    f"{signature.signed_at!r}.",
                    "unpacked_at",
                )
            if unpacked > self._now_instant():
                _refuse(
                    "INVALID_UNPACKED_AT",
                    f"unpacked_at {unpacked_at!r} must not follow current_time "
                    f"{self.config.current_time!r}.",
                    "unpacked_at",
                )
            for existing in self.config.unpacking_records.values():
                if existing.work_item_id == work_item_id and existing.status == "ACTIVE":
                    _refuse(
                        "UNPACKING_EXISTS",
                        f"work item {work_item_id!r} already has ACTIVE unpacking record "
                        f"{existing.unpacking_id!r}; void it before recording a replacement.",
                        "work_item_id",
                    )
            new_id, seq = self._next_id(
                "unpacking_seq", "UNP-2026-", self.config.unpacking_records.keys()
            )
            record = UnpackingRecord(
                unpacking_id=new_id,
                work_item_id=work_item.work_item_id,
                dispatch_id=work_item.dispatch_id,
                dispatch_version=work_item.dispatch_version,
                unpacked_at=unpacked_at,
                cartons_unpacked=cartons_unpacked,
                debris_removed=debris_removed,
                crew_lead_id=work_item.crew_lead_id,
                status="ACTIVE",
                void_reason=None,
                voided_at=None,
            )
            self.config.unpacking_seq = seq
            self.config.unpacking_records[new_id] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", _first_error(exc))

    @tool
    def void_unpacking_record(self, unpacking_id: str, reason: str) -> dict:
        """Void an unpacking record entered in error without changing any confirmation wire.

        Args:
            unpacking_id: Unpacking record ID to void.
            reason: Non-empty reason for voiding the record.

        Returns:
            The record with status VOID, void_reason and voided_at set from
            current_time.
        """
        try:
            unpacking_id = _as_text(unpacking_id, "unpacking_id")
            reason = _as_text(reason, "reason")
            if reason.strip() == "":
                _refuse(
                    "INVALID_ARGUMENT",
                    "reason must be a non-empty explanation for voiding the unpacking record.",
                    "reason",
                )
            record = self.config.unpacking_records.get(unpacking_id)
            if record is None:
                _refuse(
                    "UNPACKING_NOT_FOUND",
                    f"unpacking_id {unpacking_id!r} does not exist; known records: "
                    f"{sorted(self.config.unpacking_records)}.",
                    "unpacking_id",
                )
            if record.status != "ACTIVE":
                _refuse(
                    "UNPACKING_NOT_ACTIVE",
                    f"unpacking record {unpacking_id!r} is already VOID (voided_at "
                    f"{record.voided_at!r}).",
                    "unpacking_id",
                )
            updated = UnpackingRecord(
                **{
                    **record.model_dump(),
                    "status": "VOID",
                    "void_reason": reason,
                    "voided_at": self.config.current_time,
                }
            )
            self.config.unpacking_records[unpacking_id] = updated
            return updated.model_dump()
        except _Refusal as exc:
            return exc.envelope
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", _first_error(exc))

    @tool
    def list_unpacking_records(
        self,
        work_item_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List unpacking records with cartons, debris removal, crew lead and dispatch citation.

        Read-only.

        Args:
            work_item_id: Filter to unpacking records for this work item.
            dispatch_id: Filter to records citing this dispatch business ID.
            status: Filter by ACTIVE or VOID.
            limit: Page size, positive integer; defaults to 20.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            Object with items, total, limit and offset; items are ordered by
            unpacking_id.
        """
        try:
            if work_item_id is not None:
                work_item_id = _as_text(work_item_id, "work_item_id")
            if dispatch_id is not None:
                dispatch_id = _as_text(dispatch_id, "dispatch_id")
            if status is not None:
                status = _as_text(status, "status")
                if status not in ("ACTIVE", "VOID"):
                    _refuse("INVALID_STATUS", "status must be ACTIVE or VOID.", "status")
            self._check_pagination(limit, offset)
            rows = [self.config.unpacking_records[k] for k in sorted(self.config.unpacking_records)]
            selected = []
            for record in rows:
                if work_item_id is not None and record.work_item_id != work_item_id:
                    continue
                if dispatch_id is not None and record.dispatch_id != dispatch_id:
                    continue
                if status is not None and record.status != status:
                    continue
                selected.append(record.model_dump())
            total = len(selected)
            return {
                "items": selected[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope

    @tool
    def save_delivery_draft(
        self,
        dispatch_id: str,
        dispatch_version: int,
        delivered_at: Annotated[str, Field(json_schema_extra=_DATE_TIME_FORMAT)],
        piece_count_delivered: int,
        piece_count_missing: int,
        exceptions: Optional[List[Dict[str, Union[str, int]]]] = None,
        status: Optional[str] = None,
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or replace an unsent delivery-confirmation draft after validating the delivery facts.

        The dispatch must be held and not CANCELLED. delivered_at must not precede its
        pickup_at nor follow current_time; piece_count_delivered plus
        piece_count_missing must equal the dispatch inventory total; each exception
        item_id must be on that dispatch and its pieces may not exceed that item's
        pieces. Saving consumes no confirmation ID or version.

        Args:
            dispatch_id: Received dispatch business ID cited by the draft.
            dispatch_version: Exact received dispatch version cited by the draft.
            delivered_at: Delivery instant, timezone-aware ISO 8601.
            piece_count_delivered: Pieces delivered; positive integer.
            piece_count_missing: Pieces missing; zero or greater.
            exceptions: Array of objects with item_id, exception_type (NONE,
                SHORTAGE, DAMAGE or DELAY), pieces (positive integer) and note (exact
                string); defaults to an empty array meaning none noted.
            status: Optional DELIVERED, PARTIAL or REFUSED. Omit to derive PARTIAL
                when pieces are missing or a SHORTAGE is noted, else DELIVERED;
                REFUSED is accepted only as an explicit operator assertion.
            draft_id: Existing draft ID to replace; omit to create a new draft.

        Returns:
            The draft with draft_id, dispatch citation, counts, exceptions, status and
            created/updated timestamps.
        """
        try:
            dispatch_id = _as_text(dispatch_id, "dispatch_id")
            dispatch_version = _as_positive_int(dispatch_version, "dispatch_version")
            _parse_instant(delivered_at, "delivered_at")
            if draft_id is not None:
                draft_id = _as_text(draft_id, "draft_id")
            if status is not None:
                status = _as_text(status, "status")
            dispatch = self._get_dispatch(dispatch_id, dispatch_version)
            if dispatch is None:
                _refuse(
                    "DISPATCH_NOT_FOUND",
                    f"No received dispatch {dispatch_id!r} version {dispatch_version}; import it "
                    f"first. Held versions: {self._held_dispatch_summary()}.",
                    "dispatch_version",
                )
            if dispatch.status == "CANCELLED":
                _refuse(
                    "DISPATCH_CANCELLED",
                    f"dispatch {dispatch_id!r} version {dispatch_version} is CANCELLED and cannot "
                    f"ground a delivery confirmation.",
                    "dispatch_id",
                )
            cleaned = self._validate_delivery_facts(
                dispatch,
                delivered_at,
                piece_count_delivered,
                piece_count_missing,
                exceptions,
            )
            has_shortage = any(e["exception_type"] == "SHORTAGE" for e in cleaned)
            missing = _as_non_negative_int(piece_count_missing, "piece_count_missing")
            derived = "PARTIAL" if (missing > 0 or has_shortage) else "DELIVERED"
            if status is None:
                final_status = derived
            elif status == "REFUSED":
                final_status = "REFUSED"
            elif status in ("DELIVERED", "PARTIAL"):
                if status != derived:
                    _refuse(
                        "STATUS_MISMATCH",
                        f"status {status!r} does not match the derived status {derived!r} for these "
                        f"piece counts and exceptions.",
                        "status",
                    )
                final_status = status
            else:
                _refuse(
                    "INVALID_STATUS",
                    "status must be DELIVERED, PARTIAL or REFUSED; VOID is produced only by "
                    "export_delivery_confirmation.",
                    "status",
                )
            exception_models = [DeliveryException(**entry) for entry in cleaned]
            now_text = self.config.current_time
            if draft_id is None:
                new_id, seq = self._next_id("draft_seq", "DRAFT-2026-", self.config.drafts.keys())
                record = DeliveryDraft(
                    draft_id=new_id,
                    move_id=dispatch.move_id,
                    dispatch_id=dispatch.dispatch_id,
                    dispatch_version=dispatch.version,
                    delivered_at=delivered_at,
                    piece_count_delivered=piece_count_delivered,
                    piece_count_missing=missing,
                    exceptions=exception_models,
                    status=final_status,
                    created_at=now_text,
                    updated_at=now_text,
                )
                self.config.draft_seq = seq
                self.config.drafts[new_id] = record
                return record.model_dump()
            existing = self.config.drafts.get(draft_id)
            if existing is None:
                _refuse(
                    "DRAFT_NOT_FOUND",
                    f"draft_id {draft_id!r} does not exist; omit it to create a new draft. Known "
                    f"drafts: {sorted(self.config.drafts)}.",
                    "draft_id",
                )
            record = DeliveryDraft(
                draft_id=draft_id,
                move_id=dispatch.move_id,
                dispatch_id=dispatch.dispatch_id,
                dispatch_version=dispatch.version,
                delivered_at=delivered_at,
                piece_count_delivered=piece_count_delivered,
                piece_count_missing=missing,
                exceptions=exception_models,
                status=final_status,
                created_at=existing.created_at,
                updated_at=now_text,
            )
            self.config.drafts[draft_id] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", _first_error(exc))

    @tool
    def list_delivery_drafts(
        self,
        move_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List unsent delivery-confirmation drafts with citation, counts, exceptions and status.

        Read-only.

        Args:
            move_id: Filter to drafts for this move identifier.
            dispatch_id: Filter to drafts citing this dispatch business ID.
            limit: Page size, positive integer; defaults to 20.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            Object with items, total, limit and offset; items are ordered by draft_id.
        """
        try:
            if move_id is not None:
                move_id = _as_text(move_id, "move_id")
            if dispatch_id is not None:
                dispatch_id = _as_text(dispatch_id, "dispatch_id")
            self._check_pagination(limit, offset)
            rows = [self.config.drafts[k] for k in sorted(self.config.drafts)]
            selected = []
            for record in rows:
                if move_id is not None and record.move_id != move_id:
                    continue
                if dispatch_id is not None and record.dispatch_id != dispatch_id:
                    continue
                selected.append(record.model_dump())
            total = len(selected)
            return {
                "items": selected[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope

    @tool
    def discard_delivery_draft(self, draft_id: str) -> dict:
        """Discard an unsent delivery draft without consuming a confirmation ID or version.

        Args:
            draft_id: Unsent draft ID to delete.

        Returns:
            Object with draft_id and discarded set to true.
        """
        try:
            draft_id = _as_text(draft_id, "draft_id")
            if draft_id not in self.config.drafts:
                _refuse(
                    "DRAFT_NOT_FOUND",
                    f"draft_id {draft_id!r} does not exist; known drafts: "
                    f"{sorted(self.config.drafts)}.",
                    "draft_id",
                )
            del self.config.drafts[draft_id]
            return {"draft_id": draft_id, "discarded": True}
        except _Refusal as exc:
            return exc.envelope

    @tool
    def export_delivery_confirmation(
        self,
        draft_id: Optional[str] = None,
        confirmation_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Export the next versioned delivery confirmation to RelocationDesk.

        Exports a first version, a complete correction, or a terminal VOID. A normal
        export needs a draft and an ACTIVE custody signature for the draft's exact
        dispatch version; a correction must cite the current prior version and keep
        the same dispatch citation; VOID takes confirmation_id only and is terminal.
        The exported confirmation reports signed custody and never transfers custody
        itself.

        Args:
            draft_id: Unsent draft to export; omit only when status is VOID.
            confirmation_id: Existing confirmation to correct or void; omit to mint a
                new confirmation ID at version 1.
            status: Optional DELIVERED, PARTIAL, REFUSED or VOID. VOID requires
                confirmation_id and no draft; other values must match the draft status.

        Returns:
            The shared delivery-confirmation wire: confirmation_id, version,
            supersedes_version, move_id, move_version, dispatch_id,
            dispatch_version, delivered_at, piece_count_delivered,
            piece_count_missing, exceptions and status.
        """
        try:
            if draft_id is not None:
                draft_id = _as_text(draft_id, "draft_id")
            if confirmation_id is not None:
                confirmation_id = _as_text(confirmation_id, "confirmation_id")
            if status is not None:
                status = _as_text(status, "status")
            if status == "VOID":
                return self._export_void(confirmation_id, draft_id)
            if status is not None and status not in ("DELIVERED", "PARTIAL", "REFUSED"):
                _refuse(
                    "INVALID_STATUS",
                    "status must be DELIVERED, PARTIAL, REFUSED or VOID.",
                    "status",
                )
            if draft_id is None:
                _refuse(
                    "INVALID_ARGUMENT",
                    "draft_id is required unless status is VOID.",
                    "draft_id",
                )
            draft = self.config.drafts.get(draft_id)
            if draft is None:
                _refuse(
                    "DRAFT_NOT_FOUND",
                    f"draft_id {draft_id!r} does not exist; known drafts: "
                    f"{sorted(self.config.drafts)}.",
                    "draft_id",
                )
            if status is not None and status != draft.status:
                _refuse(
                    "STATUS_MISMATCH",
                    f"status {status!r} does not match the draft status {draft.status!r}.",
                    "status",
                )
            dispatch = self._get_dispatch(draft.dispatch_id, draft.dispatch_version)
            if dispatch is None:
                _refuse(
                    "DISPATCH_NOT_FOUND",
                    f"draft {draft_id!r} cites dispatch {draft.dispatch_id!r} version "
                    f"{draft.dispatch_version}, which is not held.",
                    "draft_id",
                )
            if dispatch.status == "CANCELLED":
                _refuse(
                    "DISPATCH_CANCELLED",
                    f"dispatch {dispatch.dispatch_id!r} version {dispatch.version} is CANCELLED and "
                    f"cannot ground a delivery confirmation.",
                    "draft_id",
                )
            signature = self._find_active_signature(dispatch.dispatch_id, dispatch.version)
            if signature is None:
                _refuse(
                    "CUSTODY_SIGNATURE_REQUIRED",
                    f"dispatch {dispatch.dispatch_id!r} version {dispatch.version} has no ACTIVE "
                    f"custody signature; record the signed delivery receipt before exporting.",
                    "draft_id",
                )
            cleaned = self._validate_delivery_facts(
                dispatch,
                draft.delivered_at,
                draft.piece_count_delivered,
                draft.piece_count_missing,
                [item.model_dump() for item in draft.exceptions],
            )
            exception_models = [DeliveryException(**entry) for entry in cleaned]

            if confirmation_id is None:
                for current in self._current_confirmations():
                    if (
                        current.status != "VOID"
                        and current.dispatch_id == dispatch.dispatch_id
                        and current.dispatch_version == dispatch.version
                    ):
                        _refuse(
                            "CONFIRMATION_EXISTS",
                            f"confirmation {current.confirmation_id!r} version {current.version} is "
                            f"already the current non-VOID proof for dispatch "
                            f"{dispatch.dispatch_id!r} version {dispatch.version}; correct or void it "
                            f"instead of creating a second record.",
                            "confirmation_id",
                        )
                new_id, seq = self._next_id(
                    "confirmation_seq",
                    "DEL-2026-",
                    [c.confirmation_id for c in self.config.confirmations.values()],
                )
                version = 1
                supersedes = None
            else:
                current = self._current_confirmation(confirmation_id)
                if current is None:
                    _refuse(
                        "CONFIRMATION_NOT_FOUND",
                        f"confirmation_id {confirmation_id!r} does not exist; omit it to create a new "
                        f"confirmation. Known confirmations: "
                        f"{sorted({c.confirmation_id for c in self.config.confirmations.values()})}.",
                        "confirmation_id",
                    )
                if current.status == "VOID":
                    _refuse(
                        "CONFIRMATION_TERMINAL",
                        f"confirmation {confirmation_id!r} version {current.version} is VOID and "
                        f"terminal; create replacement proof under a new confirmation_id.",
                        "confirmation_id",
                    )
                if (current.dispatch_id, current.dispatch_version) != (
                    dispatch.dispatch_id,
                    dispatch.version,
                ):
                    _refuse(
                        "CITATION_MISMATCH",
                        f"confirmation {confirmation_id!r} cites dispatch {current.dispatch_id!r} "
                        f"version {current.dispatch_version}; a correction must keep that citation, "
                        f"and changing it requires voiding and creating a new confirmation_id.",
                        "confirmation_id",
                    )
                new_id = confirmation_id
                version = current.version + 1
                supersedes = current.version
                seq = None

            record = DeliveryConfirmation(
                confirmation_id=new_id,
                version=version,
                supersedes_version=supersedes,
                move_id=dispatch.move_id,
                move_version=dispatch.move_version,
                dispatch_id=dispatch.dispatch_id,
                dispatch_version=dispatch.version,
                delivered_at=draft.delivered_at,
                piece_count_delivered=draft.piece_count_delivered,
                piece_count_missing=draft.piece_count_missing,
                exceptions=exception_models,
                status=draft.status,
                exported_at=self.config.current_time,
                custody_signature_id=signature.signature_id,
                source_draft_id=draft.draft_id,
            )
            if seq is not None:
                self.config.confirmation_seq = seq
            self.config.confirmations[_confirmation_key(new_id, version)] = record
            del self.config.drafts[draft.draft_id]
            return self._wire(record)
        except _Refusal as exc:
            return exc.envelope
        except ValidationError as exc:
            return _error("INVALID_ARGUMENT", _first_error(exc))

    def _export_void(self, confirmation_id, draft_id) -> dict:
        if draft_id is not None:
            _refuse(
                "INVALID_ARGUMENT",
                "A VOID version does not use a draft; omit draft_id.",
                "draft_id",
            )
        if confirmation_id is None:
            _refuse(
                "INVALID_ARGUMENT",
                "confirmation_id is required for a VOID version.",
                "confirmation_id",
            )
        current = self._current_confirmation(confirmation_id)
        if current is None:
            _refuse(
                "CONFIRMATION_NOT_FOUND",
                f"confirmation_id {confirmation_id!r} does not exist; known confirmations: "
                f"{sorted({c.confirmation_id for c in self.config.confirmations.values()})}.",
                "confirmation_id",
            )
        if current.status == "VOID":
            _refuse(
                "CONFIRMATION_TERMINAL",
                f"confirmation {confirmation_id!r} version {current.version} is already VOID and "
                f"terminal; create replacement proof under a new confirmation_id.",
                "confirmation_id",
            )
        record = DeliveryConfirmation(
            confirmation_id=confirmation_id,
            version=current.version + 1,
            supersedes_version=current.version,
            move_id=current.move_id,
            move_version=current.move_version,
            dispatch_id=current.dispatch_id,
            dispatch_version=current.dispatch_version,
            delivered_at=current.delivered_at,
            piece_count_delivered=current.piece_count_delivered,
            piece_count_missing=current.piece_count_missing,
            exceptions=[item.model_copy() for item in current.exceptions],
            status="VOID",
            exported_at=self.config.current_time,
            custody_signature_id=current.custody_signature_id,
            source_draft_id=None,
        )
        self.config.confirmations[_confirmation_key(confirmation_id, record.version)] = record
        return self._wire(record)

    @tool
    def list_delivery_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        move_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List exported delivery-confirmation versions with every wire field and custody lineage.

        Read-only; all versions remain readable, including terminal VOID versions.

        Args:
            confirmation_id: Filter to versions of this confirmation business ID.
            move_id: Filter to confirmations for this move identifier.
            current_only: When true return only the highest version per
                confirmation_id; when false (default) return every exported version.
            limit: Page size, positive integer; defaults to 20.
            offset: Zero-based result offset; defaults to 0.

        Returns:
            Object with items, total, limit and offset; items are ordered by
            confirmation_id and version ascending and carry the wire fields plus
            exported_at, custody signature detail, source_draft_id and is_current.
        """
        try:
            if confirmation_id is not None:
                confirmation_id = _as_text(confirmation_id, "confirmation_id")
            if move_id is not None:
                move_id = _as_text(move_id, "move_id")
            current_only = _as_bool_value(current_only, "current_only")
            self._check_pagination(limit, offset)
            rows = sorted(
                self.config.confirmations.values(),
                key=lambda c: (c.confirmation_id, c.version),
            )
            selected = []
            for record in rows:
                if confirmation_id is not None and record.confirmation_id != confirmation_id:
                    continue
                if move_id is not None and record.move_id != move_id:
                    continue
                if current_only and not self._is_current_confirmation(record):
                    continue
                selected.append(self._confirmation_readback(record))
            total = len(selected)
            return {
                "items": selected[offset : offset + limit],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as exc:
            return exc.envelope


TOOL_CLASS = CapitolMoving
