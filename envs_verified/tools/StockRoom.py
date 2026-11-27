"""StockRoom — the inventory clerk's on-hand stock workbook for the Larkspur College bookshop."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

VariantCode = Literal["NEW", "USED", "RENTAL"]
ConditionCode = Literal["NEW", "USED-GOOD", "USED-FAIR", "DAMAGED"]
LineStatus = Literal["ACCEPTED", "SHORT", "SUBSTITUTED", "DAMAGED"]
ReasonCode = Literal["DAMAGE", "SHRINK", "RESTOCK", "RECEIPT-CORRECTION"]
MovementType = Literal["RECEIPT", "ADJUSTMENT", "RESERVATION", "RESERVATION_RELEASE"]
HoldStatus = Literal["ACTIVE", "FILLED", "RELEASED", "EXPIRED", "CANCELLED"]
RecordStatus = Literal["ACTIVE", "CORRECTED", "VOIDED"]
VersionStatus = Literal["CURRENT", "SUPERSEDED"]
AdoptionStanding = Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"]

VARIANT_CODES = ["NEW", "USED", "RENTAL"]
CONDITION_CODES = ["NEW", "USED-GOOD", "USED-FAIR", "DAMAGED"]
RECEIPT_LINE_STATUSES = ["ACCEPTED", "SHORT", "SUBSTITUTED", "DAMAGED"]
ADJUSTMENT_REASON_CODES = ["DAMAGE", "SHRINK", "RESTOCK", "RECEIPT-CORRECTION"]
HOLD_CLOSE_STATUSES = ["FILLED", "RELEASED", "EXPIRED", "CANCELLED"]
MOVEMENT_TYPES = ["RECEIPT", "ADJUSTMENT", "RESERVATION", "RESERVATION_RELEASE"]

TIME_ZONE = "America/New_York"
OPENING_EDITION = "CS-ED-BIOL201-4E"
OPENING_TIME = "2026-07-20T14:00:00+00:00"


# --------------------------------------------------------------------------- models
class StockLine(BaseModel):
    edition_id: str = Field(description="CourseShelf edition identifier.")
    isbn13: Optional[str] = Field(default=None, description="Printed ISBN-13, null until supplied.")
    variant_code: VariantCode = Field(description="One of NEW, USED, RENTAL.")
    on_hand: int = Field(default=0, ge=0, description="Whole copies physically counted.")
    reserved: int = Field(default=0, ge=0, description="Whole copies mirrored from ACTIVE holds.")
    last_version_number: int = Field(default=0, ge=0, description="Newest version issued for the edition.")
    updated_at: str = Field(description="UTC instant of the last change to this line.")


class ReceiptPosting(BaseModel):
    posting_id: str
    receipt_reference: str
    receipt_line_number: int
    purchase_order_reference: str
    edition_id: str
    isbn13: str
    variant_code: VariantCode
    line_status: LineStatus
    posted_quantity: int = Field(ge=0)
    damaged_in_carton_quantity: int = Field(default=0, ge=0)
    condition_code: Optional[ConditionCode] = None
    adoption_reference_id: Optional[str] = None
    posted_at: str
    recorded_at: str
    status: RecordStatus = "ACTIVE"
    correction_of_posting_id: Optional[str] = None
    status_reason: Optional[str] = None


class StockMovement(BaseModel):
    movement_id: str
    movement_type: MovementType
    edition_id: str
    isbn13: Optional[str] = None
    variant_code: VariantCode
    quantity_delta: int
    reason_code: Optional[ReasonCode] = None
    receipt_posting_id: Optional[str] = None
    receipt_reference: Optional[str] = None
    adjustment_evidence_reference: Optional[str] = None
    hold_reference: Optional[str] = None
    occurred_at: str
    recorded_at: str
    status: RecordStatus = "ACTIVE"
    correction_of_movement_id: Optional[str] = None
    status_reason: Optional[str] = None


class HoldReservation(BaseModel):
    hold_reference: str
    edition_id: str
    variant_code: VariantCode
    quantity: int = Field(gt=0)
    pickup_window_end: Optional[str] = None
    status: HoldStatus = "ACTIVE"
    recorded_at: str
    closed_at: Optional[str] = None
    close_reason: Optional[str] = None


class AdoptionReference(BaseModel):
    adoption_reference_id: str
    term_code: str
    course_code: str
    adoption_id: str
    version_number: int = Field(ge=1)
    adopted_edition_id: str
    isbn13: str
    sellable_variant_codes: List[VariantCode] = Field(default_factory=list)
    alternate_edition_approved: bool = False
    approved_alternate_edition_ids: List[str] = Field(default_factory=list)
    standing: AdoptionStanding = "CURRENT"
    recorded_at: str


class VersionLine(BaseModel):
    variant_code: VariantCode
    on_hand: int = Field(ge=0)
    reserved: int = Field(ge=0)
    available: int = Field(ge=0)


class StockPositionVersion(BaseModel):
    version_number: int = Field(ge=1)
    edition_id: str
    isbn13: Optional[str] = None
    issued_at: str
    lines: List[VersionLine] = Field(default_factory=list)
    movement_ids: List[str] = Field(default_factory=list)
    receipt_references: List[str] = Field(default_factory=list)
    adjustment_evidence_references: List[str] = Field(default_factory=list)
    supersedes_version_number: Optional[int] = None
    status: VersionStatus = "CURRENT"


class MainModel(BaseModel):
    current_time: str = OPENING_TIME
    posting_seq: int = 0
    movement_seq: int = 0
    adoption_seq: int = 0
    version_seq: Dict[str, int] = Field(default_factory=dict)
    stock_lines: Dict[str, StockLine] = Field(default_factory=dict)
    receipt_postings: Dict[str, ReceiptPosting] = Field(default_factory=dict)
    movements: Dict[str, StockMovement] = Field(default_factory=dict)
    holds: Dict[str, HoldReservation] = Field(default_factory=dict)
    adoption_references: Dict[str, AdoptionReference] = Field(default_factory=dict)
    versions: Dict[str, StockPositionVersion] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    StockLine,
    ReceiptPosting,
    StockMovement,
    HoldReservation,
    AdoptionReference,
    VersionLine,
    StockPositionVersion,
    MainModel,
]


def _line_key(edition_id: str, variant_code: str) -> str:
    return f"{edition_id}::{variant_code}"


def _version_key(edition_id: str, version_number: int) -> str:
    return f"{edition_id}::v{version_number}"


def _opening_state() -> dict:
    return {
        "current_time": OPENING_TIME,
        "stock_lines": {
            _line_key(OPENING_EDITION, "NEW"): {
                "edition_id": OPENING_EDITION,
                "isbn13": None,
                "variant_code": "NEW",
                "on_hand": 0,
                "reserved": 0,
                "last_version_number": 1,
                "updated_at": OPENING_TIME,
            },
            _line_key(OPENING_EDITION, "USED"): {
                "edition_id": OPENING_EDITION,
                "isbn13": None,
                "variant_code": "USED",
                "on_hand": 6,
                "reserved": 0,
                "last_version_number": 1,
                "updated_at": OPENING_TIME,
            },
        },
        "versions": {
            _version_key(OPENING_EDITION, 1): {
                "version_number": 1,
                "edition_id": OPENING_EDITION,
                "isbn13": None,
                "issued_at": OPENING_TIME,
                "lines": [
                    {"variant_code": "NEW", "on_hand": 0, "reserved": 0, "available": 0},
                    {"variant_code": "USED", "on_hand": 6, "reserved": 0, "available": 6},
                ],
                "movement_ids": [],
                "receipt_references": [],
                "adjustment_evidence_references": [],
                "supersedes_version_number": None,
                "status": "CURRENT",
            }
        },
        "version_seq": {OPENING_EDITION: 1},
    }


AUTHORING_POLICY = {
    "seed": [
        "/stock_lines",
        "/versions",
        "/version_seq",
        "/adoption_references",
    ],
    "advance": [
        "/stock_lines",
        "/versions",
        "/version_seq",
        "/receipt_postings",
        "/movements",
        "/holds",
        "/adoption_references",
    ],
    "protected": [
        "/receipt_postings/*/posting_id",
        "/movements/*/movement_id",
        "/adoption_references/*/adoption_reference_id",
    ],
    "collections": {
        "/receipt_postings": {"key": "posting_id", "counter": "/posting_seq"},
        "/movements": {"key": "movement_id", "counter": "/movement_seq"},
        "/adoption_references": {"key": "adoption_reference_id", "counter": "/adoption_seq"},
    },
}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field:
        error["field"] = field
    return {"error": error}


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a timezone offset")
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _parse_local_date(value: str) -> str:
    text = value.strip()
    parsed = datetime.strptime(text, "%Y-%m-%d")
    if parsed.strftime("%Y-%m-%d") != text:
        raise ValueError("date must be YYYY-MM-DD")
    return text


def _is_int(value) -> bool:
    """True for a whole number: an int, or a float with no fractional part. Never a bool."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return value.is_integer()
    return False


