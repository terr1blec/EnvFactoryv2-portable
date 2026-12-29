"""GrantInvoices: the invoice verification specialist's private invoice queue.

Northbridge Research Institute, Office of Sponsored Programs, Ithaca, New York.
Opening instant 2026-07-20T14:00:00Z (10:00 EDT). All amounts are USD cent integers.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

InvoiceState = Literal["VERIFIED", "PENDING", "REJECTED", "INCOMPLETE", "CANCELLED"]
Category = Literal["Travel", "Lab Supplies", "Conference Registration"]
ReasonCode = Literal[
    "RECEIPT_MISSING",
    "RECEIPT_ILLEGIBLE",
    "ITEMIZATION_INCOMPLETE",
    "VENDOR_NAME_MISMATCH",
    "DUPLICATE_INVOICE",
    "OUT_OF_PERIOD",
]
ArtifactKind = Literal[
    "ITEMIZED_RECEIPT",
    "E_RECEIPT_PDF",
    "CREDIT_CARD_SLIP",
    "CONFERENCE_CONFIRMATION",
    "ITINERARY",
    "PACKING_SLIP",
]
EventType = Literal["VERIFIED", "REJECTED", "INCOMPLETE", "REOPENED"]

STATES: List[str] = ["VERIFIED", "PENDING", "REJECTED", "INCOMPLETE", "CANCELLED"]
CATEGORIES: List[str] = ["Travel", "Lab Supplies", "Conference Registration"]
REASON_CODES: List[str] = [
    "RECEIPT_MISSING",
    "RECEIPT_ILLEGIBLE",
    "ITEMIZATION_INCOMPLETE",
    "VENDOR_NAME_MISMATCH",
    "DUPLICATE_INVOICE",
    "OUT_OF_PERIOD",
]
ACTOR = "Invoice verification specialist"


def _utc_z(value: str) -> str:
    """Render an ISO-8601 instant as UTC with a Z suffix (same instant, stable spelling)."""
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


class ClaimIndex(BaseModel):
    """Searchable claim header the private queue is filed under."""

    claim_reference: str = Field(
        description="Exact, case-sensitive claim key, e.g. EXP-2026-06-014; a near miss such as EXP-2026-06-041 is a different claim."
    )
    award_reference: str = Field(description="Sponsored award the claim is filed against, e.g. AF-2026-0417.")
    client: str = Field(description="Principal investigator, e.g. Dr. Maya Chen, Materials Science.")
    submitter: str = Field(description="Person who submitted the claim packet, e.g. Jordan Ellis.")
    expense_period_start: str = Field(description="America/New_York business date of the first covered expense.")
    expense_period_end: str = Field(description="America/New_York business date of the last covered expense.")
    reconciliation_due_date: str = Field(description="Business date the reconciliation is due; a future attribute only.")


class InvoiceLine(BaseModel):
    """Private vendor charge line: the unit at which verification is decided."""

    line_id: str = Field(description="Stable opaque line identifier; authoritative key for every decision.")
    claim_reference: str = Field(description="The one claim this line is filed under.")
    vendor_name: str = Field(description="Fictional payee name.")
    vendor_invoice_number: str = Field(description="Private immutable vendor invoice number; never published in summaries or the digest.")
    invoice_received_date: str = Field(description="Business date the invoice reached the office; evidence only.")
    expense_date: str = Field(description="Business date of the expense; the date tested against the claim window and rule dating.")
    category: Category = Field(description="Closed shared category catalog.")
    amount_cents: int = Field(ge=0, description="USD amount in integer cents, exact to the cent.")
    currency: Literal["USD"] = Field(default="USD", description="ISO currency code, always USD.")
    attendee_count: int = Field(ge=1, description="Attendees covered by the charge; per-attendee basis for registration caps.")
    description: str = Field(description="Private free-text line description.")
    state: InvoiceState = Field(description="VERIFIED, PENDING, REJECTED, INCOMPLETE or CANCELLED.")
    artifact_ids: List[str] = Field(default_factory=list, description="Receipt artifacts attached to this line.")
    last_event_id: Optional[str] = Field(default=None, description="Most recent verification event id, null while undecided.")


class ReceiptArtifact(BaseModel):
    """Documentary evidence attached to exactly one invoice line."""

    artifact_id: str = Field(description="Opaque private artifact identifier; valid input to a VERIFIED citation.")
    line_id: str = Field(description="The single invoice line this artifact documents.")
    kind: ArtifactKind = Field(description="Closed artifact-kind catalog.")
    issued_date: str = Field(description="Business date printed on the artifact.")
    artifact_vendor_name: str = Field(description="Payee name as printed on the artifact.")
    artifact_amount_cents: int = Field(ge=0, description="USD amount printed on the artifact in integer cents.")


class VerificationEvent(BaseModel):
    """Append-only decision and correction log entry."""

    event_id: str = Field(description="Server-assigned monotonic identifier, e.g. VE-1005.")
    line_id: str = Field(description="Invoice line the decision was recorded against.")
    claim_reference: str = Field(description="Claim the line belongs to.")
    event_type: EventType = Field(description="VERIFIED, REJECTED, INCOMPLETE or REOPENED.")
    previous_state: InvoiceState = Field(description="Line state immediately before the event.")
    new_state: InvoiceState = Field(description="Line state immediately after the event.")
    reason_code: Optional[ReasonCode] = Field(default=None, description="Closed reason catalog, required for REJECTED and INCOMPLETE.")
    cited_artifact_ids: List[str] = Field(default_factory=list, description="Artifacts cited as evidence.")
    note: Optional[str] = Field(default=None, description="Private verifier note or reopen reason.")
    actor: str = Field(default=ACTOR, description="Server-assigned actor; never caller-supplied.")
    occurred_at: str = Field(description="Server-assigned UTC instant taken from current_time.")


def _line(
    line_id: str,
    claim_reference: str,
    vendor_name: str,
    vendor_invoice_number: str,
    invoice_received_date: str,
    expense_date: str,
    category: str,
    amount_cents: int,
    description: str,
    state: str,
    artifact_ids: List[str],
    last_event_id: Optional[str] = None,
    attendee_count: int = 1,
) -> InvoiceLine:
    return InvoiceLine(
        line_id=line_id,
        claim_reference=claim_reference,
        vendor_name=vendor_name,
        vendor_invoice_number=vendor_invoice_number,
        invoice_received_date=invoice_received_date,
        expense_date=expense_date,
        category=category,
        amount_cents=amount_cents,
        currency="USD",
        attendee_count=attendee_count,
        description=description,
        state=state,
        artifact_ids=artifact_ids,
        last_event_id=last_event_id,
    )


def _art(artifact_id: str, line_id: str, kind: str, issued_date: str, vendor: str, cents: int) -> ReceiptArtifact:
    return ReceiptArtifact(
        artifact_id=artifact_id,
        line_id=line_id,
        kind=kind,
        issued_date=issued_date,
        artifact_vendor_name=vendor,
        artifact_amount_cents=cents,
    )


def _ev(
    event_id: str,
    line_id: str,
    claim_reference: str,
    event_type: str,
    previous_state: str,
    new_state: str,
    occurred_at: str,
    cited_artifact_ids: List[str],
    reason_code: Optional[str] = None,
    note: Optional[str] = None,
) -> VerificationEvent:
    return VerificationEvent(
        event_id=event_id,
        line_id=line_id,
        claim_reference=claim_reference,
        event_type=event_type,
        previous_state=previous_state,
        new_state=new_state,
        reason_code=reason_code,
        cited_artifact_ids=cited_artifact_ids,
        note=note,
        actor=ACTOR,
        occurred_at=occurred_at,
    )


def _default_claims() -> Dict[str, ClaimIndex]:
    rows = [
        ClaimIndex(
            claim_reference="EXP-2026-06-014",
            award_reference="AF-2026-0417",
            client="Dr. Maya Chen, Materials Science",
            submitter="Jordan Ellis",
            expense_period_start="2026-06-01",
            expense_period_end="2026-06-30",
            reconciliation_due_date="2026-07-24",
        ),
        ClaimIndex(
            claim_reference="EXP-2026-05-009",
            award_reference="AF-2026-0417",
            client="Dr. Maya Chen, Materials Science",
            submitter="Jordan Ellis",
            expense_period_start="2026-05-01",
            expense_period_end="2026-05-31",
            reconciliation_due_date="2026-06-24",
        ),
        ClaimIndex(
            claim_reference="EXP-2026-04-021",
            award_reference="AF-2026-0417",
            client="Dr. Maya Chen, Materials Science",
            submitter="Jordan Ellis",
            expense_period_start="2026-04-01",
            expense_period_end="2026-04-30",
            reconciliation_due_date="2026-05-22",
        ),
        ClaimIndex(
            claim_reference="EXP-2026-06-041",
            award_reference="AF-2026-0417",
            client="Dr. Maya Chen, Materials Science",
            submitter="Jordan Ellis",
            expense_period_start="2026-06-01",
            expense_period_end="2026-06-30",
            reconciliation_due_date="2026-07-27",
        ),
    ]
    return {c.claim_reference: c for c in rows}


def _default_lines() -> Dict[str, InvoiceLine]:
    rows = [
        # --- claim EXP-2026-06-014 (June 2026): total USD 2,773.00 ---
        _line(
            "ILN-7Q2M4C",
            "EXP-2026-06-014",
            "Cayuga Travel Partners",
            "CT-88412",
            "2026-06-10",
            "2026-06-08",
            "Travel",
            41260,
            "Round-trip airfare Ithaca to Chicago for the Alder review meeting",
            "VERIFIED",
            ["ART-7K2F5H", "ART-3Q8N1D"],
            "VE-1001",
        ),
        _line(
            "ILN-4H9B6R",
            "EXP-2026-06-014",
            "Ithaca Lab Supply Co.",
            "ILS-2026-3391",
            "2026-06-17",
            "2026-06-15",
            "Lab Supplies",
            124500,
            "Cryogenic sample holders and consumables for the polymer study",
            "VERIFIED",
            ["ART-5M3B9C", "ART-2X7W4L"],
            "VE-1002",
        ),
        _line(
            "ILN-5K6N9F",
            "EXP-2026-06-014",
            "Northeast Materials Society",
            "NMS-REG-7741",
            "2026-06-24",
            "2026-06-22",
            "Conference Registration",
            80000,
            "Registration, 2026 Northeast Materials Symposium, one attendee",
            "PENDING",
            ["ART-9D4S1T"],
            None,
        ),
        _line(
            "ILN-2R4T7H",
            "EXP-2026-06-014",
            "Cayuga Travel Partners",
            "CT-88420",
            "2026-06-19",
            "2026-06-18",
            "Travel",
            22000,
            "Airport transfer and checked baggage charge",
            "REJECTED",
            ["ART-6R1T8B"],
            "VE-1003",
        ),
        _line(
            "ILN-9W1Y5J",
            "EXP-2026-06-014",
            "Ithaca Lab Supply Co.",
            "ILS-2026-3402",
            "2026-06-29",
            "2026-06-27",
            "Lab Supplies",
            9540,
            "Solvent lot and gloves for the June bench run",
            "INCOMPLETE",
            ["ART-4V2J7S"],
            "VE-1004",
        ),
        # --- decoys filed under other claims ---
        _line(
            "ILN-3C8Z2Q",
            "EXP-2026-05-009",
            "Cayuga Travel Partners",
            "CT-88390",
            "2026-05-14",
            "2026-05-12",
            "Travel",
            41260,
            "Round-trip airfare for the May sponsor visit (same vendor and amount decoy)",
            "PENDING",
            ["ART-8K5D3M"],
            None,
        ),
        _line(
            "ILN-6M2P8V",
            "EXP-2026-05-009",
            "Ithaca Lab Supply Co.",
            "ILS-2026-3117",
            "2026-05-22",
            "2026-05-20",
            "Lab Supplies",
            124500,
            "Duplicate submission of the May consumables invoice",
            "REJECTED",
            ["ART-1H6Q9N"],
            "VE-0908",
        ),
        _line(
            "ILN-1B7X4D",
            "EXP-2026-04-021",
            "Northeast Materials Society",
            "NMS-REG-7522",
            "2026-04-10",
            "2026-04-08",
            "Conference Registration",
            80000,
            "Spring symposium registration, cancelled by the society",
            "CANCELLED",
            ["ART-7T4Y2K"],
            None,
        ),
        _line(
            "ILN-8T5N3K",
            "EXP-2026-06-041",
            "Cayuga Travel Partners",
            "CT-88455",
            "2026-06-05",
            "2026-06-03",
            "Travel",
            31840,
            "Rail fare to the Buffalo instrument facility (near-miss claim reference)",
            "INCOMPLETE",
            ["ART-8P6K2D"],
            "VE-0911",
        ),
    ]
    return {ln.line_id: ln for ln in rows}


def _default_artifacts() -> Dict[str, ReceiptArtifact]:
    rows = [
        _art("ART-7K2F5H", "ILN-7Q2M4C", "ITEMIZED_RECEIPT", "2026-06-08", "Cayuga Travel Partners", 41260),
        _art("ART-3Q8N1D", "ILN-7Q2M4C", "E_RECEIPT_PDF", "2026-06-08", "Cayuga Travel Partners", 41260),
        _art("ART-5M3B9C", "ILN-4H9B6R", "ITEMIZED_RECEIPT", "2026-06-15", "Ithaca Lab Supply Co.", 124500),
        _art("ART-2X7W4L", "ILN-4H9B6R", "PACKING_SLIP", "2026-06-15", "Ithaca Lab Supply Co.", 124500),
        _art("ART-9D4S1T", "ILN-5K6N9F", "CONFERENCE_CONFIRMATION", "2026-06-22", "Northeast Materials Society", 80000),
        _art("ART-6R1T8B", "ILN-2R4T7H", "CREDIT_CARD_SLIP", "2026-06-18", "Cayuga Travel Partners", 22000),
        _art("ART-4V2J7S", "ILN-9W1Y5J", "ITEMIZED_RECEIPT", "2026-06-27", "Ithaca Lab Supply Co.", 9540),
        _art("ART-8K5D3M", "ILN-3C8Z2Q", "ITINERARY", "2026-05-12", "Cayuga Travel Partners", 41260),
        _art("ART-1H6Q9N", "ILN-6M2P8V", "ITEMIZED_RECEIPT", "2026-05-20", "Ithaca Lab Supply Co.", 124500),
        _art("ART-7T4Y2K", "ILN-1B7X4D", "CONFERENCE_CONFIRMATION", "2026-04-08", "Northeast Materials Society", 80000),
        _art("ART-8P6K2D", "ILN-8T5N3K", "ITEMIZED_RECEIPT", "2026-06-03", "Cayuga Travel Partners", 31804),
    ]
    return {a.artifact_id: a for a in rows}


def _default_events() -> Dict[str, VerificationEvent]:
    rows = [
        _ev(
            "VE-1001",
            "ILN-7Q2M4C",
            "EXP-2026-06-014",
            "VERIFIED",
            "PENDING",
            "VERIFIED",
            "2026-07-14T13:20:00Z",
            ["ART-7K2F5H", "ART-3Q8N1D"],
            None,
            "Itemized receipt and e-receipt agree with the line amount, vendor and expense date.",
        ),
        _ev(
            "VE-1002",
            "ILN-4H9B6R",
            "EXP-2026-06-014",
            "VERIFIED",
            "PENDING",
            "VERIFIED",
            "2026-07-14T15:05:00Z",
            ["ART-5M3B9C"],
            None,
            "Itemized supply receipt matches the invoice line; packing slip confirms delivery.",
        ),
        _ev(
            "VE-1003",
            "ILN-2R4T7H",
            "EXP-2026-06-014",
            "REJECTED",
            "PENDING",
            "REJECTED",
            "2026-07-15T13:40:00Z",
            ["ART-6R1T8B"],
            "RECEIPT_MISSING",
            "Only a credit-card slip is on file; no itemized receipt was provided.",
        ),
        _ev(
            "VE-1004",
            "ILN-9W1Y5J",
            "EXP-2026-06-014",
            "INCOMPLETE",
            "PENDING",
            "INCOMPLETE",
            "2026-07-15T14:12:00Z",
            ["ART-4V2J7S"],
            "RECEIPT_ILLEGIBLE",
            "Scanned receipt is illegible; line amount cannot be confirmed.",
        ),
        _ev(
            "VE-0908",
            "ILN-6M2P8V",
            "EXP-2026-05-009",
            "REJECTED",
            "PENDING",
            "REJECTED",
            "2026-05-28T16:05:00Z",
            ["ART-1H6Q9N"],
            "DUPLICATE_INVOICE",
            "Same supply invoice was already certified under ILS-2026-3117 in May.",
        ),
        _ev(
            "VE-0911",
            "ILN-8T5N3K",
            "EXP-2026-06-041",
            "INCOMPLETE",
            "PENDING",
            "INCOMPLETE",
            "2026-06-10T15:30:00Z",
            ["ART-8P6K2D"],
            "ITEMIZATION_INCOMPLETE",
            "Receipt total differs from the filed line amount by USD 0.36; itemization requested.",
        ),
    ]
    return {e.event_id: e for e in rows}


class GrantInvoicesState(BaseModel):
    """Complete persisted state of the private invoice verification queue."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Member clock; the runtime advances it and every tool reads now from it.",
    )
    event_seq: int = Field(default=1004, description="Last allocated verification event sequence number.")
    claims: Dict[str, ClaimIndex] = Field(default_factory=_default_claims, description="Claim index by claim reference.")
    invoice_lines: Dict[str, InvoiceLine] = Field(default_factory=_default_lines, description="Invoice lines by line id.")
    artifacts: Dict[str, ReceiptArtifact] = Field(default_factory=_default_artifacts, description="Receipt artifacts by artifact id.")
    events: Dict[str, VerificationEvent] = Field(default_factory=_default_events, description="Append-only verification events by event id.")


