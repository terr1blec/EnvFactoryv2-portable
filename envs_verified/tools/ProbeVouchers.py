from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

DENVER = timezone(timedelta(hours=-6))
CATEGORIES = ["LODGING", "MEALS", "AIRFARE", "MILEAGE", "REGISTRATION"]
LINE_STATES = ["POSTED", "REVERSED", "SUPERSEDED"]
REASONS = ["DUPLICATE_PAYMENT", "KEYING_ERROR", "RATE_CORRECTION", "TRAVEL_CANCELLED", "INELIGIBLE_EXPENSE"]
OUTCOMES = ["DUPLICATE_CONFIRMED", "SINGLE_LEGITIMATE_CHARGE", "REVERSAL_OBSERVED"]
AS_OF_OPEN = "2026-07-20T14:00:00+00:00"
CERTIFIER_ROLE = "VOUCHER_CONTROL_ANALYST"

Category = Literal["LODGING", "MEALS", "AIRFARE", "MILEAGE", "REGISTRATION"]
LineState = Literal["POSTED", "REVERSED", "SUPERSEDED"]
Direction = Literal["CHARGE", "REVERSAL"]
ReasonCode = Literal["DUPLICATE_PAYMENT", "KEYING_ERROR", "RATE_CORRECTION", "TRAVEL_CANCELLED", "INELIGIBLE_EXPENSE"]
Outcome = Literal["DUPLICATE_CONFIRMED", "SINGLE_LEGITIMATE_CHARGE", "REVERSAL_OBSERVED"]
CertState = Literal["DRAFT", "FINAL"]
ActorRole = Literal["SYSTEM_IMPORT", "VOUCHER_CONTROL_ANALYST"]
VoucherType = Literal["TRAVEL"]


class Voucher(BaseModel):
    voucher_reference: str = Field(description="Exact opaque voucher key.")
    fiscal_year: int = Field(description="Fiscal year of the payment document.")
    voucher_type: VoucherType = Field(default="TRAVEL", description="Document type.")
    staff_id: str = Field(description="Exact employee identifier recorded at posting.")
    department_code: str = Field(description="Department recorded at posting.")
    trip_purpose: str = Field(description="Approved travel event or purpose.")
    travel_start_date: str = Field(description="First travel calendar date (America/Denver).")
    travel_end_date: str = Field(description="Last travel calendar date (America/Denver).")
    currency: Literal["USD"] = Field(default="USD", description="ISO currency; USD only.")
    ledger_revision: int = Field(default=1, ge=1, description="Per-voucher ledger revision marker.")


class VoucherLine(BaseModel):
    posting_reference: str = Field(description="Exact opaque posting key.")
    voucher_reference: str = Field(description="Owning voucher key.")
    category: Category = Field(description="Shared expense category code.")
    amount_usd: float = Field(description="Positive USD amount with two decimals.")
    direction: Direction = Field(description="CHARGE or REVERSAL.")
    signed_effect_usd: float = Field(description="Positive for CHARGE, negative for REVERSAL.")
    transaction_date: str = Field(description="Service or invoice date (America/Denver).")
    posting_date: str = Field(description="Ledger posting date (America/Denver).")
    state: LineState = Field(description="POSTED, REVERSED or SUPERSEDED.")
    memo: str = Field(description="Short non-confidential line memo.")
    reverses_posting_reference: Optional[str] = Field(default=None, description="Original offset by a reversal line.")
    reversed_by_posting_reference: Optional[str] = Field(default=None, description="Reversal posting offsetting this line.")
    supersedes_posting_reference: Optional[str] = Field(default=None, description="Prior line this replacement replaces.")
    superseded_by_posting_reference: Optional[str] = Field(default=None, description="Replacement line for a superseded line.")


class LineStateEvent(BaseModel):
    event_reference: str = Field(description="Stable opaque event identifier.")
    posting_reference: str = Field(description="Posting the event applies to.")
    event: LineState = Field(description="Event code.")
    occurred_at: str = Field(description="Event instant in ISO 8601.")
    actor_role: ActorRole = Field(description="Role that caused the event.")
    reason_code: Optional[ReasonCode] = Field(default=None, description="Reason for a reversal event.")
    resulting_state: LineState = Field(description="Line state after the event.")


class EvidenceCertification(BaseModel):
    certification_reference: str = Field(description="Exact opaque certification key.")
    voucher_reference: str = Field(description="Voucher whose evidence was certified.")
    cited_posting_references: List[str] = Field(description="Cited exact posting keys.")
    outcome: Outcome = Field(description="Asserted voucher-control outcome.")
    lodging_total_reviewed_usd: float = Field(description="Recomputed POSTED LODGING subtotal at validation.")
    duplicated_amount_usd: float = Field(description="Amount asserted as duplicated.")
    recoverable_amount_usd: float = Field(description="Amount asserted recoverable.")
    ledger_revision: int = Field(description="Voucher ledger revision validated against.")
    as_of: str = Field(description="Instant evidence was validated.")
    state: CertState = Field(default="DRAFT", description="DRAFT or FINAL.")
    created_at: str = Field(description="Draft creation instant.")
    finalized_at: Optional[str] = Field(default=None, description="Finalization instant.")
    certifier_role: Literal["VOUCHER_CONTROL_ANALYST"] = Field(default=CERTIFIER_ROLE, description="Fixed certifier role.")
    supersedes_certification_reference: Optional[str] = Field(default=None, description="Prior FINAL superseded.")
    superseded_by_certification_reference: Optional[str] = Field(default=None, description="Later FINAL superseding this record.")


