"""Summit Veterinary Reference Lab (LAB-031) workspace for the Front Range veterinary network.

State module plus agent tools for the Denver reference laboratory: it imports versioned
lab_order wires from Cascade Animal Hospital, accessions specimens, enters analyte results,
and exports final, amended or voided lab_result wires.
"""

import base64
import json
import math
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Closed vocabularies (shared Front Range wire values plus this lab's local handling set)
# --------------------------------------------------------------------------------------

TestCodeT = Literal["CBC", "CHEM17", "UA", "TSH"]
OrderStatusT = Literal["ORDERED", "COLLECTED", "IN_PROGRESS", "FINAL", "CANCELLED"]
PriorityT = Literal["ROUTINE", "URGENT", "EMERGENCY"]
FlagT = Literal["NORMAL", "LOW", "HIGH"]
ConditionT = Literal[
    "ACCEPTABLE",
    "HEMOLYZED",
    "CLOTTED",
    "INSUFFICIENT_QUANTITY",
    "WRONG_TUBE",
    "UNLABELED_OR_MISLABELED",
    "DELAYED_TRANSPORT",
]
ReasonT = Literal[
    "HEMOLYZED",
    "CLOTTED",
    "INSUFFICIENT_QUANTITY",
    "WRONG_TUBE",
    "UNLABELED_OR_MISLABELED",
    "DELAYED_TRANSPORT",
]
HandlingT = Literal["COLLECTED", "IN_PROGRESS", "FINAL", "CANCELLED"]
ResultStatusT = Literal["FINAL", "AMENDED", "VOID"]

TEST_CODES = ("CBC", "CHEM17", "UA", "TSH")
ORDER_STATUSES = ("ORDERED", "COLLECTED", "IN_PROGRESS", "FINAL", "CANCELLED")
PRIORITIES = ("ROUTINE", "URGENT", "EMERGENCY")
SPECIMEN_CONDITIONS = (
    "ACCEPTABLE",
    "HEMOLYZED",
    "CLOTTED",
    "INSUFFICIENT_QUANTITY",
    "WRONG_TUBE",
    "UNLABELED_OR_MISLABELED",
    "DELAYED_TRANSPORT",
)
REJECTION_REASONS = (
    "HEMOLYZED",
    "CLOTTED",
    "INSUFFICIENT_QUANTITY",
    "WRONG_TUBE",
    "UNLABELED_OR_MISLABELED",
    "DELAYED_TRANSPORT",
)
HANDLING_STATUSES = ("COLLECTED", "IN_PROGRESS", "FINAL", "CANCELLED")
RESULT_STATUSES = ("FINAL", "AMENDED", "VOID")
DRAFT_INTENTS = ("FINAL", "AMENDED", "VOID")
MAX_PAGE = 200


# --------------------------------------------------------------------------------------
# Small runtime helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """Controlled refusal carrying the laboratory's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_dict(self) -> dict:
        payload = {"error": self.code, "message": self.message}
        if self.field:
            payload["field"] = self.field
        return payload


def _req_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a string; got {type(value).__name__}.",
            field,
        )
    text = value if allow_empty else value.strip()
    if not allow_empty and not text:
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return text


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an integer; got {type(value).__name__}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be at least {minimum}; got {value}.",
            field,
        )
    return value


