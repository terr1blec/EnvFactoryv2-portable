"""ClaimsDesk: the Hollis Street parcel shop's issue-report and return-authorisation console."""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/New_York")
UTC = timezone.utc

ISSUE_TYPE_ROWS = [
    {"code": "damaged_in_transit", "meaning": "Item broken or crushed in transit", "claimable": True},
    {"code": "missing_contents", "meaning": "Package delivered short of declared pieces", "claimable": True},
    {"code": "wrong_contents", "meaning": "Delivered item is not the declared item", "claimable": False},
    {"code": "not_delivered", "meaning": "Reported as undelivered", "claimable": False},
]
ISSUE_TYPES = ("damaged_in_transit", "missing_contents", "wrong_contents", "not_delivered")
UPHOLD_REASON_CODES = ("transit_damage_confirmed", "packaging_failure", "contents_missing_in_transit")
REFUSAL_REASON_CODES = (
    "outside_claim_window",
    "shipment_not_delivered",
    "contents_not_as_declared",
    "not_transit_damage",
    "insufficient_evidence",
)
UPHOLD_REASONS_BY_ISSUE = {
    "damaged_in_transit": ("transit_damage_confirmed", "packaging_failure"),
    "missing_contents": ("contents_missing_in_transit",),
    "wrong_contents": (),
    "not_delivered": (),
}
EVIDENCE_KIND_ROWS = [
    {"code": "photo_damage", "damage_evidence": True},
    {"code": "photo_packaging", "damage_evidence": True},
    {"code": "photo_label", "damage_evidence": False},
    {"code": "proof_of_purchase", "damage_evidence": False},
    {"code": "written_statement", "damage_evidence": False},
    {"code": "carrier_inspection", "damage_evidence": True},
]
EVIDENCE_KINDS = tuple(row["code"] for row in EVIDENCE_KIND_ROWS)
DAMAGE_EVIDENCE_KINDS = tuple(row["code"] for row in EVIDENCE_KIND_ROWS if row["damage_evidence"])
LIABILITY_ROWS = [
    {"service_code": "USPS_PRIORITY_MAIL", "carrier": "USPS", "included_liability_usd": 100.0, "insurable": True, "max_insured_usd": 5000.0},
    {"service_code": "USPS_PRIORITY_MAIL_EXPRESS", "carrier": "USPS", "included_liability_usd": 100.0, "insurable": True, "max_insured_usd": 5000.0},
    {"service_code": "UPS_GROUND", "carrier": "UPS", "included_liability_usd": 100.0, "insurable": True, "max_insured_usd": 50000.0},
    {"service_code": "UPS_2ND_DAY_AIR", "carrier": "UPS", "included_liability_usd": 100.0, "insurable": True, "max_insured_usd": 50000.0},
]
LIABILITY = {row["service_code"]: row for row in LIABILITY_ROWS}
FILING_WINDOW_DAYS = 14
AUTHORISATION_VALIDITY_DAYS = 14
TIMEZONE_NAME = "America/New_York"
CURRENCY = "USD"
VOID_REPORT_REASONS = ("wrong_shipment_reference", "recorded_in_error", "duplicate_of_other_claim")
VOID_EVIDENCE_REASONS = ("recorded_in_error", "wrong_claim", "superseded_by_replacement")
WITHDRAWAL_REASONS = ("recipient_request", "new_evidence", "issued_in_error")
REISSUE_REASONS = ("deadline_passed", "items_corrected", "issued_in_error")
RELATIONSHIPS = ("recipient", "sender", "other")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _parse_date_strict(value) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _parse_clock(value) -> Optional[time]:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return None
    try:
        return time(int(value[0:2]), int(value[3:5]))
    except ValueError:
        return None


def _money(value) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class DeclaredLine(BaseModel):
    description: str = Field(description="Declared item description as printed on the label.")
    quantity: int = Field(ge=1, description="Declared piece count for this line.")


class ShipmentFactRecord(BaseModel):
    snapshot_id: str = Field(description="Storage key of this snapshot (shipment reference and revision).")
    shipment_reference: str = Field(description="The shop's own shipment reference.")
    revision: int = Field(ge=1, description="1-based snapshot order; the highest revision is in force.")
    label_version: int = Field(ge=1, description="Label version the counter printed.")
    order_reference: str = Field(description="Seller order reference carried on the label.")
    seller_name: str = Field(description="Seller named on the label.")
    tracking_number: str = Field(description="Carrier tracking number printed on this label version.")
    carrier: Literal["USPS", "UPS"] = Field(description="Carrier the label was issued with.")
    service_code: Literal["USPS_PRIORITY_MAIL", "USPS_PRIORITY_MAIL_EXPRESS", "UPS_GROUND", "UPS_2ND_DAY_AIR"] = Field(
        description="Service level selecting the liability row."
    )
    quoted_amount_usd: float = Field(ge=0, description="USD amount the counter quoted.")
    insurance_amount_usd: Optional[float] = Field(default=None, ge=0, description="Purchased insurance in USD, or null.")
    declared_value_usd: Optional[float] = Field(default=None, ge=0, description="Declared value in USD, or null.")
    declared_contents: List[DeclaredLine] = Field(description="Ordered declared contents lines.")
    label_printed_local_at: str = Field(description="America/New_York local date-time the label was printed.")
    recorded_at_utc: str = Field(description="UTC instant the desk mirrored the snapshot.")


class DeliveryEvidenceRecord(BaseModel):
    read_id: str = Field(description="Storage key of this tracking read.")
    tracking_number: str = Field(description="Carrier tracking number the read belongs to.")
    revision: int = Field(ge=1, description="1-based read order; the highest revision is current.")
    current_status: Literal["collected", "in_transit", "out_for_delivery", "delivered", "exception"] = Field(
        description="Carrier status of this read."
    )
    status_local_at: str = Field(description="America/New_York local date-time of the status event.")
    expected_local_delivery_date: Optional[str] = Field(default=None, description="Expected local delivery date, or null.")
    delivered_local_date: Optional[str] = Field(default=None, description="Delivered local date, or null.")
    delivered_local_time: Optional[str] = Field(default=None, description="Delivered local HH:MM, or null.")
    delivered_recipient_name: Optional[str] = Field(default=None, description="Recipient name recorded on delivery, or null.")
    read_at_utc: str = Field(description="UTC instant the desk mirrored this read.")


class HeaderRevision(BaseModel):
    revision: int = Field(ge=1, description="Header revision number.")
    issue_type: str = Field(description="Issue type held by this revision.")
    reported_by_name: str = Field(description="Reporter name held by this revision.")
    reported_by_phone: str = Field(description="Reporter phone held by this revision.")
    reported_by_relationship: str = Field(description="Reporter relationship held by this revision.")
    reported_local_date: str = Field(description="Reported local date held by this revision.")
    item_description: str = Field(description="Affected item held by this revision.")
    affected_quantity: int = Field(ge=1, description="Affected quantity held by this revision.")
    report_note: Optional[str] = Field(default=None, description="Report note held by this revision.")
    correction_reason: Optional[str] = Field(default=None, description="Why this revision was recorded.")
    changed_at_utc: str = Field(description="UTC instant this revision was recorded.")


class IssueReport(BaseModel):
    claim_reference: str = Field(description="ClaimsDesk-issued claim identifier CLM-NNNNNN.")
    shipment_reference: str = Field(description="Shop shipment reference the report was opened against.")
    label_version: int = Field(ge=1, description="Label version of the snapshot resolved for this claim.")
    tracking_number: str = Field(description="Tracking number resolved from that snapshot.")
    order_reference: str = Field(description="Seller order reference copied from the snapshot.")
    seller_name: str = Field(description="Seller name copied from the snapshot.")
    issue_type: Literal["damaged_in_transit", "missing_contents", "wrong_contents", "not_delivered"] = Field(
        description="Reported issue type."
    )
    reported_by_name: str = Field(description="Name of the person reporting.")
    reported_by_phone: str = Field(description="Contact phone given by the reporter.")
    reported_by_relationship: Literal["recipient", "sender", "other"] = Field(description="Reporter relationship to the parcel.")
    reported_local_date: str = Field(description="America/New_York local date the issue was reported.")
    reported_at_utc: str = Field(description="UTC instant the report was taken.")
    item_description: str = Field(description="The declared item the reporter says was affected.")
    affected_quantity: int = Field(ge=1, description="Number of pieces affected.")
    report_note: Optional[str] = Field(default=None, description="The agent's account of the report, or null.")
    status: Literal["open", "upheld", "refused", "void"] = Field(description="Claim lifecycle status.")
    decision_version: Optional[int] = Field(default=None, description="Current decision version, or null while open.")
    revision: int = Field(ge=1, description="Number of header revisions recorded.")
    void_reason_code: Optional[str] = Field(default=None, description="Void reason code, or null.")
    void_note: Optional[str] = Field(default=None, description="Void explanation, or null.")
    created_at_utc: str = Field(description="UTC instant the report was opened.")
    updated_at_utc: str = Field(description="UTC instant of the last change.")
    header_revisions: List[HeaderRevision] = Field(default_factory=list, description="Retained header revisions.")


class EvidenceItem(BaseModel):
    evidence_reference: str = Field(description="Desk-issued evidence identifier EV-NNNNNN.")
    claim_reference: str = Field(description="The claim the evidence belongs to.")
    kind: Literal[
        "photo_damage", "photo_packaging", "photo_label", "proof_of_purchase", "written_statement", "carrier_inspection"
    ] = Field(description="Evidence kind.")
    description: str = Field(description="What the evidence shows.")
    captured_local_date: Optional[str] = Field(default=None, description="Local date captured, or null.")
    recorded_at_utc: str = Field(description="UTC instant the evidence was recorded.")
    void: bool = Field(default=False, description="True once voided.")
    void_reason_code: Optional[str] = Field(default=None, description="Void reason code, or null.")
    void_note: Optional[str] = Field(default=None, description="Void explanation, or null.")
    voided_at_utc: Optional[str] = Field(default=None, description="UTC instant of voiding, or null.")


class ClaimDecision(BaseModel):
    decision_id: str = Field(description="Storage key of this decision version.")
    decision_version: int = Field(ge=1, description="1-based decision version on the claim.")
    claim_reference: str = Field(description="The claim decided.")
    outcome: Literal["upheld", "refused"] = Field(description="Decision outcome.")
    reason_code: Literal[
        "transit_damage_confirmed",
        "packaging_failure",
        "contents_missing_in_transit",
        "outside_claim_window",
        "shipment_not_delivered",
        "contents_not_as_declared",
        "not_transit_damage",
        "insufficient_evidence",
    ] = Field(description="Closed reason code for the outcome.")
    decision_note: str = Field(description="The agent's reasoning.")
    decided_at_utc: str = Field(description="UTC instant the version was recorded.")
    cited_evidence_refs: List[str] = Field(default_factory=list, description="Evidence references cited.")
    delivered_local_date: Optional[str] = Field(default=None, description="Delivered local date frozen at decision.")
    delivered_local_time: Optional[str] = Field(default=None, description="Delivered local time frozen at decision.")
    delivered_recipient_name: Optional[str] = Field(default=None, description="Delivered recipient frozen at decision.")
    label_version: int = Field(ge=1, description="Label version evaluated.")
    tracking_number: str = Field(description="Tracking number of that label version.")
    authorised_amount_usd: Optional[float] = Field(default=None, ge=0, description="Uphold only: authorised USD ceiling.")
    authorised_items: Optional[List[DeclaredLine]] = Field(default=None, description="Uphold only: authorised items.")
    return_authorisation_reference: Optional[str] = Field(default=None, description="Uphold only: issued authorisation reference.")
    supersedes_decision_version: Optional[int] = Field(default=None, description="Version this one replaced, or null.")


class ReturnAuthorisation(BaseModel):
    return_authorisation_reference: str = Field(description="Desk-issued authorisation identifier RA-NNNNNN.")
    claim_reference: str = Field(description="The claim whose upheld decision issued it.")
    shipment_reference: str = Field(description="Shop shipment reference of the claim.")
    tracking_number: str = Field(description="Tracking number of the label version evaluated.")
    order_reference: str = Field(description="Seller order reference the authorisation travels with.")
    authorised_items: List[DeclaredLine] = Field(description="Items the return counter may accept.")
    authorised_amount_usd: float = Field(ge=0, description="Authorised USD ceiling.")
    issued_local_date: str = Field(description="America/New_York local date of issue.")
    deadline_local_date: str = Field(description="Local date the authorisation stops accepting returns, inclusive.")
    status: Literal["live", "withdrawn", "superseded"] = Field(description="Stored lifecycle status.")
    superseded_by_reference: Optional[str] = Field(default=None, description="Replacement reference when superseded by a reissue.")
    supersedes_return_authorisation_reference: Optional[str] = Field(default=None, description="Reference this one replaced.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Withdrawal reason code, or null.")
    withdrawal_note: Optional[str] = Field(default=None, description="Withdrawal explanation, or null.")
    reissue_reason_code: Optional[str] = Field(default=None, description="Reissue reason code, or null.")
    reissue_note: Optional[str] = Field(default=None, description="Reissue explanation, or null.")
    issued_at_utc: str = Field(description="UTC instant of issue.")
    updated_at_utc: str = Field(description="UTC instant of the last status change.")


