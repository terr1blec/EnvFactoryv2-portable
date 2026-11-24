"""PrairieCargoAir: maintenance-control desk for Prairie Cargo Air at Wichita.

The operator owns the tail record and due list for N742PC, drafts and exports the
C-check work order to Stearman Aero, and receives / posts the repair station's
versioned maintenance release. It performs no maintenance, inspection or release.
"""

import datetime as _dt
import math
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CheckType = Literal["C_CHECK", "A_CHECK", "LINE"]
ScopeCode = Literal[
    "LANDING_GEAR_OVERHAUL",
    "NDT",
    "AIRFRAME_STRUCTURE",
    "COMPONENT_REPLACEMENT",
]
WorkOrderStatus = Literal["ISSUED", "WITHDRAWN"]
ReleaseStatus = Literal["RELEASED", "VOID"]
AcceptanceStatus = Literal["ACCEPTED", "DISCREPANCY", "STALE", "VOID"]
PostingStatus = Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN", "VOID"]
DueStatus = Literal["DUE", "IN_WORK", "COMPLIED"]
MaintenanceStatus = Literal["RELEASED", "IN_C_CHECK", "C_CHECK_DUE"]
IntervalBasis = Literal["FLIGHT_HOURS", "FLIGHT_CYCLES", "CALENDAR"]
DiscrepancyCode = Literal[
    "WORK_ORDER_VERSION_NOT_FOUND",
    "WORK_ORDER_VERSION_SUPERSEDED",
    "WORK_ORDER_WITHDRAWN",
    "TAIL_NOT_FOUND",
    "CERTIFICATE_MISMATCH",
    "RELEASE_BEFORE_WORK_ORDER",
]

OPERATOR_TAIL = "N742PC"
OPENING_TIME = "2026-09-14T14:00:00+00:00"
DEFAULT_REPAIR_STATION_CERT = "CRS-145-2214"
WORK_ORDER_PREFIX = "WO-2026-"
DRAFT_PREFIX = "DRF-2026-"
POSTING_PREFIX = "RPP-2026-"
DISCREPANCY_PREFIX = "DISC-2026-"
SCOPE_CODES = (
    "LANDING_GEAR_OVERHAUL",
    "NDT",
    "AIRFRAME_STRUCTURE",
    "COMPONENT_REPLACEMENT",
)


