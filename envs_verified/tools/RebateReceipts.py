"""RebateReceipts - Cedar Rapids dock receiving-inspection desk.

Read-only receiving evidence for Halbrook Components' NRB-2026-Q2 vendor rebate
program (vendor code NEG, USD). Inspections are immutable source facts; the raw
posting ledger keeps superseded postings visible so the double posting of
RCV-90022 is reconciled rather than netted away.
"""

from datetime import date
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


VendorCode = Literal["NEG", "NEG-F", "HLX"]
DispositionCode = Literal[
    "accepted_to_stock",
    "returned_to_vendor",
    "rejected_damaged",
    "rejected_nonconforming",
]

VENDOR_CODES = ("NEG", "NEG-F", "HLX")


class Disposition(BaseModel):
    """One warehouse usage decision line on a dock inspection."""

    code: DispositionCode = Field(description="Usage decision code.")
    qty: int = Field(ge=0, description="Whole units carrying this usage decision.")


class ReceiptInspection(BaseModel):
    """The dock's inspection document for one received delivery."""

    receipt_id: str = Field(description="Globally unique receipt key, e.g. RCV-90022.")
    po_line: str = Field(description="Purchase-order line delivered against, e.g. POL-4471-02.")
    vendor_code: VendorCode = Field(description="Vendor code: NEG, NEG-F or HLX.")
    sku: str = Field(description="Received item SKU.")
    inspected_on: str = Field(description="America/Chicago inspection date, YYYY-MM-DD.")
    inspected_at: str = Field(description="ISO-8601 UTC instant the inspection closed.")
    accepted_qty: int = Field(ge=0, description="Units accepted, excluding returned and rejected units.")
    returned_qty: int = Field(ge=0, description="Units returned to the vendor.")
    rejected_qty: int = Field(ge=0, description="Units rejected at inspection (damaged or nonconforming).")
    duplicate_posting: bool = Field(description="True when the receipt carries more than one posting.")
    posting_seq: int = Field(ge=1, description="Governing (highest) posting sequence on the ledger.")
    dispositions: List[Disposition] = Field(description="Usage decision breakdown for this receipt.")
    record_status: Literal["posted"] = Field(default="posted", description="Fixed posted status.")


class ReceiptPosting(BaseModel):
    """One raw dock posting attempt, including superseded attempts."""

    receipt_id: str = Field(description="Receipt this posting belongs to.")
    posting_seq: int = Field(ge=1, description="1-based posting attempt number.")
    posted_qty_accepted: int = Field(ge=0, description="Units accepted as posted by this attempt.")
    posted_qty_rejected: int = Field(ge=0, description="Units rejected as posted by this attempt.")
    posted_at: str = Field(description="ISO-8601 UTC instant of the posting.")
    posted_by: str = Field(description="Dock clerk who made the posting.")
    superseded_by_seq: Optional[int] = Field(default=None, description="Sequence that supersedes this posting, if any.")
    superseded_reason: Optional[str] = Field(default=None, description="Reason text for the supersession, if any.")


class LineReceivingSummary(BaseModel):
    """Derived per-PO-line rollup of receiving evidence (computed at read time)."""

    po_line: str = Field(description="Purchase-order line echoed from the request.")
    vendor_code: Optional[VendorCode] = Field(default=None, description="Vendor of the line's receipts, or null.")
    receipt_ids: List[str] = Field(description="Receipts on the line, inspected_on then receipt_id order.")
    accepted_qty: int = Field(ge=0, description="Sum of effective accepted units on the line.")
    returned_qty: int = Field(ge=0, description="Sum of returned units on the line.")
    rejected_qty: int = Field(ge=0, description="Sum of rejected units on the line.")
    duplicate_posting: bool = Field(description="True when any receipt on the line has more than one posting.")
    posting_seqs: List[int] = Field(description="Distinct governing posting sequences, ascending.")
    last_inspected_on: Optional[str] = Field(default=None, description="Latest inspection date on the line, or null.")
    receipt_status: Literal["receipts_on_file", "no_receipt_on_file"] = Field(
        description="receipts_on_file when at least one receipt exists, else no_receipt_on_file."
    )