AUTHORING_POLICY = {
    "seed": ["/claims", "/invoice_lines", "/artifacts", "/events"],
    "advance": [],
    "protected": [
        "/claims/*/claim_reference",
        "/claims/*/award_reference",
        "/claims/*/client",
        "/claims/*/submitter",
        "/claims/*/expense_period_start",
        "/claims/*/expense_period_end",
        "/invoice_lines/*/line_id",
        "/invoice_lines/*/claim_reference",
        "/invoice_lines/*/vendor_name",
        "/invoice_lines/*/vendor_invoice_number",
        "/invoice_lines/*/invoice_received_date",
        "/invoice_lines/*/expense_date",
        "/invoice_lines/*/category",
        "/invoice_lines/*/amount_cents",
        "/invoice_lines/*/currency",
        "/invoice_lines/*/attendee_count",
        "/invoice_lines/*/description",
        "/artifacts",
        "/event_seq",
    ],
    "collections": {
        "/claims": {"key": "claim_reference"},
        "/invoice_lines": {"key": "line_id"},
        "/artifacts": {"key": "artifact_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed can break: references, artifact linkage and event history."""
    claims = after.get("claims") or {}
    lines = after.get("invoice_lines") or {}
    artifacts = after.get("artifacts") or {}
    events = after.get("events") or {}
    old_events = before.get("events") or {}

    for event_id, old_event in old_events.items():
        if events.get(event_id) != old_event:
            raise ValueError(
                f"event {event_id}: verification events are append-only; keep {event_id} exactly as recorded "
                "and record a new event instead"
            )

    per_line: Dict[str, List[dict]] = {}
    for event_id in sorted(events):
        event = events[event_id]
        line_id = event.get("line_id")
        if line_id not in lines:
            raise ValueError(
                f"event {event_id}: line_id {line_id!r} is not an invoice line; accepted values are existing line ids"
            )
        if lines[line_id].get("claim_reference") != event.get("claim_reference"):
            raise ValueError(
                f"event {event_id}: claim_reference {event.get('claim_reference')!r} does not match line {line_id} "
                f"({lines[line_id].get('claim_reference')!r})"
            )
        per_line.setdefault(line_id, []).append(event)

    for artifact_id, artifact in artifacts.items():
        line_id = artifact.get("line_id")
        if line_id not in lines:
            raise ValueError(
                f"artifact {artifact_id}: line_id {line_id!r} is not an invoice line; accepted values are existing line ids"
            )

    for line_id, line in lines.items():
        if line.get("claim_reference") not in claims:
            raise ValueError(
                f"line {line_id} field claim_reference: {line.get('claim_reference')!r} is not an indexed claim; "
                f"accepted values are {sorted(claims)}"
            )
        cited = sorted(line.get("artifact_ids") or [])
        attached = sorted(aid for aid, art in artifacts.items() if art.get("line_id") == line_id)
        if cited != attached:
            raise ValueError(
                f"line {line_id} field artifact_ids: {cited} does not match the artifacts attached to the line {attached}"
            )
        history = sorted(per_line.get(line_id, []), key=lambda e: (e.get("occurred_at"), e.get("event_id")))
        latest = history[-1]["event_id"] if history else None
        if line.get("last_event_id") != latest:
            raise ValueError(
                f"line {line_id} field last_event_id: {line.get('last_event_id')!r} is not the latest event "
                f"{latest!r}; a state change needs a new appended event"
            )
        if latest is not None and history[-1].get("new_state") != line.get("state"):
            raise ValueError(
                f"line {line_id} field state: {line.get('state')!r} contradicts the latest event {latest} "
                f"which set {history[-1].get('new_state')!r}"
            )


class GrantInvoices:
    """Invoice verification specialist's private queue for sponsored-award expense claims."""

    def __init__(self, config: dict):
        self.config = GrantInvoicesState(**config)

    # ------------------------------------------------------------------ helpers
    def _lines_of(self, claim_reference: str) -> List[InvoiceLine]:
        rows = [ln for ln in self.config.invoice_lines.values() if ln.claim_reference == claim_reference]
        rows.sort(key=lambda ln: (ln.invoice_received_date, ln.line_id))
        return rows

    def _artifacts_of(self, line_id: str) -> List[ReceiptArtifact]:
        rows = [a for a in self.config.artifacts.values() if a.line_id == line_id]
        rows.sort(key=lambda a: a.artifact_id)
        return rows

    def _events_of(self, line_id: str) -> List[VerificationEvent]:
        rows = [e for e in self.config.events.values() if e.line_id == line_id]
        rows.sort(key=lambda e: (e.occurred_at, e.event_id))
        return rows

    def _state_counts(self, claim_reference: str) -> Dict[str, int]:
        counts = {state: 0 for state in STATES}
        for line in self.config.invoice_lines.values():
            if line.claim_reference == claim_reference:
                counts[line.state] += 1
        return counts

    def _claim_header(self, claim: ClaimIndex) -> dict:
        lines = self._lines_of(claim.claim_reference)
        return {
            "claim_reference": claim.claim_reference,
            "award_reference": claim.award_reference,
            "client": claim.client,
            "submitter": claim.submitter,
            "expense_period_start": claim.expense_period_start,
            "expense_period_end": claim.expense_period_end,
            "reconciliation_due_date": claim.reconciliation_due_date,
            "line_count": len(lines),
            "state_counts": self._state_counts(claim.claim_reference),
        }

    def _line_summary(self, line: InvoiceLine) -> dict:
        return {
            "line_id": line.line_id,
            "vendor_name": line.vendor_name,
            "expense_date": line.expense_date,
            "invoice_received_date": line.invoice_received_date,
            "category": line.category,
            "amount_cents": line.amount_cents,
            "currency": line.currency,
            "attendee_count": line.attendee_count,
            "state": line.state,
            "artifact_count": len(line.artifact_ids),
            "last_event_id": line.last_event_id,
        }

    def _artifact_view(self, artifact: ReceiptArtifact, line: InvoiceLine) -> dict:
        return {
            "artifact_id": artifact.artifact_id,
            "kind": artifact.kind,
            "issued_date": artifact.issued_date,
            "artifact_vendor_name": artifact.artifact_vendor_name,
            "artifact_amount_cents": artifact.artifact_amount_cents,
            "amount_matches_line": artifact.artifact_amount_cents == line.amount_cents,
            "vendor_matches_line": artifact.artifact_vendor_name == line.vendor_name,
            "date_matches_line": artifact.issued_date == line.expense_date,
        }

    def _artifact_flags(self, artifact: ReceiptArtifact, line: InvoiceLine) -> dict:
        return {
            "artifact_id": artifact.artifact_id,
            "amount_matches_line": artifact.artifact_amount_cents == line.amount_cents,
            "vendor_matches_line": artifact.artifact_vendor_name == line.vendor_name,
            "date_matches_line": artifact.issued_date == line.expense_date,
        }

    def _digest_reference(self, claim_reference: str) -> str:
        count = sum(1 for e in self.config.events.values() if e.claim_reference == claim_reference)
        return "VRF-{}-{:02d}".format(claim_reference, max(count, 1))

    def _verified_category_amounts(self, claim_reference: str) -> Dict[str, int]:
        amounts = {category: 0 for category in CATEGORIES}
        for line in self._lines_of(claim_reference):
            if line.state == "VERIFIED":
                amounts[line.category] += line.amount_cents
        return amounts

    def _digest(self, claim_reference: str) -> dict:
        claim = self.config.claims[claim_reference]
        lines = self._lines_of(claim_reference)
        verified_amounts = self._verified_category_amounts(claim_reference)
        state_totals = {state: {"count": 0, "amount_cents": 0} for state in STATES}
        claim_total = 0
        for line in lines:
            state_totals[line.state]["count"] += 1
            state_totals[line.state]["amount_cents"] += line.amount_cents
            claim_total += line.amount_cents
        return {
            "claim_reference": claim.claim_reference,
            "award_reference": claim.award_reference,
            "expense_period_start": claim.expense_period_start,
            "expense_period_end": claim.expense_period_end,
            "verified_category_amounts": verified_amounts,
            "verified_total": sum(verified_amounts.values()),
            "state_totals": state_totals,
            "claim_total": claim_total,
            "digest_reference": self._digest_reference(claim_reference),
            "computed_at": _utc_z(self.config.current_time),
        }

    def _next_event_id(self) -> str:
        seq = int(self.config.event_seq)
        while True:
            seq += 1
            candidate = "VE-{:04d}".format(seq)
            if candidate not in self.config.events:
                return candidate

    def _commit_event(self, event: VerificationEvent) -> None:
        self.config.event_seq = int(event.event_id.split("-")[1])
        self.config.events[event.event_id] = event

    # -------------------------------------------------------------------- tools
    @tool
    def search_claims(
        self,
        claim_reference: str,
        match: Literal["exact", "prefix"] = "exact",
        state: Optional[Literal["VERIFIED", "PENDING", "REJECTED", "INCOMPLETE", "CANCELLED"]] = None,
    ) -> dict:
        """Search the private invoice queue by claim reference and list its line summaries.

        No fuzzy, vendor, amount or latest-claim fallback: an exact reference with no indexed
        claim returns 200 with matched_claims 0 and no claims. Line summaries carry line_id,
        which every later decision needs, and never carry private invoice numbers or notes.

        Args:
            claim_reference: Claim reference such as EXP-2026-06-014; case-sensitive. With
                match=prefix the trailing characters may be omitted to reveal near misses.
            match: "exact" (default) or "prefix".
            state: Optional invoice-state filter applied to the returned line summaries;
                omit to return lines in every state.

        Returns:
            query echo, matched_claims and a claims list of claim headers (period, due date,
            line_count, state_counts) each with its line summaries; no pagination.
        """
        if not isinstance(claim_reference, str):
            return _err("invalid_parameter", "claim_reference must be a string.", "claim_reference")
        if not isinstance(match, str) or match not in ("exact", "prefix"):
            return _err("invalid_parameter", "match must be one of exact, prefix.", "match")
        if state is not None and (not isinstance(state, str) or state not in STATES):
            return _err(
                "invalid_parameter",
                "state must be one of {}. ".format(", ".join(STATES)),
                "state",
            )

        if match == "exact":
            refs = [claim_reference] if claim_reference in self.config.claims else []
        else:
            refs = sorted(ref for ref in self.config.claims if ref.startswith(claim_reference))

        claims = []
        for ref in refs:
            claim = self.config.claims[ref]
            lines = self._lines_of(ref)
            if state is not None:
                lines = [ln for ln in lines if ln.state == state]
                if not lines:
                    continue
            header = self._claim_header(claim)
            header["lines"] = [self._line_summary(ln) for ln in lines]
            claims.append(header)

        return {
            "query": {"claim_reference": claim_reference, "match": match, "state": state},
            "matched_claims": len(claims),
            "claims": claims,
        }

    @tool
    def get_claim_invoice_lines(self, claim_reference: str) -> dict:
        """Read every invoice line filed under one exact claim reference, in all states.

        The result shows eligible VERIFIED lines beside the PENDING, REJECTED, INCOMPLETE and
        CANCELLED lines that must not enter reconciliation, and supplies the line_ids that
        decisions and private reads need. Lines filed under any other claim never appear.

        Args:
            claim_reference: Exact claim reference such as EXP-2026-06-014, taken from
                search_claims or from the claim email body; case-sensitive, never resolved
                fuzzily.

        Returns:
            The claim header with line_count and state_counts plus one public line summary per
            filed line (no vendor invoice numbers, descriptions, notes or artifact ids).
        """
        if not isinstance(claim_reference, str):
            return _err("invalid_parameter", "claim_reference must be a string.", "claim_reference")
        claim = self.config.claims.get(claim_reference)
        if claim is None:
            return _err(
                "claim_not_found",
                "No claim is indexed under {}.".format(claim_reference),
                "claim_reference",
            )
        payload = self._claim_header(claim)
        payload["lines"] = [self._line_summary(ln) for ln in self._lines_of(claim_reference)]
        return payload

    @tool
    def get_invoice_line(self, line_id: str) -> dict:
        """Read one invoice line's full private record and its complete decision history.

        This is the only read that exposes the private vendor invoice number, description,
        attendee count and receipt artifacts with recomputed match flags. Mismatched flags are
        reported and never correct the line or change its state.

        Args:
            line_id: Opaque line identifier such as ILN-5K6N9F, from get_claim_invoice_lines
                or search_claims; the authoritative key for every later decision.

        Returns:
            The private line record, its allowed_actions for the current state, every attached
            artifact with amount/vendor/date match flags, and the append-only events in order.
        """
        if not isinstance(line_id, str):
            return _err("invalid_parameter", "line_id must be a string.", "line_id")
        line = self.config.invoice_lines.get(line_id)
        if line is None:
            return _err(
                "line_not_found",
                "No invoice line is stored under {}.".format(line_id),
                "line_id",
            )
        if line.state == "PENDING":
            allowed = ["record_verification_decision"]
        elif line.state == "VERIFIED":
            allowed = ["reopen_verified_line"]
        else:
            allowed = []
        return {
            "line_id": line.line_id,
            "claim_reference": line.claim_reference,
            "vendor_name": line.vendor_name,
            "vendor_invoice_number": line.vendor_invoice_number,
            "invoice_received_date": line.invoice_received_date,
            "expense_date": line.expense_date,
            "category": line.category,
            "amount_cents": line.amount_cents,
            "currency": line.currency,
            "attendee_count": line.attendee_count,
            "description": line.description,
            "state": line.state,
            "allowed_actions": allowed,
            "last_event_id": line.last_event_id,
            "artifacts": [self._artifact_view(a, line) for a in self._artifacts_of(line.line_id)],
            "events": [e.model_dump() for e in self._events_of(line.line_id)],
        }

    @tool
    def record_verification_decision(
        self,
        line_id: str,
        decision: Literal["VERIFIED", "REJECTED", "INCOMPLETE"],
        reason_code: Optional[
            Literal[
                "RECEIPT_MISSING",
                "RECEIPT_ILLEGIBLE",
                "ITEMIZATION_INCOMPLETE",
                "VENDOR_NAME_MISMATCH",
                "DUPLICATE_INVOICE",
                "OUT_OF_PERIOD",
            ]
        ] = None,
        cited_artifact_ids: Optional[List[str]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record a verification outcome on one PENDING invoice line, with server-stamped evidence.

        Only the named line changes: a decision bound to a same-amount decoy line persists on
        that decoy, so confirm claim_reference and vendor_invoice_number with get_invoice_line
        first. A line already VERIFIED returns 409 already_verified naming the existing event;
        REJECTED, INCOMPLETE and CANCELLED lines return 409 protected_record. Every refusal
        leaves the line state and event log completely unchanged.

        Args:
            line_id: Opaque line identifier from get_claim_invoice_lines or get_invoice_line.
            decision: "VERIFIED" (evidence accepted, enters reconciliation), "REJECTED" or
                "INCOMPLETE".
            reason_code: Required for REJECTED and INCOMPLETE and refused with VERIFIED, from
                the closed reason catalog.
            cited_artifact_ids: Artifact ids from this line's artifacts array; a non-empty list
                is required for VERIFIED and optional otherwise.
            note: Optional private verifier note stored on the event only.

        Returns:
            The updated line summary, the created event (event_id, occurred_at), the cited
            artifacts' match flags as advisory warnings, the claim's recounted state_counts and
            the recomputed digest_reference.
        """
        if not isinstance(line_id, str):
            return _err("invalid_parameter", "line_id must be a string.", "line_id")
        if not isinstance(decision, str) or decision not in ("VERIFIED", "REJECTED", "INCOMPLETE"):
            return _err(
                "invalid_parameter",
                'decision must be one of "VERIFIED", "REJECTED", "INCOMPLETE".',
                "decision",
            )
        if reason_code is not None and not isinstance(reason_code, str):
            return _err("invalid_parameter", "reason_code must be a string or null.", "reason_code")
        if cited_artifact_ids is not None:
            if not isinstance(cited_artifact_ids, list) or any(
                not isinstance(aid, str) for aid in cited_artifact_ids
            ):
                return _err(
                    "invalid_parameter",
                    "cited_artifact_ids must be an array of artifact id strings.",
                    "cited_artifact_ids",
                )
        if note is not None and not isinstance(note, str):
            return _err("invalid_parameter", "note must be a string or null.", "note")

        line = self.config.invoice_lines.get(line_id)
        if line is None:
            return _err(
                "line_not_found",
                "No invoice line is stored under {}.".format(line_id),
                "line_id",
            )
        if line.state == "VERIFIED":
            return _err(
                "already_verified",
                "Line {} is already VERIFIED (event {}); reopen it with reopen_verified_line before "
                "recording another decision.".format(line.line_id, line.last_event_id),
                "line_id",
            )
        if line.state in ("REJECTED", "INCOMPLETE", "CANCELLED"):
            blocking = line.last_event_id or "none recorded"
            return _err(
                "protected_record",
                "Line {} is {} (last event {}) and cannot be re-decided; rejected, incomplete and "
                "cancelled records are terminal in this queue.".format(line.line_id, line.state, blocking),
                "line_id",
            )

        cited = list(cited_artifact_ids or [])
        attached = {a.artifact_id: a for a in self._artifacts_of(line.line_id)}
        unknown = [aid for aid in cited if aid not in attached]
        if decision == "VERIFIED":
            if not cited:
                return _err(
                    "artifact_citation_required",
                    "decision VERIFIED requires at least one cited artifact for line {}; accepted ids are "
                    "{}.".format(line.line_id, sorted(attached) or "none attached"),
                    "cited_artifact_ids",
                )
            if unknown:
                return _err(
                    "artifact_not_on_line",
                    "Cited artifacts {} do not belong to line {}; accepted ids are {}.".format(
                        unknown, line.line_id, sorted(attached) or "none attached"
                    ),
                    "cited_artifact_ids",
                )
            if reason_code is not None:
                return _err(
                    "reason_code_not_allowed",
                    "reason_code is only accepted with REJECTED or INCOMPLETE, not VERIFIED.",
                    "reason_code",
                )
        else:
            if reason_code is None:
                return _err(
                    "reason_code_required",
                    "decision {} requires reason_code, one of {}.".format(decision, ", ".join(REASON_CODES)),
                    "reason_code",
                )
            if reason_code not in REASON_CODES:
                return _err(
                    "reason_code_unknown",
                    "reason_code {} is not in the reason catalog: {}.".format(reason_code, ", ".join(REASON_CODES)),
                    "reason_code",
                )
            if unknown:
                return _err(
                    "artifact_not_on_line",
                    "Cited artifacts {} do not belong to line {}; accepted ids are {}.".format(
                        unknown, line.line_id, sorted(attached) or "none attached"
                    ),
                    "cited_artifact_ids",
                )

        event_id = self._next_event_id()
        event = VerificationEvent(
            event_id=event_id,
            line_id=line.line_id,
            claim_reference=line.claim_reference,
            event_type=decision,
            previous_state=line.state,
            new_state=decision,
            reason_code=reason_code,
            cited_artifact_ids=cited,
            note=note,
            actor=ACTOR,
            occurred_at=_utc_z(self.config.current_time),
        )
        updated = InvoiceLine.model_validate(
            {**line.model_dump(), "state": decision, "last_event_id": event_id}
        )
        self._commit_event(event)
        self.config.invoice_lines[line.line_id] = updated
        return {
            "line": {
                "line_id": updated.line_id,
                "claim_reference": updated.claim_reference,
                "category": updated.category,
                "amount_cents": updated.amount_cents,
                "attendee_count": updated.attendee_count,
                "state": updated.state,
                "last_event_id": updated.last_event_id,
            },
            "event": event.model_dump(),
            "artifact_match_flags": [self._artifact_flags(attached[aid], updated) for aid in cited],
            "state_counts": self._state_counts(updated.claim_reference),
            "digest_reference": self._digest_reference(updated.claim_reference),
        }

    @tool
    def reopen_verified_line(self, line_id: str, reason: str) -> dict:
        """Return a VERIFIED line to PENDING so a corrected decision can be recorded.

        Only correction path in this queue: reopen the wrongly verified line, then record the
        fresh decision. Both events stay in the append-only history. PENDING, REJECTED,
        INCOMPLETE and CANCELLED lines return 409 reopen_not_allowed and nothing is written, so
        previously rejected, incomplete and cancelled records stay unpromotable.

        Args:
            line_id: Opaque identifier of the currently VERIFIED line, from
                get_claim_invoice_lines or get_invoice_line.
            reason: Free-text reason for reopening, stored as the event note; blank is refused.

        Returns:
            The updated line summary, the created REOPENED event, the claim's recounted
            state_counts and the recomputed digest_reference for the changed evidence set.
        """
        if not isinstance(line_id, str):
            return _err("invalid_parameter", "line_id must be a string.", "line_id")
        if not isinstance(reason, str) or not reason.strip():
            return _err(
                "reason_required",
                "reason is required free text describing why the VERIFIED line is reopened.",
                "reason",
            )
        line = self.config.invoice_lines.get(line_id)
        if line is None:
            return _err(
                "line_not_found",
                "No invoice line is stored under {}.".format(line_id),
                "line_id",
            )
        if line.state != "VERIFIED":
            blocking = line.last_event_id or "none recorded"
            return _err(
                "reopen_not_allowed",
                "Line {} is {} (last event {}), not VERIFIED, so it cannot be reopened.".format(
                    line.line_id, line.state, blocking
                ),
                "line_id",
            )

        event_id = self._next_event_id()
        event = VerificationEvent(
            event_id=event_id,
            line_id=line.line_id,
            claim_reference=line.claim_reference,
            event_type="REOPENED",
            previous_state="VERIFIED",
            new_state="PENDING",
            reason_code=None,
            cited_artifact_ids=[],
            note=reason,
            actor=ACTOR,
            occurred_at=_utc_z(self.config.current_time),
        )
        updated = InvoiceLine.model_validate(
            {**line.model_dump(), "state": "PENDING", "last_event_id": event_id}
        )
        self._commit_event(event)
        self.config.invoice_lines[line.line_id] = updated
        return {
            "line": {
                "line_id": updated.line_id,
                "claim_reference": updated.claim_reference,
                "category": updated.category,
                "amount_cents": updated.amount_cents,
                "state": updated.state,
                "last_event_id": updated.last_event_id,
            },
            "event": event.model_dump(),
            "state_counts": self._state_counts(updated.claim_reference),
            "digest_reference": self._digest_reference(updated.claim_reference),
        }

    @tool
    def get_verification_digest(self, claim_reference: str) -> dict:
        """Publish the claim-level, non-private verification totals for award-limit and ledger checks.

        Computed from current line states and events at request time; nothing is persisted and no
        invoice state, rule, balance or worksheet value changes. Only VERIFIED lines contribute
        to verified_category_amounts and verified_total; a verified line over an award cap stays
        inside those totals because caps belong to the award rule register. Any decision or
        reopen changes state_totals and advances digest_reference.

        Args:
            claim_reference: Exact claim reference such as EXP-2026-06-014; case-sensitive and
                never resolved fuzzily.

        Returns:
            claim and award references, the June window, verified_category_amounts in USD cents
            for all three categories, verified_total, state_totals per state, claim_total, the
            digest_reference evidence token and computed_at.
        """
        if not isinstance(claim_reference, str):
            return _err("invalid_parameter", "claim_reference must be a string.", "claim_reference")
        if claim_reference not in self.config.claims:
            return _err(
                "claim_not_found",
                "No claim is indexed under {}.".format(claim_reference),
                "claim_reference",
            )
        return self._digest(claim_reference)

    @tool
    def list_protected_records(
        self,
        claim_reference: str,
        state: Optional[Literal["REJECTED", "INCOMPLETE", "CANCELLED"]] = None,
    ) -> dict:
        """Read back a claim's REJECTED, INCOMPLETE and CANCELLED lines and their last events.

        Independent proof that no terminal record was promoted, edited or voided: after a claim is
        reconciled the same states, reason codes and instants are still reported. Private vendor
        invoice numbers, descriptions and notes are not returned; get_invoice_line has those.

        Args:
            claim_reference: Exact claim reference such as EXP-2026-06-014.
            state: Optional filter to one protected state; omit to return all three together.

        Returns:
            protected_count and one record per terminal line with amount_cents, expense_date,
            artifact_count and its last_event (event_id, event_type, reason_code, occurred_at).
        """
        if not isinstance(claim_reference, str):
            return _err("invalid_parameter", "claim_reference must be a string.", "claim_reference")
        protected_states = ("REJECTED", "INCOMPLETE", "CANCELLED")
        if state is not None and (not isinstance(state, str) or state not in protected_states):
            return _err(
                "invalid_parameter",
                "state must be one of {}.".format(", ".join(protected_states)),
                "state",
            )
        if claim_reference not in self.config.claims:
            return _err(
                "claim_not_found",
                "No claim is indexed under {}.".format(claim_reference),
                "claim_reference",
            )

        records = []
        for line in self._lines_of(claim_reference):
            if line.state not in protected_states:
                continue
            if state is not None and line.state != state:
                continue
            history = self._events_of(line.line_id)
            last_event = None
            if history:
                newest = history[-1]
                last_event = {
                    "event_id": newest.event_id,
                    "event_type": newest.event_type,
                    "reason_code": newest.reason_code,
                    "occurred_at": newest.occurred_at,
                }
            records.append(
                {
                    "line_id": line.line_id,
                    "vendor_name": line.vendor_name,
                    "category": line.category,
                    "amount_cents": line.amount_cents,
                    "expense_date": line.expense_date,
                    "state": line.state,
                    "artifact_count": len(line.artifact_ids),
                    "last_event": last_event,
                }
            )
        return {
            "claim_reference": claim_reference,
            "protected_count": len(records),
            "records": records,
        }


DATABASE_SCHEMA = [
    ClaimIndex,
    InvoiceLine,
    ReceiptArtifact,
    VerificationEvent,
    GrantInvoicesState,
]

TOOL_CLASS = GrantInvoices