class ClaimEvent(BaseModel):
    event_id: str = Field(description="Monotonic desk identifier EVT-NNNNNN.")
    claim_reference: str = Field(description="The claim the event belongs to.")
    event_type: Literal[
        "report_created",
        "report_updated",
        "report_voided",
        "evidence_added",
        "evidence_voided",
        "decision_recorded",
        "decision_superseded",
        "authorisation_issued",
        "authorisation_reissued",
        "authorisation_withdrawn",
    ] = Field(description="Event type.")
    occurred_at_utc: str = Field(description="UTC instant of the event.")
    detail: Dict[str, Union[str, int, List[str]]] = Field(default_factory=dict, description="Event-specific fields.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current UTC instant owned by the runtime.")
    shipment_facts: Dict[str, ShipmentFactRecord] = Field(default_factory=dict, description="Mirrored label snapshots.")
    delivery_evidence: Dict[str, DeliveryEvidenceRecord] = Field(default_factory=dict, description="Mirrored tracking reads.")
    claims: Dict[str, IssueReport] = Field(default_factory=dict, description="Issue reports by claim reference.")
    evidence: Dict[str, EvidenceItem] = Field(default_factory=dict, description="Evidence items by evidence reference.")
    decisions: Dict[str, ClaimDecision] = Field(default_factory=dict, description="Decision versions by decision id.")
    return_authorisations: Dict[str, ReturnAuthorisation] = Field(default_factory=dict, description="Return authorisations.")
    claim_events: Dict[str, ClaimEvent] = Field(default_factory=dict, description="Append-only claim audit events.")
    claim_seq: int = Field(default=0, description="Last issued claim number.")
    evidence_seq: int = Field(default=0, description="Last issued evidence number.")
    authorisation_seq: int = Field(default=0, description="Last issued authorisation number.")
    event_seq: int = Field(default=0, description="Last issued event number.")


