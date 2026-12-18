"""TraceWaybills - receipt index for the Dock 4 cold warehouse.

Receiving clerk's view of one delivery: an exact shipment reference resolves to a
single receipt, a bounded supplier-and-date search recovers an unusable reference,
and a recorded trailer-and-date match releases the handoff facts document control
needs.  This member owns receipt facts only: no lot code, no quality-report
revision status, no supplier approval, no test data and no disposition.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Static reference data
# ---------------------------------------------------------------------------

CHICAGO = timezone(timedelta(hours=-5))  # CDT in July 2026

CARRIERS: Dict[str, str] = {
    "PLRT": "PolarLine Refrigerated Transport",
    "NWCC": "Northwind Cold Carriers",
    "KRRF": "Kodiak Reefer Lines",
    "HWYV": "Heartland Way Logistics",
}

DOCK_DOORS: List[str] = [
    "Dock 1",
    "Dock 2",
    "Dock 3",
    "Dock 4",
    "Dock 5",
    "Dock 6",
]

COMMODITIES: List[str] = [
    "cultured dairy",
    "fresh produce",
    "frozen bakery",
    "chilled juice",
]

WILDCARDS = set("*?%_")

AMENDMENT_REASONS: List[str] = [
    "mis_keyed_shipment_reference",
    "wrong_trailer",
    "incorrect_received_at",
    "incorrect_case_count",
    "incorrect_pallet_count",
    "wrong_supplier_site",
    "wrong_document_reference",
    "wrong_commodity",
    "wrong_declared_line",
    "wrong_dock_door",
]

REASON_FIELDS: Dict[str, List[str]] = {
    "mis_keyed_shipment_reference": ["shipment_reference"],
    "wrong_trailer": ["trailer_number"],
    "incorrect_received_at": ["received_at"],
    "incorrect_case_count": ["case_count"],
    "incorrect_pallet_count": ["pallet_count"],
    "wrong_supplier_site": ["supplier_site_code", "supplier_gate_string"],
    "wrong_document_reference": ["document_reference"],
    "wrong_commodity": ["commodity"],
    "wrong_declared_line": ["declared_production_line"],
    "wrong_dock_door": ["dock_door"],
}

VOID_REASONS: List[str] = ["duplicate_entry", "posted_in_error"]

# Fields an amendment may touch on the receipt record itself.
MUTABLE_FIELDS: List[str] = [
    "shipment_reference",
    "received_at",
    "trailer_number",
    "case_count",
    "pallet_count",
    "commodity",
    "supplier_gate_string",
    "supplier_site_code",
    "declared_production_line",
    "dock_door",
]

# Keys this index explicitly refuses to own.
FOREIGN_FIELDS: List[str] = [
    "lot_code",
    "quality_report_revision",
    "report_revision",
    "report_status",
    "approval_status",
    "supplier_key",
    "test_result",
    "certificate_status",
    "lab_reference",
    "recipients",
    "disposition",
]

STALE_FIELDS: List[str] = [
    "shipment_reference",
    "received_at",
    "trailer_number",
    "document_reference",
]

MAX_SEARCH_DAYS = 7
SEARCH_LIMIT = 25


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class Carrier(BaseModel):
    """Carrier derived from the SCAC captured at the door."""

    scac: str = Field(description="Four-letter SCAC from the closed carrier set.")
    name: str = Field(description="Carrier legal name.")


class ReceiptAttachment(BaseModel):
    """One revision of the quality-document reference attached to a receipt."""

    attachment_revision: int = Field(description="Sequence number starting at 1.")
    document_reference: str = Field(description="Quality-document reference as printed on the paperwork.")
    attached_at: str = Field(description="ISO 8601 timestamp with the America/Chicago offset.")
    status: Literal["current", "replaced"] = Field(description="current for the newest revision, replaced for earlier ones.")
    replaced_reason: Optional[str] = Field(default=None, description="Reason code of the amendment that replaced this revision.")


class Receipt(BaseModel):
    """Posted goods-receipt document for one delivery unloaded at a dock door."""

    receipt_id: str = Field(description="Stable local identifier RCV-YYYY-MMDD-NNNN.")
    shipment_reference: str = Field(description="Current exact external key SHP-YYYY-MMDD-NNNN.")
    received_at: str = Field(description="Unload timestamp, ISO 8601 with the America/Chicago offset.")
    trailer_number: str = Field(description="Carrier equipment number TR-nnnn; not unique over time.")
    carrier: Carrier = Field(description="Carrier derived from the SCAC captured at the door.")
    dock_door: Literal["Dock 1", "Dock 2", "Dock 3", "Dock 4", "Dock 5", "Dock 6"] = Field(description="Door where the delivery was unloaded.")
    case_count: int = Field(ge=1, description="Cases received.")
    pallet_count: int = Field(ge=1, description="Pallets received.")
    commodity: Literal["cultured dairy", "fresh produce", "frozen bakery", "chilled juice"] = Field(description="Receipt-declared product description.")
    supplier_gate_string: str = Field(description="Supplier name exactly as captured at the gate; never an identity assertion.")
    supplier_site_code: str = Field(pattern=r"^[A-Z]{2}-[A-Z]-\d{4}$", description="Site code printed on the delivery paperwork, form-checked only.")
    declared_production_line: Optional[str] = Field(default=None, description="Declared production or packing line, or null.")
    attachments: List[ReceiptAttachment] = Field(default_factory=list, description="Ordered, append-only quality-document references.")
    revision: int = Field(default=1, ge=1, description="Record revision starting at 1.")
    record_state: Literal["active", "voided"] = Field(default="active", description="active or voided.")
    posted_at: str = Field(description="Timestamp at which the receipt was posted.")


class ChangedField(BaseModel):
    """One field changed by an amendment, with its previous and new stored value."""

    field: str = Field(description="Name of the corrected field.")
    from_value: Union[str, int, None] = Field(default=None, description="Value before the correction.")
    to_value: Union[str, int, None] = Field(default=None, description="Value after the correction.")


class ReceiptAmendment(BaseModel):
    """Audit record of one reasoned correction to a posted receipt."""

    amendment_id: str = Field(description="Identifier AMD-YYYY-MMDD-NNNN.")
    receipt_id: str = Field(description="The amended receipt.")
    revision: int = Field(description="Receipt revision produced by this amendment.")
    reason_code: str = Field(description="Closed reason code for the correction.")
    changed_fields: List[ChangedField] = Field(default_factory=list, description="One changed-field entry per corrected field.")
    note: Optional[str] = Field(default=None, description="Optional free-text note.")
    amended_at: str = Field(description="Timestamp of the amendment.")


class DeliveryConfirmation(BaseModel):
    """Time-stamped human check binding one upstream case to one receipt."""

    confirmation_id: str = Field(description="Identifier DCF-YYYY-MMDD-NNNN.")
    receipt_id: str = Field(description="The confirmed receipt.")
    case_reference: str = Field(description="Upstream exception case identifier.")
    expected_trailer: str = Field(description="Trailer asserted by the caller and validated against the receipt.")
    expected_delivery_date: str = Field(description="Local America/Chicago delivery date asserted by the caller.")
    status: Literal["confirmed", "stale", "superseded", "withdrawn"] = Field(description="confirmed, stale, superseded or withdrawn.")
    confirmed_at: str = Field(description="Timestamp of the match check.")
    invalidated_reason: Optional[str] = Field(default=None, description="Field name that made it stale, or a withdrawal cause.")
    supersedes_confirmation_id: Optional[str] = Field(default=None, description="Earlier confirmation this one replaced.")


class RetiredShipmentReference(BaseModel):
    """A shipment reference its receipt no longer answers to."""

    old_reference: str = Field(description="The superseded or voided reference value.")
    receipt_id: str = Field(description="The receipt the retired reference belongs to.")
    retirement_cause: Literal["amended", "voided"] = Field(description="amended or voided.")
    retired_at: str = Field(description="Timestamp of the amendment or void.")
    amendment_id: Optional[str] = Field(default=None, description="Amendment that retired the value, or null on void.")


class ReceiptEvent(BaseModel):
    """One entry of a receipt's chronological audit trail."""

    event_type: str = Field(description="posted, amended, attachment_replaced, confirmation_recorded, confirmation_stale, confirmation_superseded, confirmation_withdrawn, reference_retired or voided.")
    receipt_id: str = Field(description="Receipt the event belongs to.")
    at: str = Field(description="Timestamp of the event, ISO 8601 with the America/Chicago offset.")
    revision: Optional[int] = Field(default=None, description="Receipt revision after the event, when meaningful.")
    shipment_reference: Optional[str] = Field(default=None, description="Shipment reference carried by a posting event.")
    received_at: Optional[str] = Field(default=None, description="Unload timestamp carried by a posting event.")
    document_reference: Optional[str] = Field(default=None, description="Quality-document reference a posting or replacement event carries.")
    attachment_revision: Optional[int] = Field(default=None, description="Attachment revision replaced by an amendment.")
    amendment_id: Optional[str] = Field(default=None, description="Amendment that produced the event.")
    reason_code: Optional[str] = Field(default=None, description="Reason code of an amendment or void.")
    changed_fields: List[ChangedField] = Field(default_factory=list, description="Fields corrected by an amendment event.")
    note: Optional[str] = Field(default=None, description="Note supplied with a correction.")
    confirmation_id: Optional[str] = Field(default=None, description="Confirmation a confirmation event concerns.")
    case_reference: Optional[str] = Field(default=None, description="Upstream case identifier a confirmation event concerns.")
    expected_trailer: Optional[str] = Field(default=None, description="Trailer asserted in a confirmation event.")
    expected_delivery_date: Optional[str] = Field(default=None, description="Delivery date asserted in a confirmation event.")
    status: Optional[str] = Field(default=None, description="Confirmation status after a confirmation event.")
    invalidated_reason: Optional[str] = Field(default=None, description="Why a confirmation stopped being live.")
    supersedes_confirmation_id: Optional[str] = Field(default=None, description="Earlier confirmation replaced by this one.")
    old_reference: Optional[str] = Field(default=None, description="Reference retired by an amendment or void.")
    retirement_cause: Optional[str] = Field(default=None, description="amended or voided.")


