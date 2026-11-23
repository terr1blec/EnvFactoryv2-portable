"""DeliveryDesk: the carrier's recipient-services delivery-change desk.

Mirrors a carrier tracking number's scans, checks whether a delivery reschedule or
same-area address change is still eligible, and records a confirmed local delivery
window or a reasoned refusal.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = timezone(timedelta(hours=-4))
TIME_ZONE = "America/New_York"

STATUS_VALUES = ("collected", "in_transit", "out_for_delivery", "delivered", "exception")
STATUS_RANK = {
    "collected": 1,
    "in_transit": 2,
    "out_for_delivery": 3,
    "delivered": 4,
}
SERVICE_CODES = ("GROUND", "PRIORITY", "EXPRESS")
CHANGE_TYPES = ("reschedule_delivery", "address_change")
REQUEST_STATUSES = ("pending", "confirmed", "refused", "cancelled", "withdrawn", "superseded")
RELATIONSHIPS = ("recipient", "household_member", "authorised_representative")

REFUSAL_CODES = {
    "recipient_verification_failed": "The stated recipient name and postal code do not match the label.",
    "shipment_terminal_delivered": "The parcel has already been delivered; no change can be accepted.",
    "shipment_terminal_returned": "The shipment is terminal (returned); no change can be accepted.",
    "out_for_delivery_address_change": "The parcel is already out for delivery; an address change is closed.",
    "first_attempt_recorded": "A delivery attempt has already been recorded.",
    "outside_delivery_area": "The new postal code is not in the same delivery area as the current destination.",
    "service_not_eligible": "This service does not allow address changes.",
    "expected_date_not_available": "The carrier has not published an expected local delivery date yet.",
    "requested_date_before_expected": "The requested date is earlier than the earliest offerable date.",
    "beyond_reschedule_horizon": "The requested date is beyond this service's reschedule horizon.",
    "requested_date_not_service_day": "The requested date is not a service day for this service.",
    "window_not_offered": "The requested delivery window is not offered for this service.",
}

CORRECTION_CODES = {
    "mis_keyed_date": "The requested or confirmed date was keyed incorrectly.",
    "mis_keyed_window": "The requested or confirmed window was keyed incorrectly.",
    "mis_keyed_address": "The requested new address was keyed incorrectly.",
    "mis_keyed_reason_code": "The refusal reason code was keyed incorrectly.",
    "requester_details_wrong": "The requester's details were recorded incorrectly.",
}

PENDING_CORRECTION_CODES = ("mis_keyed_date", "mis_keyed_window", "mis_keyed_address", "requester_details_wrong")
DECIDED_CORRECTION_CODES = ("mis_keyed_date", "mis_keyed_window", "mis_keyed_reason_code", "requester_details_wrong")

WINDOW_CATALOG = [
    ("W0800_1200", "08:00-12:00", "08:00", "12:00", ["GROUND", "PRIORITY", "EXPRESS"]),
    ("W1000_1400", "10:00-14:00", "10:00", "14:00", ["GROUND", "PRIORITY", "EXPRESS"]),
    ("W1200_1700", "12:00-17:00", "12:00", "17:00", ["GROUND", "PRIORITY", "EXPRESS"]),
    ("W1600_2000", "16:00-20:00", "16:00", "20:00", ["GROUND", "PRIORITY", "EXPRESS"]),
    ("ALL_DAY", "08:00-20:00", "08:00", "20:00", ["GROUND", "PRIORITY"]),
]

AREA_TABLE = [
    ("43201", "COL-CENTRAL", "Columbus", "OH"),
    ("43202", "COL-CENTRAL", "Columbus", "OH"),
    ("43205", "COL-CENTRAL", "Columbus", "OH"),
    ("43206", "COL-CENTRAL", "Columbus", "OH"),
    ("43219", "COL-CENTRAL", "Columbus", "OH"),
    ("43004", "COL-EAST", "Columbus", "OH"),
]

SERVICE_POLICY = [
    ("GROUND", "Ground", False, True, True, 5),
    ("PRIORITY", "Priority", False, True, True, 5),
    ("EXPRESS", "Express", False, True, True, 3),
]

SERVICE_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]
CLOSED_DATES = ["2026-07-03", "2026-09-07"]
WEEKDAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"error": True, "code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return payload


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class Destination(BaseModel):
    street: str = Field(description="Street line of the label destination.")
    city: str = Field(description="Destination city.")
    state: str = Field(description="Two-letter state code.")
    postal_code: str = Field(description="Five-digit destination postal code.")
    delivery_area_code: Optional[str] = Field(
        default=None, description="Resolved delivery area code, null when the postal code is unlisted."
    )


class TrackedShipment(BaseModel):
    tracking_number: str = Field(description="Carrier identifier printed on the shop label.")
    service_code: Literal["GROUND", "PRIORITY", "EXPRESS"] = Field(
        description="Service from the printed label; selects the ServiceChangePolicy."
    )
    recipient_name: str = Field(description="Name printed on the label; used for verification.")
    destination: Destination = Field(description="Label destination with the resolved delivery area.")
    current_status: Literal[
        "collected", "in_transit", "out_for_delivery", "delivered", "exception"
    ] = Field(description="Latest mirrored scan status.")
    current_status_local_at: str = Field(description="Local timestamp of the latest mirrored scan.")
    highest_status: Literal["collected", "in_transit", "out_for_delivery", "delivered"] = Field(
        description="Highest non-exception status mirrored so far; reads may not go behind it."
    )
    expected_local_delivery_date: Optional[str] = Field(
        default=None, description="Carrier's current expected local delivery date, or null."
    )
    out_for_delivery_local_at: Optional[str] = Field(
        default=None, description="Local timestamp of the out-for-delivery scan, or null."
    )
    first_delivery_attempt_local_at: Optional[str] = Field(
        default=None, description="Local timestamp of the first delivery attempt, or null."
    )
    delivered_local_date: Optional[str] = Field(default=None, description="Local date of the delivered scan.")
    delivered_local_time: Optional[str] = Field(default=None, description="Local clock time HH:MM of delivery.")
    delivered_recipient_name: Optional[str] = Field(
        default=None, description="Name the carrier recorded as receiving the parcel."
    )
    last_read_at_local: str = Field(description="Local instant of the most recent record_tracking_read.")
    read_count: int = Field(default=0, description="Number of TrackingRead snapshots appended.")


class TrackingRead(BaseModel):
    read_id: str = Field(description="DeliveryDesk identifier of the snapshot, e.g. TR-00001.")
    tracking_number: str = Field(description="Shipment the snapshot belongs to.")
    read_at_local: str = Field(description="Local instant the read was recorded.")
    read_at_utc: str = Field(description="Same instant in UTC.")
    status: Literal["collected", "in_transit", "out_for_delivery", "delivered", "exception"] = Field(
        description="Status as reported in this read."
    )
    status_local_at: str = Field(description="Local scan timestamp reported with the status.")
    expected_local_delivery_date: Optional[str] = Field(default=None, description="Expected date as reported.")
    out_for_delivery_local_at: Optional[str] = Field(default=None, description="Out-for-delivery timestamp.")
    first_delivery_attempt_local_at: Optional[str] = Field(default=None, description="First attempt timestamp.")
    delivered_local_date: Optional[str] = Field(default=None, description="Delivered date as reported.")
    delivered_local_time: Optional[str] = Field(default=None, description="Delivered clock time as reported.")
    delivered_recipient_name: Optional[str] = Field(default=None, description="Delivered recipient name.")
    source_note: Optional[str] = Field(default=None, description="Free-text note about the carrier console read.")


class AreaCheck(BaseModel):
    current_postal_code: str = Field(description="Shipment's current destination postal code.")
    current_delivery_area_code: Optional[str] = Field(default=None, description="Current delivery area code.")
    candidate_postal_code: str = Field(description="Candidate new postal code.")
    candidate_delivery_area_code: Optional[str] = Field(default=None, description="Candidate area code.")
    same_delivery_area: bool = Field(description="Whether the candidate resolves to the same area.")


class Decision(BaseModel):
    outcome: Literal["confirmed", "refused"] = Field(description="Decision outcome; immutable.")
    status_at_decision: str = Field(description="Mirrored status when the decision was taken.")
    expected_date_at_decision: Optional[str] = Field(default=None, description="Expected date at decision.")
    first_attempt_at_decision: Optional[str] = Field(default=None, description="First attempt at decision.")
    out_for_delivery_at_decision: Optional[str] = Field(default=None, description="Out for delivery at decision.")
    delivery_area_check: Optional[AreaCheck] = Field(default=None, description="Same-area evidence, if checked.")
    confirmed_local_date: Optional[str] = Field(default=None, description="Frozen promised local date.")
    confirmed_window_code: Optional[str] = Field(default=None, description="Frozen promised window code.")
    confirmed_window_start_local: Optional[str] = Field(default=None, description="Frozen window start HH:MM.")
    confirmed_window_end_local: Optional[str] = Field(default=None, description="Frozen window end HH:MM.")
    confirmed_address: Optional[Destination] = Field(default=None, description="Frozen new address.")
    refusal_reason_code: Optional[str] = Field(default=None, description="Frozen closed refusal code.")
    decision_note: Optional[str] = Field(default=None, description="Note recorded with the decision.")
    decided_at_local: str = Field(description="Local instant of the decision.")


class Revision(BaseModel):
    revision: int = Field(description="Revision number created by this correction.")
    correction_reason_code: str = Field(description="Closed correction reason code.")
    changed_fields: List[str] = Field(default_factory=list, description="Field names changed.")
    previous_values: Dict[str, Union[str, None, Dict[str, str]]] = Field(
        default_factory=dict, description="Previous wire values of the changed fields."
    )
    changed_at_local: str = Field(description="Local instant of the correction.")


class DeliveryChangeRequest(BaseModel):
    request_reference: str = Field(description="DeliveryDesk-issued case identifier, DCR-00001 upward.")
    tracking_number: str = Field(description="Carrier tracking number the case was opened against.")
    change_type: Literal["reschedule_delivery", "address_change"] = Field(description="Requested change type.")
    requester_name: str = Field(description="Person who called.")
    requester_phone: str = Field(description="Callback number the recipient quoted.")
    requester_relationship: Literal[
        "recipient", "household_member", "authorised_representative"
    ] = Field(description="Caller's relationship to the recipient.")
    stated_recipient_name: str = Field(description="Recipient name the caller stated.")
    stated_postal_code: str = Field(description="Destination postal code the caller stated.")
    verification_result: Literal["passed", "failed"] = Field(description="Verification against the latest mirror.")
    requested_local_date: str = Field(description="Local date the recipient asked for.")
    requested_window_code: str = Field(description="Requested DeliveryWindow code.")
    requested_address: Optional[Destination] = Field(default=None, description="New address for an address change.")
    status: Literal[
        "pending", "confirmed", "refused", "cancelled", "withdrawn", "superseded"
    ] = Field(description="Case status.")
    decision: Optional[Decision] = Field(default=None, description="Frozen decision, null while pending.")
    supersedes_request_reference: Optional[str] = Field(default=None, description="Earlier live promise replaced.")
    superseded_by_request_reference: Optional[str] = Field(default=None, description="Later promise replacing this.")
    revision: int = Field(default=1, description="Revision counter, starts at 1.")
    revisions: List[Revision] = Field(default_factory=list, description="Correction history, oldest first.")
    created_at_local: str = Field(description="Local instant the case was opened.")
    updated_at_local: str = Field(description="Local instant of the latest change.")
    cancellation_note: Optional[str] = Field(default=None, description="Why a pending request was cancelled.")
    withdrawn_at_local: Optional[str] = Field(default=None, description="Local instant a promise was withdrawn.")
    withdrawal_note: Optional[str] = Field(default=None, description="Why the promise was released.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current UTC instant.")
    shipments: Dict[str, TrackedShipment] = Field(default_factory=dict, description="Mirrored shipments by tracking number.")
    tracking_reads: Dict[str, TrackingRead] = Field(default_factory=dict, description="Immutable read snapshots by read id.")
    change_requests: Dict[str, DeliveryChangeRequest] = Field(
        default_factory=dict, description="Delivery change cases by request reference."
    )
    read_seq: int = Field(default=0, description="Tracking read id counter.")
    request_seq: int = Field(default=0, description="Change request reference counter.")


DATABASE_SCHEMA = [Destination, TrackedShipment, TrackingRead, AreaCheck, Decision, Revision, DeliveryChangeRequest, MainModel]

AUTHORING_POLICY = {
    "seed": ["/shipments", "/tracking_reads", "/change_requests"],
    "advance": [],
    "protected": [
        "/read_seq",
        "/request_seq",
        "/shipments/*/tracking_number",
        "/tracking_reads/*/read_id",
        "/change_requests/*/request_reference",
    ],
    "collections": {
        "/shipments": {"key": "tracking_number"},
        "/tracking_reads": {"key": "read_id", "counter": "/read_seq", "counter_prefix": "TR-", "counter_offset": 0},
        "/change_requests": {"key": "request_reference", "counter": "/request_seq", "counter_prefix": "DCR-", "counter_offset": 0},
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_date(value: str, field: str):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD form")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD form")
    return parsed


def _parse_local(value: str, field: str):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 local timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be an ISO-8601 local timestamp")
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must include a UTC offset")
    return parsed


def _now_utc(state: MainModel) -> datetime:
    return datetime.fromisoformat(state.current_time).astimezone(timezone.utc)


def _now_local(state: MainModel) -> datetime:
    return _now_utc(state).astimezone(LOCAL_TZ)


def _local_str(dt: datetime) -> str:
    return dt.astimezone(LOCAL_TZ).isoformat()


def _utc_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _window_map():
    return {
        code: {
            "code": code,
            "label": label,
            "start_local_time": start,
            "end_local_time": end,
            "applies_to_services": list(services),
        }
        for code, label, start, end, services in WINDOW_CATALOG
    }


def _policy_map():
    return {
        code: {
            "service_code": code,
            "service_name": name,
            "delivers_sunday": sunday,
            "address_change_eligible": eligible,
            "address_change_requires_same_area": same_area,
            "reschedule_horizon_days": horizon,
        }
        for code, name, sunday, eligible, same_area, horizon in SERVICE_POLICY
    }


def _area_map():
    return {pc: {"postal_code": pc, "delivery_area_code": area, "city": city, "state": st} for pc, area, city, st in AREA_TABLE}


def _resolve_area(postal_code: str):
    for pc, area, _city, _st in AREA_TABLE:
        if pc == postal_code:
            return area
    return None


def _is_service_day(d: date, service_code: str) -> bool:
    if d.isoformat() in CLOSED_DATES:
        return False
    policy = _policy_map()[service_code]
    if d.weekday() == 6:
        return bool(policy["delivers_sunday"])
    return WEEKDAY_NAMES[d.weekday()] in SERVICE_WEEKDAYS


def _shipment_public(ship: TrackedShipment) -> dict:
    return {
        "tracking_number": ship.tracking_number,
        "service_code": ship.service_code,
        "recipient_name": ship.recipient_name,
        "destination": {
            "street": ship.destination.street,
            "city": ship.destination.city,
            "state": ship.destination.state,
            "postal_code": ship.destination.postal_code,
            "delivery_area_code": ship.destination.delivery_area_code,
        },
        "current_status": ship.current_status,
        "current_status_local_at": ship.current_status_local_at,
        "expected_local_delivery_date": ship.expected_local_delivery_date,
        "out_for_delivery_local_at": ship.out_for_delivery_local_at,
        "first_delivery_attempt_local_at": ship.first_delivery_attempt_local_at,
        "delivered_local_date": ship.delivered_local_date,
        "delivered_local_time": ship.delivered_local_time,
        "delivered_recipient_name": ship.delivered_recipient_name,
        "last_read_at_local": ship.last_read_at_local,
        "read_count": ship.read_count,
    }


def _read_public(read: TrackingRead) -> dict:
    return {
        "read_id": read.read_id,
        "tracking_number": read.tracking_number,
        "read_at_local": read.read_at_local,
        "read_at_utc": read.read_at_utc,
        "status": read.status,
        "status_local_at": read.status_local_at,
        "expected_local_delivery_date": read.expected_local_delivery_date,
        "out_for_delivery_local_at": read.out_for_delivery_local_at,
        "first_delivery_attempt_local_at": read.first_delivery_attempt_local_at,
        "delivered_local_date": read.delivered_local_date,
        "delivered_local_time": read.delivered_local_time,
        "delivered_recipient_name": read.delivered_recipient_name,
        "source_note": read.source_note,
    }


def _decision_public(dec: Optional[Decision]) -> Optional[dict]:
    if dec is None:
        return None
    area = None
    if dec.delivery_area_check is not None:
        area = dec.delivery_area_check.model_dump()
    addr = None
    if dec.confirmed_address is not None:
        addr = {
            "street": dec.confirmed_address.street,
            "city": dec.confirmed_address.city,
            "state": dec.confirmed_address.state,
            "postal_code": dec.confirmed_address.postal_code,
        }
    return {
        "outcome": dec.outcome,
        "status_at_decision": dec.status_at_decision,
        "expected_date_at_decision": dec.expected_date_at_decision,
        "first_attempt_at_decision": dec.first_attempt_at_decision,
        "out_for_delivery_at_decision": dec.out_for_delivery_at_decision,
        "delivery_area_check": area,
        "confirmed_local_date": dec.confirmed_local_date,
        "confirmed_window_code": dec.confirmed_window_code,
        "confirmed_window_start_local": dec.confirmed_window_start_local,
        "confirmed_window_end_local": dec.confirmed_window_end_local,
        "confirmed_address": addr,
        "refusal_reason_code": dec.refusal_reason_code,
        "decision_note": dec.decision_note,
        "decided_at_local": dec.decided_at_local,
    }


def _request_public(req: DeliveryChangeRequest) -> dict:
    return {
        "request_reference": req.request_reference,
        "tracking_number": req.tracking_number,
        "change_type": req.change_type,
        "requester_name": req.requester_name,
        "requester_phone": req.requester_phone,
        "requester_relationship": req.requester_relationship,
        "stated_recipient_name": req.stated_recipient_name,
        "stated_postal_code": req.stated_postal_code,
        "verification_result": req.verification_result,
        "requested_local_date": req.requested_local_date,
        "requested_window_code": req.requested_window_code,
        "requested_address": None if req.requested_address is None else {
            "street": req.requested_address.street,
            "city": req.requested_address.city,
            "state": req.requested_address.state,
            "postal_code": req.requested_address.postal_code,
        },
        "status": req.status,
        "decision": _decision_public(req.decision),
        "supersedes_request_reference": req.supersedes_request_reference,
        "superseded_by_request_reference": req.superseded_by_request_reference,
        "revision": req.revision,
        "revisions": [rev.model_dump() for rev in req.revisions],
        "created_at_local": req.created_at_local,
        "updated_at_local": req.updated_at_local,
        "cancellation_note": req.cancellation_note,
        "withdrawn_at_local": req.withdrawn_at_local,
        "withdrawal_note": req.withdrawal_note,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring."""
    shipments = after.get("shipments") or {}
    reads = after.get("tracking_reads") or {}
    requests = after.get("change_requests") or {}

    for rid, read in reads.items():
        tn = read.get("tracking_number")
        if tn not in shipments:
            raise ValueError(
                f"tracking_reads/{rid}: tracking_number {tn!r} has no mirrored shipment; "
                f"add shipments/{tn} first"
            )
        if read.get("read_id") != rid:
            raise ValueError(f"tracking_reads/{rid}: read_id must equal its key {rid!r}")

    for ref, req in requests.items():
        if req.get("request_reference") != ref:
            raise ValueError(f"change_requests/{ref}: request_reference must equal its key {ref!r}")
        tn = req.get("tracking_number")
        if tn not in shipments:
            raise ValueError(
                f"change_requests/{ref}: tracking_number {tn!r} has no mirrored shipment; "
                f"record a tracking read for it first"
            )
        dec = req.get("decision")
        if dec:
            if dec.get("outcome") == "confirmed" and not dec.get("confirmed_local_date"):
                raise ValueError(f"change_requests/{ref}: a confirmed decision needs confirmed_local_date")
            if dec.get("outcome") == "refused" and not dec.get("refusal_reason_code"):
                raise ValueError(f"change_requests/{ref}: a refused decision needs refusal_reason_code")
        sup = req.get("supersedes_request_reference")
        if sup is not None:
            if sup not in requests:
                raise ValueError(f"change_requests/{ref}: supersedes_request_reference {sup!r} does not exist")
            back = requests[sup].get("superseded_by_request_reference")
            if back != ref:
                raise ValueError(
                    f"change_requests/{sup}: superseded_by_request_reference must be {ref!r} "
                    f"to match change_requests/{ref} supersession link"
                )

    for tn, ship in shipments.items():
        live = [
            ref
            for ref, req in requests.items()
            if req.get("tracking_number") == tn and req.get("status") == "confirmed"
        ]
        if len(live) > 1:
            raise ValueError(
                f"shipments/{tn}: only one live confirmation is allowed, found {sorted(live)}"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class DeliveryDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _now_local(self.config)

    def _allocate_read_id(self) -> str:
        while True:
            self.config.read_seq += 1
            candidate = f"TR-{self.config.read_seq:05d}"
            if candidate not in self.config.tracking_reads:
                return candidate

    def _allocate_request_ref(self) -> str:
        while True:
            self.config.request_seq += 1
            candidate = f"DCR-{self.config.request_seq:05d}"
            if candidate not in self.config.change_requests:
                return candidate

    def _reads_for(self, tracking_number: str) -> List[TrackingRead]:
        rows = [r for r in self.config.tracking_reads.values() if r.tracking_number == tracking_number]
        rows.sort(key=lambda r: (r.read_at_local, r.read_id))
        return rows

    def _latest_read(self, tracking_number: str) -> Optional[TrackingRead]:
        rows = self._reads_for(tracking_number)
        return rows[-1] if rows else None

    def _live_confirmation(self, tracking_number: str) -> Optional[DeliveryChangeRequest]:
        rows = [
            r
            for r in self.config.change_requests.values()
            if r.tracking_number == tracking_number and r.status == "confirmed"
        ]
        rows.sort(key=lambda r: (r.updated_at_local, r.request_reference))
        return rows[-1] if rows else None

    def _verify(self, ship: TrackedShipment, stated_name: str, stated_postal: str) -> str:
        name_ok = stated_name.strip().lower() == ship.recipient_name.strip().lower()
        postal_ok = stated_postal == ship.destination.postal_code
        return "passed" if (name_ok and postal_ok) else "failed"

    def _area_check(self, ship: TrackedShipment, postal_code: str) -> AreaCheck:
        candidate_area = _resolve_area(postal_code)
        return AreaCheck(
            current_postal_code=ship.destination.postal_code,
            current_delivery_area_code=ship.destination.delivery_area_code,
            candidate_postal_code=postal_code,
            candidate_delivery_area_code=candidate_area,
            same_delivery_area=(
                candidate_area is not None and candidate_area == ship.destination.delivery_area_code
            ),
        )

    def _earliest_offerable(self, ship: TrackedShipment, today: date) -> Optional[date]:
        if not ship.expected_local_delivery_date:
            return None
        expected = date.fromisoformat(ship.expected_local_delivery_date)
        return max(expected, today)

    def _blocking(self, ship: TrackedShipment, change_type: str, verification: str, area: Optional[AreaCheck]):
        codes: List[str] = []
        policy = _policy_map()[ship.service_code]
        if ship.current_status == "delivered":
            codes.append("shipment_terminal_delivered")
        if ship.first_delivery_attempt_local_at:
            codes.append("first_attempt_recorded")
        if change_type == "address_change":
            if ship.out_for_delivery_local_at:
                codes.append("out_for_delivery_address_change")
            if not policy["address_change_eligible"]:
                codes.append("service_not_eligible")
        if not ship.expected_local_delivery_date:
            codes.append("expected_date_not_available")
        if verification == "failed":
            codes.append("recipient_verification_failed")
        if change_type == "address_change" and area is not None and not area.same_delivery_area:
            codes.append("outside_delivery_area")
        return codes

    def _date_blocks(
        self,
        ship: TrackedShipment,
        requested_date: date,
        today: date,
    ) -> List[str]:
        codes: List[str] = []
        policy = _policy_map()[ship.service_code]
        earliest = self._earliest_offerable(ship, today)
        if earliest is not None and requested_date < earliest:
            codes.append("requested_date_before_expected")
        horizon = policy["reschedule_horizon_days"]
        if (requested_date - today).days > horizon:
            codes.append("beyond_reschedule_horizon")
        if not _is_service_day(requested_date, ship.service_code):
            codes.append("requested_date_not_service_day")
        return codes

    def _window_ok(self, ship: TrackedShipment, window_code: str) -> bool:
        window = _window_map().get(window_code)
        if window is None:
            return False
        return ship.service_code in window["applies_to_services"]

    def _known_shipment(self, tracking_number):
        if not isinstance(tracking_number, str) or not tracking_number.strip():
            return None, err(
                "unknown_tracking_number",
                "A tracking number is required.",
                "tracking_number",
            )
        ship = self.config.shipments.get(tracking_number)
        if ship is None:
            return None, err(
                "unknown_tracking_number",
                "No tracking read has been recorded for this tracking number.",
                "tracking_number",
            )
        return ship, None

    def _promise_payload(self, ship: TrackedShipment) -> dict:
        live = self._live_confirmation(ship.tracking_number)
        now_local = self._now()
        reads = self._reads_for(ship.tracking_number)
        if live is None:
            return {
                "tracking_number": ship.tracking_number,
                "request_reference": None,
                "change_type": None,
                "comparison": "moot",
                "confirmed_local_date": None,
                "confirmed_window_code": None,
                "confirmed_window_start_local": None,
                "confirmed_window_end_local": None,
                "confirmed_address": None,
                "decided_at_local": None,
                "carrier_expected_local_delivery_date": ship.expected_local_delivery_date,
                "delivered_local_date": ship.delivered_local_date,
                "delivered_local_time": ship.delivered_local_time,
                "effective_basis": "carrier_expected_delivery",
                "conflicts": [],
            }

        dec = live.decision
        decided_dt = datetime.fromisoformat(dec.decided_at_local)
        delivered_read = None
        for read in reads:
            if read.status == "delivered":
                delivered_read = read
        delivered_before = False
        if delivered_read is not None:
            if datetime.fromisoformat(delivered_read.status_local_at) < decided_dt:
                delivered_before = True

        if delivered_before:
            comparison = "moot"
        elif ship.delivered_local_date is None or ship.delivered_local_time is None:
            comparison = "pending"
        elif ship.delivered_local_date != dec.confirmed_local_date:
            comparison = "not_honoured_by_delivered_scan"
        elif not (
            dec.confirmed_window_start_local <= ship.delivered_local_time <= dec.confirmed_window_end_local
        ):
            comparison = "not_honoured_by_delivered_scan"
        else:
            comparison = "honoured"

        conflicts: List[str] = []
        for read in reads:
            if datetime.fromisoformat(read.read_at_local) <= decided_dt:
                continue
            if read.expected_local_delivery_date != dec.expected_date_at_decision:
                if "expected_date_revised" not in conflicts:
                    conflicts.append("expected_date_revised")
            if read.out_for_delivery_local_at and "out_for_delivery_after_confirmation" not in conflicts:
                conflicts.append("out_for_delivery_after_confirmation")
            if read.first_delivery_attempt_local_at and "first_attempt_after_confirmation" not in conflicts:
                conflicts.append("first_attempt_after_confirmation")
            if read.status == "exception" and "exception_after_confirmation" not in conflicts:
                conflicts.append("exception_after_confirmation")
        if dec.confirmed_local_date is not None:
            promised = date.fromisoformat(dec.confirmed_local_date)
            if promised < now_local.date() and ship.current_status in ("in_transit", "out_for_delivery"):
                conflicts.append("past_promise_pending")

        return {
            "tracking_number": ship.tracking_number,
            "request_reference": live.request_reference,
            "change_type": live.change_type,
            "comparison": comparison,
            "confirmed_local_date": dec.confirmed_local_date,
            "confirmed_window_code": dec.confirmed_window_code,
            "confirmed_window_start_local": dec.confirmed_window_start_local,
            "confirmed_window_end_local": dec.confirmed_window_end_local,
            "confirmed_address": None
            if dec.confirmed_address is None
            else {
                "street": dec.confirmed_address.street,
                "city": dec.confirmed_address.city,
                "state": dec.confirmed_address.state,
                "postal_code": dec.confirmed_address.postal_code,
            },
            "decided_at_local": dec.decided_at_local,
            "carrier_expected_local_delivery_date": ship.expected_local_delivery_date,
            "delivered_local_date": ship.delivered_local_date,
            "delivered_local_time": ship.delivered_local_time,
            "effective_basis": "confirmed_change",
            "conflicts": conflicts,
        }

    # -- tools: tracking mirror --------------------------------------------

    @tool
    def record_tracking_read(
        self,
        tracking_number: str,
        service_code: Literal["GROUND", "PRIORITY", "EXPRESS"],
        recipient_name: str,
        destination: Dict[str, str],
        status: Literal["collected", "in_transit", "out_for_delivery", "delivered", "exception"],
        status_local_at: str,
        expected_local_delivery_date: Optional[str] = None,
        out_for_delivery_local_at: Optional[str] = None,
        first_delivery_attempt_local_at: Optional[str] = None,
        delivered_local_date: Optional[str] = None,
        delivered_local_time: Optional[str] = None,
        delivered_recipient_name: Optional[str] = None,
        source_note: Optional[str] = None,
    ) -> dict:
        """Records what the carrier's tracking console reports for a tracking number.

        The first read creates the mirrored shipment; later reads append an immutable snapshot
        and refresh the mirror. Label facts (service, recipient name, destination) are fixed by
        the first read and must be repeated unchanged. A status may not move backwards, a
        delivered read needs an earlier scan and complete delivery facts, and scan times may not
        be in the future.

        Args:
            tracking_number: Carrier tracking number from the shop label, 8-34 letters/digits.
            service_code: Service printed on the label: GROUND, PRIORITY or EXPRESS.
            recipient_name: Recipient name as printed on the label.
            destination: Label destination with keys street, city, state, postal_code; the
                delivery area code is resolved from the delivery-area table.
            status: Reported scan status: collected, in_transit, out_for_delivery, delivered
                or exception.
            status_local_at: America/New_York scan timestamp with offset, e.g.
                2026-07-20T18:20:00-04:00.
            expected_local_delivery_date: Expected local delivery date YYYY-MM-DD, or null when
                the carrier has not derived one; a later read may revise it.
            out_for_delivery_local_at: Out-for-delivery timestamp when reported separately;
                derived from status_local_at for an out_for_delivery read.
            first_delivery_attempt_local_at: First delivery-attempt timestamp, including an
                exception scan the carrier counts as an attempt; null until one occurs.
            delivered_local_date: Delivered local date YYYY-MM-DD; required for delivered.
            delivered_local_time: Delivered local clock time HH:MM; required for delivered.
            delivered_recipient_name: Name the carrier recorded receiving the parcel; required
                for delivered.
            source_note: Optional free-text note of what the carrier console showed.

        Returns:
            The refreshed shipment mirror plus the appended read under `read` (read_id, both
            timestamps, status, expected date and attempt/delivery facts).
        """
        if not isinstance(tracking_number, str) or not tracking_number.strip():
            return err("invalid_tracking_number", "A tracking number is required.", "tracking_number")
        if not re.fullmatch(r"[A-Za-z0-9]{8,34}", tracking_number):
            return err(
                "invalid_tracking_number",
                "The tracking number must be 8 to 34 letters or digits.",
                "tracking_number",
            )
        if not isinstance(service_code, str) or service_code not in SERVICE_CODES:
            return err(
                "invalid_service_code",
                "service_code must be GROUND, PRIORITY or EXPRESS.",
                "service_code",
            )
        if not isinstance(recipient_name, str) or not recipient_name.strip():
            return err("invalid_recipient_name", "A recipient name is required.", "recipient_name")
        if not isinstance(destination, dict):
            return err(
                "invalid_destination",
                "destination must be an object with street, city, state and postal_code.",
                "destination",
            )
        for key in ("street", "city", "state", "postal_code"):
            value = destination.get(key)
            if not isinstance(value, str) or not value.strip():
                return err(
                    "invalid_destination",
                    f"destination.{key} must be a non-empty string.",
                    "destination",
                )
        postal_code = destination["postal_code"]
        dest = Destination(
            street=destination["street"],
            city=destination["city"],
            state=destination["state"],
            postal_code=postal_code,
            delivery_area_code=_resolve_area(postal_code),
        )
        if not isinstance(status, str) or status not in STATUS_VALUES:
            return err(
                "invalid_status",
                "status must be collected, in_transit, out_for_delivery, delivered or exception.",
                "status",
            )
        try:
            scan_dt = _parse_local(status_local_at, "status_local_at")
        except ValueError as exc:
            return err("invalid_status_local_at", str(exc), "status_local_at")
        now_utc = _now_utc(self.config)
        if scan_dt.astimezone(timezone.utc) > now_utc:
            return err(
                "future_status_local_at",
                "status_local_at is later than the current time; the carrier cannot report a future scan.",
                "status_local_at",
            )
        expected_date = None
        if expected_local_delivery_date is not None:
            try:
                expected_date = _parse_date(expected_local_delivery_date, "expected_local_delivery_date").isoformat()
            except ValueError as exc:
                return err("invalid_expected_local_delivery_date", str(exc), "expected_local_delivery_date")
        ofd_dt = None
        if out_for_delivery_local_at is not None:
            try:
                ofd_dt = _local_str(_parse_local(out_for_delivery_local_at, "out_for_delivery_local_at"))
            except ValueError as exc:
                return err("invalid_out_for_delivery_local_at", str(exc), "out_for_delivery_local_at")
        attempt_dt = None
        if first_delivery_attempt_local_at is not None:
            try:
                attempt_dt = _local_str(
                    _parse_local(first_delivery_attempt_local_at, "first_delivery_attempt_local_at")
                )
            except ValueError as exc:
                return err("invalid_first_delivery_attempt_local_at", str(exc), "first_delivery_attempt_local_at")
        dlv_date = None
        if delivered_local_date is not None:
            try:
                dlv_date = _parse_date(delivered_local_date, "delivered_local_date").isoformat()
            except ValueError as exc:
                return err("invalid_delivered_local_date", str(exc), "delivered_local_date")
        dlv_time = None
        if delivered_local_time is not None:
            if not isinstance(delivered_local_time, str) or not re.fullmatch(
                r"([01][0-9]|2[0-3]):[0-5][0-9]", delivered_local_time
            ):
                return err(
                    "invalid_delivered_local_time",
                    "delivered_local_time must be a local clock time HH:MM.",
                    "delivered_local_time",
                )
            dlv_time = delivered_local_time
        if delivered_recipient_name is not None and (
            not isinstance(delivered_recipient_name, str) or not delivered_recipient_name.strip()
        ):
            return err(
                "invalid_delivered_recipient_name",
                "delivered_recipient_name must be a non-empty string when supplied.",
                "delivered_recipient_name",
            )
        if source_note is not None and not isinstance(source_note, str):
            return err("invalid_source_note", "source_note must be a string.", "source_note")

        has_delivered_facts = any(
            v is not None for v in (dlv_date, dlv_time, delivered_recipient_name)
        )
        if status == "delivered":
            missing = [
                name
                for name, value in (
                    ("delivered_local_date", dlv_date),
                    ("delivered_local_time", dlv_time),
                    ("delivered_recipient_name", delivered_recipient_name),
                )
                if value is None
            ]
            if missing:
                return err(
                    "delivered_facts_required",
                    "A delivered read requires " + ", ".join(missing) + ".",
                    missing[0],
                )
        elif has_delivered_facts:
            return err(
                "delivered_facts_require_delivered_status",
                "Delivered date, time and recipient name may only be recorded with status delivered.",
                "status",
            )

        existing = self.config.shipments.get(tracking_number)
        if existing is None:
            if status == "delivered":
                return err(
                    "missing_predecessor_scan",
                    "A delivered parcel always had an earlier scan; record the earlier reads first.",
                    "status",
                )
        else:
            if existing.current_status == "delivered":
                return err(
                    "shipment_terminal_delivered",
                    "The carrier cannot report a different status after delivered was already mirrored.",
                    "status",
                )
            if (
                existing.service_code != service_code
                or existing.recipient_name != recipient_name
                or existing.destination.street != dest.street
                or existing.destination.city != dest.city
                or existing.destination.state != dest.state
                or existing.destination.postal_code != dest.postal_code
            ):
                return err(
                    "label_facts_mismatch",
                    "service_code, recipient_name and destination are fixed by the first read and must be repeated unchanged.",
                    "destination",
                )
            if datetime.fromisoformat(existing.current_status_local_at) > scan_dt:
                return err(
                    "status_time_regression",
                    "status_local_at is earlier than the mirrored scan timestamp.",
                    "status_local_at",
                )
            if status != "exception":
                if STATUS_RANK[status] < STATUS_RANK[existing.highest_status]:
                    return err(
                        "status_regression",
                        f"The carrier cannot report {status} after {existing.highest_status} was already mirrored.",
                        "status",
                    )

        highest = existing.highest_status if existing is not None else "collected"
        if status != "exception" and STATUS_RANK[status] > STATUS_RANK[highest]:
            highest = status
        if status == "out_for_delivery" and ofd_dt is None:
            ofd_dt = _local_str(scan_dt)
        if existing is not None:
            if ofd_dt is None and existing.out_for_delivery_local_at is not None:
                ofd_dt = existing.out_for_delivery_local_at
            if attempt_dt is None and existing.first_delivery_attempt_local_at is not None:
                attempt_dt = existing.first_delivery_attempt_local_at

        now_local = _local_str(now_utc)
        read_id = self._allocate_read_id()
        read = TrackingRead(
            read_id=read_id,
            tracking_number=tracking_number,
            read_at_local=now_local,
            read_at_utc=_utc_str(now_utc),
            status=status,
            status_local_at=_local_str(scan_dt),
            expected_local_delivery_date=expected_date,
            out_for_delivery_local_at=ofd_dt,
            first_delivery_attempt_local_at=attempt_dt,
            delivered_local_date=dlv_date,
            delivered_local_time=dlv_time,
            delivered_recipient_name=delivered_recipient_name,
            source_note=source_note,
        )
        read_count = (existing.read_count if existing is not None else 0) + 1
        ship = TrackedShipment(
            tracking_number=tracking_number,
            service_code=service_code,
            recipient_name=recipient_name,
            destination=dest,
            current_status=status,
            current_status_local_at=_local_str(scan_dt),
            highest_status=highest,
            expected_local_delivery_date=expected_date,
            out_for_delivery_local_at=ofd_dt,
            first_delivery_attempt_local_at=attempt_dt,
            delivered_local_date=dlv_date,
            delivered_local_time=dlv_time,
            delivered_recipient_name=delivered_recipient_name,
            last_read_at_local=now_local,
            read_count=read_count,
        )

        self.config.tracking_reads[read_id] = read
        self.config.shipments[tracking_number] = ship
        payload = _shipment_public(ship)
        payload["read"] = _read_public(read)
        return payload

    @tool
    def read_shipment_tracking(self, tracking_number: str) -> dict:
        """Shows the mirrored tracking facts, read history, live promise and cases for a parcel.

        Pure read used when a recipient calls quoting the tracking number: it never records a
        new read and changes nothing.

        Args:
            tracking_number: Carrier tracking number printed on the label.

        Returns:
            The shipment mirror, `latest_read`, `tracking_reads` newest first, the
            `delivery_promise` verdict and `change_requests` with each reference, change type,
            status and requested date.
        """
        ship, error = self._known_shipment(tracking_number)
        if error is not None:
            return error
        reads = list(reversed(self._reads_for(ship.tracking_number)))
        cases = [
            r for r in self.config.change_requests.values() if r.tracking_number == ship.tracking_number
        ]
        cases.sort(key=lambda r: (r.created_at_local, r.request_reference), reverse=True)
        payload = _shipment_public(ship)
        payload["latest_read"] = None if not reads else _read_public(reads[0])
        payload["tracking_reads"] = [_read_public(r) for r in reads]
        payload["delivery_promise"] = self._promise_payload(ship)
        payload["change_requests"] = [
            {
                "request_reference": r.request_reference,
                "change_type": r.change_type,
                "status": r.status,
                "requested_local_date": r.requested_local_date,
                "requested_window_code": r.requested_window_code,
                "decided_at_local": None if r.decision is None else r.decision.decided_at_local,
            }
            for r in cases
        ]
        return payload

    @tool
    def search_shipments(
        self,
        status: Optional[
            Literal["collected", "in_transit", "out_for_delivery", "delivered", "exception"]
        ] = None,
        expected_date_from: Optional[str] = None,
        expected_date_to: Optional[str] = None,
        recipient_name: Optional[str] = None,
        postal_code: Optional[str] = None,
        city: Optional[str] = None,
        delivered_date_from: Optional[str] = None,
        delivered_date_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Finds mirrored shipments from partial facts and returns the tracking numbers to use.

        Filters combine with AND and omitted filters match everything; a shipment without an
        expected date only matches when no expected-date filter is given.

        Args:
            status: Filter on the mirrored current status.
            expected_date_from: Earliest expected local delivery date YYYY-MM-DD, inclusive.
            expected_date_to: Latest expected local delivery date YYYY-MM-DD, inclusive.
            recipient_name: Case-insensitive substring of the label recipient name.
            postal_code: Exact destination postal code.
            city: Destination city, matched case-insensitively.
            delivered_date_from: Earliest delivered local date YYYY-MM-DD, inclusive.
            delivered_date_to: Latest delivered local date YYYY-MM-DD, inclusive.
            page: One-based page number, default 1; out-of-range pages return no rows.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            `shipments` ordered by last read newest first, each with tracking number, service,
            recipient, destination, status, expected and delivered dates and live promise
            reference, plus `page`, `page_size` and `total`.
        """
        if status is not None and (not isinstance(status, str) or status not in STATUS_VALUES):
            return err("invalid_status", "Unknown status filter.", "status")
        parsed: Dict[str, Optional[date]] = {}
        for field, value in (
            ("expected_date_from", expected_date_from),
            ("expected_date_to", expected_date_to),
            ("delivered_date_from", delivered_date_from),
            ("delivered_date_to", delivered_date_to),
        ):
            if value is None:
                parsed[field] = None
                continue
            try:
                parsed[field] = _parse_date(value, field)
            except ValueError as exc:
                return err("invalid_date", str(exc), field)
        if (
            parsed["expected_date_from"] is not None
            and parsed["expected_date_to"] is not None
            and parsed["expected_date_from"] > parsed["expected_date_to"]
        ):
            return err(
                "invalid_date_range",
                "expected_date_from must not be later than expected_date_to.",
                "expected_date_from",
            )
        if (
            parsed["delivered_date_from"] is not None
            and parsed["delivered_date_to"] is not None
            and parsed["delivered_date_from"] > parsed["delivered_date_to"]
        ):
            return err(
                "invalid_date_range",
                "delivered_date_from must not be later than delivered_date_to.",
                "delivered_date_from",
            )
        if isinstance(page, bool) or not isinstance(page, int):
            return err("invalid_page", "page must be an integer.", "page")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
            return err("invalid_page_size", "page_size must be an integer from 1 to 100.", "page_size")

        rows = []
        for ship in self.config.shipments.values():
            if status is not None and ship.current_status != status:
                continue
            if recipient_name is not None:
                if not isinstance(recipient_name, str):
                    return err("invalid_recipient_name", "recipient_name must be a string.", "recipient_name")
                if recipient_name.lower() not in ship.recipient_name.lower():
                    continue
            if postal_code is not None and ship.destination.postal_code != postal_code:
                continue
            if city is not None:
                if not isinstance(city, str):
                    return err("invalid_city", "city must be a string.", "city")
                if ship.destination.city.lower() != city.lower():
                    continue
            if parsed["expected_date_from"] is not None or parsed["expected_date_to"] is not None:
                if ship.expected_local_delivery_date is None:
                    continue
                exp = date.fromisoformat(ship.expected_local_delivery_date)
                if parsed["expected_date_from"] is not None and exp < parsed["expected_date_from"]:
                    continue
                if parsed["expected_date_to"] is not None and exp > parsed["expected_date_to"]:
                    continue
            if parsed["delivered_date_from"] is not None or parsed["delivered_date_to"] is not None:
                if ship.delivered_local_date is None:
                    continue
                dlv = date.fromisoformat(ship.delivered_local_date)
                if parsed["delivered_date_from"] is not None and dlv < parsed["delivered_date_from"]:
                    continue
                if parsed["delivered_date_to"] is not None and dlv > parsed["delivered_date_to"]:
                    continue
            rows.append(ship)

        rows.sort(key=lambda s: (s.last_read_at_local, s.tracking_number), reverse=True)
        total = len(rows)
        start = (page - 1) * page_size
        page_rows = rows[start:start + page_size] if start >= 0 else []
        live = {s.tracking_number: self._live_confirmation(s.tracking_number) for s in page_rows}
        return {
            "shipments": [
                {
                    "tracking_number": s.tracking_number,
                    "service_code": s.service_code,
                    "recipient_name": s.recipient_name,
                    "destination": {
                        "city": s.destination.city,
                        "state": s.destination.state,
                        "postal_code": s.destination.postal_code,
                        "delivery_area_code": s.destination.delivery_area_code,
                    },
                    "current_status": s.current_status,
                    "expected_local_delivery_date": s.expected_local_delivery_date,
                    "delivered_local_date": s.delivered_local_date,
                    "live_promise_request_reference": None
                    if live[s.tracking_number] is None
                    else live[s.tracking_number].request_reference,
                    "last_read_at_local": s.last_read_at_local,
                }
                for s in page_rows
            ],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @tool
    def check_change_options(
        self,
        tracking_number: str,
        change_type: Literal["reschedule_delivery", "address_change"],
        stated_recipient_name: Optional[str] = None,
        stated_postal_code: Optional[str] = None,
        candidate_address: Optional[Dict[str, str]] = None,
        candidate_local_date: Optional[str] = None,
        candidate_window_code: Optional[str] = None,
    ) -> dict:
        """Reports whether a reschedule or address change is allowed right now and what is offered.

        Pure read: it decides nothing and creates no request. Eligibility is evaluated against
        the latest mirrored read, so a parcel already delivered, attempted or out for delivery
        is reported ineligible with the applying codes. Verification alone never makes a parcel
        ineligible here, but the decision tools recompute it.

        Args:
            tracking_number: Carrier tracking number from the label.
            change_type: reschedule_delivery (cutoff: first delivery attempt) or address_change
                (cutoff: out for delivery, same delivery area required).
            stated_recipient_name: Recipient name the caller states, compared with the label.
            stated_postal_code: Destination postal code the caller states, compared exactly.
            candidate_address: Proposed new destination for an address change, keys street,
                city, state, postal_code; used for the same-area test.
            candidate_local_date: Proposed local delivery date YYYY-MM-DD to validate.
            candidate_window_code: Proposed window code to validate against the service.

        Returns:
            `eligible` with `blocking_reasons` (code and message), `verification_result`,
            `address_area_check`, `reschedule_horizon_days` and `offerable_dates` listing each
            offerable local date with its `offerable_windows`.
        """
        ship, error = self._known_shipment(tracking_number)
        if error is not None:
            return error
        if not isinstance(change_type, str) or change_type not in CHANGE_TYPES:
            return err(
                "invalid_change_type",
                "change_type must be reschedule_delivery or address_change.",
                "change_type",
            )
        today = self._now().date()
        policy = _policy_map()[ship.service_code]

        verification = "not_checked"
        if stated_recipient_name is not None or stated_postal_code is not None:
            if not isinstance(stated_recipient_name, str) or not isinstance(stated_postal_code, str):
                return err(
                    "invalid_verification_inputs",
                    "stated_recipient_name and stated_postal_code must both be strings.",
                    "stated_recipient_name",
                )
            verification = self._verify(ship, stated_recipient_name, stated_postal_code)

        area = None
        if candidate_address is not None:
            if not isinstance(candidate_address, dict):
                return err(
                    "invalid_address",
                    "candidate_address must be an object with street, city, state, postal_code.",
                    "candidate_address",
                )
            for key in ("street", "city", "state", "postal_code"):
                value = candidate_address.get(key)
                if not isinstance(value, str) or not value.strip():
                    return err(
                        "invalid_address",
                        f"candidate_address.{key} must be a non-empty string.",
                        "candidate_address",
                    )
            area = self._area_check(ship, candidate_address["postal_code"])

        codes = [
            c
            for c in self._blocking(ship, change_type, "passed", area)
            if c != "recipient_verification_failed"
        ]
        ordered: List[str] = []
        for code in (
            "shipment_terminal_delivered",
            "first_attempt_recorded",
            "out_for_delivery_address_change",
            "service_not_eligible",
            "outside_delivery_area",
            "expected_date_not_available",
        ):
            if code in codes:
                ordered.append(code)

        base_eligible = not ordered
        date_codes: List[str] = []
        if candidate_local_date is not None:
            try:
                candidate = _parse_date(candidate_local_date, "candidate_local_date")
            except ValueError as exc:
                return err("invalid_candidate_local_date", str(exc), "candidate_local_date")
            date_codes.extend(self._date_blocks(ship, candidate, today))
        if candidate_window_code is not None:
            if not isinstance(candidate_window_code, str) or not self._window_ok(ship, candidate_window_code):
                date_codes.append("window_not_offered")
        for code in date_codes:
            if code not in ordered:
                ordered.append(code)

        offerable_dates: List[dict] = []
        earliest = self._earliest_offerable(ship, today)
        if base_eligible and earliest is not None:
            horizon = policy["reschedule_horizon_days"]
            windows = [
                w
                for w in _window_map().values()
                if ship.service_code in w["applies_to_services"]
            ]
            for offset in range(0, horizon + 1):
                day = today + timedelta(days=offset)
                if day < earliest:
                    continue
                if not _is_service_day(day, ship.service_code):
                    continue
                offerable_dates.append(
                    {
                        "local_date": day.isoformat(),
                        "offerable_windows": [
                            {
                                "code": w["code"],
                                "label": w["label"],
                                "start_local_time": w["start_local_time"],
                                "end_local_time": w["end_local_time"],
                            }
                            for w in windows
                        ],
                    }
                )

        return {
            "tracking_number": ship.tracking_number,
            "change_type": change_type,
            "eligible": not ordered,
            "blocking_reasons": [
                {"code": c, "message": REFUSAL_CODES.get(c, c)} for c in ordered
            ],
            "verification_result": verification,
            "address_area_check": None if area is None else area.model_dump(),
            "current_status": ship.current_status,
            "expected_local_delivery_date": ship.expected_local_delivery_date,
            "reschedule_horizon_days": policy["reschedule_horizon_days"],
            "offerable_dates": offerable_dates,
        }

    @tool
    def get_delivery_promise(self, tracking_number: str) -> dict:
        """Shows the live delivery promise for a parcel and matches it to the delivered scan.

        Pure read for comparing a confirmed change with the later delivered event: the promise
        is a statement by this desk, never a tracking fact, and the frozen date and window are
        never rewritten by later reads.

        Args:
            tracking_number: Carrier tracking number from the label.

        Returns:
            The live `request_reference` with its frozen local date, window code and start/end,
            or `effective_basis` carrier_expected_delivery when no change is live, plus
            `comparison` (pending, honoured, not_honoured_by_delivered_scan or moot) and
            `conflicts` flags raised by reads recorded after the confirmation.
        """
        ship, error = self._known_shipment(tracking_number)
        if error is not None:
            return error
        return self._promise_payload(ship)

    @tool
    def get_reference_data(self) -> dict:
        """Returns every governed catalog this desk works from.

        Pure read of fixed reference data so window codes, refusal and correction codes, service
        policies, service days, the delivery-area table and local policy values are read, not
        guessed. Nothing here is created or edited by any tool.

        Returns:
            `delivery_windows`, `change_types` with their cutoffs, `refusal_reason_codes`,
            `correction_reason_codes`, `service_change_policies`, `service_calendar`,
            `delivery_areas`, `requester_relationships` and `policy`.
        """
        return {
            "time_zone": TIME_ZONE,
            "delivery_windows": list(_window_map().values()),
            "change_types": [
                {
                    "change_type": "reschedule_delivery",
                    "cutoff": "first_delivery_attempt",
                    "requires_date": True,
                    "requires_address": False,
                },
                {
                    "change_type": "address_change",
                    "cutoff": "out_for_delivery",
                    "requires_date": True,
                    "requires_address": True,
                    "requires_same_delivery_area": True,
                },
            ],
            "refusal_reason_codes": [
                {"code": code, "message": message} for code, message in REFUSAL_CODES.items()
            ],
            "correction_reason_codes": [
                {"code": code, "message": message} for code, message in CORRECTION_CODES.items()
            ],
            "service_change_policies": list(_policy_map().values()),
            "service_calendar": {
                "service_weekdays": list(SERVICE_WEEKDAYS),
                "closed_dates": list(CLOSED_DATES),
            },
            "delivery_areas": list(_area_map().values()),
            "requester_relationships": list(RELATIONSHIPS),
            "policy": {
                "change_delays_only": True,
                "one_live_promise_per_shipment": True,
            },
        }

    @tool
    def create_change_request(
        self,
        tracking_number: str,
        change_type: Literal["reschedule_delivery", "address_change"],
        requester_name: str,
        requester_phone: str,
        requester_relationship: Literal["recipient", "household_member", "authorised_representative"],
        stated_recipient_name: str,
        stated_postal_code: str,
        requested_local_date: str,
        requested_window_code: str,
        requested_address: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Opens the recipient's delivery-change case and issues the DCR request reference.

        The request is recorded pending: no eligibility decision is taken, no promise exists and
        a failed verification does not block creation — only a decision can refuse for it.
        Multiple pending requests may exist on one tracking number.

        Args:
            tracking_number: Carrier tracking number from the label; must already be mirrored.
            change_type: reschedule_delivery or address_change.
            requester_name: Name of the person calling.
            requester_phone: Callback phone number quoted by the caller.
            requester_relationship: recipient, household_member or authorised_representative.
            stated_recipient_name: Recipient name the caller states as printed on the parcel.
            stated_postal_code: Destination postal code the caller states.
            requested_local_date: Local delivery date the recipient asks for, YYYY-MM-DD.
            requested_window_code: Requested window code from the catalog, e.g. W1200_1700.
            requested_address: New destination for an address change with keys street, city,
                state, postal_code; omit for reschedule_delivery.

        Returns:
            The stored pending request including `request_reference`, `verification_result`,
            status, revision and both local timestamps; use the reference with the decision tools.
        """
        ship, error = self._known_shipment(tracking_number)
        if error is not None:
            return error
        if not isinstance(change_type, str) or change_type not in CHANGE_TYPES:
            return err(
                "invalid_change_type",
                "change_type must be reschedule_delivery or address_change.",
                "change_type",
            )
        for field, value in (
            ("requester_name", requester_name),
            ("requester_phone", requester_phone),
            ("stated_recipient_name", stated_recipient_name),
            ("stated_postal_code", stated_postal_code),
        ):
            if not isinstance(value, str) or not value.strip():
                return err("invalid_argument", f"{field} must be a non-empty string.", field)
        if not isinstance(requester_relationship, str) or requester_relationship not in RELATIONSHIPS:
            return err(
                "invalid_requester_relationship",
                "requester_relationship must be recipient, household_member or authorised_representative.",
                "requester_relationship",
            )
        try:
            requested_date = _parse_date(requested_local_date, "requested_local_date")
        except ValueError as exc:
            return err("invalid_requested_local_date", str(exc), "requested_local_date")
        if not isinstance(requested_window_code, str) or requested_window_code not in _window_map():
            return err(
                "unknown_window_code",
                "requested_window_code is not in the delivery window catalog.",
                "requested_window_code",
            )
        address = None
        if change_type == "address_change":
            if requested_address is None:
                return err(
                    "address_required_for_address_change",
                    "An address change requires requested_address with street, city, state and postal_code.",
                    "requested_address",
                )
            if not isinstance(requested_address, dict):
                return err(
                    "invalid_address",
                    "requested_address must be an object with street, city, state, postal_code.",
                    "requested_address",
                )
            for key in ("street", "city", "state", "postal_code"):
                value = requested_address.get(key)
                if not isinstance(value, str) or not value.strip():
                    return err(
                        "invalid_address",
                        f"requested_address.{key} must be a non-empty string.",
                        "requested_address",
                    )
            address = Destination(
                street=requested_address["street"],
                city=requested_address["city"],
                state=requested_address["state"],
                postal_code=requested_address["postal_code"],
                delivery_area_code=_resolve_area(requested_address["postal_code"]),
            )
        elif requested_address is not None:
            return err(
                "address_not_allowed_for_reschedule",
                "A reschedule_delivery request must not carry requested_address; use address_change.",
                "requested_address",
            )

        now_local = _local_str(_now_utc(self.config))
        reference = self._allocate_request_ref()
        request = DeliveryChangeRequest(
            request_reference=reference,
            tracking_number=tracking_number,
            change_type=change_type,
            requester_name=requester_name,
            requester_phone=requester_phone,
            requester_relationship=requester_relationship,
            stated_recipient_name=stated_recipient_name,
            stated_postal_code=stated_postal_code,
            verification_result=self._verify(ship, stated_recipient_name, stated_postal_code),
            requested_local_date=requested_date.isoformat(),
            requested_window_code=requested_window_code,
            requested_address=address,
            status="pending",
            decision=None,
            revision=1,
            created_at_local=now_local,
            updated_at_local=now_local,
        )
        self.config.change_requests[reference] = request
        return _request_public(request)

    def _evaluation(self, ship: TrackedShipment, req: DeliveryChangeRequest) -> dict:
        """Recomputes verification, area check and every blocking code at this instant."""
        today = self._now().date()
        verification = self._verify(ship, req.stated_recipient_name, req.stated_postal_code)
        area = None
        if req.change_type == "address_change" and req.requested_address is not None:
            area = self._area_check(ship, req.requested_address.postal_code)
        codes = self._blocking(ship, req.change_type, verification, area)
        ordered: List[str] = []
        for code in (
            "recipient_verification_failed",
            "shipment_terminal_delivered",
            "first_attempt_recorded",
            "out_for_delivery_address_change",
            "service_not_eligible",
            "outside_delivery_area",
            "expected_date_not_available",
        ):
            if code in codes:
                ordered.append(code)
        date_codes = self._date_blocks(ship, date.fromisoformat(req.requested_local_date), today)
        if not self._window_ok(ship, req.requested_window_code):
            date_codes.append("window_not_offered")
        return {
            "verification": verification,
            "area": area,
            "eligibility_codes": ordered,
            "date_codes": date_codes,
        }

    def _frozen_decision(self, ship: TrackedShipment, note: Optional[str]) -> dict:
        return {
            "status_at_decision": ship.current_status,
            "expected_date_at_decision": ship.expected_local_delivery_date,
            "first_attempt_at_decision": ship.first_delivery_attempt_local_at,
            "out_for_delivery_at_decision": ship.out_for_delivery_local_at,
            "decision_note": note,
            "decided_at_local": _local_str(_now_utc(self.config)),
        }

    @tool
    def correct_change_request(
        self,
        request_reference: str,
        correction_reason_code: Literal[
            "mis_keyed_date", "mis_keyed_window", "mis_keyed_address", "requester_details_wrong"
        ],
        requested_local_date: Optional[str] = None,
        requested_window_code: Optional[str] = None,
        requested_address: Optional[Dict[str, str]] = None,
        requester_name: Optional[str] = None,
        requester_phone: Optional[str] = None,
        requester_relationship: Optional[
            Literal["recipient", "household_member", "authorised_representative"]
        ] = None,
        stated_recipient_name: Optional[str] = None,
        stated_postal_code: Optional[str] = None,
    ) -> dict:
        """Corrects a pending request's requested facts without erasing the earlier values.

        Only a pending request may be corrected; a decided case must instead be handled by
        correct_decision or by a new request. Verification is recomputed when the stated name or
        postal code changes. The request stays pending and promises nothing.

        Args:
            request_reference: DCR reference returned by create_change_request.
            correction_reason_code: mis_keyed_date, mis_keyed_window, mis_keyed_address or
                requester_details_wrong, and it must suit at least one field being changed.
            requested_local_date: Corrected local date YYYY-MM-DD.
            requested_window_code: Corrected window code from the catalog.
            requested_address: Corrected destination for an address change, keys street, city,
                state, postal_code.
            requester_name: Corrected caller name.
            requester_phone: Corrected callback number.
            requester_relationship: Corrected relationship to the recipient.
            stated_recipient_name: Corrected stated recipient name; verification is recomputed.
            stated_postal_code: Corrected stated postal code; verification is recomputed.

        Returns:
            The updated pending request with `revision` incremented and the appended entry in
            `revisions` (reason code, changed fields, previous values, local instant).
        """
        req = self.config.change_requests.get(request_reference) if isinstance(request_reference, str) else None
        if req is None:
            return err(
                "unknown_request_reference",
                "No change request exists with that reference.",
                "request_reference",
            )
        if req.status != "pending":
            return err(
                "request_not_pending",
                "Only a pending request can be corrected; open a new request instead.",
                "request_reference",
            )
        if not isinstance(correction_reason_code, str) or correction_reason_code not in PENDING_CORRECTION_CODES:
            return err(
                "unknown_correction_reason_code",
                "correction_reason_code must be mis_keyed_date, mis_keyed_window, mis_keyed_address or requester_details_wrong.",
                "correction_reason_code",
            )

        updates: Dict[str, Optional[str]] = {}
        previous: Dict[str, Union[str, None, Dict[str, str]]] = {}

        if requested_local_date is not None:
            try:
                parsed_date = _parse_date(requested_local_date, "requested_local_date")
            except ValueError as exc:
                return err("invalid_requested_local_date", str(exc), "requested_local_date")
            updates["requested_local_date"] = parsed_date.isoformat()
        if requested_window_code is not None:
            if not isinstance(requested_window_code, str) or requested_window_code not in _window_map():
                return err(
                    "unknown_window_code",
                    "requested_window_code is not in the delivery window catalog.",
                    "requested_window_code",
                )
            updates["requested_window_code"] = requested_window_code
        new_address = None
        if requested_address is not None:
            if not isinstance(requested_address, dict):
                return err(
                    "invalid_address",
                    "requested_address must be an object with street, city, state, postal_code.",
                    "requested_address",
                )
            for key in ("street", "city", "state", "postal_code"):
                value = requested_address.get(key)
                if not isinstance(value, str) or not value.strip():
                    return err(
                        "invalid_address",
                        f"requested_address.{key} must be a non-empty string.",
                        "requested_address",
                    )
            new_address = Destination(
                street=requested_address["street"],
                city=requested_address["city"],
                state=requested_address["state"],
                postal_code=requested_address["postal_code"],
                delivery_area_code=_resolve_area(requested_address["postal_code"]),
            )
            if req.change_type != "address_change":
                return err(
                    "address_not_allowed_for_reschedule",
                    "This is a reschedule_delivery request; a new address is not part of it.",
                    "requested_address",
                )
            updates["requested_address"] = new_address.postal_code
        for field, value in (
            ("requester_name", requester_name),
            ("requester_phone", requester_phone),
            ("stated_recipient_name", stated_recipient_name),
            ("stated_postal_code", stated_postal_code),
        ):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                return err("invalid_argument", f"{field} must be a non-empty string.", field)
            updates[field] = value
        if requester_relationship is not None:
            if not isinstance(requester_relationship, str) or requester_relationship not in RELATIONSHIPS:
                return err(
                    "invalid_requester_relationship",
                    "requester_relationship must be recipient, household_member or authorised_representative.",
                    "requester_relationship",
                )
            updates["requester_relationship"] = requester_relationship

        if not updates:
            return err(
                "no_changes_supplied",
                "Supply at least one field to correct.",
                "request_reference",
            )

        suit: Dict[str, List[str]] = {
            "requested_local_date": ["mis_keyed_date"],
            "requested_window_code": ["mis_keyed_window", "mis_keyed_date"],
            "requested_address": ["mis_keyed_address"],
            "requester_name": ["requester_details_wrong"],
            "requester_phone": ["requester_details_wrong"],
            "requester_relationship": ["requester_details_wrong"],
            "stated_recipient_name": ["requester_details_wrong"],
            "stated_postal_code": ["requester_details_wrong"],
        }
        if not any(correction_reason_code in suit[f] for f in updates):
            return err(
                "unknown_correction_reason_code",
                f"{correction_reason_code} does not suit the supplied fields ({', '.join(sorted(updates))}).",
                "correction_reason_code",
            )

        for field in updates:
            if field == "requested_address":
                current = req.requested_address
                previous[field] = None if current is None else {
                    "street": current.street,
                    "city": current.city,
                    "state": current.state,
                    "postal_code": current.postal_code,
                }
            else:
                previous[field] = getattr(req, field)

        for field, value in updates.items():
            if field == "requested_address":
                req.requested_address = new_address
            else:
                setattr(req, field, value)
        req.verification_result = self._verify(
            self.config.shipments[req.tracking_number], req.stated_recipient_name, req.stated_postal_code
        )
        now_local = _local_str(_now_utc(self.config))
        req.revision += 1
        req.revisions.append(
            Revision(
                revision=req.revision,
                correction_reason_code=correction_reason_code,
                changed_fields=sorted(updates),
                previous_values=previous,
                changed_at_local=now_local,
            )
        )
        req.updated_at_local = now_local
        self.config.change_requests[req.request_reference] = req
        return _request_public(req)

    @tool
    def cancel_change_request(self, request_reference: str, cancellation_note: str) -> dict:
        """Retires a pending request the recipient withdraws before any decision.

        A confirmed promise must be released with withdraw_confirmation instead. The cancelled
        record stays readable, no promise is created and the tracking number remains usable for
        a new request; the DCR reference is never reissued.

        Args:
            request_reference: DCR reference of the pending request.
            cancellation_note: Why the request is cancelled, e.g. the recipient quoted the wrong
                tracking number.

        Returns:
            The cancelled record with status cancelled, the stored note and the updated local
            timestamp; the request keeps its revision history.
        """
        req = self.config.change_requests.get(request_reference) if isinstance(request_reference, str) else None
        if req is None:
            return err(
                "unknown_request_reference",
                "No change request exists with that reference.",
                "request_reference",
            )
        if req.status != "pending":
            return err(
                "request_not_pending",
                "Only a pending request can be cancelled; use withdraw_confirmation for a confirmed promise.",
                "request_reference",
            )
        if not isinstance(cancellation_note, str) or not cancellation_note.strip():
            return err("invalid_cancellation_note", "A cancellation note is required.", "cancellation_note")
        req.status = "cancelled"
        req.cancellation_note = cancellation_note
        req.updated_at_local = _local_str(_now_utc(self.config))
        self.config.change_requests[req.request_reference] = req
        return _request_public(req)

    @tool
    def confirm_change(
        self,
        request_reference: str,
        supersedes_request_reference: Optional[str] = None,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Confirms a pending request as a promise, re-checking eligibility against the latest read.

        Verification and every eligibility and date rule are re-run at this instant; any blocking
        code refuses the call with no state change and no promise. When the tracking number
        already has a live confirmation, that reference must be named here, and the earlier
        record becomes superseded while keeping its frozen values. Tracking is never written.

        Args:
            request_reference: DCR reference of the pending request to confirm.
            supersedes_request_reference: The live confirmed DCR reference this promise replaces;
                required when the parcel already has a live confirmation.
            decision_note: Short note recording what the recipient asked for on the call.

        Returns:
            The confirmed record with `decision` (frozen evidence, confirmed local date, window
            code with start/end and the new address for an address change) and supersession links.
        """
        req = self.config.change_requests.get(request_reference) if isinstance(request_reference, str) else None
        if req is None:
            return err(
                "unknown_request_reference",
                "No change request exists with that reference.",
                "request_reference",
            )
        if req.status != "pending":
            return err(
                "request_not_pending",
                "Only a pending request can be confirmed.",
                "request_reference",
            )
        if decision_note is not None and not isinstance(decision_note, str):
            return err("invalid_decision_note", "decision_note must be a string.", "decision_note")
        ship = self.config.shipments.get(req.tracking_number)
        if ship is None:
            return err(
                "unknown_tracking_number",
                "No tracking read has been recorded for this tracking number.",
                "tracking_number",
            )

        live = self._live_confirmation(req.tracking_number)
        if live is not None and live.request_reference != req.request_reference:
            if supersedes_request_reference is None:
                return err(
                    "supersession_required",
                    "This parcel already has a live confirmation; name it in supersedes_request_reference.",
                    "supersedes_request_reference",
                )
            if supersedes_request_reference != live.request_reference:
                return err(
                    "supersession_reference_mismatch",
                    f"The live confirmation on this parcel is {live.request_reference}.",
                    "supersedes_request_reference",
                )
        elif supersedes_request_reference is not None:
            return err(
                "supersession_reference_mismatch",
                "This parcel has no other live confirmation to supersede.",
                "supersedes_request_reference",
            )

        ev = self._evaluation(ship, req)
        if ev["eligibility_codes"]:
            code = ev["eligibility_codes"][0]
            return err(
                code,
                REFUSAL_CODES.get(code, code),
                "recipient_verification_failed" == code and "stated_recipient_name" or "request_reference",
            )
        if ev["date_codes"]:
            code = ev["date_codes"][0]
            return err(code, REFUSAL_CODES.get(code, code), "requested_local_date")

        window = _window_map()[req.requested_window_code]
        frozen = self._frozen_decision(ship, decision_note)
        decision = Decision(
            outcome="confirmed",
            status_at_decision=frozen["status_at_decision"],
            expected_date_at_decision=frozen["expected_date_at_decision"],
            first_attempt_at_decision=frozen["first_attempt_at_decision"],
            out_for_delivery_at_decision=frozen["out_for_delivery_at_decision"],
            delivery_area_check=ev["area"],
            confirmed_local_date=req.requested_local_date,
            confirmed_window_code=req.requested_window_code,
            confirmed_window_start_local=window["start_local_time"],
            confirmed_window_end_local=window["end_local_time"],
            confirmed_address=req.requested_address if req.change_type == "address_change" else None,
            refusal_reason_code=None,
            decision_note=decision_note,
            decided_at_local=frozen["decided_at_local"],
        )
        req.decision = decision
        req.status = "confirmed"
        req.verification_result = ev["verification"]
        req.supersedes_request_reference = live.request_reference if live is not None else None
        req.updated_at_local = decision.decided_at_local
        if live is not None and live.request_reference != req.request_reference:
            previous = self.config.change_requests[live.request_reference]
            previous.status = "superseded"
            previous.superseded_by_request_reference = req.request_reference
            previous.updated_at_local = decision.decided_at_local
            self.config.change_requests[previous.request_reference] = previous
        self.config.change_requests[req.request_reference] = req
        return _request_public(req)

    @tool
    def refuse_change(
        self,
        request_reference: str,
        refusal_reason_code: Literal[
            "recipient_verification_failed",
            "shipment_terminal_delivered",
            "shipment_terminal_returned",
            "out_for_delivery_address_change",
            "first_attempt_recorded",
            "outside_delivery_area",
            "service_not_eligible",
            "expected_date_not_available",
            "requested_date_before_expected",
            "beyond_reschedule_horizon",
            "requested_date_not_service_day",
            "window_not_offered",
        ],
        decision_note: str,
    ) -> dict:
        """Records the reasoned refusal of a pending request with a governed reason code.

        The code must be a catalog refusal code that actually applies to the latest mirrored
        evidence at this instant: an eligible, verified request cannot be refused, and an
        ineligible one can only be refused with a code among its blocking reasons. No promise,
        date or window is stored, and the refusal stays readable on the parcel's history.

        Args:
            request_reference: DCR reference of the pending request to refuse.
            refusal_reason_code: A catalog refusal code that applies to the current evidence.
            decision_note: Free-text explanation given to the recipient; required.

        Returns:
            The refused record with `decision` carrying the frozen evidence, the refusal code and
            note, and null confirmed date, window and address.
        """
        req = self.config.change_requests.get(request_reference) if isinstance(request_reference, str) else None
        if req is None:
            return err(
                "unknown_request_reference",
                "No change request exists with that reference.",
                "request_reference",
            )
        if req.status != "pending":
            return err(
                "request_not_pending",
                "Only a pending request can be refused.",
                "request_reference",
            )
        if not isinstance(refusal_reason_code, str) or refusal_reason_code not in REFUSAL_CODES:
            return err(
                "unknown_reason_code",
                "refusal_reason_code is not in the refusal reason catalog.",
                "refusal_reason_code",
            )
        if not isinstance(decision_note, str) or not decision_note.strip():
            return err("invalid_decision_note", "A decision note is required.", "decision_note")
        ship = self.config.shipments.get(req.tracking_number)
        if ship is None:
            return err(
                "unknown_tracking_number",
                "No tracking read has been recorded for this tracking number.",
                "tracking_number",
            )

        ev = self._evaluation(ship, req)
        applicable = list(ev["eligibility_codes"]) + list(ev["date_codes"])
        if refusal_reason_code not in applicable:
            if not applicable:
                detail = "the request is currently eligible and verified"
            else:
                detail = "the applying reasons are " + ", ".join(applicable)
            return err(
                "reason_code_contradicts_evidence",
                f"{refusal_reason_code} does not apply at this instant: {detail}.",
                "refusal_reason_code",
            )

        frozen = self._frozen_decision(ship, decision_note)
        req.decision = Decision(
            outcome="refused",
            status_at_decision=frozen["status_at_decision"],
            expected_date_at_decision=frozen["expected_date_at_decision"],
            first_attempt_at_decision=frozen["first_attempt_at_decision"],
            out_for_delivery_at_decision=frozen["out_for_delivery_at_decision"],
            delivery_area_check=ev["area"],
            confirmed_local_date=None,
            confirmed_window_code=None,
            confirmed_window_start_local=None,
            confirmed_window_end_local=None,
            confirmed_address=None,
            refusal_reason_code=refusal_reason_code,
            decision_note=decision_note,
            decided_at_local=frozen["decided_at_local"],
        )
        req.status = "refused"
        req.verification_result = ev["verification"]
        req.updated_at_local = req.decision.decided_at_local
        self.config.change_requests[req.request_reference] = req
        return _request_public(req)

    @tool
    def correct_decision(
        self,
        request_reference: str,
        correction_reason_code: Literal[
            "mis_keyed_date", "mis_keyed_window", "mis_keyed_reason_code", "requester_details_wrong"
        ],
        confirmed_local_date: Optional[str] = None,
        confirmed_window_code: Optional[str] = None,
        refusal_reason_code: Optional[str] = None,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Corrects a transcription error on a decided request without changing its outcome.

        A confirmed promise may have its date or window re-keyed, and a refusal its reason code;
        the corrected date is re-checked against the service calendar, the expectation frozen at
        decision and the horizon counted from that decision date. No parameter can turn a refusal
        into a confirmation or the reverse. Frozen evidence is left untouched and the previous
        values stay readable as a revision.

        Args:
            request_reference: DCR reference of the confirmed or refused request.
            correction_reason_code: mis_keyed_date, mis_keyed_window, mis_keyed_reason_code or
                requester_details_wrong, and it must suit the supplied field.
            confirmed_local_date: Corrected promise date YYYY-MM-DD for a confirmed request.
            confirmed_window_code: Corrected promise window code for a confirmed request.
            refusal_reason_code: Corrected refusal reason code for a refused request.
            decision_note: Corrected decision note.

        Returns:
            The updated record with the amended `decision`, the incremented `revision` and the
            appended `revisions` entry carrying the previous values.
        """
        req = self.config.change_requests.get(request_reference) if isinstance(request_reference, str) else None
        if req is None:
            return err(
                "unknown_request_reference",
                "No change request exists with that reference.",
                "request_reference",
            )
        if req.status not in ("confirmed", "refused"):
            if req.status == "pending":
                return err(
                    "not_decided",
                    "This request is still pending; correct it with correct_change_request.",
                    "request_reference",
                )
            return err(
                "not_decided",
                "Only a confirmed or refused request can have its decision corrected.",
                "request_reference",
            )
        if not isinstance(correction_reason_code, str) or correction_reason_code not in DECIDED_CORRECTION_CODES:
            return err(
                "unknown_correction_reason_code",
                "correction_reason_code must be mis_keyed_date, mis_keyed_window, mis_keyed_reason_code or requester_details_wrong.",
                "correction_reason_code",
            )
        if (
            confirmed_local_date is None
            and confirmed_window_code is None
            and refusal_reason_code is None
            and decision_note is None
        ):
            return err(
                "no_changes_supplied",
                "Supply at least one decision field to correct.",
                "request_reference",
            )

        dec = req.decision
        ship = self.config.shipments.get(req.tracking_number)
        if ship is None:
            return err(
                "unknown_tracking_number",
                "No tracking read has been recorded for this tracking number.",
                "tracking_number",
            )

        updates: Dict[str, Optional[str]] = {}
        if dec.outcome == "confirmed":
            if refusal_reason_code is not None:
                return err(
                    "outcome_immutable",
                    "A confirmed promise has no refusal reason code; the outcome cannot be changed.",
                    "refusal_reason_code",
                )
            if confirmed_local_date is not None:
                try:
                    new_date = _parse_date(confirmed_local_date, "confirmed_local_date")
                except ValueError as exc:
                    return err("invalid_confirmed_local_date", str(exc), "confirmed_local_date")
                decision_day = datetime.fromisoformat(dec.decided_at_local).date()
                baseline = decision_day
                if dec.expected_date_at_decision is not None:
                    baseline = max(baseline, date.fromisoformat(dec.expected_date_at_decision))
                if new_date < baseline:
                    return err(
                        "requested_date_before_expected",
                        "The corrected date is earlier than the expectation recorded at the decision.",
                        "confirmed_local_date",
                    )
                horizon = _policy_map()[ship.service_code]["reschedule_horizon_days"]
                if (new_date - decision_day).days > horizon:
                    return err(
                        "beyond_reschedule_horizon",
                        "The corrected date is beyond this service's reschedule horizon from the decision date.",
                        "confirmed_local_date",
                    )
                if not _is_service_day(new_date, ship.service_code):
                    return err(
                        "requested_date_not_service_day",
                        "The corrected date is not a service day for this service.",
                        "confirmed_local_date",
                    )
                updates["confirmed_local_date"] = new_date.isoformat()
            if confirmed_window_code is not None:
                if not isinstance(confirmed_window_code, str) or not self._window_ok(ship, confirmed_window_code):
                    return err(
                        "window_not_offered",
                        "The corrected window code does not exist or does not apply to this service.",
                        "confirmed_window_code",
                    )
                window = _window_map()[confirmed_window_code]
                updates["confirmed_window_code"] = confirmed_window_code
                updates["confirmed_window_start_local"] = window["start_local_time"]
                updates["confirmed_window_end_local"] = window["end_local_time"]
        else:
            if confirmed_local_date is not None or confirmed_window_code is not None:
                return err(
                    "outcome_immutable",
                    "A refused request has no confirmed date or window; the outcome cannot be changed.",
                    "confirmed_local_date" if confirmed_local_date is not None else "confirmed_window_code",
                )
            if refusal_reason_code is not None:
                if not isinstance(refusal_reason_code, str) or refusal_reason_code not in REFUSAL_CODES:
                    return err(
                        "unknown_reason_code",
                        "refusal_reason_code is not in the refusal reason catalog.",
                        "refusal_reason_code",
                    )
                updates["refusal_reason_code"] = refusal_reason_code
        if decision_note is not None:
            if not isinstance(decision_note, str) or not decision_note.strip():
                return err("invalid_decision_note", "decision_note must be a non-empty string.", "decision_note")
            updates["decision_note"] = decision_note

        suit: Dict[str, List[str]] = {
            "confirmed_local_date": ["mis_keyed_date"],
            "confirmed_window_code": ["mis_keyed_window"],
            "confirmed_window_start_local": ["mis_keyed_window"],
            "confirmed_window_end_local": ["mis_keyed_window"],
            "refusal_reason_code": ["mis_keyed_reason_code"],
            "decision_note": [
                "mis_keyed_date",
                "mis_keyed_window",
                "mis_keyed_reason_code",
                "requester_details_wrong",
            ],
        }
        if not any(correction_reason_code in suit[f] for f in updates):
            return err(
                "unknown_correction_reason_code",
                f"{correction_reason_code} does not suit the supplied fields ({', '.join(sorted(updates))}).",
                "correction_reason_code",
            )

        previous: Dict[str, Union[str, None, Dict[str, str]]] = {f: getattr(dec, f) for f in updates}
        for field, value in updates.items():
            setattr(dec, field, value)
        req.decision = dec
        now_local = _local_str(_now_utc(self.config))
        req.revision += 1
        req.revisions.append(
            Revision(
                revision=req.revision,
                correction_reason_code=correction_reason_code,
                changed_fields=sorted(updates),
                previous_values=previous,
                changed_at_local=now_local,
            )
        )
        req.updated_at_local = now_local
        self.config.change_requests[req.request_reference] = req
        return _request_public(req)

    @tool
    def withdraw_confirmation(self, request_reference: str, withdrawal_note: str) -> dict:
        """Releases a confirmed promise the recipient no longer wants, keeping the record.

        The parcel's carrier expectation governs again afterwards. The frozen decision values stay
        on the record for audit and the record is never deleted; a pending request is cancelled
        instead, and an already withdrawn or superseded record is final.

        Args:
            request_reference: DCR reference of the confirmed request to withdraw.
            withdrawal_note: Why the promise is released, e.g. the parcel was delivered before
                the promised date.

        Returns:
            The withdrawn record with status withdrawn, `withdrawn_at_local`, the note and the
            unchanged frozen `decision`.
        """
        req = self.config.change_requests.get(request_reference) if isinstance(request_reference, str) else None
        if req is None:
            return err(
                "unknown_request_reference",
                "No change request exists with that reference.",
                "request_reference",
            )
        if req.status != "confirmed":
            return err(
                "request_not_confirmed",
                "Only a confirmed promise can be withdrawn.",
                "request_reference",
            )
        if not isinstance(withdrawal_note, str) or not withdrawal_note.strip():
            return err("invalid_withdrawal_note", "A withdrawal note is required.", "withdrawal_note")
        now_local = _local_str(_now_utc(self.config))
        req.status = "withdrawn"
        req.withdrawn_at_local = now_local
        req.withdrawal_note = withdrawal_note
        req.updated_at_local = now_local
        self.config.change_requests[req.request_reference] = req
        return _request_public(req)

    @tool
    def get_change_request(self, request_reference: str) -> dict:
        """Reads one change request in full, including its frozen decision and revision history.

        Pure read; the frozen decision object is returned unchanged by any later tracking read.

        Args:
            request_reference: DCR reference issued by create_change_request.

        Returns:
            Every stored field of the case: requester and verification facts, requested date,
            window and address, status, `decision`, supersession links, `revisions` oldest first,
            and the cancellation and withdrawal details.
        """
        req = self.config.change_requests.get(request_reference) if isinstance(request_reference, str) else None
        if req is None:
            return err(
                "unknown_request_reference",
                "No change request exists with that reference.",
                "request_reference",
            )
        return _request_public(req)

    @tool
    def list_change_requests(
        self,
        tracking_number: Optional[str] = None,
        status: Optional[
            Literal["pending", "confirmed", "refused", "cancelled", "withdrawn", "superseded"]
        ] = None,
        change_type: Optional[Literal["reschedule_delivery", "address_change"]] = None,
        decision_date_from: Optional[str] = None,
        decision_date_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists change cases, including refused, cancelled, withdrawn and superseded ones.

        Pure read; filters combine with AND and omitted filters match everything. Requests never
        decided are excluded when either decision-date filter is given.

        Args:
            tracking_number: Restrict to one parcel's cases.
            status: pending, confirmed, refused, cancelled, withdrawn or superseded.
            change_type: reschedule_delivery or address_change.
            decision_date_from: Earliest decision local date YYYY-MM-DD, inclusive.
            decision_date_to: Latest decision local date YYYY-MM-DD, inclusive.
            page: One-based page number, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            `change_requests` ordered by creation newest first, each with its reference, tracking
            number, change type, status, requested facts, outcome, frozen date or refusal code and
            supersession link, plus `page`, `page_size` and `total`.
        """
        if status is not None and (not isinstance(status, str) or status not in REQUEST_STATUSES):
            return err("invalid_status", "Unknown status filter.", "status")
        if change_type is not None and (not isinstance(change_type, str) or change_type not in CHANGE_TYPES):
            return err("invalid_change_type", "Unknown change_type filter.", "change_type")
        parsed: Dict[str, Optional[date]] = {}
        for field, value in (("from", decision_date_from), ("to", decision_date_to)):
            if value is None:
                parsed[field] = None
                continue
            try:
                parsed[field] = _parse_date(value, f"decision_date_{field}")
            except ValueError as exc:
                return err("invalid_date", str(exc), f"decision_date_{field}")
        if parsed["from"] is not None and parsed["to"] is not None and parsed["from"] > parsed["to"]:
            return err(
                "invalid_date_range",
                "decision_date_from must not be later than decision_date_to.",
                "decision_date_from",
            )
        if isinstance(page, bool) or not isinstance(page, int):
            return err("invalid_page", "page must be an integer.", "page")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
            return err("invalid_page_size", "page_size must be an integer from 1 to 100.", "page_size")
        if tracking_number is not None and not isinstance(tracking_number, str):
            return err("invalid_tracking_number", "tracking_number must be a string.", "tracking_number")

        rows = []
        for req in self.config.change_requests.values():
            if tracking_number is not None and req.tracking_number != tracking_number:
                continue
            if status is not None and req.status != status:
                continue
            if change_type is not None and req.change_type != change_type:
                continue
            if parsed["from"] is not None or parsed["to"] is not None:
                if req.decision is None:
                    continue
                decided = datetime.fromisoformat(req.decision.decided_at_local).date()
                if parsed["from"] is not None and decided < parsed["from"]:
                    continue
                if parsed["to"] is not None and decided > parsed["to"]:
                    continue
            rows.append(req)

        rows.sort(key=lambda r: (r.created_at_local, r.request_reference), reverse=True)
        total = len(rows)
        start = (page - 1) * page_size
        page_rows = rows[start:start + page_size] if start >= 0 else []
        return {
            "change_requests": [
                {
                    "request_reference": r.request_reference,
                    "tracking_number": r.tracking_number,
                    "change_type": r.change_type,
                    "status": r.status,
                    "requested_local_date": r.requested_local_date,
                    "requested_window_code": r.requested_window_code,
                    "verification_result": r.verification_result,
                    "outcome": None if r.decision is None else r.decision.outcome,
                    "refusal_reason_code": None if r.decision is None else r.decision.refusal_reason_code,
                    "confirmed_local_date": None if r.decision is None else r.decision.confirmed_local_date,
                    "confirmed_window_code": None if r.decision is None else r.decision.confirmed_window_code,
                    "decided_at_local": None if r.decision is None else r.decision.decided_at_local,
                    "superseded_by_request_reference": r.superseded_by_request_reference,
                    "created_at_local": r.created_at_local,
                }
                for r in page_rows
            ],
            "page": page,
            "page_size": page_size,
            "total": total,
        }


TOOL_CLASS = DeliveryDesk