class MainModel(BaseModel):
    current_time: str = Field(default=AS_OF_OPEN, description="Current instant in ISO 8601.")
    vouchers: Dict[str, Voucher] = Field(default_factory=dict, description="Voucher headers keyed by voucher reference.")
    voucher_lines: Dict[str, VoucherLine] = Field(default_factory=dict, description="Posting lines keyed by posting reference.")
    line_state_events: Dict[str, LineStateEvent] = Field(default_factory=dict, description="Append-only state history.")
    certifications: Dict[str, EvidenceCertification] = Field(default_factory=dict, description="Evidence certifications.")
    certification_seq: int = Field(default=0, ge=0, description="Certification counter.")
    event_seq: int = Field(default=0, ge=0, description="Line state event counter.")
    posting_seq: int = Field(default=0, ge=0, description="Reversal posting counter.")


DATABASE_SCHEMA = [Voucher, VoucherLine, LineStateEvent, EvidenceCertification, MainModel]

AUTHORING_POLICY = {
    "seed": ["/vouchers", "/voucher_lines", "/line_state_events"],
    "advance": [],
    "protected": ["/current_time", "/certification_seq", "/event_seq", "/posting_seq"],
    "collections": {},
}


def _usd(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01")))


def _cents(value: float) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value())


def _parse_day(value: str, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD format")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD format")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD format")
    return parsed


def _denver_iso(instant: str) -> str:
    parsed = datetime.fromisoformat(instant)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(DENVER).isoformat()


def _denver_day(instant: str) -> str:
    parsed = datetime.fromisoformat(instant)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(DENVER).date().isoformat()


def _refusal(code: str, message: str, field: str) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _voucher_payload(model: MainModel, voucher: Voucher) -> dict:
    lines = [
        line for line in model.voucher_lines.values()
        if line.voucher_reference == voucher.voucher_reference
    ]
    lines.sort(key=lambda line: line.posting_reference)
    subtotals = {category: 0 for category in CATEGORIES}
    for line in lines:
        if line.state == "POSTED" and line.direction == "CHARGE":
            subtotals[line.category] += _cents(line.amount_usd)
    posted_total = sum(subtotals.values())
    return {
        "voucher_reference": voucher.voucher_reference,
        "fiscal_year": voucher.fiscal_year,
        "voucher_type": voucher.voucher_type,
        "staff_id": voucher.staff_id,
        "department_code": voucher.department_code,
        "trip_purpose": voucher.trip_purpose,
        "travel_start_date": voucher.travel_start_date,
        "travel_end_date": voucher.travel_end_date,
        "currency": voucher.currency,
        "ledger_revision": voucher.ledger_revision,
        "as_of": _denver_iso(model.current_time),
        "time_zone": "America/Denver",
        "lines": [_line_payload(line) for line in lines],
        "category_subtotals_usd": {code: _usd(total / 100) for code, total in subtotals.items()},
        "posted_total_usd": _usd(posted_total / 100),
    }


def _line_payload(line: VoucherLine) -> dict:
    return {
        "posting_reference": line.posting_reference,
        "category": line.category,
        "amount_usd": _usd(line.amount_usd),
        "direction": line.direction,
        "signed_effect_usd": _usd(line.signed_effect_usd),
        "transaction_date": line.transaction_date,
        "posting_date": line.posting_date,
        "state": line.state,
        "memo": line.memo,
        "reverses_posting_reference": line.reverses_posting_reference,
        "reversed_by_posting_reference": line.reversed_by_posting_reference,
        "supersedes_posting_reference": line.supersedes_posting_reference,
        "superseded_by_posting_reference": line.superseded_by_posting_reference,
    }


def _cert_payload(model: MainModel, cert: EvidenceCertification) -> dict:
    voucher = model.vouchers.get(cert.voucher_reference)
    current_revision = voucher.ledger_revision if voucher else None
    is_current_final = (
        cert.state == "FINAL" and cert.superseded_by_certification_reference is None
    )
    return {
        "certification_reference": cert.certification_reference,
        "voucher_reference": cert.voucher_reference,
        "cited_posting_references": list(cert.cited_posting_references),
        "outcome": cert.outcome,
        "lodging_total_reviewed_usd": _usd(cert.lodging_total_reviewed_usd),
        "duplicated_amount_usd": _usd(cert.duplicated_amount_usd),
        "recoverable_amount_usd": _usd(cert.recoverable_amount_usd),
        "ledger_revision": cert.ledger_revision,
        "as_of": cert.as_of,
        "state": cert.state,
        "created_at": cert.created_at,
        "finalized_at": cert.finalized_at,
        "certifier_role": cert.certifier_role,
        "supersedes_certification_reference": cert.supersedes_certification_reference,
        "superseded_by_certification_reference": cert.superseded_by_certification_reference,
        "voucher_current_ledger_revision": current_revision,
        "is_stale": current_revision != cert.ledger_revision,
        "is_current_final": is_current_final,
    }


def _event_payload(event: LineStateEvent) -> dict:
    return {
        "event_reference": event.event_reference,
        "event": event.event,
        "occurred_at": event.occurred_at,
        "actor_role": event.actor_role,
        "reason_code": event.reason_code,
        "resulting_state": event.resulting_state,
    }


def _posted_lodging_charges(model: MainModel, voucher_reference: str) -> List[VoucherLine]:
    rows = [
        line for line in model.voucher_lines.values()
        if line.voucher_reference == voucher_reference
        and line.category == "LODGING"
        and line.direction == "CHARGE"
        and line.state == "POSTED"
    ]
    rows.sort(key=lambda line: line.posting_reference)
    return rows