class Database(BaseModel):
    """Complete state of the receipt index."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, ISO 8601 UTC.")
    receipts: Dict[str, Receipt] = Field(default_factory=dict, description="Receipts keyed by receipt_id, active and voided.")
    amendments: Dict[str, ReceiptAmendment] = Field(default_factory=dict, description="Amendments keyed by amendment_id.")
    confirmations: Dict[str, DeliveryConfirmation] = Field(default_factory=dict, description="Confirmations keyed by confirmation_id.")
    retired_references: List[RetiredShipmentReference] = Field(default_factory=list, description="References no receipt answers to any more.")
    events: List[ReceiptEvent] = Field(default_factory=list, description="Chronological audit events for every receipt.")
    receipt_seq: int = Field(default=0, ge=0, description="Receipt identifier counter.")
    amendment_seq: int = Field(default=0, ge=0, description="Amendment identifier counter.")
    confirmation_seq: int = Field(default=0, ge=0, description="Confirmation identifier counter.")


DATABASE_SCHEMA = [
    Carrier,
    ReceiptAttachment,
    Receipt,
    ChangedField,
    ReceiptAmendment,
    DeliveryConfirmation,
    RetiredShipmentReference,
    ReceiptEvent,
    Database,
]

AUTHORING_POLICY = {
    "seed": [
        "/receipts",
        "/amendments",
        "/retired_references",
        "/events",
        "/receipt_seq",
        "/amendment_seq",
        "/confirmation_seq",
    ],
    "advance": [
        "/receipts",
        "/amendments",
        "/confirmations",
        "/retired_references",
        "/events",
        "/receipt_seq",
        "/amendment_seq",
        "/confirmation_seq",
    ],
    "protected": [
        "/receipts/*/receipt_id",
        "/receipts/*/posted_at",
        "/amendments/*/amendment_id",
        "/confirmations/*/confirmation_id",
        "/confirmations/*/confirmed_at",
    ],
    "collections": {
        "/receipts": {"key": "receipt_id", "counter": "/receipt_seq"},
        "/amendments": {"key": "amendment_id", "counter": "/amendment_seq"},
        "/confirmations": {"key": "confirmation_id", "counter": "/confirmation_seq"},
    },
}


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO 8601 timestamp with an offset; None when unparseable."""
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _display(value: datetime) -> str:
    """Render an instant in America/Chicago at minute precision."""
    return value.astimezone(CHICAGO).replace(second=0, microsecond=0).isoformat()


def _local_date(value: datetime) -> date:
    return value.astimezone(CHICAGO).date()


def _local_date_str(value: str) -> str:
    parsed = _parse_instant(value)
    if parsed is None:
        return ""
    return _local_date(parsed).isoformat()


def _parse_local_date(value: str) -> Optional[date]:
    text = (value or "").strip()
    if len(text) != 10:
        return None
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _now(config: Database) -> datetime:
    parsed = _parse_instant(config.current_time)
    if parsed is None:
        return datetime(2026, 7, 20, 9, 0, tzinfo=CHICAGO)
    return parsed


def _now_local_date(config: Database) -> date:
    return _local_date(_now(config))


def _has_wildcard(value: str) -> bool:
    return any(ch in WILDCARDS for ch in value)


def _error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# ---------------------------------------------------------------------------
# Identifier allocation
# ---------------------------------------------------------------------------


def _next_id(config: Database, kind: str) -> str:
    """Allocate the next deterministic identifier for receipts, amendments or confirmations."""
    day = _now(config).astimezone(CHICAGO).strftime("%Y-%m%d")
    if kind == "receipt":
        config.receipt_seq += 1
        prefix, seq, field = "RCV", config.receipt_seq, "receipts"
    elif kind == "amendment":
        config.amendment_seq += 1
        prefix, seq, field = "AMD", config.amendment_seq, "amendments"
    else:
        config.confirmation_seq += 1
        prefix, seq, field = "DCF", config.confirmation_seq, "confirmations"

    taken = set()
    if field == "receipts":
        taken = set(config.receipts.keys())
    elif field == "amendments":
        taken = set(config.amendments.keys())
    else:
        taken = set(config.confirmations.keys())

    while True:
        candidate = f"{prefix}-{day}-{seq:04d}"
        if candidate not in taken:
            return candidate
        seq += 1
        if field == "receipts":
            config.receipt_seq = seq
        elif field == "amendments":
            config.amendment_seq = seq
        else:
            config.confirmation_seq = seq


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


def _current_attachment(receipt: Receipt) -> Optional[ReceiptAttachment]:
    for attachment in receipt.attachments:
        if attachment.status == "current":
            return attachment
    return receipt.attachments[-1] if receipt.attachments else None


def _current_document(receipt: Receipt) -> Optional[dict]:
    attachment = _current_attachment(receipt)
    if attachment is None:
        return None
    return {
        "document_reference": attachment.document_reference,
        "attachment_revision": attachment.attachment_revision,
        "attached_at": attachment.attached_at,
    }


def _receipt_summary(receipt: Receipt) -> dict:
    return {
        "receipt_id": receipt.receipt_id,
        "shipment_reference": receipt.shipment_reference,
        "received_at": receipt.received_at,
        "received_date_local": _local_date_str(receipt.received_at),
        "trailer_number": receipt.trailer_number,
        "carrier": {"scac": receipt.carrier.scac, "name": receipt.carrier.name},
        "dock_door": receipt.dock_door,
        "case_count": receipt.case_count,
        "pallet_count": receipt.pallet_count,
        "commodity": receipt.commodity,
        "supplier_gate_string": receipt.supplier_gate_string,
        "supplier_site_code": receipt.supplier_site_code,
        "declared_production_line": receipt.declared_production_line,
        "current_document": _current_document(receipt),
        "revision": receipt.revision,
        "record_state": receipt.record_state,
        "posted_at": receipt.posted_at,
    }


def _receipt_row(receipt: Receipt) -> dict:
    return {
        "receipt_id": receipt.receipt_id,
        "shipment_reference": receipt.shipment_reference,
        "received_at": receipt.received_at,
        "received_date_local": _local_date_str(receipt.received_at),
        "trailer_number": receipt.trailer_number,
        "carrier_scac": receipt.carrier.scac,
        "case_count": receipt.case_count,
        "supplier_gate_string": receipt.supplier_gate_string,
        "supplier_site_code": receipt.supplier_site_code,
        "revision": receipt.revision,
    }


def _attachment_list(receipt: Receipt) -> List[dict]:
    return [
        {
            "attachment_revision": item.attachment_revision,
            "document_reference": item.document_reference,
            "attached_at": item.attached_at,
            "status": item.status,
            "replaced_reason": item.replaced_reason,
        }
        for item in receipt.attachments
    ]


def _confirmation_dict(confirmation: DeliveryConfirmation) -> dict:
    return {
        "confirmation_id": confirmation.confirmation_id,
        "receipt_id": confirmation.receipt_id,
        "case_reference": confirmation.case_reference,
        "expected_trailer": confirmation.expected_trailer,
        "expected_delivery_date": confirmation.expected_delivery_date,
        "status": confirmation.status,
        "confirmed_at": confirmation.confirmed_at,
        "invalidated_reason": confirmation.invalidated_reason,
        "supersedes_confirmation_id": confirmation.supersedes_confirmation_id,
    }


def _handoff(receipt: Receipt) -> dict:
    return {
        "receipt_id": receipt.receipt_id,
        "shipment_reference": receipt.shipment_reference,
        "received_at": receipt.received_at,
        "received_date_local": _local_date_str(receipt.received_at),
        "trailer_number": receipt.trailer_number,
        "case_count": receipt.case_count,
        "pallet_count": receipt.pallet_count,
        "commodity": receipt.commodity,
        "supplier_gate_string": receipt.supplier_gate_string,
        "supplier_site_code": receipt.supplier_site_code,
        "declared_production_line": receipt.declared_production_line,
        "quality_document": _current_document(receipt),
    }


def _push_event(config: Database, **kwargs) -> ReceiptEvent:
    """Append one audit event and return it."""
    event = ReceiptEvent(**kwargs)
    config.events.append(event)
    return event


def _changed_payload(changed: List[ChangedField]) -> List[dict]:
    return [
        {"field": item.field, "from": item.from_value, "to": item.to_value}
        for item in changed
    ]


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _valid_reference_form(value: str) -> bool:
    """Check the shipment reference form SHP-YYYY-MMDD-NNNN (18 characters)."""
    text = value.strip()
    parts = text.split("-")
    if len(parts) != 4 or parts[0] != "SHP":
        return False
    if any(len(segment) != 4 or not segment.isdigit() for segment in parts[1:]):
        return False
    return len(text) == 18


def _valid_trailer_form(value: str) -> bool:
    text = value.strip()
    if not text.startswith("TR-") or len(text) != 7:
        return False
    return text[3:].isdigit()


def _valid_document_reference(value: str) -> bool:
    text = value.strip()
    return text.startswith("QDR-") and len(text) >= 8 and " " not in text


def _valid_site_code(value: str) -> bool:
    text = value.strip()
    parts = text.split("-")
    if len(parts) != 3:
        return False
    if len(parts[0]) != 2 or not parts[0].isalpha() or not parts[0].isupper():
        return False
    if len(parts[1]) != 1 or not parts[1].isalpha() or not parts[1].isupper():
        return False
    return len(parts[2]) == 4 and parts[2].isdigit()


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _live_confirmations(config: Database, case_reference: str) -> List[DeliveryConfirmation]:
    return [
        confirmation
        for confirmation in config.confirmations.values()
        if confirmation.case_reference == case_reference and confirmation.status == "confirmed"
    ]


def _find_by_reference(config: Database, reference: str):
    """Return (receipt, reference_status, retired_entry) for an exact reference."""
    # A current key of an active receipt always wins, even after the value was
    # released by an earlier void and reused by a fresh posting.
    for receipt in config.receipts.values():
        if receipt.shipment_reference == reference and receipt.record_state == "active":
            return receipt, "current", None

    # Otherwise the value still resolves only to the record that owns it as history.
    candidates = []
    for entry in config.retired_references:
        if entry.old_reference != reference:
            continue
        receipt = config.receipts.get(entry.receipt_id)
        if receipt is None:
            continue
        if entry.retirement_cause == "amended" and receipt.shipment_reference == reference:
            # The record answers to the value as its current key again; nothing to mark.
            continue
        candidates.append((entry.retired_at, entry, receipt))
    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1].receipt_id))
        _, entry, receipt = candidates[-1]
        return receipt, "retired", entry

    for receipt in config.receipts.values():
        if receipt.shipment_reference == reference:
            return receipt, "current", None
    return None, None, None