def _req_number(value, field: str, positive: bool = False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a number; got {type(value).__name__}.",
            field,
        )
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        raise _Refusal("invalid_argument", f"{field} must be a finite number.", field)
    if not math.isfinite(numeric):
        raise _Refusal("invalid_argument", f"{field} must be a finite number.", field)
    if positive and numeric <= 0:
        raise _Refusal(
            "invalid_argument", f"{field} must be greater than zero; got {value}.", field
        )
    return value


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-20T13:30:00Z.",
            field,
        )
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timestamp such as 2026-07-20T13:30:00Z; got {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must carry a UTC offset (for example a trailing Z); got {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _ts_key(value) -> datetime:
    try:
        return _parse_ts(value, "timestamp")
    except _Refusal:
        return datetime.min.replace(tzinfo=timezone.utc)


_RANGE_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*$")


def _derive_flag(value, reference_range: str) -> str:
    match = _RANGE_RE.match(reference_range or "")
    if not match:
        return "NORMAL"
    low = Decimal(match.group(1))
    high = Decimal(match.group(2))
    numeric = Decimal(value) if isinstance(value, int) else Decimal(repr(value))
    if numeric < low:
        return "LOW"
    if numeric > high:
        return "HIGH"
    return "NORMAL"


def _encode_cursor(offset: int) -> str:
    raw = json.dumps({"offset": offset}, sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("utf-8")


def _paginate(rows: List[dict], limit: int, cursor: Optional[str]) -> Tuple[List[dict], Optional[str]]:
    offset = 0
    if cursor is not None:
        if not isinstance(cursor, str) or not cursor:
            raise _Refusal(
                "invalid_cursor",
                "cursor must be the opaque next_cursor value from a previous page.",
                "cursor",
            )
        try:
            decoded = json.loads(base64.urlsafe_b64decode(cursor.encode("utf-8")).decode("utf-8"))
            offset = int(decoded["offset"])
            if offset < 0:
                raise ValueError("negative offset")
        except Exception:
            raise _Refusal(
                "invalid_cursor",
                "cursor is not a next_cursor value returned by this tool; omit it for the first page.",
                "cursor",
            )
    page = rows[offset:offset + limit]
    next_offset = offset + len(page)
    next_cursor = _encode_cursor(next_offset) if next_offset < len(rows) else None
    return page, next_cursor


def _page_size(limit) -> int:
    if limit is None:
        return 50
    size = _req_int(limit, "limit", 1)
    return min(size, MAX_PAGE)


# --------------------------------------------------------------------------------------
# Schema models
# --------------------------------------------------------------------------------------


class AnalyteRule(BaseModel):
    """One catalog analyte reported for a test: printed unit and inclusive reference interval."""

    analyte: str = Field(description="Analyte name as printed by the laboratory, e.g. WBC.")
    unit: str = Field(description="Unit exactly as printed on the result line, e.g. 10^9/L.")
    reference_range: str = Field(description="Inclusive reference interval string, e.g. 5.5-16.9.")


class TestCatalogEntry(BaseModel):
    """Seeded laboratory reference data for one test code and species."""

    test_code: TestCodeT = Field(description="Closed test code: CBC, CHEM17, UA or TSH.")
    species: str = Field(description="Species these reference intervals apply to; seeded as DOG.")
    accepted_specimen_types: List[str] = Field(
        default_factory=list,
        description="Specimen types this laboratory accepts for the test, as descriptive reference data.",
    )
    analytes: List[AnalyteRule] = Field(
        default_factory=list,
        description="Required analytes for the test with their printed unit and reference interval.",
    )


class ResultLine(BaseModel):
    """One analyte observation on a lab_result wire."""

    test_code: TestCodeT = Field(description="Ordered test code the analyte belongs to.")
    analyte: str = Field(description="Analyte name as printed by the laboratory.")
    value: Union[int, float] = Field(description="Numeric analyte value in the catalog unit.")
    unit: str = Field(description="Printed unit taken from the test catalog.")
    reference_range: str = Field(
        description="Inclusive reference interval string taken from the test catalog, e.g. 5.5-16.9."
    )
    flag: FlagT = Field(description="NORMAL, LOW or HIGH, derived from the value and reference interval.")


class ReceivedLabOrder(BaseModel):
    """Immutable local copy of one imported lab_order wire revision."""

    row_key: str = Field(description="Storage key, always '<lab_order_id>#<revision>'.")
    lab_order_id: str = Field(description="Producer business ID, fixed across all revisions of the order.")
    revision: int = Field(ge=1, description="Integer revision starting at 1 for the original order revision.")
    supersedes_revision: Optional[int] = Field(
        default=None, description="Prior revision superseded by this one; null means the original revision."
    )
    status: OrderStatusT = Field(description="Imported producer status, stored verbatim and never rewritten.")
    patient_id: str = Field(description="Patient identifier carried by the order wire.")
    patient_name: str = Field(description="Patient name carried by the order wire.")
    species: str = Field(description="Species carried by the order wire; result entry is seeded for DOG.")
    weight_kg: float = Field(gt=0, description="Patient weight in decimal kilograms.")
    ordering_hospital_id: str = Field(description="Ordering hospital identifier; SP-002 for Cascade Animal Hospital.")
    ordering_veterinarian: str = Field(description="Ordering veterinarian name carried by the wire.")
    tests: List[TestCodeT] = Field(description="Ordered test codes from the closed catalog CBC, CHEM17, UA, TSH.")
    sample_type: str = Field(description="Specimen type text carried by the order wire.")
    collected_at: str = Field(description="Specimen collection timestamp in ISO 8601 UTC.")
    priority: PriorityT = Field(description="Order priority: ROUTINE, URGENT or EMERGENCY.")
    clinical_notes: str = Field(description="Order clinical notes carried by the wire.")
    submitted_at: str = Field(description="Producer submission timestamp in ISO 8601 UTC.")


class SpecimenAccession(BaseModel):
    """Lab-owned receipt and handling record for one received order revision."""

    accession_id: str = Field(description="Lab-allocated local accession identifier; never travels on a shared wire.")
    lab_order_id: str = Field(description="Received order identifier accessioned by this record.")
    order_revision: int = Field(ge=1, description="Exact received order revision accessioned by this record.")
    received_at: str = Field(
        description="Laboratory receipt timestamp in ISO 8601 UTC, not earlier than the order collected_at."
    )
    specimen_condition: ConditionT = Field(description="Observed specimen condition at receipt.")
    quantity_sufficient: bool = Field(description="Whether the received quantity is sufficient for all ordered tests.")
    rejection_reason: Optional[ReasonT] = Field(
        default=None, description="Set when handling_status is CANCELLED for specimen reasons."
    )
    handling_status: HandlingT = Field(description="Lab handling state: COLLECTED, IN_PROGRESS, FINAL or CANCELLED.")
    notes: Optional[str] = Field(default=None, description="Operator handling note retained for public readback.")


class LabResultDraft(BaseModel):
    """Unsent local result revision under construction; consumes no lab_result_id."""

    draft_id: str = Field(description="Local draft identifier.")
    intent: Literal["FINAL", "AMENDED", "VOID"] = Field(
        description="FINAL for first issue, AMENDED for a correction, VOID for terminal invalidation."
    )
    lab_order_id: str = Field(description="Received order identifier named by this draft.")
    order_revision: int = Field(ge=1, description="Received order revision named by this draft.")
    base_lab_result_id: Optional[str] = Field(
        default=None, description="For AMENDED or VOID, the lab_result_id being revised; null for FINAL."
    )
    results: List[ResultLine] = Field(
        default_factory=list, description="Result lines with catalog unit, reference_range and derived flag."
    )
    interpretation: str = Field(description="Result interpretation, or the void reason when intent is VOID.")
    pathologist: str = Field(description="Signing pathologist from the lab profile.")


class LabResultRevision(BaseModel):
    """One exported, immutable lab_result wire revision."""

    row_key: str = Field(description="Storage key, always '<lab_result_id>#<revision>'.")
    lab_result_id: str = Field(description="Lab-owned business ID, fixed across result revisions.")
    revision: int = Field(ge=1, description="Integer result revision starting at 1 for the original result.")
    supersedes_revision: Optional[int] = Field(
        default=None, description="Prior result revision superseded by this one; null for the original."
    )
    status: ResultStatusT = Field(description="FINAL, AMENDED or VOID.")
    lab_order_id: str = Field(description="Received order identifier named by the result.")
    lab_order_revision: int = Field(ge=1, description="Exact received order revision this result addresses.")
    patient_id: str = Field(description="Patient identifier copied from the named order revision.")
    collected_at: str = Field(description="Collection timestamp copied from the named order revision.")
    received_at: str = Field(description="Specimen receipt timestamp taken from the accession at export.")
    reported_at: str = Field(description="Export timestamp, equal to the laboratory current time.")
    results: List[ResultLine] = Field(default_factory=list, description="Reported analyte lines.")
    interpretation: str = Field(description="Result interpretation or void reason.")
    pathologist: str = Field(description="Signing pathologist from the lab profile.")


class LabProfile(BaseModel):
    """Fixed identity and signing pathologist list for Summit Veterinary Reference Lab."""

    lab_id: str = Field(default="LAB-031", description="Laboratory identifier in the Front Range network.")
    name: str = Field(default="Summit Veterinary Reference Lab", description="Laboratory name.")
    city: str = Field(default="Denver", description="Laboratory city.")
    state: str = Field(default="CO", description="Laboratory state.")
    time_zone: str = Field(default="America/Denver", description="IANA time zone used for the laboratory calendar.")
    pathologists: List[str] = Field(
        default_factory=lambda: ["Dr. Marcus Lee"],
        description="Allowed sign-out pathologist names for lab results.",
    )


def _default_profile() -> LabProfile:
    return LabProfile()


def _default_catalog() -> Dict[str, TestCatalogEntry]:
    entries = [
        TestCatalogEntry(
            test_code="CBC",
            species="DOG",
            accepted_specimen_types=["EDTA whole blood"],
            analytes=[
                AnalyteRule(analyte="WBC", unit="10^9/L", reference_range="5.5-16.9"),
                AnalyteRule(analyte="HCT", unit="%", reference_range="37-55"),
            ],
        ),
        TestCatalogEntry(
            test_code="CHEM17",
            species="DOG",
            accepted_specimen_types=["Serum", "Heparin plasma"],
            analytes=[
                AnalyteRule(analyte="GLU", unit="mg/dL", reference_range="70-143"),
                AnalyteRule(analyte="ALT", unit="U/L", reference_range="10-100"),
            ],
        ),
        TestCatalogEntry(
            test_code="UA",
            species="DOG",
            accepted_specimen_types=["Urine"],
            analytes=[
                AnalyteRule(analyte="USG", unit="SG", reference_range="1.015-1.050"),
                AnalyteRule(analyte="PH", unit="pH", reference_range="5.5-7.5"),
            ],
        ),
        TestCatalogEntry(
            test_code="TSH",
            species="DOG",
            accepted_specimen_types=["Serum"],
            analytes=[
                AnalyteRule(analyte="TSH", unit="ng/mL", reference_range="0.05-0.50"),
            ],
        ),
    ]
    return {entry.test_code: entry for entry in entries}


def _default_lab_orders() -> Dict[str, ReceivedLabOrder]:
    opening = ReceivedLabOrder(
        row_key="LO-2026-0042#1",
        lab_order_id="LO-2026-0042",
        revision=1,
        supersedes_revision=None,
        status="ORDERED",
        patient_id="PAT-2026-0456",
        patient_name="Biscuit",
        species="DOG",
        weight_kg=28.4,
        ordering_hospital_id="SP-002",
        ordering_veterinarian="Dr. Elena Voss",
        tests=["CBC", "CHEM17"],
        sample_type="EDTA whole blood",
        collected_at="2026-07-20T13:30:00Z",
        priority="URGENT",
        clinical_notes="Acute vomiting and lethargy; rule out pancreatitis and electrolyte disturbance",
        submitted_at="2026-07-20T13:55:00Z",
    )
    return {opening.row_key: opening}


class MainModel(BaseModel):
    """Complete state of the Summit Veterinary Reference Lab workspace."""

    current_time: str = Field(
        default="2026-07-20T14:00:00Z",
        description="Laboratory clock in ISO 8601 UTC; tools stamp new events with it and never advance it.",
    )
    lab_profile: LabProfile = Field(
        default_factory=_default_profile, description="Fixed identity and signing pathologists of the laboratory."
    )
    test_catalog: Dict[str, TestCatalogEntry] = Field(
        default_factory=_default_catalog, description="Seeded reference catalog keyed by test_code."
    )
    lab_orders: Dict[str, ReceivedLabOrder] = Field(
        default_factory=_default_lab_orders,
        description="Imported producer lab_order wire revisions keyed by '<lab_order_id>#<revision>'.",
    )
    accessions: Dict[str, SpecimenAccession] = Field(
        default_factory=dict, description="Lab-owned specimen accessions keyed by accession_id."
    )
    drafts: Dict[str, LabResultDraft] = Field(
        default_factory=dict, description="Unsent local result drafts keyed by draft_id."
    )
    lab_results: Dict[str, LabResultRevision] = Field(
        default_factory=dict,
        description="Exported lab_result wire revisions keyed by '<lab_result_id>#<revision>'.",
    )
    accession_seq: int = Field(default=0, ge=0, description="Last issued ACC accession number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued DRF draft number.")
    result_seq: int = Field(default=0, ge=0, description="Last issued LR lab_result number.")


# --------------------------------------------------------------------------------------
# State queries / serializers
# --------------------------------------------------------------------------------------


def _rows_for(state: MainModel, lab_order_id: str) -> List[ReceivedLabOrder]:
    rows = [row for row in state.lab_orders.values() if row.lab_order_id == lab_order_id]
    return sorted(rows, key=lambda row: row.revision)


def _latest_row(state: MainModel, lab_order_id: str) -> Optional[ReceivedLabOrder]:
    rows = _rows_for(state, lab_order_id)
    return rows[-1] if rows else None


def _current_row(state: MainModel, lab_order_id: str) -> Optional[ReceivedLabOrder]:
    rows = [row for row in _rows_for(state, lab_order_id) if row.status != "CANCELLED"]
    return rows[-1] if rows else None


def _blocked(state: MainModel, lab_order_id: str) -> bool:
    latest = _latest_row(state, lab_order_id)
    return latest is not None and latest.status == "CANCELLED"


def _accession_for(state: MainModel, lab_order_id: str, order_revision: int) -> Optional[SpecimenAccession]:
    for accession in state.accessions.values():
        if accession.lab_order_id == lab_order_id and accession.order_revision == order_revision:
            return accession
    return None


def _result_rows_for(state: MainModel, lab_result_id: str) -> List[LabResultRevision]:
    rows = [row for row in state.lab_results.values() if row.lab_result_id == lab_result_id]
    return sorted(rows, key=lambda row: row.revision)


def _current_result(state: MainModel, lab_result_id: str) -> Optional[LabResultRevision]:
    rows = _result_rows_for(state, lab_result_id)
    if not rows:
        return None
    highest = rows[-1]
    return None if highest.status == "VOID" else highest


def _alloc_id(state: MainModel, counter_field: str, collection: dict, prefix_root: str) -> str:
    year = _parse_ts(state.current_time, "current_time").year
    sequence = getattr(state, counter_field)
    while True:
        sequence += 1
        candidate = f"{prefix_root}-{year}-{sequence:04d}"
        if candidate not in collection:
            setattr(state, counter_field, sequence)
            return candidate


def _lines_payload(lines: List[ResultLine]) -> List[dict]:
    return [line.model_dump() for line in lines]


def _order_row_dict(state: MainModel, order: ReceivedLabOrder) -> dict:
    latest = _latest_row(state, order.lab_order_id)
    current = _current_row(state, order.lab_order_id)
    blocked = latest is not None and latest.status == "CANCELLED"
    accession = _accession_for(state, order.lab_order_id, order.revision)
    if accession is not None:
        handling = accession.handling_status
    else:
        handling = "CANCELLED" if blocked else "RECEIVED"
    return {
        "lab_order_id": order.lab_order_id,
        "revision": order.revision,
        "supersedes_revision": order.supersedes_revision,
        "status": order.status,
        "patient_id": order.patient_id,
        "patient_name": order.patient_name,
        "species": order.species,
        "weight_kg": order.weight_kg,
        "ordering_hospital_id": order.ordering_hospital_id,
        "ordering_veterinarian": order.ordering_veterinarian,
        "tests": list(order.tests),
        "sample_type": order.sample_type,
        "collected_at": order.collected_at,
        "priority": order.priority,
        "clinical_notes": order.clinical_notes,
        "submitted_at": order.submitted_at,
        "handling_status": handling,
        "is_current": current is not None and current.revision == order.revision,
        "latest_received_revision": latest.revision if latest is not None else order.revision,
        "latest_status": latest.status if latest is not None else order.status,
        "work_blocked_by_cancellation": blocked,
        "accession_id": accession.accession_id if accession is not None else None,
    }


def _result_row_dict(state: MainModel, row: LabResultRevision) -> dict:
    highest = _result_rows_for(state, row.lab_result_id)
    current = highest[-1] if highest else None
    is_current = (
        current is not None
        and current.revision == row.revision
        and current.status != "VOID"
    )
    accession = _accession_for(state, row.lab_order_id, row.lab_order_revision)
    stale = accession is not None and accession.received_at != row.received_at
    return {
        "lab_result_id": row.lab_result_id,
        "revision": row.revision,
        "supersedes_revision": row.supersedes_revision,
        "status": row.status,
        "lab_order_id": row.lab_order_id,
        "lab_order_revision": row.lab_order_revision,
        "patient_id": row.patient_id,
        "collected_at": row.collected_at,
        "received_at": row.received_at,
        "reported_at": row.reported_at,
        "results": _lines_payload(row.results),
        "interpretation": row.interpretation,
        "pathologist": row.pathologist,
        "is_current": is_current,
        "terminal": row.status == "VOID",
        "stale_received_at": stale,
    }


def _accession_dict(accession: SpecimenAccession) -> dict:
    return {
        "accession_id": accession.accession_id,
        "lab_order_id": accession.lab_order_id,
        "order_revision": accession.order_revision,
        "received_at": accession.received_at,
        "specimen_condition": accession.specimen_condition,
        "quantity_sufficient": accession.quantity_sufficient,
        "rejection_reason": accession.rejection_reason,
        "handling_status": accession.handling_status,
        "notes": accession.notes,
    }


def _draft_dict(draft: LabResultDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "intent": draft.intent,
        "lab_order_id": draft.lab_order_id,
        "order_revision": draft.order_revision,
        "base_lab_result_id": draft.base_lab_result_id,
        "results": _lines_payload(draft.results),
        "interpretation": draft.interpretation,
        "pathologist": draft.pathologist,
    }


def _result_wire(row: LabResultRevision) -> dict:
    return {
        "lab_result_id": row.lab_result_id,
        "revision": row.revision,
        "supersedes_revision": row.supersedes_revision,
        "status": row.status,
        "lab_order_id": row.lab_order_id,
        "lab_order_revision": row.lab_order_revision,
        "patient_id": row.patient_id,
        "collected_at": row.collected_at,
        "received_at": row.received_at,
        "reported_at": row.reported_at,
        "results": _lines_payload(row.results),
        "interpretation": row.interpretation,
        "pathologist": row.pathologist,
    }


def _expected_analytes(catalog: Dict[str, TestCatalogEntry], order: ReceivedLabOrder) -> List[Tuple[str, str, str, str]]:
    entries = {entry.test_code: entry for entry in catalog.values() if entry.species == order.species}
    if not entries:
        raise _Refusal(
            "unsupported_species",
            f"No reference catalog is seeded for species {order.species!r}; result entry is available for DOG only.",
            "species",
        )
    expected: List[Tuple[str, str, str, str]] = []
    seen: List[str] = []
    for code in order.tests:
        if code in seen:
            continue
        seen.append(code)
        entry = entries.get(code)
        if entry is None:
            raise _Refusal(
                "unsupported_test",
                f"Test {code} has no reference catalog entry for species {order.species}.",
                "tests",
            )
        for rule in entry.analytes:
            expected.append((code, rule.analyte, rule.unit, rule.reference_range))
    return expected


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/lab_orders",
        "/accessions",
        "/drafts",
        "/lab_results",
        "/test_catalog",
        "/lab_profile",
    ],
    "advance": [],
    "protected": [
        "/lab_orders/*/lab_order_id",
        "/lab_orders/*/revision",
        "/lab_orders/*/supersedes_revision",
        "/lab_orders/*/status",
        "/lab_orders/*/tests",
        "/lab_orders/*/patient_id",
        "/lab_orders/*/collected_at",
        "/lab_orders/*/submitted_at",
        "/lab_results/*/lab_result_id",
        "/lab_results/*/revision",
        "/lab_results/*/supersedes_revision",
        "/lab_results/*/status",
        "/lab_results/*/reported_at",
        "/lab_orders/*/row_key",
        "/lab_results/*/row_key",
        "/lab_profile",
    ],
    "collections": {
        "/lab_orders": {"key": "row_key"},
        "/accessions": {
            "key": "accession_id",
            "counter": "/accession_seq",
            "counter_prefix": "ACC-2026-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/lab_results": {
            "key": "row_key",
            "counter": "/result_seq",
            "counter_prefix": "LR-2026-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/test_catalog": {"key": "test_code"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants an author could break when seeding or advancing state."""
    orders = after.get("lab_orders") or {}
    accessions = after.get("accessions") or {}
    results = after.get("lab_results") or {}
    drafts = after.get("drafts") or {}

    for key, row in orders.items():
        order_id = row.get("lab_order_id")
        revision = row.get("revision")
        supersedes = row.get("supersedes_revision")
        if key != f"{order_id}#{revision}":
            raise ValueError(
                f"lab_orders[{key}].row_key: row must be stored under '{order_id}#{revision}'."
            )
        if revision == 1:
            if supersedes is not None:
                raise ValueError(
                    f"lab_orders[{key}].supersedes_revision: revision 1 is the original and must supersede null; got {supersedes}."
                )
        else:
            if supersedes != revision - 1:
                raise ValueError(
                    f"lab_orders[{key}].supersedes_revision: revision {revision} must supersede {revision - 1}; got {supersedes}."
                )
            if f"{order_id}#{revision - 1}" not in orders:
                raise ValueError(
                    f"lab_orders[{key}].supersedes_revision: predecessor revision {order_id}#{revision - 1} must also be stored."
                )
        if row.get("status") not in ORDER_STATUSES:
            raise ValueError(
                f"lab_orders[{key}].status: {row.get('status')!r} is not one of {list(ORDER_STATUSES)}."
            )
        if row.get("priority") not in PRIORITIES:
            raise ValueError(
                f"lab_orders[{key}].priority: {row.get('priority')!r} is not one of {list(PRIORITIES)}."
            )
        if not row.get("tests"):
            raise ValueError(
                f"lab_orders[{key}].tests: at least one of {list(TEST_CODES)} is required."
            )
        for code in row.get("tests") or []:
            if code not in TEST_CODES:
                raise ValueError(
                    f"lab_orders[{key}].tests: unknown test code {code!r}; accepted values are {list(TEST_CODES)}."
                )

    seen_accessions = set()
    for accession_id, row in accessions.items():
        if row.get("accession_id") != accession_id:
            raise ValueError(
                f"accessions[{accession_id}].accession_id: row must be stored under its accession_id; got {row.get('accession_id')!r}."
            )
        order_id = row.get("lab_order_id")
        revision = row.get("order_revision")
        order = orders.get(f"{order_id}#{revision}")
        if order is None:
            raise ValueError(
                f"accessions[{accession_id}].order_revision: received order revision {order_id}#{revision} does not exist."
            )
        pair = (order_id, revision)
        if pair in seen_accessions:
            raise ValueError(
                f"accessions[{accession_id}].order_revision: order revision {order_id}#{revision} already has an accession; one accession per order revision is allowed."
            )
        seen_accessions.add(pair)
        if row.get("handling_status") not in HANDLING_STATUSES:
            raise ValueError(
                f"accessions[{accession_id}].handling_status: {row.get('handling_status')!r} is not one of {list(HANDLING_STATUSES)}."
            )
        if row.get("handling_status") == "CANCELLED" and row.get("rejection_reason") is None:
            raise ValueError(
                f"accessions[{accession_id}].rejection_reason: a CANCELLED accession requires a reason from {list(REJECTION_REASONS)}."
            )

    for key, row in results.items():
        result_id = row.get("lab_result_id")
        revision = row.get("revision")
        if key != f"{result_id}#{revision}":
            raise ValueError(
                f"lab_results[{key}].row_key: row must be stored under '{result_id}#{revision}'."
            )
        order_key = f"{row.get('lab_order_id')}#{row.get('lab_order_revision')}"
        order = orders.get(order_key)
        if order is None:
            raise ValueError(
                f"lab_results[{key}].lab_order_revision: received order revision {order_key} does not exist."
            )
        if row.get("patient_id") != order.get("patient_id"):
            raise ValueError(
                f"lab_results[{key}].patient_id: must copy patient_id {order.get('patient_id')!r} from {order_key}; got {row.get('patient_id')!r}."
            )
        if row.get("collected_at") != order.get("collected_at"):
            raise ValueError(
                f"lab_results[{key}].collected_at: must copy collected_at {order.get('collected_at')!r} from {order_key}; got {row.get('collected_at')!r}."
            )
        if row.get("status") not in RESULT_STATUSES:
            raise ValueError(
                f"lab_results[{key}].status: {row.get('status')!r} is not one of {list(RESULT_STATUSES)}."
            )
        if revision == 1:
            if row.get("supersedes_revision") is not None or row.get("status") != "FINAL":
                raise ValueError(
                    f"lab_results[{key}]: revision 1 must be status FINAL with supersedes_revision null."
                )
        else:
            previous = results.get(f"{result_id}#{revision - 1}")
            if row.get("supersedes_revision") != revision - 1:
                raise ValueError(
                    f"lab_results[{key}].supersedes_revision: revision {revision} must supersede {revision - 1}; got {row.get('supersedes_revision')}."
                )
            if row.get("status") not in ("AMENDED", "VOID"):
                raise ValueError(
                    f"lab_results[{key}].status: a later revision must be AMENDED or VOID; got {row.get('status')!r}."
                )
            if previous is None:
                raise ValueError(
                    f"lab_results[{key}].supersedes_revision: predecessor revision {result_id}#{revision - 1} must also be stored."
                )
            if previous.get("status") == "VOID":
                raise ValueError(
                    f"lab_results[{key}].supersedes_revision: revision {revision - 1} is VOID and terminal; no later revision of {result_id} is accepted."
                )
            preserved = ("lab_order_id", "lab_order_revision", "patient_id", "collected_at")
            for field_name in preserved:
                if row.get(field_name) != previous.get(field_name):
                    raise ValueError(
                        f"lab_results[{key}].{field_name}: an AMENDED or VOID revision must preserve {field_name} {previous.get(field_name)!r} from revision {revision - 1}; got {row.get(field_name)!r}."
                    )

    for draft_id, row in drafts.items():
        if row.get("draft_id") != draft_id:
            raise ValueError(
                f"drafts[{draft_id}].draft_id: row must be stored under its draft_id; got {row.get('draft_id')!r}."
            )
        order_key = f"{row.get('lab_order_id')}#{row.get('order_revision')}"
        if order_key not in orders:
            raise ValueError(
                f"drafts[{draft_id}].order_revision: received order revision {order_key} does not exist."
            )
        intent = row.get("intent")
        base_id = row.get("base_lab_result_id")
        if intent == "FINAL":
            if base_id is not None:
                raise ValueError(
                    f"drafts[{draft_id}].base_lab_result_id: a FINAL draft must have null base_lab_result_id; got {base_id!r}."
                )
        elif intent in ("AMENDED", "VOID"):
            if not base_id:
                raise ValueError(
                    f"drafts[{draft_id}].base_lab_result_id: an {intent} draft must name an existing lab_result_id."
                )
            base_rows = [r for r in results.values() if r.get("lab_result_id") == base_id]
            if not base_rows:
                raise ValueError(
                    f"drafts[{draft_id}].base_lab_result_id: lab result {base_id} does not exist."
                )
            highest = max(base_rows, key=lambda r: r.get("revision") or 0)
            if highest.get("status") == "VOID":
                raise ValueError(
                    f"drafts[{draft_id}].base_lab_result_id: lab result {base_id} revision {highest.get('revision')} is VOID and terminal."
                )
            if (highest.get("lab_order_id"), highest.get("lab_order_revision")) != (
                row.get("lab_order_id"),
                row.get("order_revision"),
            ):
                raise ValueError(
                    f"drafts[{draft_id}].order_revision: base result {base_id} addresses {highest.get('lab_order_id')}#{highest.get('lab_order_revision')}, not {order_key}."
                )
        else:
            raise ValueError(
                f"drafts[{draft_id}].intent: {intent!r} is not one of {list(DRAFT_INTENTS)}."
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class SummitVetLab:
    """Summit Veterinary Reference Lab workspace (Denver, Colorado)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- internal helpers

    def _commit(self, candidate: MainModel) -> None:
        validated = MainModel.model_validate(candidate.model_dump())
        self.config = validated

    def _derive_lines(self, order: ReceivedLabOrder, raw_results) -> List[ResultLine]:
        if not isinstance(raw_results, list) or not raw_results:
            raise _Refusal(
                "invalid_results",
                "results must be a non-empty list of objects carrying test_code, analyte and value.",
                "results",
            )
        expected = _expected_analytes(self.config.test_catalog, order)
        expected_pairs = [(code, analyte) for code, analyte, _unit, _range in expected]
        provided: Dict[Tuple[str, str], Union[int, float]] = {}
        for index, item in enumerate(raw_results):
            if not isinstance(item, dict):
                raise _Refusal(
                    "invalid_results",
                    f"results[{index}] must be an object with test_code, analyte and value.",
                    "results",
                )
            for derived in ("unit", "reference_range", "flag"):
                if derived in item:
                    raise _Refusal(
                        "derived_field_supplied",
                        f"results[{index}] supplies {derived}; unit, reference_range and flag are derived from the test catalog and cannot be overridden.",
                        "results",
                    )
            code = item.get("test_code")
            if not isinstance(code, str) or code not in TEST_CODES:
                raise _Refusal(
                    "invalid_results",
                    f"results[{index}].test_code must be one of {list(TEST_CODES)}; got {code!r}.",
                    "results",
                )
            analyte = item.get("analyte")
            if not isinstance(analyte, str) or not analyte.strip():
                raise _Refusal(
                    "invalid_results",
                    f"results[{index}].analyte must be a non-empty string.",
                    "results",
                )
            value = _req_number(item.get("value"), f"results[{index}].value")
            pair = (code, analyte.strip())
            if pair in provided:
                raise _Refusal(
                    "duplicate_analyte",
                    f"results[{index}] repeats {code}/{analyte}; supply each catalog analyte once.",
                    "results",
                )
            provided[pair] = value
        missing = [f"{code}/{analyte}" for code, analyte in expected_pairs if (code, analyte) not in provided]
        unexpected = [f"{code}/{analyte}" for (code, analyte) in provided if (code, analyte) not in set(expected_pairs)]
        if missing or unexpected:
            raise _Refusal(
                "analyte_set_mismatch",
                f"results must contain exactly the catalog analytes for the ordered tests {list(order.tests)}: missing {missing}, unexpected {unexpected}.",
                "results",
            )
        lines: List[ResultLine] = []
        for code, analyte, unit, reference_range in expected:
            value = provided[(code, analyte)]
            lines.append(
                ResultLine(
                    test_code=code,
                    analyte=analyte,
                    value=value,
                    unit=unit,
                    reference_range=reference_range,
                    flag=_derive_flag(value, reference_range),
                )
            )
        return lines

    # ---------------------------------------------------------------- inbound wire

    @tool
    def import_lab_order(
        self,
        lab_order_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        status: OrderStatusT,
        patient_id: str,
        patient_name: str,
        species: str,
        weight_kg: float,
        ordering_hospital_id: str,
        ordering_veterinarian: str,
        tests: List[str],
        sample_type: str,
        collected_at: str,
        priority: PriorityT,
        clinical_notes: str,
        submitted_at: str,
    ) -> dict:
        """Receive one lab_order wire revision from Cascade Animal Hospital and store it immutably.

        Args:
            lab_order_id: Producer business ID, fixed across all revisions of the order.
            revision: Integer revision from the wire; a new order starts at 1 and each later revision must be the highest stored revision plus 1.
            supersedes_revision: Revision this wire supersedes; null for the original revision.
            status: Producer status, stored verbatim: ORDERED, COLLECTED, IN_PROGRESS, FINAL or CANCELLED.
            patient_id: Patient identifier carried by the wire.
            patient_name: Patient name carried by the wire.
            species: Species carried by the wire; result entry is seeded for DOG.
            weight_kg: Patient weight in decimal kilograms, greater than zero.
            ordering_hospital_id: Ordering hospital identifier, SP-002 for Cascade Animal Hospital.
            ordering_veterinarian: Ordering veterinarian name.
            tests: Ordered test codes from CBC, CHEM17, UA, TSH; at least one.
            sample_type: Specimen type text carried by the wire.
            collected_at: Specimen collection timestamp in ISO 8601 UTC.
            priority: ROUTINE, URGENT or EMERGENCY.
            clinical_notes: Clinical notes carried by the wire.
            submitted_at: Producer submission timestamp in ISO 8601 UTC.

        Returns:
            Receipt with lab_order_id, revision, supersedes_revision, status, handling_status RECEIVED and work_blocked_by_cancellation. Duplicate, stale or branched revisions are refused without writing.
        """
        try:
            order_id = _req_str(lab_order_id, "lab_order_id")
            rev = _req_int(revision, "revision", 1)
            supersedes = (
                None
                if supersedes_revision is None
                else _req_int(supersedes_revision, "supersedes_revision", 1)
            )
            if status not in ORDER_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"status must be one of {list(ORDER_STATUSES)}; got {status!r}.",
                    "status",
                )
            if priority not in PRIORITIES:
                raise _Refusal(
                    "invalid_priority",
                    f"priority must be one of {list(PRIORITIES)}; got {priority!r}.",
                    "priority",
                )
            patient = _req_str(patient_id, "patient_id")
            name = _req_str(patient_name, "patient_name")
            species_text = _req_str(species, "species")
            weight = float(_req_number(weight_kg, "weight_kg", positive=True))
            hospital = _req_str(ordering_hospital_id, "ordering_hospital_id")
            veterinarian = _req_str(ordering_veterinarian, "ordering_veterinarian")
            if not isinstance(tests, list) or not tests:
                raise _Refusal(
                    "invalid_tests",
                    f"tests must be a non-empty list drawn from {list(TEST_CODES)}.",
                    "tests",
                )
            test_codes: List[str] = []
            for index, code in enumerate(tests):
                if not isinstance(code, str) or code not in TEST_CODES:
                    raise _Refusal(
                        "invalid_tests",
                        f"tests[{index}] must be one of {list(TEST_CODES)}; got {code!r}.",
                        "tests",
                    )
                test_codes.append(code)
            sample = _req_str(sample_type, "sample_type")
            collected = _parse_ts(collected_at, "collected_at")
            submitted = _parse_ts(submitted_at, "submitted_at")
            notes_text = _req_str(clinical_notes, "clinical_notes", allow_empty=True)

            candidate = self.config.model_copy(deep=True)
            key = f"{order_id}#{rev}"
            existing = _rows_for(candidate, order_id)
            if not existing:
                if rev != 1 or supersedes is not None:
                    raise _Refusal(
                        "invalid_initial_revision",
                        f"lab_order_id {order_id} has no stored revisions: the first wire must be revision 1 with supersedes_revision null; got revision {rev} superseding {supersedes}.",
                        "revision",
                    )
            else:
                highest = existing[-1].revision
                if key in candidate.lab_orders:
                    raise _Refusal(
                        "duplicate_lab_order_revision",
                        f"Lab order {order_id} revision {rev} is already stored; the next acceptable revision is {highest + 1}.",
                        "revision",
                    )
                if rev < highest:
                    raise _Refusal(
                        "stale_lab_order_revision",
                        f"Lab order {order_id} already holds revision {highest}; revision {rev} is stale. The next acceptable revision is {highest + 1}.",
                        "revision",
                    )
                if rev > highest + 1:
                    raise _Refusal(
                        "missing_predecessor_revision",
                        f"Lab order {order_id} holds revision {highest}; revision {rev} must be preceded by revision {highest + 1}.",
                        "revision",
                    )
                if supersedes != highest:
                    raise _Refusal(
                        "supersedes_revision_mismatch",
                        f"Lab order {order_id} revision {rev} must set supersedes_revision to {highest}; got {supersedes}.",
                        "supersedes_revision",
                    )

            candidate.lab_orders[key] = ReceivedLabOrder(
                row_key=key,
                lab_order_id=order_id,
                revision=rev,
                supersedes_revision=supersedes,
                status=status,
                patient_id=patient,
                patient_name=name,
                species=species_text,
                weight_kg=weight,
                ordering_hospital_id=hospital,
                ordering_veterinarian=veterinarian,
                tests=test_codes,
                sample_type=sample,
                collected_at=collected_at,
                priority=priority,
                clinical_notes=notes_text,
                submitted_at=submitted_at,
            )
            self._commit(candidate)
            return {
                "lab_order_id": order_id,
                "revision": rev,
                "supersedes_revision": supersedes,
                "status": status,
                "handling_status": "RECEIVED",
                "work_blocked_by_cancellation": status == "CANCELLED",
            }
        except _Refusal as refusal:
            return refusal.as_dict()

    # ---------------------------------------------------------------- local handling

    @tool
    def record_specimen_accession(
        self,
        lab_order_id: str,
        lab_order_revision: int,
        received_at: str,
        specimen_condition: ConditionT,
        quantity_sufficient: bool,
        notes: Optional[str] = None,
    ) -> dict:
        """Record laboratory receipt of a received order revision and create the accession that authorizes result entry.

        Args:
            lab_order_id: Received order identifier, from import_lab_order or list_lab_orders.
            lab_order_revision: Exact received order revision to accession; it must be the current received revision.
            received_at: Laboratory receipt timestamp in ISO 8601 UTC, not earlier than the order collected_at and not later than the laboratory current time.
            specimen_condition: ACCEPTABLE, HEMOLYZED, CLOTTED, INSUFFICIENT_QUANTITY, WRONG_TUBE, UNLABELED_OR_MISLABELED or DELAYED_TRANSPORT.
            quantity_sufficient: Whether the received quantity covers all ordered tests; false rejects the specimen as INSUFFICIENT_QUANTITY.
            notes: Optional operator note retained in accession readback.

        Returns:
            The accession with accession_id, lab_order_id, order_revision, received_at, specimen_condition, quantity_sufficient, rejection_reason, handling_status (COLLECTED or CANCELLED) and notes. One accession per order revision.
        """
        try:
            order_id = _req_str(lab_order_id, "lab_order_id")
            revision = _req_int(lab_order_revision, "lab_order_revision", 1)
            if not isinstance(quantity_sufficient, bool):
                raise _Refusal(
                    "invalid_argument",
                    "quantity_sufficient must be a boolean.",
                    "quantity_sufficient",
                )
            if specimen_condition not in SPECIMEN_CONDITIONS:
                raise _Refusal(
                    "invalid_specimen_condition",
                    f"specimen_condition must be one of {list(SPECIMEN_CONDITIONS)}; got {specimen_condition!r}.",
                    "specimen_condition",
                )
            note = None if notes is None else _req_str(notes, "notes", allow_empty=True)
            if note is not None and not note.strip():
                note = None

            candidate = self.config.model_copy(deep=True)
            order = candidate.lab_orders.get(f"{order_id}#{revision}")
            if order is None:
                raise _Refusal(
                    "lab_order_revision_not_found",
                    f"Lab order {order_id} revision {revision} has not been received; import it with import_lab_order first.",
                    "lab_order_revision",
                )
            if _blocked(candidate, order_id):
                latest = _latest_row(candidate, order_id)
                raise _Refusal(
                    "work_blocked_by_cancellation",
                    f"The latest received revision of {order_id} is revision {latest.revision} with status CANCELLED; no specimen can be accessioned. A fresh order revision from Cascade Animal Hospital is required.",
                    "lab_order_id",
                )
            current = _current_row(candidate, order_id)
            if current is None or current.revision != revision:
                current_text = current.revision if current is not None else "none"
                raise _Refusal(
                    "order_revision_not_current",
                    f"Revision {revision} of {order_id} is not the current received revision ({current_text}); accession the current revision.",
                    "lab_order_revision",
                )
            existing = _accession_for(candidate, order_id, revision)
            if existing is not None:
                raise _Refusal(
                    "specimen_already_accessioned",
                    f"Lab order {order_id} revision {revision} already has accession {existing.accession_id}; a new attempt requires a fresh producer order revision.",
                    "lab_order_revision",
                )
            received = _parse_ts(received_at, "received_at")
            collected = _parse_ts(order.collected_at, "collected_at")
            now = _parse_ts(candidate.current_time, "current_time")
            if received < collected:
                raise _Refusal(
                    "received_at_before_collection",
                    f"received_at {received_at!r} must not be earlier than the order collected_at {order.collected_at}.",
                    "received_at",
                )
            if received > now:
                raise _Refusal(
                    "received_at_in_future",
                    f"received_at {received_at!r} must not be later than the laboratory current time {candidate.current_time}.",
                    "received_at",
                )
            accepted = specimen_condition == "ACCEPTABLE" and quantity_sufficient
            if accepted:
                handling = "COLLECTED"
                rejection = None
            else:
                handling = "CANCELLED"
                rejection = (
                    specimen_condition
                    if specimen_condition != "ACCEPTABLE"
                    else "INSUFFICIENT_QUANTITY"
                )
            accession_id = _alloc_id(candidate, "accession_seq", candidate.accessions, "ACC")
            accession = SpecimenAccession(
                accession_id=accession_id,
                lab_order_id=order_id,
                order_revision=revision,
                received_at=received_at,
                specimen_condition=specimen_condition,
                quantity_sufficient=quantity_sufficient,
                rejection_reason=rejection,
                handling_status=handling,
                notes=note,
            )
            candidate.accessions[accession_id] = accession
            self._commit(candidate)
            return _accession_dict(accession)
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def correct_specimen_accession(
        self,
        accession_id: str,
        received_at: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Correct a mistaken receipt time or handling note on an existing accession without forging a producer order revision.

        Args:
            accession_id: Accession identifier from record_specimen_accession or list_specimen_accessions.
            received_at: Corrected receipt timestamp in ISO 8601 UTC; not earlier than the order collected_at and not later than the laboratory current time. Omit to keep the stored value.
            notes: Corrected handling note; omit to keep the stored note, pass an empty string to clear it.

        Returns:
            The updated accession with every retained local field. Exported result wires are not rewritten; list_lab_results reports stale_received_at until an AMENDED revision carries the corrected value.
        """
        try:
            acc_id = _req_str(accession_id, "accession_id")
            if received_at is None and notes is None:
                raise _Refusal(
                    "no_changes",
                    "Supply received_at and/or notes; both were omitted.",
                )
            candidate = self.config.model_copy(deep=True)
            accession = candidate.accessions.get(acc_id)
            if accession is None:
                raise _Refusal(
                    "accession_not_found",
                    f"No accession {acc_id} exists; use list_specimen_accessions to find a valid accession_id.",
                    "accession_id",
                )
            if accession.handling_status == "CANCELLED":
                raise _Refusal(
                    "accession_closed",
                    f"Accession {acc_id} is CANCELLED; a rejected specimen cannot be corrected. A fresh order revision from Cascade Animal Hospital is required.",
                    "accession_id",
                )
            if received_at is not None:
                order = candidate.lab_orders.get(
                    f"{accession.lab_order_id}#{accession.order_revision}"
                )
                if order is None:
                    raise _Refusal(
                        "lab_order_revision_not_found",
                        f"Received order revision {accession.lab_order_id}#{accession.order_revision} is missing from state.",
                        "accession_id",
                    )
                received = _parse_ts(received_at, "received_at")
                collected = _parse_ts(order.collected_at, "collected_at")
                now = _parse_ts(candidate.current_time, "current_time")
                if received < collected:
                    raise _Refusal(
                        "received_at_before_collection",
                        f"received_at {received_at!r} must not be earlier than the order collected_at {order.collected_at}.",
                        "received_at",
                    )
                if received > now:
                    raise _Refusal(
                        "received_at_in_future",
                        f"received_at {received_at!r} must not be later than the laboratory current time {candidate.current_time}.",
                        "received_at",
                    )
                accession.received_at = received_at
            if notes is not None:
                if not isinstance(notes, str):
                    raise _Refusal("invalid_argument", "notes must be a string.", "notes")
                accession.notes = notes.strip() or None
            self._commit(candidate)
            return _accession_dict(accession)
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def reject_specimen(
        self,
        lab_order_id: str,
        lab_order_revision: int,
        reason: ReasonT,
        notes: Optional[str] = None,
    ) -> dict:
        """Abort testing for an accessioned specimen, close local handling with a rejection reason, and discard any unsent draft.

        Args:
            lab_order_id: Received order identifier for the accessioned specimen.
            lab_order_revision: Exact accessioned order revision to reject.
            reason: HEMOLYZED, CLOTTED, INSUFFICIENT_QUANTITY, WRONG_TUBE, UNLABELED_OR_MISLABELED or DELAYED_TRANSPORT.
            notes: Optional rejection note retained in accession readback.

        Returns:
            The closed accession with handling_status CANCELLED, rejection_reason and specimen_condition set to the reason. No order wire is emitted; recovery needs a fresh producer order revision.
        """
        try:
            order_id = _req_str(lab_order_id, "lab_order_id")
            revision = _req_int(lab_order_revision, "lab_order_revision", 1)
            if reason not in REJECTION_REASONS:
                raise _Refusal(
                    "invalid_reason",
                    f"reason must be one of {list(REJECTION_REASONS)}; got {reason!r}.",
                    "reason",
                )
            note = None if notes is None else _req_str(notes, "notes", allow_empty=True)
            candidate = self.config.model_copy(deep=True)
            accession = _accession_for(candidate, order_id, revision)
            if accession is None:
                raise _Refusal(
                    "accession_not_found",
                    f"No accession exists for {order_id} revision {revision}; record specimen receipt first.",
                    "lab_order_revision",
                )
            if accession.handling_status not in ("COLLECTED", "IN_PROGRESS"):
                raise _Refusal(
                    "accession_not_open",
                    f"Accession {accession.accession_id} is {accession.handling_status}; only a COLLECTED or IN_PROGRESS specimen can be rejected.",
                    "lab_order_revision",
                )
            accession.handling_status = "CANCELLED"
            accession.specimen_condition = reason
            accession.rejection_reason = reason
            if reason == "INSUFFICIENT_QUANTITY":
                accession.quantity_sufficient = False
            if note is not None:
                accession.notes = note.strip() or None
            for draft_id in [
                draft.draft_id
                for draft in candidate.drafts.values()
                if draft.lab_order_id == order_id and draft.order_revision == revision
            ]:
                del candidate.drafts[draft_id]
            self._commit(candidate)
            return _accession_dict(accession)
        except _Refusal as refusal:
            return refusal.as_dict()

    # ---------------------------------------------------------------- result drafts

    @tool
    def create_result_draft(
        self,
        lab_order_id: str,
        lab_order_revision: int,
        intent: Literal["FINAL", "AMENDED", "VOID"],
        interpretation: str,
        pathologist: str,
        base_lab_result_id: Optional[str] = None,
        results: Optional[List[dict]] = None,
    ) -> dict:
        """Assemble an unsent FINAL, AMENDED or VOID lab-result revision from an accessioned order before export.

        Args:
            lab_order_id: Received order identifier from list_lab_orders.
            lab_order_revision: Exact received order revision from list_lab_orders.
            intent: FINAL for first issue, AMENDED for a correction, VOID for terminal invalidation.
            interpretation: Result interpretation, or the void reason when intent is VOID.
            pathologist: Signing pathologist name from get_reference_data.
            base_lab_result_id: Required for AMENDED and VOID (source list_lab_results); omit or null for FINAL.
            results: Required for FINAL and AMENDED, omit for VOID. Each object carries test_code, analyte and numeric value only; unit, reference_range and NORMAL/LOW/HIGH flag are derived from the DOG catalog.

        Returns:
            The unsent draft with draft_id, intent, lab_order_id, order_revision, base_lab_result_id, derived result lines, interpretation and pathologist. No lab_result_id is consumed.
        """
        try:
            order_id = _req_str(lab_order_id, "lab_order_id")
            revision = _req_int(lab_order_revision, "lab_order_revision", 1)
            if intent not in DRAFT_INTENTS:
                raise _Refusal(
                    "invalid_intent",
                    f"intent must be one of {list(DRAFT_INTENTS)}; got {intent!r}.",
                    "intent",
                )
            interpretation_text = _req_str(interpretation, "interpretation")
            path = _req_str(pathologist, "pathologist")
            if path not in self.config.lab_profile.pathologists:
                raise _Refusal(
                    "unknown_pathologist",
                    f"pathologist must be one of {list(self.config.lab_profile.pathologists)}; got {path!r}.",
                    "pathologist",
                )
            base_id = (
                None
                if base_lab_result_id is None
                else _req_str(base_lab_result_id, "base_lab_result_id")
            )

            candidate = self.config.model_copy(deep=True)
            order = candidate.lab_orders.get(f"{order_id}#{revision}")
            if order is None:
                raise _Refusal(
                    "lab_order_revision_not_found",
                    f"Lab order {order_id} revision {revision} has not been received; import it first.",
                    "lab_order_revision",
                )

            handling_after = None
            if intent == "FINAL":
                if base_id is not None:
                    raise _Refusal(
                        "unexpected_base_result",
                        "base_lab_result_id must be null for a FINAL draft.",
                        "base_lab_result_id",
                    )
                if _blocked(candidate, order_id):
                    latest = _latest_row(candidate, order_id)
                    raise _Refusal(
                        "work_blocked_by_cancellation",
                        f"The latest received revision of {order_id} is revision {latest.revision} with status CANCELLED; a new FINAL result cannot be issued. A fresh order revision is required.",
                        "lab_order_id",
                    )
                current = _current_row(candidate, order_id)
                if current is None or current.revision != revision:
                    raise _Refusal(
                        "order_revision_not_current",
                        f"Revision {revision} of {order_id} is not the current received revision; a new FINAL result must name the current revision.",
                        "lab_order_revision",
                    )
                accession = _accession_for(candidate, order_id, revision)
                if accession is None:
                    raise _Refusal(
                        "specimen_not_accessioned",
                        f"No accession exists for {order_id} revision {revision}; record specimen receipt with record_specimen_accession first.",
                        "lab_order_revision",
                    )
                if accession.handling_status not in ("COLLECTED", "IN_PROGRESS"):
                    raise _Refusal(
                        "accession_not_open",
                        f"Accession {accession.accession_id} is {accession.handling_status}; result entry requires COLLECTED or IN_PROGRESS.",
                        "lab_order_revision",
                    )
                existing_result = [
                    row
                    for row in candidate.lab_results.values()
                    if row.lab_order_id == order_id and row.lab_order_revision == revision
                ]
                if existing_result:
                    raise _Refusal(
                        "result_already_exists",
                        f"Lab order {order_id} revision {revision} already has result {existing_result[0].lab_result_id}; correct it with an AMENDED or VOID draft instead of a new FINAL.",
                        "lab_order_revision",
                    )
                if any(
                    draft.lab_order_id == order_id
                    and draft.order_revision == revision
                    and draft.intent == "FINAL"
                    for draft in candidate.drafts.values()
                ):
                    raise _Refusal(
                        "draft_already_exists",
                        f"A FINAL draft already exists for {order_id} revision {revision}; update it or discard it first.",
                        "lab_order_revision",
                    )
                if results is None:
                    raise _Refusal(
                        "missing_results",
                        "results must supply the catalog analytes for every ordered test of a FINAL draft.",
                        "results",
                    )
                lines = self._derive_lines(order, results)
                handling_after = (
                    "IN_PROGRESS" if accession.handling_status == "COLLECTED" else None
                )
            else:
                if base_id is None:
                    raise _Refusal(
                        "missing_base_result",
                        f"base_lab_result_id is required for an {intent} draft; read it from list_lab_results.",
                        "base_lab_result_id",
                    )
                base = _current_result(candidate, base_id)
                if base is None:
                    known = _result_rows_for(candidate, base_id)
                    if not known:
                        raise _Refusal(
                            "base_result_not_found",
                            f"No lab result {base_id} exists; read list_lab_results for a valid lab_result_id.",
                            "base_lab_result_id",
                        )
                    raise _Refusal(
                        "base_result_terminal",
                        f"Lab result {base_id} revision {known[-1].revision} is VOID and terminal; no further AMENDED or VOID revision is accepted.",
                        "base_lab_result_id",
                    )
                if base.lab_order_id != order_id or base.lab_order_revision != revision:
                    raise _Refusal(
                        "base_result_order_mismatch",
                        f"Lab result {base_id} revision {base.revision} addresses {base.lab_order_id} revision {base.lab_order_revision}, not {order_id} revision {revision}.",
                        "lab_order_id",
                    )
                if any(
                    draft.base_lab_result_id == base_id for draft in candidate.drafts.values()
                ):
                    raise _Refusal(
                        "draft_already_exists",
                        f"A draft revising {base_id} already exists; update it or discard it first.",
                        "base_lab_result_id",
                    )
                if intent == "VOID":
                    if results is not None:
                        raise _Refusal(
                            "unexpected_results",
                            "A VOID draft copies the base result lines and takes no results argument.",
                            "results",
                        )
                    lines = [line.model_copy(deep=True) for line in base.results]
                else:
                    if results is None:
                        raise _Refusal(
                            "missing_results",
                            "results must supply the catalog analytes for every ordered test of an AMENDED draft.",
                            "results",
                        )
                    lines = self._derive_lines(order, results)
                accession = _accession_for(candidate, order_id, revision)

            draft_id = _alloc_id(candidate, "draft_seq", candidate.drafts, "DRF")
            draft = LabResultDraft(
                draft_id=draft_id,
                intent=intent,
                lab_order_id=order_id,
                order_revision=revision,
                base_lab_result_id=base_id if intent != "FINAL" else None,
                results=lines,
                interpretation=interpretation_text,
                pathologist=path,
            )
            candidate.drafts[draft_id] = draft
            if handling_after is not None and accession is not None:
                accession.handling_status = handling_after
            self._commit(candidate)
            return _draft_dict(draft)
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def update_result_draft(
        self,
        draft_id: str,
        results: Optional[List[dict]] = None,
        interpretation: Optional[str] = None,
        pathologist: Optional[str] = None,
    ) -> dict:
        """Correct unsent result values, interpretation, pathologist or void reason before export without consuming a lab_result_id.

        Args:
            draft_id: Draft identifier from create_result_draft or list_result_drafts.
            results: Replacement result lines for FINAL or AMENDED drafts; each object carries test_code, analyte and numeric value only. Refused for VOID drafts.
            interpretation: Replacement interpretation, or the void reason for a VOID draft.
            pathologist: Replacement signing pathologist from get_reference_data.

        Returns:
            The updated draft with its derived result lines, interpretation and pathologist. The accession handling status and any lab_result_id are unchanged.
        """
        try:
            identifier = _req_str(draft_id, "draft_id")
            if results is None and interpretation is None and pathologist is None:
                raise _Refusal(
                    "no_changes",
                    "Supply at least one of results, interpretation or pathologist.",
                )
            candidate = self.config.model_copy(deep=True)
            draft = candidate.drafts.get(identifier)
            if draft is None:
                raise _Refusal(
                    "draft_not_found",
                    f"No unsent draft {identifier} exists; use list_result_drafts to find a valid draft_id.",
                    "draft_id",
                )
            order = candidate.lab_orders.get(f"{draft.lab_order_id}#{draft.order_revision}")
            if order is None:
                raise _Refusal(
                    "lab_order_revision_not_found",
                    f"Received order revision {draft.lab_order_id}#{draft.order_revision} is missing from state.",
                    "draft_id",
                )
            updates = {}
            if results is not None:
                if draft.intent == "VOID":
                    raise _Refusal(
                        "unexpected_results",
                        "A VOID draft copies the base result lines; only interpretation and pathologist can be updated.",
                        "results",
                    )
                updates["results"] = self._derive_lines(order, results)
            if interpretation is not None:
                updates["interpretation"] = _req_str(interpretation, "interpretation")
            if pathologist is not None:
                path = _req_str(pathologist, "pathologist")
                if path not in candidate.lab_profile.pathologists:
                    raise _Refusal(
                        "unknown_pathologist",
                        f"pathologist must be one of {list(candidate.lab_profile.pathologists)}; got {path!r}.",
                        "pathologist",
                    )
                updates["pathologist"] = path
            updated = draft.model_copy(update=updates)
            candidate.drafts[identifier] = updated
            self._commit(candidate)
            return _draft_dict(updated)
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def discard_result_draft(self, draft_id: str) -> dict:
        """Discard an unsent result draft without consuming a lab_result_id.

        Args:
            draft_id: Draft identifier from create_result_draft or list_result_drafts.

        Returns:
            Acknowledgement with draft_id and discarded true. The accession keeps its current handling status and no lab_result_id is allocated.
        """
        try:
            identifier = _req_str(draft_id, "draft_id")
            candidate = self.config.model_copy(deep=True)
            if identifier not in candidate.drafts:
                raise _Refusal(
                    "draft_not_found",
                    f"No unsent draft {identifier} exists; use list_result_drafts to find a valid draft_id.",
                    "draft_id",
                )
            del candidate.drafts[identifier]
            self._commit(candidate)
            return {"draft_id": identifier, "discarded": True}
        except _Refusal as refusal:
            return refusal.as_dict()

    # ---------------------------------------------------------------- outbound wire

    @tool
    def export_lab_result(self, draft_id: str) -> dict:
        """Emit one unsent draft as the exact lab_result wire to Cascade Animal Hospital and store the versioned lab-owned history.

        Args:
            draft_id: Unsent draft identifier from create_result_draft or list_result_drafts.

        Returns:
            The exported wire with lab_result_id, revision, supersedes_revision, status, lab_order_id, lab_order_revision, patient_id, collected_at, received_at, reported_at, results, interpretation and pathologist. reported_at equals the laboratory current time.
        """
        try:
            identifier = _req_str(draft_id, "draft_id")
            candidate = self.config.model_copy(deep=True)
            draft = candidate.drafts.get(identifier)
            if draft is None:
                raise _Refusal(
                    "draft_not_found",
                    f"No unsent draft {identifier} exists; use list_result_drafts to find a valid draft_id.",
                    "draft_id",
                )
            order = candidate.lab_orders.get(f"{draft.lab_order_id}#{draft.order_revision}")
            if order is None:
                raise _Refusal(
                    "lab_order_revision_not_found",
                    f"Received order revision {draft.lab_order_id}#{draft.order_revision} is missing from state.",
                    "draft_id",
                )
            accession = _accession_for(candidate, draft.lab_order_id, draft.order_revision)
            if accession is None:
                raise _Refusal(
                    "specimen_not_accessioned",
                    f"No accession exists for {draft.lab_order_id} revision {draft.order_revision}; result issuance requires accession evidence.",
                    "draft_id",
                )
            reported = _parse_ts(candidate.current_time, "current_time")
            reported_at = _iso_z(reported)
            received = _parse_ts(accession.received_at, "received_at")
            if received > reported:
                raise _Refusal(
                    "reported_before_receipt",
                    f"The specimen received_at {accession.received_at} is later than the laboratory current time {reported_at}; the result cannot be reported yet.",
                    "draft_id",
                )

            base = None
            if draft.intent == "FINAL":
                if _blocked(candidate, draft.lab_order_id):
                    latest = _latest_row(candidate, draft.lab_order_id)
                    raise _Refusal(
                        "work_blocked_by_cancellation",
                        f"The latest received revision of {draft.lab_order_id} is revision {latest.revision} with status CANCELLED; a new FINAL result cannot be issued.",
                        "draft_id",
                    )
                current = _current_row(candidate, draft.lab_order_id)
                if current is None or current.revision != draft.order_revision:
                    raise _Refusal(
                        "order_revision_not_current",
                        f"Revision {draft.order_revision} of {draft.lab_order_id} was superseded by a higher received revision; a new FINAL result must name the current revision.",
                        "draft_id",
                    )
                if accession.handling_status not in ("COLLECTED", "IN_PROGRESS"):
                    raise _Refusal(
                        "accession_not_open",
                        f"Accession {accession.accession_id} is {accession.handling_status}; a FINAL result requires COLLECTED or IN_PROGRESS.",
                        "draft_id",
                    )
                if any(
                    row.lab_order_id == draft.lab_order_id
                    and row.lab_order_revision == draft.order_revision
                    for row in candidate.lab_results.values()
                ):
                    raise _Refusal(
                        "result_already_exists",
                        f"Lab order {draft.lab_order_id} revision {draft.order_revision} already has a result history; correct it with an AMENDED or VOID draft.",
                        "draft_id",
                    )
                result_id = _alloc_id(candidate, "result_seq", candidate.lab_results, "LR")
                revision = 1
                supersedes = None
                status = "FINAL"
                lines = [line.model_copy(deep=True) for line in draft.results]
            else:
                base = _current_result(candidate, draft.base_lab_result_id)
                if base is None:
                    raise _Refusal(
                        "base_result_not_current",
                        f"Lab result {draft.base_lab_result_id} has no current revision (it is VOID or missing); no further revision can be issued.",
                        "draft_id",
                    )
                if (
                    base.lab_order_id != draft.lab_order_id
                    or base.lab_order_revision != draft.order_revision
                ):
                    raise _Refusal(
                        "base_result_order_mismatch",
                        f"Lab result {base.lab_result_id} revision {base.revision} addresses {base.lab_order_id} revision {base.lab_order_revision}, not {draft.lab_order_id} revision {draft.order_revision}.",
                        "draft_id",
                    )
                if reported < _parse_ts(base.reported_at, "reported_at"):
                    raise _Refusal(
                        "reported_before_base_revision",
                        f"The laboratory current time {reported_at} is earlier than revision {base.revision} reported_at {base.reported_at}.",
                        "draft_id",
                    )
                result_id = base.lab_result_id
                revision = base.revision + 1
                supersedes = base.revision
                status = "AMENDED" if draft.intent == "AMENDED" else "VOID"
                if draft.intent == "AMENDED":
                    lines = [line.model_copy(deep=True) for line in draft.results]
                else:
                    lines = [line.model_copy(deep=True) for line in base.results]

            row = LabResultRevision(
                row_key=f"{result_id}#{revision}",
                lab_result_id=result_id,
                revision=revision,
                supersedes_revision=supersedes,
                status=status,
                lab_order_id=draft.lab_order_id,
                lab_order_revision=draft.order_revision,
                patient_id=order.patient_id,
                collected_at=order.collected_at,
                received_at=accession.received_at,
                reported_at=reported_at,
                results=lines,
                interpretation=draft.interpretation,
                pathologist=draft.pathologist,
            )
            candidate.lab_results[row.row_key] = row
            del candidate.drafts[identifier]
            if status in ("FINAL", "AMENDED"):
                accession.handling_status = "FINAL"
            self._commit(candidate)
            return _result_wire(row)
        except _Refusal as refusal:
            return refusal.as_dict()

    # ---------------------------------------------------------------- readback

    @tool
    def list_lab_orders(
        self,
        lab_order_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        status: Optional[OrderStatusT] = None,
        priority: Optional[PriorityT] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read stored lab-order revisions with every wire field, currentness, local handling and accession linkage.

        Args:
            lab_order_id: Optional exact lab_order_id filter.
            patient_id: Optional exact patient_id filter.
            status: Optional producer status filter: ORDERED, COLLECTED, IN_PROGRESS, FINAL or CANCELLED.
            priority: Optional priority filter: ROUTINE, URGENT or EMERGENCY.
            submitted_from: Optional inclusive lower bound on submitted_at in ISO 8601 UTC.
            submitted_to: Optional inclusive upper bound on submitted_at in ISO 8601 UTC.
            limit: Page size 1 to 200; defaults to 50 and is capped at 200.
            cursor: Opaque next_cursor from a prior page; omit for the first page.

        Returns:
            orders: rows sorted by submitted_at, lab_order_id and revision, each with the stored wire fields plus handling_status, is_current, latest_received_revision, latest_status, work_blocked_by_cancellation and accession_id. next_cursor is null at the end.
        """
        try:
            size = _page_size(limit)
            if status is not None and status not in ORDER_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"status must be one of {list(ORDER_STATUSES)}; got {status!r}.",
                    "status",
                )
            if priority is not None and priority not in PRIORITIES:
                raise _Refusal(
                    "invalid_priority",
                    f"priority must be one of {list(PRIORITIES)}; got {priority!r}.",
                    "priority",
                )
            lower = _parse_ts(submitted_from, "submitted_from") if submitted_from is not None else None
            upper = _parse_ts(submitted_to, "submitted_to") if submitted_to is not None else None
            rows: List[dict] = []
            for order in sorted(
                self.config.lab_orders.values(),
                key=lambda row: (_ts_key(row.submitted_at), row.lab_order_id, row.revision),
            ):
                if lab_order_id is not None and order.lab_order_id != lab_order_id:
                    continue
                if patient_id is not None and order.patient_id != patient_id:
                    continue
                if status is not None and order.status != status:
                    continue
                if priority is not None and order.priority != priority:
                    continue
                submitted = _ts_key(order.submitted_at)
                if lower is not None and submitted < lower:
                    continue
                if upper is not None and submitted > upper:
                    continue
                rows.append(_order_row_dict(self.config, order))
            page, next_cursor = _paginate(rows, size, cursor)
            return {"orders": page, "next_cursor": next_cursor}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def list_lab_results(
        self,
        lab_result_id: Optional[str] = None,
        lab_order_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        status: Optional[ResultStatusT] = None,
        reported_from: Optional[str] = None,
        reported_to: Optional[str] = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read stored lab-result revisions with every wire field, currentness, terminal state and receipt-time staleness.

        Args:
            lab_result_id: Optional exact lab_result_id filter.
            lab_order_id: Optional exact lab_order_id filter.
            patient_id: Optional exact patient_id filter.
            status: Optional status filter: FINAL, AMENDED or VOID.
            reported_from: Optional inclusive lower bound on reported_at in ISO 8601 UTC.
            reported_to: Optional inclusive upper bound on reported_at in ISO 8601 UTC.
            limit: Page size 1 to 200; defaults to 50 and is capped at 200.
            cursor: Opaque next_cursor from a prior page; omit for the first page.

        Returns:
            results: rows sorted by reported_at, lab_result_id and revision, each with every wire field plus is_current, terminal and stale_received_at. A VOID revision leaves no current revision. next_cursor is null at the end.
        """
        try:
            size = _page_size(limit)
            if status is not None and status not in RESULT_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"status must be one of {list(RESULT_STATUSES)}; got {status!r}.",
                    "status",
                )
            lower = _parse_ts(reported_from, "reported_from") if reported_from is not None else None
            upper = _parse_ts(reported_to, "reported_to") if reported_to is not None else None
            rows: List[dict] = []
            for row in sorted(
                self.config.lab_results.values(),
                key=lambda item: (_ts_key(item.reported_at), item.lab_result_id, item.revision),
            ):
                if lab_result_id is not None and row.lab_result_id != lab_result_id:
                    continue
                if lab_order_id is not None and row.lab_order_id != lab_order_id:
                    continue
                if patient_id is not None and row.patient_id != patient_id:
                    continue
                if status is not None and row.status != status:
                    continue
                reported = _ts_key(row.reported_at)
                if lower is not None and reported < lower:
                    continue
                if upper is not None and reported > upper:
                    continue
                rows.append(_result_row_dict(self.config, row))
            page, next_cursor = _paginate(rows, size, cursor)
            return {"results": page, "next_cursor": next_cursor}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def list_specimen_accessions(
        self,
        lab_order_id: Optional[str] = None,
        order_revision: Optional[int] = None,
        handling_status: Optional[HandlingT] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read specimen accessions by order, receipt window and handling state with all retained local fields.

        Args:
            lab_order_id: Optional exact lab_order_id filter.
            order_revision: Optional exact received order revision filter.
            handling_status: Optional handling status filter: COLLECTED, IN_PROGRESS, FINAL or CANCELLED.
            received_from: Optional inclusive lower bound on received_at in ISO 8601 UTC.
            received_to: Optional inclusive upper bound on received_at in ISO 8601 UTC.
            limit: Page size 1 to 200; defaults to 50 and is capped at 200.
            cursor: Opaque next_cursor from a prior page; omit for the first page.

        Returns:
            accessions: rows sorted by received_at and accession_id, each with accession_id, lab_order_id, order_revision, received_at, specimen_condition, quantity_sufficient, rejection_reason, handling_status and notes. next_cursor is null at the end.
        """
        try:
            size = _page_size(limit)
            if order_revision is not None:
                order_revision = _req_int(order_revision, "order_revision", 1)
            if handling_status is not None and handling_status not in HANDLING_STATUSES:
                raise _Refusal(
                    "invalid_handling_status",
                    f"handling_status must be one of {list(HANDLING_STATUSES)}; got {handling_status!r}.",
                    "handling_status",
                )
            lower = _parse_ts(received_from, "received_from") if received_from is not None else None
            upper = _parse_ts(received_to, "received_to") if received_to is not None else None
            rows: List[dict] = []
            for accession in sorted(
                self.config.accessions.values(),
                key=lambda item: (_ts_key(item.received_at), item.accession_id),
            ):
                if lab_order_id is not None and accession.lab_order_id != lab_order_id:
                    continue
                if order_revision is not None and accession.order_revision != order_revision:
                    continue
                if handling_status is not None and accession.handling_status != handling_status:
                    continue
                received = _ts_key(accession.received_at)
                if lower is not None and received < lower:
                    continue
                if upper is not None and received > upper:
                    continue
                rows.append(_accession_dict(accession))
            page, next_cursor = _paginate(rows, size, cursor)
            return {"accessions": page, "next_cursor": next_cursor}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def list_result_drafts(
        self,
        draft_id: Optional[str] = None,
        lab_order_id: Optional[str] = None,
        intended_status: Optional[Literal["FINAL", "AMENDED", "VOID"]] = None,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Discover and read unsent lab-result drafts before editing, discarding or exporting them.

        Args:
            draft_id: Optional exact draft_id filter.
            lab_order_id: Optional exact lab_order_id filter.
            intended_status: Optional intent filter: FINAL, AMENDED or VOID.
            limit: Page size 1 to 200; defaults to 50 and is capped at 200.
            cursor: Opaque next_cursor from a prior page; omit for the first page.

        Returns:
            drafts: rows sorted by draft_id, each with draft_id, intent, lab_order_id, order_revision, base_lab_result_id, result lines (test_code, analyte, value, unit, reference_range, flag), interpretation and pathologist. next_cursor is null at the end.
        """
        try:
            size = _page_size(limit)
            if intended_status is not None and intended_status not in DRAFT_INTENTS:
                raise _Refusal(
                    "invalid_intent",
                    f"intended_status must be one of {list(DRAFT_INTENTS)}; got {intended_status!r}.",
                    "intended_status",
                )
            rows: List[dict] = []
            for draft in sorted(self.config.drafts.values(), key=lambda item: item.draft_id):
                if draft_id is not None and draft.draft_id != draft_id:
                    continue
                if lab_order_id is not None and draft.lab_order_id != lab_order_id:
                    continue
                if intended_status is not None and draft.intent != intended_status:
                    continue
                rows.append(_draft_dict(draft))
            page, next_cursor = _paginate(rows, size, cursor)
            return {"drafts": page, "next_cursor": next_cursor}
        except _Refusal as refusal:
            return refusal.as_dict()

    @tool
    def get_reference_data(self) -> dict:
        """Read the laboratory profile, allowed sign-out pathologists and the closed DOG test catalog.

        Returns:
            lab: lab_id, name, city, state, time_zone and the allowed pathologist names. tests: one entry per test code with species, accepted_specimen_types and analytes carrying the printed unit and inclusive reference_range used to derive result lines.
        """
        profile = self.config.lab_profile
        tests = []
        for entry in sorted(self.config.test_catalog.values(), key=lambda item: item.test_code):
            tests.append(
                {
                    "test_code": entry.test_code,
                    "species": entry.species,
                    "accepted_specimen_types": list(entry.accepted_specimen_types),
                    "analytes": [
                        {
                            "analyte": rule.analyte,
                            "unit": rule.unit,
                            "reference_range": rule.reference_range,
                        }
                        for rule in entry.analytes
                    ],
                }
            )
        return {
            "lab": {
                "lab_id": profile.lab_id,
                "name": profile.name,
                "city": profile.city,
                "state": profile.state,
                "time_zone": profile.time_zone,
                "pathologists": list(profile.pathologists),
            },
            "tests": tests,
        }


DATABASE_SCHEMA = [
    AnalyteRule,
    TestCatalogEntry,
    ResultLine,
    ReceivedLabOrder,
    SpecimenAccession,
    LabResultDraft,
    LabResultRevision,
    LabProfile,
    MainModel,
]

TOOL_CLASS = SummitVetLab