class ToolError(Exception):
    """Controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


# --------------------------------------------------------------------------- #
# input helpers
# --------------------------------------------------------------------------- #


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ToolError("VALIDATION_ERROR", f"{field} must be a string", field)
    if not value.strip():
        raise ToolError("VALIDATION_ERROR", f"{field} must be a non-empty string", field)
    return value


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError("VALIDATION_ERROR", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise ToolError(
            "VALIDATION_ERROR", f"{field} must be an integer of at least {minimum}", field
        )
    return value


def _require_number(value: object, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError("VALIDATION_ERROR", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise ToolError("VALIDATION_ERROR", f"{field} must be a finite number", field)
    if minimum is not None and number < minimum:
        raise ToolError("VALIDATION_ERROR", f"{field} must be at least {minimum}", field)
    return number


def _require_date(value: object, field: str) -> _dt.date:
    text = _require_text(value, field)
    try:
        parsed = _dt.date.fromisoformat(text)
    except ValueError:
        raise ToolError(
            "VALIDATION_ERROR",
            f"{field} must be a calendar date in YYYY-MM-DD format in America/Chicago",
            field,
        )
    if parsed.isoformat() != text:
        raise ToolError(
            "VALIDATION_ERROR",
            f"{field} must be a calendar date in YYYY-MM-DD format in America/Chicago",
            field,
        )
    return parsed


def _parse_instant(value: object, field: str) -> _dt.datetime:
    text = _require_text(value, field)
    candidate = text[:-1] + "+00:00" if text[-1:] in ("Z", "z") else text
    try:
        parsed = _dt.datetime.fromisoformat(candidate)
    except ValueError:
        raise ToolError(
            "VALIDATION_ERROR",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-14T14:00:00Z",
            field,
        )
    if parsed.tzinfo is None:
        raise ToolError(
            "VALIDATION_ERROR",
            f"{field} must carry a UTC offset so the instant is unambiguous",
            field,
        )
    return parsed


def _instant_sort_key(value: object) -> _dt.datetime:
    try:
        return _parse_instant(value, "timestamp")
    except ToolError:
        return _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)


def _require_scope_codes(value: object) -> List[str]:
    if not isinstance(value, list):
        raise ToolError(
            "VALIDATION_ERROR", "scope_codes must be an array of scope code strings", "scope_codes"
        )
    codes: List[str] = []
    for entry in value:
        if not isinstance(entry, str) or entry not in SCOPE_CODES:
            raise ToolError(
                "VALIDATION_ERROR",
                f"scope_codes entries must be among {list(SCOPE_CODES)}; got {entry!r}",
                "scope_codes",
            )
        if entry in codes:
            raise ToolError(
                "VALIDATION_ERROR", f"scope_codes must not repeat {entry}", "scope_codes"
            )
        codes.append(entry)
    if not codes:
        raise ToolError(
            "VALIDATION_ERROR", "scope_codes must contain at least one scope code", "scope_codes"
        )
    return codes


def _render_id(prefix: str, number: int, width: int = 4) -> str:
    return prefix + str(number).zfill(width)


def _next_numeric_id(values: List[Optional[str]], prefix: str, width: int, counter: int) -> str:
    highest = max(0, int(counter or 0))
    for value in values:
        if isinstance(value, str) and value.startswith(prefix):
            suffix = value[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    return _render_id(prefix, highest + 1, width)


def _work_order_key(work_order_id: str, version: int) -> str:
    return f"{work_order_id}#v{version}"


def _release_key(release_id: str, version: int) -> str:
    return f"{release_id}#v{version}"


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #


class Aircraft(BaseModel):
    """Operator-owned tail record; its maintenance status is derived from postings and work orders."""

    tail_number: str = Field(description="Tail registration; N742PC for this operator.")
    aircraft_type: str = Field(description="Aircraft type copied to exported work orders.")
    operator_code: str = Field(description="Operator code copied to exported work orders.")
    maintenance_status: MaintenanceStatus = Field(
        default="C_CHECK_DUE",
        description="Derived: RELEASED, IN_C_CHECK or C_CHECK_DUE.",
    )


class DueListItem(BaseModel):
    """Operator maintenance due-list row; the planning source for work orders."""

    due_list_item_id: str = Field(description="Local due-list row ID.")
    tail_number: str = Field(description="Tail the due item belongs to.")
    check_identifier: str = Field(description="Operator task or check identifier.")
    check_type: CheckType = Field(description="C_CHECK, A_CHECK or LINE.")
    interval_basis: IntervalBasis = Field(
        description="FLIGHT_HOURS, FLIGHT_CYCLES or CALENDAR."
    )
    next_due_date: Optional[str] = Field(
        default=None, description="Program due date YYYY-MM-DD in America/Chicago; null unless CALENDAR."
    )
    next_due_hours: Optional[float] = Field(
        default=None, description="Decimal flight-hour due value; null unless FLIGHT_HOURS."
    )
    next_due_cycles: Optional[int] = Field(
        default=None, description="Flight-cycle due value; null unless FLIGHT_CYCLES."
    )
    status: DueStatus = Field(default="DUE", description="Derived: DUE, IN_WORK or COMPLIED.")
    current_work_order_id: Optional[str] = Field(
        default=None, description="Linked work-order ID whose highest version is ISSUED."
    )
    current_work_order_version: Optional[int] = Field(
        default=None, description="Version of the linked ISSUED work order."
    )


class WorkOrderDraft(BaseModel):
    """Unsent local work-order plan with no wire presence and no consumed version."""

    draft_id: str = Field(description="Local draft ID.")
    due_list_item_id: str = Field(description="Source due-list row.")
    tail_number: str = Field(description="Derived from the due-list item.")
    aircraft_type: str = Field(description="Derived from the tail record.")
    operator_code: str = Field(description="Derived from the tail record.")
    check_type: CheckType = Field(description="Derived from the due-list item.")
    induction_date: str = Field(description="Check start date YYYY-MM-DD in America/Chicago.")
    due_date: str = Field(description="Planned completion date YYYY-MM-DD in America/Chicago.")
    scope_codes: List[ScopeCode] = Field(description="Unique non-empty authorized scope codes.")
    planned_labor_hours: float = Field(description="Decimal hours, at least 0.")
    currency: Literal["USD"] = Field(default="USD", description="ISO 4217 currency; USD only.")
    target_work_order_id: Optional[str] = Field(
        default=None, description="Existing work-order ID this draft corrects; null for a new ID."
    )


class MaintenanceWorkOrder(BaseModel):
    """One exported version of an operator work order: business ID plus integer version."""

    work_order_id: str = Field(description="Business ID shared on the wire.")
    version: int = Field(ge=1, description="Integer version; highest version is current.")
    work_order_status: WorkOrderStatus = Field(description="ISSUED or WITHDRAWN.")
    operator_code: str = Field(description="Operator code, PCA-01.")
    tail_number: str = Field(description="Tail registration the check applies to.")
    aircraft_type: str = Field(description="Aircraft type.")
    check_type: CheckType = Field(description="C_CHECK, A_CHECK or LINE.")
    induction_date: str = Field(description="Check start date YYYY-MM-DD in America/Chicago.")
    due_date: str = Field(description="Planned completion date YYYY-MM-DD in America/Chicago.")
    scope_codes: List[ScopeCode] = Field(description="Authorized scope codes only.")
    planned_labor_hours: float = Field(description="Decimal planned hours.")
    currency: Literal["USD"] = Field(default="USD", description="ISO 4217 currency; USD only.")
    issued_at: str = Field(description="Wire issuance instant, fixed for the life of the ID.")
    exported_at: str = Field(description="Local export instant of this version; not on the wire.")
    due_list_item_id: str = Field(description="Local due-list link; not on the wire.")


class MaintenanceRelease(BaseModel):
    """Immutable operator copy of one received Stearman Aero maintenance-release version."""

    maintenance_release_id: str = Field(description="Business ID from the wire.")
    version: int = Field(ge=1, description="Integer version; highest version held is current.")
    work_order_id: str = Field(description="Cited work-order business ID.")
    work_order_version: int = Field(ge=1, description="Cited work-order version.")
    tail_number: str = Field(description="Tail named by the release.")
    release_status: ReleaseStatus = Field(description="RELEASED or VOID.")
    logbook_entry_number: str = Field(description="Exact logbook entry number from the wire.")
    approved_data_reference: str = Field(description="Exact approved-data reference from the wire.")
    total_labor_hours: float = Field(description="Decimal labor hours retained verbatim.")
    open_discrepancies: int = Field(ge=0, description="Integer open-discrepancy count.")
    certificate_number: str = Field(description="Repair-station certificate number.")
    released_at: str = Field(description="Timezone-aware ISO 8601 release instant.")
    received_at: str = Field(description="Local import instant.")
    acceptance_status: AcceptanceStatus = Field(
        description="ACCEPTED, DISCREPANCY, STALE or VOID."
    )
    discrepancy_id: Optional[str] = Field(
        default=None, description="Discrepancy raised for this version, or null."
    )


class ReleasePosting(BaseModel):
    """Operator local acceptance of a release version against a work-order version."""

    posting_id: str = Field(description="Local posting ID.")
    maintenance_release_id: str = Field(description="Posted release business ID.")
    maintenance_release_version: int = Field(ge=1, description="Posted release version.")
    work_order_id: str = Field(description="Cited work-order ID.")
    work_order_version: int = Field(ge=1, description="Cited work-order version.")
    tail_number: str = Field(description="Tail the posting applies to.")
    status: PostingStatus = Field(description="ACTIVE, SUPERSEDED, WITHDRAWN or VOID.")
    posted_at: str = Field(description="Local posting instant.")
    withdrawn_at: Optional[str] = Field(
        default=None, description="Instant the posting was superseded or withdrawn; null while ACTIVE."
    )


class Discrepancy(BaseModel):
    """Local record of a received release that cannot be tied to current operator records."""

    discrepancy_id: str = Field(description="Local discrepancy ID.")
    code: DiscrepancyCode = Field(description="Machine-readable reason code.")
    message: str = Field(description="Human-readable reason.")
    maintenance_release_id: str = Field(description="Release ID that caused the discrepancy.")
    maintenance_release_version: int = Field(ge=1, description="Release version that caused it.")
    work_order_id: str = Field(description="Cited work-order ID.")
    work_order_version: int = Field(ge=1, description="Cited work-order version.")
    tail_number: str = Field(description="Tail named by the release.")
    recorded_at: str = Field(description="Local instant the discrepancy was recorded.")


class SharedReference(BaseModel):
    """Static shared reference row: ID plus display name only."""

    reference_id: str = Field(description="PCA-01, N742PC or CRS-145-2214.")
    display_name: str = Field(description="Display name of the referenced party or asset.")
    reference_type: Literal["OPERATOR", "AIRCRAFT", "REPAIR_STATION"] = Field(
        description="OPERATOR, AIRCRAFT or REPAIR_STATION."
    )


def _opening_world() -> dict:
    return {
        "current_time": OPENING_TIME,
        "aircraft": {
            OPERATOR_TAIL: Aircraft(
                tail_number=OPERATOR_TAIL,
                aircraft_type="B737-800BCF",
                operator_code="PCA-01",
                maintenance_status="IN_C_CHECK",
            )
        },
        "due_list": {
            "DL-2026-C01": DueListItem(
                due_list_item_id="DL-2026-C01",
                tail_number=OPERATOR_TAIL,
                check_identifier="C-CHECK-2026-09",
                check_type="C_CHECK",
                interval_basis="CALENDAR",
                next_due_date="2026-09-14",
                status="IN_WORK",
                current_work_order_id="WO-2026-0142",
                current_work_order_version=1,
            ),
            "DL-2026-A01": DueListItem(
                due_list_item_id="DL-2026-A01",
                tail_number=OPERATOR_TAIL,
                check_identifier="A-CHECK-2026-10",
                check_type="A_CHECK",
                interval_basis="FLIGHT_HOURS",
                next_due_hours=24500.0,
                status="DUE",
            ),
            "DL-2026-L01": DueListItem(
                due_list_item_id="DL-2026-L01",
                tail_number=OPERATOR_TAIL,
                check_identifier="LINE-CHECK-2026-38",
                check_type="LINE",
                interval_basis="FLIGHT_CYCLES",
                next_due_cycles=18500,
                status="DUE",
            ),
        },
        "drafts": {},
        "work_orders": {
            _work_order_key("WO-2026-0142", 1): MaintenanceWorkOrder(
                work_order_id="WO-2026-0142",
                version=1,
                work_order_status="ISSUED",
                operator_code="PCA-01",
                tail_number=OPERATOR_TAIL,
                aircraft_type="B737-800BCF",
                check_type="C_CHECK",
                induction_date="2026-09-14",
                due_date="2026-09-25",
                scope_codes=["LANDING_GEAR_OVERHAUL", "NDT", "AIRFRAME_STRUCTURE"],
                planned_labor_hours=6400.0,
                currency="USD",
                issued_at="2026-09-14T13:30:00Z",
                exported_at="2026-09-14T13:30:00Z",
                due_list_item_id="DL-2026-C01",
            )
        },
        "maintenance_releases": {},
        "release_postings": {},
        "discrepancies": {},
        "references": {
            "PCA-01": SharedReference(
                reference_id="PCA-01",
                display_name="Prairie Cargo Air",
                reference_type="OPERATOR",
            ),
            OPERATOR_TAIL: SharedReference(
                reference_id=OPERATOR_TAIL,
                display_name=OPERATOR_TAIL,
                reference_type="AIRCRAFT",
            ),
            DEFAULT_REPAIR_STATION_CERT: SharedReference(
                reference_id=DEFAULT_REPAIR_STATION_CERT,
                display_name="Stearman Aero",
                reference_type="REPAIR_STATION",
            ),
        },
        "draft_seq": 0,
        "posting_seq": 0,
        "discrepancy_seq": 0,
        "work_order_seq": 142,
    }


class PrairieCargoAirState(BaseModel):
    """Complete PrairieCargoAir state."""

    current_time: str = Field(default=OPENING_TIME, description="Current instant, owned by the runtime.")
    aircraft: Dict[str, Aircraft] = Field(default_factory=lambda: _opening_world()["aircraft"])
    due_list: Dict[str, DueListItem] = Field(default_factory=lambda: _opening_world()["due_list"])
    drafts: Dict[str, WorkOrderDraft] = Field(default_factory=dict)
    work_orders: Dict[str, MaintenanceWorkOrder] = Field(
        default_factory=lambda: _opening_world()["work_orders"]
    )
    maintenance_releases: Dict[str, MaintenanceRelease] = Field(default_factory=dict)
    release_postings: Dict[str, ReleasePosting] = Field(default_factory=dict)
    discrepancies: Dict[str, Discrepancy] = Field(default_factory=dict)
    references: Dict[str, SharedReference] = Field(
        default_factory=lambda: _opening_world()["references"]
    )
    draft_seq: int = Field(default=0, ge=0, description="Last issued local draft counter.")
    posting_seq: int = Field(default=0, ge=0, description="Last issued release-posting counter.")
    discrepancy_seq: int = Field(default=0, ge=0, description="Last issued discrepancy counter.")
    work_order_seq: int = Field(default=142, ge=0, description="Last issued work-order ID counter.")


# --------------------------------------------------------------------------- #
# authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/aircraft",
        "/due_list",
        "/drafts",
        "/work_orders",
        "/maintenance_releases",
        "/release_postings",
        "/discrepancies",
        "/references",
    ],
    "advance": [
        "/maintenance_releases",
        "/discrepancies",
    ],
    "protected": [
        "/aircraft/*/tail_number",
        "/references/*/reference_id",
        "/work_orders/*/work_order_id",
        "/work_orders/*/version",
        "/work_orders/*/issued_at",
        "/maintenance_releases/*/maintenance_release_id",
        "/maintenance_releases/*/version",
        "/maintenance_releases/*/released_at",
        "/maintenance_releases/*/received_at",
    ],
    "collections": {
        "/due_list": {"key": "due_list_item_id"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": DRAFT_PREFIX},
        "/release_postings": {
            "key": "posting_id",
            "counter": "/posting_seq",
            "counter_prefix": POSTING_PREFIX,
        },
        "/discrepancies": {
            "key": "discrepancy_id",
            "counter": "/discrepancy_seq",
            "counter_prefix": DISCREPANCY_PREFIX,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state; raises ValueError, never mutates inputs."""
    aircraft = after.get("aircraft") or {}
    due_list = after.get("due_list") or {}
    work_orders = after.get("work_orders") or {}
    drafts = after.get("drafts") or {}
    releases = after.get("maintenance_releases") or {}
    postings = after.get("release_postings") or {}
    discrepancies = after.get("discrepancies") or {}

    known_tails = list(aircraft.keys())

    for key, item in due_list.items():
        if item.get("tail_number") not in known_tails:
            raise ValueError(
                f"due_list {key} field tail_number {item.get('tail_number')!r} must name a seeded "
                f"aircraft tail; accepted values: {known_tails}"
            )

    for key, work_order in work_orders.items():
        due_list_item_id = work_order.get("due_list_item_id")
        if due_list_item_id not in due_list:
            raise ValueError(
                f"work_orders {key} field due_list_item_id {due_list_item_id!r} must reference an "
                f"existing due item; accepted values: {sorted(due_list.keys())}"
            )
        expected_tail = due_list[due_list_item_id].get("tail_number")
        if work_order.get("tail_number") != expected_tail:
            raise ValueError(
                f"work_orders {key} field tail_number {work_order.get('tail_number')!r} must equal "
                f"the due item tail {expected_tail!r}"
            )

    for key, draft in drafts.items():
        if draft.get("due_list_item_id") not in due_list:
            raise ValueError(
                f"drafts {key} field due_list_item_id {draft.get('due_list_item_id')!r} must reference "
                f"an existing due item; accepted values: {sorted(due_list.keys())}"
            )

    seen_versions = []
    for key, release in releases.items():
        identity = (release.get("maintenance_release_id"), release.get("version"))
        if identity in seen_versions:
            raise ValueError(
                f"maintenance_releases {key} repeats business ID {identity[0]!r} version {identity[1]!r}; "
                f"each ID plus version may be held once"
            )
        seen_versions.append(identity)
        discrepancy_id = release.get("discrepancy_id")
        if discrepancy_id is not None and discrepancy_id not in discrepancies:
            raise ValueError(
                f"maintenance_releases {key} field discrepancy_id {discrepancy_id!r} must reference an "
                f"existing discrepancy; accepted values: {sorted(discrepancies.keys())} or null"
            )

    active_tails = []
    for key, posting in postings.items():
        release_identity = (
            posting.get("maintenance_release_id"),
            posting.get("maintenance_release_version"),
        )
        if release_identity not in seen_versions:
            raise ValueError(
                f"release_postings {key} cites maintenance release {release_identity[0]!r} "
                f"v{release_identity[1]!r}, which is not held; postings may cite only received versions"
            )
        work_order_identity = (
            posting.get("work_order_id"),
            posting.get("work_order_version"),
        )
        work_order_present = any(
            row.get("work_order_id") == work_order_identity[0]
            and row.get("version") == work_order_identity[1]
            for row in work_orders.values()
        )
        if not work_order_present:
            raise ValueError(
                f"release_postings {key} cites work order {work_order_identity[0]!r} "
                f"v{work_order_identity[1]!r}, which the operator has not issued"
            )
        if posting.get("status") == "ACTIVE":
            if posting.get("tail_number") in active_tails:
                raise ValueError(
                    f"release_postings {key} field status ACTIVE duplicates an existing ACTIVE posting "
                    f"for tail {posting.get('tail_number')!r}; at most one posting may be ACTIVE per tail"
                )
            active_tails.append(posting.get("tail_number"))

    immutable_release_fields = (
        "maintenance_release_id",
        "version",
        "work_order_id",
        "work_order_version",
        "tail_number",
        "release_status",
        "logbook_entry_number",
        "approved_data_reference",
        "total_labor_hours",
        "open_discrepancies",
        "certificate_number",
        "released_at",
        "received_at",
    )
    before_releases = before.get("maintenance_releases") or {}
    for key, previous in before_releases.items():
        if key not in releases:
            raise ValueError(
                f"maintenance_releases {key} must not be removed; received wire versions are retained"
            )
        for field in immutable_release_fields:
            if releases[key].get(field) != previous.get(field):
                raise ValueError(
                    f"maintenance_releases {key} field {field} changed from {previous.get(field)!r} to "
                    f"{releases[key].get(field)!r}; received wire values are immutable"
                )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #


class PrairieCargoAir:
    """Maintenance-control desk of Prairie Cargo Air at Wichita."""

    def __init__(self, config: dict) -> None:
        self.config = PrairieCargoAirState(**config)

    # -- serializers -------------------------------------------------------- #

    @staticmethod
    def _error(exc: ToolError) -> dict:
        payload = {"code": exc.code, "message": exc.message}
        if exc.field:
            payload["field"] = exc.field
        return {"success": False, "error": payload}

    @staticmethod
    def _wire_of(row: MaintenanceWorkOrder) -> dict:
        return {
            "work_order_id": row.work_order_id,
            "version": row.version,
            "work_order_status": row.work_order_status,
            "operator_code": row.operator_code,
            "tail_number": row.tail_number,
            "aircraft_type": row.aircraft_type,
            "check_type": row.check_type,
            "induction_date": row.induction_date,
            "due_date": row.due_date,
            "scope_codes": list(row.scope_codes),
            "planned_labor_hours": row.planned_labor_hours,
            "currency": row.currency,
            "issued_at": row.issued_at,
        }

    @classmethod
    def _work_order_out(cls, row: MaintenanceWorkOrder) -> dict:
        payload = cls._wire_of(row)
        payload["exported_at"] = row.exported_at
        payload["due_list_item_id"] = row.due_list_item_id
        return payload

    @staticmethod
    def _release_out(row: MaintenanceRelease) -> dict:
        return {
            "maintenance_release_id": row.maintenance_release_id,
            "version": row.version,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "tail_number": row.tail_number,
            "release_status": row.release_status,
            "logbook_entry_number": row.logbook_entry_number,
            "approved_data_reference": row.approved_data_reference,
            "total_labor_hours": row.total_labor_hours,
            "open_discrepancies": row.open_discrepancies,
            "certificate_number": row.certificate_number,
            "released_at": row.released_at,
            "received_at": row.received_at,
            "acceptance_status": row.acceptance_status,
            "discrepancy_id": row.discrepancy_id,
        }

    @staticmethod
    def _draft_out(row: WorkOrderDraft) -> dict:
        return {
            "draft_id": row.draft_id,
            "due_list_item_id": row.due_list_item_id,
            "tail_number": row.tail_number,
            "aircraft_type": row.aircraft_type,
            "operator_code": row.operator_code,
            "check_type": row.check_type,
            "induction_date": row.induction_date,
            "due_date": row.due_date,
            "scope_codes": list(row.scope_codes),
            "planned_labor_hours": row.planned_labor_hours,
            "currency": row.currency,
            "target_work_order_id": row.target_work_order_id,
        }

    @staticmethod
    def _posting_out(row: ReleasePosting) -> dict:
        return {
            "posting_id": row.posting_id,
            "maintenance_release_id": row.maintenance_release_id,
            "maintenance_release_version": row.maintenance_release_version,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "tail_number": row.tail_number,
            "status": row.status,
            "posted_at": row.posted_at,
            "withdrawn_at": row.withdrawn_at,
        }

    @staticmethod
    def _discrepancy_out(row: Discrepancy) -> dict:
        return {
            "discrepancy_id": row.discrepancy_id,
            "code": row.code,
            "message": row.message,
            "maintenance_release_id": row.maintenance_release_id,
            "maintenance_release_version": row.maintenance_release_version,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "tail_number": row.tail_number,
            "recorded_at": row.recorded_at,
        }

    # -- lookups ------------------------------------------------------------ #

    @staticmethod
    def _wo_rows(cfg: PrairieCargoAirState, work_order_id: str) -> List[MaintenanceWorkOrder]:
        rows = [row for row in cfg.work_orders.values() if row.work_order_id == work_order_id]
        rows.sort(key=lambda row: row.version)
        return rows

    @staticmethod
    def _wo_current(
        cfg: PrairieCargoAirState, work_order_id: str
    ) -> Optional[MaintenanceWorkOrder]:
        rows = PrairieCargoAir._wo_rows(cfg, work_order_id)
        return rows[-1] if rows else None

    @staticmethod
    def _wo_version(
        cfg: PrairieCargoAirState, work_order_id: str, version: int
    ) -> Optional[MaintenanceWorkOrder]:
        for row in cfg.work_orders.values():
            if row.work_order_id == work_order_id and row.version == version:
                return row
        return None

    @staticmethod
    def _release_rows(
        cfg: PrairieCargoAirState, release_id: str
    ) -> List[MaintenanceRelease]:
        rows = [
            row for row in cfg.maintenance_releases.values()
            if row.maintenance_release_id == release_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    @staticmethod
    def _release_version(
        cfg: PrairieCargoAirState, release_id: str, version: int
    ) -> Optional[MaintenanceRelease]:
        for row in cfg.maintenance_releases.values():
            if row.maintenance_release_id == release_id and row.version == version:
                return row
        return None

    @staticmethod
    def _operator_tail(cfg: PrairieCargoAirState) -> str:
        tails = sorted(cfg.aircraft.keys())
        return tails[0] if tails else OPERATOR_TAIL

    def _repair_station_certificate(self, cfg: PrairieCargoAirState) -> str:
        for reference_id in sorted(cfg.references.keys()):
            reference = cfg.references[reference_id]
            if reference.reference_type == "REPAIR_STATION":
                return reference.reference_id
        return DEFAULT_REPAIR_STATION_CERT

    def _current_issued_work_orders(
        self, cfg: PrairieCargoAirState
    ) -> List[MaintenanceWorkOrder]:
        rows: List[MaintenanceWorkOrder] = []
        for work_order_id in sorted({row.work_order_id for row in cfg.work_orders.values()}):
            current = self._wo_current(cfg, work_order_id)
            if current is not None and current.work_order_status == "ISSUED":
                rows.append(current)
        rows.sort(key=lambda row: (_instant_sort_key(row.exported_at), row.work_order_id))
        return rows

    def _item_current_wo(
        self, cfg: PrairieCargoAirState, due_list_item_id: str
    ) -> Optional[MaintenanceWorkOrder]:
        candidates = [
            row for row in self._current_issued_work_orders(cfg)
            if row.due_list_item_id == due_list_item_id
        ]
        return candidates[-1] if candidates else None

    def _current_c_check_work_order(
        self, cfg: PrairieCargoAirState, tail_number: str
    ) -> Optional[MaintenanceWorkOrder]:
        candidates = [
            row for row in self._current_issued_work_orders(cfg)
            if row.tail_number == tail_number and row.check_type == "C_CHECK"
        ]
        return candidates[-1] if candidates else None

    def _posting_is_effective(self, cfg: PrairieCargoAirState, posting: ReleasePosting) -> bool:
        """Whether an ACTIVE posting currently keeps the tail released.

        A legal correction (same maintenance_release_id, higher version, preserved
        released_at) does not withdraw the return-to-service statement, so a posting
        stays in force until that corrected version is posted (which supersedes it) or a
        VOID version is posted. Only the receipt of a VOID version never retires it here,
        because posting the VOID is the local action that withdraws the release.
        """
        release = self._release_version(
            cfg, posting.maintenance_release_id, posting.maintenance_release_version
        )
        if release is None or release.release_status != "RELEASED":
            return False
        work_order = self._wo_version(
            cfg, posting.work_order_id, posting.work_order_version
        )
        if work_order is None or work_order.work_order_status != "ISSUED":
            return False
        current_work_order = self._wo_current(cfg, posting.work_order_id)
        if current_work_order is None or current_work_order.version != work_order.version:
            return False
        return True

    def _effective_posting(self, cfg: PrairieCargoAirState) -> Optional[ReleasePosting]:
        active = [row for row in cfg.release_postings.values() if row.status == "ACTIVE"]
        active.sort(
            key=lambda row: (_instant_sort_key(row.posted_at), row.posting_id), reverse=True
        )
        for posting in active:
            if self._posting_is_effective(cfg, posting):
                return posting
        return None

    def _aircraft_status(self, cfg: PrairieCargoAirState, tail_number: str) -> str:
        posting = self._effective_posting(cfg)
        if posting is not None and posting.tail_number == tail_number:
            return "RELEASED"
        if self._current_c_check_work_order(cfg, tail_number) is not None:
            return "IN_C_CHECK"
        return "C_CHECK_DUE"

    def _item_status(self, cfg: PrairieCargoAirState, item: DueListItem):
        current_work_order = self._item_current_wo(cfg, item.due_list_item_id)
        posting = self._effective_posting(cfg)
        if posting is not None and current_work_order is not None:
            posted_work_order = self._wo_current(cfg, posting.work_order_id)
            if (
                posted_work_order is not None
                and posted_work_order.due_list_item_id == item.due_list_item_id
            ):
                return (
                    "COMPLIED",
                    current_work_order.work_order_id,
                    current_work_order.version,
                )
        if current_work_order is not None:
            return (
                "IN_WORK",
                current_work_order.work_order_id,
                current_work_order.version,
            )
        return ("DUE", None, None)

    def _refresh(self, cfg: PrairieCargoAirState) -> None:
        for item in cfg.due_list.values():
            status, work_order_id, version = self._item_status(cfg, item)
            item.status = status
            item.current_work_order_id = work_order_id
            item.current_work_order_version = version
        for aircraft in cfg.aircraft.values():
            aircraft.maintenance_status = self._aircraft_status(cfg, aircraft.tail_number)

    def _commit(self, cfg: PrairieCargoAirState) -> None:
        self._refresh(cfg)
        self.config = PrairieCargoAirState.model_validate(cfg.model_dump())

    # -- id allocation ------------------------------------------------------ #

    def _alloc_draft_id(self, cfg: PrairieCargoAirState) -> str:
        new_id = _next_numeric_id(
            [row.draft_id for row in cfg.drafts.values()], DRAFT_PREFIX, 4, cfg.draft_seq
        )
        cfg.draft_seq = int(new_id[len(DRAFT_PREFIX):])
        return new_id

    def _alloc_posting_id(self, cfg: PrairieCargoAirState) -> str:
        new_id = _next_numeric_id(
            [row.posting_id for row in cfg.release_postings.values()],
            POSTING_PREFIX,
            4,
            cfg.posting_seq,
        )
        cfg.posting_seq = int(new_id[len(POSTING_PREFIX):])
        return new_id

    def _alloc_discrepancy_id(self, cfg: PrairieCargoAirState) -> str:
        new_id = _next_numeric_id(
            [row.discrepancy_id for row in cfg.discrepancies.values()],
            DISCREPANCY_PREFIX,
            4,
            cfg.discrepancy_seq,
        )
        cfg.discrepancy_seq = int(new_id[len(DISCREPANCY_PREFIX):])
        return new_id

    def _alloc_work_order_id(self, cfg: PrairieCargoAirState) -> str:
        values = [row.work_order_id for row in cfg.work_orders.values()]
        values.extend(
            row.target_work_order_id
            for row in cfg.drafts.values()
            if row.target_work_order_id is not None
        )
        new_id = _next_numeric_id(values, WORK_ORDER_PREFIX, 4, cfg.work_order_seq)
        cfg.work_order_seq = int(new_id[len(WORK_ORDER_PREFIX):])
        return new_id

    # -- shared rules ------------------------------------------------------- #

    def _retire_work_order_citations(
        self,
        cfg: PrairieCargoAirState,
        work_order_id: str,
        new_version: int,
        posting_status: str,
    ) -> None:
        for release in cfg.maintenance_releases.values():
            if (
                release.work_order_id == work_order_id
                and release.work_order_version < new_version
                and release.acceptance_status == "ACCEPTED"
            ):
                release.acceptance_status = "STALE"
        for posting in cfg.release_postings.values():
            if (
                posting.status == "ACTIVE"
                and posting.work_order_id == work_order_id
                and posting.work_order_version < new_version
            ):
                posting.status = posting_status
                posting.withdrawn_at = cfg.current_time

    def _posting_failure(self, cfg: PrairieCargoAirState, release: MaintenanceRelease):
        certificate = self._repair_station_certificate(cfg)
        work_order = self._wo_version(
            cfg, release.work_order_id, release.work_order_version
        )
        if work_order is None:
            return (
                "WORK_ORDER_VERSION_NOT_FOUND",
                f"release cites work order {release.work_order_id} "
                f"v{release.work_order_version}, which the operator has not issued",
            )
        current = self._wo_current(cfg, release.work_order_id)
        if current is None or current.version != work_order.version:
            current_version = current.version if current is not None else "unknown"
            return (
                "WORK_ORDER_VERSION_SUPERSEDED",
                f"release cites work order {release.work_order_id} "
                f"v{release.work_order_version} but the current version is v{current_version}",
            )
        if work_order.work_order_status != "ISSUED":
            return (
                "WORK_ORDER_WITHDRAWN",
                f"release cites work order {release.work_order_id} "
                f"v{release.work_order_version}, which is WITHDRAWN",
            )
        if release.tail_number not in cfg.aircraft:
            return (
                "TAIL_NOT_FOUND",
                f"release names tail {release.tail_number}, which is not in the operator fleet",
            )
        if release.certificate_number != certificate:
            return (
                "CERTIFICATE_MISMATCH",
                f"release certificate {release.certificate_number} is not the repair-station "
                f"certificate {certificate}",
            )
        return None

    def _evaluate_release(
        self,
        cfg: PrairieCargoAirState,
        tail_number: str,
        certificate_number: str,
        work_order_id: str,
        work_order_version: int,
        released_at: _dt.datetime,
        release_status: str,
    ):
        expected_certificate = self._repair_station_certificate(cfg)
        if release_status == "VOID":
            if tail_number not in cfg.aircraft:
                return (
                    "DISCREPANCY",
                    "TAIL_NOT_FOUND",
                    f"VOID release names tail {tail_number}, which is not in the operator fleet",
                )
            if certificate_number != expected_certificate:
                return (
                    "DISCREPANCY",
                    "CERTIFICATE_MISMATCH",
                    f"VOID release certificate {certificate_number} is not the repair-station "
                    f"certificate {expected_certificate}",
                )
            return ("VOID", None, None)

        work_order = self._wo_version(cfg, work_order_id, work_order_version)
        if work_order is None:
            return (
                "DISCREPANCY",
                "WORK_ORDER_VERSION_NOT_FOUND",
                f"work order {work_order_id} v{work_order_version} is not held by Prairie Cargo Air",
            )
        current = self._wo_current(cfg, work_order_id)
        if current is None or current.version != work_order.version:
            current_version = current.version if current is not None else "unknown"
            return (
                "DISCREPANCY",
                "WORK_ORDER_VERSION_SUPERSEDED",
                f"release cites work order {work_order_id} v{work_order_version} but the current "
                f"version is v{current_version}",
            )
        if work_order.work_order_status != "ISSUED":
            return (
                "DISCREPANCY",
                "WORK_ORDER_WITHDRAWN",
                f"release cites work order {work_order_id} v{work_order_version}, which is WITHDRAWN",
            )
        if released_at < _parse_instant(work_order.exported_at, "exported_at"):
            return (
                "DISCREPANCY",
                "RELEASE_BEFORE_WORK_ORDER",
                f"released_at {released_at.isoformat()} precedes work order {work_order_id} "
                f"v{work_order_version} export at {work_order.exported_at}",
            )
        if tail_number not in cfg.aircraft:
            return (
                "DISCREPANCY",
                "TAIL_NOT_FOUND",
                f"release names tail {tail_number}, which is not in the operator fleet",
            )
        if certificate_number != expected_certificate:
            return (
                "DISCREPANCY",
                "CERTIFICATE_MISMATCH",
                f"release certificate {certificate_number} is not the repair-station certificate "
                f"{expected_certificate}",
            )
        return ("ACCEPTED", None, None)

    def _find_discrepancy(
        self, cfg: PrairieCargoAirState, release_id: str, release_version: int
    ) -> Optional[Discrepancy]:
        rows = [
            row for row in cfg.discrepancies.values()
            if row.maintenance_release_id == release_id
            and row.maintenance_release_version == release_version
        ]
        rows.sort(key=lambda row: (_instant_sort_key(row.recorded_at), row.discrepancy_id))
        return rows[0] if rows else None

    # ------------------------------------------------------------------ #
    # tools
    # ------------------------------------------------------------------ #

    @tool
    def list_due_items(
        self,
        tail_number: Optional[str] = None,
        status: Optional[Literal["DUE", "IN_WORK", "COMPLIED"]] = None,
    ) -> dict:
        """List maintenance due-list entries with their live work-order and compliance status.

        Args:
            tail_number: Optional tail registration filter; N742PC is the only seeded tail. Omit for all tails.
            status: Optional derived-status filter, one of DUE, IN_WORK or COMPLIED. Omit to list all
                statuses; any other value is refused.

        Returns:
            {"due_items": [...]} sorted by due_list_item_id, each with tail, check identifier and type,
            interval basis and due values, derived status, and the current ISSUED work-order ID and version.
        """
        if tail_number is not None:
            try:
                tail_number = _require_text(tail_number, "tail_number")
            except ToolError as exc:
                return self._error(exc)
        if status is not None and status not in ("DUE", "IN_WORK", "COMPLIED"):
            return self._error(
                ToolError(
                    "VALIDATION_ERROR",
                    f"status must be one of DUE, IN_WORK or COMPLIED; got {status!r}",
                    "status",
                )
            )
        rows = []
        for item in self.config.due_list.values():
            if tail_number is not None and item.tail_number != tail_number:
                continue
            derived, work_order_id, version = self._item_status(self.config, item)
            if status is not None and derived != status:
                continue
            rows.append(
                {
                    "due_list_item_id": item.due_list_item_id,
                    "tail_number": item.tail_number,
                    "check_identifier": item.check_identifier,
                    "check_type": item.check_type,
                    "interval_basis": item.interval_basis,
                    "next_due_date": item.next_due_date,
                    "next_due_hours": item.next_due_hours,
                    "next_due_cycles": item.next_due_cycles,
                    "status": derived,
                    "current_work_order_id": work_order_id,
                    "current_work_order_version": version,
                }
            )
        rows.sort(key=lambda row: row["due_list_item_id"])
        return {"due_items": rows}

    @tool
    def get_aircraft_status(self, tail_number: str) -> dict:
        """Read one operator tail's record, derived maintenance status, current check work order and backing release posting.

        Args:
            tail_number: Tail registration held by the operator; N742PC is the seeded tail.

        Returns:
            The aircraft record with maintenance_status (RELEASED, IN_C_CHECK or C_CHECK_DUE), the current
            ISSUED C_CHECK work-order summary or null, and the ACTIVE posting backing a RELEASED status or null.
        """
        try:
            tail = _require_text(tail_number, "tail_number")
        except ToolError as exc:
            return self._error(exc)
        aircraft = self.config.aircraft.get(tail)
        if aircraft is None:
            return self._error(
                ToolError(
                    "TAIL_NOT_FOUND",
                    f"tail {tail} is not in the operator fleet; known tails: {sorted(self.config.aircraft)}",
                    "tail_number",
                )
            )
        work_order = self._current_c_check_work_order(self.config, tail)
        posting = self._effective_posting(self.config)
        posting_payload = None
        if posting is not None and posting.tail_number == tail:
            posting_payload = self._posting_out(posting)
        return {
            "tail_number": aircraft.tail_number,
            "aircraft_type": aircraft.aircraft_type,
            "operator_code": aircraft.operator_code,
            "maintenance_status": self._aircraft_status(self.config, tail),
            "current_work_order": None
            if work_order is None
            else {
                "work_order_id": work_order.work_order_id,
                "version": work_order.version,
                "work_order_status": work_order.work_order_status,
                "check_type": work_order.check_type,
                "induction_date": work_order.induction_date,
                "due_date": work_order.due_date,
            },
            "active_release_posting": posting_payload,
        }

    @tool
    def list_work_order_drafts(self) -> dict:
        """List active unsent work-order drafts that have no wire presence.

        Returns:
            {"drafts": [...]} sorted by draft_id, each with its derived tail, aircraft type, operator code,
            check type and currency plus induction and planned due dates, scope codes, planned hours and the
            work-order ID it corrects or null.
        """
        rows = [self._draft_out(row) for row in self.config.drafts.values()]
        rows.sort(key=lambda row: row["draft_id"])
        return {"drafts": rows}

    @tool
    def save_work_order_draft(
        self,
        due_list_item_id: str,
        induction_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        due_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        scope_codes: List[str],
        planned_labor_hours: float,
        draft_id: Optional[str] = None,
        target_work_order_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent work-order draft for a due-list item; exporting it later consumes it.

        Args:
            due_list_item_id: Source due-list row ID from list_due_items; fixes tail, aircraft type, operator
                and check type, and cannot change on an existing draft.
            induction_date: Check start date YYYY-MM-DD in America/Chicago.
            due_date: Planned completion date YYYY-MM-DD in America/Chicago; must not precede induction_date.
            scope_codes: Non-empty unique array drawn from LANDING_GEAR_OVERHAUL, NDT, AIRFRAME_STRUCTURE or
                COMPONENT_REPLACEMENT.
            planned_labor_hours: Decimal hours, at least 0.
            draft_id: Active draft to update; omit to create a new draft.
            target_work_order_id: Existing work-order ID this draft corrects; omit for a new work order and
                omit when updating an existing draft.

        Returns:
            The stored draft with draft_id, derived tail, aircraft type, operator code, check type and USD
            currency, dates, scope codes, planned hours and target_work_order_id.
        """
        try:
            item_id = _require_text(due_list_item_id, "due_list_item_id")
            induction = _require_date(induction_date, "induction_date")
            due = _require_date(due_date, "due_date")
            if due < induction:
                raise ToolError(
                    "VALIDATION_ERROR",
                    f"due_date {due.isoformat()} must not be before induction_date {induction.isoformat()}",
                    "due_date",
                )
            codes = _require_scope_codes(scope_codes)
            hours = _require_number(planned_labor_hours, "planned_labor_hours", 0.0)

            cfg = self.config.model_copy(deep=True)
            item = cfg.due_list.get(item_id)
            if item is None:
                raise ToolError(
                    "DUE_ITEM_NOT_FOUND",
                    f"due-list item {item_id} does not exist; known items: {sorted(cfg.due_list)}",
                    "due_list_item_id",
                )
            aircraft = cfg.aircraft.get(item.tail_number)
            if aircraft is None:
                raise ToolError(
                    "TAIL_NOT_FOUND",
                    f"due-list item {item_id} names tail {item.tail_number}, which is not in the fleet",
                    "due_list_item_id",
                )

            if draft_id is not None:
                draft_key = _require_text(draft_id, "draft_id")
                if target_work_order_id is not None:
                    raise ToolError(
                        "VALIDATION_ERROR",
                        "target_work_order_id must be omitted when updating an existing draft",
                        "target_work_order_id",
                    )
                draft = cfg.drafts.get(draft_key)
                if draft is None:
                    raise ToolError(
                        "DRAFT_NOT_FOUND",
                        f"no active draft {draft_key}; known drafts: {sorted(cfg.drafts)}",
                        "draft_id",
                    )
                if draft.due_list_item_id != item_id:
                    raise ToolError(
                        "VALIDATION_ERROR",
                        f"draft {draft_key} already covers due-list item {draft.due_list_item_id}; "
                        f"due_list_item_id cannot change, so discard the draft and create a new one",
                        "due_list_item_id",
                    )
                if draft.target_work_order_id is not None:
                    target = self._wo_current(cfg, draft.target_work_order_id)
                    if target is None or target.work_order_status == "WITHDRAWN":
                        raise ToolError(
                            "WORK_ORDER_WITHDRAWN",
                            f"work order {draft.target_work_order_id} is missing or WITHDRAWN; discard "
                            f"draft {draft_key} and create a new work order for the due item",
                            "draft_id",
                        )
                draft.induction_date = induction.isoformat()
                draft.due_date = due.isoformat()
                draft.scope_codes = codes
                draft.planned_labor_hours = hours
            else:
                target_id: Optional[str] = None
                if target_work_order_id is not None:
                    target_key = _require_text(target_work_order_id, "target_work_order_id")
                    target = self._wo_current(cfg, target_key)
                    if target is None:
                        raise ToolError(
                            "WORK_ORDER_NOT_FOUND",
                            f"work order {target_key} does not exist; omit target_work_order_id to issue "
                            f"a new work order",
                            "target_work_order_id",
                        )
                    if target.work_order_status == "WITHDRAWN":
                        raise ToolError(
                            "WORK_ORDER_WITHDRAWN",
                            f"work order {target_key} v{target.version} is WITHDRAWN; WITHDRAWN is "
                            f"terminal for that ID, so a replacement must be a new work order against "
                            f"due-list item {target.due_list_item_id}",
                            "target_work_order_id",
                        )
                    if target.due_list_item_id != item_id:
                        raise ToolError(
                            "SUBJECT_MISMATCH",
                            f"work order {target_key} covers due-list item {target.due_list_item_id}, not "
                            f"{item_id}; a different check event needs a new work-order ID",
                            "due_list_item_id",
                        )
                    target_id = target_key
                else:
                    current = self._item_current_wo(cfg, item_id)
                    if current is not None:
                        raise ToolError(
                            "WORK_ORDER_ALREADY_ISSUED",
                            f"due-list item {item_id} already has current ISSUED work order "
                            f"{current.work_order_id} v{current.version}; save a correction draft with "
                            f"target_work_order_id instead",
                            "due_list_item_id",
                        )
                draft_key = self._alloc_draft_id(cfg)
                draft = WorkOrderDraft(
                    draft_id=draft_key,
                    due_list_item_id=item_id,
                    tail_number=item.tail_number,
                    aircraft_type=aircraft.aircraft_type,
                    operator_code=aircraft.operator_code,
                    check_type=item.check_type,
                    induction_date=induction.isoformat(),
                    due_date=due.isoformat(),
                    scope_codes=codes,
                    planned_labor_hours=hours,
                    currency="USD",
                    target_work_order_id=target_id,
                )
                cfg.drafts[draft_key] = draft
        except ToolError as exc:
            return self._error(exc)
        self._commit(cfg)
        return self._draft_out(self.config.drafts[draft.draft_id])

    @tool
    def discard_work_order_draft(self, draft_id: str) -> dict:
        """Discard an unsent work-order draft with no wire effect and no consumed version.

        Args:
            draft_id: Active draft ID from list_work_order_drafts or save_work_order_draft.

        Returns:
            {"draft_id": ..., "discarded": true}. No work-order version, due-list link or posting changes.
        """
        try:
            draft_key = _require_text(draft_id, "draft_id")
            cfg = self.config.model_copy(deep=True)
            if draft_key not in cfg.drafts:
                raise ToolError(
                    "DRAFT_NOT_FOUND",
                    f"no active draft {draft_key}; known drafts: {sorted(cfg.drafts)}",
                    "draft_id",
                )
            del cfg.drafts[draft_key]
        except ToolError as exc:
            return self._error(exc)
        self._commit(cfg)
        return {"draft_id": draft_key, "discarded": True}

    @tool
    def export_maintenance_work_order(
        self,
        work_order_status: Literal["ISSUED", "WITHDRAWN"],
        draft_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
    ) -> dict:
        """Export an ISSUED or WITHDRAWN work-order version as the flat wire to Stearman Aero.

        Args:
            work_order_status: ISSUED publishes a draft (version 1 for a new ID, next version for a plan
                correction); WITHDRAWN retires an existing ID with its next version and is terminal.
            draft_id: Active draft to publish; required for ISSUED and forbidden for WITHDRAWN.
            work_order_id: Existing work-order ID to withdraw; required for WITHDRAWN and forbidden for ISSUED.

        Returns:
            The 13-key wire object for the exported version: work_order_id, version, work_order_status,
            operator_code, tail_number, aircraft_type, check_type, induction_date, due_date, scope_codes,
            planned_labor_hours, currency and issued_at.
        """
        row: Optional[MaintenanceWorkOrder] = None
        try:
            if work_order_status not in ("ISSUED", "WITHDRAWN"):
                raise ToolError(
                    "VALIDATION_ERROR",
                    "work_order_status must be ISSUED or WITHDRAWN",
                    "work_order_status",
                )
            cfg = self.config.model_copy(deep=True)
            if work_order_status == "ISSUED":
                if draft_id is None:
                    raise ToolError(
                        "VALIDATION_ERROR", "work_order_status ISSUED requires draft_id", "draft_id"
                    )
                if work_order_id is not None:
                    raise ToolError(
                        "VALIDATION_ERROR",
                        "work_order_status ISSUED forbids work_order_id",
                        "work_order_id",
                    )
                draft_key = _require_text(draft_id, "draft_id")
                draft = cfg.drafts.get(draft_key)
                if draft is None:
                    raise ToolError(
                        "DRAFT_NOT_FOUND",
                        f"no active draft {draft_key}; known drafts: {sorted(cfg.drafts)}",
                        "draft_id",
                    )
                induction = _require_date(draft.induction_date, "induction_date")
                due = _require_date(draft.due_date, "due_date")
                if due < induction:
                    raise ToolError(
                        "VALIDATION_ERROR",
                        f"draft {draft_key} has due_date {draft.due_date} before induction_date "
                        f"{draft.induction_date}; correct the draft before exporting",
                        "due_date",
                    )
                if draft.target_work_order_id is None:
                    current = self._item_current_wo(cfg, draft.due_list_item_id)
                    if current is not None:
                        raise ToolError(
                            "WORK_ORDER_ALREADY_ISSUED",
                            f"due-list item {draft.due_list_item_id} already has current ISSUED work order "
                            f"{current.work_order_id} v{current.version}; save a correction draft with "
                            f"target_work_order_id instead",
                            "due_list_item_id",
                        )
                    new_id = self._alloc_work_order_id(cfg)
                    new_version = 1
                    issued_at = cfg.current_time
                else:
                    target = self._wo_current(cfg, draft.target_work_order_id)
                    if target is None:
                        raise ToolError(
                            "WORK_ORDER_NOT_FOUND",
                            f"work order {draft.target_work_order_id} does not exist",
                            "target_work_order_id",
                        )
                    if target.work_order_status == "WITHDRAWN":
                        raise ToolError(
                            "WORK_ORDER_WITHDRAWN",
                            f"work order {target.work_order_id} v{target.version} is WITHDRAWN; WITHDRAWN "
                            f"is terminal for that ID, so the replacement must be a new work order against "
                            f"due-list item {target.due_list_item_id}",
                            "target_work_order_id",
                        )
                    if target.due_list_item_id != draft.due_list_item_id:
                        raise ToolError(
                            "SUBJECT_MISMATCH",
                            f"draft covers due-list item {draft.due_list_item_id} but work order "
                            f"{target.work_order_id} covers {target.due_list_item_id}",
                            "due_list_item_id",
                        )
                    first_version = self._wo_rows(cfg, target.work_order_id)[0]
                    new_id = target.work_order_id
                    new_version = target.version + 1
                    issued_at = first_version.issued_at
                row = MaintenanceWorkOrder(
                    work_order_id=new_id,
                    version=new_version,
                    work_order_status="ISSUED",
                    operator_code=draft.operator_code,
                    tail_number=draft.tail_number,
                    aircraft_type=draft.aircraft_type,
                    check_type=draft.check_type,
                    induction_date=draft.induction_date,
                    due_date=draft.due_date,
                    scope_codes=list(draft.scope_codes),
                    planned_labor_hours=draft.planned_labor_hours,
                    currency=draft.currency,
                    issued_at=issued_at,
                    exported_at=cfg.current_time,
                    due_list_item_id=draft.due_list_item_id,
                )
                cfg.work_orders[_work_order_key(new_id, new_version)] = row
                del cfg.drafts[draft_key]
                self._retire_work_order_citations(cfg, new_id, new_version, "SUPERSEDED")
            else:
                if work_order_id is None:
                    raise ToolError(
                        "VALIDATION_ERROR",
                        "work_order_status WITHDRAWN requires work_order_id and forbids draft_id",
                        "work_order_id",
                    )
                if draft_id is not None:
                    raise ToolError(
                        "VALIDATION_ERROR",
                        "work_order_status WITHDRAWN requires work_order_id and forbids draft_id",
                        "draft_id",
                    )
                target_key = _require_text(work_order_id, "work_order_id")
                rows = self._wo_rows(cfg, target_key)
                if not rows:
                    raise ToolError(
                        "WORK_ORDER_NOT_FOUND",
                        f"work order {target_key} does not exist; known IDs: "
                        f"{sorted({item.work_order_id for item in cfg.work_orders.values()})}",
                        "work_order_id",
                    )
                current = rows[-1]
                if current.work_order_status == "WITHDRAWN":
                    raise ToolError(
                        "WORK_ORDER_WITHDRAWN",
                        f"work order {target_key} v{current.version} is already WITHDRAWN; WITHDRAWN is "
                        f"terminal for that ID, so a replacement needs a new work-order ID",
                        "work_order_id",
                    )
                new_version = current.version + 1
                row = MaintenanceWorkOrder(
                    work_order_id=target_key,
                    version=new_version,
                    work_order_status="WITHDRAWN",
                    operator_code=current.operator_code,
                    tail_number=current.tail_number,
                    aircraft_type=current.aircraft_type,
                    check_type=current.check_type,
                    induction_date=current.induction_date,
                    due_date=current.due_date,
                    scope_codes=list(current.scope_codes),
                    planned_labor_hours=current.planned_labor_hours,
                    currency=current.currency,
                    issued_at=rows[0].issued_at,
                    exported_at=cfg.current_time,
                    due_list_item_id=current.due_list_item_id,
                )
                cfg.work_orders[_work_order_key(target_key, new_version)] = row
                self._retire_work_order_citations(cfg, target_key, new_version, "WITHDRAWN")
        except ToolError as exc:
            return self._error(exc)
        self._commit(cfg)
        return self._wire_of(row)

    @tool
    def list_work_orders(self, work_order_id: Optional[str] = None) -> dict:
        """Read stored work-order versions with their exact wire values and local export metadata.

        Args:
            work_order_id: Optional work-order business ID; omit to list only the current (highest) version of
                each work-order ID.

        Returns:
            {"work_orders": [...]} sorted by ID and version, each carrying the 13 wire fields plus exported_at
            and due_list_item_id; superseded and WITHDRAWN versions are included when an ID is requested.
        """
        if work_order_id is not None:
            try:
                target = _require_text(work_order_id, "work_order_id")
            except ToolError as exc:
                return self._error(exc)
            rows = self._wo_rows(self.config, target)
            return {"work_orders": [self._work_order_out(row) for row in rows]}

        rows = []
        for current_id in sorted({row.work_order_id for row in self.config.work_orders.values()}):
            current = self._wo_current(self.config, current_id)
            if current is not None:
                rows.append(self._work_order_out(current))
        rows.sort(key=lambda row: (row["work_order_id"], row["version"]))
        return {"work_orders": rows}

    @tool
    def import_maintenance_release(
        self,
        maintenance_release_id: str,
        version: int,
        work_order_id: str,
        work_order_version: int,
        tail_number: str,
        release_status: Literal["RELEASED", "VOID"],
        logbook_entry_number: str,
        approved_data_reference: str,
        total_labor_hours: float,
        open_discrepancies: int,
        certificate_number: str,
        released_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive and store one Stearman Aero maintenance-release version exactly as wired, flagging any mismatch.

        Args:
            maintenance_release_id: Release business ID from Stearman Aero.
            version: Release version, integer at least 1; highest version held is current.
            work_order_id: Cited Prairie Cargo Air work-order business ID.
            work_order_version: Cited work-order version, integer at least 1.
            tail_number: Tail named by the release; N742PC for this operator.
            release_status: RELEASED for a return-to-service statement or VOID to withdraw it.
            logbook_entry_number: Exact logbook entry number.
            approved_data_reference: Exact approved-data reference string.
            total_labor_hours: Decimal labor hours, at least 0, retained verbatim.
            open_discrepancies: Integer open-discrepancy count, at least 0.
            certificate_number: Repair-station certificate number, CRS-145-2214.
            released_at: Timezone-aware ISO 8601 release instant, not after current_time and equal to the first
                version's released_at for later versions of the same ID.

        Returns:
            The stored release with its 12 wire fields plus received_at, acceptance_status (ACCEPTED, DISCREPANCY,
            STALE or VOID) and discrepancy_id; a mismatch is stored, not refused. A legal later version of an
            already-posted release ID leaves the existing local posting ACTIVE with withdrawn_at null until that
            version is posted, which supersedes it, or a VOID version is posted, which withdraws it.
        """
        row: Optional[MaintenanceRelease] = None
        try:
            release_key = _require_text(maintenance_release_id, "maintenance_release_id")
            release_version = _require_int(version, "version", 1)
            work_order_key = _require_text(work_order_id, "work_order_id")
            cited_version = _require_int(work_order_version, "work_order_version", 1)
            tail = _require_text(tail_number, "tail_number")
            if release_status not in ("RELEASED", "VOID"):
                raise ToolError(
                    "VALIDATION_ERROR", "release_status must be RELEASED or VOID", "release_status"
                )
            logbook = _require_text(logbook_entry_number, "logbook_entry_number")
            approved = _require_text(approved_data_reference, "approved_data_reference")
            hours = _require_number(total_labor_hours, "total_labor_hours", 0.0)
            open_count = _require_int(open_discrepancies, "open_discrepancies", 0)
            certificate = _require_text(certificate_number, "certificate_number")
            released_instant = _parse_instant(released_at, "released_at")

            cfg = self.config.model_copy(deep=True)
            now = _parse_instant(cfg.current_time, "current_time")
            if released_instant > now:
                raise ToolError(
                    "RELEASE_IN_FUTURE",
                    f"released_at {released_at} is after the current time {cfg.current_time}; a release "
                    f"cannot be received before it was issued",
                    "released_at",
                )
            existing = self._release_rows(cfg, release_key)
            if any(item.version == release_version for item in existing):
                raise ToolError(
                    "DUPLICATE_RELEASE_VERSION",
                    f"maintenance release {release_key} v{release_version} is already held; a received "
                    f"version is never imported twice",
                    "version",
                )
            if existing:
                top = existing[-1]
                if top.release_status == "VOID" and release_version > top.version:
                    raise ToolError(
                        "RELEASE_VOID_TERMINAL",
                        f"maintenance release {release_key} v{top.version} is VOID; VOID is terminal for "
                        f"that ID, so a later statement needs a new maintenance_release_id",
                        "version",
                    )
                first = existing[0]
                if _parse_instant(first.released_at, "released_at") != released_instant:
                    raise ToolError(
                        "RELEASE_EVENT_TIME_MISMATCH",
                        f"v{release_version} released_at must equal {first.released_at} from v{first.version}; "
                        f"a corrected release event time requires a new maintenance_release_id",
                        "released_at",
                    )

            acceptance, discrepancy_code, discrepancy_message = self._evaluate_release(
                cfg,
                tail,
                certificate,
                work_order_key,
                cited_version,
                released_instant,
                release_status,
            )
            discrepancy_id = None
            if discrepancy_code is not None:
                discrepancy_id = self._alloc_discrepancy_id(cfg)
                cfg.discrepancies[discrepancy_id] = Discrepancy(
                    discrepancy_id=discrepancy_id,
                    code=discrepancy_code,
                    message=discrepancy_message,
                    maintenance_release_id=release_key,
                    maintenance_release_version=release_version,
                    work_order_id=work_order_key,
                    work_order_version=cited_version,
                    tail_number=tail,
                    recorded_at=cfg.current_time,
                )
            row = MaintenanceRelease(
                maintenance_release_id=release_key,
                version=release_version,
                work_order_id=work_order_key,
                work_order_version=cited_version,
                tail_number=tail,
                release_status=release_status,
                logbook_entry_number=logbook,
                approved_data_reference=approved,
                total_labor_hours=hours,
                open_discrepancies=open_count,
                certificate_number=certificate,
                released_at=released_at,
                received_at=cfg.current_time,
                acceptance_status=acceptance,
                discrepancy_id=discrepancy_id,
            )
            cfg.maintenance_releases[_release_key(release_key, release_version)] = row
        except ToolError as exc:
            return self._error(exc)
        self._commit(cfg)
        return self._release_out(row)

    @tool
    def list_maintenance_releases(self, maintenance_release_id: Optional[str] = None) -> dict:
        """Read received maintenance-release versions with their local acceptance status and discrepancy link.

        Args:
            maintenance_release_id: Optional release business ID; omit to list only the current (highest)
                version of each release ID.

        Returns:
            {"maintenance_releases": [...]} sorted by ID and version, each carrying the 12 wire fields plus
            received_at, acceptance_status and discrepancy_id; VOID and superseded versions appear when an
            ID is requested.
        """
        if maintenance_release_id is not None:
            try:
                target = _require_text(maintenance_release_id, "maintenance_release_id")
            except ToolError as exc:
                return self._error(exc)
            rows = self._release_rows(self.config, target)
            return {"maintenance_releases": [self._release_out(row) for row in rows]}

        rows = []
        for release_id in sorted(
            {row.maintenance_release_id for row in self.config.maintenance_releases.values()}
        ):
            held = self._release_rows(self.config, release_id)
            if held:
                rows.append(self._release_out(held[-1]))
        rows.sort(key=lambda row: (row["maintenance_release_id"], row["version"]))
        return {"maintenance_releases": rows}

    @tool
    def post_maintenance_release(self, maintenance_release_id: str, version: int) -> dict:
        """Post a current received release version to the operator record, or post a current VOID to withdraw it.

        Args:
            maintenance_release_id: Release business ID from list_maintenance_releases.
            version: Release version to post; it must be the highest version held for that ID.

        Returns:
            The posting with posting_id, cited release and work-order versions, status, posted_at, withdrawn_at
            and aircraft_maintenance_status; a non-postable release returns status DISCREPANCY with the
            posting null and the discrepancy row.
        """
        posting: Optional[ReleasePosting] = None
        try:
            release_key = _require_text(maintenance_release_id, "maintenance_release_id")
            release_version = _require_int(version, "version", 1)
            cfg = self.config.model_copy(deep=True)
            held = self._release_rows(cfg, release_key)
            if not held:
                raise ToolError(
                    "RELEASE_NOT_FOUND",
                    f"no maintenance release {release_key} has been received",
                    "maintenance_release_id",
                )
            release = next(
                (item for item in held if item.version == release_version), None
            )
            if release is None:
                raise ToolError(
                    "RELEASE_NOT_FOUND",
                    f"maintenance release {release_key} v{release_version} has not been received; held "
                    f"versions: {[item.version for item in held]}",
                    "version",
                )
            if release.version != held[-1].version:
                raise ToolError(
                    "RELEASE_NOT_CURRENT",
                    f"maintenance release {release_key} v{release_version} is not current; the highest "
                    f"held version is v{held[-1].version}",
                    "version",
                )
            tail = self._operator_tail(cfg)
            if release.release_status == "RELEASED":
                if release.acceptance_status in ("DISCREPANCY", "VOID"):
                    discrepancy = self._find_discrepancy(
                        cfg, release_key, release_version
                    )
                    return {
                        "status": "DISCREPANCY",
                        "posting": None,
                        "discrepancy": None
                        if discrepancy is None
                        else self._discrepancy_out(discrepancy),
                        "aircraft_maintenance_status": self._aircraft_status(cfg, tail),
                    }
                failure = self._posting_failure(cfg, release)
                if failure is not None or release.acceptance_status == "STALE":
                    if failure is not None:
                        code, message = failure
                    else:
                        code = "WORK_ORDER_VERSION_SUPERSEDED"
                        message = (
                            f"maintenance release {release_key} v{release_version} is stale against the "
                            f"current work-order authorization"
                        )
                    if release.acceptance_status != "STALE":
                        release.acceptance_status = "STALE"
                    discrepancy = self._find_discrepancy(
                        cfg, release_key, release_version
                    )
                    if discrepancy is None:
                        discrepancy_id = self._alloc_discrepancy_id(cfg)
                        discrepancy = Discrepancy(
                            discrepancy_id=discrepancy_id,
                            code=code,
                            message=message,
                            maintenance_release_id=release_key,
                            maintenance_release_version=release_version,
                            work_order_id=release.work_order_id,
                            work_order_version=release.work_order_version,
                            tail_number=release.tail_number,
                            recorded_at=cfg.current_time,
                        )
                        cfg.discrepancies[discrepancy_id] = discrepancy
                        release.discrepancy_id = discrepancy_id
                    self._commit(cfg)
                    return {
                        "status": "DISCREPANCY",
                        "posting": None,
                        "discrepancy": self._discrepancy_out(discrepancy),
                        "aircraft_maintenance_status": self._aircraft_status(
                            self.config, self._operator_tail(self.config)
                        ),
                    }
                for existing in cfg.release_postings.values():
                    if existing.status == "ACTIVE":
                        existing.status = "SUPERSEDED"
                        existing.withdrawn_at = cfg.current_time
                posting_id = self._alloc_posting_id(cfg)
                posting = ReleasePosting(
                    posting_id=posting_id,
                    maintenance_release_id=release_key,
                    maintenance_release_version=release_version,
                    work_order_id=release.work_order_id,
                    work_order_version=release.work_order_version,
                    tail_number=release.tail_number,
                    status="ACTIVE",
                    posted_at=cfg.current_time,
                    withdrawn_at=None,
                )
                cfg.release_postings[posting_id] = posting
            else:
                if release.acceptance_status != "VOID":
                    raise ToolError(
                        "VOID_NOT_ACCEPTED",
                        f"maintenance release {release_key} v{release_version} is a VOID stored with "
                        f"acceptance {release.acceptance_status}; it cannot withdraw a posting",
                        "version",
                    )
                active = [
                    item for item in cfg.release_postings.values()
                    if item.status == "ACTIVE"
                    and item.maintenance_release_id == release_key
                ]
                if not active:
                    raise ToolError(
                        "NO_ACTIVE_POSTING",
                        f"no ACTIVE posting of maintenance release {release_key} exists to withdraw",
                        "maintenance_release_id",
                    )
                active.sort(
                    key=lambda item: (_instant_sort_key(item.posted_at), item.posting_id)
                )
                for existing in active:
                    existing.status = "WITHDRAWN"
                    existing.withdrawn_at = cfg.current_time
                posting_id = self._alloc_posting_id(cfg)
                posting = ReleasePosting(
                    posting_id=posting_id,
                    maintenance_release_id=release_key,
                    maintenance_release_version=release_version,
                    work_order_id=release.work_order_id,
                    work_order_version=release.work_order_version,
                    tail_number=release.tail_number,
                    status="VOID",
                    posted_at=cfg.current_time,
                    withdrawn_at=None,
                )
                cfg.release_postings[posting_id] = posting
        except ToolError as exc:
            return self._error(exc)
        self._commit(cfg)
        payload = self._posting_out(posting)
        payload["aircraft_maintenance_status"] = self._aircraft_status(
            self.config, self._operator_tail(self.config)
        )
        return payload

    @tool
    def list_release_postings(self, maintenance_release_id: Optional[str] = None) -> dict:
        """Read the operator's local release-posting history for tail N742PC.

        Args:
            maintenance_release_id: Optional release business ID filter; omit to list every posting.

        Returns:
            {"release_postings": [...]} sorted by posted_at, each with posting_id, cited release ID and version,
            cited work-order ID and version, tail, status (ACTIVE, SUPERSEDED, WITHDRAWN or VOID), posted_at and
            withdrawn_at.
        """
        if maintenance_release_id is not None:
            try:
                target = _require_text(maintenance_release_id, "maintenance_release_id")
            except ToolError as exc:
                return self._error(exc)
        else:
            target = None
        rows = [
            self._posting_out(row)
            for row in self.config.release_postings.values()
            if target is None or row.maintenance_release_id == target
        ]
        rows.sort(key=lambda row: (_instant_sort_key(row["posted_at"]), row["posting_id"]))
        return {"release_postings": rows}

    @tool
    def list_discrepancies(self, maintenance_release_id: Optional[str] = None) -> dict:
        """Read discrepancies raised when a received release cannot be tied to current operator records.

        Args:
            maintenance_release_id: Optional release business ID filter; omit to list every discrepancy.

        Returns:
            {"discrepancies": [...]} sorted by recorded_at, each with discrepancy_id, code, message, release ID
            and version, cited work-order ID and version, tail and recorded_at.
        """
        if maintenance_release_id is not None:
            try:
                target = _require_text(maintenance_release_id, "maintenance_release_id")
            except ToolError as exc:
                return self._error(exc)
        else:
            target = None
        rows = [
            self._discrepancy_out(row)
            for row in self.config.discrepancies.values()
            if target is None or row.maintenance_release_id == target
        ]
        rows.sort(
            key=lambda row: (_instant_sort_key(row["recorded_at"]), row["discrepancy_id"])
        )
        return {"discrepancies": rows}


DATABASE_SCHEMA = [
    Aircraft,
    DueListItem,
    WorkOrderDraft,
    MaintenanceWorkOrder,
    MaintenanceRelease,
    ReleasePosting,
    Discrepancy,
    SharedReference,
    PrairieCargoAirState,
]

TOOL_CLASS = PrairieCargoAir