_RECEIPT_SPECS: List[dict] = [
    {
        "receipt_id": "RCV-90021",
        "po_line": "POL-4471-01",
        "vendor_code": "NEG",
        "sku": "NEG-BRG-220",
        "inspected_on": "2026-04-14",
        "inspected_at": "2026-04-14T15:20:00Z",
        "accepted_qty": 400,
        "returned_qty": 0,
        "rejected_qty": 0,
        "dispositions": [{"code": "accepted_to_stock", "qty": 400}],
    },
    {
        "receipt_id": "RCV-90034",
        "po_line": "POL-4471-01",
        "vendor_code": "NEG",
        "sku": "NEG-BRG-220",
        "inspected_on": "2026-05-06",
        "inspected_at": "2026-05-06T16:10:00Z",
        "accepted_qty": 185,
        "returned_qty": 15,
        "rejected_qty": 0,
        "dispositions": [
            {"code": "accepted_to_stock", "qty": 185},
            {"code": "returned_to_vendor", "qty": 15},
        ],
    },
    {
        "receipt_id": "RCV-90022",
        "po_line": "POL-4471-02",
        "vendor_code": "NEG",
        "sku": "NEG-BRG-220",
        "inspected_on": "2026-04-22",
        "inspected_at": "2026-04-22T16:05:00Z",
        "accepted_qty": 200,
        "returned_qty": 0,
        "rejected_qty": 0,
        "dispositions": [{"code": "accepted_to_stock", "qty": 200}],
    },
    {
        "receipt_id": "RCV-90025",
        "po_line": "POL-4471-03",
        "vendor_code": "NEG",
        "sku": "NEG-SLT-118",
        "inspected_on": "2026-04-29",
        "inspected_at": "2026-04-29T17:30:00Z",
        "accepted_qty": 1010,
        "returned_qty": 0,
        "rejected_qty": 190,
        "dispositions": [
            {"code": "accepted_to_stock", "qty": 1010},
            {"code": "rejected_damaged", "qty": 190},
        ],
    },
    {
        "receipt_id": "RCV-90043",
        "po_line": "POL-4488-02",
        "vendor_code": "NEG",
        "sku": "NEG-SLT-118",
        "inspected_on": "2026-05-19",
        "inspected_at": "2026-05-19T15:45:00Z",
        "accepted_qty": 690,
        "returned_qty": 0,
        "rejected_qty": 0,
        "dispositions": [{"code": "accepted_to_stock", "qty": 690}],
    },
    {
        "receipt_id": "RCV-91010",
        "po_line": "POL-NF-4471-01",
        "vendor_code": "NEG-F",
        "sku": "NF-WSH-010",
        "inspected_on": "2026-04-16",
        "inspected_at": "2026-04-16T14:50:00Z",
        "accepted_qty": 5000,
        "returned_qty": 0,
        "rejected_qty": 0,
        "dispositions": [{"code": "accepted_to_stock", "qty": 5000}],
    },
    {
        "receipt_id": "RCV-91011",
        "po_line": "POL-NF-4488-02",
        "vendor_code": "NEG-F",
        "sku": "NF-BLT-044",
        "inspected_on": "2026-05-21",
        "inspected_at": "2026-05-21T16:35:00Z",
        "accepted_qty": 8800,
        "returned_qty": 200,
        "rejected_qty": 0,
        "dispositions": [
            {"code": "accepted_to_stock", "qty": 8800},
            {"code": "returned_to_vendor", "qty": 200},
        ],
    },
    {
        "receipt_id": "RCV-92007",
        "po_line": "POL-HX-2201-02",
        "vendor_code": "HLX",
        "sku": "HX-GSK-077",
        "inspected_on": "2026-05-07",
        "inspected_at": "2026-05-07T15:15:00Z",
        "accepted_qty": 960,
        "returned_qty": 0,
        "rejected_qty": 40,
        "dispositions": [
            {"code": "accepted_to_stock", "qty": 960},
            {"code": "rejected_nonconforming", "qty": 40},
        ],
    },
]