def _reference_taken(config: Database, reference: str) -> Optional[str]:
    """Return the receipt_id that already holds this reference in any live sense, if any."""
    for receipt in config.receipts.values():
        if receipt.shipment_reference == reference and receipt.record_state == "active":
            return receipt.receipt_id
    for entry in config.retired_references:
        if entry.old_reference == reference and entry.retirement_cause == "amended":
            receipt = config.receipts.get(entry.receipt_id)
            if receipt is not None and receipt.record_state == "active":
                return receipt.receipt_id
    return None


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _fixture_attachment(document_reference: str, attached_at: str) -> ReceiptAttachment:
    return ReceiptAttachment(
        attachment_revision=1,
        document_reference=document_reference,
        attached_at=attached_at,
        status="current",
        replaced_reason=None,
    )


def _opening_receipts() -> List[Receipt]:
    return [
        Receipt(
            receipt_id="RCV-2026-0712-0818",
            shipment_reference="SHP-2026-0712-4821",
            received_at="2026-07-12T04:55:00-05:00",
            trailer_number="TR-3381",
            carrier=Carrier(scac="PLRT", name=CARRIERS["PLRT"]),
            dock_door="Dock 4",
            case_count=180,
            pallet_count=6,
            commodity="cultured dairy",
            supplier_gate_string="Highmoor Creamery",
            supplier_site_code="MW-D-2214",
            declared_production_line="line 2",
            attachments=[_fixture_attachment("QDR-2026-0618-HM-03", "2026-07-12T04:55:00-05:00")],
            revision=1,
            record_state="active",
            posted_at="2026-07-12T04:55:00-05:00",
        ),
        Receipt(
            receipt_id="RCV-2026-0716-0913",
            shipment_reference="SHP-2026-0716-4821",
            received_at="2026-07-16T05:40:00-05:00",
            trailer_number="TR-3381",
            carrier=Carrier(scac="PLRT", name=CARRIERS["PLRT"]),
            dock_door="Dock 4",
            case_count=240,
            pallet_count=8,
            commodity="cultured dairy",
            supplier_gate_string="Highmoor Creamery",
            supplier_site_code="MW-D-2214",
            declared_production_line="line 3",
            attachments=[_fixture_attachment("QDR-2026-0618-HM-04", "2026-07-16T05:40:00-05:00")],
            revision=1,
            record_state="active",
            posted_at="2026-07-16T05:40:00-05:00",
        ),
        Receipt(
            receipt_id="RCV-2026-0716-0914",
            shipment_reference="SHP-2026-0716-4830",
            received_at="2026-07-16T07:25:00-05:00",
            trailer_number="TR-2210",
            carrier=Carrier(scac="NWCC", name=CARRIERS["NWCC"]),
            dock_door="Dock 4",
            case_count=96,
            pallet_count=4,
            commodity="cultured dairy",
            supplier_gate_string="Highmoor Creamery",
            supplier_site_code="MW-D-2271",
            declared_production_line="line 1",
            attachments=[_fixture_attachment("QDR-2026-0430-HC-02", "2026-07-16T07:25:00-05:00")],
            revision=1,
            record_state="active",
            posted_at="2026-07-16T07:25:00-05:00",
        ),
        Receipt(
            receipt_id="RCV-2026-0716-0920",
            shipment_reference="SHP-2026-0716-4820",
            received_at="2026-07-16T06:15:00-05:00",
            trailer_number="TR-1907",
            carrier=Carrier(scac="KRRF", name=CARRIERS["KRRF"]),
            dock_door="Dock 4",
            case_count=320,
            pallet_count=10,
            commodity="fresh produce",
            supplier_gate_string="Cedar Valley Produce",
            supplier_site_code="MN-P-0442",
            declared_production_line=None,
            attachments=[_fixture_attachment("QDR-2026-0701-CV-01", "2026-07-16T06:15:00-05:00")],
            revision=1,
            record_state="active",
            posted_at="2026-07-16T06:15:00-05:00",
        ),
        Receipt(
            receipt_id="RCV-2026-0717-0951",
            shipment_reference="SHP-2026-0717-4919",
            received_at="2026-07-17T04:20:00-05:00",
            trailer_number="TR-3764",
            carrier=Carrier(scac="HWYV", name=CARRIERS["HWYV"]),
            dock_door="Dock 4",
            case_count=132,
            pallet_count=5,
            commodity="cultured dairy",
            supplier_gate_string="Highmoor Creamery Co-op",
            supplier_site_code="MW-D-2271",
            declared_production_line="line 2",
            attachments=[_fixture_attachment("QDR-2026-0430-HC-02", "2026-07-17T04:20:00-05:00")],
            revision=2,
            record_state="active",
            posted_at="2026-07-17T04:20:00-05:00",
        ),
        Receipt(
            receipt_id="RCV-2026-0718-0967",
            shipment_reference="SHP-2026-0718-5033",
            received_at="2026-07-18T03:30:00-05:00",
            trailer_number="TR-4102",
            carrier=Carrier(scac="PLRT", name=CARRIERS["PLRT"]),
            dock_door="Dock 4",
            case_count=150,
            pallet_count=5,
            commodity="cultured dairy",
            supplier_gate_string="Highmoor Creamery",
            supplier_site_code="MW-D-2214",
            declared_production_line="line 3",
            attachments=[_fixture_attachment("QDR-2026-0708-HM-05", "2026-07-18T03:30:00-05:00")],
            revision=1,
            record_state="active",
            posted_at="2026-07-18T03:30:00-05:00",
        ),
        Receipt(
            receipt_id="RCV-2026-0719-1022",
            shipment_reference="SHP-2026-0719-5107",
            received_at="2026-07-19T02:10:00-05:00",
            trailer_number="TR-2880",
            carrier=Carrier(scac="NWCC", name=CARRIERS["NWCC"]),
            dock_door="Dock 4",
            case_count=210,
            pallet_count=7,
            commodity="chilled juice",
            supplier_gate_string="Meadowbrook Dairy Cooperative",
            supplier_site_code="WI-D-3391",
            declared_production_line="line 4",
            attachments=[_fixture_attachment("QDR-2026-0711-MB-02", "2026-07-19T02:10:00-05:00")],
            revision=1,
            record_state="active",
            posted_at="2026-07-19T02:10:00-05:00",
        ),
    ]


def _opening_amendment() -> ReceiptAmendment:
    return ReceiptAmendment(
        amendment_id="AMD-2026-0717-0004",
        receipt_id="RCV-2026-0717-0951",
        revision=2,
        reason_code="incorrect_pallet_count",
        changed_fields=[ChangedField(field="pallet_count", from_value=6, to_value=5)],
        note="Pallets recounted at the door",
        amended_at="2026-07-17T09:15:00-05:00",
    )


def _opening_retirement() -> RetiredShipmentReference:
    return RetiredShipmentReference(
        old_reference="SHP-2026-0717-4991",
        receipt_id="RCV-2026-0717-0951",
        retirement_cause="amended",
        retired_at="2026-07-17T09:15:00-05:00",
        amendment_id="AMD-2026-0717-0004",
    )


def _opening_events() -> List[ReceiptEvent]:
    receipts = {receipt.receipt_id: receipt for receipt in _opening_receipts()}
    events: List[ReceiptEvent] = []
    for receipt in receipts.values():
        events.append(
            ReceiptEvent(
                event_type="posted",
                receipt_id=receipt.receipt_id,
                at=receipt.posted_at,
                revision=1,
                shipment_reference=(
                    "SHP-2026-0717-4991"
                    if receipt.receipt_id == "RCV-2026-0717-0951"
                    else receipt.shipment_reference
                ),
                received_at=receipt.received_at,
                document_reference=receipt.attachments[0].document_reference,
            )
        )
    events.append(
        ReceiptEvent(
            event_type="amended",
            receipt_id="RCV-2026-0717-0951",
            at="2026-07-17T09:15:00-05:00",
            amendment_id="AMD-2026-0717-0004",
            revision=2,
            reason_code="incorrect_pallet_count",
            changed_fields=[ChangedField(field="pallet_count", from_value=6, to_value=5)],
            note="Pallets recounted at the door",
        )
    )
    events.append(
        ReceiptEvent(
            event_type="reference_retired",
            receipt_id="RCV-2026-0717-0951",
            at="2026-07-17T09:15:00-05:00",
            old_reference="SHP-2026-0717-4991",
            retirement_cause="amended",
            amendment_id="AMD-2026-0717-0004",
        )
    )
    events.sort(key=lambda item: item.at)
    return events


def _opening_world() -> dict:
    receipts = _opening_receipts()
    amendment = _opening_amendment()
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "receipts": {receipt.receipt_id: receipt for receipt in receipts},
        "amendments": {amendment.amendment_id: amendment},
        "confirmations": {},
        "retired_references": [_opening_retirement()],
        "events": _opening_events(),
        "receipt_seq": 7,
        "amendment_seq": 4,
        "confirmation_seq": 0,
    }