def _lodging_subtotal_cents(model: MainModel, voucher_reference: str) -> int:
    return sum(_cents(line.amount_usd) for line in _posted_lodging_charges(model, voucher_reference))


def _seed_state() -> dict:
    opening = datetime(2026, 7, 20, 8, 0, tzinfo=DENVER).isoformat()
    vouchers: Dict[str, Voucher] = {}
    lines: Dict[str, VoucherLine] = {}
    events: Dict[str, LineStateEvent] = {}
    event_seq = 0

    def add_event(posting: str, event: str, actor: str, reason: Optional[str], resulting: str) -> None:
        nonlocal event_seq
        event_seq += 1
        ref = f"EVT-2026-{event_seq:05d}"
        events[ref] = LineStateEvent(
            event_reference=ref,
            posting_reference=posting,
            event=event,
            occurred_at=opening,
            actor_role=actor,
            reason_code=reason,
            resulting_state=resulting,
        )

    def add_voucher(ref: str, staff: str, dept: str, purpose: str, start: str, end: str) -> None:
        vouchers[ref] = Voucher(
            voucher_reference=ref,
            fiscal_year=2026,
            voucher_type="TRAVEL",
            staff_id=staff,
            department_code=dept,
            trip_purpose=purpose,
            travel_start_date=start,
            travel_end_date=end,
            currency="USD",
            ledger_revision=1,
        )

    def add_line(posting: str, voucher: str, cat: str, amount: float, txn: str, posted: str, memo: str,
                 direction: str = "CHARGE", state: str = "POSTED",
                 reverses: Optional[str] = None, reversed_by: Optional[str] = None,
                 supersedes: Optional[str] = None, superseded_by: Optional[str] = None) -> None:
        signed = amount if direction == "CHARGE" else -amount
        lines[posting] = VoucherLine(
            posting_reference=posting,
            voucher_reference=voucher,
            category=cat,
            amount_usd=amount,
            direction=direction,
            signed_effect_usd=signed,
            transaction_date=txn,
            posting_date=posted,
            state=state,
            memo=memo,
            reverses_posting_reference=reverses,
            reversed_by_posting_reference=reversed_by,
            supersedes_posting_reference=supersedes,
            superseded_by_posting_reference=superseded_by,
        )

    # Subject voucher: Spring Utility Leadership Conference, EMP-10472
    add_voucher("TRV-2026-05-0187", "EMP-10472", "PW-FLEET",
                "Spring Utility Leadership Conference", "2026-05-19", "2026-05-22")
    add_line("PST-2026-05-0187-01", "TRV-2026-05-0187", "LODGING", 486.40,
             "2026-05-19", "2026-05-27", "Hotel folio, conference block, night 1 of 3")
    add_line("PST-2026-05-0187-02", "TRV-2026-05-0187", "LODGING", 486.40,
             "2026-05-21", "2026-06-09", "Hotel folio resubmission, night charge total")
    add_event("PST-2026-05-0187-01", "POSTED", "SYSTEM_IMPORT", None, "POSTED")
    add_event("PST-2026-05-0187-02", "POSTED", "SYSTEM_IMPORT", None, "POSTED")

    # Namesake decoy: EMP-10519, Parks & Recreation, June trip
    add_voucher("TRV-2026-05-0148", "EMP-10519", "PR-REC",
                "Regional Parks Stewardship Institute", "2026-06-08", "2026-06-11")
    add_line("PST-2026-05-0148-01", "TRV-2026-05-0148", "LODGING", 512.00,
             "2026-06-08", "2026-06-16", "Hotel folio, institute lodging")
    add_line("PST-2026-05-0148-02", "TRV-2026-05-0148", "MILEAGE", 88.20,
             "2026-06-08", "2026-06-16", "Personal vehicle mileage, corrected odometer",
             supersedes="PST-2026-05-0148-03")
    add_line("PST-2026-05-0148-03", "TRV-2026-05-0148", "MILEAGE", 62.40,
             "2026-06-08", "2026-06-16", "Personal vehicle mileage, original entry",
             state="SUPERSEDED", superseded_by="PST-2026-05-0148-02")
    add_event("PST-2026-05-0148-01", "POSTED", "SYSTEM_IMPORT", None, "POSTED")
    add_event("PST-2026-05-0148-03", "POSTED", "SYSTEM_IMPORT", None, "POSTED")
    add_event("PST-2026-05-0148-03", "SUPERSEDED", "SYSTEM_IMPORT", None, "SUPERSEDED")
    add_event("PST-2026-05-0148-02", "POSTED", "SYSTEM_IMPORT", None, "POSTED")

    # Subject's other-trip decoy voucher, June workshop
    add_voucher("TRV-2026-06-0092", "EMP-10472", "PW-FLEET",
                "Fleet Maintenance Supervisor Workshop", "2026-06-23", "2026-06-24")
    add_line("PST-2026-06-0092-01", "TRV-2026-06-0092", "REGISTRATION", 275.00,
             "2026-06-23", "2026-06-30", "Workshop registration fee")
    add_event("PST-2026-06-0092-01", "POSTED", "SYSTEM_IMPORT", None, "POSTED")

    return {
        "current_time": AS_OF_OPEN,
        "vouchers": vouchers,
        "voucher_lines": lines,
        "line_state_events": events,
        "certifications": {},
        "certification_seq": 0,
        "event_seq": event_seq,
        "posting_seq": 0,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    vouchers = after.get("vouchers") or {}
    lines = after.get("voucher_lines") or {}
    events = after.get("line_state_events") or {}
    certs = after.get("certifications") or {}

    for ref, line in lines.items():
        if line.get("voucher_reference") not in vouchers:
            raise ValueError(
                f"voucher line {ref}: voucher_reference {line.get('voucher_reference')!r} "
                f"must name an existing voucher; add voucher {line.get('voucher_reference')!r} "
                f"to /vouchers or cite one of {sorted(vouchers)}"
            )
        for field in ("reverses_posting_reference", "supersedes_posting_reference"):
            target = line.get(field)
            if target is not None and target not in lines:
                raise ValueError(
                    f"voucher line {ref}: {field} {target!r} must name an existing posting; "
                    f"use null or an existing posting reference"
                )
        for field in ("reversed_by_posting_reference", "superseded_by_posting_reference"):
            target = line.get(field)
            if target is not None and target not in lines:
                raise ValueError(
                    f"voucher line {ref}: {field} {target!r} must name an existing posting; "
                    f"use null or an existing posting reference"
                )

    for event_ref, event in events.items():
        if event.get("posting_reference") not in lines:
            raise ValueError(
                f"line state event {event_ref}: posting_reference "
                f"{event.get('posting_reference')!r} must name an existing posting line"
            )

    for cert_ref, cert in certs.items():
        voucher_ref = cert.get("voucher_reference")
        if voucher_ref not in vouchers:
            raise ValueError(
                f"certification {cert_ref}: voucher_reference {voucher_ref!r} must name an existing voucher"
            )
        for posting in cert.get("cited_posting_references") or []:
            row = lines.get(posting)
            if row is None:
                raise ValueError(
                    f"certification {cert_ref}: cited posting {posting!r} must name an existing posting line"
                )
            if row.get("voucher_reference") != voucher_ref:
                raise ValueError(
                    f"certification {cert_ref}: cited posting {posting!r} belongs to "
                    f"{row.get('voucher_reference')!r}, not {voucher_ref!r}"
                )

    if mode == "seed":
        previous_lines = (before.get("voucher_lines") or {})
        immutable = (
            "voucher_reference", "category", "amount_usd", "direction",
            "signed_effect_usd", "transaction_date", "posting_date",
            "reverses_posting_reference",
        )
        for ref, old in previous_lines.items():
            new = lines.get(ref)
            if new is None:
                raise ValueError(
                    f"voucher line {ref}: posted ledger lines are append-only and cannot be removed"
                )
            for field in immutable:
                if new.get(field) != old.get(field):
                    raise ValueError(
                        f"voucher line {ref}: field {field} is immutable once posted "
                        f"(was {old.get(field)!r}, would become {new.get(field)!r}); "
                        f"append a replacement or reversal line instead"
                    )
        previous_events = (before.get("line_state_events") or {})
        for ref, old in previous_events.items():
            if events.get(ref) != old:
                raise ValueError(
                    f"line state event {ref}: state history is append-only and cannot be edited or removed"
                )


def _exact_key(value: object) -> Optional[str]:
    if not isinstance(value, str):
        return None
    if value != value.strip() or value == "":
        return None
    return value


def _amount_cents(value: object) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    quantized = dec.quantize(Decimal("0.01"))
    if quantized != dec:
        return None
    return int(quantized * 100)


class ProbeVouchers:
    def __init__(self, config: dict):
        if not config:
            config = _seed_state()
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _voucher(self, reference: Optional[str]) -> Optional[Voucher]:
        if reference is None:
            return None
        return self.config.vouchers.get(reference)

    def _certification(self, reference: Optional[str]) -> Optional[EvidenceCertification]:
        if reference is None:
            return None
        return self.config.certifications.get(reference)

    def _next_certification_reference(self) -> str:
        seq = self.config.certification_seq
        while True:
            seq += 1
            candidate = f"CERT-2026-{seq:04d}"
            if candidate not in self.config.certifications:
                return candidate

    def _next_event_reference(self, seq: int) -> str:
        candidate = f"EVT-2026-{seq:05d}"
        while candidate in self.config.line_state_events:
            seq += 1
            candidate = f"EVT-2026-{seq:05d}"
        return candidate

    def _next_reversal_reference(self, voucher_reference: str) -> str:
        base = voucher_reference[3:] if voucher_reference.startswith("TRV") else voucher_reference
        seq = 0
        while True:
            seq += 1
            candidate = f"PST{base}-R{seq}"
            if candidate not in self.config.voucher_lines:
                return candidate

    def _validate_certification(
        self,
        voucher_reference: str,
        cited: List[str],
        outcome: str,
        lodging_cents: int,
        duplicated_cents: int,
        recoverable_cents: int,
    ) -> Optional[str]:
        voucher = self.config.vouchers.get(voucher_reference)
        if voucher is None:
            return "voucher_reference"
        rows: List[VoucherLine] = []
        for posting in cited:
            line = self.config.voucher_lines.get(posting)
            if line is None or line.voucher_reference != voucher_reference:
                return "cited_posting_references"
            rows.append(line)

        start = _parse_day(voucher.travel_start_date, "travel_start_date")
        end = _parse_day(voucher.travel_end_date, "travel_end_date")
        current_cents = _lodging_subtotal_cents(self.config, voucher_reference)

        def in_window(line: VoucherLine) -> bool:
            try:
                day = _parse_day(line.transaction_date, "transaction_date")
            except ValueError:
                return False
            return start <= day <= end

        if outcome == "DUPLICATE_CONFIRMED":
            if len(rows) != 2:
                return "cited_posting_references"
            for line in rows:
                if line.category != "LODGING" or line.direction != "CHARGE" or line.state != "POSTED":
                    return "cited_posting_references"
                if not in_window(line):
                    return "cited_posting_references"
            if _cents(rows[0].amount_usd) != _cents(rows[1].amount_usd):
                return "cited_posting_references"
            if lodging_cents != current_cents:
                return "lodging_total_reviewed_usd"
            if duplicated_cents != _cents(rows[0].amount_usd):
                return "duplicated_amount_usd"
            if recoverable_cents != duplicated_cents:
                return "recoverable_amount_usd"
            return None

        if outcome == "SINGLE_LEGITIMATE_CHARGE":
            if len(rows) != 1:
                return "cited_posting_references"
            line = rows[0]
            if line.category != "LODGING" or line.direction != "CHARGE" or line.state != "POSTED":
                return "cited_posting_references"
            if not in_window(line):
                return "cited_posting_references"
            if len(_posted_lodging_charges(self.config, voucher_reference)) != 1:
                return "cited_posting_references"
            if lodging_cents != current_cents:
                return "lodging_total_reviewed_usd"
            if duplicated_cents != 0:
                return "duplicated_amount_usd"
            if recoverable_cents != 0:
                return "recoverable_amount_usd"
            return None

        if outcome == "REVERSAL_OBSERVED":
            if not rows:
                return "cited_posting_references"
            reversed_charge: Optional[VoucherLine] = None
            for line in rows:
                if line.category != "LODGING":
                    continue
                if line.direction == "CHARGE" and line.state == "REVERSED":
                    offset = self.config.voucher_lines.get(line.reversed_by_posting_reference or "")
                    if offset is None or offset.direction != "REVERSAL":
                        return "cited_posting_references"
                    reversed_charge = line
                elif line.direction == "REVERSAL":
                    original = self.config.voucher_lines.get(line.reverses_posting_reference or "")
                    if original is None or original.voucher_reference != voucher_reference:
                        return "cited_posting_references"
                    if reversed_charge is None:
                        reversed_charge = original
            if reversed_charge is None:
                return "cited_posting_references"
            if lodging_cents != current_cents:
                return "lodging_total_reviewed_usd"
            if duplicated_cents != _cents(reversed_charge.amount_usd):
                return "duplicated_amount_usd"
            if recoverable_cents != 0:
                return "recoverable_amount_usd"
            return None

        return "outcome"

    # -------------------------------------------------------------------- tools
    @tool
    def get_voucher(self, voucher_reference: str) -> dict:
        """Open one travel voucher by its exact reference and read its posting evidence.

        Args:
            voucher_reference: Exact complete voucher key discovered from the CURRENT exception
                packet in ProbeFiles. Blank, wildcard, partial or unknown values are refused.

        Returns:
            The voucher header, every posting line with category, USD amount, direction, signed
            effect, transaction and posting dates, state and reversal/supersede links, the
            POSTED-only category subtotals and posted_total_usd, plus ledger_revision and as_of.
        """
        key = _exact_key(voucher_reference)
        voucher = self._voucher(key)
        if voucher is None:
            return _refusal(
                "VOUCHER_NOT_FOUND",
                "No voucher matches the exact reference.",
                "voucher_reference",
            )
        return _voucher_payload(self.config, voucher)

    @tool
    def get_posting(self, posting_reference: str) -> dict:
        """Trace one exact posting reference to its voucher, links and state history.

        Args:
            posting_reference: Exact complete posting key obtained from get_voucher or from a
                bounded composite result. Blank, wildcard, partial or unknown values are refused.

        Returns:
            The posting with its owning voucher pointer, staff ID, category, USD amount, direction,
            signed effect, dates, state, reversal/supersede links and the append-only state_history
            entries (event, occurred_at, actor_role, reason_code, resulting_state), plus as_of.
        """
        key = _exact_key(posting_reference)
        line = self.config.voucher_lines.get(key) if key else None
        if line is None:
            return _refusal(
                "POSTING_NOT_FOUND",
                "No posting matches the exact reference.",
                "posting_reference",
            )
        voucher = self.config.vouchers.get(line.voucher_reference)
        history = [
            event for event in self.config.line_state_events.values()
            if event.posting_reference == line.posting_reference
        ]
        history.sort(key=lambda event: event.event_reference)
        payload = _line_payload(line)
        payload.update(
            {
                "voucher_reference": line.voucher_reference,
                "voucher_ledger_revision": voucher.ledger_revision if voucher else None,
                "staff_id": voucher.staff_id if voucher else None,
                "state_history": [_event_payload(event) for event in history],
                "as_of": _denver_iso(self.config.current_time),
            }
        )
        return payload

    @tool
    def query_voucher_postings(
        self,
        staff_id: str,
        start_date: str,
        end_date: str,
        category: str,
    ) -> dict:
        """Fallback lookup when an exact voucher reference is stale: one exact staff ID, a travel-date
        window of at most 31 days and exactly one category code.

        Args:
            staff_id: Exact employee identifier from the CURRENT attachment or an exact voucher
                header; names, initials and department codes are not accepted.
            start_date: Inclusive start of the travel-date window in YYYY-MM-DD (America/Denver).
            end_date: Inclusive end of the travel-date window in YYYY-MM-DD; at most 31 days after
                start_date.
            category: Exactly one of LODGING, MEALS, AIRFARE, MILEAGE, REGISTRATION.

        Returns:
            The echoed window, category and as_of with result_count and bounded results, each carrying
            its voucher and posting reference plus line state, or refinement guidance when nothing
            matched. Every row can be escalated to get_voucher and get_posting by its exact key.
        """
        staff = _exact_key(staff_id)
        if staff is None:
            return _refusal(
                "COMPOSITE_INVALID",
                "Use one exact staff ID, an inclusive travel-date window of at most 31 days, "
                "and exactly one category code.",
                "staff_id",
            )
        if not isinstance(category, str) or category not in CATEGORIES:
            return _refusal(
                "COMPOSITE_INVALID",
                "Use one exact staff ID, an inclusive travel-date window of at most 31 days, "
                "and exactly one category code.",
                "category",
            )
        try:
            start = _parse_day(start_date, "start_date")
        except ValueError:
            return _refusal(
                "COMPOSITE_INVALID",
                "start_date must be an inclusive YYYY-MM-DD calendar date.",
                "start_date",
            )
        try:
            end = _parse_day(end_date, "end_date")
        except ValueError:
            return _refusal(
                "COMPOSITE_INVALID",
                "end_date must be an inclusive YYYY-MM-DD calendar date.",
                "end_date",
            )
        if end < start:
            return _refusal(
                "COMPOSITE_INVALID",
                "end_date must not precede start_date.",
                "end_date",
            )
        inclusive_days = (end - start).days + 1
        if inclusive_days > 31:
            return _refusal(
                "COMPOSITE_INVALID",
                "The inclusive travel-date window must span 31 days or fewer.",
                "end_date",
            )

        results: List[dict] = []
        for line in self.config.voucher_lines.values():
            if line.category != category:
                continue
            voucher = self.config.vouchers.get(line.voucher_reference)
            if voucher is None or voucher.staff_id != staff:
                continue
            try:
                travel_start = _parse_day(voucher.travel_start_date, "travel_start_date")
                travel_end = _parse_day(voucher.travel_end_date, "travel_end_date")
            except ValueError:
                continue
            if travel_end < start or travel_start > end:
                continue
            results.append(
                {
                    "voucher_reference": voucher.voucher_reference,
                    "staff_id": voucher.staff_id,
                    "department_code": voucher.department_code,
                    "fiscal_year": voucher.fiscal_year,
                    "travel_start_date": voucher.travel_start_date,
                    "travel_end_date": voucher.travel_end_date,
                    "voucher_ledger_revision": voucher.ledger_revision,
                    "posting_reference": line.posting_reference,
                    "amount_usd": _usd(line.amount_usd),
                    "direction": line.direction,
                    "transaction_date": line.transaction_date,
                    "posting_date": line.posting_date,
                    "state": line.state,
                }
            )
        results.sort(key=lambda row: (row["voucher_reference"], row["posting_reference"]))
        refinement = None
        if not results:
            refinement = (
                "No postings matched this bounded composite. Narrow or shift the travel-date "
                "window, or choose one other known category code; broaden no further than "
                "31 inclusive days."
            )
        return {
            "staff_id": staff,
            "window": {
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "inclusive_days": inclusive_days,
            },
            "category": category,
            "as_of": _denver_iso(self.config.current_time),
            "result_count": len(results),
            "results": results,
            "refinement": refinement,
        }

    @tool
    def create_certification(
        self,
        voucher_reference: str,
        cited_posting_references: List[str],
        outcome: Literal["DUPLICATE_CONFIRMED", "SINGLE_LEGITIMATE_CHARGE", "REVERSAL_OBSERVED"],
        lodging_total_reviewed_usd: float,
        duplicated_amount_usd: float,
        recoverable_amount_usd: float,
    ) -> dict:
        """Create the DRAFT voucher-control certification that ProbeFindings cites instead of a ledger copy.

        Args:
            voucher_reference: Exact voucher key previously opened with get_voucher.
            cited_posting_references: Exact posting keys from that voucher; no duplicates, no
                postings owned by another voucher.
            outcome: DUPLICATE_CONFIRMED, SINGLE_LEGITIMATE_CHARGE or REVERSAL_OBSERVED; the cited
                lines and their current states must support it.
            lodging_total_reviewed_usd: POSTED LODGING subtotal read from the voucher, in USD.
            duplicated_amount_usd: Repeated/reversed lodging charge in USD; 0.00 for a single charge.
            recoverable_amount_usd: USD amount recoverable; equals the duplicated amount only for
                DUPLICATE_CONFIRMED and is 0.00 otherwise.

        Returns:
            The stored DRAFT certification with its exact certification_reference, cited postings,
            asserted amounts, ledger_revision, as_of, state and supersession pointers. The ledger
            itself is not altered; call finalize_certification to make it citable.
        """
        key = _exact_key(voucher_reference)
        if self._voucher(key) is None:
            return _refusal(
                "VOUCHER_NOT_FOUND",
                "No voucher matches the exact reference.",
                "voucher_reference",
            )
        if not isinstance(cited_posting_references, list) or not cited_posting_references:
            return _refusal(
                "CERTIFICATION_MISMATCH",
                "Cited postings and asserted outcome or USD amounts must match the current ledger.",
                "cited_posting_references",
            )
        cited: List[str] = []
        for value in cited_posting_references:
            token = _exact_key(value)
            if token is None or token in cited:
                return _refusal(
                    "CERTIFICATION_MISMATCH",
                    "Cited postings and asserted outcome or USD amounts must match the current ledger.",
                    "cited_posting_references",
                )
            cited.append(token)
        if not isinstance(outcome, str) or outcome not in OUTCOMES:
            return _refusal(
                "CERTIFICATION_MISMATCH",
                "Cited postings and asserted outcome or USD amounts must match the current ledger.",
                "outcome",
            )
        amounts: Dict[str, int] = {}
        for field, value in (
            ("lodging_total_reviewed_usd", lodging_total_reviewed_usd),
            ("duplicated_amount_usd", duplicated_amount_usd),
            ("recoverable_amount_usd", recoverable_amount_usd),
        ):
            cents = _amount_cents(value)
            if cents is None or cents < 0:
                return _refusal(
                    "CERTIFICATION_MISMATCH",
                    "Cited postings and asserted outcome or USD amounts must match the current ledger.",
                    field,
                )
            amounts[field] = cents

        problem = self._validate_certification(
            key,
            cited,
            outcome,
            amounts["lodging_total_reviewed_usd"],
            amounts["duplicated_amount_usd"],
            amounts["recoverable_amount_usd"],
        )
        if problem is not None:
            return _refusal(
                "CERTIFICATION_MISMATCH",
                "Cited postings and asserted outcome or USD amounts must match the current ledger.",
                problem,
            )

        voucher = self.config.vouchers[key]
        reference = self._next_certification_reference()
        as_of = _denver_iso(self.config.current_time)
        record = EvidenceCertification(
            certification_reference=reference,
            voucher_reference=key,
            cited_posting_references=cited,
            outcome=outcome,
            lodging_total_reviewed_usd=_usd(amounts["lodging_total_reviewed_usd"] / 100),
            duplicated_amount_usd=_usd(amounts["duplicated_amount_usd"] / 100),
            recoverable_amount_usd=_usd(amounts["recoverable_amount_usd"] / 100),
            ledger_revision=voucher.ledger_revision,
            as_of=as_of,
            state="DRAFT",
            created_at=as_of,
            finalized_at=None,
            certifier_role=CERTIFIER_ROLE,
            supersedes_certification_reference=None,
            superseded_by_certification_reference=None,
        )
        data = self.config.model_dump()
        data["certifications"] = dict(data["certifications"])
        data["certifications"][reference] = record.model_dump()
        data["certification_seq"] = int(reference.rsplit("-", 1)[1])
        self.config = MainModel(**data)
        return _cert_payload(self.config, self.config.certifications[reference])

    @tool
    def finalize_certification(self, certification_reference: str) -> dict:
        """Promote a validated DRAFT certification to FINAL so ProbeFindings can cite it, provided the
        cited evidence and voucher ledger revision are still current.

        Args:
            certification_reference: Exact certification key returned by create_certification; no
                list, prefix or wildcard lookup exists.

        Returns:
            The FINAL certification with finalized_at and supersession pointers; a successful newer
            FINAL marks the previous current FINAL for the same voucher as superseded. Voucher and
            posting state are unchanged; a changed ledger refuses finalization and keeps the DRAFT.
        """
        key = _exact_key(certification_reference)
        cert = self._certification(key)
        if cert is None:
            return _refusal(
                "CERTIFICATION_NOT_FOUND",
                "No certification matches the exact reference.",
                "certification_reference",
            )
        if cert.state != "DRAFT":
            return _refusal(
                "CERTIFICATION_NOT_DRAFT",
                "Only a DRAFT certification can be finalized.",
                "certification_reference",
            )
        voucher = self.config.vouchers.get(cert.voucher_reference)
        problem: Optional[str] = "voucher_reference"
        if voucher is not None and voucher.ledger_revision == cert.ledger_revision:
            problem = self._validate_certification(
                cert.voucher_reference,
                list(cert.cited_posting_references),
                cert.outcome,
                _cents(cert.lodging_total_reviewed_usd),
                _cents(cert.duplicated_amount_usd),
                _cents(cert.recoverable_amount_usd),
            )
        if problem is not None:
            return _refusal(
                "CERTIFICATION_STALE",
                "The ledger evidence changed after the draft; read the voucher again and create "
                "a new certification.",
                "certification_reference",
            )

        prior: Optional[str] = None
        finals = [
            other for other in self.config.certifications.values()
            if other.voucher_reference == cert.voucher_reference
            and other.state == "FINAL"
            and other.superseded_by_certification_reference is None
        ]
        finals.sort(key=lambda other: other.certification_reference)
        if finals:
            prior = finals[-1].certification_reference

        data = self.config.model_dump()
        data["certifications"] = {ref: dict(row) for ref, row in data["certifications"].items()}
        now = _denver_iso(self.config.current_time)
        updated = data["certifications"][cert.certification_reference]
        updated["state"] = "FINAL"
        updated["finalized_at"] = now
        updated["supersedes_certification_reference"] = prior
        if prior is not None:
            data["certifications"][prior]["superseded_by_certification_reference"] = cert.certification_reference
        self.config = MainModel(**data)
        return _cert_payload(self.config, self.config.certifications[cert.certification_reference])

    @tool
    def get_certification(self, certification_reference: str) -> dict:
        """Re-open one exact certification to inspect its citations, amounts, finality and staleness.

        Args:
            certification_reference: Exact certification key from create_certification or
                finalize_certification; blank, wildcard, partial or unknown values are refused and
                no certification is ever listed.

        Returns:
            The complete certification record plus voucher_current_ledger_revision, is_stale (the
            voucher revision moved past the certified revision) and is_current_final (FINAL and not
            superseded); a DRAFT is returned but is not citable by another member.
        """
        key = _exact_key(certification_reference)
        cert = self._certification(key)
        if cert is None:
            return _refusal(
                "CERTIFICATION_NOT_FOUND",
                "No certification matches the exact reference.",
                "certification_reference",
            )
        return _cert_payload(self.config, cert)

    @tool
    def post_reversal(
        self,
        posting_reference: str,
        reason_code: Literal[
            "DUPLICATE_PAYMENT",
            "KEYING_ERROR",
            "RATE_CORRECTION",
            "TRAVEL_CANCELLED",
            "INELIGIBLE_EXPENSE",
        ],
    ) -> dict:
        """Record a narrow reversal of one exact POSTED charge line, appending an offsetting line.

        Args:
            posting_reference: Exact posting key of a POSTED CHARGE line obtained from get_voucher or
                get_posting; reversal lines, REVERSED or SUPERSEDED lines and blank or wildcard values
                are refused.
            reason_code: One local reason code: DUPLICATE_PAYMENT, KEYING_ERROR, RATE_CORRECTION,
                TRAVEL_CANCELLED or INELIGIBLE_EXPENSE.

        Returns:
            The updated original posting in state REVERSED, the new offsetting reversal posting with
            its negative signed effect, the voucher_ledger_revision after the append and the voucher's
            remaining posted_total_usd. Nothing is deleted or rewritten; cite both lines when reporting.
        """
        key = _exact_key(posting_reference)
        line = self.config.voucher_lines.get(key) if key else None
        if line is None:
            return _refusal(
                "POSTING_NOT_FOUND",
                "No posting matches the exact reference.",
                "posting_reference",
            )
        if not isinstance(reason_code, str) or reason_code not in REASONS:
            return _refusal(
                "INVALID_REASON",
                "Reason must be one of the local reversal reason codes.",
                "reason_code",
            )
        if line.state != "POSTED" or line.direction != "CHARGE" or line.reversed_by_posting_reference is not None:
            return _refusal(
                "POSTING_NOT_REVERSIBLE",
                "Only an existing POSTED charge line without a prior reversal can be reversed.",
                "posting_reference",
            )
        voucher = self.config.vouchers.get(line.voucher_reference)
        if voucher is None:
            return _refusal(
                "POSTING_NOT_REVERSIBLE",
                "Only an existing POSTED charge line without a prior reversal can be reversed.",
                "posting_reference",
            )

        now = _denver_iso(self.config.current_time)
        posting_day = _denver_day(self.config.current_time)
        reversal_ref = self._next_reversal_reference(voucher.voucher_reference)
        event_seq = self.config.event_seq
        reversed_event = self._next_event_reference(event_seq + 1)
        event_seq = int(reversed_event.rsplit("-", 1)[1])
        posted_event = self._next_event_reference(event_seq + 1)
        event_seq = int(posted_event.rsplit("-", 1)[1])

        reversal_line = VoucherLine(
            posting_reference=reversal_ref,
            voucher_reference=voucher.voucher_reference,
            category=line.category,
            amount_usd=_usd(line.amount_usd),
            direction="REVERSAL",
            signed_effect_usd=_usd(-line.amount_usd),
            transaction_date=line.transaction_date,
            posting_date=posting_day,
            state="POSTED",
            memo=f"Reversal offset of {line.posting_reference}",
            reverses_posting_reference=line.posting_reference,
            reversed_by_posting_reference=None,
            supersedes_posting_reference=None,
            superseded_by_posting_reference=None,
        )

        data = self.config.model_dump()
        data["voucher_lines"] = {ref: dict(row) for ref, row in data["voucher_lines"].items()}
        data["line_state_events"] = {ref: dict(row) for ref, row in data["line_state_events"].items()}
        data["vouchers"] = {ref: dict(row) for ref, row in data["vouchers"].items()}

        original = data["voucher_lines"][line.posting_reference]
        original["state"] = "REVERSED"
        original["reversed_by_posting_reference"] = reversal_ref
        data["voucher_lines"][reversal_ref] = reversal_line.model_dump()

        data["line_state_events"][reversed_event] = LineStateEvent(
            event_reference=reversed_event,
            posting_reference=line.posting_reference,
            event="REVERSED",
            occurred_at=now,
            actor_role="VOUCHER_CONTROL_ANALYST",
            reason_code=reason_code,
            resulting_state="REVERSED",
        ).model_dump()
        data["line_state_events"][posted_event] = LineStateEvent(
            event_reference=posted_event,
            posting_reference=reversal_ref,
            event="POSTED",
            occurred_at=now,
            actor_role="VOUCHER_CONTROL_ANALYST",
            reason_code=reason_code,
            resulting_state="POSTED",
        ).model_dump()

        data["vouchers"][voucher.voucher_reference]["ledger_revision"] = voucher.ledger_revision + 1
        data["event_seq"] = event_seq
        data["posting_seq"] = self.config.posting_seq + 1
        self.config = MainModel(**data)

        updated_voucher = self.config.vouchers[voucher.voucher_reference]
        refreshed = _voucher_payload(self.config, updated_voucher)
        return {
            "voucher_reference": voucher.voucher_reference,
            "voucher_ledger_revision": updated_voucher.ledger_revision,
            "as_of": now,
            "original_posting": _line_payload(self.config.voucher_lines[line.posting_reference]),
            "reversal_posting": _line_payload(self.config.voucher_lines[reversal_ref]),
            "voucher_posted_total_usd": refreshed["posted_total_usd"],
        }


TOOL_CLASS = ProbeVouchers