_POSTING_SPECS: Dict[str, List[dict]] = {
    "RCV-90021": [
        {
            "posting_seq": 1,
            "posted_qty_accepted": 400,
            "posted_qty_rejected": 0,
            "posted_at": "2026-04-14T15:20:00Z",
            "posted_by": "T. Alvarez",
            "superseded_by_seq": None,
            "superseded_reason": None,
        }
    ],
    "RCV-90034": [
        {
            "posting_seq": 1,
            "posted_qty_accepted": 185,
            "posted_qty_rejected": 0,
            "posted_at": "2026-05-06T16:10:00Z",
            "posted_by": "R. Whitaker",
            "superseded_by_seq": None,
            "superseded_reason": None,
        }
    ],
    "RCV-90022": [
        {
            "posting_seq": 1,
            "posted_qty_accepted": 200,
            "posted_qty_rejected": 0,
            "posted_at": "2026-04-22T16:05:00Z",
            "posted_by": "T. Alvarez",
            "superseded_by_seq": 2,
            "superseded_reason": "duplicate posting, superseded by seq 2",
        },
        {
            "posting_seq": 2,
            "posted_qty_accepted": 200,
            "posted_qty_rejected": 0,
            "posted_at": "2026-04-22T18:40:00Z",
            "posted_by": "T. Alvarez",
            "superseded_by_seq": None,
            "superseded_reason": None,
        },
    ],
    "RCV-90025": [
        {
            "posting_seq": 1,
            "posted_qty_accepted": 1010,
            "posted_qty_rejected": 190,
            "posted_at": "2026-04-29T17:30:00Z",
            "posted_by": "D. Osei",
            "superseded_by_seq": None,
            "superseded_reason": None,
        }
    ],
    "RCV-90043": [
        {
            "posting_seq": 1,
            "posted_qty_accepted": 690,
            "posted_qty_rejected": 0,
            "posted_at": "2026-05-19T15:45:00Z",
            "posted_by": "R. Whitaker",
            "superseded_by_seq": None,
            "superseded_reason": None,
        }
    ],
    "RCV-91010": [
        {
            "posting_seq": 1,
            "posted_qty_accepted": 5000,
            "posted_qty_rejected": 0,
            "posted_at": "2026-04-16T14:50:00Z",
            "posted_by": "K. Blevins",
            "superseded_by_seq": None,
            "superseded_reason": None,
        }
    ],
    "RCV-91011": [
        {
            "posting_seq": 1,
            "posted_qty_accepted": 8800,
            "posted_qty_rejected": 0,
            "posted_at": "2026-05-21T16:35:00Z",
            "posted_by": "K. Blevins",
            "superseded_by_seq": None,
            "superseded_reason": None,
        }
    ],
    "RCV-92007": [
        {
            "posting_seq": 1,
            "posted_qty_accepted": 960,
            "posted_qty_rejected": 40,
            "posted_at": "2026-05-07T15:15:00Z",
            "posted_by": "D. Osei",
            "superseded_by_seq": None,
            "superseded_reason": None,
        }
    ],
}


def _build_opening():
    """Build fresh opening fixtures: (receipts, postings)."""
    postings: Dict[str, List[ReceiptPosting]] = {}
    for receipt_id, rows in _POSTING_SPECS.items():
        postings[receipt_id] = [
            ReceiptPosting(receipt_id=receipt_id, **row) for row in rows
        ]
    receipts: Dict[str, ReceiptInspection] = {}
    for spec in _RECEIPT_SPECS:
        ledger = postings[spec["receipt_id"]]
        receipts[spec["receipt_id"]] = ReceiptInspection(
            **spec,
            duplicate_posting=len(ledger) > 1,
            posting_seq=max(row.posting_seq for row in ledger),
            record_status="posted",
        )
    return receipts, postings


