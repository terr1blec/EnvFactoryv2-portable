"""ReturnsDesk - the Hollis Street parcel shop's returns counter (Linden Hill, Dayton, Ohio)."""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # zoneinfo ships with modern Python; the fallback keeps the module importable.
    from zoneinfo import ZoneInfo

    _NY_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY_ZONE = None


CONDITION_CODES: Dict[str, bool] = {
    "unopened": True,
    "opened_intact": True,
    "transit_damage": True,
    "damage_not_transit": False,
    "wrong_item": False,
    "missing_parts": False,
}
PACKAGE_CONDITION_CODES: List[str] = [
    "sealed_intact",
    "opened_intact",
    "crushed",
    "torn",
    "wet_damaged",
]
REFUSAL_REASON_CODES: List[str] = [
    "goods_mismatch",
    "item_not_authorised",
    "quantity_exceeds_authorised",
    "goods_incomplete",
    "damage_not_transit",
    "packaging_intact",
    "condition_unverifiable",
]
CONFIRMATION_REASON_CODES: List[str] = [
    "transit_damage",
    "damage_not_transit",
    "condition_verified",
]
CORRECTION_REASON_CODES: List[str] = [
    "mis_keyed_condition",
    "mis_keyed_quantity",
    "mis_keyed_deadline",
    "mis_keyed_authorised_amount",
    "wrong_received_date",
    "wrong_authorisation_cited",
    "item_description_typo",
    "peer_evidence_updated",
]
VOID_REASON_CODES: List[str] = [
    "recorded_against_wrong_case",
    "duplicate_line",
    "confirmed_in_error",
    "authorisation_later_withdrawn",
]
LINE_VOID_REASON_CODES: List[str] = ["recorded_against_wrong_case", "duplicate_line"]
CASE_VOID_REASON_CODES: List[str] = [
    "recorded_against_wrong_case",
    "confirmed_in_error",
    "authorisation_later_withdrawn",
]
CONFIRMATION_VOID_REASON_CODES: List[str] = [
    "confirmed_in_error",
    "authorisation_later_withdrawn",
]
REOPEN_REASON_CODES: List[str] = [
    "confirmed_in_error",
    "refused_in_error",
    "authorisation_reissued",
    "evidence_corrected",
]
RETURNED_BY_RELATIONSHIPS: List[str] = [
    "recipient",
    "household_member",
    "authorised_representative",
]
PEER_STATUSES: List[str] = ["active", "withdrawn", "superseded"]
STANDINGS: List[str] = [
    "live",
    "expired",
    "not_yet_effective",
    "withdrawn",
    "superseded",
]
CASE_STATUSES: List[str] = ["open", "confirmed", "refused", "void"]
COUNTER_POLICY: Dict[str, Union[str, bool, List[str]]] = {
    "counter_open_local": "09:00",
    "counter_close_local": "18:00",
    "service_days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
    "deadline_inclusive": True,
    "all_authorised_items_required": True,
    "partial_returns_confirmable": False,
    "currency": "USD",
    "time_zone": "America/New_York",
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the counter's refusal envelope."""
    err: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"success": False, "error": err}


def _is_text(value: object) -> bool:
    return isinstance(value, str)


def _is_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def _ny_offset_hours(moment: datetime) -> int:
    start = _nth_sunday(moment.year, 3, 2)
    end = _nth_sunday(moment.year, 11, 1)
    start_utc = datetime(start.year, start.month, start.day, 7, 0, tzinfo=timezone.utc)
    end_utc = datetime(end.year, end.month, end.day, 6, 0, tzinfo=timezone.utc)
    if start_utc <= moment < end_utc:
        return -4
    return -5


def _to_local(moment: datetime) -> datetime:
    if _NY_ZONE is not None:
        return moment.astimezone(_NY_ZONE)
    return moment.astimezone(timezone(timedelta(hours=_ny_offset_hours(moment))))


def _parse_local_date(value: object) -> Optional[date]:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_hhmm(value: object) -> Optional[tuple]:
    if not isinstance(value, str):
        return None
    match = _TIME_RE.match(value)
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)))


def _normalise_text(value: str) -> str:
    return " ".join(value.strip().lower().split())


class AuthorisedItem(BaseModel):
    description: str = Field(description="Item description covered by the authorisation.")
    quantity: int = Field(ge=1, description="Authorised whole quantity for this item.")


class ReturnAuthorisationRecord(BaseModel):
    return_authorisation_reference: str = Field(description="Peer-issued opaque authorisation reference.")
    claim_reference: str = Field(description="ClaimsDesk claim reference the authorisation was issued under.")
    shipment_reference: str = Field(description="ParcelCounter shop shipment reference.")
    tracking_number: str = Field(description="Carrier tracking number from the label.")
    order_reference: str = Field(description="Seller order reference, e.g. FC-2291.")
    seller_name: str = Field(description="Seller named on the authorisation.")
    service_code: str = Field(description="Carrier service code of the labelled shipment.")
    declared_contents: str = Field(description="Contents declared on the label.")
    authorised_items: List[AuthorisedItem] = Field(description="Items and quantities the authorisation covers.")
    authorised_amount_usd: float = Field(ge=0, description="Cited USD amount; never recomputed here.")
    issued_local_date: str = Field(description="Local date the peer issued the authorisation.")
    deadline_local_date: str = Field(description="Inclusive local deadline date.")
    peer_status: Literal["active", "withdrawn", "superseded"] = Field(description="Peer's own status label.")
    delivered_local_date: Optional[str] = Field(default=None, description="Mirrored delivered local date.")
    delivered_local_time: Optional[str] = Field(default=None, description="Mirrored delivered local HH:MM.")
    delivered_recipient_name: Optional[str] = Field(default=None, description="Mirrored delivered recipient name.")
    recorded_at_utc: str = Field(description="UTC instant the mirror was recorded or last corrected.")
    revision: int = Field(default=1, ge=1, description="Mirror revision, starting at 1.")


class AuthorisationRevision(BaseModel):
    revision_key: str = Field(description="Key of this snapshot, <reference>#<revision>.")
    return_authorisation_reference: str = Field(description="Authorisation this snapshot belongs to.")
    revision: int = Field(ge=1, description="Revision number of this snapshot.")
    claim_reference: str = Field(description="Claim reference at this revision.")
    shipment_reference: str = Field(description="Shop shipment reference at this revision.")
    tracking_number: str = Field(description="Tracking number at this revision.")
    order_reference: str = Field(description="Order reference at this revision.")
    seller_name: str = Field(description="Seller name at this revision.")
    service_code: str = Field(description="Service code at this revision.")
    declared_contents: str = Field(description="Declared contents at this revision.")
    authorised_items: List[AuthorisedItem] = Field(description="Authorised items at this revision.")
    authorised_amount_usd: float = Field(ge=0, description="Cited USD amount at this revision.")
    issued_local_date: str = Field(description="Issue local date at this revision.")
    deadline_local_date: str = Field(description="Deadline local date at this revision.")
    peer_status: str = Field(description="Peer status at this revision.")
    delivered_local_date: Optional[str] = Field(default=None, description="Delivered date at this revision.")
    delivered_local_time: Optional[str] = Field(default=None, description="Delivered time at this revision.")
    delivered_recipient_name: Optional[str] = Field(default=None, description="Delivered recipient at this revision.")
    recorded_at_utc: str = Field(description="UTC instant this revision was recorded.")
    correction_reason_code: Optional[str] = Field(default=None, description="Correction reason for this revision.")


class ReturnCase(BaseModel):
    return_case_reference: str = Field(description="Case reference RC-YYYY-NNNN issued here.")
    return_authorisation_reference: str = Field(description="Authorisation the case was opened against.")
    shipment_reference: str = Field(description="Shop shipment reference copied from the authorisation.")
    order_reference: str = Field(description="Seller order reference copied from the authorisation.")
    recipient_name: str = Field(description="Delivery recipient name recorded at the counter.")
    returned_by_name: str = Field(description="Name of the person who brought the parcel back.")
    returned_by_relationship: Literal["recipient", "household_member", "authorised_representative"] = Field(
        description="How the returner relates to the recipient."
    )
    received_local_date: str = Field(description="Local receipt date; the authorisation gate instant.")
    received_local_time: str = Field(description="Local receipt time HH:MM within counter hours.")
    package_condition_code: Literal["sealed_intact", "opened_intact", "crushed", "torn", "wet_damaged"] = Field(
        description="Package condition recorded at intake."
    )
    intake_note: Optional[str] = Field(default=None, description="Optional clerk note from intake.")
    status: Literal["open", "confirmed", "refused", "void"] = Field(default="open", description="Case status.")
    void_reason_code: Optional[str] = Field(default=None, description="Closed void reason when void.")
    void_note: Optional[str] = Field(default=None, description="Optional clerk explanation of the void.")
    reopen_reason_code: Optional[str] = Field(default=None, description="Closed reason of the last reopen.")
    reopen_note: Optional[str] = Field(default=None, description="Optional clerk explanation of the last reopen.")
    revision: int = Field(default=1, ge=1, description="Header revision, starting at 1.")
    created_at_utc: str = Field(description="UTC instant the case was opened.")
    updated_at_utc: str = Field(description="UTC instant of the last header or status change.")


class CaseHeaderRevision(BaseModel):
    revision_key: str = Field(description="Key of this snapshot, <case>#<revision>.")
    return_case_reference: str = Field(description="Case this snapshot belongs to.")
    revision: int = Field(ge=1, description="Revision number of this snapshot.")
    received_local_date: str = Field(description="Receipt local date at this revision.")
    received_local_time: str = Field(description="Receipt local time at this revision.")
    returned_by_name: str = Field(description="Returner name at this revision.")
    returned_by_relationship: str = Field(description="Returner relationship at this revision.")
    package_condition_code: str = Field(description="Package condition at this revision.")
    intake_note: Optional[str] = Field(default=None, description="Intake note at this revision.")
    status: str = Field(description="Case status at this revision.")
    correction_reason_code: Optional[str] = Field(default=None, description="Correction reason for this revision.")
    recorded_at_utc: str = Field(description="UTC instant this revision was recorded.")


class ReturnLine(BaseModel):
    return_line_reference: str = Field(description="Line reference RL-YYYY-NNNN issued here.")
    return_case_reference: str = Field(description="Case the line belongs to.")
    item_description: str = Field(description="What came back, as typed by the clerk.")
    quantity_received: int = Field(ge=1, description="Whole units received on this line.")
    condition_code: Literal[
        "unopened",
        "opened_intact",
        "transit_damage",
        "damage_not_transit",
        "wrong_item",
        "missing_parts",
    ] = Field(description="Governed condition code recorded for the line.")
    condition_note: Optional[str] = Field(default=None, description="Optional clerk note on the condition.")
    matches_authorised_item: bool = Field(description="Derived authorised-item match flag.")
    void: bool = Field(default=False, description="True once the line is retired.")
    void_reason_code: Optional[str] = Field(default=None, description="Closed void reason when void.")
    revision: int = Field(default=1, ge=1, description="Line revision, starting at 1.")


class LineRevision(BaseModel):
    revision_key: str = Field(description="Key of this snapshot, <line>#<revision>.")
    return_line_reference: str = Field(description="Line this snapshot belongs to.")
    revision: int = Field(ge=1, description="Revision number of this snapshot.")
    item_description: str = Field(description="Item description at this revision.")
    quantity_received: int = Field(ge=1, description="Quantity at this revision.")
    condition_code: str = Field(description="Condition code at this revision.")
    condition_note: Optional[str] = Field(default=None, description="Condition note at this revision.")
    correction_reason_code: Optional[str] = Field(default=None, description="Correction reason for this revision.")
    recorded_at_utc: str = Field(description="UTC instant this revision was recorded.")


class ReturnDecision(BaseModel):
    decision_key: str = Field(description="Key of this decision, <case>#<version>.")
    return_case_reference: str = Field(description="Case the decision belongs to.")
    decision_version: int = Field(ge=1, description="1-based decision version within the case.")
    outcome: Literal["confirmed", "refused"] = Field(description="Decision outcome.")
    reason_code: str = Field(description="Closed reason code recorded with the decision.")
    decision_note: Optional[str] = Field(default=None, description="Optional clerk explanation.")
    decided_local_date: str = Field(description="Local date of the decision.")
    decided_at_utc: str = Field(description="UTC instant of the decision.")
    cited_line_refs: List[str] = Field(description="Live line references the decision was based on.")
    confirmed_return_reference: Optional[str] = Field(default=None, description="Confirmed return reference, if confirmed.")


class ConfirmedItem(BaseModel):
    item_description: str = Field(description="Item description captured at confirmation.")
    quantity: int = Field(ge=1, description="Quantity captured at confirmation.")
    condition_code: str = Field(description="Condition code captured at confirmation.")


class ConfirmedReturn(BaseModel):
    confirmed_return_reference: str = Field(description="Confirmed return reference CR-YYYY-NNNN issued here.")
    return_case_reference: str = Field(description="Case that produced the confirmation.")
    return_authorisation_reference: str = Field(description="Authorisation the case was opened against.")
    shipment_reference: str = Field(description="Shop shipment reference.")
    order_reference: str = Field(description="Seller order reference, e.g. FC-2291.")
    confirmed_local_date: str = Field(description="Local date the return was confirmed.")
    confirmed_at_utc: str = Field(description="UTC instant the confirmation was issued.")
    confirmed_items: List[ConfirmedItem] = Field(description="Live lines snapshotted at confirmation.")
    authorised_amount_usd: float = Field(ge=0, description="USD amount cited from the authorisation.")
    status: Literal["live", "void"] = Field(default="live", description="Live or void standing.")
    void_reason_code: Optional[str] = Field(default=None, description="Closed void reason when void.")
    void_note: Optional[str] = Field(default=None, description="Optional clerk explanation of the void.")
    voided_at_utc: Optional[str] = Field(default=None, description="UTC instant of the void.")


