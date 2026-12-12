"""ReceiptDrawer — receipt and delivery-note file for the AccountsOffice July 2026 close."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- catalogs

DOCUMENT_TYPES = ["DELIVERY_NOTE", "PACKING_SLIP", "RECEIPT", "BILL_OF_LADING"]
UNITS_OF_MEASURE = ["EA", "CS", "BX", "PK", "KG", "LB", "M"]
CONDITION_CODES = ["GOOD", "SHORT", "DAMAGED", "OVER", "SUBSTITUTED", "RETURNED"]
VOID_REASON_CODES = ["MISFILED", "DUPLICATE_SCAN", "SUPERSEDED", "ILLEGIBLE", "WRONG_BILL"]
CORRECTION_REASON_CODES = ["RECOUNT", "MISREAD_SCAN", "WRONG_LINE", "WRONG_UNIT", "DAMAGE_FOUND"]
REPLACEMENT_REASON_CODES = ["ILLEGIBLE", "MISREAD_SCAN", "INCOMPLETE_SCAN"]
CONTENT_TYPES = ["application/pdf", "image/jpeg", "image/png", "image/tiff"]
EVENT_TYPES = [
    "SCAN_REGISTERED",
    "INDEXED_TO_BILL",
    "FILED",
    "INDEX_CORRECTED",
    "LINE_CORRECTED",
    "LINE_ADDED",
    "LINE_VOIDED",
    "FILE_REPLACED",
    "RECEIPT_VOIDED",
    "DRAFT_DISCARDED",
]
STATUSES = ["draft", "filed", "voided", "discarded"]

PACIFIC = timezone(timedelta(hours=-7))
DRAWER_TZ = "America/Los_Angeles"
ACTOR = "document_clerk"
DOWNLOAD_TTL = timedelta(minutes=15)
BASE_URI = "https://receiptdrawer.local/files"

CHECKSUM_RE = re.compile(r"^[0-9a-f]{64}$")
PERIOD_RE = re.compile(r"^(\d{4})-(\d{2})$")


# --------------------------------------------------------------------------- state models


class ReceiptFile(BaseModel):
    file_id: str = Field(description="Drawer-local file identifier, e.g. FILE-0011.")
    file_name: str = Field(description="Stored scan file name.")
    content_type: str = Field(description="Accepted content type of the scan.")
    size_bytes: int = Field(description="File size in bytes, greater than 0.")
    checksum_sha256: str = Field(description="Lowercase 64-character SHA-256 hex digest.")
    uploaded_at: str = Field(description="Drawer-clock timestamp at which the file record was created.")
    uploaded_by: str = Field(description="Clerk who uploaded the file.")
    status: Literal["current", "superseded"] = Field(
        default="current", description="current (served version) or superseded (still readable)."
    )
    supersedes_file_id: Optional[str] = Field(
        default=None, description="file_id of the version this file replaced."
    )


class ReceiptLine(BaseModel):
    line_number: int = Field(description="Drawer sequence within the receipt, starting at 1.")
    bill_line_number: int = Field(description="The supplier bill line this evidence line matches.")
    supplier_line_reference: Optional[str] = Field(default=None, description="Line reference as printed.")
    description: str = Field(description="Item description read from the scan.")
    sku: Optional[str] = Field(default=None, description="Supplier SKU or item code as printed.")
    received_quantity: float = Field(description="Decimal quantity received in unit_of_measure.")
    unit_of_measure: Literal["EA", "CS", "BX", "PK", "KG", "LB", "M"] = Field(
        description="Unit of measure of the received quantity."
    )
    stated_ordered_quantity: Optional[float] = Field(
        default=None, description="Ordered quantity as printed on the note; display only."
    )
    condition_code: Literal[
        "GOOD", "SHORT", "DAMAGED", "OVER", "SUBSTITUTED", "RETURNED"
    ] = Field(description="Condition code of the delivered goods.")
    line_notes: Optional[str] = Field(default=None, description="Short remark about this line.")
    void_reason_code: Optional[
        Literal["MISFILED", "DUPLICATE_SCAN", "SUPERSEDED", "ILLEGIBLE", "WRONG_BILL"]
    ] = Field(default=None, description="Reason code when the line is voided.")
    voided_at: Optional[str] = Field(default=None, description="Drawer-clock time of the line void.")
    void_note: Optional[str] = Field(default=None, description="Free-text note recorded with the line void.")


class Receipt(BaseModel):
    receipt_reference: str = Field(description="Drawer display ID RCPT-<year>-<4-digit sequence>.")
    sync_token: str = Field(default="0", description="Optimistic-concurrency token, integer as text.")
    status: Literal["draft", "filed", "voided", "discarded"] = Field(
        default="draft", description="Local lifecycle state."
    )
    vendor_name: Optional[str] = Field(default=None, description="Vendor name as printed.")
    supplier_account_number: Optional[str] = Field(
        default=None, description="Supplier account number as printed, when shown."
    )
    vendor_bill_number: Optional[str] = Field(default=None, description="Cross-member business key.")
    period: Optional[str] = Field(default=None, description="Calendar-month period YYYY-MM.")
    document_type: Literal["DELIVERY_NOTE", "PACKING_SLIP", "RECEIPT", "BILL_OF_LADING"] = Field(
        description="Closed catalog of the scanned document."
    )
    supplier_document_number: Optional[str] = Field(
        default=None, description="The supplier's own note number as printed."
    )
    received_date: str = Field(description="Business date the goods arrived, YYYY-MM-DD.")
    received_by: str = Field(description="Name of the person who signed for the goods.")
    filed_at: Optional[str] = Field(default=None, description="Drawer-clock time of filing.")
    page_count: int = Field(default=1, description="Number of scanned pages, at least 1.")
    notes: Optional[str] = Field(default=None, description="Clerk remark about the scan.")
    void_reason_code: Optional[
        Literal["MISFILED", "DUPLICATE_SCAN", "SUPERSEDED", "ILLEGIBLE", "WRONG_BILL"]
    ] = Field(default=None, description="Catalog code explaining withdrawal.")
    voided_at: Optional[str] = Field(default=None, description="Drawer-clock time of void or discard.")
    void_note: Optional[str] = Field(default=None, description="Free-text explanation of the void.")
    superseded_by_receipt_reference: Optional[str] = Field(
        default=None, description="Receipt reference of the filed replacement receipt."
    )
    files: List[ReceiptFile] = Field(default_factory=list, description="Scan file versions.")
    lines: List[ReceiptLine] = Field(default_factory=list, description="Indexed evidence lines.")


class ReceiptEvent(BaseModel):
    event_id: str = Field(description="Monotonic drawer event identifier, e.g. EVT-000118.")
    receipt_reference: str = Field(description="The receipt the event belongs to.")
    vendor_bill_number: Optional[str] = Field(
        default=None, description="The receipt's vendor bill number at the time of the event."
    )
    event_type: Literal[
        "SCAN_REGISTERED",
        "INDEXED_TO_BILL",
        "FILED",
        "INDEX_CORRECTED",
        "LINE_CORRECTED",
        "LINE_ADDED",
        "LINE_VOIDED",
        "FILE_REPLACED",
        "RECEIPT_VOIDED",
        "DRAFT_DISCARDED",
    ] = Field(description="Event type.")
    occurred_at: str = Field(description="Drawer-clock timestamp at which the mutation committed.")
    actor: str = Field(default=ACTOR, description="The signed-in document clerk.")
    field_name: Optional[str] = Field(default=None, description="Name of the changed field.")
    previous_value: Optional[str] = Field(default=None, description="Value before the change, as text.")
    new_value: Optional[str] = Field(default=None, description="Value after the change, as text.")
    summary: str = Field(description="One-line human description of the event.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Drawer clock.")
    receipts: Dict[str, Receipt] = Field(default_factory=dict, description="Receipts by reference.")
    events: List[ReceiptEvent] = Field(default_factory=list, description="Append-only event trail.")
    receipt_seq: int = Field(default=0, description="Last issued receipt sequence number.")
    file_seq: int = Field(default=0, description="Last issued file identifier number.")
    event_seq: int = Field(default=0, description="Last issued event identifier number")


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/receipts",
        "/events",
        "/receipt_seq",
        "/file_seq",
        "/event_seq",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/receipts/*/receipt_reference",
        "/receipts/*/files/*/file_id",
        "/receipts/*/files/*/checksum_sha256",
        "/receipts/*/files/*/size_bytes",
        "/events/*/event_id",
    ],
    "collections": {
        "/receipts": {
            "key": "receipt_reference",
            "counter": "/receipt_seq",
            "counter_pattern": r"^RCPT-\d{4}-(\d+)$",
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_pattern": r"^EVT-(\d+)$",
        },
    },
}


# --------------------------------------------------------------------------- fixtures


def _nw_lines() -> List[ReceiptLine]:
    catalog = [
        ("Copy paper, 92 bright, 10 ream case", "NW-PPR-10", "CS", 6, 6, "GOOD"),
        ("Ballpoint pens, blue, box of 12", "NW-PEN-B", "BX", 12, 12, "GOOD"),
        ("File folders, letter, box of 100", "NW-FLD-L", "BX", 8, 8, "GOOD"),
        ("Stapler, heavy duty", "NW-STP-HD", "EA", 4, 4, "GOOD"),
        ("Toner cartridge, black", "NW-TNR-BK", "EA", 5, 5, "GOOD"),
        ("Legal pads, canary, pack of 12", "NW-LPD-Y", "PK", 10, 10, "GOOD"),
        ("Thermal receipt rolls, 3 1/8 in", "NW-TRR-80", "EA", 8, 10, "SHORT"),
        ("Manila envelopes, 9x12, box of 100", "NW-ENV-M", "BX", 7, 7, "GOOD"),
        ("Binder clips, 1 in, box of 12", "NW-CLP-1", "BX", 9, 9, "GOOD"),
        ("Highlighters, assorted, pack of 6", "NW-HLT-A", "PK", 11, 11, "GOOD"),
        ("Shipping labels, 2x4, box of 250", "NW-LBL-S", "BX", 3, 3, "GOOD"),
        ("Nitrile gloves, medium, box of 100", "NW-GLV-M", "BX", 6, 6, "GOOD"),
    ]
    lines: List[ReceiptLine] = []
    for idx, (desc, sku, uom, recv, ordered, cond) in enumerate(catalog, start=1):
        lines.append(
            ReceiptLine(
                line_number=idx,
                bill_line_number=idx,
                supplier_line_reference=f"DN line {idx}",
                description=desc,
                sku=sku,
                received_quantity=float(recv),
                unit_of_measure=uom,
                stated_ordered_quantity=float(ordered),
                condition_code=cond,
                line_notes="2 units back-ordered" if cond == "SHORT" else None,
            )
        )
    return lines


def _fixtures() -> dict:
    seed_file = ReceiptFile(
        file_id="FILE-0011",
        file_name="delivery-note-DN-88214.pdf",
        content_type="application/pdf",
        size_bytes=184320,
        checksum_sha256="9c2e5b7a1d4f80362b9e6c1a7d5f40281c3b6e9d2a4f70185c6e3b9d1a2f8047",
        uploaded_at="2026-07-16T09:40:12-07:00",
        uploaded_by=ACTOR,
        status="current",
        supersedes_file_id=None,
    )
    duplicate_file = ReceiptFile(
        file_id="FILE-0012",
        file_name="delivery-note-DN-88214-scan2.pdf",
        content_type="application/pdf",
        size_bytes=184320,
        checksum_sha256="4b8f1d6c2a9e7305814c7f0b9d3e6a2c5f8b1d4e7a0c3f6b9d2e5a8c1f4b7d0e",
        uploaded_at="2026-07-16T09:41:03-07:00",
        uploaded_by=ACTOR,
        status="current",
        supersedes_file_id=None,
    )
    draft_file = ReceiptFile(
        file_id="FILE-0013",
        file_name="packing-slip-PS-30118.pdf",
        content_type="application/pdf",
        size_bytes=96211,
        checksum_sha256="3f1c0a9d2b6e4f7081a5c3d9e2b7f40c1a8d6e3b5f2c9a047d1e8b6c3a5f2d90",
        uploaded_at="2026-07-20T06:52:00-07:00",
        uploaded_by=ACTOR,
        status="current",
        supersedes_file_id=None,
    )
    receipts = {
        "RCPT-2026-0412": Receipt(
            receipt_reference="RCPT-2026-0412",
            sync_token="0",
            status="filed",
            vendor_name="Northwind Supplies",
            supplier_account_number="NW-ACCT-2231",
            vendor_bill_number="NW-4471",
            period="2026-07",
            document_type="DELIVERY_NOTE",
            supplier_document_number="DN-88214",
            received_date="2026-07-15",
            received_by="T. Okafor",
            filed_at="2026-07-16T09:40:12-07:00",
            page_count=1,
            files=[seed_file],
            lines=_nw_lines(),
        ),
        "RCPT-2026-0413": Receipt(
            receipt_reference="RCPT-2026-0413",
            sync_token="0",
            status="draft",
            vendor_name=None,
            supplier_account_number=None,
            vendor_bill_number=None,
            period=None,
            document_type="PACKING_SLIP",
            supplier_document_number="PS-30118",
            received_date="2026-07-17",
            received_by="M. Alvarez",
            page_count=1,
            files=[draft_file],
            lines=[
                ReceiptLine(
                    line_number=1,
                    bill_line_number=3,
                    supplier_line_reference="PS line 3",
                    description="Copy paper, 92 bright, 10 ream case",
                    sku="NW-PPR-10",
                    received_quantity=4.0,
                    unit_of_measure="CS",
                    stated_ordered_quantity=4.0,
                    condition_code="GOOD",
                )
            ],
        ),
        "RCPT-2026-0414": Receipt(
            receipt_reference="RCPT-2026-0414",
            sync_token="1",
            status="voided",
            vendor_name="Northwind Supplies",
            supplier_account_number="NW-ACCT-2231",
            vendor_bill_number="NW-4471",
            period="2026-07",
            document_type="DELIVERY_NOTE",
            supplier_document_number="DN-88214",
            received_date="2026-07-15",
            received_by="T. Okafor",
            filed_at="2026-07-16T09:41:03-07:00",
            page_count=1,
            void_reason_code="DUPLICATE_SCAN",
            voided_at="2026-07-17T08:12:44-07:00",
            void_note="Second scan of the same delivery note; RCPT-2026-0412 is authoritative",
            superseded_by_receipt_reference="RCPT-2026-0412",
            files=[duplicate_file],
            lines=_nw_lines(),
        ),
    }
    events = [
        ReceiptEvent(
            event_id="EVT-000118",
            receipt_reference="RCPT-2026-0412",
            vendor_bill_number=None,
            event_type="SCAN_REGISTERED",
            occurred_at="2026-07-16T09:40:12-07:00",
            field_name=None,
            previous_value=None,
            new_value=None,
            summary="Registered delivery note DN-88214 as a draft",
        ),
        ReceiptEvent(
            event_id="EVT-000119",
            receipt_reference="RCPT-2026-0412",
            vendor_bill_number="NW-4471",
            event_type="INDEXED_TO_BILL",
            occurred_at="2026-07-16T09:40:30-07:00",
            field_name="vendor_bill_number",
            previous_value=None,
            new_value="NW-4471",
            summary="Indexed draft to NW-4471 for 2026-07",
        ),
        ReceiptEvent(
            event_id="EVT-000120",
            receipt_reference="RCPT-2026-0412",
            vendor_bill_number="NW-4471",
            event_type="FILED",
            occurred_at="2026-07-16T09:40:12-07:00",
            field_name=None,
            previous_value=None,
            new_value=None,
            summary="Filed 12 lines against NW-4471 for 2026-07",
        ),
        ReceiptEvent(
            event_id="EVT-000121",
            receipt_reference="RCPT-2026-0413",
            vendor_bill_number=None,
            event_type="SCAN_REGISTERED",
            occurred_at="2026-07-20T06:52:00-07:00",
            field_name=None,
            previous_value=None,
            new_value=None,
            summary="Registered packing slip PS-30118 as a draft",
        ),
        ReceiptEvent(
            event_id="EVT-000122",
            receipt_reference="RCPT-2026-0414",
            vendor_bill_number="NW-4471",
            event_type="RECEIPT_VOIDED",
            occurred_at="2026-07-17T08:12:44-07:00",
            field_name="status",
            previous_value="filed",
            new_value="voided",
            summary="Voided duplicate scan of DN-88214 (DUPLICATE_SCAN)",
        ),
    ]
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "receipts": receipts,
        "events": events,
        "receipt_seq": 414,
        "file_seq": 13,
        "event_seq": 122,
    }


# --------------------------------------------------------------------------- helpers


def _clock(state: MainModel) -> datetime:
    return datetime.fromisoformat(state.current_time).astimezone(PACIFIC)


def _now(state: MainModel) -> str:
    return _clock(state).isoformat(timespec="seconds")


def _today(state: MainModel) -> str:
    return _clock(state).date().isoformat()


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _check_date(value: str, field: str) -> Optional[dict]:
    if not isinstance(value, str):
        return _err("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD date string.", field)
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return _err("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    if parsed.isoformat() != value:
        return _err("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    return None


def _check_period(value: str, field: str = "period") -> Optional[dict]:
    if not isinstance(value, str):
        return _err("VALIDATION_ERROR", f"{field} must be a calendar month in YYYY-MM form.", field)
    match = PERIOD_RE.match(value)
    if not match or not 1 <= int(match.group(2)) <= 12:
        return _err("VALIDATION_ERROR", f"{field} must be a calendar month in YYYY-MM form.", field)
    return None


def _num_text(value: Optional[float]) -> Optional[str]:
    if value is None:
        return None
    if float(value) == int(value):
        return str(int(value))
    return repr(float(value))


def _text(value) -> Optional[str]:
    """Render any stored field value as text for the append-only event trail."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _num_text(value)
    return str(value)