class MainModel(BaseModel):
    """Complete RebateReceipts state: the opening dock evidence world."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Opening clock instant, Mon 2026-07-20 09:00 America/Chicago.",
    )
    receipts: Dict[str, ReceiptInspection] = Field(
        default_factory=lambda: _build_opening()[0],
        description="Receipt inspections keyed by globally unique receipt_id.",
    )
    postings: Dict[str, List[ReceiptPosting]] = Field(
        default_factory=lambda: _build_opening()[1],
        description="Raw posting ledger keyed by receipt_id, ascending posting_seq.",
    )


AUTHORING_POLICY = {
    "seed": ["/receipts", "/postings"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {"/receipts": {"key": "receipt_id"}},
}


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"success": False, "error": err}


def _governing_posting(ledger: List[ReceiptPosting]) -> Optional[ReceiptPosting]:
    if not ledger:
        return None
    return max(ledger, key=lambda posting: posting.posting_seq)


def _parse_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a valid YYYY-MM-DD calendar date; got {value!r}.")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must use zero-padded YYYY-MM-DD form; got {value!r}.")
    return parsed


def _check_paging(limit: int, offset: int) -> Optional[dict]:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
        return _error("invalid_argument", "limit must be an integer between 1 and 200.", "limit")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return _error("invalid_argument", "offset must be an integer greater than or equal to 0.", "offset")
    return None


def _check_vendor(vendor_code) -> Optional[dict]:
    if vendor_code is None:
        return None
    if not isinstance(vendor_code, str) or vendor_code not in VENDOR_CODES:
        return _error("invalid_argument", "vendor_code must be one of NEG, NEG-F or HLX.", "vendor_code")
    return None


def _sorted_inspections(receipts: Dict[str, ReceiptInspection]) -> List[ReceiptInspection]:
    return sorted(receipts.values(), key=lambda rec: (rec.inspected_on, rec.receipt_id))


def _handoff_row(rec: ReceiptInspection) -> dict:
    return {
        "receipt_id": rec.receipt_id,
        "po_line": rec.po_line,
        "vendor_code": rec.vendor_code,
        "sku": rec.sku,
        "accepted_qty": rec.accepted_qty,
        "returned_qty": rec.returned_qty,
        "rejected_qty": rec.rejected_qty,
        "duplicate_posting": rec.duplicate_posting,
        "posting_seq": rec.posting_seq,
        "inspected_on": rec.inspected_on,
    }


def _page(items: List[dict], limit: int, offset: int) -> dict:
    total = len(items)
    window = items[offset: offset + limit]
    return {
        "items": window,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(window) < total,
        "match_status": "matched" if window else "no_match",
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants that Seed/Advance must not break."""
    prior = MainModel(**before) if before else None
    state = MainModel(**after)

    if mode == "advance":
        if prior is not None and (
            prior.receipts != state.receipts or prior.postings != state.postings
        ):
            raise ValueError(
                "Advance may not alter receipts or postings: dock inspection evidence is immutable "
                "source fact; only a Seed fixture may establish a new receipt with its own posting ledger."
            )
        return

    for receipt_id, rec in state.receipts.items():
        if receipt_id != rec.receipt_id:
            raise ValueError(
                f"receipts[{receipt_id!r}] is keyed under {receipt_id!r} but its receipt_id is "
                f"{rec.receipt_id!r}; key every inspection by its own receipt_id."
            )
        ledger = state.postings.get(receipt_id) or []
        if not ledger:
            raise ValueError(
                f"receipt {receipt_id}: field 'postings' has no ledger rows; every inspection needs at "
                "least one posting with posting_seq 1 that supplies its effective accepted quantity."
            )
        seqs = [posting.posting_seq for posting in ledger]
        if seqs != sorted(seqs) or len(set(seqs)) != len(seqs):
            raise ValueError(
                f"receipt {receipt_id}: field 'posting_seq' values {seqs} must be unique and ascending, "
                "for example [1] or [1, 2]."
            )
        governing = _governing_posting(ledger)
        if rec.posting_seq != governing.posting_seq:
            raise ValueError(
                f"receipt {receipt_id}: field 'posting_seq' is {rec.posting_seq} but the governing "
                f"(highest) ledger posting is {governing.posting_seq}; set posting_seq to the highest "
                "ledger sequence."
            )
        if rec.duplicate_posting != (len(ledger) > 1):
            raise ValueError(
                f"receipt {receipt_id}: field 'duplicate_posting' is {rec.duplicate_posting} but the "
                f"ledger holds {len(ledger)} posting(s); it must be true only when more than one posting exists."
            )
        if governing.posted_qty_accepted != rec.accepted_qty:
            raise ValueError(
                f"receipt {receipt_id}: field 'accepted_qty' is {rec.accepted_qty} but governing posting "
                f"seq {governing.posting_seq} posted {governing.posted_qty_accepted}; effective accepted "
                "quantity must come from the highest posting sequence."
            )
        if governing.posted_qty_rejected != rec.rejected_qty:
            raise ValueError(
                f"receipt {receipt_id}: field 'rejected_qty' is {rec.rejected_qty} but governing posting "
                f"seq {governing.posting_seq} posted {governing.posted_qty_rejected} rejected; effective "
                "rejected quantity must come from the highest posting sequence."
            )
        for posting in ledger:
            if posting.receipt_id != receipt_id:
                raise ValueError(
                    f"receipt {receipt_id}: posting seq {posting.posting_seq} names receipt_id "
                    f"{posting.receipt_id!r}; every ledger row must name its own receipt."
                )
            if posting.posting_seq == governing.posting_seq:
                if posting.superseded_by_seq is not None:
                    raise ValueError(
                        f"receipt {receipt_id}: governing posting seq {posting.posting_seq} must have "
                        "superseded_by_seq null, because it is still effective."
                    )
            elif posting.superseded_by_seq != governing.posting_seq:
                raise ValueError(
                    f"receipt {receipt_id}: posting seq {posting.posting_seq} has superseded_by_seq "
                    f"{posting.superseded_by_seq!r}; a non-governing posting must be superseded by "
                    f"{governing.posting_seq} and stay listed."
                )
        accepted_from_disposition = sum(
            item.qty for item in rec.dispositions if item.code == "accepted_to_stock"
        )
        returned_from_disposition = sum(
            item.qty for item in rec.dispositions if item.code == "returned_to_vendor"
        )
        rejected_from_disposition = sum(
            item.qty
            for item in rec.dispositions
            if item.code in ("rejected_damaged", "rejected_nonconforming")
        )
        if accepted_from_disposition != rec.accepted_qty:
            raise ValueError(
                f"receipt {receipt_id}: field 'dispositions' accepted_to_stock sums to "
                f"{accepted_from_disposition} but accepted_qty is {rec.accepted_qty}; they must match."
            )
        if returned_from_disposition != rec.returned_qty:
            raise ValueError(
                f"receipt {receipt_id}: field 'dispositions' returned_to_vendor sums to "
                f"{returned_from_disposition} but returned_qty is {rec.returned_qty}; they must match."
            )
        if rejected_from_disposition != rec.rejected_qty:
            raise ValueError(
                f"receipt {receipt_id}: field 'dispositions' rejected_* sums to "
                f"{rejected_from_disposition} but rejected_qty is {rec.rejected_qty}; they must match."
            )

    for receipt_id in state.postings:
        if receipt_id not in state.receipts:
            raise ValueError(
                f"postings[{receipt_id!r}] has a ledger but no matching inspection; add the "
                "ReceiptInspection for that receipt_id or remove the orphan ledger."
            )