DATABASE_SCHEMA = [
    DeclaredLine,
    ShipmentFactRecord,
    DeliveryEvidenceRecord,
    HeaderRevision,
    IssueReport,
    EvidenceItem,
    ClaimDecision,
    ReturnAuthorisation,
    ClaimEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/shipment_facts",
        "/delivery_evidence",
        "/claims",
        "/evidence",
        "/decisions",
        "/return_authorisations",
        "/claim_events",
    ],
    "advance": ["/shipment_facts", "/delivery_evidence"],
    "protected": [
        "/shipment_facts/*/snapshot_id",
        "/delivery_evidence/*/read_id",
        "/claims/*/claim_reference",
        "/evidence/*/evidence_reference",
        "/return_authorisations/*/return_authorisation_reference",
        "/claim_events/*/event_id",
    ],
    "collections": {
        "/shipment_facts": {"key": "snapshot_id"},
        "/delivery_evidence": {"key": "read_id"},
        "/claims": {"key": "claim_reference", "counter": "/claim_seq", "counter_pattern": r"CLM-(\d{6})"},
        "/evidence": {"key": "evidence_reference", "counter": "/evidence_seq", "counter_pattern": r"EV-(\d{6})"},
        "/return_authorisations": {
            "key": "return_authorisation_reference",
            "counter": "/authorisation_seq",
            "counter_pattern": r"RA-(\d{6})",
        },
        "/claim_events": {"key": "event_id", "counter": "/event_seq", "counter_pattern": r"EVT-(\d{6})"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for Seed/Advance edits: links between rows and derived copies only."""
    snapshots = after.get("shipment_facts") or {}
    claims = after.get("claims") or {}
    evidence = after.get("evidence") or {}
    decisions = after.get("decisions") or {}
    authorisations = after.get("return_authorisations") or {}
    events = after.get("claim_events") or {}

    by_shipment: Dict[str, List[dict]] = {}
    for key, row in snapshots.items():
        if row.get("snapshot_id") != key:
            raise ValueError(f"shipment_facts[{key}].snapshot_id must equal its row key {key!r}")
        by_shipment.setdefault(row["shipment_reference"], []).append(row)

    declared_by_shipment: Dict[str, Dict[str, int]] = {}
    for shipment, rows in by_shipment.items():
        latest = sorted(rows, key=lambda r: r["revision"])[-1]
        declared = {}
        for line in latest["declared_contents"]:
            declared[line["description"].strip().casefold()] = line["quantity"]
        declared_by_shipment[shipment] = declared

    live_by_shipment: Dict[str, str] = {}
    for key, claim in claims.items():
        if claim.get("claim_reference") != key:
            raise ValueError(f"claims[{key}].claim_reference must equal its row key {key!r}")
        shipment = claim["shipment_reference"]
        rows = by_shipment.get(shipment)
        if not rows:
            raise ValueError(
                f"claims[{key}].shipment_reference {shipment!r} has no mirrored label snapshot; add a /shipment_facts row for it"
            )
        accepted = sorted({row["tracking_number"] for row in rows})
        if claim["tracking_number"] not in accepted:
            raise ValueError(
                f"claims[{key}].tracking_number {claim['tracking_number']!r} is not a mirrored label tracking number for "
                f"{shipment!r}; accepted values: {accepted}"
            )
        if claim["status"] in ("open", "upheld"):
            other = live_by_shipment.get(shipment)
            if other is not None:
                raise ValueError(
                    f"claims[{key}] is live on {shipment!r} but claims[{other}] is already live; only one live claim per shipment reference"
                )
            live_by_shipment[shipment] = key
        version = claim.get("decision_version")
        if version is not None and f"{key}#{version}" not in decisions:
            raise ValueError(f"claims[{key}].decision_version {version} has no decision row decisions[{key}#{version}]")

    for key, item in evidence.items():
        if item["claim_reference"] not in claims:
            raise ValueError(f"evidence[{key}].claim_reference {item['claim_reference']!r} does not name a claim row")

    for key, decision in decisions.items():
        if decision["claim_reference"] not in claims:
            raise ValueError(f"decisions[{key}].claim_reference {decision['claim_reference']!r} does not name a claim row")
        ref = decision.get("return_authorisation_reference")
        if ref is not None and ref not in authorisations:
            raise ValueError(f"decisions[{key}].return_authorisation_reference {ref!r} does not name an authorisation row")

    live_ra_by_claim: Dict[str, str] = {}
    for key, ra in authorisations.items():
        claim_reference = ra["claim_reference"]
        if claim_reference not in claims:
            raise ValueError(f"return_authorisations[{key}].claim_reference {claim_reference!r} does not name a claim row")
        if ra["status"] == "live":
            other = live_ra_by_claim.get(claim_reference)
            if other is not None:
                raise ValueError(
                    f"return_authorisations[{key}] is live for {claim_reference} but {other} is already live; "
                    "only one authorisation per claim may accept returns"
                )
            live_ra_by_claim[claim_reference] = key
        declared = declared_by_shipment.get(ra["shipment_reference"], {})
        for line in ra["authorised_items"]:
            quantity = declared.get(line["description"].strip().casefold())
            if quantity is None:
                raise ValueError(
                    f"return_authorisations[{key}].authorised_items description {line['description']!r} is not a declared "
                    f"content of {ra['shipment_reference']!r}; accepted descriptions: {sorted(declared)}"
                )
            if line["quantity"] > quantity:
                raise ValueError(
                    f"return_authorisations[{key}].authorised_items quantity {line['quantity']} exceeds the declared "
                    f"quantity {quantity} for {line['description']!r}"
                )

    for key, event in events.items():
        if event["claim_reference"] not in claims:
            raise ValueError(f"claim_events[{key}].claim_reference {event['claim_reference']!r} does not name a claim row")


class ClaimsDesk:
    """The shop's customer-service issue-report and return-authorisation console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        parsed = datetime.fromisoformat(self.config.current_time)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    def _now_iso(self) -> str:
        return self._now().isoformat()

    def _today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _local_date_of(self, instant: datetime) -> date:
        return instant.astimezone(LOCAL_TZ).date()

    @staticmethod
    def _error(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"success": False, "error": error}

    def _next_id(self, seq_attr: str, prefix: str, taken) -> str:
        number = getattr(self.config, seq_attr)
        while True:
            number += 1
            candidate = f"{prefix}-{number:06d}"
            if candidate not in taken:
                setattr(self.config, seq_attr, number)
                return candidate

    def _snapshots_for(self, shipment_reference: str) -> List[ShipmentFactRecord]:
        rows = [s for s in self.config.shipment_facts.values() if s.shipment_reference == shipment_reference]
        rows.sort(key=lambda s: s.revision)
        return rows

    def _snapshot_in_force(self, shipment_reference: str) -> Optional[ShipmentFactRecord]:
        rows = self._snapshots_for(shipment_reference)
        return rows[-1] if rows else None

    def _current_read(self, tracking_number: str) -> Optional[DeliveryEvidenceRecord]:
        rows = [d for d in self.config.delivery_evidence.values() if d.tracking_number == tracking_number]
        rows.sort(key=lambda d: d.revision)
        return rows[-1] if rows else None

    def _live_claim(self, shipment_reference: str) -> Optional[IssueReport]:
        rows = [
            c
            for c in self.config.claims.values()
            if c.shipment_reference == shipment_reference and c.status in ("open", "upheld")
        ]
        rows.sort(key=lambda c: c.claim_reference)
        return rows[-1] if rows else None

    def _decisions_of(self, claim_reference: str) -> List[ClaimDecision]:
        rows = [d for d in self.config.decisions.values() if d.claim_reference == claim_reference]
        rows.sort(key=lambda d: d.decision_version)
        return rows

    def _evidence_of(self, claim_reference: str) -> List[EvidenceItem]:
        rows = [e for e in self.config.evidence.values() if e.claim_reference == claim_reference]
        rows.sort(key=lambda e: e.evidence_reference)
        return rows

    def _authorisations_of(self, claim_reference: str) -> List[ReturnAuthorisation]:
        rows = [r for r in self.config.return_authorisations.values() if r.claim_reference == claim_reference]
        rows.sort(key=lambda r: r.return_authorisation_reference)
        return rows

    def _standing(self, authorisation: ReturnAuthorisation) -> str:
        if authorisation.status == "withdrawn":
            return "withdrawn"
        if authorisation.status == "superseded":
            return "superseded"
        deadline = date.fromisoformat(authorisation.deadline_local_date)
        return "live" if self._today() <= deadline else "expired"

    def _authorised_amount(self, snapshot: ShipmentFactRecord) -> float:
        row = LIABILITY[snapshot.service_code]
        included = Decimal(str(row["included_liability_usd"]))
        insurance = Decimal(str(snapshot.insurance_amount_usd or 0.0))
        maximum = Decimal(str(row["max_insured_usd"]))
        coverage = included + insurance
        if coverage > maximum:
            coverage = maximum
        quoted = Decimal(str(snapshot.quoted_amount_usd))
        amount = quoted if quoted < coverage else coverage
        return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    @staticmethod
    def _match_line(snapshot: ShipmentFactRecord, item_description: str) -> Optional[DeclaredLine]:
        target = (item_description or "").strip().casefold()
        if not target:
            return None
        for line in snapshot.declared_contents:
            if line.description.strip().casefold() == target:
                return line
        return None

    def _record_event(self, claim_reference: str, event_type: str, detail: Dict[str, Union[str, int, List[str]]]) -> ClaimEvent:
        event_id = self._next_id("event_seq", "EVT", set(self.config.claim_events.keys()))
        event = ClaimEvent(
            event_id=event_id,
            claim_reference=claim_reference,
            event_type=event_type,
            occurred_at_utc=self._now_iso(),
            detail=detail,
        )
        self.config.claim_events[event_id] = event
        return event

    def _supersede_live_authorisations(self, claim_reference: str, replacement: Optional[str] = None) -> List[ReturnAuthorisation]:
        superseded = []
        for authorisation in self._authorisations_of(claim_reference):
            if authorisation.status == "live":
                authorisation.status = "superseded"
                authorisation.superseded_by_reference = replacement
                authorisation.updated_at_utc = self._now_iso()
                superseded.append(authorisation)
        return superseded

    # ------------------------------------------------------------- serializers
    @staticmethod
    def _snapshot_dict(record: ShipmentFactRecord) -> dict:
        return {
            "shipment_reference": record.shipment_reference,
            "revision": record.revision,
            "label_version": record.label_version,
            "order_reference": record.order_reference,
            "seller_name": record.seller_name,
            "tracking_number": record.tracking_number,
            "carrier": record.carrier,
            "service_code": record.service_code,
            "quoted_amount_usd": record.quoted_amount_usd,
            "insurance_amount_usd": record.insurance_amount_usd,
            "declared_value_usd": record.declared_value_usd,
            "declared_contents": [
                {"description": line.description, "quantity": line.quantity} for line in record.declared_contents
            ],
            "label_printed_local_at": record.label_printed_local_at,
            "recorded_at_utc": record.recorded_at_utc,
        }

    @staticmethod
    def _delivery_dict(record: DeliveryEvidenceRecord) -> dict:
        return {
            "tracking_number": record.tracking_number,
            "revision": record.revision,
            "current_status": record.current_status,
            "status_local_at": record.status_local_at,
            "expected_local_delivery_date": record.expected_local_delivery_date,
            "delivered_local_date": record.delivered_local_date,
            "delivered_local_time": record.delivered_local_time,
            "delivered_recipient_name": record.delivered_recipient_name,
            "read_at_utc": record.read_at_utc,
        }

    @staticmethod
    def _claim_dict(claim: IssueReport) -> dict:
        return {
            "claim_reference": claim.claim_reference,
            "shipment_reference": claim.shipment_reference,
            "label_version": claim.label_version,
            "tracking_number": claim.tracking_number,
            "order_reference": claim.order_reference,
            "seller_name": claim.seller_name,
            "issue_type": claim.issue_type,
            "reported_by_name": claim.reported_by_name,
            "reported_by_phone": claim.reported_by_phone,
            "reported_by_relationship": claim.reported_by_relationship,
            "reported_local_date": claim.reported_local_date,
            "reported_at_utc": claim.reported_at_utc,
            "item_description": claim.item_description,
            "affected_quantity": claim.affected_quantity,
            "report_note": claim.report_note,
            "status": claim.status,
            "decision_version": claim.decision_version,
            "revision": claim.revision,
            "void_reason_code": claim.void_reason_code,
            "void_note": claim.void_note,
            "created_at_utc": claim.created_at_utc,
            "updated_at_utc": claim.updated_at_utc,
        }

    @staticmethod
    def _evidence_dict(item: EvidenceItem) -> dict:
        return {
            "evidence_reference": item.evidence_reference,
            "claim_reference": item.claim_reference,
            "kind": item.kind,
            "description": item.description,
            "captured_local_date": item.captured_local_date,
            "recorded_at_utc": item.recorded_at_utc,
            "void": item.void,
            "void_reason_code": item.void_reason_code,
            "void_note": item.void_note,
            "voided_at_utc": item.voided_at_utc,
        }

    @staticmethod
    def _decision_dict(decision: ClaimDecision) -> dict:
        return {
            "decision_version": decision.decision_version,
            "outcome": decision.outcome,
            "reason_code": decision.reason_code,
            "decision_note": decision.decision_note,
            "decided_at_utc": decision.decided_at_utc,
            "cited_evidence_refs": list(decision.cited_evidence_refs),
            "delivered_local_date": decision.delivered_local_date,
            "delivered_local_time": decision.delivered_local_time,
            "delivered_recipient_name": decision.delivered_recipient_name,
            "label_version": decision.label_version,
            "tracking_number": decision.tracking_number,
            "authorised_amount_usd": decision.authorised_amount_usd,
            "authorised_items": (
                None
                if decision.authorised_items is None
                else [{"description": line.description, "quantity": line.quantity} for line in decision.authorised_items]
            ),
            "return_authorisation_reference": decision.return_authorisation_reference,
            "supersedes_decision_version": decision.supersedes_decision_version,
        }

    def _authorisation_dict(self, authorisation: ReturnAuthorisation) -> dict:
        standing = self._standing(authorisation)
        return {
            "return_authorisation_reference": authorisation.return_authorisation_reference,
            "claim_reference": authorisation.claim_reference,
            "shipment_reference": authorisation.shipment_reference,
            "tracking_number": authorisation.tracking_number,
            "order_reference": authorisation.order_reference,
            "authorised_items": [
                {"description": line.description, "quantity": line.quantity} for line in authorisation.authorised_items
            ],
            "authorised_amount_usd": authorisation.authorised_amount_usd,
            "issued_local_date": authorisation.issued_local_date,
            "deadline_local_date": authorisation.deadline_local_date,
            "status": authorisation.status,
            "standing": standing,
            "accepting_returns": standing == "live",
            "superseded_by_reference": authorisation.superseded_by_reference,
            "supersedes_return_authorisation_reference": authorisation.supersedes_return_authorisation_reference,
            "withdrawal_reason_code": authorisation.withdrawal_reason_code,
            "withdrawal_note": authorisation.withdrawal_note,
            "reissue_reason_code": authorisation.reissue_reason_code,
            "reissue_note": authorisation.reissue_note,
            "issued_at_utc": authorisation.issued_at_utc,
            "updated_at_utc": authorisation.updated_at_utc,
        }

    @staticmethod
    def _event_dict(event: ClaimEvent) -> dict:
        return {
            "event_id": event.event_id,
            "claim_reference": event.claim_reference,
            "event_type": event.event_type,
            "occurred_at_utc": event.occurred_at_utc,
            "detail": dict(event.detail),
        }

    def _evidence_support(self, claim: IssueReport) -> str:
        decisions = self._decisions_of(claim.claim_reference)
        if not decisions:
            return "not_applicable"
        latest = decisions[-1]
        if latest.outcome != "upheld":
            return "not_applicable"
        for reference in latest.cited_evidence_refs:
            item = self.config.evidence.get(reference)
            if item is not None and not item.void and item.kind in DAMAGE_EVIDENCE_KINDS:
                return "supported"
        return "unsupported"

    # -------------------------------------------------- decision evaluation
    def _validate_citations(self, claim: IssueReport, cited) -> Optional[dict]:
        if cited is None:
            return None
        if not isinstance(cited, list) or not all(isinstance(ref, str) for ref in cited):
            return self._error("invalid_cited_evidence_refs", "cited_evidence_refs must be an array of evidence references", "cited_evidence_refs")
        for ref in cited:
            item = self.config.evidence.get(ref)
            if item is None:
                return self._error("evidence_not_found", f"no evidence item exists with reference {ref!r}", "cited_evidence_refs")
            if item.claim_reference != claim.claim_reference:
                return self._error("evidence_wrong_claim", f"evidence {ref!r} belongs to claim {item.claim_reference!r}", "cited_evidence_refs")
            if item.void:
                return self._error("evidence_is_void", f"evidence {ref!r} is void and cannot support a decision", "cited_evidence_refs")
        return None

    def _evaluate_uphold(self, claim: IssueReport, reason_code, decision_note, cited) -> dict:
        if not isinstance(decision_note, str) or not decision_note.strip():
            return {"error": self._error("invalid_decision_note", "decision_note must be a non-blank string", "decision_note")}
        snapshot = self._snapshot_in_force(claim.shipment_reference)
        if snapshot is None:
            return {"error": self._error("shipment_reference_unresolved", "no label snapshot is mirrored for this shipment reference", "claim_reference")}
        delivery = self._current_read(snapshot.tracking_number)
        if delivery is None or delivery.current_status != "delivered" or not delivery.delivered_local_date \
                or not delivery.delivered_local_time or not delivery.delivered_recipient_name:
            return {"error": self._error(
                "shipment_not_delivered",
                "no delivered tracking read with a local date and time is mirrored for this shipment; refuse the claim instead",
                "claim_reference",
            )}
        delivered_date = date.fromisoformat(delivery.delivered_local_date)
        reported = date.fromisoformat(claim.reported_local_date)
        window_close = delivered_date + timedelta(days=FILING_WINDOW_DAYS)
        if reported < delivered_date or reported > window_close:
            return {"error": self._error(
                "outside_claim_window",
                f"reported_local_date {claim.reported_local_date} is outside {delivered_date.isoformat()} to {window_close.isoformat()}; refuse the claim instead",
                "claim_reference",
            )}
        line = self._match_line(snapshot, claim.item_description)
        if line is None or claim.affected_quantity > line.quantity:
            return {"error": self._error(
                "contents_not_as_declared",
                "the reported item and quantity are not on the label's declared contents; refuse the claim instead",
                "claim_reference",
            )}
        allowed = UPHOLD_REASONS_BY_ISSUE.get(claim.issue_type, ())
        if reason_code not in allowed:
            return {"error": self._error(
                "invalid_reason_code",
                f"reason_code for issue type {claim.issue_type} must be one of {', '.join(allowed) or 'none (this issue type cannot be upheld)'}",
                "reason_code",
            )}
        citation_error = self._validate_citations(claim, cited)
        if citation_error is not None:
            return {"error": citation_error}
        damage_cited = False
        for ref in cited or []:
            item = self.config.evidence[ref]
            if item.kind in DAMAGE_EVIDENCE_KINDS and not item.void:
                damage_cited = True
        if not damage_cited:
            return {"error": self._error(
                "insufficient_evidence",
                "cite at least one live evidence item of kind photo_damage, photo_packaging or carrier_inspection from this claim",
                "cited_evidence_refs",
            )}
        return {
            "snapshot": snapshot,
            "delivery": delivery,
            "line": line,
            "amount": self._authorised_amount(snapshot),
        }

    def _evaluate_refusal(self, claim: IssueReport, reason_code, decision_note, cited) -> dict:
        if not isinstance(decision_note, str) or not decision_note.strip():
            return {"error": self._error("invalid_decision_note", "decision_note must be a non-blank string", "decision_note")}
        if reason_code not in REFUSAL_REASON_CODES:
            return {"error": self._error(
                "invalid_reason_code",
                "reason_code must be one of " + ", ".join(REFUSAL_REASON_CODES),
                "reason_code",
            )}
        citation_error = self._validate_citations(claim, cited)
        if citation_error is not None:
            return {"error": citation_error}
        snapshot = self._snapshot_in_force(claim.shipment_reference)
        if snapshot is None:
            return {"error": self._error("shipment_reference_unresolved", "no label snapshot is mirrored for this shipment reference", "claim_reference")}
        delivery = self._current_read(snapshot.tracking_number)
        return {"snapshot": snapshot, "delivery": delivery}

    def _issue_authorisation(self, claim: IssueReport, snapshot: ShipmentFactRecord, line: DeclaredLine,
                             quantity: int, amount: float,
                             supersedes: Optional[str] = None, reissue_reason: Optional[str] = None,
                             reissue_note: Optional[str] = None) -> ReturnAuthorisation:
        reference = self._next_id("authorisation_seq", "RA", set(self.config.return_authorisations.keys()))
        today = self._today()
        now_iso = self._now_iso()
        authorisation = ReturnAuthorisation(
            return_authorisation_reference=reference,
            claim_reference=claim.claim_reference,
            shipment_reference=claim.shipment_reference,
            tracking_number=snapshot.tracking_number,
            order_reference=snapshot.order_reference,
            authorised_items=[DeclaredLine(description=line.description, quantity=quantity)],
            authorised_amount_usd=amount,
            issued_local_date=today.isoformat(),
            deadline_local_date=(today + timedelta(days=AUTHORISATION_VALIDITY_DAYS)).isoformat(),
            status="live",
            supersedes_return_authorisation_reference=supersedes,
            reissue_reason_code=reissue_reason,
            reissue_note=reissue_note,
            issued_at_utc=now_iso,
            updated_at_utc=now_iso,
        )
        self.config.return_authorisations[reference] = authorisation
        return authorisation

    # -------------------------------------------------------------- public tools
    @tool
    def get_reference_data(self) -> dict:
        """Returns every closed catalog and policy value the desk decides with.

        Returns the issue types, refusal and uphold reason codes, evidence kinds with their
        damage-evidence flag, the service liability table (carrier, included liability USD,
        insurable, maximum insured USD, flagged unverified) and the policy block (14-day filing
        window from the delivered local date, 14-day authorisation validity, timezone, currency).
        """
        return {
            "issue_types": [dict(row) for row in ISSUE_TYPE_ROWS],
            "refusal_reason_codes": list(REFUSAL_REASON_CODES),
            "uphold_reason_codes": list(UPHOLD_REASON_CODES),
            "evidence_kinds": [dict(row) for row in EVIDENCE_KIND_ROWS],
            "service_liability_table": [dict(row) for row in LIABILITY_ROWS],
            "policy": {
                "filing_window_days": FILING_WINDOW_DAYS,
                "authorisation_validity_days": AUTHORISATION_VALIDITY_DAYS,
                "timezone": TIMEZONE_NAME,
                "currency": CURRENCY,
                "liability_figures_verified": False,
            },
        }

    @tool
    def record_shipment_facts(
        self,
        shipment_reference: str,
        order_reference: str,
        seller_name: str,
        label_version: int,
        tracking_number: str,
        carrier: str,
        service_code: str,
        quoted_amount_usd: float,
        declared_contents: List[Dict[str, Union[str, int]]],
        label_printed_local_at: str,
        insurance_amount_usd: Optional[float] = None,
        declared_value_usd: Optional[float] = None,
    ) -> dict:
        """Mirrors the label facts the counter clerk read out for one shop shipment reference.

        Appends an immutable snapshot (revision 1, or the next revision when the counter printed a
        replacement label version); the highest revision is the snapshot in force and earlier ones
        stay readable. Refuses a blank reference, a carrier that does not match the service row, an
        insurance amount above the service maximum, a negative amount, empty declared contents, a
        label printed later than the current instant, a label version that does not rise above the
        highest mirrored one, or a tracking number reused from the version it replaces.

        Args:
            shipment_reference: The shop's own shipment reference from the counter receipt.
            order_reference: Seller order reference recorded on the label, for example FC-2291.
            seller_name: Seller named on the label, for example Fernwood Ceramics.
            label_version: Label version the counter printed; must rise above any mirrored version.
            tracking_number: Carrier tracking number printed on this label version.
            carrier: USPS or UPS, matching the carrier the liability table assigns to service_code.
            service_code: One of USPS_PRIORITY_MAIL, USPS_PRIORITY_MAIL_EXPRESS, UPS_GROUND, UPS_2ND_DAY_AIR.
            quoted_amount_usd: USD amount the counter quoted; the upper bound of any uphold amount.
            declared_contents: Ordered lines, each {"description": string, "quantity": integer >= 1}.
            label_printed_local_at: America/New_York local date-time the label was printed, for
                example 2026-07-20T10:42:00-04:00; not later than the current instant.
            insurance_amount_usd: Purchased insurance in USD, or null when none was bought.
            declared_value_usd: Declared value in USD, or null when the counter recorded none.

        Returns:
            The stored snapshot with its revision, label facts and recorded_at_utc, or a refusal
            naming the offending field.
        """
        if not isinstance(shipment_reference, str) or not shipment_reference.strip():
            return self._error("invalid_shipment_reference", "shipment_reference must be a non-blank string", "shipment_reference")
        for field_name, value in (("order_reference", order_reference), ("seller_name", seller_name)):
            if not isinstance(value, str) or not value.strip():
                return self._error(f"invalid_{field_name}", f"{field_name} must be a non-blank string", field_name)
        if not isinstance(tracking_number, str) or not tracking_number.strip():
            return self._error("invalid_tracking_number", "tracking_number must be a non-blank string", "tracking_number")
        if not _is_int(label_version) or label_version < 1:
            return self._error("invalid_label_version", "label_version must be an integer of at least 1", "label_version")
        if carrier not in ("USPS", "UPS"):
            return self._error("invalid_carrier", "carrier must be USPS or UPS", "carrier")
        row = LIABILITY.get(service_code) if isinstance(service_code, str) else None
        if row is None:
            return self._error(
                "invalid_service_code",
                "service_code must be one of " + ", ".join(row["service_code"] for row in LIABILITY_ROWS),
                "service_code",
            )
        if row["carrier"] != carrier:
            return self._error(
                "carrier_service_mismatch",
                f"service_code {service_code} belongs to {row['carrier']}, not {carrier}",
                "carrier",
            )
        if not _is_number(quoted_amount_usd) or float(quoted_amount_usd) < 0:
            return self._error("invalid_quoted_amount", "quoted_amount_usd must be a finite number of at least 0", "quoted_amount_usd")
        for field_name, value in (("insurance_amount_usd", insurance_amount_usd), ("declared_value_usd", declared_value_usd)):
            if value is not None and (not _is_number(value) or float(value) < 0):
                return self._error(f"invalid_{field_name}", f"{field_name} must be a finite number of at least 0, or null", field_name)
        if insurance_amount_usd is not None and float(insurance_amount_usd) > row["max_insured_usd"]:
            return self._error(
                "insurance_exceeds_service_maximum",
                f"insurance_amount_usd may not exceed {row['max_insured_usd']:.0f} for {service_code}",
                "insurance_amount_usd",
            )
        if not isinstance(declared_contents, list) or not declared_contents:
            return self._error("invalid_declared_contents", "declared_contents must be a non-empty array of lines", "declared_contents")
        lines: List[DeclaredLine] = []
        for index, entry in enumerate(declared_contents):
            if not isinstance(entry, dict):
                return self._error("invalid_declared_contents", f"declared_contents[{index}] must be an object", "declared_contents")
            description = entry.get("description")
            quantity = entry.get("quantity")
            if not isinstance(description, str) or not description.strip():
                return self._error(
                    "invalid_declared_contents",
                    f"declared_contents[{index}].description must be a non-blank string",
                    "declared_contents",
                )
            if not _is_int(quantity) or quantity < 1:
                return self._error(
                    "invalid_declared_contents",
                    f"declared_contents[{index}].quantity must be an integer of at least 1",
                    "declared_contents",
                )
            lines.append(DeclaredLine(description=description, quantity=quantity))
        printed_at = _parse_instant(label_printed_local_at)
        if printed_at is None:
            return self._error(
                "invalid_label_printed_local_at",
                "label_printed_local_at must be an ISO date-time with an offset, for example 2026-07-20T10:42:00-04:00",
                "label_printed_local_at",
            )
        if printed_at > self._now():
            return self._error(
                "label_printed_in_future",
                "label_printed_local_at may not be later than the current instant",
                "label_printed_local_at",
            )
        prior = self._snapshots_for(shipment_reference)
        if prior:
            highest = prior[-1]
            if label_version <= highest.label_version:
                return self._error(
                    "invalid_label_version",
                    f"label_version must be higher than {highest.label_version}, the version already mirrored for this shipment reference",
                    "label_version",
                )
            if tracking_number == highest.tracking_number:
                return self._error(
                    "tracking_number_reused",
                    "a replacement label version must carry a different tracking number from the version it replaces",
                    "tracking_number",
                )
        revision = len(prior) + 1
        record = ShipmentFactRecord(
            snapshot_id=f"{shipment_reference}#{revision}",
            shipment_reference=shipment_reference,
            revision=revision,
            label_version=label_version,
            order_reference=order_reference,
            seller_name=seller_name,
            tracking_number=tracking_number,
            carrier=carrier,
            service_code=service_code,
            quoted_amount_usd=_money(quoted_amount_usd),
            insurance_amount_usd=None if insurance_amount_usd is None else _money(insurance_amount_usd),
            declared_value_usd=None if declared_value_usd is None else _money(declared_value_usd),
            declared_contents=lines,
            label_printed_local_at=label_printed_local_at,
            recorded_at_utc=self._now_iso(),
        )
        self.config.shipment_facts[record.snapshot_id] = record
        return self._snapshot_dict(record)

    @tool
    def record_delivery_evidence(
        self,
        tracking_number: str,
        current_status: str,
        status_local_at: str,
        expected_local_delivery_date: Optional[str] = None,
        delivered_local_date: Optional[str] = None,
        delivered_local_time: Optional[str] = None,
        delivered_recipient_name: Optional[str] = None,
    ) -> dict:
        """Mirrors the carrier's tracking read for one tracking number as a new revision.

        The tracking number must already appear on a mirrored label snapshot. A delivered read
        requires the local date, HH:MM time and recipient name, and its status_local_at must match
        that date and time; a non-delivered read may not carry delivered fields, and a tracking
        number already delivered cannot be turned back to a non-delivered status. Earlier
        revisions stay readable and the highest revision is the current read.

        Args:
            tracking_number: Carrier tracking number from a mirrored label snapshot.
            current_status: One of collected, in_transit, out_for_delivery, delivered, exception.
            status_local_at: America/New_York local date-time of the status event, for example
                2026-07-23T13:26:00-04:00; not later than the current instant.
            expected_local_delivery_date: Local calendar date YYYY-MM-DD the carrier expects, or null.
            delivered_local_date: Local date YYYY-MM-DD of delivery; required when delivered.
            delivered_local_time: Local delivery time HH:MM; required when delivered.
            delivered_recipient_name: Recipient name recorded on delivery; required when delivered.

        Returns:
            The stored read with its revision and delivered facts, or a refusal naming the
            offending field.
        """
        if not isinstance(tracking_number, str) or not tracking_number.strip():
            return self._error("invalid_tracking_number", "tracking_number must be a non-blank string", "tracking_number")
        known = any(s.tracking_number == tracking_number for s in self.config.shipment_facts.values())
        if not known:
            return self._error(
                "unknown_tracking_number",
                "this tracking number does not appear on any mirrored label snapshot; record the shipment facts first",
                "tracking_number",
            )
        statuses = ("collected", "in_transit", "out_for_delivery", "delivered", "exception")
        if current_status not in statuses:
            return self._error("invalid_status", "current_status must be one of " + ", ".join(statuses), "current_status")
        status_at = _parse_instant(status_local_at)
        if status_at is None:
            return self._error(
                "invalid_status_local_at",
                "status_local_at must be an ISO date-time with an offset, for example 2026-07-23T13:26:00-04:00",
                "status_local_at",
            )
        if status_at > self._now():
            return self._error("status_in_future", "status_local_at may not be later than the current instant", "status_local_at")
        if expected_local_delivery_date is not None and _parse_date_strict(expected_local_delivery_date) is None:
            return self._error(
                "invalid_expected_local_delivery_date",
                "expected_local_delivery_date must be a calendar date in YYYY-MM-DD form, or null",
                "expected_local_delivery_date",
            )
        if current_status == "delivered":
            if _parse_date_strict(delivered_local_date) is None:
                return self._error(
                    "delivered_fields_required",
                    "a delivered read requires delivered_local_date, delivered_local_time and delivered_recipient_name",
                    "delivered_local_date",
                )
            clock = _parse_clock(delivered_local_time)
            if clock is None:
                return self._error(
                    "delivered_fields_required",
                    "a delivered read requires delivered_local_time in HH:MM form",
                    "delivered_local_time",
                )
            if not isinstance(delivered_recipient_name, str) or not delivered_recipient_name.strip():
                return self._error(
                    "delivered_fields_required",
                    "a delivered read requires delivered_recipient_name",
                    "delivered_recipient_name",
                )
            local_status = status_at.astimezone(LOCAL_TZ)
            if local_status.date().isoformat() != delivered_local_date or (local_status.hour, local_status.minute) != (clock.hour, clock.minute):
                return self._error(
                    "delivered_timestamp_mismatch",
                    "status_local_at must match delivered_local_date and delivered_local_time",
                    "status_local_at",
                )
        else:
            if any(v is not None for v in (delivered_local_date, delivered_local_time, delivered_recipient_name)):
                return self._error(
                    "delivered_fields_not_allowed",
                    "a non-delivered read may not carry delivered_local_date, delivered_local_time or delivered_recipient_name",
                    "delivered_local_date",
                )
        current = self._current_read(tracking_number)
        if current is not None and current.current_status == "delivered" and current_status != "delivered":
            return self._error(
                "delivery_status_regression",
                "this tracking number is already mirrored as delivered and cannot be moved back to a non-delivered status",
                "current_status",
            )
        prior_reads = [d for d in self.config.delivery_evidence.values() if d.tracking_number == tracking_number]
        revision = len(prior_reads) + 1
        record = DeliveryEvidenceRecord(
            read_id=f"{tracking_number}#{revision}",
            tracking_number=tracking_number,
            revision=revision,
            current_status=current_status,
            status_local_at=status_local_at,
            expected_local_delivery_date=expected_local_delivery_date,
            delivered_local_date=delivered_local_date,
            delivered_local_time=delivered_local_time,
            delivered_recipient_name=delivered_recipient_name,
            read_at_utc=self._now_iso(),
        )
        self.config.delivery_evidence[record.read_id] = record
        return self._delivery_dict(record)

    @tool
    def check_claim_eligibility(
        self,
        shipment_reference: str,
        reported_local_date: str,
        item_description: str,
        affected_quantity: int,
    ) -> dict:
        """Previews whether a proposed claim on a shop shipment reference could be upheld.

        Pure read that creates nothing. Resolves the label snapshot in force and the current
        tracking read for its tracking number, then reports the delivered facts, the inclusive
        filing window tested against the proposed reported date, whether the proposed item and
        quantity sit on the declared contents, the liability ceiling and which damage evidence
        kinds are still missing, plus the refusal code that would fire now.

        Args:
            shipment_reference: The shop shipment reference to preview a claim against.
            reported_local_date: Proposed America/New_York reported date YYYY-MM-DD; not later
                than the current local date.
            item_description: Proposed affected item, matched case-insensitively against the
                declared contents.
            affected_quantity: Proposed number of affected pieces, at least 1.

        Returns:
            The preview with delivered facts, filing window, item match, liability ceiling,
            missing evidence kinds and the refusal_code that would fire (null when none), or a
            refusal naming the offending field.
        """
        if not isinstance(shipment_reference, str) or not shipment_reference.strip():
            return self._error("invalid_shipment_reference", "shipment_reference must be a non-blank string", "shipment_reference")
        snapshot = self._snapshot_in_force(shipment_reference)
        if snapshot is None:
            return self._error(
                "shipment_reference_unresolved",
                "no label snapshot is mirrored for this shipment reference",
                "shipment_reference",
            )
        reported = _parse_date_strict(reported_local_date)
        if reported is None:
            return self._error("invalid_reported_local_date", "reported_local_date must be a calendar date in YYYY-MM-DD form", "reported_local_date")
        if reported > self._today():
            return self._error("reported_date_in_future", "reported_local_date may not be later than the current local date", "reported_local_date")
        if not _is_int(affected_quantity) or affected_quantity < 1:
            return self._error("invalid_affected_quantity", "affected_quantity must be an integer of at least 1", "affected_quantity")
        delivery = self._current_read(snapshot.tracking_number)
        delivered = bool(
            delivery is not None
            and delivery.current_status == "delivered"
            and delivery.delivered_local_date
            and delivery.delivered_local_time
            and delivery.delivered_recipient_name
        )
        delivered_date = date.fromisoformat(delivery.delivered_local_date) if delivered else None
        opens = delivered_date
        closes = delivered_date + timedelta(days=FILING_WINDOW_DAYS) if delivered_date else None
        within_window = None
        if delivered_date is not None:
            within_window = delivered_date <= reported <= closes
        line = self._match_line(snapshot, item_description) if isinstance(item_description, str) else None
        declared_quantity = line.quantity if line is not None else 0
        quantity_available = line is not None and affected_quantity <= line.quantity
        row = LIABILITY[snapshot.service_code]
        live_claim = self._live_claim(shipment_reference)
        recorded_damage = []
        if live_claim is not None:
            recorded_damage = [
                item.kind for item in self._evidence_of(live_claim.claim_reference)
                if not item.void and item.kind in DAMAGE_EVIDENCE_KINDS
            ]
        missing_kinds = [kind for kind in DAMAGE_EVIDENCE_KINDS if kind not in recorded_damage]
        refusal_code: Optional[str] = None
        if live_claim is not None:
            refusal_code = "duplicate_claim"
        elif not delivered:
            refusal_code = "shipment_not_delivered"
        elif not within_window:
            refusal_code = "outside_claim_window"
        elif not quantity_available:
            refusal_code = "contents_not_as_declared"
        elif not recorded_damage:
            refusal_code = "insufficient_evidence"
        return {
            "shipment_reference": shipment_reference,
            "label_version": snapshot.label_version,
            "tracking_number": snapshot.tracking_number,
            "delivered": delivered,
            "delivered_local_date": delivery.delivered_local_date if delivered else None,
            "delivered_local_time": delivery.delivered_local_time if delivered else None,
            "delivered_recipient_name": delivery.delivered_recipient_name if delivered else None,
            "filing_window_opens_local_date": opens.isoformat() if opens else None,
            "filing_window_closes_local_date": closes.isoformat() if closes else None,
            "within_filing_window": within_window,
            "item_declared": line is not None,
            "declared_quantity": declared_quantity,
            "quantity_available": quantity_available,
            "liability_ceiling_usd": self._authorised_amount(snapshot),
            "liability_basis": {
                "included_liability_usd": row["included_liability_usd"],
                "insurance_amount_usd": snapshot.insurance_amount_usd,
                "max_insured_usd": row["max_insured_usd"],
                "quoted_amount_usd": snapshot.quoted_amount_usd,
            },
            "damage_evidence_recorded": bool(recorded_damage),
            "missing_evidence_kinds": missing_kinds,
            "live_claim_reference": live_claim.claim_reference if live_claim else None,
            "refusal_code": refusal_code,
        }

    @tool
    def create_issue_report(
        self,
        shipment_reference: str,
        issue_type: str,
        reported_by_name: str,
        reported_by_phone: str,
        reported_by_relationship: str,
        reported_local_date: str,
        item_description: str,
        affected_quantity: int,
        report_note: Optional[str] = None,
    ) -> dict:
        """Opens the claim case from the recipient's report against a shop shipment reference.

        Resolves the label snapshot in force and copies its label version, tracking number, order
        reference and seller onto the report; the caller never supplies a tracking number. Issues
        a CLM-NNNNNN claim reference and records the report open at revision 1. A duplicate live
        claim on the shipment, a future or pre-label reported date, an unknown issue type or
        relationship, and a quantity below 1 are refused; an undelivered parcel, an out-of-window
        date or an undeclared item are accepted here and settled by the decision tools.

        Args:
            shipment_reference: Shop shipment reference quoted from the counter receipt.
            issue_type: One of damaged_in_transit, missing_contents, wrong_contents, not_delivered.
            reported_by_name: Name of the person reporting the issue.
            reported_by_phone: Contact phone number the reporter gave.
            reported_by_relationship: One of recipient, sender, other.
            reported_local_date: America/New_York local date YYYY-MM-DD the issue was reported.
            item_description: The item the reporter says was affected.
            affected_quantity: Number of pieces affected, at least 1.
            report_note: The agent's account of what the reporter described, or null.

        Returns:
            The created report with its claim_reference, resolved label facts, status open and
            revision 1, or a refusal naming the offending field.
        """
        if not isinstance(shipment_reference, str) or not shipment_reference.strip():
            return self._error("invalid_shipment_reference", "shipment_reference must be a non-blank string", "shipment_reference")
        snapshot = self._snapshot_in_force(shipment_reference)
        if snapshot is None:
            return self._error(
                "shipment_reference_unresolved",
                "no label snapshot is mirrored for this shipment reference",
                "shipment_reference",
            )
        existing = self._live_claim(shipment_reference)
        if existing is not None:
            return self._error(
                "duplicate_claim",
                f"a live claim already exists on this shipment reference: {existing.claim_reference}",
                "shipment_reference",
            )
        if issue_type not in ISSUE_TYPES:
            return self._error("invalid_issue_type", "issue_type must be one of " + ", ".join(ISSUE_TYPES), "issue_type")
        if reported_by_relationship not in RELATIONSHIPS:
            return self._error(
                "invalid_reported_by_relationship",
                "reported_by_relationship must be one of " + ", ".join(RELATIONSHIPS),
                "reported_by_relationship",
            )
        for field_name, value in (("reported_by_name", reported_by_name), ("reported_by_phone", reported_by_phone),
                                  ("item_description", item_description)):
            if not isinstance(value, str) or not value.strip():
                return self._error(f"invalid_{field_name}", f"{field_name} must be a non-blank string", field_name)
        if report_note is not None and not isinstance(report_note, str):
            return self._error("invalid_report_note", "report_note must be a string or null", "report_note")
        reported = _parse_date_strict(reported_local_date)
        if reported is None:
            return self._error("invalid_reported_local_date", "reported_local_date must be a calendar date in YYYY-MM-DD form", "reported_local_date")
        if reported > self._today():
            return self._error("reported_date_in_future", "reported_local_date may not be later than the current local date", "reported_local_date")
        printed_at = _parse_instant(snapshot.label_printed_local_at)
        if printed_at is not None and reported < self._local_date_of(printed_at):
            return self._error(
                "reported_date_before_label",
                f"reported_local_date may not be earlier than the label print date {self._local_date_of(printed_at).isoformat()}",
                "reported_local_date",
            )
        if not _is_int(affected_quantity) or affected_quantity < 1:
            return self._error("invalid_affected_quantity", "affected_quantity must be an integer of at least 1", "affected_quantity")
        claim_reference = self._next_id("claim_seq", "CLM", set(self.config.claims.keys()))
        now_iso = self._now_iso()
        claim = IssueReport(
            claim_reference=claim_reference,
            shipment_reference=shipment_reference,
            label_version=snapshot.label_version,
            tracking_number=snapshot.tracking_number,
            order_reference=snapshot.order_reference,
            seller_name=snapshot.seller_name,
            issue_type=issue_type,
            reported_by_name=reported_by_name,
            reported_by_phone=reported_by_phone,
            reported_by_relationship=reported_by_relationship,
            reported_local_date=reported_local_date,
            reported_at_utc=now_iso,
            item_description=item_description,
            affected_quantity=affected_quantity,
            report_note=report_note,
            status="open",
            decision_version=None,
            revision=1,
            created_at_utc=now_iso,
            updated_at_utc=now_iso,
            header_revisions=[
                HeaderRevision(
                    revision=1,
                    issue_type=issue_type,
                    reported_by_name=reported_by_name,
                    reported_by_phone=reported_by_phone,
                    reported_by_relationship=reported_by_relationship,
                    reported_local_date=reported_local_date,
                    item_description=item_description,
                    affected_quantity=affected_quantity,
                    report_note=report_note,
                    correction_reason=None,
                    changed_at_utc=now_iso,
                )
            ],
        )
        self.config.claims[claim_reference] = claim
        self._record_event(claim_reference, "report_created", {
            "shipment_reference": shipment_reference,
            "issue_type": issue_type,
            "revision": 1,
        })
        return self._claim_dict(claim)

    @tool
    def update_issue_report(
        self,
        claim_reference: str,
        correction_reason: str,
        issue_type: Optional[str] = None,
        reported_by_name: Optional[str] = None,
        reported_by_phone: Optional[str] = None,
        reported_by_relationship: Optional[str] = None,
        reported_local_date: Optional[str] = None,
        item_description: Optional[str] = None,
        affected_quantity: Optional[int] = None,
        report_note: Optional[str] = None,
    ) -> dict:
        """Corrects an open report's header facts with a reason, keeping the earlier revision.

        Only supplied fields change; omitted fields keep their stored values. Refuses when the
        claim does not exist, when the report is not open (supersede the decision first), when a
        supplied issue type or relationship is outside its catalog, when the quantity is below 1,
        when the reported date is in the future or before the label was printed, and when the
        correction reason is blank. A corrected item or date is re-tested when a decision is
        recorded.

        Args:
            claim_reference: The claim to correct, from create_issue_report or list_claims.
            correction_reason: Why the header is being corrected, recorded with the new revision.
            issue_type: Corrected issue type, or omit to keep the stored value.
            reported_by_name: Corrected reporter name, or omit to keep the stored value.
            reported_by_phone: Corrected reporter phone, or omit to keep the stored value.
            reported_by_relationship: recipient, sender or other, or omit to keep the stored value.
            reported_local_date: Corrected local date YYYY-MM-DD, or omit to keep the stored value.
            item_description: Corrected affected item, or omit to keep the stored value.
            affected_quantity: Corrected affected quantity, at least 1, or omit to keep the stored value.
            report_note: Corrected or additional note, or omit to keep the stored value.

        Returns:
            The updated report with its new revision and header revision history, or a refusal
            naming the offending field.
        """
        claim = self.config.claims.get(claim_reference) if isinstance(claim_reference, str) else None
        if claim is None:
            return self._error("claim_not_found", "no claim exists with this reference", "claim_reference")
        if claim.status != "open":
            return self._error(
                "claim_not_open",
                f"only an open report can be corrected; this claim is {claim.status}. Supersede the decision first",
                "claim_reference",
            )
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            return self._error("invalid_correction_reason", "correction_reason must be a non-blank string", "correction_reason")
        if issue_type is not None and issue_type not in ISSUE_TYPES:
            return self._error("invalid_issue_type", "issue_type must be one of " + ", ".join(ISSUE_TYPES), "issue_type")
        if reported_by_relationship is not None and reported_by_relationship not in RELATIONSHIPS:
            return self._error(
                "invalid_reported_by_relationship",
                "reported_by_relationship must be one of " + ", ".join(RELATIONSHIPS),
                "reported_by_relationship",
            )
        for field_name, value in (("reported_by_name", reported_by_name), ("reported_by_phone", reported_by_phone),
                                  ("item_description", item_description)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return self._error(f"invalid_{field_name}", f"{field_name} must be a non-blank string", field_name)
        if report_note is not None and not isinstance(report_note, str):
            return self._error("invalid_report_note", "report_note must be a string or null", "report_note")
        if reported_local_date is not None:
            reported = _parse_date_strict(reported_local_date)
            if reported is None:
                return self._error("invalid_reported_local_date", "reported_local_date must be a calendar date in YYYY-MM-DD form", "reported_local_date")
            if reported > self._today():
                return self._error("reported_date_in_future", "reported_local_date may not be later than the current local date", "reported_local_date")
            snapshot = self._snapshot_in_force(claim.shipment_reference)
            printed_at = _parse_instant(snapshot.label_printed_local_at) if snapshot else None
            if printed_at is not None and reported < self._local_date_of(printed_at):
                return self._error(
                    "reported_date_before_label",
                    f"reported_local_date may not be earlier than the label print date {self._local_date_of(printed_at).isoformat()}",
                    "reported_local_date",
                )
        if affected_quantity is not None and (not _is_int(affected_quantity) or affected_quantity < 1):
            return self._error("invalid_affected_quantity", "affected_quantity must be an integer of at least 1", "affected_quantity")
        now_iso = self._now_iso()
        if issue_type is not None:
            claim.issue_type = issue_type
        if reported_by_name is not None:
            claim.reported_by_name = reported_by_name
        if reported_by_phone is not None:
            claim.reported_by_phone = reported_by_phone
        if reported_by_relationship is not None:
            claim.reported_by_relationship = reported_by_relationship
        if reported_local_date is not None:
            claim.reported_local_date = reported_local_date
        if item_description is not None:
            claim.item_description = item_description
        if affected_quantity is not None:
            claim.affected_quantity = affected_quantity
        if report_note is not None:
            claim.report_note = report_note
        claim.revision += 1
        claim.updated_at_utc = now_iso
        claim.header_revisions.append(
            HeaderRevision(
                revision=claim.revision,
                issue_type=claim.issue_type,
                reported_by_name=claim.reported_by_name,
                reported_by_phone=claim.reported_by_phone,
                reported_by_relationship=claim.reported_by_relationship,
                reported_local_date=claim.reported_local_date,
                item_description=claim.item_description,
                affected_quantity=claim.affected_quantity,
                report_note=claim.report_note,
                correction_reason=correction_reason,
                changed_at_utc=now_iso,
            )
        )
        self._record_event(claim_reference, "report_updated", {
            "revision": claim.revision,
            "correction_reason": correction_reason,
            "issue_type": claim.issue_type,
        })
        payload = self._claim_dict(claim)
        payload["header_revisions"] = [revision.model_dump() for revision in claim.header_revisions]
        return payload

    @tool
    def void_issue_report(self, claim_reference: str, void_reason_code: str, void_note: str) -> dict:
        """Closes a report taken against the wrong shipment reference or in error, with no authorisation.

        Sets the report void so its shipment reference is freed for a corrected report while the
        case stays readable, and marks any live return authorisation superseded so it accepts no
        return. Refuses an unknown claim, an already void report, and a reason code outside
        wrong_shipment_reference, recorded_in_error or duplicate_of_other_claim.

        Args:
            claim_reference: The claim to void.
            void_reason_code: One of wrong_shipment_reference, recorded_in_error, duplicate_of_other_claim.
            void_note: The agent's explanation, recorded on the report and its event.

        Returns:
            The voided report summary with its status, void reason and the resulting status of any
            authorisation that was live, or a refusal naming the offending field.
        """
        claim = self.config.claims.get(claim_reference) if isinstance(claim_reference, str) else None
        if claim is None:
            return self._error("claim_not_found", "no claim exists with this reference", "claim_reference")
        if claim.status == "void":
            return self._error("claim_already_void", "this report is already void", "claim_reference")
        if void_reason_code not in VOID_REPORT_REASONS:
            return self._error(
                "invalid_void_reason_code",
                "void_reason_code must be one of " + ", ".join(VOID_REPORT_REASONS),
                "void_reason_code",
            )
        if not isinstance(void_note, str) or not void_note.strip():
            return self._error("invalid_void_note", "void_note must be a non-blank string", "void_note")
        now_iso = self._now_iso()
        claim.status = "void"
        claim.void_reason_code = void_reason_code
        claim.void_note = void_note
        claim.updated_at_utc = now_iso
        superseded = self._supersede_live_authorisations(claim_reference)
        self._record_event(claim_reference, "report_voided", {
            "void_reason_code": void_reason_code,
            "return_authorisations_superseded": [ra.return_authorisation_reference for ra in superseded],
        })
        return {
            "claim_reference": claim.claim_reference,
            "shipment_reference": claim.shipment_reference,
            "status": claim.status,
            "void_reason_code": claim.void_reason_code,
            "void_note": claim.void_note,
            "return_authorisation_status": superseded[0].status if superseded else None,
            "return_authorisations_superseded": [ra.return_authorisation_reference for ra in superseded],
            "updated_at_utc": claim.updated_at_utc,
        }

    @tool
    def add_evidence(
        self,
        claim_reference: str,
        kind: str,
        description: str,
        captured_local_date: Optional[str] = None,
    ) -> dict:
        """Records one described piece of evidence the recipient supplied against a claim.

        Issues an EV-NNNNNN evidence reference. Evidence may be added while the claim is open or
        already decided; a recorded decision keeps exactly the evidence it cited. Refuses an
        unknown or void claim, a kind outside the evidence catalog, a blank description and a
        captured date later than the current local date.

        Args:
            claim_reference: The claim the evidence belongs to.
            kind: One of photo_damage, photo_packaging, photo_label, proof_of_purchase,
                written_statement, carrier_inspection.
            description: What the evidence shows, in the agent's words.
            captured_local_date: America/New_York local date YYYY-MM-DD the evidence was captured,
                or null when it was not stated.

        Returns:
            The stored evidence item with its evidence_reference, kind, captured date and void
            state, or a refusal naming the offending field.
        """
        claim = self.config.claims.get(claim_reference) if isinstance(claim_reference, str) else None
        if claim is None:
            return self._error("claim_not_found", "no claim exists with this reference", "claim_reference")
        if claim.status == "void":
            return self._error("claim_is_void", "evidence cannot be added to a void report", "claim_reference")
        if kind not in EVIDENCE_KINDS:
            return self._error("invalid_evidence_kind", "kind must be one of " + ", ".join(EVIDENCE_KINDS), "kind")
        if not isinstance(description, str) or not description.strip():
            return self._error("invalid_description", "description must be a non-blank string", "description")
        if captured_local_date is not None:
            captured = _parse_date_strict(captured_local_date)
            if captured is None:
                return self._error("invalid_captured_local_date", "captured_local_date must be a calendar date in YYYY-MM-DD form, or null", "captured_local_date")
            if captured > self._today():
                return self._error("captured_date_in_future", "captured_local_date may not be later than the current local date", "captured_local_date")
        reference = self._next_id("evidence_seq", "EV", set(self.config.evidence.keys()))
        item = EvidenceItem(
            evidence_reference=reference,
            claim_reference=claim_reference,
            kind=kind,
            description=description,
            captured_local_date=captured_local_date,
            recorded_at_utc=self._now_iso(),
            void=False,
        )
        self.config.evidence[reference] = item
        self._record_event(claim_reference, "evidence_added", {"evidence_reference": reference, "kind": kind})
        return self._evidence_dict(item)

    @tool
    def void_evidence(self, evidence_reference: str, void_reason_code: str, void_note: str) -> dict:
        """Retires an evidence item recorded in error while keeping it readable.

        Marks the item void with a reason and timestamp; it stays readable in get_claim but can no
        longer be cited by a new decision. A decision that cited it is reported as unsupported when
        no live damage-kind cited item remains, which the agent clears with replacement evidence or
        a superseding decision. Refuses an unknown item, an already void item and a reason code
        outside recorded_in_error, wrong_claim or superseded_by_replacement.

        Args:
            evidence_reference: The evidence item to void, from add_evidence or get_claim.
            void_reason_code: One of recorded_in_error, wrong_claim, superseded_by_replacement.
            void_note: The agent's explanation, recorded on the item.

        Returns:
            The voided item with its void reason, void timestamp and the claim's resulting evidence
            support, or a refusal naming the offending field.
        """
        item = self.config.evidence.get(evidence_reference) if isinstance(evidence_reference, str) else None
        if item is None:
            return self._error("evidence_not_found", "no evidence item exists with this reference", "evidence_reference")
        if item.void:
            return self._error("evidence_already_void", "this evidence item is already void", "evidence_reference")
        if void_reason_code not in VOID_EVIDENCE_REASONS:
            return self._error(
                "invalid_void_reason_code",
                "void_reason_code must be one of " + ", ".join(VOID_EVIDENCE_REASONS),
                "void_reason_code",
            )
        if not isinstance(void_note, str) or not void_note.strip():
            return self._error("invalid_void_note", "void_note must be a non-blank string", "void_note")
        item.void = True
        item.void_reason_code = void_reason_code
        item.void_note = void_note
        item.voided_at_utc = self._now_iso()
        claim = self.config.claims[item.claim_reference]
        self._record_event(claim.claim_reference, "evidence_voided", {
            "evidence_reference": item.evidence_reference,
            "kind": item.kind,
            "void_reason_code": void_reason_code,
        })
        payload = self._evidence_dict(item)
        payload["evidence_support"] = self._evidence_support(claim)
        return payload

    @tool
    def uphold_claim(
        self,
        claim_reference: str,
        reason_code: str,
        decision_note: str,
        cited_evidence_refs: List[str],
    ) -> dict:
        """Decides an open claim in the recipient's favour and issues the dated return authorisation.

        Re-reads the label snapshot in force and the current tracking read, then requires a
        delivered read with local date, time and recipient; a reported date inside the inclusive
        14-day filing window; an item and quantity on the declared contents; a reason code matched
        to the issue type; and at least one cited live evidence item of kind photo_damage,
        photo_packaging or carrier_inspection. On success it freezes the delivered facts and label
        version into decision version 1, authorises min(quoted amount, included liability plus
        insurance capped at the service maximum), and issues a live RA-NNNNNN valid through its
        deadline. Any shortfall is refused and the claim is untouched; settle it with refuse_claim.

        Args:
            claim_reference: The open claim being upheld.
            reason_code: transit_damage_confirmed or packaging_failure for damaged_in_transit, or
                contents_missing_in_transit for missing_contents.
            decision_note: The agent's reasoning, shown to the recipient.
            cited_evidence_refs: Live evidence references of this claim supporting the decision.

        Returns:
            The claim status, the recorded decision version and the issued return authorisation
            with its deadline and computed standing, or a refusal naming the offending field.
        """
        claim = self.config.claims.get(claim_reference) if isinstance(claim_reference, str) else None
        if claim is None:
            return self._error("claim_not_found", "no claim exists with this reference", "claim_reference")
        if claim.status == "void":
            return self._error("claim_is_void", "a void report cannot be upheld", "claim_reference")
        if claim.status != "open":
            return self._error(
                "claim_already_decided",
                f"this claim is already {claim.status}; use supersede_decision to change the outcome",
                "claim_reference",
            )
        evaluated = self._evaluate_uphold(claim, reason_code, decision_note, cited_evidence_refs)
        if "error" in evaluated:
            return evaluated["error"]
        snapshot = evaluated["snapshot"]
        delivery = evaluated["delivery"]
        line = evaluated["line"]
        amount = evaluated["amount"]
        now_iso = self._now_iso()
        authorisation = self._issue_authorisation(
            claim=claim,
            snapshot=snapshot,
            line=line,
            quantity=claim.affected_quantity,
            amount=amount,
        )
        decision = ClaimDecision(
            decision_id=f"{claim.claim_reference}#1",
            decision_version=1,
            claim_reference=claim.claim_reference,
            outcome="upheld",
            reason_code=reason_code,
            decision_note=decision_note,
            decided_at_utc=now_iso,
            cited_evidence_refs=list(cited_evidence_refs),
            delivered_local_date=delivery.delivered_local_date,
            delivered_local_time=delivery.delivered_local_time,
            delivered_recipient_name=delivery.delivered_recipient_name,
            label_version=snapshot.label_version,
            tracking_number=snapshot.tracking_number,
            authorised_amount_usd=amount,
            authorised_items=[DeclaredLine(description=line.description, quantity=claim.affected_quantity)],
            return_authorisation_reference=authorisation.return_authorisation_reference,
            supersedes_decision_version=None,
        )
        self.config.decisions[decision.decision_id] = decision
        claim.status = "upheld"
        claim.decision_version = 1
        claim.updated_at_utc = now_iso
        self._record_event(claim.claim_reference, "decision_recorded", {
            "decision_version": 1,
            "outcome": "upheld",
            "reason_code": reason_code,
            "return_authorisation_reference": authorisation.return_authorisation_reference,
        })
        self._record_event(claim.claim_reference, "authorisation_issued", {
            "return_authorisation_reference": authorisation.return_authorisation_reference,
            "deadline_local_date": authorisation.deadline_local_date,
        })
        return {
            "claim_reference": claim.claim_reference,
            "status": claim.status,
            "decision_version": claim.decision_version,
            "decision": self._decision_dict(decision),
            "return_authorisation": self._authorisation_dict(authorisation),
        }

    @tool
    def refuse_claim(
        self,
        claim_reference: str,
        reason_code: str,
        decision_note: str,
        cited_evidence_refs: Optional[List[str]] = None,
    ) -> dict:
        """Decides an open claim against the recipient with a closed reason code and note.

        Records decision version 1 with outcome refused, freezing whatever delivered facts the
        current tracking read holds (all null when nothing was delivered); no return authorisation
        is issued and any live authorisation on the claim is marked superseded. Refuses an unknown
        or already decided claim, a reason code outside outside_claim_window,
        shipment_not_delivered, contents_not_as_declared, not_transit_damage or
        insufficient_evidence, a blank note and a citation that is void or from another claim.

        Args:
            claim_reference: The open claim being refused.
            reason_code: One of outside_claim_window, shipment_not_delivered,
                contents_not_as_declared, not_transit_damage, insufficient_evidence.
            decision_note: The agent's reasoning, shown to the recipient.
            cited_evidence_refs: Evidence references of this claim the refusal rests on; may be
                omitted or empty.

        Returns:
            The claim status, the recorded refusal decision version with its frozen delivered
            facts, and return_authorisation null, or a refusal naming the offending field.
        """
        claim = self.config.claims.get(claim_reference) if isinstance(claim_reference, str) else None
        if claim is None:
            return self._error("claim_not_found", "no claim exists with this reference", "claim_reference")
        if claim.status == "void":
            return self._error("claim_is_void", "a void report cannot be decided", "claim_reference")
        if claim.status != "open":
            return self._error(
                "claim_already_decided",
                f"this claim is already {claim.status}; use supersede_decision to change the outcome",
                "claim_reference",
            )
        evaluated = self._evaluate_refusal(claim, reason_code, decision_note, cited_evidence_refs)
        if "error" in evaluated:
            return evaluated["error"]
        snapshot = evaluated["snapshot"]
        delivery = evaluated["delivery"]
        now_iso = self._now_iso()
        decision = ClaimDecision(
            decision_id=f"{claim.claim_reference}#1",
            decision_version=1,
            claim_reference=claim.claim_reference,
            outcome="refused",
            reason_code=reason_code,
            decision_note=decision_note,
            decided_at_utc=now_iso,
            cited_evidence_refs=list(cited_evidence_refs or []),
            delivered_local_date=delivery.delivered_local_date if delivery else None,
            delivered_local_time=delivery.delivered_local_time if delivery else None,
            delivered_recipient_name=delivery.delivered_recipient_name if delivery else None,
            label_version=snapshot.label_version,
            tracking_number=snapshot.tracking_number,
            authorised_amount_usd=None,
            authorised_items=None,
            return_authorisation_reference=None,
            supersedes_decision_version=None,
        )
        self.config.decisions[decision.decision_id] = decision
        claim.status = "refused"
        claim.decision_version = 1
        claim.updated_at_utc = now_iso
        self._supersede_live_authorisations(claim.claim_reference)
        self._record_event(claim.claim_reference, "decision_recorded", {
            "decision_version": 1,
            "outcome": "refused",
            "reason_code": reason_code,
        })
        return {
            "claim_reference": claim.claim_reference,
            "status": claim.status,
            "decision_version": claim.decision_version,
            "decision": self._decision_dict(decision),
            "return_authorisation": None,
        }

    @tool
    def supersede_decision(
        self,
        claim_reference: str,
        outcome: str,
        reason_code: str,
        decision_note: str,
        cited_evidence_refs: Optional[List[str]] = None,
    ) -> dict:
        """Replaces a claim's current decision with a new numbered version, keeping the earlier one.

        Re-resolves the label snapshot and tracking read in force and applies the uphold or refusal
        rules to the requested outcome: an uphold needs a delivered read, a reported date inside the
        filing window, an item and quantity on the declared contents, an issue-matched uphold reason
        and live damage evidence; a refusal needs a catalog refusal reason. A live authorisation from
        the replaced version becomes superseded, a superseding uphold issues a fresh RA-NNNNNN with
        its own 14-day deadline, and a superseding refusal issues none.

        Args:
            claim_reference: The claim whose current decision is being replaced.
            outcome: The new outcome, upheld or refused.
            reason_code: A reason code valid for the new outcome.
            decision_note: The agent's reasoning for the replacement.
            cited_evidence_refs: Live evidence references supporting the new version; an uphold
                needs at least one damage-kind item.

        Returns:
            The claim status, the new decision version with its frozen delivered facts, the fresh
            return authorisation when upheld, and the authorisations superseded by this version.
        """
        claim = self.config.claims.get(claim_reference) if isinstance(claim_reference, str) else None
        if claim is None:
            return self._error("claim_not_found", "no claim exists with this reference", "claim_reference")
        if claim.status == "void":
            return self._error("claim_is_void", "a void report has no decision to supersede", "claim_reference")
        if claim.decision_version is None:
            return self._error("no_current_decision", "this claim has no decision to supersede", "claim_reference")
        if outcome not in ("upheld", "refused"):
            return self._error("invalid_outcome", "outcome must be upheld or refused", "outcome")
        if outcome == "upheld":
            evaluated = self._evaluate_uphold(claim, reason_code, decision_note, cited_evidence_refs)
        else:
            evaluated = self._evaluate_refusal(claim, reason_code, decision_note, cited_evidence_refs)
        if "error" in evaluated:
            return evaluated["error"]
        snapshot = evaluated["snapshot"]
        delivery = evaluated["delivery"]
        previous_version = claim.decision_version
        new_version = previous_version + 1
        now_iso = self._now_iso()
        superseded = self._supersede_live_authorisations(claim.claim_reference)
        authorisation: Optional[ReturnAuthorisation] = None
        if outcome == "upheld":
            line = evaluated["line"]
            authorisation = self._issue_authorisation(
                claim=claim,
                snapshot=snapshot,
                line=line,
                quantity=claim.affected_quantity,
                amount=evaluated["amount"],
            )
            decision = ClaimDecision(
                decision_id=f"{claim.claim_reference}#{new_version}",
                decision_version=new_version,
                claim_reference=claim.claim_reference,
                outcome="upheld",
                reason_code=reason_code,
                decision_note=decision_note,
                decided_at_utc=now_iso,
                cited_evidence_refs=list(cited_evidence_refs or []),
                delivered_local_date=delivery.delivered_local_date,
                delivered_local_time=delivery.delivered_local_time,
                delivered_recipient_name=delivery.delivered_recipient_name,
                label_version=snapshot.label_version,
                tracking_number=snapshot.tracking_number,
                authorised_amount_usd=evaluated["amount"],
                authorised_items=[DeclaredLine(description=line.description, quantity=claim.affected_quantity)],
                return_authorisation_reference=authorisation.return_authorisation_reference,
                supersedes_decision_version=previous_version,
            )
        else:
            decision = ClaimDecision(
                decision_id=f"{claim.claim_reference}#{new_version}",
                decision_version=new_version,
                claim_reference=claim.claim_reference,
                outcome="refused",
                reason_code=reason_code,
                decision_note=decision_note,
                decided_at_utc=now_iso,
                cited_evidence_refs=list(cited_evidence_refs or []),
                delivered_local_date=delivery.delivered_local_date if delivery else None,
                delivered_local_time=delivery.delivered_local_time if delivery else None,
                delivered_recipient_name=delivery.delivered_recipient_name if delivery else None,
                label_version=snapshot.label_version,
                tracking_number=snapshot.tracking_number,
                authorised_amount_usd=None,
                authorised_items=None,
                return_authorisation_reference=None,
                supersedes_decision_version=previous_version,
            )
        self.config.decisions[decision.decision_id] = decision
        claim.status = outcome
        claim.decision_version = new_version
        claim.updated_at_utc = now_iso
        self._record_event(claim.claim_reference, "decision_superseded", {
            "decision_version": new_version,
            "supersedes_decision_version": previous_version,
            "outcome": outcome,
            "reason_code": reason_code,
            "return_authorisations_superseded": [ra.return_authorisation_reference for ra in superseded],
        })
        if authorisation is not None:
            self._record_event(claim.claim_reference, "authorisation_issued", {
                "return_authorisation_reference": authorisation.return_authorisation_reference,
                "deadline_local_date": authorisation.deadline_local_date,
            })
        return {
            "claim_reference": claim.claim_reference,
            "status": claim.status,
            "decision_version": claim.decision_version,
            "decision": self._decision_dict(decision),
            "return_authorisation": self._authorisation_dict(authorisation) if authorisation else None,
            "superseded_return_authorisations": [self._authorisation_dict(ra) for ra in superseded],
        }

    @tool
    def get_return_authorisation(self, return_authorisation_reference: str) -> dict:
        """Reads one return authorisation with its standing computed as at the current local date.

        Pure read. Withdrawn and superseded references report exactly as stored; otherwise the
        reference is live through its deadline_local_date inclusive and expired after it, so expiry
        is never written. Only standing live reports accepting_returns true, and an expired,
        withdrawn or superseded reference stays readable.

        Args:
            return_authorisation_reference: The RA-NNNNNN reference from uphold_claim,
                reissue_return_authorisation or get_claim.

        Returns:
            The authorisation with claim, shipment reference, tracking number, order reference,
            authorised items and USD amount, issue and deadline local dates, stored status and
            computed standing, or a refusal when the reference is unknown.
        """
        authorisation = self.config.return_authorisations.get(return_authorisation_reference) \
            if isinstance(return_authorisation_reference, str) else None
        if authorisation is None:
            return self._error(
                "return_authorisation_not_found",
                "no return authorisation exists with this reference",
                "return_authorisation_reference",
            )
        return self._authorisation_dict(authorisation)

    @tool
    def reissue_return_authorisation(
        self,
        return_authorisation_reference: str,
        reissue_reason_code: str,
        reissue_note: str,
        replacement_items: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Issues a replacement authorisation under the same upheld claim with a fresh deadline.

        Requires a claim whose current decision is an uphold and an earlier reference that is live
        or expired, not already superseded or withdrawn. The earlier reference becomes superseded
        and points at the new RA-NNNNNN, which is live from today through today plus 14 calendar
        days inclusive. Authorised items default to the current decision's items; supplied
        replacement items must each match a declared line of the snapshot in force and total no
        more than that line's declared quantity, and the authorised amount is recomputed from the
        quoted amount and liability ceiling rather than raised by the caller.

        Args:
            return_authorisation_reference: The authorisation being replaced, live or expired.
            reissue_reason_code: One of deadline_passed, items_corrected, issued_in_error.
            reissue_note: The agent's explanation, recorded on the replacement and the event trail.
            replacement_items: Optional items, each {"description": string, "quantity": integer},
                drawn from the declared contents; omit to keep the current decision's items.

        Returns:
            The replacement authorisation with its reference, items, amount, deadline and standing,
            plus the superseded authorisation it replaced, or a refusal naming the offending field.
        """
        authorisation = self.config.return_authorisations.get(return_authorisation_reference) \
            if isinstance(return_authorisation_reference, str) else None
        if authorisation is None:
            return self._error(
                "return_authorisation_not_found",
                "no return authorisation exists with this reference",
                "return_authorisation_reference",
            )
        if reissue_reason_code not in REISSUE_REASONS:
            return self._error(
                "invalid_reissue_reason_code",
                "reissue_reason_code must be one of " + ", ".join(REISSUE_REASONS),
                "reissue_reason_code",
            )
        if not isinstance(reissue_note, str) or not reissue_note.strip():
            return self._error("invalid_reissue_note", "reissue_note must be a non-blank string", "reissue_note")
        claim = self.config.claims.get(authorisation.claim_reference)
        if claim is None or claim.status == "void":
            return self._error("claim_is_void", "this claim is void and its authorisation cannot be reissued", "claim_reference")
        decisions = self._decisions_of(claim.claim_reference)
        current = decisions[-1] if decisions else None
        if current is None or current.outcome != "upheld" or claim.decision_version != current.decision_version:
            return self._error(
                "claim_not_upheld",
                "the claim's current decision is not an uphold, so no replacement authorisation can be issued",
                "return_authorisation_reference",
            )
        standing = self._standing(authorisation)
        if standing not in ("live", "expired"):
            return self._error(
                "authorisation_not_replaceable",
                f"only a live or expired authorisation can be reissued; this one is {standing}",
                "return_authorisation_reference",
            )
        snapshot = self._snapshot_in_force(claim.shipment_reference)
        if snapshot is None:
            return self._error("shipment_reference_unresolved", "no label snapshot is mirrored for this shipment reference", "shipment_reference")
        if replacement_items is None:
            items = [DeclaredLine(description=line.description, quantity=line.quantity) for line in current.authorised_items or []]
        else:
            if not isinstance(replacement_items, list) or not replacement_items:
                return self._error("invalid_replacement_items", "replacement_items must be a non-empty array of item objects", "replacement_items")
            totals: Dict[str, int] = {}
            items = []
            for index, entry in enumerate(replacement_items):
                if not isinstance(entry, dict):
                    return self._error("invalid_replacement_items", f"replacement_items[{index}] must be an object", "replacement_items")
                description = entry.get("description")
                quantity = entry.get("quantity")
                if not isinstance(description, str) or not description.strip():
                    return self._error("invalid_replacement_items", f"replacement_items[{index}].description must be a non-blank string", "replacement_items")
                if not _is_int(quantity) or quantity < 1:
                    return self._error("invalid_replacement_items", f"replacement_items[{index}].quantity must be an integer of at least 1", "replacement_items")
                declared = self._match_line(snapshot, description)
                if declared is None:
                    accepted = [line.description for line in snapshot.declared_contents]
                    return self._error(
                        "replacement_item_undeclared",
                        f"replacement item {description!r} is not on the declared contents; accepted descriptions: {accepted}",
                        "replacement_items",
                    )
                key = declared.description.strip().casefold()
                totals[key] = totals.get(key, 0) + quantity
                if totals[key] > declared.quantity:
                    return self._error(
                        "replacement_quantity_exceeds_declared",
                        f"replacement quantity {totals[key]} for {declared.description!r} exceeds the declared quantity {declared.quantity}",
                        "replacement_items",
                    )
                items.append(DeclaredLine(description=declared.description, quantity=quantity))
        if not items:
            return self._error("invalid_replacement_items", "the replacement authorisation needs at least one authorised item", "replacement_items")
        first = items[0]
        authorisation.status = "superseded"
        authorisation.updated_at_utc = self._now_iso()
        replacement = self._issue_authorisation(
            claim=claim,
            snapshot=snapshot,
            line=first,
            quantity=first.quantity,
            amount=self._authorised_amount(snapshot),
            supersedes=authorisation.return_authorisation_reference,
            reissue_reason=reissue_reason_code,
            reissue_note=reissue_note,
        )
        if len(items) > 1:
            replacement.authorised_items = items
        authorisation.superseded_by_reference = replacement.return_authorisation_reference
        self._record_event(claim.claim_reference, "authorisation_reissued", {
            "return_authorisation_reference": replacement.return_authorisation_reference,
            "supersedes_return_authorisation_reference": authorisation.return_authorisation_reference,
            "reissue_reason_code": reissue_reason_code,
        })
        return {
            **self._authorisation_dict(replacement),
            "supersedes_return_authorisation_reference": authorisation.return_authorisation_reference,
            "superseded_authorisation": self._authorisation_dict(authorisation),
        }

    @tool
    def withdraw_return_authorisation(
        self,
        return_authorisation_reference: str,
        withdrawal_reason_code: str,
        withdrawal_note: str,
    ) -> dict:
        """Releases a live authorisation so the returns counter stops accepting the parcel.

        Sets the stored status to withdrawn with the given reason and timestamp and leaves the
        claim's decision version untouched; an outcome that no longer stands is replaced separately
        by supersede_decision. Refuses an unknown reference, a reference that is not live (expired,
        withdrawn or superseded) and a reason code outside recipient_request, new_evidence or
        issued_in_error. The withdrawn reference stays readable with accepting_returns false.

        Args:
            return_authorisation_reference: The live authorisation to withdraw.
            withdrawal_reason_code: One of recipient_request, new_evidence, issued_in_error.
            withdrawal_note: The agent's explanation, recorded on the authorisation and its event.

        Returns:
            The withdrawn authorisation with its stored status, standing and accepting_returns
            false, or a refusal naming the offending field.
        """
        authorisation = self.config.return_authorisations.get(return_authorisation_reference) \
            if isinstance(return_authorisation_reference, str) else None
        if authorisation is None:
            return self._error(
                "return_authorisation_not_found",
                "no return authorisation exists with this reference",
                "return_authorisation_reference",
            )
        if withdrawal_reason_code not in WITHDRAWAL_REASONS:
            return self._error(
                "invalid_withdrawal_reason_code",
                "withdrawal_reason_code must be one of " + ", ".join(WITHDRAWAL_REASONS),
                "withdrawal_reason_code",
            )
        if not isinstance(withdrawal_note, str) or not withdrawal_note.strip():
            return self._error("invalid_withdrawal_note", "withdrawal_note must be a non-blank string", "withdrawal_note")
        standing = self._standing(authorisation)
        if standing != "live":
            return self._error(
                "authorisation_not_live",
                f"only a live authorisation can be withdrawn; this one is {standing}",
                "return_authorisation_reference",
            )
        authorisation.status = "withdrawn"
        authorisation.withdrawal_reason_code = withdrawal_reason_code
        authorisation.withdrawal_note = withdrawal_note
        authorisation.updated_at_utc = self._now_iso()
        self._record_event(authorisation.claim_reference, "authorisation_withdrawn", {
            "return_authorisation_reference": authorisation.return_authorisation_reference,
            "withdrawal_reason_code": withdrawal_reason_code,
        })
        return self._authorisation_dict(authorisation)

    @tool
    def get_claim(self, claim_reference: str) -> dict:
        """Full readback of one claim: report header, revisions, evidence, decisions and authorisations.

        Pure read. Returns the report with its retained header revisions, every evidence item
        including voided ones, all decision versions in order, and every return authorisation
        issued for the claim with stored status and computed standing. The latest decision's
        evidence_support is supported while at least one cited damage-kind item is still live,
        unsupported otherwise, and not_applicable for a refusal or an undecided claim.

        Args:
            claim_reference: The claim to read, from create_issue_report or list_claims.

        Returns:
            The claim with its header revisions, evidence, decision versions, authorisation chain
            and evidence_support, or a refusal when the claim reference is unknown.
        """
        claim = self.config.claims.get(claim_reference) if isinstance(claim_reference, str) else None
        if claim is None:
            return self._error("claim_not_found", "no claim exists with this reference", "claim_reference")
        payload = self._claim_dict(claim)
        payload["header_revisions"] = [revision.model_dump() for revision in claim.header_revisions]
        payload["evidence"] = [self._evidence_dict(item) for item in self._evidence_of(claim.claim_reference)]
        payload["decisions"] = [self._decision_dict(d) for d in self._decisions_of(claim.claim_reference)]
        payload["evidence_support"] = self._evidence_support(claim)
        payload["return_authorisations"] = [
            self._authorisation_dict(ra) for ra in self._authorisations_of(claim.claim_reference)
        ]
        return payload

    @tool
    def list_claims(
        self,
        shipment_reference: Optional[str] = None,
        order_reference: Optional[str] = None,
        tracking_number: Optional[str] = None,
        status: Optional[str] = None,
        issue_type: Optional[str] = None,
        reported_from_local_date: Optional[str] = None,
        reported_to_local_date: Optional[str] = None,
        page: int = 1,
        per_page: int = 25,
    ) -> dict:
        """Discovers claims by shipment reference, order reference, tracking number, status or dates.

        Pure read over current state with all supplied filters combined by AND; omitted filters do
        not restrict. The two reported-date bounds are inclusive America/New_York local dates.
        Claims are ordered newest first by creation instant. Refuses a status or issue type outside
        its catalog, a reversed date range, and a page or page size outside its allowed range.

        Args:
            shipment_reference: Restrict to claims on this shop shipment reference.
            order_reference: Restrict to claims carrying this seller order reference.
            tracking_number: Restrict to claims resolved to this carrier tracking number.
            status: Restrict to open, upheld, refused or void.
            issue_type: Restrict to damaged_in_transit, missing_contents, wrong_contents or not_delivered.
            reported_from_local_date: Inclusive earliest reported local date YYYY-MM-DD.
            reported_to_local_date: Inclusive latest reported local date YYYY-MM-DD.
            page: 1-based page number; defaults to 1.
            per_page: Page size from 1 to 100; defaults to 25.

        Returns:
            The matching claim summaries with their current authorisation standing, plus page,
            per_page and total_count for the next call, or a refusal naming the offending field.
        """
        claim_statuses = ("open", "upheld", "refused", "void")
        if status is not None and status not in claim_statuses:
            return self._error("invalid_status", "status must be one of " + ", ".join(claim_statuses), "status")
        if issue_type is not None and issue_type not in ISSUE_TYPES:
            return self._error("invalid_issue_type", "issue_type must be one of " + ", ".join(ISSUE_TYPES), "issue_type")
        start = None
        end = None
        if reported_from_local_date is not None:
            start = _parse_date_strict(reported_from_local_date)
            if start is None:
                return self._error("invalid_reported_from_local_date", "reported_from_local_date must be a calendar date in YYYY-MM-DD form", "reported_from_local_date")
        if reported_to_local_date is not None:
            end = _parse_date_strict(reported_to_local_date)
            if end is None:
                return self._error("invalid_reported_to_local_date", "reported_to_local_date must be a calendar date in YYYY-MM-DD form", "reported_to_local_date")
        if start is not None and end is not None and start > end:
            return self._error(
                "invalid_date_range",
                "reported_from_local_date may not be later than reported_to_local_date",
                "reported_from_local_date",
            )
        if not _is_int(page) or page < 1:
            return self._error("invalid_page", "page must be an integer of at least 1", "page")
        if not _is_int(per_page) or per_page < 1 or per_page > 100:
            return self._error("invalid_per_page", "per_page must be an integer from 1 to 100", "per_page")
        matches = []
        for claim in self.config.claims.values():
            if shipment_reference is not None and claim.shipment_reference != shipment_reference:
                continue
            if order_reference is not None and claim.order_reference != order_reference:
                continue
            if tracking_number is not None and claim.tracking_number != tracking_number:
                continue
            if status is not None and claim.status != status:
                continue
            if issue_type is not None and claim.issue_type != issue_type:
                continue
            claim_date = date.fromisoformat(claim.reported_local_date)
            if start is not None and claim_date < start:
                continue
            if end is not None and claim_date > end:
                continue
            matches.append(claim)
        matches.sort(key=lambda c: (c.created_at_utc, c.claim_reference), reverse=True)
        total = len(matches)
        window = matches[(page - 1) * per_page: (page - 1) * per_page + per_page]
        summaries = []
        for claim in window:
            authorisations = self._authorisations_of(claim.claim_reference)
            live = [ra for ra in authorisations if self._standing(ra) == "live"]
            latest = authorisations[-1] if authorisations else None
            summaries.append({
                "claim_reference": claim.claim_reference,
                "shipment_reference": claim.shipment_reference,
                "tracking_number": claim.tracking_number,
                "order_reference": claim.order_reference,
                "issue_type": claim.issue_type,
                "status": claim.status,
                "reported_local_date": claim.reported_local_date,
                "decision_version": claim.decision_version,
                "return_authorisation_reference": live[0].return_authorisation_reference if live else None,
                "authorisation_standing": self._standing(live[0]) if live else None,
                "latest_return_authorisation_reference": latest.return_authorisation_reference if latest else None,
                "latest_authorisation_standing": self._standing(latest) if latest else None,
            })
        return {"claims": summaries, "page": page, "per_page": per_page, "total_count": total}

    @tool
    def list_claim_events(
        self,
        claim_reference: Optional[str] = None,
        shipment_reference: Optional[str] = None,
    ) -> dict:
        """Reads the append-only audit trail of claim events, oldest first.

        Pure read restricted by claim reference, shipment reference, or both. Returns every
        recorded event — report created, updated or voided, evidence added or voided, decisions and
        authorisations issued, reissued or withdrawn — with its type, UTC timestamp and detail
        naming the reason codes and references touched.

        Args:
            claim_reference: Restrict the trail to this claim.
            shipment_reference: Restrict the trail to claims on this shop shipment reference.

        Returns:
            The events in occurrence order, or a refusal when neither identifier is supplied or the
            supplied claim reference is unknown.
        """
        if claim_reference is None and shipment_reference is None:
            return self._error("identifier_required", "supply claim_reference or shipment_reference", "claim_reference")
        if claim_reference is not None and claim_reference not in self.config.claims:
            return self._error("claim_not_found", "no claim exists with this reference", "claim_reference")
        shipments = {c.claim_reference: c.shipment_reference for c in self.config.claims.values()}
        events = []
        for event in self.config.claim_events.values():
            if claim_reference is not None and event.claim_reference != claim_reference:
                continue
            if shipment_reference is not None and shipments.get(event.claim_reference) != shipment_reference:
                continue
            events.append(event)
        events.sort(key=lambda e: (e.occurred_at_utc, e.event_id))
        return {
            "claim_reference": claim_reference,
            "shipment_reference": shipment_reference,
            "events": [self._event_dict(event) for event in events],
            "total_count": len(events),
        }

    @tool
    def get_shipment_claim_standing(self, shipment_reference: str) -> dict:
        """The counter's single read for a shop shipment reference: label facts, delivery and claim.

        Pure read. Returns the highest-revision label snapshot in force (or null), the current
        tracking read for its tracking number (or null), the live claim with its status, the latest
        decision summary, and every return authorisation issued for the claim with the standing
        computed as at the current local date. Expiry is never persisted.

        Args:
            shipment_reference: The shop shipment reference from the counter receipt.

        Returns:
            The shipment facts, delivery evidence, live claim, latest decision and authorisation
            chain, or a refusal when no label snapshot is mirrored for the reference.
        """
        if not isinstance(shipment_reference, str) or not shipment_reference.strip():
            return self._error("invalid_shipment_reference", "shipment_reference must be a non-blank string", "shipment_reference")
        snapshot = self._snapshot_in_force(shipment_reference)
        if snapshot is None:
            return self._error(
                "shipment_reference_unresolved",
                "no label snapshot is mirrored for this shipment reference",
                "shipment_reference",
            )
        delivery = self._current_read(snapshot.tracking_number)
        live_claim = self._live_claim(shipment_reference)
        latest_decision = None
        authorisations: List[dict] = []
        evidence_support = "not_applicable"
        if live_claim is not None:
            decisions = self._decisions_of(live_claim.claim_reference)
            if decisions:
                latest = decisions[-1]
                latest_decision = {
                    "decision_version": latest.decision_version,
                    "outcome": latest.outcome,
                    "reason_code": latest.reason_code,
                    "authorised_amount_usd": latest.authorised_amount_usd,
                    "return_authorisation_reference": latest.return_authorisation_reference,
                }
            evidence_support = self._evidence_support(live_claim)
            if latest_decision is not None:
                latest_decision["evidence_support"] = evidence_support
            authorisations = [self._authorisation_dict(ra) for ra in self._authorisations_of(live_claim.claim_reference)]
        return {
            "shipment_reference": shipment_reference,
            "shipment_facts": {
                "revision": snapshot.revision,
                "label_version": snapshot.label_version,
                "tracking_number": snapshot.tracking_number,
                "order_reference": snapshot.order_reference,
                "seller_name": snapshot.seller_name,
                "carrier": snapshot.carrier,
                "service_code": snapshot.service_code,
                "quoted_amount_usd": snapshot.quoted_amount_usd,
                "insurance_amount_usd": snapshot.insurance_amount_usd,
                "declared_contents": [
                    {"description": line.description, "quantity": line.quantity} for line in snapshot.declared_contents
                ],
            },
            "delivery_evidence": self._delivery_dict(delivery) if delivery else None,
            "live_claim": None if live_claim is None else {
                "claim_reference": live_claim.claim_reference,
                "status": live_claim.status,
                "issue_type": live_claim.issue_type,
                "reported_local_date": live_claim.reported_local_date,
                "item_description": live_claim.item_description,
                "affected_quantity": live_claim.affected_quantity,
            },
            "latest_decision": latest_decision,
            "evidence_support": evidence_support,
            "return_authorisations": authorisations,
        }


TOOL_CLASS = ClaimsDesk