def _finite(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return value == value and value not in (float("inf"), float("-inf"))


def _download_uri(state: MainModel, file_id: str) -> str:
    expires = (_clock(state) + DOWNLOAD_TTL).isoformat(timespec="seconds")
    return f"{BASE_URI}/{file_id}?expires={expires}"


def _file_view(state: MainModel, rf: ReceiptFile, with_uri: bool) -> dict:
    out = {
        "file_id": rf.file_id,
        "file_name": rf.file_name,
        "content_type": rf.content_type,
        "size_bytes": rf.size_bytes,
        "checksum_sha256": rf.checksum_sha256,
        "uploaded_at": rf.uploaded_at,
        "status": rf.status,
        "supersedes_file_id": rf.supersedes_file_id,
    }
    if with_uri and rf.status == "current":
        out["download_uri"] = _download_uri(state, rf.file_id)
    return out


def _line_view(ln: ReceiptLine) -> dict:
    return {
        "line_number": ln.line_number,
        "bill_line_number": ln.bill_line_number,
        "supplier_line_reference": ln.supplier_line_reference,
        "description": ln.description,
        "sku": ln.sku,
        "received_quantity": ln.received_quantity,
        "unit_of_measure": ln.unit_of_measure,
        "stated_ordered_quantity": ln.stated_ordered_quantity,
        "condition_code": ln.condition_code,
        "line_notes": ln.line_notes,
        "void_reason_code": ln.void_reason_code,
        "voided_at": ln.voided_at,
        "void_note": ln.void_note,
    }


def _receipt_view(state: MainModel, rc: Receipt) -> dict:
    return {
        "receipt_reference": rc.receipt_reference,
        "sync_token": rc.sync_token,
        "status": rc.status,
        "vendor_name": rc.vendor_name,
        "supplier_account_number": rc.supplier_account_number,
        "vendor_bill_number": rc.vendor_bill_number,
        "period": rc.period,
        "document_type": rc.document_type,
        "supplier_document_number": rc.supplier_document_number,
        "received_date": rc.received_date,
        "received_by": rc.received_by,
        "filed_at": rc.filed_at,
        "page_count": rc.page_count,
        "notes": rc.notes,
        "void_reason_code": rc.void_reason_code,
        "voided_at": rc.voided_at,
        "void_note": rc.void_note,
        "superseded_by_receipt_reference": rc.superseded_by_receipt_reference,
        "files": [_file_view(state, f, True) for f in reversed(rc.files)],
        "lines": [_line_view(ln) for ln in rc.lines],
    }


def _receipt_summary(rc: Receipt) -> dict:
    return {
        "receipt_reference": rc.receipt_reference,
        "status": rc.status,
        "vendor_name": rc.vendor_name,
        "vendor_bill_number": rc.vendor_bill_number,
        "period": rc.period,
        "document_type": rc.document_type,
        "supplier_document_number": rc.supplier_document_number,
        "received_date": rc.received_date,
        "filed_at": rc.filed_at,
        "line_count": len(rc.lines),
        "void_reason_code": rc.void_reason_code,
    }


def _event_view(ev: ReceiptEvent) -> dict:
    return {
        "event_id": ev.event_id,
        "receipt_reference": ev.receipt_reference,
        "vendor_bill_number": ev.vendor_bill_number,
        "event_type": ev.event_type,
        "occurred_at": ev.occurred_at,
        "actor": ev.actor,
        "field_name": ev.field_name,
        "previous_value": ev.previous_value,
        "new_value": ev.new_value,
        "summary": ev.summary,
    }


def _active_lines(rc: Receipt) -> List[ReceiptLine]:
    return [ln for ln in rc.lines if ln.void_reason_code is None]


def _line_payload(raw: dict, index: int) -> tuple[Optional[dict], Optional[ReceiptLine]]:
    """Validate one line payload; returns (error, line)."""
    if not isinstance(raw, dict):
        return _err("VALIDATION_ERROR", f"lines[{index}] must be an object.", "lines"), None
    bln = raw.get("bill_line_number")
    if isinstance(bln, bool) or not isinstance(bln, int) or bln < 1:
        return _err("VALIDATION_ERROR", f"lines[{index}].bill_line_number must be an integer >= 1.", "bill_line_number"), None
    desc = raw.get("description")
    if not isinstance(desc, str) or desc.strip() == "":
        return _err("VALIDATION_ERROR", f"lines[{index}].description must be a non-empty string.", "description"), None
    qty = raw.get("received_quantity")
    if not _finite(qty) or qty < 0:
        return _err("VALIDATION_ERROR", f"lines[{index}].received_quantity must be a number >= 0.", "received_quantity"), None
    uom = raw.get("unit_of_measure")
    if uom not in UNITS_OF_MEASURE:
        return _err("VALIDATION_ERROR", f"lines[{index}].unit_of_measure must be one of the catalog units.", "unit_of_measure"), None
    cond = raw.get("condition_code")
    if cond not in CONDITION_CODES:
        return _err("VALIDATION_ERROR", f"lines[{index}].condition_code must be one of the catalog conditions.", "condition_code"), None
    if float(qty) == 0 and cond != "SHORT":
        return _err("VALIDATION_ERROR", "received_quantity 0 is only allowed when the condition is SHORT.", "received_quantity"), None
    ordered = raw.get("stated_ordered_quantity")
    if ordered is not None and (not _finite(ordered) or ordered < 0):
        return _err("VALIDATION_ERROR", f"lines[{index}].stated_ordered_quantity must be a number >= 0.", "stated_ordered_quantity"), None
    for key in ("supplier_line_reference", "sku", "line_notes"):
        val = raw.get(key)
        if val is not None and not isinstance(val, str):
            return _err("VALIDATION_ERROR", f"lines[{index}].{key} must be a string.", key), None
    line = ReceiptLine(
        line_number=0,
        bill_line_number=bln,
        supplier_line_reference=raw.get("supplier_line_reference"),
        description=desc,
        sku=raw.get("sku"),
        received_quantity=float(qty),
        unit_of_measure=uom,
        stated_ordered_quantity=None if ordered is None else float(ordered),
        condition_code=cond,
        line_notes=raw.get("line_notes"),
    )
    return None, line


def _validate_authoring(before: dict, after: dict, mode: str) -> None:
    receipts = after.get("receipts") or {}
    seen_refs: Dict[str, str] = {}
    for ref, rc in receipts.items():
        if rc.get("receipt_reference") != ref:
            raise ValueError(
                f"receipts[{ref}].receipt_reference is {rc.get('receipt_reference')!r}; the collection key must equal the receipt_reference."
            )
        if ref in seen_refs:
            raise ValueError(f"receipts[{ref}] appears twice.")
        seen_refs[ref] = ref
        active: Dict[int, int] = {}
        for ln in rc.get("lines") or []:
            if ln.get("void_reason_code") is None:
                bln = ln.get("bill_line_number")
                if bln in active:
                    raise ValueError(
                        f"receipts[{ref}] lines {active[bln]} and {ln.get('line_number')} both claim bill_line_number {bln}; void the earlier line or use a separate receipt."
                    )
                active[bln] = ln.get("line_number")
        for sb in (rc.get("superseded_by_receipt_reference"),):
            if sb is not None:
                other = receipts.get(sb)
                if other is None:
                    raise ValueError(f"receipts[{ref}].superseded_by_receipt_reference names unknown receipt {sb}.")
                if sb == ref:
                    raise ValueError(f"receipts[{ref}].superseded_by_receipt_reference cannot name itself.")
                if other.get("vendor_bill_number") != rc.get("vendor_bill_number") or other.get("period") != rc.get("period"):
                    raise ValueError(
                        f"receipts[{ref}].superseded_by_receipt_reference {sb} must be a filed receipt for the same vendor bill number and period."
                    )
    event_ids = [ev.get("event_id") for ev in after.get("events") or []]
    if len(event_ids) != len(set(event_ids)):
        raise ValueError("events[] contains a duplicate event_id; event identifiers must be unique.")
    if mode == "advance":
        before_events = {ev.get("event_id") for ev in before.get("events") or []}
        for ev in after.get("events") or []:
            if ev.get("event_id") not in before_events:
                raise ValueError(
                    f"events[{ev.get('event_id')}] may not be authored by Advance; the event trail is written by public tools only."
                )


# --------------------------------------------------------------------------- environment

JSONScalar = Union[str, int, float, bool, None]
RECEIPT_REF_RE = re.compile(r"^RCPT-(\d{4})-(\d+)$")


class ReceiptDrawer:
    """Receipt and delivery-note file for the AccountsOffice July 2026 close."""

    def __init__(self, config: dict):
        base = _fixtures()
        base.update(config or {})
        self.config = MainModel(**base)

    # -- internal helpers ---------------------------------------------------

    def _working(self) -> MainModel:
        return self.config.model_copy(deep=True)

    def _install(self, working: MainModel) -> None:
        validated = MainModel(**working.model_dump())
        _validate_authoring(self.config.model_dump(), validated.model_dump(), "tool")
        self.config = validated

    def _receipt(self, working: MainModel, reference: str) -> tuple[Optional[dict], Optional[Receipt]]:
        rc = working.receipts.get(reference)
        if rc is None:
            return _err("NOT_FOUND", f"No receipt with reference {reference}.", "receipt_reference"), None
        return None, rc

    def _token_error(self, rc: Receipt, sync_token: str) -> Optional[dict]:
        if not isinstance(sync_token, str):
            return _err("VALIDATION_ERROR", "sync_token must be the receipt's current token as text.", "sync_token")
        if sync_token != rc.sync_token:
            return _err(
                "STALE_SYNC_TOKEN",
                f"sync_token {sync_token} is stale for {rc.receipt_reference}; the current token is {rc.sync_token}. Re-read the receipt and retry.",
                "sync_token",
            )
        return None

    def _bump(self, rc: Receipt) -> None:
        rc.sync_token = str(int(rc.sync_token) + 1)

    def _event(
        self,
        working: MainModel,
        rc: Receipt,
        event_type: str,
        summary: str,
        field_name: Optional[str] = None,
        previous: Optional[str] = None,
        new: Optional[str] = None,
    ) -> None:
        taken = {ev.event_id for ev in working.events}
        seq = working.event_seq
        while True:
            seq += 1
            event_id = f"EVT-{seq:06d}"
            if event_id not in taken:
                break
        working.event_seq = seq
        working.events.append(
            ReceiptEvent(
                event_id=event_id,
                receipt_reference=rc.receipt_reference,
                vendor_bill_number=rc.vendor_bill_number,
                event_type=event_type,
                occurred_at=_now(working),
                actor=ACTOR,
                field_name=field_name,
                previous_value=previous,
                new_value=new,
                summary=summary,
            )
        )

    def _next_receipt_reference(self, working: MainModel) -> str:
        year = _clock(working).year
        highest = 0
        for ref in working.receipts:
            match = RECEIPT_REF_RE.match(ref)
            if match and int(match.group(1)) == year:
                highest = max(highest, int(match.group(2)))
        seq = max(highest, working.receipt_seq) + 1
        working.receipt_seq = seq
        return f"RCPT-{year}-{seq:04d}"

    def _next_file_id(self, working: MainModel) -> str:
        taken = {f.file_id for rc in working.receipts.values() for f in rc.files}
        seq = working.file_seq
        while True:
            seq += 1
            file_id = f"FILE-{seq:04d}"
            if file_id not in taken:
                break
        working.file_seq = seq
        return file_id

    def _new_file(
        self,
        working: MainModel,
        file_name: str,
        content_type: str,
        size_bytes: int,
        checksum_sha256: str,
        supersedes_file_id: Optional[str],
    ) -> ReceiptFile:
        return ReceiptFile(
            file_id=self._next_file_id(working),
            file_name=file_name,
            content_type=content_type,
            size_bytes=size_bytes,
            checksum_sha256=checksum_sha256,
            uploaded_at=_now(working),
            uploaded_by=ACTOR,
            status="current",
            supersedes_file_id=supersedes_file_id,
        )

    def _file_metadata_error(
        self, file_name, content_type, size_bytes, checksum_sha256, page_count
    ) -> Optional[dict]:
        if not isinstance(file_name, str) or file_name.strip() == "":
            return _err("VALIDATION_ERROR", "file_name must be a non-empty string.", "file_name")
        if content_type not in CONTENT_TYPES:
            return _err(
                "VALIDATION_ERROR",
                "content_type must be one of application/pdf, image/jpeg, image/png, image/tiff.",
                "content_type",
            )
        if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes <= 0:
            return _err("VALIDATION_ERROR", "size_bytes must be an integer greater than 0.", "size_bytes")
        if not isinstance(checksum_sha256, str) or not CHECKSUM_RE.match(checksum_sha256):
            return _err(
                "VALIDATION_ERROR",
                "checksum_sha256 must be 64 lowercase hexadecimal characters.",
                "checksum_sha256",
            )
        if isinstance(page_count, bool) or not isinstance(page_count, int) or page_count < 1:
            return _err("VALIDATION_ERROR", "page_count must be an integer of at least 1.", "page_count")
        return None

    # -- intake -------------------------------------------------------------

    @tool
    def register_scan(
        self,
        file_name: str,
        content_type: Literal["application/pdf", "image/jpeg", "image/png", "image/tiff"],
        size_bytes: int,
        checksum_sha256: str,
        page_count: int,
        document_type: Literal["DELIVERY_NOTE", "PACKING_SLIP", "RECEIPT", "BILL_OF_LADING"],
        received_date: str,
        received_by: str,
        supplier_document_number: Optional[str] = None,
        vendor_name: Optional[str] = None,
        supplier_account_number: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        lines: Optional[List[Dict[str, JSONScalar]]] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Register an already-scanned delivery note or packing slip as a draft receipt.

        Creates the drawer's own receipt reference, one current scan file and, when supplied,
        its extracted bill lines. Drafts are invisible to the bookkeeper's bill-line coverage
        until file_receipt commits them.

        Args:
            file_name: Stored name of the scanned file, e.g. delivery-note-DN-88214.pdf.
            content_type: application/pdf, image/jpeg, image/png or image/tiff.
            size_bytes: Size of the scanned file in bytes; must be greater than 0.
            checksum_sha256: Lowercase 64-character SHA-256 digest of the file content.
            page_count: Number of scanned pages, at least 1.
            document_type: DELIVERY_NOTE, PACKING_SLIP, RECEIPT or BILL_OF_LADING.
            received_date: Business date the goods arrived, YYYY-MM-DD; not later than the
                drawer's current Pacific date.
            received_by: Name of the person who signed for the goods, as printed.
            supplier_document_number: The supplier's own note number, e.g. DN-88214.
            vendor_name: Vendor name as printed; free text.
            supplier_account_number: Supplier account number as printed, when shown.
            vendor_bill_number: Cross-member bill key, e.g. NW-4471; supply with period to
                index at registration.
            period: Calendar-month accounting period YYYY-MM; required with vendor_bill_number.
            lines: Optional extracted lines; each object takes bill_line_number (integer >= 1),
                description (non-empty string), received_quantity (number >= 0; 0 only when
                condition_code is SHORT), unit_of_measure (EA, CS, BX, PK, KG, LB, M),
                condition_code (GOOD, SHORT, DAMAGED, OVER, SUBSTITUTED, RETURNED) and optional
                supplier_line_reference, sku, stated_ordered_quantity, line_notes.
            notes: Optional clerk remark about the scan.

        Returns:
            {"receipt": ...} with receipt_reference, sync_token, status draft, files and lines;
            use the sync_token for index_receipt_to_bill or file_receipt.
        """
        meta_err = self._file_metadata_error(file_name, content_type, size_bytes, checksum_sha256, page_count)
        if meta_err:
            return meta_err
        if document_type not in DOCUMENT_TYPES:
            return _err(
                "VALIDATION_ERROR",
                "document_type must be one of DELIVERY_NOTE, PACKING_SLIP, RECEIPT, BILL_OF_LADING.",
                "document_type",
            )
        if not isinstance(received_by, str) or received_by.strip() == "":
            return _err("VALIDATION_ERROR", "received_by must be a non-empty string.", "received_by")
        if notes is not None and not isinstance(notes, str):
            return _err("VALIDATION_ERROR", "notes must be a string.", "notes")
        for name, value in (
            ("vendor_name", vendor_name),
            ("supplier_account_number", supplier_account_number),
            ("supplier_document_number", supplier_document_number),
        ):
            if value is not None and not isinstance(value, str):
                return _err("VALIDATION_ERROR", f"{name} must be a string.", name)

        working = self._working()
        date_err = _check_date(received_date, "received_date")
        if date_err:
            return date_err
        today = _today(working)
        if received_date > today:
            return _err(
                "VALIDATION_ERROR",
                f"received_date {received_date} is later than the drawer's current Pacific date {today}.",
                "received_date",
            )
        if (vendor_bill_number is None) != (period is None):
            missing = "period" if vendor_bill_number is not None else "vendor_bill_number"
            return _err(
                "VALIDATION_ERROR",
                "Supply vendor_bill_number and period together, or neither.",
                missing,
            )
        if period is not None:
            period_err = _check_period(period)
            if period_err:
                return period_err
            if not isinstance(vendor_bill_number, str) or vendor_bill_number.strip() == "":
                return _err("VALIDATION_ERROR", "vendor_bill_number must be a non-empty string.", "vendor_bill_number")

        for rc in working.receipts.values():
            if rc.status != "filed":
                continue
            if any(f.checksum_sha256 == checksum_sha256 for f in rc.files):
                return _err(
                    "DUPLICATE_EVIDENCE",
                    f"Filed receipt {rc.receipt_reference} already holds a scan with this checksum; "
                    "void the duplicate or register the new delivery-note number.",
                    "checksum_sha256",
                )

        built: List[ReceiptLine] = []
        used_bill_lines: Dict[int, int] = {}
        for index, raw in enumerate(lines or []):
            line_err, line = _line_payload(raw, index)
            if line_err:
                return line_err
            if line.bill_line_number in used_bill_lines:
                return _err(
                    "LINE_CONFLICT",
                    f"Bill line {line.bill_line_number} appears twice in lines[]; register a second "
                    "partial delivery as its own receipt.",
                    "bill_line_number",
                )
            used_bill_lines[line.bill_line_number] = index
            line.line_number = len(built) + 1
            built.append(line)

        reference = self._next_receipt_reference(working)
        scan_file = self._new_file(
            working, file_name, content_type, size_bytes, checksum_sha256, None
        )
        receipt = Receipt(
            receipt_reference=reference,
            sync_token="0",
            status="draft",
            vendor_name=vendor_name,
            supplier_account_number=supplier_account_number,
            vendor_bill_number=vendor_bill_number,
            period=period,
            document_type=document_type,
            supplier_document_number=supplier_document_number,
            received_date=received_date,
            received_by=received_by,
            page_count=page_count,
            notes=notes,
            files=[scan_file],
            lines=built,
        )
        working.receipts[reference] = receipt
        self._event(
            working,
            receipt,
            "SCAN_REGISTERED",
            f"Registered {document_type} {supplier_document_number or file_name} as a draft with "
            f"{len(built)} line(s)",
        )
        if vendor_bill_number is not None:
            self._event(
                working,
                receipt,
                "INDEXED_TO_BILL",
                f"Indexed draft to {vendor_bill_number} for {period}",
                field_name="vendor_bill_number",
                previous=None,
                new=vendor_bill_number,
            )
        self._install(working)
        return {"receipt": _receipt_view(self.config, self.config.receipts[reference])}

    @tool
    def index_receipt_to_bill(
        self,
        receipt_reference: str,
        vendor_bill_number: str,
        period: str,
        sync_token: str,
        vendor_name: Optional[str] = None,
        supplier_account_number: Optional[str] = None,
        supplier_document_number: Optional[str] = None,
    ) -> dict:
        """Write the vendor bill number and period onto a receipt, or re-key a misfiled filed one.

        Re-keying a filed receipt moves its whole coverage contribution to the new bill and period
        immediately; lines, received quantities and file versions are unchanged. Requires the
        receipt's current sync_token; a stale token is refused and nothing changes.

        Args:
            receipt_reference: Drawer receipt reference, e.g. RCPT-2026-0413.
            vendor_bill_number: Supplier bill number the evidence belongs to, e.g. NW-4471.
            period: Calendar-month accounting period YYYY-MM, e.g. 2026-07.
            sync_token: The receipt's current sync_token from a prior read.
            vendor_name: Vendor name as printed, corrected when the scan was keyed to the wrong supplier.
            supplier_account_number: Supplier account number as printed, when shown.
            supplier_document_number: Supplier's own note number as printed, corrected when mis-keyed.

        Returns:
            {"receipt": ...} with the new sync_token, status and index values; a re-key also
            reports the fields it changed.
        """
        if not isinstance(vendor_bill_number, str) or vendor_bill_number.strip() == "":
            return _err("VALIDATION_ERROR", "vendor_bill_number must be a non-empty string.", "vendor_bill_number")
        period_err = _check_period(period)
        if period_err:
            return period_err
        for name, value in (
            ("vendor_name", vendor_name),
            ("supplier_account_number", supplier_account_number),
            ("supplier_document_number", supplier_document_number),
        ):
            if value is not None and not isinstance(value, str):
                return _err("VALIDATION_ERROR", f"{name} must be a string.", name)
        working = self._working()
        lookup_err, rc = self._receipt(working, receipt_reference)
        if lookup_err:
            return lookup_err
        token_err = self._token_error(rc, sync_token)
        if token_err:
            return token_err
        if rc.status in ("voided", "discarded"):
            return _err(
                "INVALID_STATE",
                f"Receipt {rc.receipt_reference} is {rc.status} and cannot be re-indexed; "
                "file a replacement receipt instead.",
                "receipt_reference",
            )

        if rc.status == "draft":
            rc.vendor_bill_number = vendor_bill_number
            rc.period = period
            if vendor_name is not None:
                rc.vendor_name = vendor_name
            if supplier_account_number is not None:
                rc.supplier_account_number = supplier_account_number
            if supplier_document_number is not None:
                rc.supplier_document_number = supplier_document_number
            self._event(
                working,
                rc,
                "INDEXED_TO_BILL",
                f"Indexed draft to {vendor_bill_number} for {period}",
                field_name="vendor_bill_number",
                previous=None,
                new=vendor_bill_number,
            )
            changed: Dict[str, List[Optional[str]]] = {"vendor_bill_number": [None, _text(vendor_bill_number)]}
        else:
            changes: List[tuple[str, Optional[str], str]] = []
            if rc.vendor_bill_number != vendor_bill_number:
                changes.append(("vendor_bill_number", rc.vendor_bill_number, vendor_bill_number))
            if rc.period != period:
                changes.append(("period", rc.period, period))
            for name, value in (
                ("vendor_name", vendor_name),
                ("supplier_account_number", supplier_account_number),
                ("supplier_document_number", supplier_document_number),
            ):
                if value is None:
                    continue
                current = getattr(rc, name)
                if current != value:
                    changes.append((name, current, value))
            if not changes:
                return _err(
                    "VALIDATION_ERROR",
                    f"Receipt {rc.receipt_reference} is already indexed to {rc.vendor_bill_number} for {rc.period}; no field changed.",
                    "vendor_bill_number",
                )
            for name, previous, new in changes:
                setattr(rc, name, new)
                self._event(
                    working,
                    rc,
                    "INDEX_CORRECTED",
                    f"Re-keyed {name} {_text(previous)!r} -> {_text(new)!r}; coverage moves to {vendor_bill_number} for {period}",
                    field_name=name,
                    previous=_text(previous),
                    new=_text(new),
                )
            changed = {name: [_text(previous), _text(new)] for name, previous, new in changes}

        self._bump(rc)
        self._install(working)
        live = self.config.receipts[receipt_reference]
        return {"receipt": _receipt_view(self.config, live), "changed_fields": changed}

    @tool
    def file_receipt(self, receipt_reference: str, sync_token: str) -> dict:
        """Commit a draft receipt so its lines count in the bookkeeper's bill-line coverage.

        Requires a draft that is indexed to a vendor bill number and period and holds at least one
        active line with no repeated bill line. A scan already filed under the same vendor bill
        number, supplier document number and checksum is refused as duplicate evidence.

        Args:
            receipt_reference: Drawer receipt reference of the draft to commit, e.g. RCPT-2026-0413.
            sync_token: The receipt's current sync_token from a prior read.

        Returns:
            {"receipt": ...} with status filed, filed_at from the drawer clock and the new
            sync_token; its lines now appear in list_receipt_lines_for_bill.
        """
        working = self._working()
        lookup_err, rc = self._receipt(working, receipt_reference)
        if lookup_err:
            return lookup_err
        token_err = self._token_error(rc, sync_token)
        if token_err:
            return token_err
        if rc.status != "draft":
            return _err(
                "INVALID_STATE",
                f"Receipt {rc.receipt_reference} is {rc.status}; only a draft can be filed.",
                "receipt_reference",
            )
        if not rc.vendor_bill_number or not rc.period:
            return _err(
                "VALIDATION_ERROR",
                "A receipt cannot be filed without a vendor bill number and period; call index_receipt_to_bill first.",
                "vendor_bill_number" if not rc.vendor_bill_number else "period",
            )
        if not rc.vendor_name:
            return _err(
                "VALIDATION_ERROR",
                "A receipt cannot be filed without the vendor name as printed.",
                "vendor_name",
            )
        active = _active_lines(rc)
        if not active:
            return _err(
                "VALIDATION_ERROR",
                "A receipt cannot be filed without at least one active line.",
                "lines",
            )
        seen: Dict[int, int] = {}
        for line in active:
            if line.bill_line_number in seen:
                return _err(
                    "LINE_CONFLICT",
                    f"Bill line {line.bill_line_number} is claimed by lines {seen[line.bill_line_number]} "
                    f"and {line.line_number}; void one of them before filing.",
                    "bill_line_number",
                )
            seen[line.bill_line_number] = line.line_number
        current = next((f for f in rc.files if f.status == "current"), None)
        checksum = current.checksum_sha256 if current else None
        for other in working.receipts.values():
            if other.receipt_reference == rc.receipt_reference or other.status != "filed":
                continue
            if other.vendor_bill_number != rc.vendor_bill_number:
                continue
            if rc.supplier_document_number is None or other.supplier_document_number is None:
                continue
            if other.supplier_document_number != rc.supplier_document_number:
                continue
            if checksum and any(f.checksum_sha256 == checksum for f in other.files):
                return _err(
                    "DUPLICATE_EVIDENCE",
                    f"Filed receipt {other.receipt_reference} already holds {rc.supplier_document_number} "
                    f"with this checksum against {rc.vendor_bill_number}; register a genuine second "
                    "delivery under its own delivery-note number.",
                    "checksum_sha256",
                )

        rc.status = "filed"
        rc.filed_at = _now(working)
        self._event(
            working,
            rc,
            "FILED",
            f"Filed {len(active)} lines against {rc.vendor_bill_number} for {rc.period}",
        )
        self._bump(rc)
        self._install(working)
        return {"receipt": _receipt_view(self.config, self.config.receipts[receipt_reference])}

    # -- line maintenance ---------------------------------------------------

    def _line_conflict(self, rc: Receipt, bill_line_number: int, ignore: Optional[int] = None) -> Optional[dict]:
        for line in _active_lines(rc):
            if line.line_number == ignore:
                continue
            if line.bill_line_number == bill_line_number:
                return _err(
                    "LINE_CONFLICT",
                    f"Bill line {bill_line_number} already has an active line "
                    f"(line {line.line_number}) on this receipt; register a second delivery as its own receipt instead.",
                    "bill_line_number",
                )
        return None

    @tool
    def add_receipt_line(
        self,
        receipt_reference: str,
        bill_line_number: int,
        description: str,
        received_quantity: float,
        unit_of_measure: Literal["EA", "CS", "BX", "PK", "KG", "LB", "M"],
        condition_code: Literal["GOOD", "SHORT", "DAMAGED", "OVER", "SUBSTITUTED", "RETURNED"],
        sync_token: str,
        supplier_line_reference: Optional[str] = None,
        sku: Optional[str] = None,
        stated_ordered_quantity: Optional[float] = None,
        line_notes: Optional[str] = None,
    ) -> dict:
        """Append a line that was missed while indexing a scan.

        The server assigns the next line_number within the receipt. On a filed receipt the
        bill-line coverage changes immediately; on a draft nothing is visible downstream until
        file_receipt. Requires the receipt's current sync_token.

        Args:
            receipt_reference: Drawer receipt reference the line belongs to, e.g. RCPT-2026-0412.
            bill_line_number: Supplier bill line this evidence line matches, at least 1; must not
                repeat an active line of the same receipt.
            description: Item description read from the scan.
            received_quantity: Decimal quantity received in unit_of_measure; at least 0, and 0
                only when condition_code is SHORT.
            unit_of_measure: EA, CS, BX, PK, KG, LB or M.
            condition_code: GOOD, SHORT, DAMAGED, OVER, SUBSTITUTED or RETURNED.
            sync_token: The receipt's current sync_token from a prior read.
            supplier_line_reference: Line reference as printed, e.g. DN line 12.
            sku: Supplier SKU or item code as printed.
            stated_ordered_quantity: Ordered quantity as printed on the note, for the local
                shortfall display only.
            line_notes: Short remark about this line.

        Returns:
            {"receipt_reference", "sync_token", "line"} where line is the created evidence line
            with its assigned line_number; use the new sync_token for the next mutation.
        """
        payload = {
            "bill_line_number": bill_line_number,
            "description": description,
            "received_quantity": received_quantity,
            "unit_of_measure": unit_of_measure,
            "condition_code": condition_code,
            "supplier_line_reference": supplier_line_reference,
            "sku": sku,
            "stated_ordered_quantity": stated_ordered_quantity,
            "line_notes": line_notes,
        }
        line_err, candidate = _line_payload(payload, 0)
        if line_err:
            return line_err
        working = self._working()
        lookup_err, rc = self._receipt(working, receipt_reference)
        if lookup_err:
            return lookup_err
        token_err = self._token_error(rc, sync_token)
        if token_err:
            return token_err
        if rc.status in ("voided", "discarded"):
            return _err(
                "INVALID_STATE",
                f"Receipt {rc.receipt_reference} is {rc.status}; a {rc.status} receipt accepts no new lines.",
                "receipt_reference",
            )
        conflict = self._line_conflict(rc, candidate.bill_line_number)
        if conflict:
            return conflict
        candidate.line_number = max((ln.line_number for ln in rc.lines), default=0) + 1
        rc.lines.append(candidate)
        self._event(
            working,
            rc,
            "LINE_ADDED",
            f"Added line {candidate.line_number} for bill line {candidate.bill_line_number} "
            f"({_num_text(candidate.received_quantity)} {candidate.unit_of_measure} {candidate.condition_code})",
            field_name="lines",
            previous=None,
            new=str(candidate.line_number),
        )
        self._bump(rc)
        self._install(working)
        live = self.config.receipts[receipt_reference]
        return {
            "receipt_reference": live.receipt_reference,
            "sync_token": live.sync_token,
            "line": _line_view(next(ln for ln in live.lines if ln.line_number == candidate.line_number)),
        }

    @tool
    def correct_receipt_line(
        self,
        receipt_reference: str,
        line_number: int,
        correction_reason: Literal["RECOUNT", "MISREAD_SCAN", "WRONG_LINE", "WRONG_UNIT", "DAMAGE_FOUND"],
        sync_token: str,
        bill_line_number: Optional[int] = None,
        description: Optional[str] = None,
        sku: Optional[str] = None,
        supplier_line_reference: Optional[str] = None,
        received_quantity: Optional[float] = None,
        unit_of_measure: Optional[Literal["EA", "CS", "BX", "PK", "KG", "LB", "M"]] = None,
        stated_ordered_quantity: Optional[float] = None,
        condition_code: Optional[Literal["GOOD", "SHORT", "DAMAGED", "OVER", "SUBSTITUTED", "RETURNED"]] = None,
        line_notes: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed or mis-read line on the same receipt.

        Only the supplied fields change; the resulting line is re-validated as a whole. Coverage
        recomputes on the next read, and each changed field is recorded in the event trail with
        its previous and new value. Requires the receipt's current sync_token.

        Args:
            receipt_reference: Drawer receipt reference holding the line, e.g. RCPT-2026-0412.
            line_number: The receipt's own line sequence number (not the bill line number).
            correction_reason: RECOUNT, MISREAD_SCAN, WRONG_LINE, WRONG_UNIT or DAMAGE_FOUND.
            sync_token: The receipt's current sync_token from a prior read.
            bill_line_number: Corrected supplier bill line number, at least 1.
            description: Corrected item description.
            sku: Corrected supplier SKU or item code.
            supplier_line_reference: Corrected line reference as printed on the note.
            received_quantity: Corrected decimal quantity received; at least 0, and 0 only when
                the resulting condition_code is SHORT.
            unit_of_measure: Corrected unit: EA, CS, BX, PK, KG, LB or M.
            stated_ordered_quantity: Corrected ordered quantity as printed on the note.
            condition_code: Corrected condition code.
            line_notes: Corrected remark about this line.

        Returns:
            {"receipt_reference", "sync_token", "line", "changed_fields"} with the corrected
            line and the new sync_token for the next mutation.
        """
        if correction_reason not in CORRECTION_REASON_CODES:
            return _err(
                "VALIDATION_ERROR",
                "correction_reason must be one of RECOUNT, MISREAD_SCAN, WRONG_LINE, WRONG_UNIT, DAMAGE_FOUND.",
                "correction_reason",
            )
        if isinstance(line_number, bool) or not isinstance(line_number, int):
            return _err("VALIDATION_ERROR", "line_number must be an integer.", "line_number")
        working = self._working()
        lookup_err, rc = self._receipt(working, receipt_reference)
        if lookup_err:
            return lookup_err
        token_err = self._token_error(rc, sync_token)
        if token_err:
            return token_err
        if rc.status in ("voided", "discarded"):
            return _err(
                "INVALID_STATE",
                f"Receipt {rc.receipt_reference} is {rc.status} and its lines cannot be corrected.",
                "receipt_reference",
            )
        line = next((ln for ln in rc.lines if ln.line_number == line_number), None)
        if line is None:
            return _err(
                "NOT_FOUND",
                f"Receipt {rc.receipt_reference} has no line {line_number}.",
                "line_number",
            )
        if line.void_reason_code is not None:
            return _err(
                "INVALID_STATE",
                f"Line {line_number} of {rc.receipt_reference} is already voided and cannot be corrected.",
                "line_number",
            )

        merged = {
            "bill_line_number": line.bill_line_number if bill_line_number is None else bill_line_number,
            "description": line.description if description is None else description,
            "received_quantity": line.received_quantity if received_quantity is None else received_quantity,
            "unit_of_measure": line.unit_of_measure if unit_of_measure is None else unit_of_measure,
            "condition_code": line.condition_code if condition_code is None else condition_code,
            "supplier_line_reference": line.supplier_line_reference if supplier_line_reference is None else supplier_line_reference,
            "sku": line.sku if sku is None else sku,
            "stated_ordered_quantity": line.stated_ordered_quantity if stated_ordered_quantity is None else stated_ordered_quantity,
            "line_notes": line.line_notes if line_notes is None else line_notes,
        }
        line_err, candidate = _line_payload(merged, 0)
        if line_err:
            return line_err
        conflict = self._line_conflict(rc, candidate.bill_line_number, ignore=line.line_number)
        if conflict:
            return conflict

        changed: Dict[str, List[Optional[str]]] = {}
        for name in (
            "bill_line_number",
            "description",
            "received_quantity",
            "unit_of_measure",
            "condition_code",
            "supplier_line_reference",
            "sku",
            "stated_ordered_quantity",
            "line_notes",
        ):
            new_value = getattr(candidate, name)
            old_value = getattr(line, name)
            if new_value == old_value:
                continue
            setattr(line, name, new_value)
            old_text = _text(old_value)
            new_text = _text(new_value)
            changed[name] = [old_text, new_text]
            self._event(
                working,
                rc,
                "LINE_CORRECTED",
                f"line {line.line_number} {name} {old_text} -> {new_text} ({correction_reason})",
                field_name=name,
                previous=old_text,
                new=new_text,
            )
        if not changed:
            return _err(
                "VALIDATION_ERROR",
                f"Line {line_number} of {rc.receipt_reference} already holds the supplied values; no field changed.",
                "line_number",
            )
        self._bump(rc)
        self._install(working)
        live = self.config.receipts[receipt_reference]
        return {
            "receipt_reference": live.receipt_reference,
            "sync_token": live.sync_token,
            "line": _line_view(next(ln for ln in live.lines if ln.line_number == line_number)),
            "changed_fields": changed,
        }

    @tool
    def void_receipt_line(
        self,
        receipt_reference: str,
        line_number: int,
        reason_code: Literal["MISFILED", "DUPLICATE_SCAN", "SUPERSEDED", "ILLEGIBLE", "WRONG_BILL"],
        sync_token: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire one indexed line so it stops counting in bill-line coverage.

        The line stays readable in get_receipt and in the voided_contributions view, and its bill
        line number becomes reusable on the same receipt. Requires the receipt's current sync_token.

        Args:
            receipt_reference: Drawer receipt reference holding the line, e.g. RCPT-2026-0412.
            line_number: The receipt's own line sequence number to retire.
            reason_code: MISFILED, DUPLICATE_SCAN, SUPERSEDED, ILLEGIBLE or WRONG_BILL.
            sync_token: The receipt's current sync_token from a prior read.
            note: Short explanation recorded with the void and read back on the line.

        Returns:
            {"receipt_reference", "sync_token", "line"} with the voided line's reason, timestamp
            and note; the next coverage read no longer counts it.
        """
        if reason_code not in VOID_REASON_CODES:
            return _err(
                "VALIDATION_ERROR",
                "reason_code must be one of MISFILED, DUPLICATE_SCAN, SUPERSEDED, ILLEGIBLE, WRONG_BILL.",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _err("VALIDATION_ERROR", "note must be a string.", "note")
        if isinstance(line_number, bool) or not isinstance(line_number, int):
            return _err("VALIDATION_ERROR", "line_number must be an integer.", "line_number")
        working = self._working()
        lookup_err, rc = self._receipt(working, receipt_reference)
        if lookup_err:
            return lookup_err
        token_err = self._token_error(rc, sync_token)
        if token_err:
            return token_err
        line = next((ln for ln in rc.lines if ln.line_number == line_number), None)
        if line is None:
            return _err("NOT_FOUND", f"Receipt {rc.receipt_reference} has no line {line_number}.", "line_number")
        if line.void_reason_code is not None:
            return _err(
                "INVALID_STATE",
                f"Line {line_number} of {rc.receipt_reference} is already voided.",
                "line_number",
            )
        line.void_reason_code = reason_code
        line.voided_at = _now(working)
        line.void_note = note
        self._event(
            working,
            rc,
            "LINE_VOIDED",
            f"Voided line {line.line_number} for bill line {line.bill_line_number} ({reason_code})",
            field_name="void_reason_code",
            previous=None,
            new=reason_code,
        )
        self._bump(rc)
        self._install(working)
        live = self.config.receipts[receipt_reference]
        return {
            "receipt_reference": live.receipt_reference,
            "sync_token": live.sync_token,
            "line": _line_view(next(ln for ln in live.lines if ln.line_number == line_number)),
        }

    @tool
    def replace_receipt_file(
        self,
        receipt_reference: str,
        file_name: str,
        content_type: Literal["application/pdf", "image/jpeg", "image/png", "image/tiff"],
        size_bytes: int,
        checksum_sha256: str,
        page_count: int,
        replacement_reason: Literal["ILLEGIBLE", "MISREAD_SCAN", "INCOMPLETE_SCAN"],
        sync_token: str,
    ) -> dict:
        """Attach a clearer or corrected scan of the same document, superseding the earlier file.

        Lines, quantities and the receipt reference stay unchanged; the superseded version remains
        readable. Requires the receipt's current sync_token.

        Args:
            receipt_reference: Drawer receipt reference whose scan is being replaced.
            file_name: Stored name of the new scan.
            content_type: application/pdf, image/jpeg, image/png or image/tiff.
            size_bytes: Size of the new file in bytes; must be greater than 0.
            checksum_sha256: Lowercase 64-character SHA-256 digest; must differ from the current file.
            page_count: Number of pages in the new scan, at least 1.
            replacement_reason: ILLEGIBLE, MISREAD_SCAN or INCOMPLETE_SCAN.
            sync_token: The receipt's current sync_token from a prior read.

        Returns:
            {"receipt_reference", "sync_token", "page_count", "files"} listing every file version
            newest first, the new one current with its download_uri.
        """
        if replacement_reason not in REPLACEMENT_REASON_CODES:
            return _err(
                "VALIDATION_ERROR",
                "replacement_reason must be one of ILLEGIBLE, MISREAD_SCAN, INCOMPLETE_SCAN.",
                "replacement_reason",
            )
        meta_err = self._file_metadata_error(file_name, content_type, size_bytes, checksum_sha256, page_count)
        if meta_err:
            return meta_err
        working = self._working()
        lookup_err, rc = self._receipt(working, receipt_reference)
        if lookup_err:
            return lookup_err
        token_err = self._token_error(rc, sync_token)
        if token_err:
            return token_err
        if rc.status in ("voided", "discarded"):
            return _err(
                "INVALID_STATE",
                f"Receipt {rc.receipt_reference} is {rc.status}; its scan cannot be replaced.",
                "receipt_reference",
            )
        current = next((f for f in rc.files if f.status == "current"), None)
        if current is None:
            return _err(
                "INVALID_STATE",
                f"Receipt {rc.receipt_reference} has no current file version to replace.",
                "receipt_reference",
            )
        if current.checksum_sha256 == checksum_sha256:
            return _err(
                "VALIDATION_ERROR",
                "checksum_sha256 matches the current file; a replacement must be a different scan.",
                "checksum_sha256",
            )
        current.status = "superseded"
        new_file = self._new_file(working, file_name, content_type, size_bytes, checksum_sha256, current.file_id)
        rc.files.append(new_file)
        rc.page_count = page_count
        self._event(
            working,
            rc,
            "FILE_REPLACED",
            f"Replaced file {current.file_id} with {new_file.file_id} ({replacement_reason})",
            field_name="page_count",
            previous=str(current.file_id),
            new=new_file.file_id,
        )
        self._bump(rc)
        self._install(working)
        live = self.config.receipts[receipt_reference]
        return {
            "receipt_reference": live.receipt_reference,
            "sync_token": live.sync_token,
            "page_count": live.page_count,
            "files": [_file_view(self.config, f, True) for f in reversed(live.files)],
        }

    # -- withdrawal ---------------------------------------------------------

    @tool
    def void_receipt(
        self,
        receipt_reference: str,
        reason_code: Literal["MISFILED", "DUPLICATE_SCAN", "SUPERSEDED", "ILLEGIBLE", "WRONG_BILL"],
        sync_token: str,
        note: Optional[str] = None,
        superseded_by_receipt_reference: Optional[str] = None,
    ) -> dict:
        """Withdraw a whole filed receipt so it stops counting in bill-line coverage.

        Used for duplicate scans, documents superseded by a corrected notice, or a scan filed
        against the wrong bill. All lines and file versions stay readable and the reference stays
        resolvable. A wrong quantity is a line correction, not a void. Requires the current sync_token.

        Args:
            receipt_reference: Drawer receipt reference of the filed receipt to withdraw.
            reason_code: MISFILED, DUPLICATE_SCAN, SUPERSEDED, ILLEGIBLE or WRONG_BILL.
            sync_token: The receipt's current sync_token from a prior read.
            note: Explanation recorded with the void and shown to the bookkeeper.
            superseded_by_receipt_reference: receipt_reference of the filed receipt that replaces
                this one; it must be a different filed receipt for the same vendor bill number
                and period.

        Returns:
            {"receipt": ...} with status voided, reason, timestamp, note and the new sync_token.
        """
        if reason_code not in VOID_REASON_CODES:
            return _err(
                "VALIDATION_ERROR",
                "reason_code must be one of MISFILED, DUPLICATE_SCAN, SUPERSEDED, ILLEGIBLE, WRONG_BILL.",
                "reason_code",
            )
        for name, value in (("note", note), ("superseded_by_receipt_reference", superseded_by_receipt_reference)):
            if value is not None and not isinstance(value, str):
                return _err("VALIDATION_ERROR", f"{name} must be a string.", name)
        working = self._working()
        lookup_err, rc = self._receipt(working, receipt_reference)
        if lookup_err:
            return lookup_err
        token_err = self._token_error(rc, sync_token)
        if token_err:
            return token_err
        if rc.status != "filed":
            hint = "discard it instead of voiding it" if rc.status == "draft" else "it is already withdrawn"
            return _err(
                "INVALID_STATE",
                f"Receipt {rc.receipt_reference} is {rc.status}; {hint}.",
                "receipt_reference",
            )
        if superseded_by_receipt_reference is not None:
            if superseded_by_receipt_reference == rc.receipt_reference:
                return _err(
                    "VALIDATION_ERROR",
                    "superseded_by_receipt_reference must name a different receipt.",
                    "superseded_by_receipt_reference",
                )
            replacement = working.receipts.get(superseded_by_receipt_reference)
            if replacement is None or replacement.status != "filed":
                return _err(
                    "NOT_FOUND",
                    f"No filed receipt with reference {superseded_by_receipt_reference} to name as the replacement.",
                    "superseded_by_receipt_reference",
                )
            if replacement.vendor_bill_number != rc.vendor_bill_number or replacement.period != rc.period:
                return _err(
                    "VALIDATION_ERROR",
                    f"Replacement {superseded_by_receipt_reference} is filed against "
                    f"{replacement.vendor_bill_number} for {replacement.period}, not {rc.vendor_bill_number} "
                    f"for {rc.period}.",
                    "superseded_by_receipt_reference",
                )
        rc.status = "voided"
        rc.void_reason_code = reason_code
        rc.void_note = note
        rc.voided_at = _now(working)
        rc.superseded_by_receipt_reference = superseded_by_receipt_reference
        self._event(
            working,
            rc,
            "RECEIPT_VOIDED",
            f"Voided receipt against {rc.vendor_bill_number} for {rc.period} ({reason_code})"
            + (f"; replaced by {superseded_by_receipt_reference}" if superseded_by_receipt_reference else ""),
            field_name="status",
            previous="filed",
            new="voided",
        )
        self._bump(rc)
        self._install(working)
        return {"receipt": _receipt_view(self.config, self.config.receipts[receipt_reference])}

    @tool
    def discard_receipt_draft(
        self,
        receipt_reference: str,
        reason: Literal["MISFILED", "DUPLICATE_SCAN", "SUPERSEDED", "ILLEGIBLE", "WRONG_BILL"],
        sync_token: str,
        note: Optional[str] = None,
    ) -> dict:
        """Abandon a draft that will never be filed, keeping it only in the event trail.

        The discarded draft was never part of bill-line coverage and is returned only by
        list_receipts with status discarded. Requires the draft's current sync_token.

        Args:
            receipt_reference: Drawer receipt reference of the draft to abandon.
            reason: MISFILED, DUPLICATE_SCAN, SUPERSEDED, ILLEGIBLE or WRONG_BILL.
            sync_token: The receipt's current sync_token from a prior read.
            note: Short explanation kept in the event trail and read back on the receipt.

        Returns:
            {"receipt": ...} with status discarded, reason, timestamp and the new sync_token.
        """
        if reason not in VOID_REASON_CODES:
            return _err(
                "VALIDATION_ERROR",
                "reason must be one of MISFILED, DUPLICATE_SCAN, SUPERSEDED, ILLEGIBLE, WRONG_BILL.",
                "reason",
            )
        if note is not None and not isinstance(note, str):
            return _err("VALIDATION_ERROR", "note must be a string.", "note")
        working = self._working()
        lookup_err, rc = self._receipt(working, receipt_reference)
        if lookup_err:
            return lookup_err
        token_err = self._token_error(rc, sync_token)
        if token_err:
            return token_err
        if rc.status != "draft":
            hint = "void it instead of discarding it" if rc.status == "filed" else "it is already withdrawn"
            return _err(
                "INVALID_STATE",
                f"Receipt {rc.receipt_reference} is {rc.status}; {hint}.",
                "receipt_reference",
            )
        rc.status = "discarded"
        rc.void_reason_code = reason
        rc.void_note = note
        rc.voided_at = _now(working)
        self._event(
            working,
            rc,
            "DRAFT_DISCARDED",
            f"Discarded draft ({reason})",
            field_name="status",
            previous="draft",
            new="discarded",
        )
        self._bump(rc)
        self._install(working)
        return {"receipt": _receipt_view(self.config, self.config.receipts[receipt_reference])}

    # -- reads --------------------------------------------------------------

    @tool
    def get_receipt(self, receipt_reference: str) -> dict:
        """Read one receipt in full: lines, every file version, void metadata and sync_token.

        Use before any correction to obtain the current sync_token, and to resolve a receipt
        reference already copied into the workbook. Withdrawn evidence is returned with its full
        content so it stays inspectable. Pure read; never changes state or coverage.

        Args:
            receipt_reference: Drawer receipt reference, e.g. RCPT-2026-0412.

        Returns:
            {"receipt": ...} with status, vendor bill number, period, received_date, filed_at,
            void metadata, files (current with download_uri) and all lines active or voided.
        """
        if not isinstance(receipt_reference, str):
            return _err("VALIDATION_ERROR", "receipt_reference must be a string.", "receipt_reference")
        rc = self.config.receipts.get(receipt_reference)
        if rc is None:
            return _err("NOT_FOUND", f"No receipt with reference {receipt_reference}.", "receipt_reference")
        return {"receipt": _receipt_view(self.config, rc)}

    @tool
    def list_receipts(
        self,
        vendor_bill_number: Optional[str] = None,
        period: Optional[str] = None,
        vendor_name: Optional[str] = None,
        status: Optional[Literal["draft", "filed", "voided", "discarded"]] = None,
        supplier_document_number: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        start_position: int = 1,
        max_results: int = 25,
    ) -> dict:
        """List receipt summaries by bill, period, vendor, status or received-date window.

        Filters combine with AND and are all optional. Discarded drafts are excluded unless
        status is discarded. Ordered by received_date descending then receipt_reference ascending.
        Pure read.

        Args:
            vendor_bill_number: Exact vendor bill number, e.g. NW-4471.
            period: Calendar-month period YYYY-MM, e.g. 2026-07.
            vendor_name: Vendor name as printed; matched case-insensitively.
            status: draft, filed, voided or discarded; omit for every status except discarded.
            supplier_document_number: The supplier's own note number, e.g. DN-88214.
            received_from: Earliest received_date to include, YYYY-MM-DD.
            received_to: Latest received_date to include, YYYY-MM-DD.
            start_position: 1-based index of the first row to return; defaults to 1.
            max_results: Page size from 1 to 200; defaults to 25.

        Returns:
            {"total_count", "start_position", "max_results", "receipts"} where each row carries
            receipt_reference, status, bill keys, received_date, filed_at, line_count and void reason.
        """
        for name, value in (
            ("vendor_bill_number", vendor_bill_number),
            ("vendor_name", vendor_name),
            ("supplier_document_number", supplier_document_number),
        ):
            if value is not None and not isinstance(value, str):
                return _err("VALIDATION_ERROR", f"{name} must be a string.", name)
        if period is not None:
            period_err = _check_period(period)
            if period_err:
                return period_err
        if status is not None and status not in STATUSES:
            return _err(
                "VALIDATION_ERROR",
                "status must be one of draft, filed, voided, discarded.",
                "status",
            )
        for name, value in (("received_from", received_from), ("received_to", received_to)):
            if value is not None:
                date_err = _check_date(value, name)
                if date_err:
                    return date_err
        if isinstance(start_position, bool) or not isinstance(start_position, int) or start_position < 1:
            return _err("VALIDATION_ERROR", "start_position must be an integer of at least 1.", "start_position")
        if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= 200:
            return _err("VALIDATION_ERROR", "max_results must be an integer from 1 to 200.", "max_results")

        rows = []
        for rc in self.config.receipts.values():
            if status is None and rc.status == "discarded":
                continue
            if status is not None and rc.status != status:
                continue
            if vendor_bill_number is not None and rc.vendor_bill_number != vendor_bill_number:
                continue
            if period is not None and rc.period != period:
                continue
            if vendor_name is not None:
                stored = rc.vendor_name or ""
                if vendor_name.lower() not in stored.lower():
                    continue
            if supplier_document_number is not None and rc.supplier_document_number != supplier_document_number:
                continue
            if received_from is not None and rc.received_date < received_from:
                continue
            if received_to is not None and rc.received_date > received_to:
                continue
            rows.append(rc)
        rows.sort(key=lambda r: r.receipt_reference)
        rows.sort(key=lambda r: r.received_date, reverse=True)
        window = rows[start_position - 1 : start_position - 1 + max_results]
        return {
            "total_count": len(rows),
            "start_position": start_position,
            "max_results": max_results,
            "receipts": [_receipt_summary(r) for r in window],
        }

    @tool
    def list_receipt_lines_for_bill(
        self,
        vendor_bill_number: str,
        period: str,
        bill_line_number: Optional[int] = None,
        include_voided: bool = False,
    ) -> dict:
        """Read the per-bill-line received quantities the bookkeeper matches into the workbook.

        Aggregates only filed, non-voided receipts and their active lines, so drafts, discarded
        drafts, voided receipts and voided lines never contribute. Quantities are summed unrounded
        per bill line; when contributing lines disagree on unit of measure the row reports
        unit_mismatch with quantities_by_unit instead of a single total. Pure read.

        Args:
            vendor_bill_number: Exact vendor bill number the evidence is filed under, e.g. NW-4471.
            period: Calendar-month period YYYY-MM the bill belongs to, e.g. 2026-07.
            bill_line_number: Restrict the read to one supplier bill line, e.g. 7.
            include_voided: When true, also return voided lines under voided_contributions with
                their reason codes; they are excluded from every total.

        Returns:
            {"vendor_bill_number", "period", "coverage"} with one row per bill line carrying
            total_received_quantity, unit_of_measure, unit_mismatch, quantities_by_unit,
            latest_received_date, receipt_references, condition_summary and contributions.
        """
        if not isinstance(vendor_bill_number, str) or vendor_bill_number.strip() == "":
            return _err("VALIDATION_ERROR", "vendor_bill_number must be a non-empty string.", "vendor_bill_number")
        period_err = _check_period(period)
        if period_err:
            return period_err
        if bill_line_number is not None:
            if isinstance(bill_line_number, bool) or not isinstance(bill_line_number, int) or bill_line_number < 1:
                return _err(
                    "VALIDATION_ERROR", "bill_line_number must be an integer of at least 1.", "bill_line_number"
                )
        if not isinstance(include_voided, bool):
            return _err("VALIDATION_ERROR", "include_voided must be a boolean.", "include_voided")

        active: Dict[int, List[tuple[Receipt, ReceiptLine]]] = {}
        voided: Dict[int, List[tuple[Receipt, ReceiptLine]]] = {}
        for rc in self.config.receipts.values():
            if rc.status != "filed":
                continue
            if rc.vendor_bill_number != vendor_bill_number or rc.period != period:
                continue
            for line in rc.lines:
                if bill_line_number is not None and line.bill_line_number != bill_line_number:
                    continue
                bucket = voided if line.void_reason_code is not None else active
                bucket.setdefault(line.bill_line_number, []).append((rc, line))

        def contribution(rc: Receipt, line: ReceiptLine) -> dict:
            return {
                "receipt_reference": rc.receipt_reference,
                "line_number": line.line_number,
                "received_quantity": line.received_quantity,
                "unit_of_measure": line.unit_of_measure,
                "condition_code": line.condition_code,
                "stated_ordered_quantity": line.stated_ordered_quantity,
                "supplier_line_reference": line.supplier_line_reference,
                "received_date": rc.received_date,
                "document_type": rc.document_type,
            }

        coverage = []
        for number in sorted(set(active) | (set(voided) if include_voided else set())):
            rows = active.get(number, [])
            by_unit: Dict[str, float] = {}
            by_condition: Dict[tuple[str, str], float] = {}
            references = []
            dates = []
            for rc, line in rows:
                by_unit[line.unit_of_measure] = by_unit.get(line.unit_of_measure, 0.0) + line.received_quantity
                key = (line.condition_code, line.unit_of_measure)
                by_condition[key] = by_condition.get(key, 0.0) + line.received_quantity
                if rc.receipt_reference not in references:
                    references.append(rc.receipt_reference)
                dates.append(rc.received_date)
            units = sorted(by_unit)
            mismatch = len(units) > 1
            condition_summary = [
                {"condition_code": cond, "quantity": qty, "unit_of_measure": uom}
                for (cond, uom), qty in sorted(
                    by_condition.items(), key=lambda item: (CONDITION_CODES.index(item[0][0]), item[0][1])
                )
            ]
            coverage.append(
                {
                    "bill_line_number": number,
                    "total_received_quantity": None if mismatch else sum(by_unit.values()),
                    "unit_of_measure": None if mismatch else (units[0] if units else None),
                    "unit_mismatch": mismatch,
                    "quantities_by_unit": ({u: by_unit[u] for u in units} if mismatch else None),
                    "latest_received_date": max(dates) if dates else None,
                    "receipt_references": sorted(references),
                    "condition_summary": condition_summary,
                    "contributions": [contribution(rc, line) for rc, line in rows],
                    "voided_contributions": [
                        dict(contribution(rc, line), void_reason_code=line.void_reason_code, void_note=line.void_note)
                        for rc, line in voided.get(number, [])
                    ]
                    if include_voided
                    else [],
                }
            )
        return {"vendor_bill_number": vendor_bill_number, "period": period, "coverage": coverage}

    @tool
    def get_receipt_file(self, receipt_reference: str, file_id: Optional[str] = None) -> dict:
        """Retrieve one scan file version with a short-lived download URI and an integrity check.

        Without file_id the current version is returned; superseded versions remain retrievable
        and are labelled as such. Pure read; never alters file status or coverage.

        Args:
            receipt_reference: Drawer receipt reference owning the file, e.g. RCPT-2026-0412.
            file_id: Specific file version to fetch, e.g. FILE-0011; omit for the current version.

        Returns:
            {"receipt_reference", "file", "integrity_verified", "download_uri"} where file carries
            the stored name, content type, size, checksum and supersession pointer.
        """
        if not isinstance(receipt_reference, str):
            return _err("VALIDATION_ERROR", "receipt_reference must be a string.", "receipt_reference")
        if file_id is not None and not isinstance(file_id, str):
            return _err("VALIDATION_ERROR", "file_id must be a string.", "file_id")
        rc = self.config.receipts.get(receipt_reference)
        if rc is None:
            return _err("NOT_FOUND", f"No receipt with reference {receipt_reference}.", "receipt_reference")
        if file_id is None:
            target = next((f for f in rc.files if f.status == "current"), None)
            if target is None:
                return _err(
                    "NOT_FOUND",
                    f"Receipt {receipt_reference} has no current file version.",
                    "file_id",
                )
        else:
            target = next((f for f in rc.files if f.file_id == file_id), None)
            if target is None:
                return _err(
                    "NOT_FOUND",
                    f"File {file_id} does not belong to receipt {receipt_reference}.",
                    "file_id",
                )
        stored_ok = bool(CHECKSUM_RE.match(target.checksum_sha256)) and target.size_bytes > 0
        return {
            "receipt_reference": rc.receipt_reference,
            "file": _file_view(self.config, target, False),
            "integrity_verified": stored_ok,
            "download_uri": _download_uri(self.config, target.file_id),
        }

    @tool
    def list_receipt_events(
        self,
        receipt_reference: Optional[str] = None,
        vendor_bill_number: Optional[str] = None,
        event_type: Optional[
            Literal[
                "SCAN_REGISTERED",
                "INDEXED_TO_BILL",
                "FILED",
                "INDEX_CORRECTED",
                "LINE_CORRECTED",
                "LINE_ADDED",
                "LINE_VOIDED",
                "FILE_REPLACED",
                "RECEIPT_VOIDED",
                "DRAFT_DISCARDED",
            ]
        ] = None,
        occurred_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        occurred_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        start_position: int = 1,
        max_results: int = 50,
    ) -> dict:
        """Read the append-only drawer history for one receipt or one vendor bill number.

        Rows are never modified, so a superseded quantity or an old bill number stays visible with
        its previous and new value. Supply receipt_reference, vendor_bill_number, or both.
        Ordered by occurred_at then event_id ascending. Pure read.

        Args:
            receipt_reference: Drawer receipt reference to read history for, e.g. RCPT-2026-0412.
            vendor_bill_number: Read history across every receipt filed under this bill, e.g. NW-4471.
            event_type: One of SCAN_REGISTERED, INDEXED_TO_BILL, FILED, INDEX_CORRECTED,
                LINE_CORRECTED, LINE_ADDED, LINE_VOIDED, FILE_REPLACED, RECEIPT_VOIDED, DRAFT_DISCARDED.
            occurred_from: Inclusive start of the event window, ISO 8601 date-time.
            occurred_to: Inclusive end of the event window, ISO 8601 date-time.
            start_position: 1-based index of the first row to return; defaults to 1.
            max_results: Page size from 1 to 200; defaults to 50.

        Returns:
            {"total_count", "start_position", "max_results", "events"} with each event's type,
            timestamp, actor, changed field and its previous and new value.
        """
        if receipt_reference is None and vendor_bill_number is None:
            return _err(
                "VALIDATION_ERROR",
                "Provide receipt_reference or vendor_bill_number.",
                "receipt_reference",
            )
        for name, value in (("receipt_reference", receipt_reference), ("vendor_bill_number", vendor_bill_number)):
            if value is not None and not isinstance(value, str):
                return _err("VALIDATION_ERROR", f"{name} must be a string.", name)
        if event_type is not None and event_type not in EVENT_TYPES:
            return _err("VALIDATION_ERROR", "event_type is not one of the drawer event types.", "event_type")
        bounds: Dict[str, datetime] = {}
        for name, value in (("occurred_from", occurred_from), ("occurred_to", occurred_to)):
            if value is None:
                continue
            if not isinstance(value, str):
                return _err("VALIDATION_ERROR", f"{name} must be an ISO 8601 date-time string.", name)
            try:
                stamp = datetime.fromisoformat(value)
            except ValueError:
                return _err("VALIDATION_ERROR", f"{name} must be an ISO 8601 date-time string.", name)
            bounds[name] = stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=PACIFIC)
        if isinstance(start_position, bool) or not isinstance(start_position, int) or start_position < 1:
            return _err("VALIDATION_ERROR", "start_position must be an integer of at least 1.", "start_position")
        if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= 200:
            return _err("VALIDATION_ERROR", "max_results must be an integer from 1 to 200.", "max_results")

        rows = []
        for ev in self.config.events:
            if receipt_reference is not None and ev.receipt_reference != receipt_reference:
                continue
            if vendor_bill_number is not None and ev.vendor_bill_number != vendor_bill_number:
                continue
            if event_type is not None and ev.event_type != event_type:
                continue
            if "occurred_from" in bounds or "occurred_to" in bounds:
                stamp = datetime.fromisoformat(ev.occurred_at)
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=PACIFIC)
                if "occurred_from" in bounds and stamp < bounds["occurred_from"]:
                    continue
                if "occurred_to" in bounds and stamp > bounds["occurred_to"]:
                    continue
            rows.append(ev)
        rows.sort(key=lambda e: (e.occurred_at, e.event_id))
        window = rows[start_position - 1 : start_position - 1 + max_results]
        return {
            "total_count": len(rows),
            "start_position": start_position,
            "max_results": max_results,
            "events": [_event_view(e) for e in window],
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return the drawer's closed catalogs and its clock context.

        The codes returned here are the only accepted values on the corresponding write tools.
        Pure read of static reference data; takes no parameters and changes nothing.

        Returns:
            Timezone, utc_offset, current_date and current_time (Pacific) plus the document-type,
            unit, condition, void-reason, correction-reason, replacement-reason and content-type
            catalogs.
        """
        return {
            "timezone": DRAWER_TZ,
            "utc_offset": "-07:00",
            "current_date": _today(self.config),
            "current_time": _now(self.config),
            "document_types": list(DOCUMENT_TYPES),
            "units_of_measure": list(UNITS_OF_MEASURE),
            "condition_codes": list(CONDITION_CODES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "replacement_reason_codes": list(REPLACEMENT_REASON_CODES),
            "accepted_content_types": list(CONTENT_TYPES),
        }


DATABASE_SCHEMA = [ReceiptFile, ReceiptLine, Receipt, ReceiptEvent, MainModel]
TOOL_CLASS = ReceiptDrawer
