"""MillCityMoving — Minneapolis origin-agent console for the NorthStarRelocation network.

Pydantic v2 state module plus the tool class used by the origin moving supervisor to
import RelocationDesk move orders, record origin packing and signed custody, and export
versioned origin load reports to Viking Van Lines.
"""

import copy
import re
from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants and small parsing / validation helpers
# ---------------------------------------------------------------------------

CONDITIONS = ("GOOD", "DAMAGED", "MISSING")

ACCESSORIAL_CODES = (
    "PACKING",
    "UNPACKING",
    "LONG_CARRY",
    "STAIR_CARRY",
    "ELEVATOR_CARRY",
    "SHUTTLE",
    "APPLIANCE_SERVICE",
    "EXTRA_STOP",
)

Accessorial = Literal[
    "PACKING",
    "UNPACKING",
    "LONG_CARRY",
    "STAIR_CARRY",
    "ELEVATOR_CARRY",
    "SHUTTLE",
    "APPLIANCE_SERVICE",
    "EXTRA_STOP",
]

OPENING_INSTANT = "2026-06-15T13:00:00Z"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INSTANT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$"
)


class _Refuse(Exception):
    """Carries a native error envelope out of a validation helper."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def response(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        error.update(self.extra)
        return {"error": error, "success": False}


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refuse("invalid_type", f"{field} must be a non-empty string", field)
    return value


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refuse("invalid_type", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refuse(
            "invalid_value", f"{field} must be at least {minimum}, got {value}", field
        )
    return value


def _require_text_list(value: object, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refuse("invalid_type", f"{field} must be an array of strings", field)
    return [_require_text(item, f"{field}[{index}]") for index, item in enumerate(value)]


def _parse_date_text(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refuse(
            "invalid_date",
            f"{field} must be a date-only value formatted YYYY-MM-DD "
            f"(an America/Chicago calendar date), got {value!r}",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refuse("invalid_date", f"{field} {value!r} is not a real calendar date", field)


def _parse_instant_text(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not _INSTANT_RE.match(value):
        raise _Refuse(
            "invalid_instant",
            f"{field} must be a timezone-aware ISO 8601 instant such as "
            f"2026-06-22T15:30:00Z, got {value!r}",
            field,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _Refuse("invalid_instant", f"{field} {value!r} is not a valid instant", field)
    if parsed.tzinfo is None:
        raise _Refuse(
            "invalid_instant", f"{field} must carry a timezone offset", field
        )
    return parsed


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _move_key(move_id: str, version: int) -> str:
    return f"{move_id}#v{version}"


def _report_key(load_report_id: str, version: int) -> str:
    return f"{load_report_id}#v{version}"


def _validate_inventory(inventory: object) -> List[dict]:
    if not isinstance(inventory, list) or not inventory:
        raise _Refuse(
            "invalid_inventory",
            "inventory must be a non-empty array of line objects",
            "inventory",
        )
    lines: List[dict] = []
    seen: List[str] = []
    allowed = ("item_id", "description", "condition", "pieces")
    for index, raw in enumerate(inventory):
        if not isinstance(raw, dict):
            raise _Refuse(
                "invalid_inventory",
                f"inventory[{index}] must be an object with item_id, description, "
                f"condition and pieces",
                "inventory",
            )
        unknown = sorted(k for k in raw.keys() if k not in allowed)
        if unknown:
            raise _Refuse(
                "invalid_inventory",
                f"inventory[{index}] has unsupported keys {unknown}; accepted keys are "
                f"item_id, description, condition, pieces",
                "inventory",
            )
        item_id = _require_text(raw.get("item_id"), f"inventory[{index}].item_id")
        description = _require_text(raw.get("description"), f"inventory[{index}].description")
        condition = raw.get("condition")
        if condition not in CONDITIONS:
            raise _Refuse(
                "invalid_value",
                f"inventory[{index}].condition must be GOOD, DAMAGED or MISSING, "
                f"got {condition!r}",
                f"inventory[{index}].condition",
            )
        pieces = _require_int(raw.get("pieces"), f"inventory[{index}].pieces", 1)
        if item_id in seen:
            raise _Refuse(
                "duplicate_item_id",
                f"inventory item_id {item_id} appears more than once; every line needs a "
                f"unique article identification number",
                "inventory",
            )
        seen.append(item_id)
        lines.append(
            {
                "item_id": item_id,
                "description": description,
                "condition": condition,
                "pieces": pieces,
            }
        )
    return lines


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ReceivedMoveOrderVersion(BaseModel):
    """Verbatim local copy of one move-order version exported by RelocationDesk."""

    move_id: str = Field(description="Business identifier of the move order.")
    version: int = Field(ge=1, description="Positive integer version of the move order.")
    supersedes_version: Optional[int] = Field(
        description="Null on version 1; otherwise the preceding version integer."
    )
    client_id: str = Field(description="Client identifier, preserved exactly.")
    employee_id: str = Field(description="Pseudonymous employee identifier, preserved exactly.")
    origin_site_id: str = Field(description="Origin site code, preserved exactly.")
    destination_site_id: str = Field(description="Destination site code, preserved exactly.")
    pack_date: date = Field(description="Planned packing date, America/Chicago calendar date.")
    load_date: date = Field(description="Planned load date, America/Chicago calendar date.")
    delivery_window_start: date = Field(description="Planned delivery window start date.")
    delivery_window_end: date = Field(description="Planned delivery window end date.")
    estimated_weight_lb: int = Field(ge=0, description="Estimated weight in integer pounds.")
    valuation_coverage: Literal["BASIC", "FULL_VALUE"] = Field(
        description="Liability level carried from the client policy."
    )
    status: Literal["BOOKED", "CANCELLED"] = Field(description="Move order status.")
    received_at: str = Field(description="Internal import instant used to bound signatures.")


class OriginSite(BaseModel):
    """Local reference record for the Minneapolis origin apartment."""

    site_code: str = Field(description="Exact site code.")
    site_type: str = Field(description="Reference site type, e.g. apartment.")
    city: str = Field(description="City of the origin site.")
    state: str = Field(description="State of the origin site.")
    floor: int = Field(ge=0, description="Floor number used for carry planning.")
    elevator_available: bool = Field(description="Whether an elevator serves the origin.")
    stairs: int = Field(ge=0, description="Stair flights used for carry planning.")
    dock_available: bool = Field(description="Whether a loading dock is available.")
    parking_note: str = Field(description="Loading-zone or parking instruction for the crew.")


class CrewMember(BaseModel):
    """Local reference for an origin crew lead or helper."""

    crew_member_id: str = Field(description="Exact crew-member identifier.")
    name: str = Field(description="Display name.")
    role: Literal["LEAD", "HELPER"] = Field(description="LEAD or HELPER.")


class Equipment(BaseModel):
    """Local reference for origin trucks and shuttles."""

    equipment_id: str = Field(description="Exact equipment identifier.")
    type: Literal["STRAIGHT_TRUCK", "SHUTTLE"] = Field(description="Equipment type.")
    description: str = Field(description="Human-readable equipment description.")


class OriginWorkItem(BaseModel):
    """Processing record tying origin work to one exact received move version."""

    work_item_id: str = Field(description="Local work-item identifier.")
    move_id: str = Field(description="Move identifier from the received move order.")
    move_version: int = Field(ge=1, description="Exact received move version acted under.")
    origin_site_id: str = Field(description="Origin site derived from that move version.")
    crew_lead_id: str = Field(description="Crew member id with role LEAD.")
    helper_ids: List[str] = Field(description="Crew member ids with role HELPER; may be empty.")
    equipment_id: str = Field(description="Assigned origin equipment id.")
    accessorials: List[Accessorial] = Field(description="Origin service codes performed.")
    processed_at: str = Field(description="Instant the work item was created or last corrected.")


class OriginCustodySignature(BaseModel):
    """Signed origin custody evidence recorded against an exact move version."""

    signature_id: str = Field(description="Local signature identifier.")
    move_id: str = Field(description="Move the signature applies to.")
    move_version: int = Field(ge=1, description="Move version in force when signed.")
    event_type: Literal["PICKUP", "LOAD"] = Field(description="PICKUP or LOAD.")
    signer_name: str = Field(description="Name of the person signing for the household.")
    crew_lead_id: str = Field(description="Crew lead present at signing.")
    signed_at: str = Field(description="Instant of the signature.")
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or VOID.")
    void_reason: Optional[str] = Field(default=None, description="Reason retained when voided.")
    voided_at: Optional[str] = Field(default=None, description="Instant of voiding.")
    recorded_at: str = Field(description="Internal instant the record was created.")


class InventoryLine(BaseModel):
    """One descriptive-inventory line carried inside a load report."""

    item_id: str = Field(min_length=1, description="Article identification number.")
    description: str = Field(min_length=1, description="Article description.")
    condition: Literal["GOOD", "DAMAGED", "MISSING"] = Field(description="Origin condition.")
    pieces: int = Field(ge=1, description="Positive piece count for the line.")


class OriginLoadDraft(BaseModel):
    """Editable, unsent origin load report draft."""

    draft_id: str = Field(description="Local draft identifier.")
    work_item_id: str = Field(description="Origin work item the draft is prepared from.")
    target_load_report_id: Optional[str] = Field(
        default=None, description="Null for a new chain; a load_report_id for a correction."
    )
    packed_at: str = Field(description="Instant packing and inventory were completed.")
    piece_count: int = Field(ge=1, description="Total pieces; equals summed inventory pieces.")
    volume_cuft: int = Field(ge=1, description="Positive integer cubic feet.")
    shipment_weight_lb: int = Field(ge=1, description="Positive integer pounds at origin.")
    inventory: List[InventoryLine] = Field(description="Descriptive inventory lines.")
    updated_at: str = Field(description="Instant the draft was last saved.")


class OriginLoadReport(BaseModel):
    """One exported origin load report version (immutable)."""

    load_report_id: str = Field(description="Business identifier of the load-report chain.")
    version: int = Field(ge=1, description="Positive integer version.")
    supersedes_version: Optional[int] = Field(
        description="Null on version 1; otherwise the preceding version integer."
    )
    move_id: str = Field(description="Cited move identifier.")
    move_version: int = Field(ge=1, description="Exact cited move version.")
    origin_site_id: str = Field(description="Origin site derived from the cited move version.")
    packed_at: str = Field(description="Instant packing and inventory were completed.")
    loaded_at: str = Field(description="Signed LOAD instant; custody passes to the carrier.")
    piece_count: int = Field(ge=1, description="Total pieces; equals summed inventory pieces.")
    volume_cuft: int = Field(ge=1, description="Positive integer cubic feet.")
    shipment_weight_lb: int = Field(ge=1, description="Positive integer pounds at origin.")
    inventory: List[InventoryLine] = Field(description="Complete inventory snapshot.")
    status: Literal["FINAL", "VOID"] = Field(description="FINAL or VOID (terminal).")
    source_work_item_id: str = Field(description="Internal work item that produced the version.")
    pickup_signature_id: Optional[str] = Field(
        default=None, description="Internal PICKUP signature used for the version."
    )
    load_signature_id: Optional[str] = Field(
        default=None, description="Internal LOAD signature whose instant became loaded_at."
    )


def _opening_move_orders() -> Dict[str, ReceivedMoveOrderVersion]:
    row = ReceivedMoveOrderVersion(
        move_id="MOVE-2026-0142",
        version=1,
        supersedes_version=None,
        client_id="MER-0142",
        employee_id="EMP-0142",
        origin_site_id="ORIGIN-MN-0142",
        destination_site_id="DEST-WI-0142",
        pack_date="2026-06-22",
        load_date="2026-06-23",
        delivery_window_start="2026-06-26",
        delivery_window_end="2026-06-30",
        estimated_weight_lb=2400,
        valuation_coverage="FULL_VALUE",
        status="BOOKED",
        received_at=OPENING_INSTANT,
    )
    return {_move_key(row.move_id, row.version): row}


def _opening_sites() -> Dict[str, OriginSite]:
    site = OriginSite(
        site_code="ORIGIN-MN-0142",
        site_type="apartment",
        city="Minneapolis",
        state="MN",
        floor=4,
        elevator_available=True,
        stairs=1,
        dock_available=False,
        parking_note="Street loading zone; permit required",
    )
    return {site.site_code: site}


def _opening_crew() -> Dict[str, CrewMember]:
    members = [
        CrewMember(crew_member_id="CREW-101", name="A. Nguyen", role="LEAD"),
        CrewMember(crew_member_id="CREW-102", name="B. Carter", role="HELPER"),
        CrewMember(crew_member_id="CREW-103", name="C. Diaz", role="HELPER"),
    ]
    return {member.crew_member_id: member for member in members}


def _opening_equipment() -> Dict[str, Equipment]:
    rows = [
        Equipment(
            equipment_id="TRUCK-MC-01",
            type="STRAIGHT_TRUCK",
            description="26 ft straight truck",
        ),
        Equipment(
            equipment_id="SHUTTLE-MC-01",
            type="SHUTTLE",
            description="14 ft shuttle",
        ),
    ]
    return {row.equipment_id: row for row in rows}


class MillCityMovingState(BaseModel):
    """Complete MillCityMoving state: opening world plus every collected record."""

    current_time: str = Field(
        default="2026-06-15T13:00:00+00:00",
        description="Authoritative session instant stamped on new records.",
    )
    move_orders: Dict[str, ReceivedMoveOrderVersion] = Field(
        default_factory=_opening_move_orders,
        description="Received move-order versions keyed by move_id and version.",
    )
    origin_sites: Dict[str, OriginSite] = Field(
        default_factory=_opening_sites, description="Local origin site reference rows."
    )
    crew: Dict[str, CrewMember] = Field(
        default_factory=_opening_crew, description="Local crew reference rows."
    )
    equipment: Dict[str, Equipment] = Field(
        default_factory=_opening_equipment, description="Local equipment reference rows."
    )
    work_items: Dict[str, OriginWorkItem] = Field(
        default_factory=dict, description="Origin work items keyed by work_item_id."
    )
    signatures: Dict[str, OriginCustodySignature] = Field(
        default_factory=dict, description="Custody signatures keyed by signature_id."
    )
    drafts: Dict[str, OriginLoadDraft] = Field(
        default_factory=dict, description="Unsent load-report drafts keyed by draft_id."
    )
    load_reports: Dict[str, OriginLoadReport] = Field(
        default_factory=dict,
        description="Exported load report versions keyed by load_report_id and version.",
    )
    work_item_seq: int = Field(default=0, ge=0, description="Last issued work-item number.")
    signature_seq: int = Field(default=0, ge=0, description="Last issued signature number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft number.")
    load_report_seq: int = Field(
        default=0, ge=0, description="Last issued load-report number."
    )

    @field_validator("current_time")
    @classmethod
    def check_current_time(cls, value: str) -> str:
        try:
            _parse_instant_text(value, "current_time")
        except _Refuse as exc:
            raise ValueError(exc.message)
        return value


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/move_orders",
        "/origin_sites",
        "/crew",
        "/equipment",
        "/work_items",
        "/signatures",
        "/drafts",
        "/load_reports",
    ],
    "advance": [
        "/move_orders",
    ],
    "protected": [
        "/current_time",
        "/work_item_seq",
        "/signature_seq",
        "/draft_seq",
        "/load_report_seq",
        "/move_orders/*/move_id",
        "/move_orders/*/version",
        "/move_orders/*/received_at",
        "/load_reports/*/load_report_id",
        "/load_reports/*/version",
    ],
    "collections": {
        "/origin_sites": {"key": "site_code"},
        "/crew": {"key": "crew_member_id"},
        "/equipment": {"key": "equipment_id"},
        "/work_items": {"key": "work_item_id", "counter": "/work_item_seq"},
        "/signatures": {"key": "signature_id", "counter": "/signature_seq"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def _chain_versions(rows: List[dict], label: str) -> List[dict]:
    ordered = sorted(rows, key=lambda row: row["version"])
    for index, row in enumerate(ordered):
        expected_version = index + 1
        expected_supersedes = None if index == 0 else expected_version - 1
        if row["version"] != expected_version:
            raise ValueError(
                f"{label} version {row['version']}: versions must be contiguous from 1; "
                f"accepted next version is {expected_version}"
            )
        if row.get("supersedes_version") != expected_supersedes:
            raise ValueError(
                f"{label} version {row['version']}: supersedes_version must be "
                f"{expected_supersedes}, got {row.get('supersedes_version')!r}"
            )
    return ordered


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check origin-domain links and copies without mutating the supplied states."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")

    sites = after.get("origin_sites") or {}
    crew = after.get("crew") or {}
    equipment = after.get("equipment") or {}
    moves = after.get("move_orders") or {}
    work_items = after.get("work_items") or {}
    signatures = after.get("signatures") or {}
    drafts = after.get("drafts") or {}
    reports = after.get("load_reports") or {}

    moves_by_id: Dict[str, List[dict]] = {}
    for key, row in moves.items():
        if key != _move_key(row["move_id"], row["version"]):
            raise ValueError(
                f"move order row {key}: must be stored under "
                f"{_move_key(row['move_id'], row['version'])}"
            )
        moves_by_id.setdefault(row["move_id"], []).append(row)
    for move_id in sorted(moves_by_id):
        _chain_versions(moves_by_id[move_id], f"move order {move_id}")

    for work_item_id in sorted(work_items):
        work_item = work_items[work_item_id]
        if work_item["work_item_id"] != work_item_id:
            raise ValueError(
                f"origin work item {work_item_id}: work_item_id must equal its storage key"
            )
        label = f"origin work item {work_item_id}"
        move = moves.get(_move_key(work_item["move_id"], work_item["move_version"]))
        if move is None:
            raise ValueError(
                f"{label}: move {work_item['move_id']} version {work_item['move_version']} "
                f"has not been received"
            )
        if work_item["origin_site_id"] != move["origin_site_id"]:
            raise ValueError(
                f"{label}: origin_site_id must be {move['origin_site_id']} to match the "
                f"cited move version"
            )
        lead = crew.get(work_item["crew_lead_id"])
        if lead is None or lead["role"] != "LEAD":
            raise ValueError(
                f"{label}: crew_lead_id {work_item['crew_lead_id']} must be a crew member "
                f"with role LEAD"
            )
        for helper_id in work_item["helper_ids"]:
            helper = crew.get(helper_id)
            if helper is None or helper["role"] != "HELPER":
                raise ValueError(
                    f"{label}: helper id {helper_id} must be a crew member with role HELPER"
                )
        if work_item["equipment_id"] not in equipment:
            raise ValueError(
                f"{label}: equipment_id {work_item['equipment_id']} is not an equipment row"
            )

    for signature_id in sorted(signatures):
        signature = signatures[signature_id]
        label = f"custody signature {signature_id}"
        if signature["signature_id"] != signature_id:
            raise ValueError(f"{label}: signature_id must equal its storage key")
        if _move_key(signature["move_id"], signature["move_version"]) not in moves:
            raise ValueError(
                f"{label}: move {signature['move_id']} version "
                f"{signature['move_version']} has not been received"
            )
        lead = crew.get(signature["crew_lead_id"])
        if lead is None or lead["role"] != "LEAD":
            raise ValueError(
                f"{label}: crew_lead_id {signature['crew_lead_id']} must be a crew member "
                f"with role LEAD"
            )
        if signature["status"] == "VOID" and not signature.get("void_reason"):
            raise ValueError(f"{label}: a VOID signature must retain a void_reason")

    for draft_id in sorted(drafts):
        draft = drafts[draft_id]
        label = f"origin load draft {draft_id}"
        if draft["draft_id"] != draft_id:
            raise ValueError(f"{label}: draft_id must equal its storage key")
        work_item = work_items.get(draft["work_item_id"])
        if work_item is None:
            raise ValueError(
                f"{label}: work_item_id {draft['work_item_id']} is not an origin work item"
            )
        total = sum(line["pieces"] for line in draft["inventory"])
        if total != draft["piece_count"]:
            raise ValueError(
                f"{label}: piece_count {draft['piece_count']} must equal the inventory "
                f"piece total {total}"
            )
        if draft.get("target_load_report_id") is not None:
            target = draft.get("target_load_report_id")
            versions = [
                row for row in reports.values() if row["load_report_id"] == target
            ]
            if not versions:
                raise ValueError(
                    f"{label}: target_load_report_id {target} has no exported version"
                )
            if versions[0]["move_id"] != work_item["move_id"]:
                raise ValueError(
                    f"{label}: target_load_report_id {target} belongs to move "
                    f"{versions[0]['move_id']}, not {work_item['move_id']}"
                )

    live_by_move: Dict[str, List[str]] = {}
    reports_by_id: Dict[str, List[dict]] = {}
    for key, row in reports.items():
        if key != _report_key(row["load_report_id"], row["version"]):
            raise ValueError(
                f"load report row {key}: must be stored under "
                f"{_report_key(row['load_report_id'], row['version'])}"
            )
        reports_by_id.setdefault(row["load_report_id"], []).append(row)
    for load_report_id in sorted(reports_by_id):
        ordered = _chain_versions(reports_by_id[load_report_id], f"load report {load_report_id}")
        for row in ordered:
            label = f"load report {load_report_id} version {row['version']}"
            if _move_key(row["move_id"], row["move_version"]) not in moves:
                raise ValueError(
                    f"{label}: cited move {row['move_id']} version {row['move_version']} "
                    f"has not been received"
                )
            if row["source_work_item_id"] not in work_items:
                raise ValueError(
                    f"{label}: source_work_item_id {row['source_work_item_id']} is not an "
                    f"origin work item"
                )
            total = sum(line["pieces"] for line in row["inventory"])
            if total != row["piece_count"]:
                raise ValueError(
                    f"{label}: piece_count {row['piece_count']} must equal the inventory "
                    f"piece total {total}"
                )
        current = ordered[-1]
        if current["status"] != "VOID":
            live_by_move.setdefault(current["move_id"], []).append(load_report_id)
    for move_id in sorted(live_by_move):
        live = live_by_move[move_id]
        if len(live) > 1:
            raise ValueError(
                f"move {move_id}: only one non-VOID current load report is allowed, found "
                f"{sorted(live)}"
            )

    if mode == "advance":
        for key, row in (before.get("move_orders") or {}).items():
            if key in moves and moves[key] != row:
                raise ValueError(
                    f"received move order {key} is immutable; RelocationDesk must send a "
                    f"correction as a new version citing supersedes_version "
                    f"{row['version']}"
                )
    for key, row in (before.get("load_reports") or {}).items():
        if key in reports and reports[key] != row:
            raise ValueError(
                f"exported load report {key} is immutable; a correction must be a new "
                f"version citing supersedes_version {row['version']}"
            )
    for key, row in (before.get("signatures") or {}).items():
        current = signatures.get(key)
        if current is None:
            raise ValueError(
                f"custody signature {key} is retained evidence and cannot be deleted; void "
                f"it instead so status becomes VOID"
            )
        if current == row:
            continue
        if row["status"] != "ACTIVE" or current["status"] != "VOID":
            raise ValueError(
                f"custody signature {key}: only an ACTIVE signature may change, into status "
                f"VOID with a void_reason and voided_at"
            )
        for field in (
            "signature_id",
            "move_id",
            "move_version",
            "event_type",
            "signer_name",
            "crew_lead_id",
            "signed_at",
            "recorded_at",
        ):
            if current[field] != row[field]:
                raise ValueError(
                    f"custody signature {key}: {field} is retained evidence and cannot change"
                )
        if not current.get("void_reason") or not current.get("voided_at"):
            raise ValueError(
                f"custody signature {key}: a VOID signature needs a void_reason and voided_at"
            )


# ---------------------------------------------------------------------------
# Runtime time hook
# ---------------------------------------------------------------------------


def advance(state: dict, new_time: str) -> dict:
    """Move the session clock to a later instant; no origin record changes with time."""
    _parse_instant_text(new_time, "new_time")
    candidate = copy.deepcopy(state)
    candidate["current_time"] = new_time
    MillCityMovingState(**candidate)
    return candidate


# ---------------------------------------------------------------------------
# Serializers for the public response contract
# ---------------------------------------------------------------------------


def _wire_move(row: ReceivedMoveOrderVersion) -> dict:
    return {
        "move_id": row.move_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "client_id": row.client_id,
        "employee_id": row.employee_id,
        "origin_site_id": row.origin_site_id,
        "destination_site_id": row.destination_site_id,
        "pack_date": row.pack_date.isoformat(),
        "load_date": row.load_date.isoformat(),
        "delivery_window_start": row.delivery_window_start.isoformat(),
        "delivery_window_end": row.delivery_window_end.isoformat(),
        "estimated_weight_lb": row.estimated_weight_lb,
        "valuation_coverage": row.valuation_coverage,
        "status": row.status,
    }


def _wire_report(row: OriginLoadReport) -> dict:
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
        "inventory": [line.model_dump() for line in row.inventory],
        "status": row.status,
    }


def _crew_out(member: CrewMember) -> dict:
    return {
        "crew_member_id": member.crew_member_id,
        "name": member.name,
        "role": member.role,
    }


def _equipment_out(row: Equipment) -> dict:
    return {
        "equipment_id": row.equipment_id,
        "type": row.type,
        "description": row.description,
    }


def _site_out(row: OriginSite) -> dict:
    return {
        "site_code": row.site_code,
        "site_type": row.site_type,
        "city": row.city,
        "state": row.state,
        "floor": row.floor,
        "elevator_available": row.elevator_available,
        "stairs": row.stairs,
        "dock_available": row.dock_available,
        "parking_note": row.parking_note,
    }


def _sig_out(sig: OriginCustodySignature) -> dict:
    return {
        "signature_id": sig.signature_id,
        "move_id": sig.move_id,
        "move_version": sig.move_version,
        "event_type": sig.event_type,
        "signer_name": sig.signer_name,
        "crew_lead_id": sig.crew_lead_id,
        "signed_at": sig.signed_at,
        "status": sig.status,
        "void_reason": sig.void_reason,
        "voided_at": sig.voided_at,
        "recorded_at": sig.recorded_at,
    }


def _wi_out(work_item: OriginWorkItem) -> dict:
    return {
        "work_item_id": work_item.work_item_id,
        "move_id": work_item.move_id,
        "move_version": work_item.move_version,
        "origin_site_id": work_item.origin_site_id,
        "crew_lead_id": work_item.crew_lead_id,
        "helper_ids": list(work_item.helper_ids),
        "equipment_id": work_item.equipment_id,
        "accessorials": list(work_item.accessorials),
        "processed_at": work_item.processed_at,
    }


def _draft_out(draft: OriginLoadDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "work_item_id": draft.work_item_id,
        "target_load_report_id": draft.target_load_report_id,
        "packed_at": draft.packed_at,
        "piece_count": draft.piece_count,
        "volume_cuft": draft.volume_cuft,
        "shipment_weight_lb": draft.shipment_weight_lb,
        "inventory": [line.model_dump() for line in draft.inventory],
        "updated_at": draft.updated_at,
    }


# ---------------------------------------------------------------------------
# Tool class
# ---------------------------------------------------------------------------


class MillCityMoving:
    """Minneapolis origin agent console: move-order intake, custody and load handoff."""

    def __init__(self, config: dict):
        self.config = MillCityMovingState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now_text(self) -> str:
        return _format_instant(_parse_instant_text(self.config.current_time, "current_time"))

    def _install(self, candidate: dict) -> None:
        try:
            state = MillCityMovingState(**candidate)
        except ValidationError as exc:
            errors = exc.errors()
            first = errors[0] if errors else {"msg": "validation error", "loc": ()}
            location = ".".join(str(part) for part in first.get("loc", ()))
            raise _Refuse(
                "invalid_request",
                f"Requested change does not form a valid state ({location}: {first.get('msg')})",
            )
        self.config = state

    def _move_versions(self, move_id: str) -> List[ReceivedMoveOrderVersion]:
        rows = [row for row in self.config.move_orders.values() if row.move_id == move_id]
        rows.sort(key=lambda row: row.version)
        return rows

    def _current_move(self, move_id: str) -> Optional[ReceivedMoveOrderVersion]:
        rows = self._move_versions(move_id)
        return rows[-1] if rows else None

    def _work_item_for(self, move_id: str, move_version: int) -> Optional[OriginWorkItem]:
        for work_item in self.config.work_items.values():
            if work_item.move_id == move_id and work_item.move_version == move_version:
                return work_item
        return None

    def _report_cites_work_item(self, work_item_id: str) -> bool:
        for row in self.config.load_reports.values():
            if row.source_work_item_id == work_item_id:
                return True
        return False

    def _chains_for_move(self, move_id: str) -> Dict[str, List[OriginLoadReport]]:
        chains: Dict[str, List[OriginLoadReport]] = {}
        for row in self.config.load_reports.values():
            if row.move_id == move_id:
                chains.setdefault(row.load_report_id, []).append(row)
        for versions in chains.values():
            versions.sort(key=lambda row: row.version)
        return {key: chains[key] for key in sorted(chains)}

    def _current_report(self, load_report_id: str) -> Optional[OriginLoadReport]:
        rows = [
            row
            for row in self.config.load_reports.values()
            if row.load_report_id == load_report_id
        ]
        if not rows:
            return None
        rows.sort(key=lambda row: row.version)
        return rows[-1]

    def _live_chains(self, move_id: str) -> Dict[str, OriginLoadReport]:
        live: Dict[str, OriginLoadReport] = {}
        for load_report_id, versions in self._chains_for_move(move_id).items():
            current = versions[-1]
            if current.status != "VOID":
                live[load_report_id] = current
        return live

    def _active_signature(
        self, move_id: str, event_type: str
    ) -> Optional[OriginCustodySignature]:
        rows = [
            sig
            for sig in self.config.signatures.values()
            if sig.move_id == move_id
            and sig.event_type == event_type
            and sig.status == "ACTIVE"
        ]
        rows.sort(key=lambda sig: sig.signature_id)
        return rows[0] if rows else None

    def _load_report_ids(self) -> Dict[str, bool]:
        ids: Dict[str, bool] = {}
        for row in self.config.load_reports.values():
            ids[row.load_report_id] = True
        return ids

    @staticmethod
    def _next_id(prefix: str, counter_value: int, taken: Dict[str, bool]):
        sequence = counter_value + 1
        while True:
            candidate = f"{prefix}-{sequence:04d}"
            if candidate not in taken:
                return candidate, sequence
            sequence += 1

    def _report_view(self, row: OriginLoadReport, is_current: bool) -> dict:
        out = _wire_report(row)
        out["is_current"] = is_current
        out["source_work_item_id"] = row.source_work_item_id
        pickup = (
            self.config.signatures.get(row.pickup_signature_id)
            if row.pickup_signature_id
            else None
        )
        load = (
            self.config.signatures.get(row.load_signature_id)
            if row.load_signature_id
            else None
        )
        out["pickup_signature_id"] = row.pickup_signature_id
        out["pickup_signature_status"] = pickup.status if pickup else None
        out["load_signature_id"] = row.load_signature_id
        out["load_signature_status"] = load.status if load else None
        return out

    # -- 1. move-order intake ----------------------------------------------

    @tool
    def import_move_order(
        self,
        move_id: str,
        version: int,
        supersedes_version: Optional[int],
        client_id: str,
        employee_id: str,
        origin_site_id: str,
        destination_site_id: str,
        pack_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        load_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        delivery_window_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        delivery_window_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
        estimated_weight_lb: int,
        valuation_coverage: Literal["BASIC", "FULL_VALUE"],
        status: Literal["BOOKED", "CANCELLED"],
    ) -> dict:
        """Import one RelocationDesk move-order version and store it verbatim.

        Version 1 must have a null supersedes_version; each later version must be exactly
        the current highest version plus one and must cite that version. An exact
        re-import and a same-identity different-content version are refused without any
        write. RelocationDesk date and coverage choices are preserved as received.

        Args:
            move_id: Exact move-order identifier from RelocationDesk, e.g. MOVE-2026-0142.
            version: Positive integer version; 1 is the first order, each correction adds one.
            supersedes_version: Null on version 1; otherwise the preceding version integer.
            client_id: Client identifier, preserved exactly.
            employee_id: Pseudonymous employee identifier, preserved exactly.
            origin_site_id: Origin site code, preserved exactly.
            destination_site_id: Destination site code, preserved exactly; need not be local.
            pack_date: Planned packing date, date-only YYYY-MM-DD in America/Chicago.
            load_date: Planned load date, date-only YYYY-MM-DD in America/Chicago.
            delivery_window_start: Delivery window start, date-only YYYY-MM-DD.
            delivery_window_end: Delivery window end, date-only YYYY-MM-DD.
            estimated_weight_lb: Estimated shipment weight in integer pounds; not certified.
            valuation_coverage: BASIC or FULL_VALUE liability level.
            status: BOOKED or CANCELLED.

        Returns:
            The stored wire object with all fourteen received values (move_id, version,
            supersedes_version, ids, dates, estimated_weight_lb, valuation_coverage,
            status); use its version for list_move_orders and get_move_order reads.
        """
        try:
            _require_text(move_id, "move_id")
            _require_int(version, "version", 1)
            if supersedes_version is not None:
                _require_int(supersedes_version, "supersedes_version", 1)
            _require_text(client_id, "client_id")
            _require_text(employee_id, "employee_id")
            _require_text(origin_site_id, "origin_site_id")
            _require_text(destination_site_id, "destination_site_id")
            parsed_pack = _parse_date_text(pack_date, "pack_date")
            parsed_load = _parse_date_text(load_date, "load_date")
            parsed_start = _parse_date_text(delivery_window_start, "delivery_window_start")
            parsed_end = _parse_date_text(delivery_window_end, "delivery_window_end")
            _require_int(estimated_weight_lb, "estimated_weight_lb", 0)
            if valuation_coverage not in ("BASIC", "FULL_VALUE"):
                raise _Refuse(
                    "invalid_value",
                    f"valuation_coverage must be BASIC or FULL_VALUE, got "
                    f"{valuation_coverage!r}",
                    "valuation_coverage",
                )
            if status not in ("BOOKED", "CANCELLED"):
                raise _Refuse(
                    "invalid_value",
                    f"status must be BOOKED or CANCELLED, got {status!r}",
                    "status",
                )

            incoming = {
                "move_id": move_id,
                "version": version,
                "supersedes_version": supersedes_version,
                "client_id": client_id,
                "employee_id": employee_id,
                "origin_site_id": origin_site_id,
                "destination_site_id": destination_site_id,
                "pack_date": parsed_pack.isoformat(),
                "load_date": parsed_load.isoformat(),
                "delivery_window_start": parsed_start.isoformat(),
                "delivery_window_end": parsed_end.isoformat(),
                "estimated_weight_lb": estimated_weight_lb,
                "valuation_coverage": valuation_coverage,
                "status": status,
            }

            key = _move_key(move_id, version)
            existing = self.config.move_orders.get(key)
            if existing is not None:
                if _wire_move(existing) == incoming:
                    raise _Refuse(
                        "duplicate_import",
                        f"Move order {move_id} version {version} has already been imported "
                        f"verbatim",
                        "version",
                    )
                raise _Refuse(
                    "version_conflict",
                    f"Move order {move_id} version {version} is already held with different "
                    f"content; RelocationDesk must send the change as version "
                    f"{version + 1}",
                    "version",
                )

            current = self._current_move(move_id)
            if current is None:
                if version != 1:
                    raise _Refuse(
                        "invalid_version",
                        f"The first received version of move {move_id} must be version 1, "
                        f"got {version}",
                        "version",
                    )
                if supersedes_version is not None:
                    raise _Refuse(
                        "invalid_supersedes_version",
                        f"Move order {move_id} version 1 must have supersedes_version null",
                        "supersedes_version",
                    )
            else:
                if version != current.version + 1:
                    raise _Refuse(
                        "invalid_version",
                        f"Move order {move_id} currently holds version {current.version}; "
                        f"the next accepted version is {current.version + 1}",
                        "version",
                    )
                if supersedes_version != current.version:
                    raise _Refuse(
                        "invalid_supersedes_version",
                        f"Move order {move_id} version {version} must cite "
                        f"supersedes_version {current.version}",
                        "supersedes_version",
                    )

            row = ReceivedMoveOrderVersion(received_at=self._now_text(), **incoming)
            candidate = self.config.model_dump()
            candidate["move_orders"][key] = row.model_dump()
            self._install(candidate)
            return _wire_move(self.config.move_orders[key])
        except _Refuse as exc:
            return exc.response()

    # -- 2. move-order reads ----------------------------------------------

    @tool
    def list_move_orders(
        self,
        status: Optional[Literal["BOOKED", "CANCELLED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current received move order per move with its processing state.

        One row per move_id is returned, carrying the highest received version. A move is
        reported as processed once an origin work item exists for that exact version.

        Args:
            status: Optional filter, BOOKED or CANCELLED; omit for all statuses.
            limit: Maximum rows to return; default 50, must be at least 1.
            offset: Number of matching rows to skip; default 0.

        Returns:
            items, total, limit and offset. Each item has the current wire values plus
            current_version, processed and work_item_id; processed is false for the
            opening MOVE-2026-0142 v1 and total counts matching current moves.
        """
        try:
            if status is not None and status not in ("BOOKED", "CANCELLED"):
                raise _Refuse(
                    "invalid_value",
                    f"status must be BOOKED or CANCELLED, got {status!r}",
                    "status",
                )
            _require_int(limit, "limit", 1)
            _require_int(offset, "offset", 0)

            move_ids = sorted({row.move_id for row in self.config.move_orders.values()})
            items = []
            for move_id in move_ids:
                current = self._current_move(move_id)
                if current is None:
                    continue
                if status is not None and current.status != status:
                    continue
                work_item = self._work_item_for(current.move_id, current.version)
                items.append(
                    {
                        "move_id": current.move_id,
                        "current_version": current.version,
                        "client_id": current.client_id,
                        "employee_id": current.employee_id,
                        "origin_site_id": current.origin_site_id,
                        "destination_site_id": current.destination_site_id,
                        "pack_date": current.pack_date.isoformat(),
                        "load_date": current.load_date.isoformat(),
                        "delivery_window_start": current.delivery_window_start.isoformat(),
                        "delivery_window_end": current.delivery_window_end.isoformat(),
                        "estimated_weight_lb": current.estimated_weight_lb,
                        "valuation_coverage": current.valuation_coverage,
                        "status": current.status,
                        "processed": work_item is not None,
                        "work_item_id": work_item.work_item_id if work_item else None,
                    }
                )
            return {
                "items": items[offset : offset + limit],
                "total": len(items),
                "limit": limit,
                "offset": offset,
            }
        except _Refuse as exc:
            return exc.response()

    @tool
    def get_move_order(self, move_id: str, version: Optional[int] = None) -> dict:
        """Read every received version of one move order, or one exact version.

        Earlier versions stay readable after a correction; the highest version is current.

        Args:
            move_id: Move identifier to read, e.g. MOVE-2026-0142.
            version: Exact version to read; omit to return all received versions.

        Returns:
            With version: the wire values plus is_current, processed and work_item_id.
            Without: move_id, current_version and versions, each carrying the wire values
            plus is_current, processed and work_item_id.
        """
        try:
            _require_text(move_id, "move_id")
            current = self._current_move(move_id)
            if version is not None:
                _require_int(version, "version", 1)
                row = self.config.move_orders.get(_move_key(move_id, version))
                if row is None:
                    raise _Refuse(
                        "unknown_version",
                        f"Move {move_id} has no received version {version}",
                        "version",
                    )
                work_item = self._work_item_for(move_id, version)
                out = _wire_move(row)
                out["is_current"] = bool(current is not None and current.version == version)
                out["processed"] = work_item is not None
                out["work_item_id"] = work_item.work_item_id if work_item else None
                return out

            rows = self._move_versions(move_id)
            if not rows:
                raise _Refuse(
                    "unknown_move", f"No received move order for move_id {move_id}", "move_id"
                )
            versions = []
            for row in rows:
                work_item = self._work_item_for(move_id, row.version)
                entry = _wire_move(row)
                entry["is_current"] = row.version == rows[-1].version
                entry["processed"] = work_item is not None
                entry["work_item_id"] = work_item.work_item_id if work_item else None
                versions.append(entry)
            return {
                "move_id": move_id,
                "current_version": rows[-1].version,
                "versions": versions,
            }
        except _Refuse as exc:
            return exc.response()

    @tool
    def get_origin_site(self, site_code: str) -> dict:
        """Read the local Minneapolis origin-site reference for crew planning.

        Args:
            site_code: Origin site code, normally ORIGIN-MN-0142.

        Returns:
            site_code, site_type, city, state, floor, elevator_available, stairs,
            dock_available and parking_note; an unknown site code is refused.
        """
        try:
            _require_text(site_code, "site_code")
            site = self.config.origin_sites.get(site_code)
            if site is None:
                raise _Refuse(
                    "unknown_site",
                    f"No local origin-site reference row for site_code {site_code}",
                    "site_code",
                )
            return _site_out(site)
        except _Refuse as exc:
            return exc.response()

    @tool
    def list_origin_resources(self) -> dict:
        """List assignable origin crew and equipment ids.

        Returns:
            crew entries (crew_member_id, name, role LEAD or HELPER) and equipment entries
            (equipment_id, type STRAIGHT_TRUCK or SHUTTLE, description) for
            process_origin_order and sign_origin_custody.
        """
        try:
            crew = [
                _crew_out(self.config.crew[key]) for key in sorted(self.config.crew)
            ]
            equipment = [
                _equipment_out(self.config.equipment[key])
                for key in sorted(self.config.equipment)
            ]
            return {"crew": crew, "equipment": equipment}
        except _Refuse as exc:
            return exc.response()

    # -- 3. origin preparation --------------------------------------------

    @tool
    def process_origin_order(
        self,
        move_id: str,
        move_version: int,
        crew_lead_id: str,
        helper_ids: List[str],
        equipment_id: str,
        accessorials: List[Accessorial],
    ) -> dict:
        """Create or correct the origin work item for a received, current, BOOKED move version.

        The cited version must be the highest received version and BOOKED, and its origin
        site must be a local origin-site reference row. A work item that already produced
        an exported load report can no longer be changed. Processing is internal and
        commits nothing to another member.

        Args:
            move_id: Received move identifier, e.g. MOVE-2026-0142.
            move_version: Exact received move version to process; must be current.
            crew_lead_id: Crew member id with role LEAD from list_origin_resources.
            helper_ids: Crew member ids with role HELPER; may be empty, no lead, no repeats.
            equipment_id: Equipment id from list_origin_resources.
            accessorials: Origin service codes from PACKING, UNPACKING, LONG_CARRY,
                STAIR_CARRY, ELEVATOR_CARRY, SHUTTLE, APPLIANCE_SERVICE, EXTRA_STOP; may
                be empty, no repeats.

        Returns:
            The work item with work_item_id, move_id, move_version, origin_site_id,
            crew_lead_id, helper_ids, equipment_id, accessorials and processed_at; pass the
            work_item_id to save_origin_load_draft and get_origin_work_item.
        """
        try:
            _require_text(move_id, "move_id")
            _require_int(move_version, "move_version", 1)
            _require_text(crew_lead_id, "crew_lead_id")
            helpers = _require_text_list(helper_ids, "helper_ids")
            _require_text(equipment_id, "equipment_id")
            accessorial_list = _require_text_list(accessorials, "accessorials")

            move = self.config.move_orders.get(_move_key(move_id, move_version))
            if move is None:
                raise _Refuse(
                    "unknown_move_version",
                    f"Move order {move_id} version {move_version} has not been received",
                    "move_version",
                )
            current = self._current_move(move_id)
            if current is None or current.version != move_version:
                raise _Refuse(
                    "stale_move_version",
                    f"Move {move_id} current version is "
                    f"{current.version if current else 'none'}; origin work must cite the "
                    f"current version",
                    "move_version",
                )
            if move.status != "BOOKED":
                raise _Refuse(
                    "move_not_booked",
                    f"Move order {move_id} version {move_version} is {move.status}; origin "
                    f"work requires a BOOKED order",
                    "move_version",
                )
            if move.origin_site_id not in self.config.origin_sites:
                raise _Refuse(
                    "unknown_origin_site",
                    f"Origin site {move.origin_site_id} is not a local origin-site reference "
                    f"row; origin work cannot be confirmed for it",
                    "move_version",
                )

            lead = self.config.crew.get(crew_lead_id)
            if lead is None or lead.role != "LEAD":
                raise _Refuse(
                    "invalid_crew_lead",
                    f"crew_lead_id {crew_lead_id} must be a crew member with role LEAD",
                    "crew_lead_id",
                )
            cleaned_helpers: List[str] = []
            for helper_id in helpers:
                member = self.config.crew.get(helper_id)
                if member is None or member.role != "HELPER":
                    raise _Refuse(
                        "invalid_helper",
                        f"helper_ids entry {helper_id} must be a crew member with role HELPER",
                        "helper_ids",
                    )
                if helper_id == crew_lead_id:
                    raise _Refuse(
                        "invalid_helper",
                        f"helper_ids must not include the crew lead {crew_lead_id}",
                        "helper_ids",
                    )
                if helper_id in cleaned_helpers:
                    raise _Refuse(
                        "invalid_helper",
                        f"helper_ids must not repeat {helper_id}; keep one entry per helper",
                        "helper_ids",
                    )
                cleaned_helpers.append(helper_id)

            if equipment_id not in self.config.equipment:
                raise _Refuse(
                    "unknown_equipment",
                    f"equipment_id {equipment_id} is not a local equipment row",
                    "equipment_id",
                )

            cleaned_accessorials: List[str] = []
            for code in accessorial_list:
                if code not in ACCESSORIAL_CODES:
                    raise _Refuse(
                        "invalid_accessorial",
                        f"accessorial {code} is not one of {', '.join(ACCESSORIAL_CODES)}",
                        "accessorials",
                    )
                if code in cleaned_accessorials:
                    raise _Refuse(
                        "invalid_accessorial",
                        f"accessorial {code} is listed twice; keep one entry per service",
                        "accessorials",
                    )
                cleaned_accessorials.append(code)

            existing = self._work_item_for(move_id, move_version)
            candidate = self.config.model_dump()
            if existing is not None:
                if self._report_cites_work_item(existing.work_item_id):
                    raise _Refuse(
                        "work_item_locked",
                        f"Origin work item {existing.work_item_id} already has an exported "
                        f"load report and can no longer be changed",
                        "move_version",
                    )
                work_item_id = existing.work_item_id
            else:
                work_item_id, sequence = self._next_id(
                    "WORK", self.config.work_item_seq, self.config.work_items
                )
                candidate["work_item_seq"] = sequence

            item = OriginWorkItem(
                work_item_id=work_item_id,
                move_id=move_id,
                move_version=move_version,
                origin_site_id=move.origin_site_id,
                crew_lead_id=crew_lead_id,
                helper_ids=cleaned_helpers,
                equipment_id=equipment_id,
                accessorials=cleaned_accessorials,
                processed_at=self._now_text(),
            )
            candidate["work_items"][work_item_id] = item.model_dump()
            self._install(candidate)
            return _wi_out(self.config.work_items[work_item_id])
        except _Refuse as exc:
            return exc.response()

    @tool
    def get_origin_work_item(self, work_item_id: str) -> dict:
        """Read one origin work item with its crew, equipment, custody signatures and drafts.

        Args:
            work_item_id: Work item id returned by process_origin_order, e.g. WORK-0001.

        Returns:
            The work item fields with crew_lead, helpers, equipment, accessorials and
            processed_at, plus custody_signatures for the move with
            active_pickup_signature_id, active_load_signature_id and drafts (each with
            effective_loaded_at from the active LOAD signature, or null).
        """
        try:
            _require_text(work_item_id, "work_item_id")
            work_item = self.config.work_items.get(work_item_id)
            if work_item is None:
                raise _Refuse(
                    "unknown_work_item", f"No origin work item {work_item_id}", "work_item_id"
                )
            lead = self.config.crew.get(work_item.crew_lead_id)
            helpers = [self.config.crew.get(helper) for helper in work_item.helper_ids]
            equipment = self.config.equipment.get(work_item.equipment_id)
            signatures = [
                sig
                for sig in self.config.signatures.values()
                if sig.move_id == work_item.move_id
            ]
            signatures.sort(key=lambda sig: (sig.recorded_at, sig.signature_id))
            active_pickup = self._active_signature(work_item.move_id, "PICKUP")
            active_load = self._active_signature(work_item.move_id, "LOAD")
            drafts = [
                draft
                for draft in self.config.drafts.values()
                if draft.work_item_id == work_item_id
            ]
            drafts.sort(key=lambda draft: draft.draft_id)
            return {
                "work_item_id": work_item.work_item_id,
                "move_id": work_item.move_id,
                "move_version": work_item.move_version,
                "origin_site_id": work_item.origin_site_id,
                "crew_lead": _crew_out(lead) if lead else None,
                "helpers": [_crew_out(member) for member in helpers if member is not None],
                "equipment": _equipment_out(equipment) if equipment else None,
                "accessorials": list(work_item.accessorials),
                "processed_at": work_item.processed_at,
                "custody_signatures": [_sig_out(sig) for sig in signatures],
                "active_pickup_signature_id": (
                    active_pickup.signature_id if active_pickup else None
                ),
                "active_load_signature_id": active_load.signature_id if active_load else None,
                "drafts": [
                    {
                        **_draft_out(draft),
                        "effective_loaded_at": active_load.signed_at if active_load else None,
                    }
                    for draft in drafts
                ],
            }
        except _Refuse as exc:
            return exc.response()

    # -- 4. origin custody -------------------------------------------------

    @tool
    def sign_origin_custody(
        self,
        move_id: str,
        move_version: int,
        event_type: Literal["PICKUP", "LOAD"],
        signer_name: str,
        crew_lead_id: str,
        signed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record one signed origin custody event against the move version in force.

        The cited version must be received, current and BOOKED. signed_at must be at or
        after that version's import instant and at or before the session clock. PICKUP
        requires no active PICKUP or LOAD for the move; LOAD requires an active PICKUP
        signed no later than signed_at and no active LOAD. Signed evidence, not a move
        order or load report, transfers custody.

        Args:
            move_id: Move identifier for the custody event.
            move_version: Current received move version in force at signing.
            event_type: PICKUP (custody to the origin agent) or LOAD (custody to the carrier).
            signer_name: Name of the person signing for the employee or household.
            crew_lead_id: Crew member id with role LEAD present at signing.
            signed_at: Timezone-aware ISO 8601 instant of the signature.

        Returns:
            The ACTIVE signature with signature_id, move_id, move_version, event_type,
            signer_name, crew_lead_id, signed_at, status, void_reason, voided_at and
            recorded_at; the LOAD signed_at becomes the exported report's loaded_at.
        """
        try:
            _require_text(move_id, "move_id")
            _require_int(move_version, "move_version", 1)
            if event_type not in ("PICKUP", "LOAD"):
                raise _Refuse(
                    "invalid_value",
                    f"event_type must be PICKUP or LOAD, got {event_type!r}",
                    "event_type",
                )
            _require_text(signer_name, "signer_name")
            _require_text(crew_lead_id, "crew_lead_id")
            signed_moment = _parse_instant_text(signed_at, "signed_at")

            move = self.config.move_orders.get(_move_key(move_id, move_version))
            if move is None:
                raise _Refuse(
                    "unknown_move_version",
                    f"Move order {move_id} version {move_version} has not been received",
                    "move_version",
                )
            current = self._current_move(move_id)
            if current is None or current.version != move_version:
                raise _Refuse(
                    "stale_move_version",
                    f"Move {move_id} current version is "
                    f"{current.version if current else 'none'}; a custody event must be "
                    f"signed against the current received version",
                    "move_version",
                )
            if move.status != "BOOKED":
                raise _Refuse(
                    "move_not_booked",
                    f"Move order {move_id} version {move_version} is {move.status}; custody "
                    f"cannot be signed for a cancelled order",
                    "move_version",
                )
            lead = self.config.crew.get(crew_lead_id)
            if lead is None or lead.role != "LEAD":
                raise _Refuse(
                    "invalid_crew_lead",
                    f"crew_lead_id {crew_lead_id} must be a crew member with role LEAD",
                    "crew_lead_id",
                )

            received_moment = _parse_instant_text(move.received_at, "received_at")
            if signed_moment < received_moment:
                raise _Refuse(
                    "signed_before_receipt",
                    f"signed_at {signed_at} precedes the import of move {move_id} version "
                    f"{move_version} at {move.received_at}",
                    "signed_at",
                )
            now_moment = _parse_instant_text(self.config.current_time, "current_time")
            if signed_moment > now_moment:
                raise _Refuse(
                    "signed_in_future",
                    f"signed_at {signed_at} is after the session clock "
                    f"{self.config.current_time}",
                    "signed_at",
                )

            active_pickup = self._active_signature(move_id, "PICKUP")
            active_load = self._active_signature(move_id, "LOAD")
            if event_type == "PICKUP":
                if active_pickup is not None:
                    raise _Refuse(
                        "duplicate_custody_event",
                        f"Move {move_id} already has active PICKUP signature "
                        f"{active_pickup.signature_id}; void it before signing a new pickup",
                        "event_type",
                    )
                if active_load is not None:
                    raise _Refuse(
                        "custody_order",
                        f"Move {move_id} already has active LOAD signature "
                        f"{active_load.signature_id}; custody has passed to the carrier",
                        "event_type",
                    )
            else:
                if active_load is not None:
                    raise _Refuse(
                        "duplicate_custody_event",
                        f"Move {move_id} already has active LOAD signature "
                        f"{active_load.signature_id}; void it before signing a new load",
                        "event_type",
                    )
                if active_pickup is None:
                    raise _Refuse(
                        "pickup_required",
                        f"Move {move_id} needs an active PICKUP signature before origin load "
                        f"custody can be signed",
                        "event_type",
                    )
                pickup_moment = _parse_instant_text(active_pickup.signed_at, "signed_at")
                if signed_moment < pickup_moment:
                    raise _Refuse(
                        "signed_before_pickup",
                        f"LOAD signed_at {signed_at} precedes the active PICKUP signature at "
                        f"{active_pickup.signed_at}",
                        "signed_at",
                    )

            signature_id, sequence = self._next_id(
                "SIG", self.config.signature_seq, self.config.signatures
            )
            signature = OriginCustodySignature(
                signature_id=signature_id,
                move_id=move_id,
                move_version=move_version,
                event_type=event_type,
                signer_name=signer_name,
                crew_lead_id=crew_lead_id,
                signed_at=_format_instant(signed_moment),
                status="ACTIVE",
                void_reason=None,
                voided_at=None,
                recorded_at=self._now_text(),
            )
            candidate = self.config.model_dump()
            candidate["signature_seq"] = sequence
            candidate["signatures"][signature_id] = signature.model_dump()
            self._install(candidate)
            return _sig_out(self.config.signatures[signature_id])
        except _Refuse as exc:
            return exc.response()

    @tool
    def void_origin_custody(self, signature_id: str, reason: str) -> dict:
        """Void a custody signature signed in error, retaining the reason.

        An active PICKUP cannot be voided while an active LOAD exists for the same move;
        void the LOAD first. Voiding never rewrites an exported load report version; that
        report must be withdrawn with its own VOID version.

        Args:
            signature_id: Signature id returned by sign_origin_custody.
            reason: Non-empty reason retained on the voided signature.

        Returns:
            The signature with status VOID, void_reason and voided_at set to the session
            clock, plus its original signed_at and recorded_at; re-voiding is refused.
        """
        try:
            _require_text(signature_id, "signature_id")
            _require_text(reason, "reason")
            signature = self.config.signatures.get(signature_id)
            if signature is None:
                raise _Refuse(
                    "unknown_signature",
                    f"No custody signature {signature_id}",
                    "signature_id",
                )
            if signature.status == "VOID":
                raise _Refuse(
                    "already_void",
                    f"Custody signature {signature_id} is already VOID",
                    "signature_id",
                )
            if signature.event_type == "PICKUP":
                active_load = self._active_signature(signature.move_id, "LOAD")
                if active_load is not None:
                    raise _Refuse(
                        "active_load_exists",
                        f"Move {signature.move_id} still has active LOAD signature "
                        f"{active_load.signature_id}; void the LOAD signature before the "
                        f"PICKUP signature",
                        "signature_id",
                    )

            candidate = self.config.model_dump()
            candidate["signatures"][signature_id]["status"] = "VOID"
            candidate["signatures"][signature_id]["void_reason"] = reason
            candidate["signatures"][signature_id]["voided_at"] = self._now_text()
            self._install(candidate)
            return _sig_out(self.config.signatures[signature_id])
        except _Refuse as exc:
            return exc.response()

    # -- 5. load report drafting and export --------------------------------

    @tool
    def save_origin_load_draft(
        self,
        work_item_id: str,
        packed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        piece_count: int,
        volume_cuft: int,
        shipment_weight_lb: int,
        inventory: List[Dict[str, Union[str, int]]],
        draft_id: Optional[str] = None,
        target_load_report_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent origin load report draft; nothing reaches the carrier.

        No load_report_id or version is consumed until export. packed_at cannot be after
        the session clock. piece_count must equal the summed inventory pieces. Omit
        target_load_report_id for a new chain, which is refused while the move still has a
        non-VOID current report; supply one to correct that report's current version.

        Args:
            work_item_id: Origin work item id from process_origin_order.
            packed_at: Timezone-aware ISO 8601 instant packing and inventory were completed.
            piece_count: Positive total pieces; must equal summed inventory pieces.
            volume_cuft: Positive integer cubic feet.
            shipment_weight_lb: Positive integer pounds recorded at origin; not the
                carrier's certified weight.
            inventory: Non-empty array of lines, each an object with item_id string,
                description string, condition GOOD, DAMAGED or MISSING, and positive
                integer pieces; item ids must be unique.
            draft_id: Existing draft to update; omit to create a new draft.
            target_load_report_id: Existing load_report_id to correct; omit for a new chain.

        Returns:
            The stored draft with draft_id, work_item_id, target_load_report_id, packed_at,
            piece_count, volume_cuft, shipment_weight_lb, inventory and updated_at; pass
            the draft_id to export_origin_load_report or discard_origin_load_draft.
        """
        try:
            _require_text(work_item_id, "work_item_id")
            packed_moment = _parse_instant_text(packed_at, "packed_at")
            _require_int(piece_count, "piece_count", 1)
            _require_int(volume_cuft, "volume_cuft", 1)
            _require_int(shipment_weight_lb, "shipment_weight_lb", 1)
            lines = _validate_inventory(inventory)
            total = sum(line["pieces"] for line in lines)
            if total != piece_count:
                raise _Refuse(
                    "piece_count_mismatch",
                    f"piece_count {piece_count} does not equal the inventory piece total "
                    f"{total}",
                    "piece_count",
                )
            now_moment = _parse_instant_text(self.config.current_time, "current_time")
            if packed_moment > now_moment:
                raise _Refuse(
                    "packed_in_future",
                    f"packed_at {packed_at} is after the session clock "
                    f"{self.config.current_time}",
                    "packed_at",
                )

            work_item = self.config.work_items.get(work_item_id)
            if work_item is None:
                raise _Refuse(
                    "unknown_work_item", f"No origin work item {work_item_id}", "work_item_id"
                )

            candidate = self.config.model_dump()
            if draft_id is not None:
                _require_text(draft_id, "draft_id")
                existing = self.config.drafts.get(draft_id)
                if existing is None:
                    raise _Refuse("unknown_draft", f"No origin load draft {draft_id}", "draft_id")
                if existing.work_item_id != work_item_id:
                    raise _Refuse(
                        "draft_work_item_mismatch",
                        f"Draft {draft_id} belongs to work item {existing.work_item_id}, not "
                        f"{work_item_id}",
                        "draft_id",
                    )
                stored_draft_id = draft_id
            else:
                stored_draft_id, sequence = self._next_id(
                    "DRAFT", self.config.draft_seq, self.config.drafts
                )
                candidate["draft_seq"] = sequence

            if target_load_report_id is not None:
                _require_text(target_load_report_id, "target_load_report_id")
                target_current = self._current_report(target_load_report_id)
                if target_current is None:
                    raise _Refuse(
                        "unknown_load_report",
                        f"No exported load report {target_load_report_id}",
                        "target_load_report_id",
                    )
                if target_current.move_id != work_item.move_id:
                    raise _Refuse(
                        "load_report_move_mismatch",
                        f"Load report {target_load_report_id} belongs to move "
                        f"{target_current.move_id}, not {work_item.move_id}",
                        "target_load_report_id",
                    )
                if target_current.status == "VOID":
                    raise _Refuse(
                        "report_void_terminal",
                        f"Load report {target_load_report_id} current version "
                        f"{target_current.version} is VOID; VOID is terminal, prepare a new "
                        f"chain instead",
                        "target_load_report_id",
                    )
            else:
                live = self._live_chains(work_item.move_id)
                if live:
                    live_id = sorted(live)[0]
                    raise _Refuse(
                        "existing_current_report",
                        f"Move {work_item.move_id} already has non-VOID current load report "
                        f"{live_id}; correct it by supplying target_load_report_id or export a "
                        f"VOID version first",
                        "target_load_report_id",
                    )

            draft = OriginLoadDraft(
                draft_id=stored_draft_id,
                work_item_id=work_item_id,
                target_load_report_id=target_load_report_id,
                packed_at=_format_instant(packed_moment),
                piece_count=piece_count,
                volume_cuft=volume_cuft,
                shipment_weight_lb=shipment_weight_lb,
                inventory=[InventoryLine(**line) for line in lines],
                updated_at=self._now_text(),
            )
            candidate["drafts"][stored_draft_id] = draft.model_dump()
            self._install(candidate)
            return _draft_out(self.config.drafts[stored_draft_id])
        except _Refuse as exc:
            return exc.response()

    @tool
    def discard_origin_load_draft(self, draft_id: str) -> dict:
        """Discard an unsent load report draft without consuming an id or a version.

        Args:
            draft_id: Draft id returned by save_origin_load_draft.

        Returns:
            draft_id and discarded true. No load report, signature or version changes.
        """
        try:
            _require_text(draft_id, "draft_id")
            if draft_id not in self.config.drafts:
                raise _Refuse("unknown_draft", f"No origin load draft {draft_id}", "draft_id")
            candidate = self.config.model_dump()
            candidate["drafts"].pop(draft_id, None)
            self._install(candidate)
            return {"draft_id": draft_id, "discarded": True}
        except _Refuse as exc:
            return exc.response()

    @tool
    def export_origin_load_report(
        self, draft_id: Optional[str] = None, void_load_report_id: Optional[str] = None
    ) -> dict:
        """Export the next versioned origin load report to Viking Van Lines.

        Provide exactly one of draft_id (a FINAL export) or void_load_report_id (a VOID
        withdrawal). A FINAL export requires a current BOOKED move version, active PICKUP
        and LOAD signatures for the move, packed_at at or before the LOAD signature
        instant, valid inventory arithmetic, and either no non-VOID current report for the
        move (new chain) or the named chain to correct. The wire loaded_at is the active
        LOAD signature instant. VOID is terminal for its load_report_id; an aborted load is
        also reflected by voiding the LOAD signature separately.

        Args:
            draft_id: Draft id for a FINAL export; omit when withdrawing.
            void_load_report_id: Exported load_report_id to withdraw; omit for a FINAL export.

        Returns:
            The exact flat wire object (load_report_id, version, supersedes_version, move_id,
            move_version, origin_site_id, packed_at, loaded_at, piece_count, volume_cuft,
            shipment_weight_lb, inventory, status) for the new version.
        """
        try:
            if (draft_id is None) == (void_load_report_id is None):
                raise _Refuse(
                    "invalid_arguments",
                    "Provide exactly one of draft_id or void_load_report_id",
                    "draft_id",
                )

            if draft_id is not None:
                _require_text(draft_id, "draft_id")
                draft = self.config.drafts.get(draft_id)
                if draft is None:
                    raise _Refuse(
                        "unknown_draft", f"No origin load draft {draft_id}", "draft_id"
                    )
                work_item = self.config.work_items.get(draft.work_item_id)
                if work_item is None:
                    raise _Refuse(
                        "unknown_work_item",
                        f"Draft {draft_id} references unknown work item "
                        f"{draft.work_item_id}",
                        "draft_id",
                    )
                move = self.config.move_orders.get(
                    _move_key(work_item.move_id, work_item.move_version)
                )
                if move is None:
                    raise _Refuse(
                        "unknown_move_version",
                        f"Move order {work_item.move_id} version {work_item.move_version} "
                        f"has not been received",
                        "move_version",
                    )
                current_move = self._current_move(work_item.move_id)
                if current_move is None or current_move.version != move.version:
                    raise _Refuse(
                        "stale_move_version",
                        f"A FINAL load report must cite the current move version; "
                        f"{work_item.move_id} current version is "
                        f"{current_move.version if current_move else 'none'} but the work "
                        f"item cites {move.version}",
                        "move_version",
                    )
                if move.status != "BOOKED":
                    raise _Refuse(
                        "move_not_booked",
                        f"Move order {work_item.move_id} version {move.version} is "
                        f"{move.status}; no FINAL load report may be exported",
                        "move_version",
                    )

                pickup_signature = self._active_signature(work_item.move_id, "PICKUP")
                load_signature = self._active_signature(work_item.move_id, "LOAD")
                if pickup_signature is None:
                    raise _Refuse(
                        "pickup_signature_required",
                        f"Move {work_item.move_id} needs an active PICKUP signature before a "
                        f"FINAL load report can be exported",
                        "draft_id",
                    )
                if load_signature is None:
                    raise _Refuse(
                        "load_signature_required",
                        f"Move {work_item.move_id} needs an active LOAD signature before a "
                        f"FINAL load report can be exported",
                        "draft_id",
                    )

                packed_moment = _parse_instant_text(draft.packed_at, "packed_at")
                loaded_moment = _parse_instant_text(load_signature.signed_at, "loaded_at")
                if packed_moment > loaded_moment:
                    raise _Refuse(
                        "packed_after_load",
                        f"packed_at {draft.packed_at} must be at or before the LOAD signature "
                        f"instant {load_signature.signed_at}",
                        "packed_at",
                    )

                lines = _validate_inventory([line.model_dump() for line in draft.inventory])
                total = sum(line["pieces"] for line in lines)
                if total != draft.piece_count:
                    raise _Refuse(
                        "piece_count_mismatch",
                        f"piece_count {draft.piece_count} does not equal the inventory piece "
                        f"total {total}",
                        "piece_count",
                    )
                _require_int(draft.volume_cuft, "volume_cuft", 1)
                _require_int(draft.shipment_weight_lb, "shipment_weight_lb", 1)

                if draft.target_load_report_id is None:
                    live = self._live_chains(work_item.move_id)
                    if live:
                        live_id = sorted(live)[0]
                        raise _Refuse(
                            "existing_current_report",
                            f"Move {work_item.move_id} already has non-VOID current load "
                            f"report {live_id}; correct it with target_load_report_id or "
                            f"export a VOID version first",
                            "target_load_report_id",
                        )
                    load_report_id, sequence = self._next_id(
                        "LOAD", self.config.load_report_seq, self._load_report_ids()
                    )
                    version = 1
                    supersedes = None
                    new_sequence = sequence
                else:
                    target = draft.target_load_report_id
                    target_current = self._current_report(target)
                    if target_current is None:
                        raise _Refuse(
                            "unknown_load_report",
                            f"No exported load report {target}",
                            "target_load_report_id",
                        )
                    if target_current.move_id != work_item.move_id:
                        raise _Refuse(
                            "load_report_move_mismatch",
                            f"Load report {target} belongs to move "
                            f"{target_current.move_id}, not {work_item.move_id}",
                            "target_load_report_id",
                        )
                    if target_current.status == "VOID":
                        raise _Refuse(
                            "report_void_terminal",
                            f"Load report {target} current version "
                            f"{target_current.version} is VOID; a re-attempt needs a new "
                            f"chain",
                            "target_load_report_id",
                        )
                    load_report_id = target
                    version = target_current.version + 1
                    supersedes = target_current.version
                    new_sequence = None

                report = OriginLoadReport(
                    load_report_id=load_report_id,
                    version=version,
                    supersedes_version=supersedes,
                    move_id=move.move_id,
                    move_version=move.version,
                    origin_site_id=move.origin_site_id,
                    packed_at=_format_instant(packed_moment),
                    loaded_at=_format_instant(loaded_moment),
                    piece_count=draft.piece_count,
                    volume_cuft=draft.volume_cuft,
                    shipment_weight_lb=draft.shipment_weight_lb,
                    inventory=[InventoryLine(**line) for line in lines],
                    status="FINAL",
                    source_work_item_id=work_item.work_item_id,
                    pickup_signature_id=pickup_signature.signature_id,
                    load_signature_id=load_signature.signature_id,
                )
                candidate = self.config.model_dump()
                key = _report_key(load_report_id, version)
                candidate["load_reports"][key] = report.model_dump()
                candidate["drafts"].pop(draft_id, None)
                if new_sequence is not None:
                    candidate["load_report_seq"] = new_sequence
                self._install(candidate)
                return _wire_report(self.config.load_reports[key])

            _require_text(void_load_report_id, "void_load_report_id")
            current_report = self._current_report(void_load_report_id)
            if current_report is None:
                raise _Refuse(
                    "unknown_load_report",
                    f"No exported load report {void_load_report_id}",
                    "void_load_report_id",
                )
            if current_report.status == "VOID":
                raise _Refuse(
                    "report_void_terminal",
                    f"Load report {void_load_report_id} current version "
                    f"{current_report.version} is already VOID; VOID is terminal for this "
                    f"load_report_id",
                    "void_load_report_id",
                )
            void_row = OriginLoadReport(
                load_report_id=current_report.load_report_id,
                version=current_report.version + 1,
                supersedes_version=current_report.version,
                move_id=current_report.move_id,
                move_version=current_report.move_version,
                origin_site_id=current_report.origin_site_id,
                packed_at=current_report.packed_at,
                loaded_at=current_report.loaded_at,
                piece_count=current_report.piece_count,
                volume_cuft=current_report.volume_cuft,
                shipment_weight_lb=current_report.shipment_weight_lb,
                inventory=[line.model_copy() for line in current_report.inventory],
                status="VOID",
                source_work_item_id=current_report.source_work_item_id,
                pickup_signature_id=current_report.pickup_signature_id,
                load_signature_id=current_report.load_signature_id,
            )
            candidate = self.config.model_dump()
            key = _report_key(void_load_report_id, void_row.version)
            candidate["load_reports"][key] = void_row.model_dump()
            self._install(candidate)
            return _wire_report(self.config.load_reports[key])
        except _Refuse as exc:
            return exc.response()

    @tool
    def get_origin_load_report(
        self,
        load_report_id: Optional[str] = None,
        move_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read exported origin load report versions with their chain and custody evidence.

        Superseded and VOID versions stay readable. Supply load_report_id (optionally with
        move_id for a consistency check, and version for one exact version) or move_id alone.

        Args:
            load_report_id: Specific load-report chain to read, e.g. LOAD-0001.
            move_id: Move whose load-report chains should be read; used alone or with
                load_report_id.
            version: Exact version to read; only valid together with load_report_id.

        Returns:
            With load_report_id: the chain's load_report_id, move_id, current_version and
            versions (or one version), each with the wire values, is_current,
            source_work_item_id and pickup/load signature ids and current statuses. With
            move_id alone: move_id and reports, one entry per chain.
        """
        try:
            if load_report_id is None and move_id is None:
                raise _Refuse(
                    "invalid_arguments",
                    "Provide load_report_id, move_id, or both",
                    "load_report_id",
                )
            if load_report_id is not None:
                _require_text(load_report_id, "load_report_id")
                if move_id is not None:
                    _require_text(move_id, "move_id")
                if version is not None:
                    _require_int(version, "version", 1)
                rows = [
                    row
                    for row in self.config.load_reports.values()
                    if row.load_report_id == load_report_id
                ]
                if not rows:
                    raise _Refuse(
                        "unknown_load_report",
                        f"No exported load report {load_report_id}",
                        "load_report_id",
                    )
                rows.sort(key=lambda row: row.version)
                if move_id is not None and rows[0].move_id != move_id:
                    raise _Refuse(
                        "load_report_move_mismatch",
                        f"Load report {load_report_id} belongs to move {rows[0].move_id}, not "
                        f"{move_id}",
                        "move_id",
                    )
                if version is not None:
                    for row in rows:
                        if row.version == version:
                            return self._report_view(row, row.version == rows[-1].version)
                    raise _Refuse(
                        "unknown_version",
                        f"Load report {load_report_id} has no exported version {version}",
                        "version",
                    )
                return {
                    "load_report_id": load_report_id,
                    "move_id": rows[0].move_id,
                    "current_version": rows[-1].version,
                    "versions": [
                        self._report_view(row, row.version == rows[-1].version) for row in rows
                    ],
                }

            if version is not None:
                raise _Refuse(
                    "invalid_arguments",
                    "version may only be used together with load_report_id",
                    "version",
                )
            _require_text(move_id, "move_id")
            if not self._move_versions(move_id):
                raise _Refuse(
                    "unknown_move", f"No received move order for move_id {move_id}", "move_id"
                )
            reports = []
            for chain_id, versions in self._chains_for_move(move_id).items():
                reports.append(
                    {
                        "load_report_id": chain_id,
                        "current_version": versions[-1].version,
                        "versions": [
                            self._report_view(row, row.version == versions[-1].version)
                            for row in versions
                        ],
                    }
                )
            return {"move_id": move_id, "reports": reports}
        except _Refuse as exc:
            return exc.response()


DATABASE_SCHEMA = [
    ReceivedMoveOrderVersion,
    OriginSite,
    CrewMember,
    Equipment,
    OriginWorkItem,
    OriginCustodySignature,
    InventoryLine,
    OriginLoadDraft,
    OriginLoadReport,
    MillCityMovingState,
]

TOOL_CLASS = MillCityMoving