def _to_int(value):
    """Normalise an integral value delivered by the tool manager to a plain int; pass others through.

    Whole numbers may arrive as an int, an integral float or an integral numeric string; all three are
    normalised to a plain int so validation accepts every legal whole-copy value deterministically.
    Non-integral or non-numeric values pass through unchanged and are then rejected by the caller.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        body = text[1:] if text[:1] in ("+", "-") else text
        if body.isdigit() and body.isascii():
            try:
                return int(text)
            except ValueError:
                return value
    return value


def _is_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


class StockRoom:
    """The inventory clerk's on-hand stock workbook."""

    def __init__(self, config: dict) -> None:
        merged = _opening_state()
        for key, value in (config or {}).items():
            merged[key] = value
        self.config = MainModel(**merged)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _line(self, edition_id: str, variant_code: str) -> Optional[StockLine]:
        return self.config.stock_lines.get(_line_key(edition_id, variant_code))

    def _ensure_line(self, edition_id: str, variant_code: str, isbn13: Optional[str]) -> StockLine:
        key = _line_key(edition_id, variant_code)
        line = self.config.stock_lines.get(key)
        if line is None:
            line = StockLine(
                edition_id=edition_id,
                isbn13=isbn13,
                variant_code=variant_code,
                on_hand=0,
                reserved=0,
                last_version_number=self._latest_version_number(edition_id),
                updated_at=self._now(),
            )
            self.config.stock_lines[key] = line
        elif isbn13 and not line.isbn13:
            line.isbn13 = isbn13
        return line

    def _edition_lines(self, edition_id: str) -> List[StockLine]:
        rows = [l for l in self.config.stock_lines.values() if l.edition_id == edition_id]
        rows.sort(key=lambda l: VARIANT_CODES.index(l.variant_code))
        return rows

    def _edition_exists(self, edition_id: str) -> bool:
        return bool(self._edition_lines(edition_id))

    def _known_edition(self, edition_id: str) -> bool:
        """True when a workbook line, receipt posting, movement or adoption reference names this edition."""
        if self._edition_exists(edition_id):
            return True
        for posting in self.config.receipt_postings.values():
            if posting.edition_id == edition_id:
                return True
        for movement in self.config.movements.values():
            if movement.edition_id == edition_id:
                return True
        for ref in self.config.adoption_references.values():
            if ref.adopted_edition_id == edition_id or edition_id in ref.approved_alternate_edition_ids:
                return True
        return False

    def _isbn_for(self, edition_id: str) -> Optional[str]:
        for line in self._edition_lines(edition_id):
            if line.isbn13:
                return line.isbn13
        return None

    def _latest_version_number(self, edition_id: str) -> int:
        numbers = [
            v.version_number
            for v in self.config.versions.values()
            if v.edition_id == edition_id
        ]
        numbers.append(int(self.config.version_seq.get(edition_id, 0) or 0))
        return max(numbers) if numbers else 0

    def _local_iso(self) -> str:
        moment = self._now_dt()
        try:
            from zoneinfo import ZoneInfo

            return moment.astimezone(ZoneInfo(TIME_ZONE)).isoformat()
        except Exception:
            return moment.astimezone(timezone(timedelta(hours=-4))).isoformat()

    def _current_version(self, edition_id: str) -> Optional[StockPositionVersion]:
        candidates = [
            v for v in self.config.versions.values()
            if v.edition_id == edition_id and v.status == "CURRENT"
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda v: v.version_number)

    def _next_posting_id(self) -> str:
        while True:
            self.config.posting_seq += 1
            candidate = f"RP-{self.config.posting_seq:06d}"
            if candidate not in self.config.receipt_postings:
                return candidate

    def _next_movement_id(self) -> str:
        while True:
            self.config.movement_seq += 1
            candidate = f"MV-{self.config.movement_seq:06d}"
            if candidate not in self.config.movements:
                return candidate

    def _next_adoption_id(self) -> str:
        while True:
            self.config.adoption_seq += 1
            candidate = f"AR-{self.config.adoption_seq:06d}"
            if candidate not in self.config.adoption_references:
                return candidate

    def _active_movements(self, edition_id: Optional[str] = None) -> List[StockMovement]:
        rows = [m for m in self.config.movements.values() if m.status == "ACTIVE"]
        if edition_id is not None:
            rows = [m for m in rows if m.edition_id == edition_id]
        rows.sort(key=lambda m: m.movement_id)
        return rows

    def _active_holds(self, edition_id: Optional[str] = None) -> List[HoldReservation]:
        rows = [h for h in self.config.holds.values() if h.status == "ACTIVE"]
        if edition_id is not None:
            rows = [h for h in rows if h.edition_id == edition_id]
        return rows

    def _balances(self, edition_id: str, variant_code: str):
        line = self._line(edition_id, variant_code)
        on_hand = line.on_hand if line is not None else 0
        reserved = 0
        for hold in self._active_holds(edition_id):
            if hold.variant_code == variant_code:
                reserved += hold.quantity
        return on_hand, reserved

    def _apply_on_hand(self, edition_id: str, variant_code: str, delta: int,
                       isbn13: Optional[str]) -> StockLine:
        line = self._ensure_line(edition_id, variant_code, isbn13)
        line.on_hand += delta
        line.updated_at = self._now()
        return line

    def _refresh_line(self, line: StockLine) -> StockLine:
        _, reserved = self._balances(line.edition_id, line.variant_code)
        line.reserved = reserved
        line.updated_at = self._now()
        line.last_version_number = self._latest_version_number(line.edition_id)
        return line

    def _line_payload(self, line: StockLine) -> dict:
        return {
            "edition_id": line.edition_id,
            "isbn13": line.isbn13,
            "variant_code": line.variant_code,
            "on_hand": line.on_hand,
            "reserved": line.reserved,
            "available": line.on_hand - line.reserved,
            "last_version_number": line.last_version_number,
            "updated_at": line.updated_at,
        }

    def _posting_payload(self, posting: ReceiptPosting) -> dict:
        return posting.model_dump()

    def _movement_payload(self, movement: StockMovement) -> dict:
        return movement.model_dump()

    def _hold_payload(self, hold: HoldReservation) -> dict:
        return hold.model_dump()

    def _adoption_payload(self, ref: AdoptionReference) -> dict:
        return ref.model_dump()

    def _version_payload(self, version: StockPositionVersion) -> dict:
        return version.model_dump()

    def _changes(self, before: int, after: int, name: str = "on_hand") -> List[dict]:
        return [{"name": name, "delta": after - before, "quantityAfterChange": after}]

    def _append_movement(
        self,
        *,
        movement_type: str,
        edition_id: str,
        variant_code: str,
        quantity_delta: int,
        isbn13: Optional[str],
        occurred_at: str,
        reason_code: Optional[str] = None,
        receipt_posting_id: Optional[str] = None,
        receipt_reference: Optional[str] = None,
        adjustment_evidence_reference: Optional[str] = None,
        hold_reference: Optional[str] = None,
        correction_of_movement_id: Optional[str] = None,
        status_reason: Optional[str] = None,
    ) -> StockMovement:
        movement = StockMovement(
            movement_id=self._next_movement_id(),
            movement_type=movement_type,
            edition_id=edition_id,
            isbn13=isbn13,
            variant_code=variant_code,
            quantity_delta=quantity_delta,
            reason_code=reason_code,
            receipt_posting_id=receipt_posting_id,
            receipt_reference=receipt_reference,
            adjustment_evidence_reference=adjustment_evidence_reference,
            hold_reference=hold_reference,
            occurred_at=occurred_at,
            recorded_at=self._now(),
            status="ACTIVE",
            correction_of_movement_id=correction_of_movement_id,
            status_reason=status_reason,
        )
        self.config.movements[movement.movement_id] = movement
        return movement

    def _posting_active_key(self, receipt_reference: str, line_number: int,
                            exclude_posting_id: Optional[str] = None) -> Optional[ReceiptPosting]:
        for posting in self.config.receipt_postings.values():
            if posting.status != "ACTIVE":
                continue
            if exclude_posting_id and posting.posting_id == exclude_posting_id:
                continue
            if posting.receipt_reference == receipt_reference and posting.receipt_line_number == line_number:
                return posting
        return None

    def _active_adoption(self, adoption_reference_id: str) -> Optional[AdoptionReference]:
        ref = self.config.adoption_references.get(adoption_reference_id)
        if ref is None or ref.standing != "CURRENT":
            return None
        return ref

    def _resolve_adoption_for(self, edition_id: str, term_code: Optional[str] = None,
                              course_code: Optional[str] = None) -> Optional[AdoptionReference]:
        candidates = [
            r for r in self.config.adoption_references.values()
            if r.standing == "CURRENT"
            and (term_code is None or r.term_code == term_code)
            and (course_code is None or r.course_code == course_code)
        ]
        for ref in candidates:
            if ref.adopted_edition_id == edition_id:
                return ref
            if edition_id in ref.approved_alternate_edition_ids and ref.alternate_edition_approved:
                return ref
        return None

    def _posting_effects(self, posting: ReceiptPosting) -> List[tuple]:
        """Return (variant_code, delta) on-hand effects of an ACTIVE posting, incl. paired damage."""
        effects: List[tuple] = []
        if posting.posted_quantity:
            effects.append((posting.variant_code, posting.posted_quantity))
        if posting.damaged_in_carton_quantity:
            effects.append((posting.variant_code, -posting.damaged_in_carton_quantity))
        return effects

    def _validate_posting_record(self, data: dict, exclude_posting_id: Optional[str] = None) -> Optional[dict]:
        for numeric_field in ("receipt_line_number", "posted_quantity", "damaged_in_carton_quantity"):
            if numeric_field in data:
                data[numeric_field] = _to_int(data[numeric_field])
        receipt_reference = data.get("receipt_reference")
        line_number = data.get("receipt_line_number")
        if not _is_text(receipt_reference):
            return _err("INVALID_REQUEST", "receipt_reference must be a non-empty string.", "receipt_reference")
        if not _is_int(line_number) or line_number < 1:
            return _err("INVALID_REQUEST", "receipt_line_number must be a positive integer.", "receipt_line_number")
        if self._posting_active_key(receipt_reference, line_number, exclude_posting_id) is not None:
            return _err(
                "DUPLICATE_RECEIPT_LINE",
                f"Receipt {receipt_reference} line {line_number} is already posted as ACTIVE; "
                "correct or void that posting first.",
                "receipt_line_number",
            )
        for field in ("purchase_order_reference", "edition_id", "isbn13"):
            if not _is_text(data.get(field)):
                return _err("INVALID_REQUEST", f"{field} must be a non-empty string.", field)
        variant_code = data.get("variant_code")
        if variant_code not in VARIANT_CODES:
            return _err("INVALID_VARIANT", f"variant_code must be one of {', '.join(VARIANT_CODES)}.", "variant_code")
        line_status = data.get("line_status")
        if line_status not in RECEIPT_LINE_STATUSES:
            return _err("INVALID_LINE_STATUS",
                        f"line_status must be one of {', '.join(RECEIPT_LINE_STATUSES)}.", "line_status")
        posted_quantity = data.get("posted_quantity")
        if not _is_int(posted_quantity) or posted_quantity < 0:
            return _err("INVALID_REQUEST", "posted_quantity must be a non-negative whole number.",
                        "posted_quantity")
        damaged = data.get("damaged_in_carton_quantity") or 0
        if not _is_int(damaged) or damaged < 0:
            return _err("INVALID_REQUEST",
                        "damaged_in_carton_quantity must be a non-negative whole number.",
                        "damaged_in_carton_quantity")
        condition_code = data.get("condition_code")
        if condition_code is not None and condition_code not in CONDITION_CODES:
            return _err("INVALID_CONDITION", f"condition_code must be one of {', '.join(CONDITION_CODES)}.",
                        "condition_code")
        posted_at = data.get("posted_at")
        try:
            when = _parse_instant(posted_at)
        except Exception:
            return _err("INVALID_REQUEST", "posted_at must be an ISO-8601 instant with an offset.", "posted_at")
        if when > self._now_dt():
            return _err("FUTURE_EVENT", "posted_at cannot be after the workbook's current time.", "posted_at")

        adoption_id = data.get("adoption_reference_id")
        edition_id = data.get("edition_id")
        isbn13 = data.get("isbn13")

        if line_status == "SHORT":
            if posted_quantity != 0:
                return _err("INVALID_REQUEST", "A SHORT line must post 0 copies.", "posted_quantity")
            if damaged:
                return _err("INVALID_REQUEST", "A SHORT line cannot carry damaged copies.",
                            "damaged_in_carton_quantity")
            if condition_code == "DAMAGED":
                return _err("INVALID_CONDITION", "A SHORT line cannot carry condition DAMAGED.", "condition_code")
            return None

        if line_status == "ACCEPTED":
            if posted_quantity < 1:
                return _err("INVALID_REQUEST", "An ACCEPTED line must post at least 1 copy.", "posted_quantity")
            if condition_code is None:
                return _err("CONDITION_REQUIRED", "An ACCEPTED line requires a condition_code.", "condition_code")
            if condition_code == "DAMAGED":
                return _err("INVALID_CONDITION", "An ACCEPTED line cannot carry condition DAMAGED; "
                                                 "use line_status DAMAGED.", "condition_code")
            if damaged:
                return _err("INVALID_REQUEST",
                            "damaged_in_carton_quantity is only allowed on a DAMAGED line.",
                            "damaged_in_carton_quantity")
        elif line_status == "DAMAGED":
            if posted_quantity < 1:
                return _err("INVALID_REQUEST", "A DAMAGED line must post at least 1 copy.", "posted_quantity")
            if condition_code != "DAMAGED":
                return _err("INVALID_CONDITION", "A DAMAGED line requires condition_code DAMAGED.",
                            "condition_code")
            if damaged < 1 or damaged > posted_quantity:
                return _err("INVALID_REQUEST",
                            "damaged_in_carton_quantity must be between 1 and posted_quantity.",
                            "damaged_in_carton_quantity")
        elif line_status == "SUBSTITUTED":
            if posted_quantity < 1:
                return _err("INVALID_REQUEST", "A SUBSTITUTED line must post at least 1 copy.",
                            "posted_quantity")
            if condition_code is None:
                return _err("CONDITION_REQUIRED", "A SUBSTITUTED line requires a condition_code.",
                            "condition_code")
            if condition_code == "DAMAGED":
                return _err("INVALID_CONDITION", "A SUBSTITUTED line cannot carry condition DAMAGED.",
                            "condition_code")
            if not adoption_id:
                return _err("SUBSTITUTION_NOT_APPROVED",
                            "A SUBSTITUTED line requires a CURRENT adoption_reference_id approving the "
                            "alternate edition.", "adoption_reference_id")
            ref = self._active_adoption(adoption_id)
            if ref is None:
                return _err("SUBSTITUTION_NOT_APPROVED",
                            f"Adoption reference {adoption_id} is not CURRENT.", "adoption_reference_id")
            if not ref.alternate_edition_approved or edition_id not in ref.approved_alternate_edition_ids:
                return _err("SUBSTITUTION_NOT_APPROVED",
                            f"No CURRENT adoption reference approves {edition_id} as an alternate; "
                            "the substituted copies were not posted.", "adoption_reference_id")
            if edition_id == ref.adopted_edition_id:
                return _err("SUBSTITUTION_NOT_APPROVED",
                            f"{edition_id} is the adopted edition, not a substituted alternate.",
                            "edition_id")

        if adoption_id:
            ref = self._active_adoption(adoption_id)
            if ref is None:
                return _err("STALE_ADOPTION_REFERENCE",
                            f"Adoption reference {adoption_id} is not CURRENT.", "adoption_reference_id")
            if edition_id != ref.adopted_edition_id and not (
                ref.alternate_edition_approved and edition_id in ref.approved_alternate_edition_ids
            ):
                return _err("EDITION_NOT_ADOPTED",
                            f"{edition_id} is neither the adopted edition nor an approved alternate of "
                            f"{adoption_id}.", "edition_id")
            if variant_code not in ref.sellable_variant_codes:
                return _err("VARIANT_NOT_SELLABLE",
                            f"{variant_code} is not a sellable variant for {ref.term_code} / {ref.course_code}.",
                            "variant_code")
            if edition_id == ref.adopted_edition_id and isbn13 != ref.isbn13:
                return _err("ISBN_MISMATCH",
                            f"ISBN-13 {isbn13} does not match the adopted edition's ISBN-13 {ref.isbn13}.",
                            "isbn13")
        return None

    def _apply_posting_effects(self, posting: ReceiptPosting, sign: int,
                               correction_of_movement_id: Optional[str] = None,
                               status_reason: Optional[str] = None) -> List[str]:
        movement_ids: List[str] = []
        if posting.posted_quantity:
            movement = self._append_movement(
                movement_type="RECEIPT",
                edition_id=posting.edition_id,
                variant_code=posting.variant_code,
                quantity_delta=sign * posting.posted_quantity,
                isbn13=posting.isbn13,
                occurred_at=posting.posted_at,
                receipt_posting_id=posting.posting_id,
                receipt_reference=posting.receipt_reference,
                correction_of_movement_id=correction_of_movement_id,
                status_reason=status_reason,
            )
            movement_ids.append(movement.movement_id)
            self._apply_on_hand(posting.edition_id, posting.variant_code,
                                sign * posting.posted_quantity, posting.isbn13)
        if posting.damaged_in_carton_quantity:
            movement = self._append_movement(
                movement_type="ADJUSTMENT",
                edition_id=posting.edition_id,
                variant_code=posting.variant_code,
                quantity_delta=-sign * posting.damaged_in_carton_quantity,
                isbn13=posting.isbn13,
                occurred_at=posting.posted_at,
                reason_code="DAMAGE",
                receipt_posting_id=posting.posting_id,
                receipt_reference=posting.receipt_reference,
                adjustment_evidence_reference=f"{posting.receipt_reference}#line-{posting.receipt_line_number}",
                correction_of_movement_id=correction_of_movement_id,
                status_reason=status_reason,
            )
            movement_ids.append(movement.movement_id)
            self._apply_on_hand(posting.edition_id, posting.variant_code,
                                -sign * posting.damaged_in_carton_quantity, posting.isbn13)
        for line in self._edition_lines(posting.edition_id):
            self._refresh_line(line)
        return movement_ids

    def _has_unissued_changes(self, edition_id: str) -> bool:
        current = self._current_version(edition_id)
        if current is None:
            return True
        if self._unissued_active_movements(edition_id):
            return True
        issued = {row.variant_code: (row.on_hand, row.reserved) for row in current.lines}
        live: Dict[str, tuple] = {}
        for line in self._edition_lines(edition_id):
            live[line.variant_code] = self._balances(edition_id, line.variant_code)
        return live != issued

    def _issued_movement_ids(self, edition_id: str) -> List[str]:
        seen: List[str] = []
        for version in self.config.versions.values():
            if version.edition_id != edition_id:
                continue
            for movement_id in version.movement_ids:
                if movement_id not in seen:
                    seen.append(movement_id)
        return seen

    def _unissued_active_movements(self, edition_id: str) -> List[StockMovement]:
        issued = self._issued_movement_ids(edition_id)
        return [m for m in self._active_movements(edition_id) if m.movement_id not in issued]

    def _would_go_below_reserved(self, deltas: Dict[str, int]) -> Optional[str]:
        """Return an error dict if applying the deltas breaks the reserved floor."""
        for key, delta in deltas.items():
            line = self.config.stock_lines.get(key)
            if line is None:
                if delta < 0:
                    return _err(
                        "ON_HAND_BELOW_ZERO",
                        f"The change would leave {delta} on hand for {key}; no copies have been posted.",
                        "quantity",
                    )
                continue
            projected = line.on_hand + delta
            if projected < line.reserved:
                return _err(
                    "ON_HAND_BELOW_RESERVED",
                    f"The change would leave {projected} on hand against {line.reserved} reserved copies "
                    f"for {line.edition_id} {line.variant_code}.",
                    "quantity",
                )
            if projected < 0:
                return _err(
                    "ON_HAND_BELOW_ZERO",
                    f"The change would leave {projected} on hand for {line.edition_id} {line.variant_code}.",
                    "quantity",
                )
        return None

    # -------------------------------------------------------------------- reads
    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed code sets, the shop's local clock and every edition already in the workbook.

        Args:
            None. Call this first to learn the legal variant, condition, receipt-line-status, adjustment
            reason and hold-close codes, plus the edition_id and ISBN-13 values later calls must cite.

        Returns:
            A reference object with as_of, local_time, time_zone and the code lists, plus known_editions
            (edition_id, isbn13, latest_version_number, variant_codes). Never mutates state.
        """
        editions: List[dict] = []
        seen: List[str] = []
        for line in self.config.stock_lines.values():
            if line.edition_id in seen:
                continue
            seen.append(line.edition_id)
            rows = self._edition_lines(line.edition_id)
            editions.append(
                {
                    "edition_id": line.edition_id,
                    "isbn13": self._isbn_for(line.edition_id),
                    "latest_version_number": self._latest_version_number(line.edition_id),
                    "variant_codes": [r.variant_code for r in rows],
                }
            )
        return {
            "as_of": self._now(),
            "local_time": self._local_iso(),
            "time_zone": TIME_ZONE,
            "variant_codes": list(VARIANT_CODES),
            "condition_codes": list(CONDITION_CODES),
            "receipt_line_statuses": list(RECEIPT_LINE_STATUSES),
            "adjustment_reason_codes": list(ADJUSTMENT_REASON_CODES),
            "hold_close_statuses": list(HOLD_CLOSE_STATUSES),
            "movement_types": list(MOVEMENT_TYPES),
            "known_editions": editions,
        }

    @tool
    def read_stock_workbook(self, edition_id: Optional[str] = None) -> dict:
        """Shows the live whole-copy balance per edition and variant plus the newest issued version number.

        Args:
            edition_id: CourseShelf edition id from get_reference_data; omit to read every workbook edition.

        Returns:
            An as_of instant and an editions list, each with edition_id, isbn13, latest_version_number,
            has_unissued_changes and lines of variant_code, on_hand, reserved and available. Refuses an
            unknown edition_id with UNKNOWN_EDITION. Never issues or changes a version.
        """
        if edition_id is not None:
            if not _is_text(edition_id):
                return _err("INVALID_REQUEST", "edition_id must be a non-empty string.", "edition_id")
            if not self._edition_exists(edition_id):
                return _err("UNKNOWN_EDITION", "No workbook lines exist for this edition.", "edition_id")
            targets = [edition_id]
        else:
            targets = []
            for line in self.config.stock_lines.values():
                if line.edition_id not in targets:
                    targets.append(line.edition_id)
        editions: List[dict] = []
        for target in targets:
            rows = self._edition_lines(target)
            editions.append(
                {
                    "edition_id": target,
                    "isbn13": self._isbn_for(target),
                    "latest_version_number": self._latest_version_number(target),
                    "has_unissued_changes": self._has_unissued_changes(target),
                    "lines": [
                        {
                            "variant_code": row.variant_code,
                            "on_hand": row.on_hand,
                            "reserved": row.reserved,
                            "available": row.on_hand - row.reserved,
                        }
                        for row in rows
                    ],
                }
            )
        return {"as_of": self._now(), "editions": editions}

    @tool
    def record_adoption_reference(
        self,
        term_code: str,
        course_code: str,
        adoption_id: str,
        version_number: int,
        adopted_edition_id: str,
        isbn13: str,
        sellable_variant_codes: List[str],
        alternate_edition_approved: bool,
        approved_alternate_edition_ids: Optional[List[str]] = None,
    ) -> dict:
        """Mirrors one CourseShelf adoption version so substituted copies can ever be cleared to post.

        Recording a reference marks every earlier version for the same term_code and course_code
        SUPERSEDED; version_number must be strictly greater than the newest one recorded. StockRoom
        invents no ISBN: transcribe the printed ISBN-13 from CourseShelf. Does not touch stock lines
        or issue a version.

        Args:
            term_code: CourseShelf term key, e.g. FA26.
            course_code: CourseShelf course key, e.g. BIOL 201.
            adoption_id: CourseShelf adoption identifier this mirror was read from.
            version_number: CourseShelf adoption version; must exceed the newest recorded version.
            adopted_edition_id: Edition adopted for the course, as published by CourseShelf.
            isbn13: Printed ISBN-13 of the adopted edition.
            sellable_variant_codes: Non-empty subset of NEW, USED, RENTAL.
            alternate_edition_approved: Whether CourseShelf records an approved alternate edition.
            approved_alternate_edition_ids: Approved alternate edition ids; must be empty unless
                alternate_edition_approved is true. Defaults to empty.

        Returns:
            The stored reference with standing CURRENT; its adoption_reference_id is what a SUBSTITUTED
            receipt posting cites. Refuses a stale version_number, bad variant codes or an inconsistent
            alternate approval with a coded error.
        """
        for name, value in (
            ("term_code", term_code),
            ("course_code", course_code),
            ("adoption_id", adoption_id),
            ("adopted_edition_id", adopted_edition_id),
            ("isbn13", isbn13),
        ):
            if not _is_text(value):
                return _err("INVALID_REQUEST", f"{name} must be a non-empty string.", name)
        version_number = _to_int(version_number)
        if not _is_int(version_number) or version_number < 1:
            return _err("INVALID_REQUEST", "version_number must be a positive whole number.",
                        "version_number")
        if not isinstance(alternate_edition_approved, bool):
            return _err("INVALID_REQUEST", "alternate_edition_approved must be true or false.",
                        "alternate_edition_approved")
        if not isinstance(sellable_variant_codes, list) or not sellable_variant_codes:
            return _err("INVALID_REQUEST",
                        "sellable_variant_codes must be a non-empty list of NEW, USED or RENTAL.",
                        "sellable_variant_codes")
        variants: List[str] = []
        for code in sellable_variant_codes:
            if not isinstance(code, str) or code not in VARIANT_CODES:
                return _err("INVALID_VARIANT",
                            f"sellable_variant_codes items must be one of {', '.join(VARIANT_CODES)}.",
                            "sellable_variant_codes")
            if code not in variants:
                variants.append(code)
        alternates = approved_alternate_edition_ids
        if alternates is None:
            alternates = []
        if not isinstance(alternates, list) or any(not _is_text(a) for a in alternates):
            return _err("INVALID_REQUEST",
                        "approved_alternate_edition_ids must be a list of edition ids.",
                        "approved_alternate_edition_ids")
        deduped: List[str] = []
        for alternate in alternates:
            if alternate not in deduped:
                deduped.append(alternate)
        if deduped and not alternate_edition_approved:
            return _err("INVALID_REQUEST",
                        "approved_alternate_edition_ids may only be supplied when "
                        "alternate_edition_approved is true.",
                        "approved_alternate_edition_ids")
        newest = 0
        for ref in self.config.adoption_references.values():
            if ref.term_code == term_code and ref.course_code == course_code:
                newest = max(newest, ref.version_number)
        if version_number <= newest:
            return _err("STALE_ADOPTION_VERSION",
                        f"Version {version_number} is not newer than the recorded version {newest} for "
                        f"{term_code} / {course_code}.", "version_number")
        for ref in self.config.adoption_references.values():
            if ref.term_code == term_code and ref.course_code == course_code:
                ref.standing = "SUPERSEDED"
        reference = AdoptionReference(
            adoption_reference_id=self._next_adoption_id(),
            term_code=term_code,
            course_code=course_code,
            adoption_id=adoption_id,
            version_number=version_number,
            adopted_edition_id=adopted_edition_id,
            isbn13=isbn13,
            sellable_variant_codes=variants,
            alternate_edition_approved=alternate_edition_approved,
            approved_alternate_edition_ids=deduped,
            standing="CURRENT",
            recorded_at=self._now(),
        )
        self.config.adoption_references[reference.adoption_reference_id] = reference
        return self._adoption_payload(reference)

    @tool
    def list_adoption_references(
        self,
        term_code: Optional[str] = None,
        course_code: Optional[str] = None,
    ) -> dict:
        """Lists recorded adoption references newest first, each carrying its standing.

        Args:
            term_code: Filter to one CourseShelf term key, e.g. FA26.
            course_code: Filter to one CourseShelf course key, e.g. BIOL 201.

        Returns:
            A references list (newest first, CURRENT before SUPERSEDED) and total. Each row carries
            adoption_reference_id, term_code, course_code, version_number, adopted_edition_id, isbn13,
            sellable_variant_codes, alternate approval and standing. Empty when nothing matches.
        """
        for name, value in (("term_code", term_code), ("course_code", course_code)):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_REQUEST", f"{name} must be a string when supplied.", name)
        rows = [
            ref
            for ref in self.config.adoption_references.values()
            if (term_code is None or ref.term_code == term_code)
            and (course_code is None or ref.course_code == course_code)
        ]
        rows.sort(key=lambda r: (r.recorded_at, r.adoption_reference_id), reverse=True)
        return {"references": [self._adoption_payload(r) for r in rows], "total": len(rows)}

    # ---------------------------------------------------------- receipt postings
    def _posting_movements(self, posting_id: str, statuses: Optional[List[str]] = None) -> List[StockMovement]:
        rows = [
            m for m in self.config.movements.values()
            if m.receipt_posting_id == posting_id
            and (statuses is None or m.status in statuses)
        ]
        rows.sort(key=lambda m: m.movement_id)
        return rows

    def _posting_net_deltas(self, posting_data: dict) -> Dict[str, int]:
        key = _line_key(posting_data["edition_id"], posting_data["variant_code"])
        net = 0
        if posting_data["line_status"] != "SHORT":
            net += posting_data["posted_quantity"]
            net -= posting_data.get("damaged_in_carton_quantity") or 0
        return {key: net}

    @tool
    def post_receipt_line(
        self,
        receipt_reference: str,
        receipt_line_number: int,
        purchase_order_reference: str,
        edition_id: str,
        isbn13: str,
        variant_code: VariantCode,
        line_status: LineStatus,
        posted_quantity: int,
        posted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        condition_code: Optional[ConditionCode] = None,
        damaged_in_carton_quantity: Optional[int] = None,
        adoption_reference_id: Optional[str] = None,
    ) -> dict:
        """Posts one DeliveryDock receipt line into the workbook, turning accepted copies into on-hand stock.

        Accepted and in-carton-damaged copies enter on_hand (the damaged copies are immediately offset by
        a paired DAMAGE line); SHORT lines post nothing; SUBSTITUTED copies post only when a CURRENT
        adoption reference approves that edition as an alternate. The receipt-line key must not already be
        ACTIVE and posted_at cannot be after current_time. No stock position version is issued here.

        Args:
            receipt_reference: DeliveryDock receipt reference, e.g. DR-2026-0720-001.
            receipt_line_number: Line number within that receipt (1 or greater).
            purchase_order_reference: BuyerDesk purchase-order reference the line was delivered against.
            edition_id: Edition actually received; the substituted edition on a SUBSTITUTED line.
            isbn13: Printed ISBN-13 of the received edition, as shown on the receipt line.
            variant_code: NEW, USED or RENTAL.
            line_status: ACCEPTED, SHORT, SUBSTITUTED or DAMAGED.
            posted_quantity: Whole accepted copies; 0 for SHORT, at least 1 otherwise.
            posted_at: ISO-8601 instant the line was processed; not after current_time.
            condition_code: NEW, USED-GOOD, USED-FAIR or DAMAGED; required except on SHORT lines.
            damaged_in_carton_quantity: Copies written off in the same operation; required on a DAMAGED
                line (1 to posted_quantity). Defaults to none.
            adoption_reference_id: CURRENT adoption reference; required for SUBSTITUTED lines.

        Returns:
            The stored posting, the resulting workbook line with on_hand/reserved/available, the per-state
            changes and the movement_ids it appended. Refusals use coded errors such as
            DUPLICATE_RECEIPT_LINE, SUBSTITUTION_NOT_APPROVED or ISBN_MISMATCH.
        """
        data = {
            "receipt_reference": receipt_reference,
            "receipt_line_number": receipt_line_number,
            "purchase_order_reference": purchase_order_reference,
            "edition_id": edition_id,
            "isbn13": isbn13,
            "variant_code": variant_code,
            "line_status": line_status,
            "posted_quantity": posted_quantity,
            "condition_code": condition_code,
            "damaged_in_carton_quantity": damaged_in_carton_quantity or 0,
            "adoption_reference_id": adoption_reference_id,
            "posted_at": posted_at,
        }
        problem = self._validate_posting_record(data)
        if problem is not None:
            return problem
        if data["line_status"] == "SHORT":
            data["condition_code"] = None
        floor = self._would_go_below_reserved(self._posting_net_deltas(data))
        if floor is not None:
            return floor
        posting = ReceiptPosting(
            posting_id=self._next_posting_id(),
            receipt_reference=data["receipt_reference"],
            receipt_line_number=data["receipt_line_number"],
            purchase_order_reference=data["purchase_order_reference"],
            edition_id=data["edition_id"],
            isbn13=data["isbn13"],
            variant_code=data["variant_code"],
            line_status=data["line_status"],
            posted_quantity=data["posted_quantity"],
            damaged_in_carton_quantity=data["damaged_in_carton_quantity"],
            condition_code=data["condition_code"],
            adoption_reference_id=data["adoption_reference_id"],
            posted_at=_iso(_parse_instant(data["posted_at"])),
            recorded_at=self._now(),
            status="ACTIVE",
        )
        before_line = self._line(posting.edition_id, posting.variant_code)
        before = before_line.on_hand if before_line else 0
        self.config.receipt_postings[posting.posting_id] = posting
        movement_ids = self._apply_posting_effects(posting, 1)
        line = self._line(posting.edition_id, posting.variant_code)
        if line is None:
            return {
                "posting": self._posting_payload(posting),
                "line": {
                    "edition_id": posting.edition_id,
                    "isbn13": posting.isbn13,
                    "variant_code": posting.variant_code,
                    "on_hand": 0,
                    "reserved": 0,
                    "available": 0,
                    "last_version_number": self._latest_version_number(posting.edition_id),
                },
                "changes": [{"name": "on_hand", "delta": 0, "quantityAfterChange": 0}],
                "movement_ids": movement_ids,
            }
        self._refresh_line(line)
        return {
            "posting": self._posting_payload(posting),
            "line": self._line_payload(line),
            "changes": self._changes(before, line.on_hand),
            "movement_ids": movement_ids,
        }

    def _reverse_posting(self, posting: ReceiptPosting, reason: str, new_status: str) -> List[str]:
        reversal_ids: List[str] = []
        for movement in self._posting_movements(posting.posting_id, ["ACTIVE"]):
            if movement.movement_type in ("RECEIPT", "ADJUSTMENT"):
                self._apply_on_hand(movement.edition_id, movement.variant_code,
                                    -movement.quantity_delta, movement.isbn13)
            movement.status = new_status
            movement.status_reason = reason
            reversal = self._append_movement(
                movement_type=movement.movement_type,
                edition_id=movement.edition_id,
                variant_code=movement.variant_code,
                quantity_delta=-movement.quantity_delta,
                isbn13=movement.isbn13,
                occurred_at=movement.occurred_at,
                reason_code="RECEIPT-CORRECTION",
                receipt_posting_id=posting.posting_id,
                receipt_reference=posting.receipt_reference,
                adjustment_evidence_reference=movement.adjustment_evidence_reference,
                correction_of_movement_id=movement.movement_id,
                status_reason=reason,
            )
            reversal.status = new_status
            reversal_ids.append(reversal.movement_id)
        return reversal_ids

    @tool
    def correct_receipt_posting(
        self,
        posting_id: str,
        reason: str,
        receipt_reference: Optional[str] = None,
        receipt_line_number: Optional[int] = None,
        purchase_order_reference: Optional[str] = None,
        edition_id: Optional[str] = None,
        isbn13: Optional[str] = None,
        variant_code: Optional[VariantCode] = None,
        line_status: Optional[LineStatus] = None,
        posted_quantity: Optional[int] = None,
        condition_code: Optional[ConditionCode] = None,
        damaged_in_carton_quantity: Optional[int] = None,
        adoption_reference_id: Optional[str] = None,
        posted_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Repairs a mis-keyed ACTIVE receipt posting without erasing the original evidence.

        Supplied overrides are merged onto the original and the complete record is re-validated under the
        same rules as post_receipt_line. On success the original becomes CORRECTED with the reason, its
        movements are retired and mirrored by RECEIPT-CORRECTION reversals, a replacement posting linked
        by correction_of_posting_id is created, and the workbook lines are netted. Issued versions are
        never edited; the next issued version shows the net figure.

        Args:
            posting_id: ACTIVE posting to repair, from post_receipt_line or list_receipt_postings.
            reason: Why the posting is corrected; stored as the original's status_reason.
            receipt_reference: Corrected receipt reference; omit to keep the original.
            receipt_line_number: Corrected line number; omit to keep the original.
            purchase_order_reference: Corrected purchase-order reference; omit to keep the original.
            edition_id: Corrected edition id; omit to keep the original.
            isbn13: Corrected printed ISBN-13; omit to keep the original.
            variant_code: Corrected variant, NEW/USED/RENTAL; omit to keep the original.
            line_status: Corrected status, ACCEPTED/SHORT/SUBSTITUTED/DAMAGED; omit to keep the original.
            posted_quantity: Corrected accepted whole copies; omit to keep the original.
            condition_code: Corrected condition code; omit to keep the original.
            damaged_in_carton_quantity: Corrected in-carton write-off; omit to keep the original.
            adoption_reference_id: CURRENT adoption reference needed when the status is SUBSTITUTED.
            posted_at: Corrected ISO-8601 event instant; not after current_time.

        Returns:
            The replacement posting, the corrected_posting_id, the netted lines and the replacement's
            movement_ids plus reversed_movement_ids. Refuses with ON_HAND_BELOW_RESERVED,
            POSTING_NOT_ACTIVE or the posting validation codes.
        """
        if not _is_text(posting_id):
            return _err("INVALID_REQUEST", "posting_id must be a non-empty string.", "posting_id")
        if not _is_text(reason):
            return _err("INVALID_REQUEST", "reason must be a non-empty string.", "reason")
        original = self.config.receipt_postings.get(posting_id)
        if original is None:
            return _err("UNKNOWN_POSTING", f"No receipt posting {posting_id} exists.", "posting_id")
        if original.status != "ACTIVE":
            return _err("POSTING_NOT_ACTIVE",
                        f"Posting {posting_id} is already {original.status}.", "posting_id")
        overrides = {
            "receipt_reference": receipt_reference,
            "receipt_line_number": receipt_line_number,
            "purchase_order_reference": purchase_order_reference,
            "edition_id": edition_id,
            "isbn13": isbn13,
            "variant_code": variant_code,
            "line_status": line_status,
            "posted_quantity": posted_quantity,
            "condition_code": condition_code,
            "damaged_in_carton_quantity": damaged_in_carton_quantity,
            "adoption_reference_id": adoption_reference_id,
            "posted_at": posted_at,
        }
        merged = original.model_dump()
        for name, value in overrides.items():
            if value is not None:
                merged[name] = value
        problem = self._validate_posting_record(merged, exclude_posting_id=posting_id)
        if problem is not None:
            return problem
        deltas: Dict[str, int] = {}
        for key, delta in self._posting_net_deltas(original.model_dump()).items():
            deltas[key] = deltas.get(key, 0) - delta
        for key, delta in self._posting_net_deltas(merged).items():
            deltas[key] = deltas.get(key, 0) + delta
        floor = self._would_go_below_reserved(deltas)
        if floor is not None:
            return floor
        reversal_ids = self._reverse_posting(original, reason, "CORRECTED")
        original.status = "CORRECTED"
        original.status_reason = reason
        if merged["line_status"] == "SHORT":
            merged["condition_code"] = None
            merged["damaged_in_carton_quantity"] = 0
        replacement = ReceiptPosting(
            posting_id=self._next_posting_id(),
            receipt_reference=merged["receipt_reference"],
            receipt_line_number=merged["receipt_line_number"],
            purchase_order_reference=merged["purchase_order_reference"],
            edition_id=merged["edition_id"],
            isbn13=merged["isbn13"],
            variant_code=merged["variant_code"],
            line_status=merged["line_status"],
            posted_quantity=merged["posted_quantity"],
            damaged_in_carton_quantity=merged.get("damaged_in_carton_quantity") or 0,
            condition_code=merged.get("condition_code"),
            adoption_reference_id=merged.get("adoption_reference_id"),
            posted_at=_iso(_parse_instant(merged["posted_at"])),
            recorded_at=self._now(),
            status="ACTIVE",
            correction_of_posting_id=posting_id,
        )
        self.config.receipt_postings[replacement.posting_id] = replacement
        movement_ids = self._apply_posting_effects(replacement, 1)
        touched = [original.edition_id, replacement.edition_id]
        lines = []
        for target in touched:
            for line in self._edition_lines(target):
                self._refresh_line(line)
                if all(line.variant_code != row["variant_code"] for row in lines):
                    lines.append(self._line_payload(line))
        return {
            "corrected_posting_id": posting_id,
            "posting": self._posting_payload(replacement),
            "lines": lines,
            "movement_ids": movement_ids,
            "reversed_movement_ids": reversal_ids,
        }

    @tool
    def void_receipt_posting(self, posting_id: str, reason: str) -> dict:
        """Withdraws an ACTIVE receipt posting that should never have counted, keeping it readable.

        The posting becomes VOIDED with status_reason, its movements are retired and mirrored by
        RECEIPT-CORRECTION reversals, and the workbook lines are netted. The receipt-line key is released
        for a fresh posting. Issued versions are never edited.

        Args:
            posting_id: ACTIVE posting to withdraw.
            reason: Why the posting is voided; stored as status_reason and on the reversing movements.

        Returns:
            The voided posting, the netted line, the reversal movement_ids and the resulting on_hand change.
            Refuses with POSTING_NOT_ACTIVE or ON_HAND_BELOW_RESERVED when copies are still held.
        """
        if not _is_text(posting_id):
            return _err("INVALID_REQUEST", "posting_id must be a non-empty string.", "posting_id")
        if not _is_text(reason):
            return _err("INVALID_REQUEST", "reason must be a non-empty string.", "reason")
        posting = self.config.receipt_postings.get(posting_id)
        if posting is None:
            return _err("UNKNOWN_POSTING", f"No receipt posting {posting_id} exists.", "posting_id")
        if posting.status != "ACTIVE":
            return _err("POSTING_NOT_ACTIVE",
                        f"Posting {posting_id} is already {posting.status}.", "posting_id")
        deltas = {
            key: -delta
            for key, delta in self._posting_net_deltas(posting.model_dump()).items()
        }
        floor = self._would_go_below_reserved(deltas)
        if floor is not None:
            return floor
        line_before = self._line(posting.edition_id, posting.variant_code)
        before = line_before.on_hand if line_before else 0
        reversal_ids = self._reverse_posting(posting, reason, "VOIDED")
        posting.status = "VOIDED"
        posting.status_reason = reason
        line = self._line(posting.edition_id, posting.variant_code)
        if line is None:
            line_payload = {
                "edition_id": posting.edition_id,
                "isbn13": posting.isbn13,
                "variant_code": posting.variant_code,
                "on_hand": 0,
                "reserved": 0,
                "available": 0,
                "last_version_number": self._latest_version_number(posting.edition_id),
            }
            return {
                "posting": self._posting_payload(posting),
                "line": line_payload,
                "changes": self._changes(before, 0),
                "movement_ids": reversal_ids,
            }
        self._refresh_line(line)
        return {
            "posting": self._posting_payload(posting),
            "line": self._line_payload(line),
            "changes": self._changes(before, line.on_hand),
            "movement_ids": reversal_ids,
        }

    @tool
    def list_receipt_postings(
        self,
        edition_id: Optional[str] = None,
        receipt_reference: Optional[str] = None,
        line_status: Optional[LineStatus] = None,
        status: Optional[RecordStatus] = None,
    ) -> dict:
        """Lists receipt postings newest first, including zero-quantity SHORT lines.

        Args:
            edition_id: Filter to one edition.
            receipt_reference: Filter to one DeliveryDock receipt reference.
            line_status: Filter to ACCEPTED, SHORT, SUBSTITUTED or DAMAGED.
            status: Filter to ACTIVE, CORRECTED or VOIDED postings.

        Returns:
            A postings list (newest first) and total. CORRECTED and VOIDED rows stay readable with their
            status_reason and correction_of_posting_id. Empty list when nothing matches.
        """
        for name, value in (
            ("edition_id", edition_id),
            ("receipt_reference", receipt_reference),
            ("line_status", line_status),
            ("status", status),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_REQUEST", f"{name} must be a string when supplied.", name)
        if line_status is not None and line_status not in RECEIPT_LINE_STATUSES:
            return _err("INVALID_LINE_STATUS",
                        f"line_status must be one of {', '.join(RECEIPT_LINE_STATUSES)}.", "line_status")
        if status is not None and status not in ("ACTIVE", "CORRECTED", "VOIDED"):
            return _err("INVALID_REQUEST", "status must be ACTIVE, CORRECTED or VOIDED.", "status")
        rows = [
            p for p in self.config.receipt_postings.values()
            if (edition_id is None or p.edition_id == edition_id)
            and (receipt_reference is None or p.receipt_reference == receipt_reference)
            and (line_status is None or p.line_status == line_status)
            and (status is None or p.status == status)
        ]
        rows.sort(key=lambda p: p.posting_id, reverse=True)
        return {"postings": [self._posting_payload(p) for p in rows], "total": len(rows)}

    # ------------------------------------------------------------- adjustments
    def _isbn_source(self, edition_id: str) -> Optional[str]:
        existing = self._isbn_for(edition_id)
        if existing:
            return existing
        ref = self._resolve_adoption_for(edition_id)
        if ref is not None and ref.adopted_edition_id == edition_id:
            return ref.isbn13
        return None

    def _validate_adjustment(self, data: dict) -> Optional[dict]:
        data["quantity_delta"] = _to_int(data.get("quantity_delta"))
        if not _is_text(data.get("edition_id")):
            return _err("INVALID_REQUEST", "edition_id must be a non-empty string.", "edition_id")
        if not self._known_edition(data["edition_id"]):
            return _err(
                "UNKNOWN_EDITION",
                f"No workbook line, receipt posting or adoption reference names {data['edition_id']}; "
                "post a receipt line or record that edition's adoption reference first.",
                "edition_id",
            )
        if data.get("variant_code") not in VARIANT_CODES:
            return _err("INVALID_VARIANT", f"variant_code must be one of {', '.join(VARIANT_CODES)}.",
                        "variant_code")
        reason_code = data.get("reason_code")
        if reason_code not in ADJUSTMENT_REASON_CODES:
            return _err("UNKNOWN_REASON_CODE",
                        f"reason_code must be one of {', '.join(ADJUSTMENT_REASON_CODES)}.",
                        "reason_code")
        delta = data.get("quantity_delta")
        if not _is_int(delta) or delta == 0:
            return _err("INVALID_QUANTITY", "quantity_delta must be a non-zero whole number of copies.",
                        "quantity_delta")
        if reason_code in ("DAMAGE", "SHRINK") and delta > 0:
            return _err("INVALID_QUANTITY", f"A {reason_code} adjustment must have a negative "
                                            "quantity_delta.", "quantity_delta")
        if reason_code == "RESTOCK" and delta < 0:
            return _err("INVALID_QUANTITY", "A RESTOCK adjustment must have a positive quantity_delta.",
                        "quantity_delta")
        evidence = data.get("evidence_reference")
        if evidence is not None and not isinstance(evidence, str):
            return _err("INVALID_REQUEST", "evidence_reference must be a string when supplied.",
                        "evidence_reference")
        if reason_code in ("RESTOCK", "RECEIPT-CORRECTION") and not _is_text(evidence):
            label = "ReturnsWindow disposition reference" if reason_code == "RESTOCK" else "receipt reference"
            return _err("EVIDENCE_REFERENCE_REQUIRED",
                        f"A {reason_code} adjustment must cite the {label}.", "evidence_reference")
        try:
            when = _parse_instant(data.get("occurred_at"))
        except Exception:
            return _err("INVALID_REQUEST", "occurred_at must be an ISO-8601 instant with an offset.",
                        "occurred_at")
        if when > self._now_dt():
            return _err("FUTURE_EVENT", "occurred_at cannot be after the workbook's current time.",
                        "occurred_at")
        return None

    @tool
    def record_stock_adjustment(
        self,
        edition_id: str,
        variant_code: VariantCode,
        reason_code: ReasonCode,
        quantity_delta: int,
        occurred_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        evidence_reference: Optional[str] = None,
    ) -> dict:
        """Records one coded stock adjustment line so every copy entering or leaving outside a receipt is explained.

        DAMAGE and SHRINK must be negative, RESTOCK positive, RECEIPT-CORRECTION either sign. A RESTOCK must
        cite the ReturnsWindow disposition reference and a RECEIPT-CORRECTION the receipt reference. The
        variant is exactly the one supplied: StockRoom never converts NEW to USED. The change is refused if
        it would leave on_hand below reserved or below zero. No stock position version is issued here.

        Args:
            edition_id: Edition the adjustment belongs to, from get_reference_data.
            variant_code: NEW, USED or RENTAL - the variant whose count changes.
            reason_code: DAMAGE, SHRINK, RESTOCK or RECEIPT-CORRECTION.
            quantity_delta: Signed whole copies; negative for DAMAGE/SHRINK, positive for RESTOCK.
            occurred_at: ISO-8601 instant the adjustment happened; not after current_time.
            evidence_reference: ReturnsWindow disposition reference for RESTOCK, receipt reference for
                RECEIPT-CORRECTION, optional written note otherwise. Defaults to none.

        Returns:
            The appended movement, the resulting workbook line with on_hand/reserved/available and the
            per-state changes. Refusals use coded errors such as EVIDENCE_REFERENCE_REQUIRED,
            INVALID_QUANTITY, UNKNOWN_EDITION (no line, posting or adoption reference names the edition)
            or ON_HAND_BELOW_RESERVED.
        """
        data = {
            "edition_id": edition_id,
            "variant_code": variant_code,
            "reason_code": reason_code,
            "quantity_delta": quantity_delta,
            "evidence_reference": evidence_reference,
            "occurred_at": occurred_at,
        }
        problem = self._validate_adjustment(data)
        if problem is not None:
            return problem
        quantity_delta = data["quantity_delta"]
        key = _line_key(edition_id, variant_code)
        floor = self._would_go_below_reserved({key: quantity_delta})
        if floor is not None:
            return floor
        isbn = self._isbn_source(edition_id)
        before_line = self._line(edition_id, variant_code)
        before = before_line.on_hand if before_line else 0
        movement = self._append_movement(
            movement_type="ADJUSTMENT",
            edition_id=edition_id,
            variant_code=variant_code,
            quantity_delta=quantity_delta,
            isbn13=isbn,
            occurred_at=_iso(_parse_instant(occurred_at)),
            reason_code=reason_code,
            adjustment_evidence_reference=evidence_reference,
        )
        line = self._apply_on_hand(edition_id, variant_code, quantity_delta, isbn)
        self._refresh_line(line)
        return {
            "movement": self._movement_payload(movement),
            "line": self._line_payload(line),
            "changes": self._changes(before, line.on_hand),
        }

    @tool
    def correct_stock_adjustment(
        self,
        movement_id: str,
        reason: str,
        edition_id: Optional[str] = None,
        variant_code: Optional[VariantCode] = None,
        reason_code: Optional[ReasonCode] = None,
        quantity_delta: Optional[int] = None,
        evidence_reference: Optional[str] = None,
        occurred_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Repairs a mis-keyed ACTIVE adjustment while the original line stays readable.

        Overrides are merged onto the original and the merged record is re-validated under the same rules
        as record_stock_adjustment. The original becomes CORRECTED, a compensating RECEIPT-CORRECTION
        movement reverses it, a replacement ADJUSTMENT linked by correction_of_movement_id is appended and
        the workbook lines are netted. No issued version is edited.

        Args:
            movement_id: ACTIVE ADJUSTMENT movement to repair, from record_stock_adjustment or
                list_stock_movements.
            reason: Why the adjustment is corrected; stored as the original's status_reason.
            edition_id: Corrected edition id; omit to keep the original.
            variant_code: Corrected variant, NEW/USED/RENTAL; omit to keep the original.
            reason_code: Corrected reason code; omit to keep the original.
            quantity_delta: Corrected signed whole copies; omit to keep the original.
            evidence_reference: Corrected evidence reference; omit to keep the original.
            occurred_at: Corrected ISO-8601 event instant; not after current_time.

        Returns:
            The replacement movement, the corrected_movement_id, the netted lines and the reversal plus
            replacement movement ids. Refuses with MOVEMENT_NOT_ACTIVE, ON_HAND_BELOW_RESERVED or the
            adjustment validation codes.
        """
        if not _is_text(movement_id):
            return _err("INVALID_REQUEST", "movement_id must be a non-empty string.", "movement_id")
        if not _is_text(reason):
            return _err("INVALID_REQUEST", "reason must be a non-empty string.", "reason")
        original = self.config.movements.get(movement_id)
        if original is None:
            return _err("UNKNOWN_MOVEMENT", f"No stock movement {movement_id} exists.", "movement_id")
        if original.movement_type != "ADJUSTMENT":
            return _err("NOT_AN_ADJUSTMENT",
                        f"Movement {movement_id} is a {original.movement_type}, not an ADJUSTMENT.",
                        "movement_id")
        if original.status != "ACTIVE":
            return _err("MOVEMENT_NOT_ACTIVE",
                        f"Movement {movement_id} is already {original.status}.", "movement_id")
        merged = {
            "edition_id": edition_id if edition_id is not None else original.edition_id,
            "variant_code": variant_code if variant_code is not None else original.variant_code,
            "reason_code": reason_code if reason_code is not None else original.reason_code,
            "quantity_delta": quantity_delta if quantity_delta is not None else original.quantity_delta,
            "evidence_reference": (
                evidence_reference if evidence_reference is not None
                else original.adjustment_evidence_reference
            ),
            "occurred_at": occurred_at if occurred_at is not None else original.occurred_at,
        }
        problem = self._validate_adjustment(merged)
        if problem is not None:
            return problem
        old_key = _line_key(original.edition_id, original.variant_code)
        new_key = _line_key(merged["edition_id"], merged["variant_code"])
        deltas: Dict[str, int] = {}
        deltas[old_key] = deltas.get(old_key, 0) - original.quantity_delta
        deltas[new_key] = deltas.get(new_key, 0) + merged["quantity_delta"]
        floor = self._would_go_below_reserved(deltas)
        if floor is not None:
            return floor
        original.status = "CORRECTED"
        original.status_reason = reason
        self._apply_on_hand(original.edition_id, original.variant_code,
                            -original.quantity_delta, original.isbn13)
        reversal = self._append_movement(
            movement_type="ADJUSTMENT",
            edition_id=original.edition_id,
            variant_code=original.variant_code,
            quantity_delta=-original.quantity_delta,
            isbn13=original.isbn13,
            occurred_at=original.occurred_at,
            reason_code="RECEIPT-CORRECTION",
            adjustment_evidence_reference=original.adjustment_evidence_reference,
            correction_of_movement_id=original.movement_id,
            status_reason=reason,
        )
        reversal.status = "CORRECTED"
        isbn = self._isbn_source(merged["edition_id"])
        self._apply_on_hand(merged["edition_id"], merged["variant_code"],
                            merged["quantity_delta"], isbn)
        replacement = self._append_movement(
            movement_type="ADJUSTMENT",
            edition_id=merged["edition_id"],
            variant_code=merged["variant_code"],
            quantity_delta=merged["quantity_delta"],
            isbn13=isbn,
            occurred_at=_iso(_parse_instant(merged["occurred_at"])),
            reason_code=merged["reason_code"],
            adjustment_evidence_reference=merged["evidence_reference"],
            correction_of_movement_id=original.movement_id,
        )
        lines: List[dict] = []
        for target in (original.edition_id, merged["edition_id"]):
            for line in self._edition_lines(target):
                self._refresh_line(line)
                key = _line_key(line.edition_id, line.variant_code)
                if all(row["edition_id"] + "::" + row["variant_code"] != key for row in lines):
                    lines.append(self._line_payload(line))
        return {
            "corrected_movement_id": movement_id,
            "movement": self._movement_payload(replacement),
            "lines": lines,
            "movement_ids": [reversal.movement_id, replacement.movement_id],
        }

    @tool
    def void_stock_adjustment(self, movement_id: str, reason: str) -> dict:
        """Retires an ACTIVE adjustment that should never have counted, netting the workbook line.

        The movement becomes VOIDED with status_reason and a compensating RECEIPT-CORRECTION movement is
        appended. Issued versions are never edited; the next issued version shows the net figure.

        Args:
            movement_id: ACTIVE ADJUSTMENT movement to retire.
            reason: Why the adjustment is voided; stored as status_reason.

        Returns:
            The voided movement, the netted line and the compensating movement ids. Refuses with
            MOVEMENT_NOT_ACTIVE, NOT_AN_ADJUSTMENT or ON_HAND_BELOW_RESERVED.
        """
        if not _is_text(movement_id):
            return _err("INVALID_REQUEST", "movement_id must be a non-empty string.", "movement_id")
        if not _is_text(reason):
            return _err("INVALID_REQUEST", "reason must be a non-empty string.", "reason")
        movement = self.config.movements.get(movement_id)
        if movement is None:
            return _err("UNKNOWN_MOVEMENT", f"No stock movement {movement_id} exists.", "movement_id")
        if movement.movement_type != "ADJUSTMENT":
            return _err("NOT_AN_ADJUSTMENT",
                        f"Movement {movement_id} is a {movement.movement_type}, not an ADJUSTMENT.",
                        "movement_id")
        if movement.status != "ACTIVE":
            return _err("MOVEMENT_NOT_ACTIVE",
                        f"Movement {movement_id} is already {movement.status}.", "movement_id")
        key = _line_key(movement.edition_id, movement.variant_code)
        floor = self._would_go_below_reserved({key: -movement.quantity_delta})
        if floor is not None:
            return floor
        movement.status = "VOIDED"
        movement.status_reason = reason
        self._apply_on_hand(movement.edition_id, movement.variant_code,
                            -movement.quantity_delta, movement.isbn13)
        compensating = self._append_movement(
            movement_type="ADJUSTMENT",
            edition_id=movement.edition_id,
            variant_code=movement.variant_code,
            quantity_delta=-movement.quantity_delta,
            isbn13=movement.isbn13,
            occurred_at=movement.occurred_at,
            reason_code="RECEIPT-CORRECTION",
            adjustment_evidence_reference=movement.adjustment_evidence_reference,
            correction_of_movement_id=movement.movement_id,
            status_reason=reason,
        )
        compensating.status = "VOIDED"
        line = self._line(movement.edition_id, movement.variant_code)
        self._refresh_line(line)
        return {
            "movement": self._movement_payload(movement),
            "line": self._line_payload(line),
            "compensating_movement_ids": [compensating.movement_id],
        }

    @tool
    def list_stock_movements(
        self,
        edition_id: Optional[str] = None,
        variant_code: Optional[VariantCode] = None,
        movement_type: Optional[MovementType] = None,
        reason_code: Optional[ReasonCode] = None,
        receipt_reference: Optional[str] = None,
        hold_reference: Optional[str] = None,
        status: Optional[RecordStatus] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
    ) -> dict:
        """Lists the adjustment lines behind every version, newest first.

        Args:
            edition_id: Filter to one edition.
            variant_code: Filter to NEW, USED or RENTAL.
            movement_type: Filter to RECEIPT, ADJUSTMENT, RESERVATION or RESERVATION_RELEASE.
            reason_code: Filter to DAMAGE, SHRINK, RESTOCK or RECEIPT-CORRECTION.
            receipt_reference: Filter to movements tied to one DeliveryDock receipt reference.
            hold_reference: Filter to movements tied to one ServiceCounter hold reference.
            status: Filter to ACTIVE, CORRECTED or VOIDED.
            occurred_from: Inclusive lower bound on occurred_at, an ISO-8601 instant.
            occurred_to: Inclusive upper bound on occurred_at, an ISO-8601 instant.

        Returns:
            A movements list (newest first) and total, each row carrying its ids, signed quantity_delta,
            reason, peer references and status_reason. Empty list when nothing matches.
        """
        bounds: Dict[str, datetime] = {}
        for name, value in (("occurred_from", occurred_from), ("occurred_to", occurred_to)):
            if value is None:
                continue
            try:
                bounds[name] = _parse_instant(value)
            except Exception:
                return _err("INVALID_REQUEST", f"{name} must be an ISO-8601 instant.", name)
        for name, value in (
            ("edition_id", edition_id),
            ("receipt_reference", receipt_reference),
            ("hold_reference", hold_reference),
            ("status", status),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_REQUEST", f"{name} must be a string when supplied.", name)
        if variant_code is not None and variant_code not in VARIANT_CODES:
            return _err("INVALID_VARIANT", f"variant_code must be one of {', '.join(VARIANT_CODES)}.",
                        "variant_code")
        if movement_type is not None and movement_type not in MOVEMENT_TYPES:
            return _err("INVALID_REQUEST", f"movement_type must be one of {', '.join(MOVEMENT_TYPES)}.",
                        "movement_type")
        if reason_code is not None and reason_code not in ADJUSTMENT_REASON_CODES:
            return _err("UNKNOWN_REASON_CODE",
                        f"reason_code must be one of {', '.join(ADJUSTMENT_REASON_CODES)}.",
                        "reason_code")
        rows: List[StockMovement] = []
        for movement in self.config.movements.values():
            if edition_id is not None and movement.edition_id != edition_id:
                continue
            if variant_code is not None and movement.variant_code != variant_code:
                continue
            if movement_type is not None and movement.movement_type != movement_type:
                continue
            if reason_code is not None and movement.reason_code != reason_code:
                continue
            if receipt_reference is not None and movement.receipt_reference != receipt_reference:
                continue
            if hold_reference is not None and movement.hold_reference != hold_reference:
                continue
            if status is not None and movement.status != status:
                continue
            occurred = _parse_instant(movement.occurred_at)
            if "occurred_from" in bounds and occurred < bounds["occurred_from"]:
                continue
            if "occurred_to" in bounds and occurred > bounds["occurred_to"]:
                continue
            rows.append(movement)
        rows.sort(key=lambda m: m.movement_id, reverse=True)
        return {"movements": [self._movement_payload(m) for m in rows], "total": len(rows)}

    # -------------------------------------------------------------------- holds
    @tool
    def record_hold_reference(
        self,
        hold_reference: str,
        edition_id: str,
        variant_code: VariantCode,
        quantity: int,
        recorded_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        pickup_window_end: Optional[str] = None,
    ) -> dict:
        """Mirrors one ServiceCounter hold so its copies leave available immediately.

        The hold_reference must be new, quantity positive whole copies, and the edition must have a CURRENT
        issued stock position version whose line for that variant shows at least that many available; the
        live on_hand minus reserved figure must also cover it, so two holds cannot spend the same copies.
        on_hand is unchanged and no stock position version is issued here.

        Args:
            hold_reference: Opaque ServiceCounter hold reference; unique in the workbook.
            edition_id: Edition whose copies are held.
            variant_code: NEW, USED or RENTAL.
            quantity: Whole copies held; must not exceed available.
            recorded_at: ISO-8601 instant the counter issued the hold; not after current_time.
            pickup_window_end: America/New_York local date YYYY-MM-DD mirrored from the counter.
                Defaults to none; it never expires the hold automatically.

        Returns:
            The stored hold plus the resulting workbook line with on_hand/reserved/available and the
            RESERVATION movement id. Refusals use coded errors such as DUPLICATE_HOLD_REFERENCE or
            HOLD_EXCEEDS_AVAILABLE.
        """
        if not _is_text(hold_reference):
            return _err("INVALID_REQUEST", "hold_reference must be a non-empty string.", "hold_reference")
        if hold_reference in self.config.holds:
            existing = self.config.holds[hold_reference]
            return _err("DUPLICATE_HOLD_REFERENCE",
                        f"Hold {hold_reference} is already recorded as {existing.status}.",
                        "hold_reference")
        if not _is_text(edition_id):
            return _err("INVALID_REQUEST", "edition_id must be a non-empty string.", "edition_id")
        if variant_code not in VARIANT_CODES:
            return _err("INVALID_VARIANT", f"variant_code must be one of {', '.join(VARIANT_CODES)}.",
                        "variant_code")
        quantity = _to_int(quantity)
        if not _is_int(quantity) or quantity < 1:
            return _err("INVALID_QUANTITY", "quantity must be a positive whole number of copies.",
                        "quantity")
        try:
            when = _parse_instant(recorded_at)
        except Exception:
            return _err("INVALID_REQUEST", "recorded_at must be an ISO-8601 instant with an offset.",
                        "recorded_at")
        if when > self._now_dt():
            return _err("FUTURE_EVENT", "recorded_at cannot be after the workbook's current time.",
                        "recorded_at")
        window = None
        if pickup_window_end is not None:
            try:
                window = _parse_local_date(pickup_window_end)
            except Exception:
                return _err("INVALID_REQUEST",
                            "pickup_window_end must be a calendar date in YYYY-MM-DD form.",
                            "pickup_window_end")
        line = self._line(edition_id, variant_code)
        if line is None:
            return _err("NO_POSTED_STOCK",
                        f"No workbook line exists for {edition_id} {variant_code}; nothing has been posted.",
                        "edition_id")
        current = self._current_version(edition_id)
        if current is None:
            return _err("NO_CURRENT_VERSION",
                        f"Edition {edition_id} has no CURRENT stock position version to reserve from.",
                        "edition_id")
        issued_available = None
        for row in current.lines:
            if row.variant_code == variant_code:
                issued_available = row.available
        if issued_available is None:
            return _err("NO_POSTED_STOCK",
                        f"Version {current.version_number} has no {variant_code} line for {edition_id}.",
                        "variant_code")
        live_available = line.on_hand - line.reserved
        if quantity > issued_available or quantity > live_available:
            return _err("HOLD_EXCEEDS_AVAILABLE",
                        f"Version {current.version_number} shows {issued_available} available and the live "
                        f"balance shows {live_available} for {edition_id} {variant_code}; {quantity} copies "
                        "cannot be held.",
                        "quantity")
        hold = HoldReservation(
            hold_reference=hold_reference,
            edition_id=edition_id,
            variant_code=variant_code,
            quantity=quantity,
            pickup_window_end=window,
            status="ACTIVE",
            recorded_at=_iso(when),
        )
        self.config.holds[hold_reference] = hold
        movement = self._append_movement(
            movement_type="RESERVATION",
            edition_id=edition_id,
            variant_code=variant_code,
            quantity_delta=-quantity,
            isbn13=line.isbn13,
            occurred_at=_iso(when),
            hold_reference=hold_reference,
        )
        self._refresh_line(line)
        return {
            "hold": self._hold_payload(hold),
            "line": self._line_payload(line),
            "movement_ids": [movement.movement_id],
        }

    @tool
    def close_hold_reference(
        self,
        hold_reference: str,
        status: Literal["FILLED", "RELEASED", "EXPIRED", "CANCELLED"],
        close_reason: Optional[str] = None,
    ) -> dict:
        """Closes a mirrored ACTIVE hold so its full quantity returns to available.

        The hold becomes FILLED, RELEASED, EXPIRED or CANCELLED with closed_at = current_time and the
        close_reason, and a positive RESERVATION_RELEASE movement restores available. on_hand is unchanged
        (a FILLED hold still leaves the copy on hand until the counter's sale is posted elsewhere). A closed
        hold is never reopened. No stock position version is issued here.

        Args:
            hold_reference: ACTIVE hold reference from list_hold_reservations.
            status: FILLED, RELEASED, EXPIRED or CANCELLED.
            close_reason: Why the hold closed, e.g. picked up, reader declined, window lapsed. Defaults to
                none.

        Returns:
            The closed hold plus the resulting workbook line and the RESERVATION_RELEASE movement id.
            Refuses with HOLD_NOT_ACTIVE or UNKNOWN_HOLD.
        """
        if not _is_text(hold_reference):
            return _err("INVALID_REQUEST", "hold_reference must be a non-empty string.", "hold_reference")
        if status not in HOLD_CLOSE_STATUSES:
            return _err("INVALID_HOLD_STATUS",
                        f"status must be one of {', '.join(HOLD_CLOSE_STATUSES)}.", "status")
        if close_reason is not None and not isinstance(close_reason, str):
            return _err("INVALID_REQUEST", "close_reason must be a string when supplied.", "close_reason")
        hold = self.config.holds.get(hold_reference)
        if hold is None:
            return _err("UNKNOWN_HOLD", f"No hold {hold_reference} is recorded.", "hold_reference")
        if hold.status != "ACTIVE":
            return _err("HOLD_NOT_ACTIVE", f"Hold {hold_reference} is already {hold.status}.",
                        "hold_reference")
        hold.status = status
        hold.closed_at = self._now()
        hold.close_reason = close_reason
        line = self._line(hold.edition_id, hold.variant_code)
        movement = self._append_movement(
            movement_type="RESERVATION_RELEASE",
            edition_id=hold.edition_id,
            variant_code=hold.variant_code,
            quantity_delta=hold.quantity,
            isbn13=line.isbn13 if line else None,
            occurred_at=self._now(),
            hold_reference=hold_reference,
        )
        self._refresh_line(line)
        return {
            "hold": self._hold_payload(hold),
            "line": self._line_payload(line),
            "movement_ids": [movement.movement_id],
        }

    @tool
    def list_hold_reservations(
        self,
        edition_id: Optional[str] = None,
        variant_code: Optional[VariantCode] = None,
        status: Optional[Literal["ACTIVE", "FILLED", "RELEASED", "EXPIRED", "CANCELLED"]] = None,
    ) -> dict:
        """Lists mirrored counter holds newest first so reserved copies can be traced to specific holds.

        Args:
            edition_id: Filter to one edition.
            variant_code: Filter to NEW, USED or RENTAL.
            status: Filter to ACTIVE, FILLED, RELEASED, EXPIRED or CANCELLED.

        Returns:
            A holds list (newest first) and total, each row carrying hold_reference, edition_id,
            variant_code, quantity, pickup_window_end, status, recorded_at, closed_at and close_reason.
            Empty list when nothing matches.
        """
        for name, value in (("edition_id", edition_id), ("status", status)):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_REQUEST", f"{name} must be a string when supplied.", name)
        if variant_code is not None and variant_code not in VARIANT_CODES:
            return _err("INVALID_VARIANT", f"variant_code must be one of {', '.join(VARIANT_CODES)}.",
                        "variant_code")
        if status is not None and status not in (["ACTIVE"] + HOLD_CLOSE_STATUSES):
            return _err("INVALID_HOLD_STATUS",
                        f"status must be one of ACTIVE, {', '.join(HOLD_CLOSE_STATUSES)}.", "status")
        rows = [
            h for h in self.config.holds.values()
            if (edition_id is None or h.edition_id == edition_id)
            and (variant_code is None or h.variant_code == variant_code)
            and (status is None or h.status == status)
        ]
        rows.sort(key=lambda h: (h.recorded_at, h.hold_reference), reverse=True)
        return {"holds": [self._hold_payload(h) for h in rows], "total": len(rows)}

    # ----------------------------------------------------------------- versions
    @tool
    def issue_stock_position_version(self, edition_id: str) -> dict:
        """Freezes the edition's current balances into the next numbered stock position version.

        on_hand comes from ACTIVE receipt and adjustment movements and reserved from ACTIVE holds. The new
        version carries one line per variant, the movements recorded since the previous version, the
        receipt and adjustment evidence references behind them, and supersedes the previous version, which
        becomes SUPERSEDED and is never edited. Refuses when nothing has changed since the newest version,
        so a version number always marks a real change.

        Args:
            edition_id: Edition whose balances are snapshotted, from read_stock_workbook or
                get_reference_data.

        Returns:
            The new version with version_number, isbn13, issued_at, per-variant lines (on_hand, reserved,
            available), movement_ids, backing references, supersedes_version_number and status CURRENT.
            Refuses with NO_CHANGES_SINCE_LAST_VERSION or UNKNOWN_EDITION.
        """
        if not _is_text(edition_id):
            return _err("INVALID_REQUEST", "edition_id must be a non-empty string.", "edition_id")
        if not self._edition_exists(edition_id):
            return _err("UNKNOWN_EDITION", "No workbook lines exist for this edition.", "edition_id")
        previous = self._current_version(edition_id)
        if not self._has_unissued_changes(edition_id):
            label = f"version {previous.version_number}" if previous else "the opening count"
            return _err("NO_CHANGES_SINCE_LAST_VERSION",
                        f"Nothing has changed since {label}; no new version was issued.", "edition_id")
        latest = self._latest_version_number(edition_id)
        number = latest + 1
        issued = _parse_instant(self._now())
        lines: List[VersionLine] = []
        for line in self._edition_lines(edition_id):
            on_hand, reserved = self._balances(edition_id, line.variant_code)
            lines.append(
                VersionLine(
                    variant_code=line.variant_code,
                    on_hand=on_hand,
                    reserved=reserved,
                    available=on_hand - reserved,
                )
            )
        since = _parse_instant(previous.issued_at) if previous else None
        movement_ids: List[str] = []
        receipt_references: List[str] = []
        evidence_references: List[str] = []
        for movement in self._unissued_active_movements(edition_id):
            movement_ids.append(movement.movement_id)
            if movement.receipt_reference and movement.receipt_reference not in receipt_references:
                receipt_references.append(movement.receipt_reference)
            if (
                movement.adjustment_evidence_reference
                and movement.adjustment_evidence_reference not in evidence_references
            ):
                evidence_references.append(movement.adjustment_evidence_reference)
        if previous is not None:
            previous.status = "SUPERSEDED"
        version = StockPositionVersion(
            version_number=number,
            edition_id=edition_id,
            isbn13=self._isbn_for(edition_id),
            issued_at=_iso(issued),
            lines=lines,
            movement_ids=movement_ids,
            receipt_references=receipt_references,
            adjustment_evidence_references=evidence_references,
            supersedes_version_number=previous.version_number if previous else None,
            status="CURRENT",
        )
        self.config.versions[_version_key(edition_id, number)] = version
        self.config.version_seq[edition_id] = number
        for line in self._edition_lines(edition_id):
            line.last_version_number = number
        return self._version_payload(version)

    @tool
    def get_stock_position_version(self, edition_id: str, version_number: int) -> dict:
        """Returns one numbered, immutable stock position version for an edition.

        Args:
            edition_id: Edition the version covers.
            version_number: Version number to read, from list_stock_position_versions or an issue response.

        Returns:
            The stored snapshot with its lines, backing movement ids, receipt and adjustment evidence
            references, supersedes_version_number and status. Earlier SUPERSEDED versions remain readable
            exactly as issued. Refuses with UNKNOWN_EDITION or UNKNOWN_VERSION.
        """
        if not _is_text(edition_id):
            return _err("INVALID_REQUEST", "edition_id must be a non-empty string.", "edition_id")
        version_number = _to_int(version_number)
        if not _is_int(version_number) or version_number < 1:
            return _err("INVALID_REQUEST", "version_number must be a positive whole number.",
                        "version_number")
        if not self._edition_exists(edition_id):
            return _err("UNKNOWN_EDITION", "No workbook lines exist for this edition.", "edition_id")
        version = self.config.versions.get(_version_key(edition_id, version_number))
        if version is None:
            return _err("UNKNOWN_VERSION",
                        f"Edition {edition_id} has no version {version_number}.", "version_number")
        return self._version_payload(version)

    @tool
    def list_stock_position_versions(
        self,
        edition_id: Optional[str] = None,
        status: Optional[VersionStatus] = None,
    ) -> dict:
        """Lists stock position versions newest first so the buyer or counter can cite the right number.

        Args:
            edition_id: Filter to one edition; omit to list versions across all editions.
            status: Filter to CURRENT or SUPERSEDED.

        Returns:
            A versions list (newest first) and total, each row carrying version_number, edition_id, isbn13,
            issued_at, per-variant lines, supersedes_version_number and status. Empty when nothing matches.
        """
        for name, value in (("edition_id", edition_id), ("status", status)):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_REQUEST", f"{name} must be a string when supplied.", name)
        if status is not None and status not in ("CURRENT", "SUPERSEDED"):
            return _err("INVALID_REQUEST", "status must be CURRENT or SUPERSEDED.", "status")
        rows = [
            v for v in self.config.versions.values()
            if (edition_id is None or v.edition_id == edition_id)
            and (status is None or v.status == status)
        ]
        rows.sort(key=lambda v: (v.edition_id, v.version_number), reverse=True)
        return {"versions": [self._version_payload(v) for v in rows], "total": len(rows)}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Checks domain invariants Seed and Advance could break: workbook keying and reserved floors."""
    holds = after.get("holds") or {}
    lines = after.get("stock_lines") or {}
    reserved: Dict[str, int] = {}
    for hold in holds.values():
        if not isinstance(hold, dict) or hold.get("status") != "ACTIVE":
            continue
        key = f"{hold.get('edition_id')}::{hold.get('variant_code')}"
        reserved[key] = reserved.get(key, 0) + int(hold.get("quantity") or 0)
    for key, line in lines.items():
        if not isinstance(line, dict):
            continue
        edition_id = line.get("edition_id")
        variant_code = line.get("variant_code")
        if f"{edition_id}::{variant_code}" != key:
            raise ValueError(
                f"stock_lines[{key}] must be keyed by edition_id::variant_code; "
                f"it holds {edition_id} / {variant_code}."
            )
        if variant_code not in VARIANT_CODES:
            raise ValueError(
                f"stock_lines[{key}].variant_code must be one of {', '.join(VARIANT_CODES)}; "
                f"use one of those values instead of {variant_code}."
            )
        on_hand = int(line.get("on_hand") or 0)
        held = int(line.get("reserved") or 0)
        if on_hand < 0 or held < 0:
            raise ValueError(
                f"stock_lines[{key}] must keep on_hand and reserved non-negative; "
                f"on_hand {on_hand} and reserved {held} would be stored."
            )
        if held != reserved.get(key, 0):
            raise ValueError(
                f"stock_lines[{key}].reserved is {held} but the ACTIVE holds sum to "
                f"{reserved.get(key, 0)}; set reserved to {reserved.get(key, 0)}."
            )
        if held > on_hand:
            raise ValueError(
                f"stock_lines[{key}] would hold {held} reserved against {on_hand} on hand; "
                "reserved may never exceed on_hand."
            )
    for key, hold in holds.items():
        if not isinstance(hold, dict):
            continue
        if hold.get("hold_reference") != key:
            raise ValueError(
                f"holds[{key}] must be keyed by its hold_reference; it holds "
                f"{hold.get('hold_reference')}."
            )
        if hold.get("variant_code") not in VARIANT_CODES:
            raise ValueError(
                f"holds[{key}].variant_code must be one of {', '.join(VARIANT_CODES)}; "
                f"use one of those values instead of {hold.get('variant_code')}."
            )
        if int(hold.get("quantity") or 0) < 1:
            raise ValueError(
                f"holds[{key}].quantity must be at least 1 whole copy; it holds "
                f"{hold.get('quantity')}."
            )
    for key, posting in (after.get("receipt_postings") or {}).items():
        if not isinstance(posting, dict):
            continue
        if posting.get("posting_id") != key:
            raise ValueError(
                f"receipt_postings[{key}] must be keyed by its posting_id; it holds "
                f"{posting.get('posting_id')}."
            )
        if posting.get("line_status") not in RECEIPT_LINE_STATUSES:
            raise ValueError(
                f"receipt_postings[{key}].line_status must be one of "
                f"{', '.join(RECEIPT_LINE_STATUSES)}; use one of those values instead of "
                f"{posting.get('line_status')}."
            )
    for key, movement in (after.get("movements") or {}).items():
        if not isinstance(movement, dict):
            continue
        if movement.get("movement_id") != key:
            raise ValueError(
                f"movements[{key}] must be keyed by its movement_id; it holds "
                f"{movement.get('movement_id')}."
            )
        if movement.get("movement_type") not in MOVEMENT_TYPES:
            raise ValueError(
                f"movements[{key}].movement_type must be one of {', '.join(MOVEMENT_TYPES)}; "
                f"use one of those values instead of {movement.get('movement_type')}."
            )
        reason_code = movement.get("reason_code")
        if reason_code is not None and reason_code not in ADJUSTMENT_REASON_CODES:
            raise ValueError(
                f"movements[{key}].reason_code must be one of "
                f"{', '.join(ADJUSTMENT_REASON_CODES)}; use one of those values instead of "
                f"{reason_code}."
            )


TOOL_CLASS = StockRoom