# ---------------------------------------------------------------------------
# Authoring validator
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants Seed and Advance could break."""
    after_receipts = after.get("receipts", {}) or {}
    after_amendments = after.get("amendments", {}) or {}
    after_confirmations = after.get("confirmations", {}) or {}
    after_retired = after.get("retired_references", []) or []
    before_receipts = before.get("receipts", {}) or {}

    # Receipt rows must be stored under their own identifier.
    for key, row in after_receipts.items():
        if row.get("receipt_id") != key:
            raise ValueError(
                f"receipts[{key!r}].receipt_id is {row.get('receipt_id')!r}; "
                f"a receipt must be stored under its own receipt_id {key!r}."
            )
        attachments = row.get("attachments", []) or []
        current = [item for item in attachments if item.get("status") == "current"]
        if len(current) != 1:
            raise ValueError(
                f"receipts[{key!r}].attachments must hold exactly one current revision; "
                f"found {len(current)}. Keep earlier revisions with status 'replaced'."
            )
        numbering = [item.get("attachment_revision") for item in attachments]
        if numbering != list(range(1, len(attachments) + 1)):
            raise ValueError(
                f"receipts[{key!r}].attachments must be numbered 1..N in append order; "
                f"found {numbering}."
            )

    # One active receipt per shipment reference.
    seen: Dict[str, str] = {}
    for key, row in after_receipts.items():
        if row.get("record_state") != "active":
            continue
        reference = row.get("shipment_reference")
        if reference in seen:
            raise ValueError(
                f"receipts[{key!r}].shipment_reference {reference!r} is already the current "
                f"reference of receipts[{seen[reference]!r}]; an active reference must be unique."
            )
        seen[reference] = key

    # Amendment-retired references stay bound to an active receipt.
    for entry in after_retired:
        owner = after_receipts.get(entry.get("receipt_id"))
        if owner is None:
            raise ValueError(
                f"retired_references entry {entry.get('old_reference')!r} points at unknown "
                f"receipt_id {entry.get('receipt_id')!r}."
            )
        amendment_id = entry.get("amendment_id")
        if entry.get("retirement_cause") == "amended":
            if amendment_id not in after_amendments:
                raise ValueError(
                    f"retired_references entry {entry.get('old_reference')!r} names unknown "
                    f"amendment_id {amendment_id!r}; an amended retirement needs its amendment."
                )
            amendment = after_amendments[amendment_id]
            if amendment.get("receipt_id") != entry.get("receipt_id"):
                raise ValueError(
                    f"amendment {amendment_id!r} belongs to receipt "
                    f"{amendment.get('receipt_id')!r}, not {entry.get('receipt_id')!r}."
                )
        if (
            entry.get("retirement_cause") == "amended"
            and owner.get("record_state") == "active"
            and entry.get("old_reference") == owner.get("shipment_reference")
        ):
            raise ValueError(
                f"receipts[{entry.get('receipt_id')!r}] lists {entry.get('old_reference')!r} as "
                f"retired by amendment but still answers to it as its current shipment_reference; "
                f"an amended-retired key must differ from the active current key."
            )

    # Amendments must belong to a known receipt and match its revision numbering.
    for key, amendment in after_amendments.items():
        if amendment.get("amendment_id") != key:
            raise ValueError(
                f"amendments[{key!r}].amendment_id is {amendment.get('amendment_id')!r}; "
                f"store each amendment under its own amendment_id {key!r}."
            )
        owner = after_receipts.get(amendment.get("receipt_id"))
        if owner is None:
            raise ValueError(
                f"amendments[{key!r}].receipt_id {amendment.get('receipt_id')!r} names no receipt."
            )
        revision = amendment.get("revision")
        if not isinstance(revision, int) or revision < 2 or revision > owner.get("revision", 1):
            raise ValueError(
                f"amendments[{key!r}].revision must be between 2 and the receipt revision "
                f"{owner.get('revision', 1)}; got {revision!r}."
            )
        if amendment.get("reason_code") not in AMENDMENT_REASONS:
            raise ValueError(
                f"amendments[{key!r}].reason_code {amendment.get('reason_code')!r} is not one of "
                f"{AMENDMENT_REASONS}."
            )

    # Confirmations must point at a known receipt and honour one live row per case.
    live: Dict[str, str] = {}
    for key, confirmation in after_confirmations.items():
        if confirmation.get("confirmation_id") != key:
            raise ValueError(
                f"confirmations[{key!r}].confirmation_id is {confirmation.get('confirmation_id')!r}; "
                f"store each confirmation under its own confirmation_id {key!r}."
            )
        if confirmation.get("receipt_id") not in after_receipts:
            raise ValueError(
                f"confirmations[{key!r}].receipt_id {confirmation.get('receipt_id')!r} names no receipt."
            )
        supersedes = confirmation.get("supersedes_confirmation_id")
        if supersedes is not None and supersedes not in after_confirmations:
            raise ValueError(
                f"confirmations[{key!r}].supersedes_confirmation_id {supersedes!r} names no confirmation."
            )
        if confirmation.get("status") == "confirmed":
            case = confirmation.get("case_reference")
            if case in live:
                raise ValueError(
                    f"confirmations[{key!r}] and confirmations[{live[case]!r}] are both confirmed "
                    f"for case_reference {case!r}; at most one live confirmation per case."
                )
            live[case] = key

    # Existing rows keep their identifier and their posting time.
    if mode == "advance":
        for key, before_row in before_receipts.items():
            after_row = after_receipts.get(key)
            if after_row is None:
                raise ValueError(
                    f"receipts[{key!r}] was removed by an external effect; receipts are retained."
                )
            if after_row.get("posted_at") != before_row.get("posted_at"):
                raise ValueError(
                    f"receipts[{key!r}].posted_at is immutable ({before_row.get('posted_at')!r}); "
                    f"external effects may not rewrite posting history."
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class TraceWaybills:
    """Receipt index for the Dock 4 cold warehouse."""

    def __init__(self, config: dict):
        if config:
            self.config = Database(**config)
        else:
            self.config = Database(**_opening_world())

    # -- read tools --------------------------------------------------------

    @tool
    def lookup_receipt_by_shipment_reference(
        self,
        shipment_reference: Annotated[
            str,
            Field(description="Exact shipment identifier from the carrier paperwork or advance ship notice, form SHP-YYYY-MMDD-NNNN; one value, no wildcards, at most 64 characters."),
        ],
    ) -> dict:
        """Resolve one exact shipment reference to the single delivery record behind it.

        Matching is exact: no prefix, suffix, substring, fuzzy or case-insensitive
        comparison. A reference currently carried by an active receipt returns
        match=matched with reference_status=current. A reference this index no longer
        answers to (replaced by a correction, or released by a void) returns
        match=matched with reference_status=retired, a retired_reference block and the
        same receipt record, so a mis-keyed or cancelled key resolves only to its own
        record. Any value matching nothing returns the identical match=no_match shape
        with receipt=null, naming no other shipment.

        Args:
            shipment_reference: Exact shipment identifier from the upstream exception
                alert or paperwork, form SHP-YYYY-MMDD-NNNN. Blank, wildcard-bearing or
                over-long values are refused as invalid_lookup rather than searched.

        Returns:
            match (matched or no_match), reference_status (current, retired or null), the
            receipt summary with its current attached document, and for a retired key a
            retired_reference block with its cause and amendment id. Refusals carry an
            error object with code invalid_lookup.
        """
        if not isinstance(shipment_reference, str):
            return _error(
                "invalid_lookup",
                "shipment_reference must be a single exact text value.",
                "shipment_reference",
            )
        reference = shipment_reference.strip()
        if not reference:
            return _error(
                "invalid_lookup",
                "shipment_reference must not be blank.",
                "shipment_reference",
            )
        if len(reference) > 64:
            return _error(
                "invalid_lookup",
                "shipment_reference must be at most 64 characters.",
                "shipment_reference",
            )
        if _has_wildcard(reference):
            return _error(
                "invalid_lookup",
                "shipment_reference must be a single exact value without wildcard characters.",
                "shipment_reference",
            )

        receipt, status, retired = _find_by_reference(self.config, reference)
        if receipt is None:
            return {"match": "no_match", "reference_status": None, "receipt": None, "retired_reference": None}

        payload = {
            "match": "matched",
            "reference_status": status,
            "receipt": _receipt_summary(receipt),
            "retired_reference": None,
        }
        if retired is not None:
            payload["retired_reference"] = {
                "old_reference": retired.old_reference,
                "retirement_cause": retired.retirement_cause,
                "retired_at": retired.retired_at,
                "amendment_id": retired.amendment_id,
            }
        return payload

    @tool
    def search_receipts(
        self,
        from_date: Annotated[
            str,
            Field(description="Inclusive lower bound of the receipt-date window as a local America/Chicago date, YYYY-MM-DD."),
        ],
        to_date: Annotated[
            str,
            Field(description="Inclusive upper bound of the receipt-date window as a local America/Chicago date, YYYY-MM-DD; the inclusive window may hold at most 7 calendar days and may not end after the current local date."),
        ],
        supplier_site_code: Annotated[
            Optional[str],
            Field(description="Exact site code captured at the gate, form AA-A-9999; supply this or supplier_gate_string (or both)."),
        ] = None,
        supplier_gate_string: Annotated[
            Optional[str],
            Field(description="Exact supplier name as captured at the gate, matched after trimming and case folding, minimum 4 characters; supply this or supplier_site_code (or both)."),
        ] = None,
        dock_door: Annotated[
            Optional[Literal["Dock 1", "Dock 2", "Dock 3", "Dock 4", "Dock 5", "Dock 6"]],
            Field(description="Optional narrowing to one unloading door."),
        ] = None,
    ) -> dict:
        """List one supplier's receipts inside a short date window to recover the right reference.

        This is the only enumeration path in the index and it is deliberately composite:
        it needs a bounded date window plus at least one exact supplier criterion, and it
        never reveals how many receipts the warehouse holds. Voided postings are omitted;
        they stay readable by receipt_id or by their retired reference.

        Args:
            from_date: Inclusive lower bound, local America/Chicago date YYYY-MM-DD.
            to_date: Inclusive upper bound, local date YYYY-MM-DD; the inclusive window may
                hold at most 7 calendar days and may not end after the current local date.
            supplier_site_code: Exact site code captured at the gate, form AA-A-9999.
            supplier_gate_string: Exact gate name, trimmed and case folded, at least 4
                characters. Supply this or supplier_site_code, or both to intersect them.
            dock_door: Optional door narrowing (Dock 1 through Dock 6).

        Returns:
            returned (rows in this response), has_more (true when the cap cut the list) and
            results rows ordered by received_at descending, each with receipt_id,
            shipment_reference, received_at, received_date_local, trailer_number,
            carrier_scac, case_count, supplier_gate_string, supplier_site_code and revision.
        """
        if not isinstance(from_date, str) or not isinstance(to_date, str):
            return _error(
                "date_window_invalid",
                "from_date and to_date must be local dates in YYYY-MM-DD form.",
                "from_date",
            )
        start = _parse_local_date(from_date)
        end = _parse_local_date(to_date)
        today = _now_local_date(self.config)
        if start is None or end is None:
            return _error(
                "date_window_invalid",
                f"Dates must be local America/Chicago dates in YYYY-MM-DD form; current local date is {today.isoformat()}.",
                "from_date" if start is None else "to_date",
            )
        if start > end:
            return _error(
                "date_window_invalid",
                "from_date must not be later than to_date.",
                "from_date",
            )
        if (end - start).days > 6:
            return _error(
                "date_window_invalid",
                "The inclusive window may span at most 7 calendar days.",
                "to_date",
            )
        if end > today:
            return _error(
                "date_window_invalid",
                f"to_date must not be later than {today.isoformat()}.",
                "to_date",
            )
        if dock_door is not None and dock_door not in DOCK_DOORS:
            return _error(
                "invalid_lookup",
                "dock_door must be one of the six Northfield dock doors.",
                "dock_door",
            )

        site_code: Optional[str] = None
        gate: Optional[str] = None
        if supplier_site_code is not None and not isinstance(supplier_site_code, str):
            return _error(
                "invalid_lookup",
                "supplier_site_code must be a single exact text value.",
                "supplier_site_code",
            )
        if supplier_gate_string is not None and not isinstance(supplier_gate_string, str):
            return _error(
                "invalid_lookup",
                "supplier_gate_string must be a single exact text value.",
                "supplier_gate_string",
            )
        if isinstance(supplier_site_code, str):
            candidate = supplier_site_code.strip()
            if _has_wildcard(candidate):
                return _error(
                    "invalid_lookup",
                    "supplier_site_code must be one exact value without wildcard characters.",
                    "supplier_site_code",
                )
            if candidate:
                if not _valid_site_code(candidate):
                    return _error(
                        "invalid_lookup",
                        "supplier_site_code must be an exact site code in form AA-A-9999.",
                        "supplier_site_code",
                    )
                site_code = candidate
        if isinstance(supplier_gate_string, str):
            candidate = supplier_gate_string.strip()
            if _has_wildcard(candidate):
                return _error(
                    "invalid_lookup",
                    "supplier_gate_string must be one exact value without wildcard characters.",
                    "supplier_gate_string",
                )
            if candidate:
                if len(candidate) < 4:
                    return _error(
                        "invalid_lookup",
                        "supplier_gate_string must hold at least 4 characters; name the supplier as captured at the gate.",
                        "supplier_gate_string",
                    )
                gate = candidate.casefold()

        if site_code is None and gate is None:
            return _error(
                "supplier_required",
                "Supply supplier_site_code or supplier_gate_string (or both) together with the date window.",
                "supplier_site_code",
            )

        matched: List[Receipt] = []
        for receipt in self.config.receipts.values():
            if receipt.record_state != "active":
                continue
            received = _parse_instant(receipt.received_at)
            if received is None:
                continue
            day = _local_date(received)
            if day < start or day > end:
                continue
            if dock_door is not None and receipt.dock_door != dock_door:
                continue
            if site_code is not None and receipt.supplier_site_code != site_code:
                continue
            if gate is not None and receipt.supplier_gate_string.strip().casefold() != gate:
                continue
            matched.append(receipt)

        matched.sort(
            key=lambda item: (_parse_instant(item.received_at), item.receipt_id),
            reverse=True,
        )
        rows = matched[:SEARCH_LIMIT]
        return {
            "returned": len(rows),
            "has_more": len(matched) > SEARCH_LIMIT,
            "results": [_receipt_row(receipt) for receipt in rows],
        }

    @tool
    def read_receipt(
        self,
        receipt_id: Annotated[
            str,
            Field(description="Receipt identifier RCV-YYYY-MMDD-NNNN obtained from a lookup, a search row or a confirmation handoff."),
        ],
    ) -> dict:
        """Read one delivery record in full by its stable receipt identifier.

        Voided records return the same shape with record_state=voided so the
        post-cancellation state stays inspectable. The ordered attachments array shows
        every attached quality-document reference revision with its status, so a replaced
        reference stays visible next to the current one.

        Args:
            receipt_id: Receipt identifier RCV-YYYY-MMDD-NNNN from a lookup, a search row
                or a confirmation handoff.

        Returns:
            receipt (all receipt facts with current_document), attachments (every revision
            with status and replaced_reason), amendments (id, revision, reason code, when),
            confirmations (id, case reference, status) and retired_references. Refusals
            carry an error object with code not_found.
        """
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return _error(
                "not_found",
                "No receipt exists with that receipt_id.",
                "receipt_id",
            )
        receipt = self.config.receipts.get(receipt_id.strip())
        if receipt is None:
            return _error(
                "not_found",
                "No receipt exists with that receipt_id.",
                "receipt_id",
            )

        amendments = sorted(
            (
                entry
                for entry in self.config.amendments.values()
                if entry.receipt_id == receipt.receipt_id
            ),
            key=lambda entry: entry.revision,
        )
        confirmations = sorted(
            (
                entry
                for entry in self.config.confirmations.values()
                if entry.receipt_id == receipt.receipt_id
            ),
            key=lambda entry: entry.confirmation_id,
        )
        retired = [
            {
                "old_reference": entry.old_reference,
                "retirement_cause": entry.retirement_cause,
                "retired_at": entry.retired_at,
                "amendment_id": entry.amendment_id,
            }
            for entry in self.config.retired_references
            if entry.receipt_id == receipt.receipt_id
        ]
        return {
            "receipt": _receipt_summary(receipt),
            "attachments": _attachment_list(receipt),
            "amendments": [
                {
                    "amendment_id": entry.amendment_id,
                    "revision": entry.revision,
                    "reason_code": entry.reason_code,
                    "amended_at": entry.amended_at,
                }
                for entry in amendments
            ],
            "confirmations": [
                {
                    "confirmation_id": entry.confirmation_id,
                    "case_reference": entry.case_reference,
                    "status": entry.status,
                    "confirmed_at": entry.confirmed_at,
                    "invalidated_reason": entry.invalidated_reason,
                }
                for entry in confirmations
            ],
            "retired_references": retired,
        }

    @tool
    def read_receipt_history(
        self,
        receipt_id: Annotated[
            str,
            Field(description="Receipt identifier RCV-YYYY-MMDD-NNNN obtained from a lookup, a search row or a confirmation handoff."),
        ],
    ) -> dict:
        """Show the chronological audit of one receipt: posting, corrections, confirmations and void.

        Every event of the receipt is replayed in ascending time order with its own detail
        block, so a corrected posting and an untouched one are independently inspectable.
        Voided receipts keep their complete history.

        Args:
            receipt_id: Receipt identifier RCV-YYYY-MMDD-NNNN from a lookup, a search row
                or a confirmation handoff.

        Returns:
            receipt_id, revision, record_state and an events array in ascending time order;
            each event carries event_type, at and a detail block (posting facts, amendment
            changed_fields as {field, from, to}, attachment replacements, confirmation
            events, retired references and the void reason). Refusals carry an error object
            with code not_found.
        """
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return _error(
                "not_found",
                "No receipt exists with that receipt_id.",
                "receipt_id",
            )
        receipt = self.config.receipts.get(receipt_id.strip())
        if receipt is None:
            return _error(
                "not_found",
                "No receipt exists with that receipt_id.",
                "receipt_id",
            )

        rows = [
            event for event in self.config.events if event.receipt_id == receipt.receipt_id
        ]
        rows.sort(key=lambda event: (_parse_instant(event.at) or datetime(1970, 1, 1, tzinfo=timezone.utc)))

        events: List[dict] = []
        for event in rows:
            kind = event.event_type
            if kind == "posted":
                detail = {
                    "revision": event.revision,
                    "shipment_reference": event.shipment_reference,
                    "received_at": event.received_at,
                    "document_reference": event.document_reference,
                }
            elif kind == "amended":
                detail = {
                    "amendment_id": event.amendment_id,
                    "revision": event.revision,
                    "reason_code": event.reason_code,
                    "changed_fields": _changed_payload(event.changed_fields),
                    "note": event.note,
                }
            elif kind == "attachment_replaced":
                detail = {
                    "attachment_revision": event.attachment_revision,
                    "document_reference": event.document_reference,
                    "replaced_reason": event.reason_code,
                }
            elif kind == "confirmation_recorded":
                detail = {
                    "confirmation_id": event.confirmation_id,
                    "case_reference": event.case_reference,
                    "expected_trailer": event.expected_trailer,
                    "expected_delivery_date": event.expected_delivery_date,
                    "status": event.status,
                }
            elif kind in ("confirmation_stale", "confirmation_superseded", "confirmation_withdrawn"):
                detail = {
                    "confirmation_id": event.confirmation_id,
                    "case_reference": event.case_reference,
                    "invalidated_reason": event.invalidated_reason,
                }
            elif kind == "reference_retired":
                detail = {
                    "old_reference": event.old_reference,
                    "retirement_cause": event.retirement_cause,
                }
            elif kind == "voided":
                detail = {"reason": event.reason_code}
            else:
                detail = {"note": event.note}
            events.append({"event_type": kind, "at": event.at, "detail": detail})

        return {
            "receipt_id": receipt.receipt_id,
            "revision": receipt.revision,
            "record_state": receipt.record_state,
            "events": events,
        }
    # -- write tools -------------------------------------------------------

    @tool
    def post_receipt(
        self,
        shipment_reference: Annotated[str, Field(description="Shipment identifier from the carrier paperwork or advance ship notice, form SHP-YYYY-MMDD-NNNN; becomes the exact key the alert lookup accepts.")],
        received_at: Annotated[str, Field(description="Actual unload timestamp at this dock as ISO 8601 with an offset, for example 2026-07-16T05:40:00-05:00; must not be later than the current time and is kept at minute precision in America/Chicago.")],
        trailer_number: Annotated[str, Field(description="Carrier equipment number from the paperwork, form TR-nnnn; not unique across receipts.")],
        carrier_scac: Annotated[Literal["PLRT", "NWCC", "KRRF", "HWYV"], Field(description="Carrier SCAC: PLRT (PolarLine Refrigerated Transport), NWCC (Northwind Cold Carriers), KRRF (Kodiak Reefer Lines) or HWYV (Heartland Way Logistics).")],
        dock_door: Annotated[Literal["Dock 1", "Dock 2", "Dock 3", "Dock 4", "Dock 5", "Dock 6"], Field(description="Unloading door; Dock 4 is the cold case dock.")],
        case_count: Annotated[int, Field(description="Cases received, integer at least 1.")],
        pallet_count: Annotated[int, Field(description="Pallets received, integer at least 1.")],
        commodity: Annotated[Literal["cultured dairy", "fresh produce", "frozen bakery", "chilled juice"], Field(description="Receipt-declared product description carried from the paperwork; no eligibility meaning.")],
        supplier_gate_string: Annotated[str, Field(description="Supplier name exactly as printed or spoken at the gate; stored verbatim and never treated as a supplier identity.")],
        supplier_site_code: Annotated[str, Field(description="Site code printed on the delivery paperwork, form AA-A-9999; form-checked only, never validated against a supplier directory.")],
        document_reference: Annotated[str, Field(description="Quality-document reference attached to the delivery, form QDR-...; stored as attachment revision 1 with status current.")],
        declared_production_line: Annotated[
            Optional[str],
            Field(description="Production or packing line printed on the supplier paperwork, for example 'line 3'; pass null when the paperwork states none."),
        ] = None,
    ) -> dict:
        """Post a delivery just unloaded at a Northfield dock door as a receipt record.

        The new receipt becomes resolvable by its exact shipment reference and can then be
        confirmed, corrected or voided. The attached quality-document reference is stored
        as attachment revision 1 and is not interpreted here. A reference already carried
        by another active receipt, or retired by another receipt's correction, is refused.

        Args:
            shipment_reference: SHP-YYYY-MMDD-NNNN from the carrier paperwork; exact key.
            received_at: Unload instant, ISO 8601 with offset, not later than now.
            trailer_number: TR-nnnn equipment number from the paperwork.
            carrier_scac: PLRT, NWCC, KRRF or HWYV; the carrier name is derived.
            dock_door: Dock 1 through Dock 6 (Dock 4 is the cold case dock).
            case_count: Cases received, integer at least 1.
            pallet_count: Pallets received, integer at least 1.
            commodity: cultured dairy, fresh produce, frozen bakery or chilled juice.
            supplier_gate_string: Supplier name exactly as captured at the gate.
            supplier_site_code: Site code in form AA-A-9999, form-checked only.
            document_reference: Quality-document reference QDR-... attached at receipt.
            declared_production_line: Optional line printed on the paperwork, or null.

        Returns:
            The receipt summary with receipt_id, current_document, revision 1, record_state
            active and posted_at, ready for confirm_delivery_match. Refusals carry an error
            object with code reference_collision, invalid_field_value or invalid_received_at.
        """
        for name, value in (("shipment_reference", shipment_reference), ("trailer_number", trailer_number), ("supplier_gate_string", supplier_gate_string), ("supplier_site_code", supplier_site_code), ("document_reference", document_reference)):
            if not isinstance(value, str):
                return _error("invalid_field_value", f"{name} must be text.", name)
        if not isinstance(carrier_scac, str) or carrier_scac.strip() not in CARRIERS:
            return _error("invalid_field_value", "carrier_scac must be PLRT, NWCC, KRRF or HWYV.", "carrier_scac")
        if not isinstance(dock_door, str) or dock_door.strip() not in DOCK_DOORS:
            return _error("invalid_field_value", "dock_door must be one of the six Northfield dock doors.", "dock_door")
        if not isinstance(commodity, str) or commodity.strip() not in COMMODITIES:
            return _error("invalid_field_value", "commodity must be one of the four receipt commodity labels.", "commodity")
        if not _is_int(case_count) or case_count < 1:
            return _error("invalid_field_value", "case_count must be an integer of at least 1.", "case_count")
        if not _is_int(pallet_count) or pallet_count < 1:
            return _error("invalid_field_value", "pallet_count must be an integer of at least 1.", "pallet_count")
        if declared_production_line is not None and not isinstance(declared_production_line, str):
            return _error("invalid_field_value", "declared_production_line must be text or null.", "declared_production_line")

        reference = shipment_reference.strip()
        if not _valid_reference_form(reference):
            return _error("invalid_field_value", "shipment_reference must be a single exact value in form SHP-YYYY-MMDD-NNNN.", "shipment_reference")
        trailer = trailer_number.strip()
        if not _valid_trailer_form(trailer):
            return _error("invalid_field_value", "trailer_number must be in form TR-nnnn.", "trailer_number")
        gate = supplier_gate_string.strip()
        if not gate:
            return _error("invalid_field_value", "supplier_gate_string must not be blank; record the name as captured at the gate.", "supplier_gate_string")
        site = supplier_site_code.strip()
        if not _valid_site_code(site):
            return _error("invalid_field_value", "supplier_site_code must be an exact site code in form AA-A-9999.", "supplier_site_code")
        document = document_reference.strip()
        if not _valid_document_reference(document):
            return _error("invalid_field_value", "document_reference must be a quality-document reference in form QDR-....", "document_reference")
        now_dt = _now(self.config)
        received = _parse_instant(received_at)
        if received is None:
            return _error("invalid_received_at", "received_at must be an ISO 8601 timestamp with an offset, for example 2026-07-16T05:40:00-05:00.", "received_at")
        if received > now_dt:
            return _error("invalid_received_at", f"received_at must not be later than the current time {_display(now_dt)}.", "received_at")
        owner = _reference_taken(self.config, reference)
        if owner is not None:
            return _error("reference_collision", f"That shipment_reference already belongs to receipt {owner}.", "shipment_reference")

        posted_at = _display(now_dt)
        receipt_id = _next_id(self.config, "receipt")
        candidate = Receipt(
            receipt_id=receipt_id,
            shipment_reference=reference,
            received_at=_display(received),
            trailer_number=trailer,
            carrier=Carrier(scac=carrier_scac.strip(), name=CARRIERS[carrier_scac.strip()]),
            dock_door=dock_door.strip(),
            case_count=case_count,
            pallet_count=pallet_count,
            commodity=commodity.strip(),
            supplier_gate_string=gate,
            supplier_site_code=site,
            declared_production_line=(
                declared_production_line.strip() if isinstance(declared_production_line, str) and declared_production_line.strip() else None
            ),
            attachments=[
                ReceiptAttachment(
                    attachment_revision=1,
                    document_reference=document,
                    attached_at=posted_at,
                    status="current",
                    replaced_reason=None,
                )
            ],
            revision=1,
            record_state="active",
            posted_at=posted_at,
        )
        summary = _receipt_summary(candidate)
        self.config.receipts[receipt_id] = candidate
        _push_event(
            self.config,
            event_type="posted",
            receipt_id=receipt_id,
            at=posted_at,
            revision=1,
            shipment_reference=reference,
            received_at=candidate.received_at,
            document_reference=document,
        )
        return {"receipt": summary}

    @tool
    def confirm_delivery_match(
        self,
        receipt_id: Annotated[str, Field(description="Receipt identifier obtained from lookup_receipt_by_shipment_reference, search_receipts or read_receipt.")],
        expected_trailer: Annotated[str, Field(description="Trailer number stated on the alert or carrier paperwork, form TR-nnnn; validated against the receipt and refused when it disagrees.")],
        expected_delivery_date: Annotated[str, Field(description="Delivery date stated on the alert as a local America/Chicago date, YYYY-MM-DD; validated against the date of the receipt's received_at.")],
        case_reference: Annotated[str, Field(description="Identifier of the upstream exception case being connected to this delivery, for example A-7742; at most one live confirmation per value.")],
        supersedes_confirmation_id: Annotated[
            Optional[str],
            Field(description="Existing confirmation DCF-YYYY-MMDD-NNNN of the same case_reference to replace; required to move a case onto a different receipt."),
        ] = None,
    ) -> dict:
        """Record the trailer-and-date match of an alert case against one posted receipt.

        The caller's trailer and delivery date are checked against the posted record and a
        disagreement is refused, never stored. Confirming the same case again against the
        same receipt returns the existing confirmation with created=false; moving a case
        onto a different receipt needs supersedes_confirmation_id and withdraws the earlier
        confirmation. On success the handoff facts document control needs are released.

        Args:
            receipt_id: Receipt RCV-YYYY-MMDD-NNNN from a lookup, a search row or a read.
            expected_trailer: Trailer asserted by the operator, form TR-nnnn.
            expected_delivery_date: Delivery date asserted by the operator as a local
                America/Chicago date, YYYY-MM-DD.
            case_reference: Upstream exception case identifier, for example A-7742.
            supersedes_confirmation_id: Optional existing confirmation of the same case to
                replace; required to move a case onto a different receipt.

        Returns:
            created (true when a new confirmation was recorded), the confirmation with its
            id, status, timestamp and invalidation fields, and the handoff block (receipt
            facts, declared_production_line and quality_document) for document control.
            Refusals carry trailer_mismatch, delivery_date_mismatch, receipt_voided,
            case_conflict or invalid_supersession.
        """
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return _error("not_found", "No receipt exists with that receipt_id.", "receipt_id")
        receipt = self.config.receipts.get(receipt_id.strip())
        if receipt is None:
            return _error("not_found", "No receipt exists with that receipt_id.", "receipt_id")
        if receipt.record_state != "active":
            return _error("receipt_voided", f"Receipt {receipt.receipt_id} is voided and cannot be confirmed.", "receipt_id")
        if not isinstance(expected_trailer, str) or not expected_trailer.strip():
            return _error("trailer_mismatch", f"Receipt {receipt.receipt_id} was unloaded from trailer {receipt.trailer_number}, which does not match expected_trailer.", "expected_trailer")
        if expected_trailer.strip() != receipt.trailer_number:
            return _error("trailer_mismatch", f"Receipt {receipt.receipt_id} was unloaded from trailer {receipt.trailer_number}, which does not match expected_trailer.", "expected_trailer")
        if not isinstance(expected_delivery_date, str):
            return _error("delivery_date_mismatch", f"expected_delivery_date must be a local date in YYYY-MM-DD form; receipt {receipt.receipt_id} was received on {_local_date_str(receipt.received_at)}.", "expected_delivery_date")
        asserted = _parse_local_date(expected_delivery_date)
        if asserted is None:
            return _error("delivery_date_mismatch", f"expected_delivery_date must be a local date in YYYY-MM-DD form; receipt {receipt.receipt_id} was received on {_local_date_str(receipt.received_at)}.", "expected_delivery_date")
        if asserted.isoformat() != _local_date_str(receipt.received_at):
            return _error("delivery_date_mismatch", f"receipt {receipt.receipt_id} was received on {_local_date_str(receipt.received_at)}, which does not match expected_delivery_date.", "expected_delivery_date")
        if not isinstance(case_reference, str) or not case_reference.strip() or len(case_reference.strip()) > 64:
            return _error("invalid_case_reference", "case_reference must be the upstream case identifier, one non-blank value of at most 64 characters.", "case_reference")
        case = case_reference.strip()
        if supersedes_confirmation_id is not None and not isinstance(supersedes_confirmation_id, str):
            return _error("invalid_supersession", "supersedes_confirmation_id must be a confirmation identifier or omitted.", "supersedes_confirmation_id")

        live = _live_confirmations(self.config, case)
        on_this_receipt = [item for item in live if item.receipt_id == receipt.receipt_id]
        elsewhere = [item for item in live if item.receipt_id != receipt.receipt_id]

        superseded: Optional[DeliveryConfirmation] = None
        if elsewhere:
            if supersedes_confirmation_id is None or not supersedes_confirmation_id.strip():
                return _error(
                    "case_conflict",
                    f"Case {case} is already confirmed against receipt {elsewhere[0].receipt_id} by confirmation {elsewhere[0].confirmation_id}; pass supersedes_confirmation_id to move it.",
                    "supersedes_confirmation_id",
                )
            named = self.config.confirmations.get(supersedes_confirmation_id.strip())
            if named is None or named.case_reference != case or named.status != "confirmed":
                return _error(
                    "invalid_supersession",
                    f"supersedes_confirmation_id must name the live confirmation of case {case} being replaced ({elsewhere[0].confirmation_id}).",
                    "supersedes_confirmation_id",
                )
            if len(elsewhere) > 1 and named.confirmation_id != elsewhere[0].confirmation_id:
                return _error(
                    "invalid_supersession",
                    f"supersedes_confirmation_id must name the live confirmation of case {case} being replaced ({elsewhere[0].confirmation_id}).",
                    "supersedes_confirmation_id",
                )
            superseded = named
        elif on_this_receipt:
            existing = on_this_receipt[0]
            return {
                "created": False,
                "confirmation": _confirmation_dict(existing),
                "handoff": _handoff(receipt),
            }

        stale_prior: Optional[DeliveryConfirmation] = None
        if superseded is None:
            candidates = [
                item
                for item in self.config.confirmations.values()
                if item.receipt_id == receipt.receipt_id and item.case_reference == case and item.status == "stale"
            ]
            candidates.sort(key=lambda item: item.confirmation_id)
            if candidates:
                stale_prior = candidates[-1]

        now = _display(_now(self.config))
        confirmation_id = _next_id(self.config, "confirmation")
        link = superseded.confirmation_id if superseded is not None else (
            stale_prior.confirmation_id if stale_prior is not None else None
        )
        candidate = DeliveryConfirmation(
            confirmation_id=confirmation_id,
            receipt_id=receipt.receipt_id,
            case_reference=case,
            expected_trailer=expected_trailer.strip(),
            expected_delivery_date=asserted.isoformat(),
            status="confirmed",
            confirmed_at=now,
            invalidated_reason=None,
            supersedes_confirmation_id=link,
        )
        payload = _confirmation_dict(candidate)
        handoff = _handoff(receipt)

        if superseded is not None:
            superseded.status = "withdrawn"
            superseded.invalidated_reason = "wrong_receipt"
            _push_event(
                self.config,
                event_type="confirmation_withdrawn",
                receipt_id=superseded.receipt_id,
                at=now,
                confirmation_id=superseded.confirmation_id,
                case_reference=superseded.case_reference,
                status=superseded.status,
                invalidated_reason="wrong_receipt",
            )
        if stale_prior is not None:
            stale_prior.status = "superseded"
            _push_event(
                self.config,
                event_type="confirmation_superseded",
                receipt_id=stale_prior.receipt_id,
                at=now,
                confirmation_id=stale_prior.confirmation_id,
                case_reference=stale_prior.case_reference,
                status=stale_prior.status,
                invalidated_reason=stale_prior.invalidated_reason,
            )
        self.config.confirmations[confirmation_id] = candidate
        _push_event(
            self.config,
            event_type="confirmation_recorded",
            receipt_id=receipt.receipt_id,
            at=now,
            confirmation_id=confirmation_id,
            case_reference=case,
            expected_trailer=candidate.expected_trailer,
            expected_delivery_date=candidate.expected_delivery_date,
            status="confirmed",
            supersedes_confirmation_id=link,
        )
        return {"created": True, "confirmation": payload, "handoff": handoff}

    @tool
    def amend_receipt(
        self,
        receipt_id: Annotated[str, Field(description="Receipt identifier RCV-YYYY-MMDD-NNNN obtained from a lookup, a search row or a confirmation handoff.")],
        reason_code: Annotated[
            Literal[
                "mis_keyed_shipment_reference",
                "wrong_trailer",
                "incorrect_received_at",
                "incorrect_case_count",
                "incorrect_pallet_count",
                "wrong_supplier_site",
                "wrong_document_reference",
                "wrong_commodity",
                "wrong_declared_line",
                "wrong_dock_door",
            ],
            Field(description="Reason for the correction; it must name the kind of field being corrected."),
        ],
        changes: Annotated[
            Dict[str, Union[str, int, None]],
            Field(description="Object of owned mutable fields and their new values; allowed keys are shipment_reference, received_at, trailer_number, case_count, pallet_count, commodity, supplier_gate_string, supplier_site_code, declared_production_line, dock_door and document_reference."),
        ],
        note: Annotated[
            Optional[str],
            Field(description="Optional short explanation of the correction, stored on the amendment and shown in receipt history."),
        ] = None,
    ) -> dict:
        """Correct a transcription error on a posted receipt through a reasoned, revisioned amendment.

        The previous revision stays reconstructible from the amendment record. A changed
        shipment reference retires the old key against this same record only; a changed
        quality-document reference appends the next attachment revision and marks the prior
        one replaced; an amendment of the shipment reference, unload time, trailer or
        current document reference turns live confirmations stale so no downstream
        determination rests on a basis the index has since changed.

        Args:
            receipt_id: Receipt RCV-YYYY-MMDD-NNNN from a lookup, a search row or a read.
            reason_code: Reason for the correction; it must cover at least one field that
                actually changes.
            changes: New values keyed by owned mutable field. A document_reference change
                appends an attachment revision; it never edits the previous one.
            note: Optional explanation stored on the amendment.

        Returns:
            The updated receipt summary, the amendment (id, revision, reason_code,
            changed_fields as {field, from, to}, amended_at) and stale_confirmations with the
            field that invalidated each one. Refusals carry an error object with code
            field_not_owned, reason_field_mismatch, reference_collision or receipt_voided.
        """
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return _error("not_found", "No receipt exists with that receipt_id.", "receipt_id")
        receipt = self.config.receipts.get(receipt_id.strip())
        if receipt is None:
            return _error("not_found", "No receipt exists with that receipt_id.", "receipt_id")
        if receipt.record_state != "active":
            return _error("receipt_voided", f"Receipt {receipt.receipt_id} is voided; a cancelled posting cannot be amended.", "receipt_id")
        if not isinstance(reason_code, str) or reason_code.strip() not in AMENDMENT_REASONS:
            return _error("invalid_reason", f"reason_code must be one of {AMENDMENT_REASONS}.", "reason_code")
        reason = reason_code.strip()
        if not isinstance(changes, dict) or not changes:
            return _error("invalid_changes", "changes must be a non-empty object of owned mutable fields and their new values.", "changes")
        if note is not None and not isinstance(note, str):
            return _error("invalid_changes", "note must be text or null.", "note")
        for key in changes:
            if key in FOREIGN_FIELDS:
                return _error(
                    "field_not_owned",
                    f"This receipt index does not hold {key}, report revision status, approval status, test results, recipients or dispositions.",
                    f"changes.{key}",
                )
            if key not in MUTABLE_FIELDS and key != "document_reference":
                return _error(
                    "field_not_owned",
                    f"changes.{key} is not an owned field of a receipt; correctable fields are {MUTABLE_FIELDS + ['document_reference']}.",
                    f"changes.{key}",
                )

        now_dt = _now(self.config)
        now = _display(now_dt)
        current_doc = _current_attachment(receipt)
        current = {
            "shipment_reference": receipt.shipment_reference,
            "received_at": receipt.received_at,
            "trailer_number": receipt.trailer_number,
            "case_count": receipt.case_count,
            "pallet_count": receipt.pallet_count,
            "commodity": receipt.commodity,
            "supplier_gate_string": receipt.supplier_gate_string,
            "supplier_site_code": receipt.supplier_site_code,
            "declared_production_line": receipt.declared_production_line,
            "dock_door": receipt.dock_door,
            "document_reference": current_doc.document_reference if current_doc is not None else None,
        }

        applied: Dict[str, Union[str, int, None]] = {}
        for key, value in changes.items():
            if key == "shipment_reference":
                if not isinstance(value, str):
                    return _error("invalid_field_value", "shipment_reference must be text.", "changes.shipment_reference")
                candidate_reference = value.strip()
                if not _valid_reference_form(candidate_reference):
                    return _error("invalid_field_value", "shipment_reference must be a single exact value in form SHP-YYYY-MMDD-NNNN.", "changes.shipment_reference")
                owner = _reference_taken(self.config, candidate_reference)
                if owner is not None and owner != receipt.receipt_id:
                    return _error("reference_collision", f"That shipment_reference already belongs to receipt {owner}.", "changes.shipment_reference")
                applied[key] = candidate_reference
            elif key == "received_at":
                if not isinstance(value, str):
                    return _error("invalid_field_value", "received_at must be an ISO 8601 timestamp with an offset.", "changes.received_at")
                parsed = _parse_instant(value)
                if parsed is None:
                    return _error("invalid_field_value", "received_at must be an ISO 8601 timestamp with an offset, for example 2026-07-16T05:40:00-05:00.", "changes.received_at")
                if parsed > now_dt:
                    return _error("invalid_received_at", f"received_at must not be later than the current time {now}.", "changes.received_at")
                stored = _parse_instant(receipt.received_at)
                if stored is not None and abs((parsed - stored).total_seconds()) > 72 * 3600:
                    return _error("received_at_out_of_range", f"received_at may move at most 72 hours from the stored value {receipt.received_at}; post a new receipt instead.", "changes.received_at")
                applied[key] = _display(parsed)
            elif key == "trailer_number":
                if not isinstance(value, str) or not _valid_trailer_form(value.strip()):
                    return _error("invalid_field_value", "trailer_number must be in form TR-nnnn.", "changes.trailer_number")
                applied[key] = value.strip()
            elif key in ("case_count", "pallet_count"):
                if not _is_int(value) or value < 1:
                    return _error("invalid_field_value", f"{key} must be an integer of at least 1.", f"changes.{key}")
                applied[key] = value
            elif key == "commodity":
                if not isinstance(value, str) or value.strip() not in COMMODITIES:
                    return _error("invalid_field_value", "commodity must be one of the four receipt commodity labels.", "changes.commodity")
                applied[key] = value.strip()
            elif key == "supplier_gate_string":
                if not isinstance(value, str) or not value.strip():
                    return _error("invalid_field_value", "supplier_gate_string must be the non-blank name captured at the gate.", "changes.supplier_gate_string")
                applied[key] = value.strip()
            elif key == "supplier_site_code":
                if not isinstance(value, str) or not _valid_site_code(value.strip()):
                    return _error("invalid_field_value", "supplier_site_code must be an exact site code in form AA-A-9999.", "changes.supplier_site_code")
                applied[key] = value.strip()
            elif key == "declared_production_line":
                if value is None:
                    applied[key] = None
                elif isinstance(value, str):
                    applied[key] = value.strip() if value.strip() else None
                else:
                    return _error("invalid_field_value", "declared_production_line must be text or null.", "changes.declared_production_line")
            elif key == "dock_door":
                if not isinstance(value, str) or value.strip() not in DOCK_DOORS:
                    return _error("invalid_field_value", "dock_door must be one of the six Northfield dock doors.", "changes.dock_door")
                applied[key] = value.strip()
            elif key == "document_reference":
                if not isinstance(value, str) or not _valid_document_reference(value.strip()):
                    return _error("invalid_field_value", "document_reference must be a quality-document reference in form QDR-....", "changes.document_reference")
                applied[key] = value.strip()

        ordered = MUTABLE_FIELDS + ["document_reference"]
        changed = [
            ChangedField(field=key, from_value=current[key], to_value=applied[key])
            for key in ordered
            if key in applied and current[key] != applied[key]
        ]
        if not changed:
            return _error("invalid_changes", "No owned field value would change; supply the corrected value.", "changes")
        changed_names = [item.field for item in changed]
        if not any(name in REASON_FIELDS[reason] for name in changed_names):
            return _error(
                "reason_field_mismatch",
                f"reason_code {reason} covers {REASON_FIELDS[reason]}, but this call changes {changed_names}; pick the reason that names the corrected field.",
                "reason_code",
            )

        data = receipt.model_dump()
        for key, value in applied.items():
            if key == "document_reference":
                continue
            data[key] = value
        data["revision"] = receipt.revision + 1
        attachments = [dict(item) for item in data["attachments"]]
        replaced_revision: Optional[int] = None
        replaced_document: Optional[str] = None
        if "document_reference" in applied:
            next_revision = 1
            for item in attachments:
                next_revision = max(next_revision, int(item["attachment_revision"]) + 1)
                if item["status"] == "current":
                    item["status"] = "replaced"
                    item["replaced_reason"] = reason
                    replaced_revision = int(item["attachment_revision"])
                    replaced_document = item["document_reference"]
            attachments.append(
                {
                    "attachment_revision": next_revision,
                    "document_reference": applied["document_reference"],
                    "attached_at": now,
                    "status": "current",
                    "replaced_reason": None,
                }
            )
        data["attachments"] = attachments
        try:
            candidate = Receipt(**data)
        except Exception:
            return _error("invalid_field_value", "The corrected receipt would be invalid; check every supplied value.", "changes")

        stale_fields = [name for name in STALE_FIELDS if name in changed_names]
        stale_targets = []
        if stale_fields:
            stale_targets = sorted(
                (
                    item
                    for item in self.config.confirmations.values()
                    if item.receipt_id == receipt.receipt_id and item.status == "confirmed"
                ),
                key=lambda item: item.confirmation_id,
            )

        amendment_id = _next_id(self.config, "amendment")
        amendment = ReceiptAmendment(
            amendment_id=amendment_id,
            receipt_id=receipt.receipt_id,
            revision=candidate.revision,
            reason_code=reason,
            changed_fields=changed,
            note=note.strip() if isinstance(note, str) and note.strip() else None,
            amended_at=now,
        )
        summary = _receipt_summary(candidate)

        self.config.receipts[candidate.receipt_id] = candidate
        self.config.amendments[amendment_id] = amendment
        if "shipment_reference" in applied:
            self.config.retired_references.append(
                RetiredShipmentReference(
                    old_reference=receipt.shipment_reference,
                    receipt_id=receipt.receipt_id,
                    retirement_cause="amended",
                    retired_at=now,
                    amendment_id=amendment_id,
                )
            )
        _push_event(
            self.config,
            event_type="amended",
            receipt_id=receipt.receipt_id,
            at=now,
            amendment_id=amendment_id,
            revision=candidate.revision,
            reason_code=reason,
            changed_fields=changed,
            note=amendment.note,
        )
        if "shipment_reference" in applied:
            _push_event(
                self.config,
                event_type="reference_retired",
                receipt_id=receipt.receipt_id,
                at=now,
                old_reference=receipt.shipment_reference,
                retirement_cause="amended",
                amendment_id=amendment_id,
            )
        if replaced_revision is not None:
            _push_event(
                self.config,
                event_type="attachment_replaced",
                receipt_id=receipt.receipt_id,
                at=now,
                attachment_revision=replaced_revision,
                document_reference=replaced_document,
                reason_code=reason,
            )
        stale_payload = []
        for item in stale_targets:
            item.status = "stale"
            item.invalidated_reason = stale_fields[0]
            stale_payload.append({"confirmation_id": item.confirmation_id, "invalidated_reason": stale_fields[0]})
            _push_event(
                self.config,
                event_type="confirmation_stale",
                receipt_id=item.receipt_id,
                at=now,
                confirmation_id=item.confirmation_id,
                case_reference=item.case_reference,
                status=item.status,
                invalidated_reason=stale_fields[0],
            )

        return {
            "receipt": summary,
            "amendment": {
                "amendment_id": amendment.amendment_id,
                "revision": amendment.revision,
                "reason_code": amendment.reason_code,
                "changed_fields": _changed_payload(amendment.changed_fields),
                "note": amendment.note,
                "amended_at": amendment.amended_at,
            },
            "stale_confirmations": stale_payload,
        }

    @tool
    def void_receipt(
        self,
        receipt_id: Annotated[str, Field(description="Receipt identifier RCV-YYYY-MMDD-NNNN obtained from a lookup, a search row or a confirmation handoff.")],
        reason: Annotated[
            Literal["duplicate_entry", "posted_in_error"],
            Field(description="duplicate_entry when another receipt already records this delivery, posted_in_error when the posting should not exist at all."),
        ],
    ) -> dict:
        """Cancel a posting that should never have existed, releasing its shipment reference.

        The record, its attachments, amendments and confirmations stay readable afterwards,
        and every confirmation of the receipt stops being live with reason receipt_voided.
        The released reference may be used by a later posting.

        Args:
            receipt_id: Receipt RCV-YYYY-MMDD-NNNN from a lookup, a search row or a read.
            reason: duplicate_entry when another receipt already records this delivery,
                posted_in_error when the posting should not exist at all.

        Returns:
            The voided receipt summary with record_state voided, the retired_reference entry
            (old reference, cause voided, retired_at) and invalidated_confirmations naming
            each withdrawn confirmation. Refusals carry not_found, already_voided or
            invalid_reason.
        """
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return _error("not_found", "No receipt exists with that receipt_id.", "receipt_id")
        receipt = self.config.receipts.get(receipt_id.strip())
        if receipt is None:
            return _error("not_found", "No receipt exists with that receipt_id.", "receipt_id")
        if receipt.record_state == "voided":
            return _error("already_voided", f"Receipt {receipt.receipt_id} is already voided.", "receipt_id")
        if not isinstance(reason, str) or reason.strip() not in VOID_REASONS:
            return _error("invalid_reason", f"reason must be one of {VOID_REASONS}.", "reason")
        cause = reason.strip()

        now = _display(_now(self.config))
        current_doc = _current_attachment(receipt)
        targets = sorted(
            (
                item
                for item in self.config.confirmations.values()
                if item.receipt_id == receipt.receipt_id and item.status != "withdrawn"
            ),
            key=lambda item: item.confirmation_id,
        )

        data = receipt.model_dump()
        data["record_state"] = "voided"
        candidate = Receipt(**data)
        summary = _receipt_summary(candidate)

        self.config.receipts[candidate.receipt_id] = candidate
        self.config.retired_references.append(
            RetiredShipmentReference(
                old_reference=receipt.shipment_reference,
                receipt_id=receipt.receipt_id,
                retirement_cause="voided",
                retired_at=now,
                amendment_id=None,
            )
        )
        _push_event(
            self.config,
            event_type="voided",
            receipt_id=receipt.receipt_id,
            at=now,
            reason_code=cause,
        )
        _push_event(
            self.config,
            event_type="reference_retired",
            receipt_id=receipt.receipt_id,
            at=now,
            old_reference=receipt.shipment_reference,
            retirement_cause="voided",
        )
        invalidated = []
        for item in targets:
            item.status = "withdrawn"
            item.invalidated_reason = "receipt_voided"
            invalidated.append({"confirmation_id": item.confirmation_id, "invalidated_reason": "receipt_voided"})
            _push_event(
                self.config,
                event_type="confirmation_withdrawn",
                receipt_id=item.receipt_id,
                at=now,
                confirmation_id=item.confirmation_id,
                case_reference=item.case_reference,
                status=item.status,
                invalidated_reason="receipt_voided",
            )

        return {
            "receipt": summary,
            "retired_reference": {
                "old_reference": receipt.shipment_reference,
                "retirement_cause": "voided",
                "retired_at": now,
                "amendment_id": None,
            },
            "current_document": current_doc.document_reference if current_doc is not None else None,
            "invalidated_confirmations": invalidated,
        }


TOOL_CLASS = TraceWaybills