class ReturnEvent(BaseModel):
    event_id: str = Field(description="Opaque sequential event identifier EV-NNNNNN.")
    event_type: str = Field(description="What happened at the counter.")
    subject_type: Literal["return_authorisation", "return_case", "confirmed_return"] = Field(
        description="Kind of record the event concerns."
    )
    subject_reference: str = Field(description="Reference of the record the event concerns.")
    occurred_at_utc: str = Field(description="UTC instant the event was appended.")
    detail: str = Field(description="Short human-readable summary of the change.")
    return_case_reference: Optional[str] = Field(default=None, description="Case reached from this event.")
    return_authorisation_reference: Optional[str] = Field(default=None, description="Authorisation reached from this event.")
    confirmed_return_reference: Optional[str] = Field(default=None, description="Confirmed return reached from this event.")


class MainModel(BaseModel):
    """Complete ReturnsDesk state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current UTC instant.")
    authorisations: Dict[str, ReturnAuthorisationRecord] = Field(default_factory=dict)
    authorisation_revisions: Dict[str, AuthorisationRevision] = Field(default_factory=dict)
    cases: Dict[str, ReturnCase] = Field(default_factory=dict)
    case_revisions: Dict[str, CaseHeaderRevision] = Field(default_factory=dict)
    lines: Dict[str, ReturnLine] = Field(default_factory=dict)
    line_revisions: Dict[str, LineRevision] = Field(default_factory=dict)
    decisions: Dict[str, ReturnDecision] = Field(default_factory=dict)
    confirmed_returns: Dict[str, ConfirmedReturn] = Field(default_factory=dict)
    events: Dict[str, ReturnEvent] = Field(default_factory=dict)
    case_seq: int = Field(default=0, ge=0, description="Issued case reference counter.")
    line_seq: int = Field(default=0, ge=0, description="Issued line reference counter.")
    confirmed_seq: int = Field(default=0, ge=0, description="Issued confirmed return reference counter.")
    event_seq: int = Field(default=0, ge=0, description="Issued event identifier counter.")


DATABASE_SCHEMA = [
    AuthorisedItem,
    ReturnAuthorisationRecord,
    AuthorisationRevision,
    ReturnCase,
    CaseHeaderRevision,
    ReturnLine,
    LineRevision,
    ReturnDecision,
    ConfirmedItem,
    ConfirmedReturn,
    ReturnEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed/Advance edits (nothing is authorable here)."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode {mode!r}; use 'seed' or 'advance'.")
    cases = after.get("cases", {}) or {}
    authorisations = after.get("authorisations", {}) or {}
    confirmed = after.get("confirmed_returns", {}) or {}
    lines = after.get("lines", {}) or {}
    for ref, case in cases.items():
        auth_ref = case.get("return_authorisation_reference")
        if auth_ref not in authorisations:
            raise ValueError(
                f"Case {ref} cites return_authorisation_reference {auth_ref!r}, which is not mirrored; "
                "mirror the authorisation first."
            )
    for ref, line in lines.items():
        case_ref = line.get("return_case_reference")
        if case_ref not in cases:
            raise ValueError(
                f"Line {ref} cites return_case_reference {case_ref!r}, which does not exist; "
                "open the case first."
            )
    for ref, record in confirmed.items():
        case_ref = record.get("return_case_reference")
        if case_ref not in cases:
            raise ValueError(
                f"Confirmed return {ref} cites return_case_reference {case_ref!r}, which does not exist."
            )
        auth_ref = record.get("return_authorisation_reference")
        if auth_ref not in authorisations:
            raise ValueError(
                f"Confirmed return {ref} cites return_authorisation_reference {auth_ref!r}, "
                "which is not mirrored."
            )


class ReturnsDesk:
    """Hollis Street parcel shop returns counter."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- clock
    def _now_utc(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return _format_utc(self._now_utc())

    def _today_local(self) -> date:
        return _to_local(self._now_utc()).date()

    def _now_local_hhmm(self) -> str:
        return _to_local(self._now_utc()).strftime("%H:%M")

    # ------------------------------------------------------------ reference
    def _standing(self, auth: ReturnAuthorisationRecord, as_of: date) -> str:
        if auth.peer_status == "withdrawn":
            return "withdrawn"
        if auth.peer_status == "superseded":
            return "superseded"
        issued = _parse_local_date(auth.issued_local_date)
        deadline = _parse_local_date(auth.deadline_local_date)
        if issued is None or deadline is None:
            return "withdrawn"
        if as_of < issued:
            return "not_yet_effective"
        if as_of > deadline:
            return "expired"
        return "live"

    def _match_item(self, description: str, items: List[AuthorisedItem]) -> Optional[AuthorisedItem]:
        norm = _normalise_text(description)
        for item in items:
            target = _normalise_text(item.description)
            if not target:
                continue
            if norm == target or target in norm:
                return item
        return None

    def _line_coverage(self, lines: List[ReturnLine], items: List[AuthorisedItem]) -> dict:
        received = [0] * len(items)
        unauthorised: List[str] = []
        for line in lines:
            index = None
            norm = _normalise_text(line.item_description)
            for position, item in enumerate(items):
                target = _normalise_text(item.description)
                if target and (norm == target or target in norm):
                    index = position
                    break
            if index is None:
                unauthorised.append(line.return_line_reference)
                continue
            received[index] += line.quantity_received
        over = [items[i].description for i in range(len(items)) if received[i] > items[i].quantity]
        incomplete = [items[i].description for i in range(len(items)) if received[i] < items[i].quantity]
        return {
            "received": received,
            "unauthorised": unauthorised,
            "over": over,
            "incomplete": incomplete,
        }

    # ------------------------------------------------------------- lookups
    def _all_cases(self) -> List[ReturnCase]:
        return [self.config.cases[ref] for ref in sorted(self.config.cases)]

    def _cases_for_authorisation(self, auth_ref: str) -> List[ReturnCase]:
        return [case for case in self._all_cases() if case.return_authorisation_reference == auth_ref]

    def _blocking_case(self, auth_ref: str) -> Optional[ReturnCase]:
        for case in self._cases_for_authorisation(auth_ref):
            if case.status == "open":
                return case
            if case.status == "confirmed" and self._live_confirmation_for_case(case.return_case_reference) is not None:
                return case
        return None

    def _live_confirmation_for_case(self, case_ref: str) -> Optional[ConfirmedReturn]:
        for ref in sorted(self.config.confirmed_returns):
            record = self.config.confirmed_returns[ref]
            if record.return_case_reference == case_ref and record.status == "live":
                return record
        return None

    def _latest_confirmation_for_case(self, case_ref: str) -> Optional[ConfirmedReturn]:
        found = None
        for ref in sorted(self.config.confirmed_returns):
            record = self.config.confirmed_returns[ref]
            if record.return_case_reference == case_ref:
                found = record
        return found

    def _lines_for_case(self, case_ref: str) -> List[ReturnLine]:
        return [
            self.config.lines[ref]
            for ref in sorted(self.config.lines)
            if self.config.lines[ref].return_case_reference == case_ref
        ]

    def _live_lines_for_case(self, case_ref: str) -> List[ReturnLine]:
        return [line for line in self._lines_for_case(case_ref) if not line.void]

    def _decisions_for_case(self, case_ref: str) -> List[ReturnDecision]:
        found = [
            self.config.decisions[ref]
            for ref in sorted(self.config.decisions)
            if self.config.decisions[ref].return_case_reference == case_ref
        ]
        return sorted(found, key=lambda item: item.decision_version)

    # ------------------------------------------------------------- issuing
    def _alloc(self, counter_name: str, collection: dict, template: str) -> str:
        year = self._today_local().year
        number = getattr(self.config, counter_name)
        while True:
            number += 1
            candidate = template.format(year=year, number=number)
            if candidate not in collection:
                break
        setattr(self.config, counter_name, number)
        return candidate

    def _append_event(
        self,
        event_type: str,
        subject_type: str,
        subject_reference: str,
        detail: str,
        case_ref: Optional[str] = None,
        auth_ref: Optional[str] = None,
        confirmed_ref: Optional[str] = None,
    ) -> None:
        number = self.config.event_seq
        while True:
            number += 1
            candidate = f"EV-{number:06d}"
            if candidate not in self.config.events:
                break
        self.config.event_seq = number
        self.config.events[candidate] = ReturnEvent(
            event_id=candidate,
            event_type=event_type,
            subject_type=subject_type,
            subject_reference=subject_reference,
            occurred_at_utc=self._now_iso(),
            detail=detail,
            return_case_reference=case_ref,
            return_authorisation_reference=auth_ref,
            confirmed_return_reference=confirmed_ref,
        )

    # ------------------------------------------------------------- payloads
    def _authorisation_payload(self, auth: ReturnAuthorisationRecord, as_of: date) -> dict:
        return {
            "return_authorisation_reference": auth.return_authorisation_reference,
            "claim_reference": auth.claim_reference,
            "shipment_reference": auth.shipment_reference,
            "tracking_number": auth.tracking_number,
            "order_reference": auth.order_reference,
            "seller_name": auth.seller_name,
            "service_code": auth.service_code,
            "declared_contents": auth.declared_contents,
            "authorised_items": [
                {"description": item.description, "quantity": item.quantity} for item in auth.authorised_items
            ],
            "authorised_amount_usd": auth.authorised_amount_usd,
            "issued_local_date": auth.issued_local_date,
            "deadline_local_date": auth.deadline_local_date,
            "deadline_inclusive": True,
            "peer_status": auth.peer_status,
            "standing": self._standing(auth, as_of),
            "as_of_local_date": as_of.isoformat(),
            "delivered_local_date": auth.delivered_local_date,
            "delivered_local_time": auth.delivered_local_time,
            "delivered_recipient_name": auth.delivered_recipient_name,
            "recorded_at_utc": auth.recorded_at_utc,
            "revision": auth.revision,
        }

    def _authorisation_revision_history(self, auth_ref: str) -> List[dict]:
        history = [
            self.config.authorisation_revisions[ref]
            for ref in sorted(self.config.authorisation_revisions)
            if self.config.authorisation_revisions[ref].return_authorisation_reference == auth_ref
        ]
        history.sort(key=lambda item: item.revision)
        return [
            {
                "revision": snap.revision,
                "peer_status": snap.peer_status,
                "issued_local_date": snap.issued_local_date,
                "deadline_local_date": snap.deadline_local_date,
                "authorised_items": [
                    {"description": item.description, "quantity": item.quantity} for item in snap.authorised_items
                ],
                "authorised_amount_usd": snap.authorised_amount_usd,
                "declared_contents": snap.declared_contents,
                "shipment_reference": snap.shipment_reference,
                "tracking_number": snap.tracking_number,
                "order_reference": snap.order_reference,
                "delivered_local_date": snap.delivered_local_date,
                "delivered_local_time": snap.delivered_local_time,
                "delivered_recipient_name": snap.delivered_recipient_name,
                "correction_reason_code": snap.correction_reason_code,
                "recorded_at_utc": snap.recorded_at_utc,
            }
            for snap in history
        ]

    def _case_revision_history(self, case_ref: str) -> List[dict]:
        history = [
            self.config.case_revisions[ref]
            for ref in sorted(self.config.case_revisions)
            if self.config.case_revisions[ref].return_case_reference == case_ref
        ]
        history.sort(key=lambda item: item.revision)
        return [
            {
                "revision": snap.revision,
                "received_local_date": snap.received_local_date,
                "received_local_time": snap.received_local_time,
                "returned_by_name": snap.returned_by_name,
                "returned_by_relationship": snap.returned_by_relationship,
                "package_condition_code": snap.package_condition_code,
                "intake_note": snap.intake_note,
                "status": snap.status,
                "correction_reason_code": snap.correction_reason_code,
                "recorded_at_utc": snap.recorded_at_utc,
            }
            for snap in history
        ]

    def _line_payload(self, line: ReturnLine) -> dict:
        return {
            "return_line_reference": line.return_line_reference,
            "return_case_reference": line.return_case_reference,
            "item_description": line.item_description,
            "quantity_received": line.quantity_received,
            "condition_code": line.condition_code,
            "condition_note": line.condition_note,
            "matches_authorised_item": line.matches_authorised_item,
            "void": line.void,
            "void_reason_code": line.void_reason_code,
            "revision": line.revision,
        }

    def _decision_payload(self, decision: ReturnDecision, current: bool) -> dict:
        return {
            "decision_version": decision.decision_version,
            "outcome": decision.outcome,
            "reason_code": decision.reason_code,
            "decision_note": decision.decision_note,
            "decided_local_date": decision.decided_local_date,
            "decided_at_utc": decision.decided_at_utc,
            "cited_line_refs": list(decision.cited_line_refs),
            "confirmed_return_reference": decision.confirmed_return_reference,
            "current": current,
        }

    def _confirmed_payload(self, record: ConfirmedReturn) -> dict:
        return {
            "confirmed_return_reference": record.confirmed_return_reference,
            "return_case_reference": record.return_case_reference,
            "return_authorisation_reference": record.return_authorisation_reference,
            "shipment_reference": record.shipment_reference,
            "order_reference": record.order_reference,
            "confirmed_local_date": record.confirmed_local_date,
            "confirmed_at_utc": record.confirmed_at_utc,
            "confirmed_items": [
                {
                    "item_description": item.item_description,
                    "quantity": item.quantity,
                    "condition_code": item.condition_code,
                }
                for item in record.confirmed_items
            ],
            "authorised_amount_usd": record.authorised_amount_usd,
            "status": record.status,
            "void_reason_code": record.void_reason_code,
            "void_note": record.void_note,
            "voided_at_utc": record.voided_at_utc,
        }

    def _case_payload(self, case: ReturnCase) -> dict:
        auth = self.config.authorisations.get(case.return_authorisation_reference)
        received = _parse_local_date(case.received_local_date)
        standing = self._standing(auth, received) if auth is not None and received is not None else None
        decisions = self._decisions_for_case(case.return_case_reference)
        current_version = decisions[-1].decision_version if decisions else None
        confirmation = self._latest_confirmation_for_case(case.return_case_reference)
        lines = self._lines_for_case(case.return_case_reference)
        return {
            "return_case_reference": case.return_case_reference,
            "return_authorisation_reference": case.return_authorisation_reference,
            "shipment_reference": case.shipment_reference,
            "order_reference": case.order_reference,
            "recipient_name": case.recipient_name,
            "returned_by_name": case.returned_by_name,
            "returned_by_relationship": case.returned_by_relationship,
            "received_local_date": case.received_local_date,
            "received_local_time": case.received_local_time,
            "package_condition_code": case.package_condition_code,
            "intake_note": case.intake_note,
            "status": case.status,
            "void_reason_code": case.void_reason_code,
            "void_note": case.void_note,
            "reopen_reason_code": case.reopen_reason_code,
            "reopen_note": case.reopen_note,
            "revision": case.revision,
            "created_at_utc": case.created_at_utc,
            "updated_at_utc": case.updated_at_utc,
            "authorisation_standing_at_receipt": standing,
            "revision_history": self._case_revision_history(case.return_case_reference),
            "live_lines": [self._line_payload(line) for line in lines if not line.void],
            "voided_lines": [self._line_payload(line) for line in lines if line.void],
            "decisions": [
                self._decision_payload(decision, decision.decision_version == current_version)
                for decision in decisions
            ],
            "confirmed_return": self._confirmed_payload(confirmation) if confirmation is not None else None,
        }

    # ---------------------------------------------------------------- tools
    @tool
    def get_return_reference_data(self) -> dict:
        """Return the governed code catalogs, counter policy and the local date used as today.

        Returns:
            dict: today_local_date, today_local_time, time_zone, the counter policy, the closed code
            catalogs (each condition code with its returnable flag), and the returned-by relationships.
        """
        return {
            "success": True,
            "today_local_date": self._today_local().isoformat(),
            "today_local_time": self._now_local_hhmm(),
            "time_zone": "America/New_York",
            "policy": {
                "counter_open_local": COUNTER_POLICY["counter_open_local"],
                "counter_close_local": COUNTER_POLICY["counter_close_local"],
                "service_days": list(COUNTER_POLICY["service_days"]),
                "deadline_inclusive": True,
                "all_authorised_items_required": True,
                "partial_returns_confirmable": False,
                "currency": "USD",
            },
            "condition_codes": [
                {"code": code, "returnable": CONDITION_CODES[code]} for code in CONDITION_CODES
            ],
            "package_condition_codes": list(PACKAGE_CONDITION_CODES),
            "refusal_reason_codes": list(REFUSAL_REASON_CODES),
            "confirmation_reason_codes": list(CONFIRMATION_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "reopen_reason_codes": list(REOPEN_REASON_CODES),
            "returned_by_relationships": list(RETURNED_BY_RELATIONSHIPS),
            "authorisation_standings": list(STANDINGS),
            "case_statuses": list(CASE_STATUSES),
        }

    def _validate_authorised_items(self, raw: object) -> Optional[List[AuthorisedItem]]:
        if not isinstance(raw, list) or not raw:
            return None
        items: List[AuthorisedItem] = []
        for entry in raw:
            if not isinstance(entry, dict):
                return None
            description = entry.get("description")
            quantity = entry.get("quantity")
            if not isinstance(description, str) or not description.strip():
                return None
            if not _is_whole(quantity) or quantity < 1:
                return None
            items.append(AuthorisedItem(description=description, quantity=quantity))
        return items

    def _authorisation_snapshot(
        self,
        auth: ReturnAuthorisationRecord,
        reason: Optional[str],
    ) -> AuthorisationRevision:
        return AuthorisationRevision(
            revision_key=f"{auth.return_authorisation_reference}#{auth.revision}",
            return_authorisation_reference=auth.return_authorisation_reference,
            revision=auth.revision,
            claim_reference=auth.claim_reference,
            shipment_reference=auth.shipment_reference,
            tracking_number=auth.tracking_number,
            order_reference=auth.order_reference,
            seller_name=auth.seller_name,
            service_code=auth.service_code,
            declared_contents=auth.declared_contents,
            authorised_items=[item.model_copy() for item in auth.authorised_items],
            authorised_amount_usd=auth.authorised_amount_usd,
            issued_local_date=auth.issued_local_date,
            deadline_local_date=auth.deadline_local_date,
            peer_status=auth.peer_status,
            delivered_local_date=auth.delivered_local_date,
            delivered_local_time=auth.delivered_local_time,
            delivered_recipient_name=auth.delivered_recipient_name,
            recorded_at_utc=auth.recorded_at_utc,
            correction_reason_code=reason,
        )

    @tool
    def record_return_authorisation(
        self,
        return_authorisation_reference: str,
        claim_reference: str,
        shipment_reference: str,
        tracking_number: str,
        order_reference: str,
        seller_name: str,
        service_code: str,
        declared_contents: str,
        authorised_items: List[dict],
        authorised_amount_usd: float,
        issued_local_date: str,
        deadline_local_date: str,
        peer_status: Literal["active", "withdrawn", "superseded"],
        delivered_local_date: Optional[str] = None,
        delivered_local_time: Optional[str] = None,
        delivered_recipient_name: Optional[str] = None,
    ) -> dict:
        """Mirror one ClaimsDesk return authorisation the recipient quotes at the counter.

        Args:
            return_authorisation_reference: Opaque peer authorisation reference; the mirror key.
            claim_reference: ClaimsDesk claim reference the authorisation was issued under.
            shipment_reference: ParcelCounter shop shipment reference from the counter receipt.
            tracking_number: Carrier tracking number from the label (not the shipment reference).
            order_reference: Seller order reference, e.g. FC-2291.
            seller_name: Seller named on the authorisation, e.g. Fernwood Ceramics.
            service_code: Carrier service code on the label, e.g. GROUND.
            declared_contents: Contents declared on the label.
            authorised_items: Items covered, each {description: string, quantity: integer >= 1}.
            authorised_amount_usd: Cited USD amount; copied exactly, never recomputed here.
            issued_local_date: Local issue date YYYY-MM-DD, not later than today.
            deadline_local_date: Inclusive local deadline YYYY-MM-DD, not before the issue date.
            peer_status: Peer label: active, withdrawn or superseded.
            delivered_local_date: Mirrored delivered local date YYYY-MM-DD, or null.
            delivered_local_time: Mirrored delivered local time HH:MM, or null.
            delivered_recipient_name: Name the carrier recorded on delivery, or null.

        Returns:
            dict: the mirrored authorisation with its derived standing_today, or a refusal naming the
            offending field; use the reference with open_return_case next.
        """
        for name, value in (
            ("return_authorisation_reference", return_authorisation_reference),
            ("claim_reference", claim_reference),
            ("shipment_reference", shipment_reference),
            ("tracking_number", tracking_number),
            ("order_reference", order_reference),
            ("seller_name", seller_name),
            ("service_code", service_code),
            ("declared_contents", declared_contents),
        ):
            if not _is_text(value) or not value.strip():
                return _error("invalid_argument", f"{name} must be a non-blank string.", name)
        if not _is_text(peer_status) or peer_status not in PEER_STATUSES:
            return _error(
                "invalid_peer_status",
                "peer_status must be one of active, withdrawn or superseded.",
                "peer_status",
            )
        if return_authorisation_reference in self.config.authorisations:
            return _error(
                "authorisation_already_recorded",
                "This authorisation reference is already mirrored; use correct_return_authorisation to change it.",
                "return_authorisation_reference",
            )
        issued = _parse_local_date(issued_local_date)
        if issued is None:
            return _error("invalid_issued_date", "issued_local_date must be YYYY-MM-DD.", "issued_local_date")
        deadline = _parse_local_date(deadline_local_date)
        if deadline is None:
            return _error(
                "invalid_deadline", "deadline_local_date must be YYYY-MM-DD.", "deadline_local_date"
            )
        if issued > self._today_local():
            return _error(
                "invalid_issued_date",
                f"issued_local_date {issued_local_date} is later than today {self._today_local().isoformat()}.",
                "issued_local_date",
            )
        if deadline < issued:
            return _error(
                "invalid_deadline",
                f"deadline_local_date {deadline_local_date} is earlier than issued_local_date {issued_local_date}.",
                "deadline_local_date",
            )
        items = self._validate_authorised_items(authorised_items)
        if items is None:
            return _error(
                "invalid_authorised_items",
                "authorised_items must be a non-empty list of {description, quantity} with quantity a whole number >= 1.",
                "authorised_items",
            )
        if not _is_number(authorised_amount_usd) or float(authorised_amount_usd) < 0:
            return _error(
                "invalid_authorised_amount",
                "authorised_amount_usd must be a finite number of zero or more.",
                "authorised_amount_usd",
            )
        if delivered_local_date is not None and _parse_local_date(delivered_local_date) is None:
            return _error(
                "invalid_delivered_date",
                "delivered_local_date must be YYYY-MM-DD or null.",
                "delivered_local_date",
            )
        if delivered_local_time is not None and _parse_hhmm(delivered_local_time) is None:
            return _error(
                "invalid_delivered_time",
                "delivered_local_time must be HH:MM (24-hour) or null.",
                "delivered_local_time",
            )
        if delivered_recipient_name is not None and not _is_text(delivered_recipient_name):
            return _error(
                "invalid_delivered_recipient",
                "delivered_recipient_name must be a string or null.",
                "delivered_recipient_name",
            )

        auth = ReturnAuthorisationRecord(
            return_authorisation_reference=return_authorisation_reference,
            claim_reference=claim_reference,
            shipment_reference=shipment_reference,
            tracking_number=tracking_number,
            order_reference=order_reference,
            seller_name=seller_name,
            service_code=service_code,
            declared_contents=declared_contents,
            authorised_items=items,
            authorised_amount_usd=float(authorised_amount_usd),
            issued_local_date=issued_local_date,
            deadline_local_date=deadline_local_date,
            peer_status=peer_status,
            delivered_local_date=delivered_local_date,
            delivered_local_time=delivered_local_time,
            delivered_recipient_name=delivered_recipient_name,
            recorded_at_utc=self._now_iso(),
            revision=1,
        )
        snapshot = self._authorisation_snapshot(auth, None)

        self.config.authorisations[auth.return_authorisation_reference] = auth
        self.config.authorisation_revisions[snapshot.revision_key] = snapshot
        self._append_event(
            "authorisation_recorded",
            "return_authorisation",
            auth.return_authorisation_reference,
            f"Mirrored authorisation {auth.return_authorisation_reference} for order {auth.order_reference} "
            f"with deadline {auth.deadline_local_date}.",
            auth_ref=auth.return_authorisation_reference,
        )
        payload = self._authorisation_payload(auth, self._today_local())
        payload["success"] = True
        payload["standing_today"] = payload.pop("standing")
        payload.pop("as_of_local_date", None)
        payload.pop("deadline_inclusive", None)
        return payload

    @tool
    def correct_return_authorisation(
        self,
        return_authorisation_reference: str,
        correction_reason_code: str,
        peer_status: Optional[Literal["active", "withdrawn", "superseded"]] = None,
        issued_local_date: Optional[str] = None,
        deadline_local_date: Optional[str] = None,
        authorised_items: Optional[List[dict]] = None,
        authorised_amount_usd: Optional[float] = None,
        declared_contents: Optional[str] = None,
        shipment_reference: Optional[str] = None,
        tracking_number: Optional[str] = None,
        order_reference: Optional[str] = None,
        delivered_local_date: Optional[str] = None,
        delivered_local_time: Optional[str] = None,
        delivered_recipient_name: Optional[str] = None,
    ) -> dict:
        """Correct a mirrored authorisation, keeping the earlier revision readable and re-deriving standing.

        Args:
            return_authorisation_reference: Reference of the mirror to correct.
            correction_reason_code: Why the mirror changes; see get_return_reference_data.
            peer_status: New peer label: active, withdrawn or superseded; omit to leave unchanged.
            issued_local_date: Corrected issue date YYYY-MM-DD; omit to leave unchanged.
            deadline_local_date: Corrected inclusive deadline YYYY-MM-DD; omit to leave unchanged.
            authorised_items: Replacement items {description, quantity}; omit to leave unchanged.
            authorised_amount_usd: Corrected cited USD amount; omit to leave unchanged.
            declared_contents: Corrected declared contents; omit to leave unchanged.
            shipment_reference: Corrected shop shipment reference; only while no case exists.
            tracking_number: Corrected carrier tracking number; only while no case exists.
            order_reference: Corrected seller order reference; only while no case exists.
            delivered_local_date: Corrected delivered date YYYY-MM-DD; omit to leave unchanged.
            delivered_local_time: Corrected delivered time HH:MM; omit to leave unchanged.
            delivered_recipient_name: Corrected delivered recipient name; omit to leave unchanged.

        Returns:
            dict: the corrected authorisation with its new derived standing_today, revision and the
            previous revision values, or a refusal naming the offending field.
        """
        if not _is_text(return_authorisation_reference):
            return _error(
                "invalid_argument",
                "return_authorisation_reference must be a string.",
                "return_authorisation_reference",
            )
        auth = self.config.authorisations.get(return_authorisation_reference)
        if auth is None:
            return _error(
                "authorisation_not_found",
                "No mirrored authorisation with that reference.",
                "return_authorisation_reference",
            )
        if not _is_text(correction_reason_code) or correction_reason_code not in CORRECTION_REASON_CODES:
            return _error(
                "invalid_correction_reason",
                "correction_reason_code is not one of the governed correction reasons.",
                "correction_reason_code",
            )
        existing_cases = self._cases_for_authorisation(return_authorisation_reference)
        if existing_cases:
            for name, value in (
                ("shipment_reference", shipment_reference),
                ("tracking_number", tracking_number),
                ("order_reference", order_reference),
            ):
                if value is not None:
                    return _error(
                        "authorisation_in_use",
                        f"{name} cannot change while cases exist for this authorisation; void the cases first.",
                        name,
                    )
        if peer_status is not None and peer_status not in PEER_STATUSES:
            return _error(
                "invalid_peer_status",
                "peer_status must be one of active, withdrawn or superseded.",
                "peer_status",
            )
        new_issued = auth.issued_local_date
        if issued_local_date is not None:
            parsed = _parse_local_date(issued_local_date)
            if parsed is None:
                return _error("invalid_issued_date", "issued_local_date must be YYYY-MM-DD.", "issued_local_date")
            new_issued = issued_local_date
        new_deadline = auth.deadline_local_date
        if deadline_local_date is not None:
            parsed = _parse_local_date(deadline_local_date)
            if parsed is None:
                return _error(
                    "invalid_deadline", "deadline_local_date must be YYYY-MM-DD.", "deadline_local_date"
                )
            new_deadline = deadline_local_date
        if _parse_local_date(new_deadline) < _parse_local_date(new_issued):
            return _error(
                "invalid_deadline",
                f"deadline_local_date {new_deadline} is earlier than issued_local_date {new_issued}.",
                "deadline_local_date",
            )
        new_items = auth.authorised_items
        if authorised_items is not None:
            parsed_items = self._validate_authorised_items(authorised_items)
            if parsed_items is None:
                return _error(
                    "invalid_authorised_items",
                    "authorised_items must be a non-empty list of {description, quantity} with quantity a whole number >= 1.",
                    "authorised_items",
                )
            new_items = parsed_items
        if authorised_amount_usd is not None and (
            not _is_number(authorised_amount_usd) or float(authorised_amount_usd) < 0
        ):
            return _error(
                "invalid_authorised_amount",
                "authorised_amount_usd must be a finite number of zero or more.",
                "authorised_amount_usd",
            )
        if delivered_local_date is not None and _parse_local_date(delivered_local_date) is None:
            return _error(
                "invalid_delivered_date",
                "delivered_local_date must be YYYY-MM-DD or null.",
                "delivered_local_date",
            )
        if delivered_local_time is not None and _parse_hhmm(delivered_local_time) is None:
            return _error(
                "invalid_delivered_time",
                "delivered_local_time must be HH:MM (24-hour) or null.",
                "delivered_local_time",
            )
        for name, value in (
            ("declared_contents", declared_contents),
            ("shipment_reference", shipment_reference),
            ("tracking_number", tracking_number),
            ("order_reference", order_reference),
            ("delivered_recipient_name", delivered_recipient_name),
        ):
            if value is not None and not _is_text(value):
                return _error("invalid_argument", f"{name} must be a string or null.", name)

        previous = {
            "revision": auth.revision,
            "peer_status": auth.peer_status,
            "issued_local_date": auth.issued_local_date,
            "deadline_local_date": auth.deadline_local_date,
        }
        updated = auth.model_copy(deep=True)
        if peer_status is not None:
            updated.peer_status = peer_status
        updated.issued_local_date = new_issued
        updated.deadline_local_date = new_deadline
        updated.authorised_items = new_items
        if authorised_amount_usd is not None:
            updated.authorised_amount_usd = float(authorised_amount_usd)
        if declared_contents is not None:
            updated.declared_contents = declared_contents
        if shipment_reference is not None:
            updated.shipment_reference = shipment_reference
        if tracking_number is not None:
            updated.tracking_number = tracking_number
        if order_reference is not None:
            updated.order_reference = order_reference
        if delivered_local_date is not None:
            updated.delivered_local_date = delivered_local_date
        if delivered_local_time is not None:
            updated.delivered_local_time = delivered_local_time
        if delivered_recipient_name is not None:
            updated.delivered_recipient_name = delivered_recipient_name
        updated.revision = auth.revision + 1
        updated.recorded_at_utc = self._now_iso()
        snapshot = self._authorisation_snapshot(updated, correction_reason_code)

        self.config.authorisations[return_authorisation_reference] = updated
        self.config.authorisation_revisions[snapshot.revision_key] = snapshot
        self._append_event(
            "authorisation_corrected",
            "return_authorisation",
            return_authorisation_reference,
            f"Revision {updated.revision} recorded with reason {correction_reason_code}; "
            f"peer_status {updated.peer_status}, deadline {updated.deadline_local_date}.",
            auth_ref=return_authorisation_reference,
        )
        payload = self._authorisation_payload(updated, self._today_local())
        payload["success"] = True
        payload["standing_today"] = payload.pop("standing")
        payload.pop("as_of_local_date", None)
        payload.pop("deadline_inclusive", None)
        payload["previous_revision"] = previous
        return payload

    @tool
    def list_return_authorisations(
        self,
        shipment_reference: Optional[str] = None,
        order_reference: Optional[str] = None,
        tracking_number: Optional[str] = None,
        standing: Optional[str] = None,
        deadline_from: Optional[str] = None,
        deadline_to: Optional[str] = None,
        as_of_local_date: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Search mirrored authorisations by shipment, order, tracking, deadline range or derived standing.

        Args:
            shipment_reference: Exact shop shipment reference filter.
            order_reference: Exact seller order reference filter, e.g. FC-2291.
            tracking_number: Exact carrier tracking number filter.
            standing: Derived standing filter: live, expired, not_yet_effective, withdrawn or superseded.
            deadline_from: Earliest deadline_local_date to include, YYYY-MM-DD inclusive.
            deadline_to: Latest deadline_local_date to include, YYYY-MM-DD inclusive.
            as_of_local_date: Local date used to derive standing, YYYY-MM-DD; defaults to today.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-50; defaults to 20.

        Returns:
            dict: items (authorisation summaries with derived standing), page, page_size and total_count,
            ordered by issued_local_date descending; each item carries the reference to read next.
        """
        for name, value in (
            ("shipment_reference", shipment_reference),
            ("order_reference", order_reference),
            ("tracking_number", tracking_number),
            ("standing", standing),
            ("deadline_from", deadline_from),
            ("deadline_to", deadline_to),
            ("as_of_local_date", as_of_local_date),
        ):
            if value is not None and not _is_text(value):
                return _error("invalid_argument", f"{name} must be a string or omitted.", name)
        if standing is not None and standing not in STANDINGS:
            return _error(
                "invalid_standing",
                "standing must be one of live, expired, not_yet_effective, withdrawn or superseded.",
                "standing",
            )
        as_of = self._today_local()
        if as_of_local_date is not None:
            parsed = _parse_local_date(as_of_local_date)
            if parsed is None:
                return _error(
                    "invalid_as_of_date", "as_of_local_date must be YYYY-MM-DD.", "as_of_local_date"
                )
            as_of = parsed
        from_date = None
        if deadline_from is not None:
            from_date = _parse_local_date(deadline_from)
            if from_date is None:
                return _error(
                    "invalid_deadline_range", "deadline_from must be YYYY-MM-DD.", "deadline_from"
                )
        to_date = None
        if deadline_to is not None:
            to_date = _parse_local_date(deadline_to)
            if to_date is None:
                return _error("invalid_deadline_range", "deadline_to must be YYYY-MM-DD.", "deadline_to")
        if page is not None and (not _is_whole(page) or page < 1):
            return _error("invalid_pagination", "page must be a whole number of 1 or more.", "page")
        if page_size is not None and (not _is_whole(page_size) or not 1 <= page_size <= 50):
            return _error("invalid_pagination", "page_size must be a whole number from 1 to 50.", "page_size")
        page_number = page if page is not None else 1
        size = page_size if page_size is not None else 20

        rows: List[dict] = []
        for ref in sorted(self.config.authorisations):
            auth = self.config.authorisations[ref]
            derived = self._standing(auth, as_of)
            if shipment_reference is not None and auth.shipment_reference != shipment_reference:
                continue
            if order_reference is not None and auth.order_reference != order_reference:
                continue
            if tracking_number is not None and auth.tracking_number != tracking_number:
                continue
            if standing is not None and derived != standing:
                continue
            deadline = _parse_local_date(auth.deadline_local_date)
            if from_date is not None and (deadline is None or deadline < from_date):
                continue
            if to_date is not None and (deadline is None or deadline > to_date):
                continue
            rows.append(
                {
                    "return_authorisation_reference": auth.return_authorisation_reference,
                    "claim_reference": auth.claim_reference,
                    "shipment_reference": auth.shipment_reference,
                    "tracking_number": auth.tracking_number,
                    "order_reference": auth.order_reference,
                    "issued_local_date": auth.issued_local_date,
                    "deadline_local_date": auth.deadline_local_date,
                    "peer_status": auth.peer_status,
                    "standing": derived,
                    "authorised_amount_usd": auth.authorised_amount_usd,
                    "revision": auth.revision,
                }
            )
        rows.sort(key=lambda row: row["return_authorisation_reference"])
        rows.sort(key=lambda row: row["issued_local_date"], reverse=True)
        start = (page_number - 1) * size
        return {
            "success": True,
            "items": rows[start:start + size],
            "page": page_number,
            "page_size": size,
            "total_count": len(rows),
        }

    @tool
    def get_return_authorisation(
        self,
        return_authorisation_reference: str,
        as_of_local_date: Optional[str] = None,
    ) -> dict:
        """Read one mirrored authorisation with its standing derived at a supplied local date.

        Args:
            return_authorisation_reference: Reference of the mirrored authorisation to read.
            as_of_local_date: Local date YYYY-MM-DD to derive standing at; defaults to today.

        Returns:
            dict: the mirrored facts, deadline as an inclusive local date, derived standing, revision
            history and the case references opened against it, or a refusal naming the field.
        """
        if not _is_text(return_authorisation_reference):
            return _error(
                "invalid_argument",
                "return_authorisation_reference must be a string.",
                "return_authorisation_reference",
            )
        auth = self.config.authorisations.get(return_authorisation_reference)
        if auth is None:
            return _error(
                "authorisation_not_found",
                "No mirrored authorisation with that reference.",
                "return_authorisation_reference",
            )
        as_of = self._today_local()
        if as_of_local_date is not None:
            parsed = _parse_local_date(as_of_local_date)
            if parsed is None:
                return _error(
                    "invalid_as_of_date", "as_of_local_date must be YYYY-MM-DD.", "as_of_local_date"
                )
            as_of = parsed
        payload = self._authorisation_payload(auth, as_of)
        payload["success"] = True
        payload["revision_history"] = self._authorisation_revision_history(return_authorisation_reference)
        payload["return_case_references"] = [
            case.return_case_reference for case in self._cases_for_authorisation(return_authorisation_reference)
        ]
        return payload

    @tool
    def check_return_eligibility(
        self,
        return_authorisation_reference: str,
        received_local_date: str,
        received_local_time: Optional[str] = None,
        proposed_lines: Optional[List[dict]] = None,
    ) -> dict:
        """Test, without writing, whether an authorisation is live at a proposed receipt date and what blocks a confirmation.

        Args:
            return_authorisation_reference: Mirrored authorisation to test.
            received_local_date: Proposed receipt local date YYYY-MM-DD.
            received_local_time: Proposed receipt local time HH:MM; checked against 09:00-18:00 when supplied.
            proposed_lines: Lines to test, each {item_description: string, quantity_received: integer >= 1,
                condition_code: string}; omit to test only the standing at the date.

        Returns:
            dict: standing_at_received_date, counter-day and counter-hour checks, per-item checks, unauthorised
            items, blocking_codes and confirmable, or a refusal naming the offending field.
        """
        if not _is_text(return_authorisation_reference):
            return _error(
                "invalid_argument",
                "return_authorisation_reference must be a string.",
                "return_authorisation_reference",
            )
        auth = self.config.authorisations.get(return_authorisation_reference)
        if auth is None:
            return _error(
                "authorisation_not_found",
                "No mirrored authorisation with that reference.",
                "return_authorisation_reference",
            )
        received = _parse_local_date(received_local_date)
        if received is None:
            return _error(
                "invalid_received_date", "received_local_date must be YYYY-MM-DD.", "received_local_date"
            )
        if received_local_time is not None and _parse_hhmm(received_local_time) is None:
            return _error(
                "invalid_received_time", "received_local_time must be HH:MM (24-hour).", "received_local_time"
            )
        if proposed_lines is not None and not isinstance(proposed_lines, list):
            return _error(
                "invalid_proposed_lines", "proposed_lines must be a list of line objects.", "proposed_lines"
            )
        derived = self._standing(auth, received)
        date_ok = received.weekday() <= 5 and received <= self._today_local()
        time_ok = True
        if received_local_time is not None:
            hours, minutes = _parse_hhmm(received_local_time)
            time_ok = 9 * 60 <= hours * 60 + minutes <= 18 * 60
        blocking: List[str] = []
        if derived != "live":
            blocking.append("authorisation_not_live")
        if received > self._today_local():
            blocking.append("received_in_future")
        if received.weekday() > 5:
            blocking.append("received_outside_service_days")
        if not time_ok:
            blocking.append("received_outside_counter_hours")

        item_checks: List[dict] = []
        unauthorised: List[str] = []
        received_totals = [0] * len(auth.authorised_items)
        non_returnable: List[str] = []
        if proposed_lines:
            for index, entry in enumerate(proposed_lines):
                if not isinstance(entry, dict):
                    return _error(
                        "invalid_proposed_lines",
                        f"proposed_lines[{index}] must be an object.",
                        "proposed_lines",
                    )
                description = entry.get("item_description")
                quantity = entry.get("quantity_received")
                condition = entry.get("condition_code")
                if not isinstance(description, str) or not description.strip():
                    return _error(
                        "invalid_proposed_lines",
                        f"proposed_lines[{index}].item_description must be a non-blank string.",
                        "proposed_lines",
                    )
                if not _is_whole(quantity) or quantity < 1:
                    return _error(
                        "invalid_proposed_lines",
                        f"proposed_lines[{index}].quantity_received must be a whole number >= 1.",
                        "proposed_lines",
                    )
                if not isinstance(condition, str) or condition not in CONDITION_CODES:
                    return _error(
                        "invalid_condition_code",
                        f"proposed_lines[{index}].condition_code is not a governed condition code.",
                        "proposed_lines",
                    )
                match = self._match_item(description, auth.authorised_items)
                if match is None:
                    unauthorised.append(description)
                    item_checks.append(
                        {
                            "item_description": description,
                            "authorised_quantity": 0,
                            "received_quantity": quantity,
                            "matches_authorised_item": False,
                            "within_authorised_quantity": False,
                        }
                    )
                else:
                    position = auth.authorised_items.index(match)
                    received_totals[position] += quantity
                    item_checks.append(
                        {
                            "item_description": match.description,
                            "authorised_quantity": match.quantity,
                            "received_quantity": received_totals[position],
                            "matches_authorised_item": True,
                            "within_authorised_quantity": received_totals[position] <= match.quantity,
                        }
                    )
                if not CONDITION_CODES[condition]:
                    non_returnable.append(description)
            if unauthorised:
                blocking.append("item_not_authorised")
            if any(
                received_totals[i] > auth.authorised_items[i].quantity
                for i in range(len(auth.authorised_items))
            ):
                blocking.append("quantity_exceeds_authorised")
            if any(
                received_totals[i] < auth.authorised_items[i].quantity
                for i in range(len(auth.authorised_items))
            ):
                blocking.append("goods_incomplete")
            if non_returnable:
                blocking.append("non_returnable_condition")
        ordered: List[str] = []
        for code in blocking:
            if code not in ordered:
                ordered.append(code)
        return {
            "success": True,
            "return_authorisation_reference": return_authorisation_reference,
            "received_local_date": received_local_date,
            "standing_at_received_date": derived,
            "deadline_local_date": auth.deadline_local_date,
            "received_date_within_counter_days": date_ok,
            "received_time_within_counter_hours": time_ok,
            "item_checks": item_checks,
            "unauthorised_items": unauthorised,
            "blocking_codes": ordered,
            "confirmable": not ordered,
        }

    @tool
    def open_return_case(
        self,
        return_authorisation_reference: str,
        recipient_name: str,
        returned_by_name: str,
        returned_by_relationship: Literal["recipient", "household_member", "authorised_representative"],
        received_local_date: str,
        received_local_time: str,
        package_condition_code: Literal["sealed_intact", "opened_intact", "crushed", "torn", "wet_damaged"],
        intake_note: Optional[str] = None,
    ) -> dict:
        """Open the counter's return case for a parcel brought back against a live authorisation.

        Args:
            return_authorisation_reference: Mirrored authorisation the goods came back against.
            recipient_name: Delivery recipient name recorded at the counter.
            returned_by_name: Name of the person who brought the parcel to the counter.
            returned_by_relationship: recipient, household_member or authorised_representative.
            received_local_date: Local receipt date YYYY-MM-DD; Monday-Saturday, not after today, inside the
                inclusive authorisation window.
            received_local_time: Local receipt time HH:MM between 09:00 and 18:00.
            package_condition_code: sealed_intact, opened_intact, crushed, torn or wet_damaged.
            intake_note: Optional clerk note about the parcel as handed in.

        Returns:
            dict: the new case with return_case_reference, status open and the standing at receipt, or a refusal
            carrying the derived standing; add lines with add_return_line next.
        """
        if not _is_text(return_authorisation_reference):
            return _error(
                "invalid_argument",
                "return_authorisation_reference must be a string.",
                "return_authorisation_reference",
            )
        auth = self.config.authorisations.get(return_authorisation_reference)
        if auth is None:
            return _error(
                "authorisation_not_found",
                "No mirrored authorisation with that reference.",
                "return_authorisation_reference",
            )
        for name, value in (
            ("recipient_name", recipient_name),
            ("returned_by_name", returned_by_name),
        ):
            if not _is_text(value) or not value.strip():
                return _error("invalid_argument", f"{name} must be a non-blank string.", name)
        if intake_note is not None and not _is_text(intake_note):
            return _error("invalid_argument", "intake_note must be a string or omitted.", "intake_note")
        if not _is_text(returned_by_relationship) or returned_by_relationship not in RETURNED_BY_RELATIONSHIPS:
            return _error(
                "invalid_relationship",
                "returned_by_relationship must be recipient, household_member or authorised_representative.",
                "returned_by_relationship",
            )
        if not _is_text(package_condition_code) or package_condition_code not in PACKAGE_CONDITION_CODES:
            return _error(
                "invalid_package_condition",
                "package_condition_code is not a governed package condition code.",
                "package_condition_code",
            )
        received = _parse_local_date(received_local_date)
        if received is None:
            return _error(
                "invalid_received_date", "received_local_date must be YYYY-MM-DD.", "received_local_date"
            )
        if received > self._today_local():
            return _error(
                "received_in_future",
                f"received_local_date {received_local_date} is later than today {self._today_local().isoformat()}.",
                "received_local_date",
            )
        if received.weekday() > 5:
            return _error(
                "received_outside_service_days",
                f"received_local_date {received_local_date} is a Sunday; the counter receives Monday-Saturday.",
                "received_local_date",
            )
        clock = _parse_hhmm(received_local_time)
        if clock is None:
            return _error(
                "invalid_received_time", "received_local_time must be HH:MM (24-hour).", "received_local_time"
            )
        if not 9 * 60 <= clock[0] * 60 + clock[1] <= 18 * 60:
            return _error(
                "received_outside_counter_hours",
                "received_local_time must fall between 09:00 and 18:00 local.",
                "received_local_time",
            )
        standing = self._standing(auth, received)
        if standing != "live":
            refusal = _error(
                "authorisation_not_live",
                "The authorisation is not live at the received date.",
                "return_authorisation_reference",
            )
            refusal["error"]["standing"] = standing
            return refusal
        blocking = self._blocking_case(return_authorisation_reference)
        if blocking is not None:
            return _error(
                "case_already_open",
                f"Case {blocking.return_case_reference} is already {blocking.status} for this authorisation.",
                "return_authorisation_reference",
            )

        case_ref = self._alloc("case_seq", self.config.cases, "RC-{year}-{number:04d}")
        now = self._now_iso()
        case = ReturnCase(
            return_case_reference=case_ref,
            return_authorisation_reference=auth.return_authorisation_reference,
            shipment_reference=auth.shipment_reference,
            order_reference=auth.order_reference,
            recipient_name=recipient_name,
            returned_by_name=returned_by_name,
            returned_by_relationship=returned_by_relationship,
            received_local_date=received_local_date,
            received_local_time=received_local_time,
            package_condition_code=package_condition_code,
            intake_note=intake_note,
            status="open",
            revision=1,
            created_at_utc=now,
            updated_at_utc=now,
        )
        snapshot = CaseHeaderRevision(
            revision_key=f"{case_ref}#1",
            return_case_reference=case_ref,
            revision=1,
            received_local_date=case.received_local_date,
            received_local_time=case.received_local_time,
            returned_by_name=case.returned_by_name,
            returned_by_relationship=case.returned_by_relationship,
            package_condition_code=case.package_condition_code,
            intake_note=case.intake_note,
            status=case.status,
            correction_reason_code=None,
            recorded_at_utc=now,
        )
        self.config.cases[case_ref] = case
        self.config.case_revisions[snapshot.revision_key] = snapshot
        self._append_event(
            "case_opened",
            "return_case",
            case_ref,
            f"Case opened against {auth.return_authorisation_reference}, received {received_local_date} "
            f"{received_local_time}.",
            case_ref=case_ref,
            auth_ref=auth.return_authorisation_reference,
        )
        payload = self._case_payload(case)
        payload["success"] = True
        return payload
    @tool
    def correct_return_case(
        self,
        return_case_reference: str,
        correction_reason_code: str,
        received_local_date: Optional[str] = None,
        received_local_time: Optional[str] = None,
        returned_by_name: Optional[str] = None,
        returned_by_relationship: Optional[
            Literal["recipient", "household_member", "authorised_representative"]
        ] = None,
        package_condition_code: Optional[
            Literal["sealed_intact", "opened_intact", "crushed", "torn", "wet_damaged"]
        ] = None,
        intake_note: Optional[str] = None,
    ) -> dict:
        """Correct mis-keyed case header facts before a decision, keeping the earlier revision readable.

        Args:
            return_case_reference: Open case to correct.
            correction_reason_code: Why the header changes; see get_return_reference_data.
            received_local_date: Corrected receipt date YYYY-MM-DD; omit to leave unchanged. A new date must
                be Monday-Saturday, not after today, and inside the authorisation window.
            received_local_time: Corrected receipt time HH:MM; omit to leave unchanged.
            returned_by_name: Corrected returner name; omit to leave unchanged.
            returned_by_relationship: recipient, household_member or authorised_representative.
            package_condition_code: sealed_intact, opened_intact, crushed, torn or wet_damaged.
            intake_note: Replacement intake note; omit to leave unchanged.

        Returns:
            dict: the corrected case header with the new revision and previous_revision values, or a refusal
            naming the offending field.
        """
        if not _is_text(return_case_reference):
            return _error("invalid_argument", "return_case_reference must be a string.", "return_case_reference")
        case = self.config.cases.get(return_case_reference)
        if case is None:
            return _error("case_not_found", "No return case with that reference.", "return_case_reference")
        if case.status != "open":
            return _error(
                "case_not_open",
                f"Case {return_case_reference} is {case.status}; only an open case accepts corrections.",
                "return_case_reference",
            )
        if not _is_text(correction_reason_code) or correction_reason_code not in CORRECTION_REASON_CODES:
            return _error(
                "invalid_correction_reason",
                "correction_reason_code is not one of the governed correction reasons.",
                "correction_reason_code",
            )
        auth = self.config.authorisations.get(case.return_authorisation_reference)
        if auth is None:
            return _error(
                "authorisation_not_found",
                "The case's authorisation is no longer mirrored.",
                "return_case_reference",
            )
        new_date = case.received_local_date
        if received_local_date is not None:
            parsed = _parse_local_date(received_local_date)
            if parsed is None:
                return _error(
                    "invalid_received_date", "received_local_date must be YYYY-MM-DD.", "received_local_date"
                )
            if parsed > self._today_local():
                return _error(
                    "received_in_future",
                    f"received_local_date {received_local_date} is later than today {self._today_local().isoformat()}.",
                    "received_local_date",
                )
            if parsed.weekday() > 5:
                return _error(
                    "received_outside_service_days",
                    f"received_local_date {received_local_date} is a Sunday; the counter receives Monday-Saturday.",
                    "received_local_date",
                )
            if received_local_date != case.received_local_date:
                standing = self._standing(auth, parsed)
                if standing != "live":
                    refusal = _error(
                        "authorisation_not_live",
                        "The authorisation is not live at the corrected received date.",
                        "received_local_date",
                    )
                    refusal["error"]["standing"] = standing
                    return refusal
            new_date = received_local_date
        if received_local_time is not None:
            clock = _parse_hhmm(received_local_time)
            if clock is None:
                return _error(
                    "invalid_received_time", "received_local_time must be HH:MM (24-hour).", "received_local_time"
                )
            if not 9 * 60 <= clock[0] * 60 + clock[1] <= 18 * 60:
                return _error(
                    "received_outside_counter_hours",
                    "received_local_time must fall between 09:00 and 18:00 local.",
                    "received_local_time",
                )
        if returned_by_name is not None and (not _is_text(returned_by_name) or not returned_by_name.strip()):
            return _error("invalid_argument", "returned_by_name must be a non-blank string.", "returned_by_name")
        if returned_by_relationship is not None and (
            not _is_text(returned_by_relationship) or returned_by_relationship not in RETURNED_BY_RELATIONSHIPS
        ):
            return _error(
                "invalid_relationship",
                "returned_by_relationship must be recipient, household_member or authorised_representative.",
                "returned_by_relationship",
            )
        if package_condition_code is not None and (
            not _is_text(package_condition_code) or package_condition_code not in PACKAGE_CONDITION_CODES
        ):
            return _error(
                "invalid_package_condition",
                "package_condition_code is not a governed package condition code.",
                "package_condition_code",
            )
        if intake_note is not None and not _is_text(intake_note):
            return _error("invalid_argument", "intake_note must be a string.", "intake_note")

        previous = {
            "revision": case.revision,
            "received_local_date": case.received_local_date,
            "received_local_time": case.received_local_time,
            "returned_by_name": case.returned_by_name,
            "returned_by_relationship": case.returned_by_relationship,
            "package_condition_code": case.package_condition_code,
        }
        updated = case.model_copy(deep=True)
        updated.received_local_date = new_date
        if received_local_time is not None:
            updated.received_local_time = received_local_time
        if returned_by_name is not None:
            updated.returned_by_name = returned_by_name
        if returned_by_relationship is not None:
            updated.returned_by_relationship = returned_by_relationship
        if package_condition_code is not None:
            updated.package_condition_code = package_condition_code
        if intake_note is not None:
            updated.intake_note = intake_note
        updated.revision = case.revision + 1
        updated.updated_at_utc = self._now_iso()
        snapshot = CaseHeaderRevision(
            revision_key=f"{return_case_reference}#{updated.revision}",
            return_case_reference=return_case_reference,
            revision=updated.revision,
            received_local_date=updated.received_local_date,
            received_local_time=updated.received_local_time,
            returned_by_name=updated.returned_by_name,
            returned_by_relationship=updated.returned_by_relationship,
            package_condition_code=updated.package_condition_code,
            intake_note=updated.intake_note,
            status=updated.status,
            correction_reason_code=correction_reason_code,
            recorded_at_utc=updated.updated_at_utc,
        )
        self.config.cases[return_case_reference] = updated
        self.config.case_revisions[snapshot.revision_key] = snapshot
        self._append_event(
            "case_header_corrected",
            "return_case",
            return_case_reference,
            f"Revision {updated.revision} recorded with reason {correction_reason_code}; received "
            f"{updated.received_local_date} {updated.received_local_time}.",
            case_ref=return_case_reference,
            auth_ref=updated.return_authorisation_reference,
        )
        payload = self._case_payload(updated)
        payload["success"] = True
        payload["previous_revision"] = previous
        return payload

    @tool
    def add_return_line(
        self,
        return_case_reference: str,
        item_description: str,
        quantity_received: int,
        condition_code: Literal[
            "unopened",
            "opened_intact",
            "transit_damage",
            "damage_not_transit",
            "wrong_item",
            "missing_parts",
        ],
        condition_note: Optional[str] = None,
    ) -> dict:
        """Record one item actually received on an open case, with its quantity and governed condition code.

        Args:
            return_case_reference: Open case receiving the line.
            item_description: What came back, e.g. 'six-piece mug set'.
            quantity_received: Whole units received on this line, 1 or more.
            condition_code: unopened, opened_intact, transit_damage, damage_not_transit, wrong_item or
                missing_parts; the first three are returnable.
            condition_note: Optional note on the condition, e.g. which mug is cracked.

        Returns:
            dict: the new line with return_line_reference, the derived matches_authorised_item flag and
            void false, or a refusal naming the offending field.
        """
        if not _is_text(return_case_reference):
            return _error("invalid_argument", "return_case_reference must be a string.", "return_case_reference")
        case = self.config.cases.get(return_case_reference)
        if case is None:
            return _error("case_not_found", "No return case with that reference.", "return_case_reference")
        if case.status != "open":
            return _error(
                "case_not_open",
                f"Case {return_case_reference} is {case.status}; only an open case accepts lines.",
                "return_case_reference",
            )
        auth = self.config.authorisations.get(case.return_authorisation_reference)
        if auth is None:
            return _error(
                "authorisation_not_found",
                "The case's authorisation is no longer mirrored.",
                "return_case_reference",
            )
        if not _is_text(item_description) or not item_description.strip():
            return _error("invalid_argument", "item_description must be a non-blank string.", "item_description")
        if not _is_whole(quantity_received) or quantity_received < 1:
            return _error(
                "invalid_quantity", "quantity_received must be a whole number of 1 or more.", "quantity_received"
            )
        if not _is_text(condition_code) or condition_code not in CONDITION_CODES:
            return _error(
                "invalid_condition_code",
                "condition_code is not a governed condition code.",
                "condition_code",
            )
        if condition_note is not None and not _is_text(condition_note):
            return _error("invalid_argument", "condition_note must be a string.", "condition_note")

        line_ref = self._alloc("line_seq", self.config.lines, "RL-{year}-{number:04d}")
        line = ReturnLine(
            return_line_reference=line_ref,
            return_case_reference=return_case_reference,
            item_description=item_description,
            quantity_received=quantity_received,
            condition_code=condition_code,
            condition_note=condition_note,
            matches_authorised_item=self._match_item(item_description, auth.authorised_items) is not None,
            void=False,
            void_reason_code=None,
            revision=1,
        )
        snapshot = LineRevision(
            revision_key=f"{line_ref}#1",
            return_line_reference=line_ref,
            revision=1,
            item_description=line.item_description,
            quantity_received=line.quantity_received,
            condition_code=line.condition_code,
            condition_note=line.condition_note,
            correction_reason_code=None,
            recorded_at_utc=self._now_iso(),
        )
        self.config.lines[line_ref] = line
        self.config.line_revisions[snapshot.revision_key] = snapshot
        self._append_event(
            "line_added",
            "return_case",
            return_case_reference,
            f"{line_ref} {item_description} x{quantity_received} {condition_code}.",
            case_ref=return_case_reference,
            auth_ref=case.return_authorisation_reference,
        )
        payload = self._line_payload(line)
        payload["success"] = True
        return payload

    @tool
    def correct_return_line(
        self,
        return_line_reference: str,
        correction_reason_code: str,
        item_description: Optional[str] = None,
        quantity_received: Optional[int] = None,
        condition_code: Optional[
            Literal[
                "unopened",
                "opened_intact",
                "transit_damage",
                "damage_not_transit",
                "wrong_item",
                "missing_parts",
            ]
        ] = None,
        condition_note: Optional[str] = None,
    ) -> dict:
        """Correct a mis-keyed line on an open case, re-deriving the authorised-item match and keeping prior values.

        Args:
            return_line_reference: Line to correct, from add_return_line or the case read.
            correction_reason_code: Why the line changes; see get_return_reference_data.
            item_description: Corrected item description; omit to leave unchanged.
            quantity_received: Corrected whole quantity, 1 or more; omit to leave unchanged.
            condition_code: Corrected governed condition code; omit to leave unchanged.
            condition_note: Replacement condition note; omit to leave unchanged.

        Returns:
            dict: the corrected line with the new revision and previous_revision values, or a refusal naming
            the offending field.
        """
        if not _is_text(return_line_reference):
            return _error("invalid_argument", "return_line_reference must be a string.", "return_line_reference")
        line = self.config.lines.get(return_line_reference)
        if line is None:
            return _error("line_not_found", "No return line with that reference.", "return_line_reference")
        case = self.config.cases.get(line.return_case_reference)
        if case is None:
            return _error(
                "case_not_found", "The line's case no longer exists.", "return_line_reference"
            )
        if case.status != "open":
            return _error(
                "case_not_open",
                f"Case {case.return_case_reference} is {case.status}; only an open case accepts line corrections.",
                "return_line_reference",
            )
        if line.void:
            return _error(
                "line_not_editable",
                f"Line {return_line_reference} is void and stays readable as recorded.",
                "return_line_reference",
            )
        if not _is_text(correction_reason_code) or correction_reason_code not in CORRECTION_REASON_CODES:
            return _error(
                "invalid_correction_reason",
                "correction_reason_code is not one of the governed correction reasons.",
                "correction_reason_code",
            )
        if item_description is not None and (not _is_text(item_description) or not item_description.strip()):
            return _error("invalid_argument", "item_description must be a non-blank string.", "item_description")
        if quantity_received is not None and (not _is_whole(quantity_received) or quantity_received < 1):
            return _error(
                "invalid_quantity", "quantity_received must be a whole number of 1 or more.", "quantity_received"
            )
        if condition_code is not None and (
            not _is_text(condition_code) or condition_code not in CONDITION_CODES
        ):
            return _error(
                "invalid_condition_code",
                "condition_code is not a governed condition code.",
                "condition_code",
            )
        if condition_note is not None and not _is_text(condition_note):
            return _error("invalid_argument", "condition_note must be a string.", "condition_note")
        auth = self.config.authorisations.get(case.return_authorisation_reference)

        previous = {
            "revision": line.revision,
            "item_description": line.item_description,
            "quantity_received": line.quantity_received,
            "condition_code": line.condition_code,
            "condition_note": line.condition_note,
        }
        updated = line.model_copy(deep=True)
        if item_description is not None:
            updated.item_description = item_description
        if quantity_received is not None:
            updated.quantity_received = quantity_received
        if condition_code is not None:
            updated.condition_code = condition_code
        if condition_note is not None:
            updated.condition_note = condition_note
        updated.matches_authorised_item = (
            auth is not None and self._match_item(updated.item_description, auth.authorised_items) is not None
        )
        updated.revision = line.revision + 1
        snapshot = LineRevision(
            revision_key=f"{return_line_reference}#{updated.revision}",
            return_line_reference=return_line_reference,
            revision=updated.revision,
            item_description=updated.item_description,
            quantity_received=updated.quantity_received,
            condition_code=updated.condition_code,
            condition_note=updated.condition_note,
            correction_reason_code=correction_reason_code,
            recorded_at_utc=self._now_iso(),
        )
        self.config.lines[return_line_reference] = updated
        self.config.line_revisions[snapshot.revision_key] = snapshot
        self._append_event(
            "line_corrected",
            "return_case",
            case.return_case_reference,
            f"{return_line_reference} revision {updated.revision} with reason {correction_reason_code}: "
            f"{updated.item_description} x{updated.quantity_received} {updated.condition_code}.",
            case_ref=case.return_case_reference,
            auth_ref=case.return_authorisation_reference,
        )
        payload = self._line_payload(updated)
        payload["success"] = True
        payload["previous_revision"] = previous
        return payload

    @tool
    def void_return_line(
        self,
        return_line_reference: str,
        void_reason_code: Literal["recorded_against_wrong_case", "duplicate_line"],
    ) -> dict:
        """Retire a line recorded in error so it stays readable but never supports a decision.

        Args:
            return_line_reference: Line to retire.
            void_reason_code: recorded_against_wrong_case or duplicate_line.

        Returns:
            dict: the line with void true and its void_reason_code, or a refusal naming the offending field.
        """
        if not _is_text(return_line_reference):
            return _error("invalid_argument", "return_line_reference must be a string.", "return_line_reference")
        line = self.config.lines.get(return_line_reference)
        if line is None:
            return _error("line_not_found", "No return line with that reference.", "return_line_reference")
        case = self.config.cases.get(line.return_case_reference)
        if case is None:
            return _error("case_not_found", "The line's case no longer exists.", "return_line_reference")
        if case.status != "open":
            return _error(
                "case_not_open",
                f"Case {case.return_case_reference} is {case.status}; only an open case accepts line voids.",
                "return_line_reference",
            )
        if line.void:
            return _error(
                "line_already_void",
                f"Line {return_line_reference} is already void.",
                "return_line_reference",
            )
        if not _is_text(void_reason_code) or void_reason_code not in LINE_VOID_REASON_CODES:
            return _error(
                "invalid_void_reason",
                "void_reason_code must be recorded_against_wrong_case or duplicate_line.",
                "void_reason_code",
            )
        updated = line.model_copy(deep=True)
        updated.void = True
        updated.void_reason_code = void_reason_code
        self.config.lines[return_line_reference] = updated
        self._append_event(
            "line_voided",
            "return_case",
            case.return_case_reference,
            f"{return_line_reference} voided with reason {void_reason_code}.",
            case_ref=case.return_case_reference,
            auth_ref=case.return_authorisation_reference,
        )
        payload = self._line_payload(updated)
        payload["success"] = True
        return payload
    def _coverage_blockers(self, case: ReturnCase) -> dict:
        """Return the confirmation blockers for an open case, computed from live lines only."""
        auth = self.config.authorisations[case.return_authorisation_reference]
        live_lines = self._live_lines_for_case(case.return_case_reference)
        coverage = self._line_coverage(live_lines, auth.authorised_items)
        non_returnable = [
            line.return_line_reference for line in live_lines if not CONDITION_CODES[line.condition_code]
        ]
        return {
            "auth": auth,
            "live_lines": live_lines,
            "coverage": coverage,
            "non_returnable": non_returnable,
        }

    @tool
    def confirm_return(
        self,
        return_case_reference: str,
        reason_code: Optional[Literal["transit_damage", "damage_not_transit", "condition_verified"]] = None,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Confirm a fully supported open case and issue the confirmed return reference the seller cites.

        Args:
            return_case_reference: Open case to confirm.
            reason_code: Governing confirmation code: transit_damage, damage_not_transit or condition_verified;
                omitted means transit_damage when a live line carries it, otherwise condition_verified.
            decision_note: Optional clerk explanation stored on the decision.

        Returns:
            dict: case_status confirmed, the numbered decision and the confirmed_return with its reference,
            confirmed_items, cited authorised_amount_usd and live standing, or a refusal listing blocking_codes.
        """
        if not _is_text(return_case_reference):
            return _error("invalid_argument", "return_case_reference must be a string.", "return_case_reference")
        case = self.config.cases.get(return_case_reference)
        if case is None:
            return _error("case_not_found", "No return case with that reference.", "return_case_reference")
        if case.status != "open":
            return _error(
                "case_not_open",
                f"Case {return_case_reference} is {case.status}; only an open case can be confirmed.",
                "return_case_reference",
            )
        if reason_code is not None and (
            not _is_text(reason_code) or reason_code not in CONFIRMATION_REASON_CODES
        ):
            return _error(
                "invalid_confirmation_reason",
                "reason_code must be transit_damage, damage_not_transit or condition_verified.",
                "reason_code",
            )
        if decision_note is not None and not _is_text(decision_note):
            return _error("invalid_argument", "decision_note must be a string.", "decision_note")
        auth = self.config.authorisations.get(case.return_authorisation_reference)
        if auth is None:
            return _error(
                "authorisation_not_found",
                "The case's authorisation is no longer mirrored.",
                "return_case_reference",
            )
        received = _parse_local_date(case.received_local_date)
        standing = self._standing(auth, received) if received is not None else "withdrawn"
        if standing != "live":
            refusal = _error(
                "authorisation_not_live",
                "The authorisation is not live at the case's received date.",
                "return_case_reference",
            )
            refusal["error"]["standing"] = standing
            return refusal
        if self._live_confirmation_for_case(return_case_reference) is not None:
            return _error(
                "live_confirmation_exists",
                "This case already holds a live confirmed return; void it and reopen the case to re-decide.",
                "return_case_reference",
            )
        support = self._coverage_blockers(case)
        live_lines = support["live_lines"]
        coverage = support["coverage"]
        if not live_lines:
            return _error(
                "no_live_lines",
                "Record at least one live return line before confirming.",
                "return_case_reference",
            )
        blocking: List[str] = []
        if coverage["incomplete"]:
            blocking.append("goods_incomplete")
        if coverage["over"]:
            blocking.append("quantity_exceeds_authorised")
        if coverage["unauthorised"]:
            blocking.append("item_not_authorised")
        if support["non_returnable"]:
            blocking.append("non_returnable_condition")
        if blocking:
            first = blocking[0]
            messages = {
                "goods_incomplete": "Every authorised item must be represented on live return lines before a return can be confirmed.",
                "quantity_exceeds_authorised": "A live line exceeds the authorised quantity for its item.",
                "item_not_authorised": "A live line does not match any authorised item.",
                "non_returnable_condition": "A live line carries a condition code that is not returnable.",
            }
            refusal = _error(first, messages[first], "return_case_reference")
            refusal["error"]["blocking_codes"] = blocking
            if coverage["incomplete"]:
                refusal["error"]["uncovered_items"] = [
                    {"description": item.description, "authorised_quantity": item.quantity,
                     "received_quantity": coverage["received"][index]}
                    for index, item in enumerate(auth.authorised_items)
                    if coverage["received"][index] < item.quantity
                ]
            if support["non_returnable"]:
                refusal["error"]["non_returnable_line_refs"] = list(support["non_returnable"])
            if coverage["unauthorised"]:
                refusal["error"]["unauthorised_line_refs"] = list(coverage["unauthorised"])
            return refusal

        if reason_code is None:
            reason_code = (
                "transit_damage"
                if any(line.condition_code == "transit_damage" for line in live_lines)
                else "condition_verified"
            )
        now = self._now_iso()
        local_today = self._today_local()
        version = len(self._decisions_for_case(return_case_reference)) + 1
        confirmed_ref = self._alloc("confirmed_seq", self.config.confirmed_returns, "CR-{year}-{number:04d}")
        cited = [line.return_line_reference for line in live_lines]
        decision = ReturnDecision(
            decision_key=f"{return_case_reference}#{version}",
            return_case_reference=return_case_reference,
            decision_version=version,
            outcome="confirmed",
            reason_code=reason_code,
            decision_note=decision_note,
            decided_local_date=local_today.isoformat(),
            decided_at_utc=now,
            cited_line_refs=cited,
            confirmed_return_reference=confirmed_ref,
        )
        record = ConfirmedReturn(
            confirmed_return_reference=confirmed_ref,
            return_case_reference=return_case_reference,
            return_authorisation_reference=case.return_authorisation_reference,
            shipment_reference=case.shipment_reference,
            order_reference=case.order_reference,
            confirmed_local_date=local_today.isoformat(),
            confirmed_at_utc=now,
            confirmed_items=[
                ConfirmedItem(
                    item_description=line.item_description,
                    quantity=line.quantity_received,
                    condition_code=line.condition_code,
                )
                for line in live_lines
            ],
            authorised_amount_usd=auth.authorised_amount_usd,
            status="live",
        )
        updated = case.model_copy(deep=True)
        updated.status = "confirmed"
        updated.updated_at_utc = now
        self.config.decisions[decision.decision_key] = decision
        self.config.confirmed_returns[confirmed_ref] = record
        self.config.cases[return_case_reference] = updated
        self._append_event(
            "return_confirmed",
            "return_case",
            return_case_reference,
            f"Decision {version} confirmed with reason {reason_code}; issued {confirmed_ref}.",
            case_ref=return_case_reference,
            auth_ref=case.return_authorisation_reference,
            confirmed_ref=confirmed_ref,
        )
        self._append_event(
            "confirmation_issued",
            "confirmed_return",
            confirmed_ref,
            f"Confirmed return {confirmed_ref} issued for order {case.order_reference} citing "
            f"{auth.authorised_amount_usd} USD.",
            case_ref=return_case_reference,
            auth_ref=case.return_authorisation_reference,
            confirmed_ref=confirmed_ref,
        )
        return {
            "success": True,
            "return_case_reference": return_case_reference,
            "case_status": updated.status,
            "decision": self._decision_payload(decision, True),
            "confirmed_return": self._confirmed_payload(record),
        }

    @tool
    def refuse_return(
        self,
        return_case_reference: str,
        reason_code: Literal[
            "goods_mismatch",
            "item_not_authorised",
            "quantity_exceeds_authorised",
            "goods_incomplete",
            "damage_not_transit",
            "packaging_intact",
            "condition_unverifiable",
        ],
        decision_note: Optional[str] = None,
    ) -> dict:
        """Refuse an open case with a closed reason code, issuing no confirmed return reference.

        Args:
            return_case_reference: Open case to refuse.
            reason_code: goods_mismatch, item_not_authorised, quantity_exceeds_authorised, goods_incomplete,
                damage_not_transit, packaging_intact or condition_unverifiable.
            decision_note: Clerk explanation of the refusal.

        Returns:
            dict: case_status refused, the numbered decision with confirmed_return_reference null, the live
            lines cited and the authorisation standing at receipt, or a refusal naming the offending field.
        """
        if not _is_text(return_case_reference):
            return _error("invalid_argument", "return_case_reference must be a string.", "return_case_reference")
        case = self.config.cases.get(return_case_reference)
        if case is None:
            return _error("case_not_found", "No return case with that reference.", "return_case_reference")
        if case.status != "open":
            return _error(
                "case_not_open",
                f"Case {return_case_reference} is {case.status}; only an open case can be refused.",
                "return_case_reference",
            )
        if not _is_text(reason_code) or reason_code not in REFUSAL_REASON_CODES:
            return _error(
                "invalid_refusal_reason",
                "reason_code is not one of the governed refusal reasons.",
                "reason_code",
            )
        if decision_note is not None and not _is_text(decision_note):
            return _error("invalid_argument", "decision_note must be a string.", "decision_note")
        auth = self.config.authorisations.get(case.return_authorisation_reference)
        if auth is None:
            return _error(
                "authorisation_not_found",
                "The case's authorisation is no longer mirrored.",
                "return_case_reference",
            )
        live_lines = self._live_lines_for_case(return_case_reference)
        if not live_lines:
            return _error(
                "no_live_lines",
                "Record at least one live return line before refusing.",
                "return_case_reference",
            )
        now = self._now_iso()
        local_today = self._today_local()
        version = len(self._decisions_for_case(return_case_reference)) + 1
        decision = ReturnDecision(
            decision_key=f"{return_case_reference}#{version}",
            return_case_reference=return_case_reference,
            decision_version=version,
            outcome="refused",
            reason_code=reason_code,
            decision_note=decision_note,
            decided_local_date=local_today.isoformat(),
            decided_at_utc=now,
            cited_line_refs=[line.return_line_reference for line in live_lines],
            confirmed_return_reference=None,
        )
        updated = case.model_copy(deep=True)
        updated.status = "refused"
        updated.updated_at_utc = now
        self.config.decisions[decision.decision_key] = decision
        self.config.cases[return_case_reference] = updated
        self._append_event(
            "return_refused",
            "return_case",
            return_case_reference,
            f"Decision {version} refused with reason {reason_code}; no confirmed return reference issued.",
            case_ref=return_case_reference,
            auth_ref=case.return_authorisation_reference,
        )
        received = _parse_local_date(case.received_local_date)
        return {
            "success": True,
            "return_case_reference": return_case_reference,
            "case_status": updated.status,
            "confirmed_return_reference": None,
            "decision": self._decision_payload(decision, True),
            "authorisation_standing_at_receipt": (
                self._standing(auth, received) if received is not None else None
            ),
            "claim_reference": auth.claim_reference,
        }

    @tool
    def get_return_case(self, return_case_reference: str) -> dict:
        """Read one case in full: header and revisions, live and voided lines, every decision and the confirmation.

        Args:
            return_case_reference: Case reference RC-YYYY-NNNN from open_return_case or a case list.

        Returns:
            dict: the header, revision_history, live_lines, voided_lines, decisions with the current one marked,
            the confirmed_return (or null) with its live or void standing, and the standing at receipt.
        """
        if not _is_text(return_case_reference):
            return _error("invalid_argument", "return_case_reference must be a string.", "return_case_reference")
        case = self.config.cases.get(return_case_reference)
        if case is None:
            return _error("case_not_found", "No return case with that reference.", "return_case_reference")
        payload = self._case_payload(case)
        payload["success"] = True
        return payload
    @tool
    def list_return_cases(
        self,
        return_authorisation_reference: Optional[str] = None,
        shipment_reference: Optional[str] = None,
        order_reference: Optional[str] = None,
        status: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Search return cases by authorisation, shop shipment, order, status or received-date range.

        Args:
            return_authorisation_reference: Exact authorisation reference filter.
            shipment_reference: Exact shop shipment reference filter.
            order_reference: Exact seller order reference filter, e.g. FC-2291.
            status: open, confirmed, refused or void.
            received_from: Earliest received_local_date to include, YYYY-MM-DD inclusive.
            received_to: Latest received_local_date to include, YYYY-MM-DD inclusive.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-50; defaults to 20.

        Returns:
            dict: items (case summaries with status and any confirmed return reference), page, page_size and
            total_count, newest case first; pass a return_case_reference to get_return_case next.
        """
        for name, value in (
            ("return_authorisation_reference", return_authorisation_reference),
            ("shipment_reference", shipment_reference),
            ("order_reference", order_reference),
            ("status", status),
            ("received_from", received_from),
            ("received_to", received_to),
        ):
            if value is not None and not _is_text(value):
                return _error("invalid_argument", f"{name} must be a string or omitted.", name)
        if status is not None and status not in CASE_STATUSES:
            return _error(
                "invalid_status", "status must be one of open, confirmed, refused or void.", "status"
            )
        from_date = None
        if received_from is not None:
            from_date = _parse_local_date(received_from)
            if from_date is None:
                return _error(
                    "invalid_received_range", "received_from must be YYYY-MM-DD.", "received_from"
                )
        to_date = None
        if received_to is not None:
            to_date = _parse_local_date(received_to)
            if to_date is None:
                return _error("invalid_received_range", "received_to must be YYYY-MM-DD.", "received_to")
        if page is not None and (not _is_whole(page) or page < 1):
            return _error("invalid_pagination", "page must be a whole number of 1 or more.", "page")
        if page_size is not None and (not _is_whole(page_size) or not 1 <= page_size <= 50):
            return _error("invalid_pagination", "page_size must be a whole number from 1 to 50.", "page_size")
        page_number = page if page is not None else 1
        size = page_size if page_size is not None else 20

        rows: List[dict] = []
        for case in self._all_cases():
            if (
                return_authorisation_reference is not None
                and case.return_authorisation_reference != return_authorisation_reference
            ):
                continue
            if shipment_reference is not None and case.shipment_reference != shipment_reference:
                continue
            if order_reference is not None and case.order_reference != order_reference:
                continue
            if status is not None and case.status != status:
                continue
            received = _parse_local_date(case.received_local_date)
            if from_date is not None and (received is None or received < from_date):
                continue
            if to_date is not None and (received is None or received > to_date):
                continue
            confirmation = self._latest_confirmation_for_case(case.return_case_reference)
            rows.append(
                {
                    "return_case_reference": case.return_case_reference,
                    "return_authorisation_reference": case.return_authorisation_reference,
                    "shipment_reference": case.shipment_reference,
                    "order_reference": case.order_reference,
                    "received_local_date": case.received_local_date,
                    "status": case.status,
                    "confirmed_return_reference": (
                        confirmation.confirmed_return_reference if confirmation is not None else None
                    ),
                    "created_at_utc": case.created_at_utc,
                }
            )
        rows.sort(key=lambda row: row["return_case_reference"])
        rows.sort(key=lambda row: row["created_at_utc"], reverse=True)
        start = (page_number - 1) * size
        return {
            "success": True,
            "items": rows[start:start + size],
            "page": page_number,
            "page_size": size,
            "total_count": len(rows),
        }

    @tool
    def get_confirmed_return(self, confirmed_return_reference: str) -> dict:
        """Read one confirmed return by its reference - the read the seller's order book performs.

        Args:
            confirmed_return_reference: Confirmed return reference CR-YYYY-NNNN from confirm_return or a case read.

        Returns:
            dict: the reference, case and authorisation references, order reference, confirmed_items with
            quantities and condition codes, cited authorised_amount_usd, confirmed local date and live or void
            standing, or a refusal naming the field.
        """
        if not _is_text(confirmed_return_reference):
            return _error(
                "invalid_argument",
                "confirmed_return_reference must be a string.",
                "confirmed_return_reference",
            )
        record = self.config.confirmed_returns.get(confirmed_return_reference)
        if record is None:
            return _error(
                "confirmed_return_not_found",
                "No confirmed return with that reference.",
                "confirmed_return_reference",
            )
        payload = self._confirmed_payload(record)
        payload["success"] = True
        return payload

    @tool
    def void_confirmed_return(
        self,
        confirmed_return_reference: str,
        void_reason_code: Literal["confirmed_in_error", "authorisation_later_withdrawn"],
        void_note: Optional[str] = None,
    ) -> dict:
        """Retire a confirmation issued on wrong facts so the seller sees void and can reverse its adjustment.

        Args:
            confirmed_return_reference: Live confirmed return reference to retire.
            void_reason_code: confirmed_in_error or authorisation_later_withdrawn.
            void_note: Optional clerk explanation stored with the void.

        Returns:
            dict: the confirmed return with status void, its void reason and instant, the retained
            confirmed_items and cited authorised_amount_usd, plus case_status and case_reopenable.
        """
        if not _is_text(confirmed_return_reference):
            return _error(
                "invalid_argument",
                "confirmed_return_reference must be a string.",
                "confirmed_return_reference",
            )
        record = self.config.confirmed_returns.get(confirmed_return_reference)
        if record is None:
            return _error(
                "confirmed_return_not_found",
                "No confirmed return with that reference.",
                "confirmed_return_reference",
            )
        if record.status != "live":
            return _error(
                "confirmed_return_already_void",
                f"Confirmed return {confirmed_return_reference} is already void.",
                "confirmed_return_reference",
            )
        if not _is_text(void_reason_code) or void_reason_code not in CONFIRMATION_VOID_REASON_CODES:
            return _error(
                "invalid_void_reason",
                "void_reason_code must be confirmed_in_error or authorisation_later_withdrawn.",
                "void_reason_code",
            )
        if void_note is not None and not _is_text(void_note):
            return _error("invalid_argument", "void_note must be a string.", "void_note")
        updated = record.model_copy(deep=True)
        updated.status = "void"
        updated.void_reason_code = void_reason_code
        updated.void_note = void_note
        updated.voided_at_utc = self._now_iso()
        self.config.confirmed_returns[confirmed_return_reference] = updated
        self._append_event(
            "confirmation_voided",
            "confirmed_return",
            confirmed_return_reference,
            f"Confirmed return {confirmed_return_reference} voided with reason {void_reason_code}.",
            case_ref=updated.return_case_reference,
            auth_ref=updated.return_authorisation_reference,
            confirmed_ref=confirmed_return_reference,
        )
        case = self.config.cases.get(updated.return_case_reference)
        payload = self._confirmed_payload(updated)
        payload["success"] = True
        payload["case_status"] = case.status if case is not None else None
        payload["case_reopenable"] = (
            case is not None
            and case.status == "confirmed"
            and self._live_confirmation_for_case(case.return_case_reference) is None
        )
        return payload

    @tool
    def void_return_case(
        self,
        return_case_reference: str,
        void_reason_code: Literal[
            "recorded_against_wrong_case", "confirmed_in_error", "authorisation_later_withdrawn"
        ],
        void_note: Optional[str] = None,
    ) -> dict:
        """Void an open or refused case so it can never support a decision, keeping every record readable.

        Args:
            return_case_reference: Case to void.
            void_reason_code: recorded_against_wrong_case, confirmed_in_error or authorisation_later_withdrawn.
            void_note: Optional clerk explanation stored with the void.

        Returns:
            dict: the case with status void, its void reason and revision, the standing at receipt, and the
            readable lines and decisions, or a refusal naming the offending field.
        """
        if not _is_text(return_case_reference):
            return _error("invalid_argument", "return_case_reference must be a string.", "return_case_reference")
        case = self.config.cases.get(return_case_reference)
        if case is None:
            return _error("case_not_found", "No return case with that reference.", "return_case_reference")
        if self._live_confirmation_for_case(return_case_reference) is not None:
            return _error(
                "live_confirmation_exists",
                "Void the live confirmed return first with void_confirmed_return.",
                "return_case_reference",
            )
        if case.status not in ("open", "refused"):
            return _error(
                "case_not_voidable",
                f"Case {return_case_reference} is {case.status}; only an open or refused case can be voided here.",
                "return_case_reference",
            )
        if not _is_text(void_reason_code) or void_reason_code not in CASE_VOID_REASON_CODES:
            return _error(
                "invalid_void_reason",
                "void_reason_code must be recorded_against_wrong_case, confirmed_in_error or "
                "authorisation_later_withdrawn.",
                "void_reason_code",
            )
        if void_note is not None and not _is_text(void_note):
            return _error("invalid_argument", "void_note must be a string.", "void_note")
        updated = case.model_copy(deep=True)
        updated.status = "void"
        updated.void_reason_code = void_reason_code
        updated.void_note = void_note
        updated.revision = case.revision + 1
        updated.updated_at_utc = self._now_iso()
        snapshot = CaseHeaderRevision(
            revision_key=f"{return_case_reference}#{updated.revision}",
            return_case_reference=return_case_reference,
            revision=updated.revision,
            received_local_date=updated.received_local_date,
            received_local_time=updated.received_local_time,
            returned_by_name=updated.returned_by_name,
            returned_by_relationship=updated.returned_by_relationship,
            package_condition_code=updated.package_condition_code,
            intake_note=updated.intake_note,
            status=updated.status,
            correction_reason_code=void_reason_code,
            recorded_at_utc=updated.updated_at_utc,
        )
        self.config.cases[return_case_reference] = updated
        self.config.case_revisions[snapshot.revision_key] = snapshot
        self._append_event(
            "case_voided",
            "return_case",
            return_case_reference,
            f"Case voided with reason {void_reason_code}.",
            case_ref=return_case_reference,
            auth_ref=updated.return_authorisation_reference,
        )
        payload = self._case_payload(updated)
        payload["success"] = True
        payload["lines"] = [self._line_payload(line) for line in self._lines_for_case(return_case_reference)]
        return payload

    @tool
    def reopen_return_case(
        self,
        return_case_reference: str,
        reason_code: Literal[
            "confirmed_in_error", "refused_in_error", "authorisation_reissued", "evidence_corrected"
        ],
        reopen_note: Optional[str] = None,
    ) -> dict:
        """Reopen a void or refused case, or a case whose confirmation was voided, so a decision can be re-recorded.

        Args:
            return_case_reference: Void or refused case, or a case whose confirmation was voided.
            reason_code: confirmed_in_error, refused_in_error, authorisation_reissued or evidence_corrected.
            reopen_note: Optional clerk explanation stored on the case and the event.

        Returns:
            dict: the case back in status open with its new revision, the live lines and the earlier decisions
            marked not current, or a refusal naming the offending field.
        """
        if not _is_text(return_case_reference):
            return _error("invalid_argument", "return_case_reference must be a string.", "return_case_reference")
        case = self.config.cases.get(return_case_reference)
        if case is None:
            return _error("case_not_found", "No return case with that reference.", "return_case_reference")
        if self._live_confirmation_for_case(return_case_reference) is not None:
            return _error(
                "live_confirmation_exists",
                "This case still holds a live confirmed return; void it with void_confirmed_return first.",
                "return_case_reference",
            )
        reopenable = case.status in ("void", "refused") or (
            case.status == "confirmed" and self._latest_confirmation_for_case(return_case_reference) is not None
        )
        if not reopenable:
            return _error(
                "case_not_reopenable",
                "Only a void or refused case, or a case whose confirmation was voided, can be reopened.",
                "return_case_reference",
            )
        if not _is_text(reason_code) or reason_code not in REOPEN_REASON_CODES:
            return _error(
                "invalid_reopen_reason",
                "reason_code must be confirmed_in_error, refused_in_error, authorisation_reissued or "
                "evidence_corrected.",
                "reason_code",
            )
        if reopen_note is not None and not _is_text(reopen_note):
            return _error("invalid_argument", "reopen_note must be a string.", "reopen_note")
        updated = case.model_copy(deep=True)
        updated.status = "open"
        updated.void_reason_code = None
        updated.void_note = None
        updated.reopen_reason_code = reason_code
        updated.reopen_note = reopen_note
        updated.revision = case.revision + 1
        updated.updated_at_utc = self._now_iso()
        snapshot = CaseHeaderRevision(
            revision_key=f"{return_case_reference}#{updated.revision}",
            return_case_reference=return_case_reference,
            revision=updated.revision,
            received_local_date=updated.received_local_date,
            received_local_time=updated.received_local_time,
            returned_by_name=updated.returned_by_name,
            returned_by_relationship=updated.returned_by_relationship,
            package_condition_code=updated.package_condition_code,
            intake_note=updated.intake_note,
            status=updated.status,
            correction_reason_code=reason_code,
            recorded_at_utc=updated.updated_at_utc,
        )
        self.config.cases[return_case_reference] = updated
        self.config.case_revisions[snapshot.revision_key] = snapshot
        self._append_event(
            "case_reopened",
            "return_case",
            return_case_reference,
            f"Case reopened with reason {reason_code}.",
            case_ref=return_case_reference,
            auth_ref=updated.return_authorisation_reference,
        )
        payload = self._case_payload(updated)
        payload["success"] = True
        return payload

    @tool
    def get_return_case_events(
        self,
        return_case_reference: Optional[str] = None,
        confirmed_return_reference: Optional[str] = None,
        return_authorisation_reference: Optional[str] = None,
    ) -> dict:
        """Read the append-only event trail for a case, a confirmed return or an authorisation.

        Args:
            return_case_reference: Case reference to read events for; supply exactly one subject.
            confirmed_return_reference: Confirmed return reference to read events for.
            return_authorisation_reference: Authorisation reference, including its cases and confirmations.

        Returns:
            dict: subject_type, subject_reference and events oldest first (each with event_id, event_type,
            occurred_at_utc, detail and its parent references), plus total_count, or a refusal naming the field.
        """
        supplied = [
            value
            for value in (
                return_case_reference,
                confirmed_return_reference,
                return_authorisation_reference,
            )
            if value is not None
        ]
        if len(supplied) != 1:
            return _error(
                "missing_subject",
                "Supply exactly one of return_case_reference, confirmed_return_reference or "
                "return_authorisation_reference.",
                "return_case_reference",
            )
        if return_case_reference is not None:
            if not _is_text(return_case_reference):
                return _error(
                    "invalid_argument", "return_case_reference must be a string.", "return_case_reference"
                )
            if return_case_reference not in self.config.cases:
                return _error(
                    "subject_not_found", "No return case with that reference.", "return_case_reference"
                )
            subject_type = "return_case"
            subject_reference = return_case_reference

            def matches(event: ReturnEvent) -> bool:
                return event.return_case_reference == return_case_reference

        elif confirmed_return_reference is not None:
            if not _is_text(confirmed_return_reference):
                return _error(
                    "invalid_argument",
                    "confirmed_return_reference must be a string.",
                    "confirmed_return_reference",
                )
            if confirmed_return_reference not in self.config.confirmed_returns:
                return _error(
                    "subject_not_found",
                    "No confirmed return with that reference.",
                    "confirmed_return_reference",
                )
            subject_type = "confirmed_return"
            subject_reference = confirmed_return_reference

            def matches(event: ReturnEvent) -> bool:
                return event.confirmed_return_reference == confirmed_return_reference

        else:
            if not _is_text(return_authorisation_reference):
                return _error(
                    "invalid_argument",
                    "return_authorisation_reference must be a string.",
                    "return_authorisation_reference",
                )
            if return_authorisation_reference not in self.config.authorisations:
                return _error(
                    "subject_not_found",
                    "No mirrored authorisation with that reference.",
                    "return_authorisation_reference",
                )
            subject_type = "return_authorisation"
            subject_reference = return_authorisation_reference

            def matches(event: ReturnEvent) -> bool:
                return event.return_authorisation_reference == return_authorisation_reference

        events: List[dict] = []
        for event_id in sorted(self.config.events):
            event = self.config.events[event_id]
            if not matches(event):
                continue
            events.append(
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "subject_type": event.subject_type,
                    "subject_reference": event.subject_reference,
                    "occurred_at_utc": event.occurred_at_utc,
                    "detail": event.detail,
                    "return_case_reference": event.return_case_reference,
                    "return_authorisation_reference": event.return_authorisation_reference,
                    "confirmed_return_reference": event.confirmed_return_reference,
                }
            )
        return {
            "success": True,
            "subject_type": subject_type,
            "subject_reference": subject_reference,
            "events": events,
            "total_count": len(events),
        }


TOOL_CLASS = ReturnsDesk