class RebateReceipts:
    """Cedar Rapids dock receiving-inspection desk (read-only evidence)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _ledger(self, receipt_id: str) -> List[ReceiptPosting]:
        return self.config.postings.get(receipt_id) or []

    @tool
    def get_receipt_inspection(self, receipt_id: str) -> dict:
        """Read one dock inspection document by its globally unique receipt ID.

        Returns the accepted, returned and rejected whole-unit buckets, the usage-decision
        breakdown, the duplicate-posting flag and the governing posting sequence that supplies
        the effective accepted quantity. Receipt IDs are the only safe key; invoice numbers are
        per-vendor and are never accepted. Reads nothing else and changes nothing.

        Args:
            receipt_id: Globally unique receipt identifier such as RCV-90022 or RCV-91011, taken
                from list_receipt_inspections, list_receiving_exceptions or
                get_line_receiving_summary. NEG receipts are RCV-900xx, NEG-F RCV-910xx and
                HLX RCV-920xx.

        Returns:
            The receipt_inspection object with receipt_id, po_line, vendor_code, sku, inspected_on,
            inspected_at, accepted_qty, returned_qty, rejected_qty, duplicate_posting, posting_seq,
            dispositions and record_status; or a refusal envelope with error.code receipt_not_found
            or missing_parameter.
        """
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return _error(
                "missing_parameter",
                "receipt_id is required; supply a globally unique receipt ID such as RCV-90022.",
                "receipt_id",
            )
        record = self.config.receipts.get(receipt_id)
        if record is None:
            return _error(
                "receipt_not_found",
                f"No receipt inspection exists for receipt_id {receipt_id!r}.",
                "receipt_id",
            )
        return {"success": True, "receipt_inspection": record.model_dump()}

    @tool
    def list_receipt_inspections(
        self,
        vendor_code: Optional[Literal["NEG", "NEG-F", "HLX"]] = None,
        po_line: Optional[str] = None,
        inspected_from: Optional[str] = None,
        inspected_to: Optional[str] = None,
        has_duplicate_posting: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List dock inspections, one row per receipt, and emit the RebateGrid handoff rows.

        Rows are sorted by inspected_on then receipt_id and carry the flat per-receipt payload the
        reconciliation sheet consumes (accepted_qty, returned_qty, rejected_qty, duplicate_posting,
        posting_seq, inspected_on). All filters are ANDed. A line with two receipts yields two
        rows; an empty result is a success with match_status no_match.

        Args:
            vendor_code: Exact vendor filter, one of NEG (Negley Industrial Supply), NEG-F
                (Negley Fasteners) or HLX; omit for every vendor.
            po_line: Exact PO line such as POL-4471-01, taken from the purchase-order book; omit
                for every line.
            inspected_from: Inclusive lower bound on inspected_on as YYYY-MM-DD, e.g. 2026-04-01.
            inspected_to: Inclusive upper bound on inspected_on as YYYY-MM-DD, e.g. 2026-06-30.
            has_duplicate_posting: True for receipts posted more than once (RCV-90022), false for
                single-posting receipts; omit for both.
            limit: Maximum rows returned, 1-200; defaults to 50.
            offset: Rows to skip before the page, 0 or more; defaults to 0.

        Returns:
            An items list of handoff rows plus total, limit, offset, has_more and match_status; or
            a refusal envelope with error.code invalid_argument or invalid_date_range.
        """
        bad_vendor = _check_vendor(vendor_code)
        if bad_vendor is not None:
            return bad_vendor
        if po_line is not None and not isinstance(po_line, str):
            return _error("invalid_argument", "po_line must be a PO line identifier string.", "po_line")
        if has_duplicate_posting is not None and not isinstance(has_duplicate_posting, bool):
            return _error(
                "invalid_argument",
                "has_duplicate_posting must be true or false when supplied.",
                "has_duplicate_posting",
            )
        bad_paging = _check_paging(limit, offset)
        if bad_paging is not None:
            return bad_paging

        from_date: Optional[date] = None
        to_date: Optional[date] = None
        if inspected_from is not None:
            try:
                from_date = _parse_date(inspected_from, "inspected_from")
            except ValueError as exc:
                return _error("invalid_argument", str(exc), "inspected_from")
        if inspected_to is not None:
            try:
                to_date = _parse_date(inspected_to, "inspected_to")
            except ValueError as exc:
                return _error("invalid_argument", str(exc), "inspected_to")
        if from_date is not None and to_date is not None and from_date > to_date:
            return _error(
                "invalid_date_range",
                f"inspected_from {inspected_from} is after inspected_to {inspected_to}; "
                "supply an ascending or equal inclusive range.",
                "inspected_from",
            )

        rows: List[dict] = []
        for record in _sorted_inspections(self.config.receipts):
            if vendor_code is not None and record.vendor_code != vendor_code:
                continue
            if po_line is not None and record.po_line != po_line:
                continue
            record_date = date.fromisoformat(record.inspected_on)
            if from_date is not None and record_date < from_date:
                continue
            if to_date is not None and record_date > to_date:
                continue
            if has_duplicate_posting is not None and record.duplicate_posting != has_duplicate_posting:
                continue
            rows.append(_handoff_row(record))

        return {"success": True, **_page(rows, limit, offset)}

    @tool
    def get_posting_ledger(self, receipt_id: str) -> dict:
        """Read the raw posting ledger behind one receipt so a double posting is reconciled, not netted.

        Returns every posting of the receipt in ascending posting_seq order, including superseded
        attempts with their superseded_by_seq and superseded_reason, plus the governing posting
        sequence and the difference between raw posted and effective accepted quantity. The ledger
        is append-and-supersede evidence that this desk never writes, so re-reads stay identical.

        Args:
            receipt_id: Globally unique receipt identifier whose ledger is wanted, e.g. RCV-90022
                (raw 400 accepted across two postings, effective 200), taken from
                list_receipt_inspections or get_line_receiving_summary.

        Returns:
            The ledger object with governing_posting_seq, duplicate_posting, posting_count,
            raw_posted_accepted_qty, raw_posted_rejected_qty, effective_accepted_qty,
            effective_rejected_qty and a postings list; or a refusal envelope with error.code
            receipt_not_found or missing_parameter.
        """
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return _error(
                "missing_parameter",
                "receipt_id is required; supply a globally unique receipt ID such as RCV-90022.",
                "receipt_id",
            )
        record = self.config.receipts.get(receipt_id)
        if record is None:
            return _error(
                "receipt_not_found",
                f"No receipt inspection exists for receipt_id {receipt_id!r}.",
                "receipt_id",
            )
        ledger = sorted(self._ledger(receipt_id), key=lambda posting: posting.posting_seq)
        governing = _governing_posting(ledger)
        return {
            "success": True,
            "receipt_id": record.receipt_id,
            "po_line": record.po_line,
            "vendor_code": record.vendor_code,
            "governing_posting_seq": record.posting_seq,
            "duplicate_posting": record.duplicate_posting,
            "posting_count": len(ledger),
            "raw_posted_accepted_qty": sum(posting.posted_qty_accepted for posting in ledger),
            "raw_posted_rejected_qty": sum(posting.posted_qty_rejected for posting in ledger),
            "effective_accepted_qty": governing.posted_qty_accepted,
            "effective_rejected_qty": governing.posted_qty_rejected,
            "postings": [posting.model_dump() for posting in ledger],
        }

    @tool
    def get_line_receiving_summary(self, po_lines: List[str]) -> dict:
        """Roll receiving evidence up to the PO lines the analyst selected, one row per line.

        Each line is derived from the current receipts and posting ledger: receipt IDs, the plain
        sums of the effective accepted, returned and rejected buckets, any duplicate posting, the
        governing posting sequences and the latest inspection date. A line with no inspection is a
        normal success row with receipt_status no_receipt_on_file, empty receipt_ids and zero
        quantities, so a zero on the worksheet is traceable to absence of a receipt.

        Args:
            po_lines: Between 1 and 50 distinct PO line identifiers taken from the purchase-order
                book, e.g. ["POL-4471-01", "POL-4471-03", "POL-4515-01"]; duplicates collapse to
                the first occurrence and an unknown line is reported as no_receipt_on_file.

        Returns:
            A lines list in request order, each with po_line, vendor_code, receipt_ids,
            accepted_qty, returned_qty, rejected_qty, duplicate_posting, posting_seqs,
            last_inspected_on and receipt_status; or a refusal envelope with error.code
            invalid_argument.
        """
        if not isinstance(po_lines, list):
            return _error(
                "invalid_argument",
                "po_lines must be an array of PO line identifier strings, for example [\"POL-4471-01\"].",
                "po_lines",
            )
        ordered: List[str] = []
        seen = set()
        for value in po_lines:
            if not isinstance(value, str) or not value.strip():
                return _error(
                    "invalid_argument",
                    "po_lines must contain only non-blank PO line identifier strings.",
                    "po_lines",
                )
            if value in seen:
                continue
            seen.add(value)
            ordered.append(value)
        if len(ordered) < 1 or len(ordered) > 50:
            return _error(
                "invalid_argument",
                "po_lines must contain between 1 and 50 distinct PO line identifiers.",
                "po_lines",
            )

        lines: List[dict] = []
        for po_line in ordered:
            members = [
                record
                for record in _sorted_inspections(self.config.receipts)
                if record.po_line == po_line
            ]
            if not members:
                summary = LineReceivingSummary(
                    po_line=po_line,
                    vendor_code=None,
                    receipt_ids=[],
                    accepted_qty=0,
                    returned_qty=0,
                    rejected_qty=0,
                    duplicate_posting=False,
                    posting_seqs=[],
                    last_inspected_on=None,
                    receipt_status="no_receipt_on_file",
                )
                lines.append(summary.model_dump())
                continue
            summary = LineReceivingSummary(
                po_line=po_line,
                vendor_code=members[0].vendor_code,
                receipt_ids=[record.receipt_id for record in members],
                accepted_qty=sum(record.accepted_qty for record in members),
                returned_qty=sum(record.returned_qty for record in members),
                rejected_qty=sum(record.rejected_qty for record in members),
                duplicate_posting=any(record.duplicate_posting for record in members),
                posting_seqs=sorted({record.posting_seq for record in members}),
                last_inspected_on=max(record.inspected_on for record in members),
                receipt_status="receipts_on_file",
            )
            lines.append(summary.model_dump())

        return {"success": True, "lines": lines}

    @tool
    def list_receiving_exceptions(
        self,
        vendor_code: Optional[Literal["NEG", "NEG-F", "HLX"]] = None,
        po_line: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the receipts whose quantities need reconciling: duplicates, returns and rejections.

        A receipt appears when it carries a duplicate posting, returned units or rejected units.
        Each row names its exception_types and compares the effective accepted quantity with the
        raw posted total, which is how the 400-versus-200 duplicate on RCV-90022 becomes visible.
        Vendor and PO line filters are ANDed. This computes no eligible quantity, tier or rebate.

        Args:
            vendor_code: Exact vendor filter, one of NEG, NEG-F or HLX; omit to see all three
                vendors and so prove the decoy receipts are untouched and out of scope.
            po_line: Exact PO line such as POL-4471-03, taken from the purchase-order book.
            limit: Maximum rows returned, 1-200; defaults to 50.
            offset: Rows to skip before the page, 0 or more; defaults to 0.

        Returns:
            An items list of exception rows with exception_types, accepted_qty, returned_qty,
            rejected_qty, duplicate_posting, posting_seq, effective_accepted_qty,
            raw_posted_accepted_qty and inspected_on, plus total, limit, offset, has_more and
            match_status; or a refusal envelope with error.code invalid_argument.
        """
        bad_vendor = _check_vendor(vendor_code)
        if bad_vendor is not None:
            return bad_vendor
        if po_line is not None and not isinstance(po_line, str):
            return _error("invalid_argument", "po_line must be a PO line identifier string.", "po_line")
        bad_paging = _check_paging(limit, offset)
        if bad_paging is not None:
            return bad_paging

        rows: List[dict] = []
        for record in _sorted_inspections(self.config.receipts):
            if vendor_code is not None and record.vendor_code != vendor_code:
                continue
            if po_line is not None and record.po_line != po_line:
                continue
            exception_types: List[str] = []
            if record.duplicate_posting:
                exception_types.append("duplicate_posting")
            if record.returned_qty > 0:
                exception_types.append("returned_units")
            if record.rejected_qty > 0:
                exception_types.append("rejected_units")
            if not exception_types:
                continue
            ledger = self._ledger(record.receipt_id)
            rows.append(
                {
                    "receipt_id": record.receipt_id,
                    "po_line": record.po_line,
                    "vendor_code": record.vendor_code,
                    "exception_types": exception_types,
                    "accepted_qty": record.accepted_qty,
                    "returned_qty": record.returned_qty,
                    "rejected_qty": record.rejected_qty,
                    "duplicate_posting": record.duplicate_posting,
                    "posting_seq": record.posting_seq,
                    "effective_accepted_qty": record.accepted_qty,
                    "raw_posted_accepted_qty": sum(posting.posted_qty_accepted for posting in ledger),
                    "inspected_on": record.inspected_on,
                }
            )

        return {"success": True, **_page(rows, limit, offset)}


DATABASE_SCHEMA = [
    Disposition,
    ReceiptInspection,
    ReceiptPosting,
    LineReceivingSummary,
    MainModel,
]

TOOL_CLASS = RebateReceipts
