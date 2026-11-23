"""Black Hills Regional Hospital discharge-planning console (BHDME-2026).

Member of the Black Hills DME Network for the 2026-27 respiratory season.  The
hospital owns inpatient discharge cases and the versioned DME order exported to
Prairie DME Supply, and receives supplier delivery confirmations and home-setup
reports as evidence.  All state is held in ``MainModel``.
"""

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Fixed network reference data
# --------------------------------------------------------------------------- #

NETWORK_ID = "BHDME-2026"
HOSPITAL_ID = "BH-HOSP-01"
SUPPLIER_ID = "PRA-DME-01"
PAYER_ID = "GPA-2026"
AGENCY_ID = "FHR-07"
MANUFACTURER_ID = "SUM-DME-04"

SEASON_START = date(2026, 9, 1)
SEASON_END = date(2027, 3, 31)

DEFAULT_NPI = "1234567890"

EQUIPMENT_CATALOG: Dict[str, str] = {
    "E0470": "Bi-level PAP device",
    "E1390": "Oxygen concentrator",
    "E0601": "CPAP device",
    "E0302": "Bariatric hospital bed",
}

SUPPLIER_MEMBER_IDS = (SUPPLIER_ID, MANUFACTURER_ID, AGENCY_ID)

DESTINATION_TYPES = (
    "HOME",
    "SKILLED_NURSING_FACILITY",
    "ASSISTED_LIVING_FACILITY",
    "OTHER_INPATIENT_FACILITY",
)

OPENING_CASE_ID = "CASE-BH-2026-1187"
OPENING_ORDER_ID = "DME-2026-0042"

ORDER_WIRE_FIELDS = [
    "network_id",
    "order_id",
    "order_version",
    "order_status",
    "case_id",
    "hospital_id",
    "patient_reference",
    "payer_id",
    "ordering_physician_npi",
    "equipment_code",
    "equipment_description",
    "quantity",
    "delivery_street",
    "delivery_city",
    "delivery_state",
    "delivery_postal_code",
    "requested_delivery_date",
    "discharge_date",
    "order_notes",
    "ordered_at",
    "supersedes_version",
]

CASE_FIELDS = [
    "case_id",
    "hospital_id",
    "patient_reference",
    "payer_id",
    "discharge_destination_type",
    "caregiver_present",
    "discharge_date",
    "chosen_supplier_id",
    "supplier_choice_disclosure_documented",
]

DELIVERY_WIRE_FIELDS = [
    "network_id",
    "delivery_id",
    "delivery_version",
    "delivery_status",
    "order_id",
    "order_version",
    "supplier_id",
    "patient_reference",
    "equipment_code",
    "serial_number",
    "delivered_at",
    "delivery_address_verified",
    "caregiver_present",
    "delivery_notes",
    "supersedes_version",
]

SETUP_WIRE_FIELDS = [
    "network_id",
    "setup_report_id",
    "setup_report_version",
    "setup_report_status",
    "setup_request_id",
    "setup_request_version",
    "order_id",
    "order_version",
    "agency_id",
    "patient_reference",
    "visit_date",
    "therapist_name",
    "therapy_modality",
    "device_serial_number",
    "patient_tolerance",
    "education_completed",
    "follow_up_date",
    "reported_at",
    "supersedes_version",
]

REQUIRED_CANDIDATE_FIELDS = [
    "patient_reference",
    "payer_id",
    "ordering_physician_npi",
    "equipment_code",
    "quantity",
    "delivery_street",
    "delivery_city",
    "delivery_state",
    "delivery_postal_code",
    "requested_delivery_date",
    "discharge_date",
    "order_notes",
    "ordered_at",
]

# Values compared when deciding whether a correction payload actually changed.
ORDER_PAYLOAD_FIELDS = [
    "patient_reference",
    "payer_id",
    "ordering_physician_npi",
    "equipment_code",
    "equipment_description",
    "quantity",
    "delivery_street",
    "delivery_city",
    "delivery_state",
    "delivery_postal_code",
    "requested_delivery_date",
    "discharge_date",
    "order_notes",
    "ordered_at",
]


# --------------------------------------------------------------------------- #
# Refusals
# --------------------------------------------------------------------------- #

class _Refusal(Exception):
    """A controlled refusal: no part of the state is written."""

    def __init__(self, code: str, message: str, fields: Optional[List[str]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = list(fields or [])


def _envelope(exc: _Refusal) -> dict:
    return {
        "success": False,
        "error": {
            "code": exc.code,
            "message": exc.message,
            "fields": exc.fields,
        },
    }


# --------------------------------------------------------------------------- #
# Time helpers (America/Denver calendar dates, UTC wire timestamps)
# --------------------------------------------------------------------------- #

def _parse_ts(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("must be a non-empty ISO 8601 UTC timestamp")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("must carry a UTC designator or offset, e.g. 2026-09-18T17:45:00Z")
    return parsed.astimezone(timezone.utc)


def _fmt_ts(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value: str) -> date:
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", value):
        raise ValueError("must be an ISO 8601 calendar date (YYYY-MM-DD)")
    return datetime.strptime(value, "%Y-%m-%d").date()


def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def _denver_offset(utc_dt: datetime) -> timedelta:
    year = utc_dt.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(0, 0), tzinfo=timezone.utc) + timedelta(hours=9)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(0, 0), tzinfo=timezone.utc) + timedelta(hours=8)
    return timedelta(hours=-6) if dst_start <= utc_dt < dst_end else timedelta(hours=-7)


def _denver_date(utc_dt: datetime) -> date:
    return (utc_dt + _denver_offset(utc_dt)).date()


# --------------------------------------------------------------------------- #
# Runtime-boundary validators
# --------------------------------------------------------------------------- #

def _text(value, name: str) -> str:
    if not isinstance(value, str) or isinstance(value, bool):
        raise _Refusal("INVALID_INPUT", f"{name} must be a string.", [name])
    if not value.strip():
        raise _Refusal("INVALID_INPUT", f"{name} must not be empty.", [name])
    return value


def _flag(value, name: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_INPUT", f"{name} must be a JSON boolean (true or false).", [name])
    return value


def _int_min(value, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_INPUT", f"{name} must be an integer.", [name])
    if value < minimum:
        raise _Refusal("INVALID_INPUT", f"{name} must be at least {minimum}.", [name])
    return value


def _date_text(value, name: str) -> str:
    try:
        _parse_date(value)
    except ValueError as exc:
        raise _Refusal("INVALID_DATE", f"{name} {exc}.", [name])
    return value


def _ts_raw(value, name: str) -> str:
    """Validate an ISO 8601 UTC timestamp and keep the caller's value verbatim."""
    try:
        _parse_ts(value)
    except ValueError as exc:
        raise _Refusal("INVALID_TIMESTAMP", f"{name} {exc}.", [name])
    return value


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #

class EquipmentItem(BaseModel):
    code: str = Field(description="HCPCS code: E0470, E1390, E0601 or E0302.")
    description: str = Field(description="Canonical equipment description for the code.")


class DischargeCase(BaseModel):
    case_id: str = Field(description="Server-generated CASE-BH-2026-#### business key.")
    hospital_id: Literal["BH-HOSP-01"] = Field(default=HOSPITAL_ID, description="Always BH-HOSP-01.")
    patient_reference: str = Field(description="Pseudonymous patient key such as PT-BH-7741; never a name.")
    payer_id: Literal["GPA-2026"] = Field(default=PAYER_ID, description="Network payer identifier; GPA-2026 in this scope.")
    discharge_destination_type: Literal[
        "HOME",
        "SKILLED_NURSING_FACILITY",
        "ASSISTED_LIVING_FACILITY",
        "OTHER_INPATIENT_FACILITY",
    ] = Field(description="Discharge destination; only HOME is a qualified home for SENT order export.")
    caregiver_present: bool = Field(description="Whether a caregiver is present for home setup.")
    discharge_date: str = Field(description="Planned or actual discharge date in America/Denver, YYYY-MM-DD.")
    chosen_supplier_id: Literal["PRA-DME-01", "SUM-DME-04", "FHR-07"] = Field(
        description="Patient-chosen network supplier; only PRA-DME-01 has an export handoff."
    )
    supplier_choice_disclosure_documented: bool = Field(
        description="Whether the patient or representative was informed of freedom of supplier choice."
    )


class DmeOrder(BaseModel):
    network_id: Literal["BHDME-2026"] = Field(default=NETWORK_ID, description="Always BHDME-2026.")
    order_id: str = Field(description="DME-2026-#### business key allocated at first export.")
    order_version: int = Field(ge=1, description="Integer version starting at 1.")
    order_status: Literal["SENT", "WITHDRAWN"] = Field(description="SENT or the terminal WITHDRAWN version.")
    case_id: str = Field(description="DischargeCase business key cited by the order.")
    hospital_id: Literal["BH-HOSP-01"] = Field(default=HOSPITAL_ID, description="Always BH-HOSP-01.")
    patient_reference: str = Field(description="Pseudonymous patient key carried on the wire.")
    payer_id: Literal["GPA-2026"] = Field(default=PAYER_ID, description="Payer identifier carried on the wire.")
    ordering_physician_npi: str = Field(description="Ten-digit ordering physician NPI.")
    equipment_code: str = Field(description="HCPCS code from the season catalog.")
    equipment_description: str = Field(description="Canonical description derived from the catalog.")
    quantity: int = Field(ge=1, description="Units in integer each.")
    delivery_street: str = Field(description="Patient delivery street address.")
    delivery_city: str = Field(description="Patient delivery city.")
    delivery_state: str = Field(description="Two-letter state; SD for this service area.")
    delivery_postal_code: str = Field(description="Patient delivery postal code.")
    requested_delivery_date: str = Field(description="Requested delivery date in America/Denver, YYYY-MM-DD.")
    discharge_date: str = Field(description="Discharge date in America/Denver, YYYY-MM-DD.")
    order_notes: str = Field(description="Order notes supporting review, such as CPAP failure and setup needs.")
    ordered_at: str = Field(description="ISO 8601 UTC timestamp of the order event.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the immediately prior order_version."
    )


class OrderCandidateValues(BaseModel):
    patient_reference: Optional[str] = Field(default=None, description="Candidate patient key copied from the case.")
    payer_id: Optional[str] = Field(default=None, description="Candidate payer identifier copied from the case.")
    ordering_physician_npi: Optional[str] = Field(default=None, description="Candidate ten-digit ordering physician NPI.")
    equipment_code: Optional[str] = Field(default=None, description="Candidate HCPCS equipment code.")
    equipment_description: Optional[str] = Field(default=None, description="Canonical description for a catalog code.")
    quantity: Optional[int] = Field(default=None, ge=1, description="Candidate unit count in integer each.")
    delivery_street: Optional[str] = Field(default=None, description="Candidate delivery street address.")
    delivery_city: Optional[str] = Field(default=None, description="Candidate delivery city.")
    delivery_state: Optional[str] = Field(default=None, description="Candidate two-letter state; SD only.")
    delivery_postal_code: Optional[str] = Field(default=None, description="Candidate delivery postal code.")
    requested_delivery_date: Optional[str] = Field(default=None, description="Candidate requested delivery date.")
    discharge_date: Optional[str] = Field(default=None, description="Candidate discharge date copied from the case.")
    order_notes: Optional[str] = Field(default=None, description="Candidate order notes.")
    ordered_at: Optional[str] = Field(default=None, description="Candidate ISO 8601 UTC order timestamp.")


class OrderDraft(BaseModel):
    draft_id: str = Field(description="Server-generated opaque local draft identifier.")
    case_id: str = Field(description="DischargeCase business key for the draft.")
    purpose: Literal["NEW", "CORRECTION", "WITHDRAWAL"] = Field(description="NEW, CORRECTION or WITHDRAWAL.")
    base_order_id: Optional[str] = Field(default=None, description="Null for NEW; existing order_id otherwise.")
    base_order_version: Optional[int] = Field(default=None, description="Null for NEW; current version otherwise.")
    planned_order_version: int = Field(ge=1, description="1 for NEW; base_order_version plus one otherwise.")
    planned_supersedes_version: Optional[int] = Field(default=None, description="Null for NEW; else base_order_version.")
    intended_order_status: Literal["SENT", "WITHDRAWN"] = Field(description="SENT for NEW/CORRECTION; WITHDRAWN for WITHDRAWAL.")
    candidate_values: OrderCandidateValues = Field(
        default_factory=OrderCandidateValues, description="Working copy of the future order wire values."
    )


class ReceivedDeliveryConfirmation(BaseModel):
    network_id: Literal["BHDME-2026"] = Field(default=NETWORK_ID, description="Always BHDME-2026.")
    delivery_id: str = Field(description="Supplier delivery business identifier.")
    delivery_version: int = Field(ge=1, description="Integer version starting at 1.")
    delivery_status: Literal["DELIVERED", "EXCEPTION", "VOID"] = Field(description="Status as received.")
    order_id: str = Field(description="Cited hospital order business identifier; may be unknown locally.")
    order_version: int = Field(ge=1, description="Cited order version.")
    supplier_id: Literal["PRA-DME-01"] = Field(default=SUPPLIER_ID, description="PRA-DME-01.")
    patient_reference: str = Field(description="Patient key as received.")
    equipment_code: str = Field(description="Equipment code as received.")
    serial_number: str = Field(description="One serialized unit identifier.")
    delivered_at: str = Field(description="ISO 8601 UTC delivery timestamp.")
    delivery_address_verified: bool = Field(description="Whether the delivery address was verified.")
    caregiver_present: bool = Field(description="Whether a caregiver was present.")
    delivery_notes: str = Field(description="Supplier delivery notes as received.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the immediately prior delivery_version."
    )


class ReceivedSetupReport(BaseModel):
    network_id: Literal["BHDME-2026"] = Field(default=NETWORK_ID, description="Always BHDME-2026.")
    setup_report_id: str = Field(description="Home health report business identifier.")
    setup_report_version: int = Field(ge=1, description="Integer version starting at 1.")
    setup_report_status: Literal["DRAFT", "FINAL", "CORRECTED", "VOID"] = Field(description="Status as received.")
    setup_request_id: str = Field(description="Cited supplier setup request identifier.")
    setup_request_version: int = Field(ge=1, description="Cited setup request version.")
    order_id: str = Field(description="Cited hospital order business identifier; may be unknown locally.")
    order_version: int = Field(ge=1, description="Cited order version.")
    agency_id: Literal["FHR-07"] = Field(default=AGENCY_ID, description="FHR-07.")
    patient_reference: str = Field(description="Patient key as received.")
    visit_date: str = Field(description="Home visit date in America/Denver, YYYY-MM-DD.")
    therapist_name: str = Field(description="Therapist name as received.")
    therapy_modality: str = Field(description="Therapy modality text as received.")
    device_serial_number: str = Field(description="Serialized device identifier from the visit.")
    patient_tolerance: Literal["TOLERATED", "PARTIAL", "NOT_TOLERATED"] = Field(description="Tolerance as received.")
    education_completed: bool = Field(description="Whether patient education was completed.")
    follow_up_date: str = Field(description="Follow-up date in America/Denver, YYYY-MM-DD.")
    reported_at: str = Field(description="ISO 8601 UTC report timestamp.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the immediately prior setup_report_version."
    )


def _default_equipment() -> Dict[str, EquipmentItem]:
    return {code: EquipmentItem(code=code, description=text) for code, text in EQUIPMENT_CATALOG.items()}


def _default_cases() -> Dict[str, DischargeCase]:
    case = DischargeCase(
        case_id=OPENING_CASE_ID,
        patient_reference="PT-BH-7741",
        payer_id=PAYER_ID,
        discharge_destination_type="HOME",
        caregiver_present=True,
        discharge_date="2026-09-15",
        chosen_supplier_id=SUPPLIER_ID,
        supplier_choice_disclosure_documented=True,
    )
    return {case.case_id: case}


def _default_orders() -> Dict[str, DmeOrder]:
    order = DmeOrder(
        order_id=OPENING_ORDER_ID,
        order_version=1,
        order_status="SENT",
        case_id=OPENING_CASE_ID,
        patient_reference="PT-BH-7741",
        payer_id=PAYER_ID,
        ordering_physician_npi=DEFAULT_NPI,
        equipment_code="E0470",
        equipment_description="Bi-level PAP device",
        quantity=1,
        delivery_street="918 Sitka Avenue",
        delivery_city="Rapid City",
        delivery_state="SD",
        delivery_postal_code="57701",
        requested_delivery_date="2026-09-18",
        discharge_date="2026-09-15",
        order_notes="Patient requires bi-level PAP; caregiver present for setup.",
        ordered_at="2026-09-14T13:40:00Z",
        supersedes_version=None,
    )
    return {"%sV%d" % (order.order_id, order.order_version): order}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T14:00:00Z", description="Current instant in ISO 8601 UTC; runtime-owned clock."
    )
    equipment_catalog: Dict[str, EquipmentItem] = Field(
        default_factory=_default_equipment, description="Fixed season HCPCS catalog used for order validation."
    )
    cases: Dict[str, DischargeCase] = Field(
        default_factory=_default_cases, description="Inpatient discharge cases keyed by case_id."
    )
    orders: Dict[str, DmeOrder] = Field(
        default_factory=_default_orders,
        description="Exported DME order versions keyed by '<order_id>V<order_version>'.",
    )
    drafts: Dict[str, OrderDraft] = Field(
        default_factory=dict, description="Unsent local order drafts keyed by draft_id."
    )
    delivery_confirmations: Dict[str, ReceivedDeliveryConfirmation] = Field(
        default_factory=dict,
        description="Received supplier delivery confirmations keyed by '<delivery_id>V<delivery_version>'.",
    )
    setup_reports: Dict[str, ReceivedSetupReport] = Field(
        default_factory=dict,
        description="Received home-setup reports keyed by '<setup_report_id>V<setup_report_version>'.",
    )


DATABASE_SCHEMA = [
    EquipmentItem,
    DischargeCase,
    DmeOrder,
    OrderCandidateValues,
    OrderDraft,
    ReceivedDeliveryConfirmation,
    ReceivedSetupReport,
    MainModel,
]


# --------------------------------------------------------------------------- #
# Serializers (public response contracts only)
# --------------------------------------------------------------------------- #

def _case_dict(case: DischargeCase) -> dict:
    return {name: getattr(case, name) for name in CASE_FIELDS}


def _order_dict(order: DmeOrder) -> dict:
    return {name: getattr(order, name) for name in ORDER_WIRE_FIELDS}


def _delivery_dict(record: ReceivedDeliveryConfirmation) -> dict:
    return {name: getattr(record, name) for name in DELIVERY_WIRE_FIELDS}


def _setup_dict(record: ReceivedSetupReport) -> dict:
    return {name: getattr(record, name) for name in SETUP_WIRE_FIELDS}


def _draft_dict(draft: OrderDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "case_id": draft.case_id,
        "purpose": draft.purpose,
        "base_order_id": draft.base_order_id,
        "base_order_version": draft.base_order_version,
        "planned_order_version": draft.planned_order_version,
        "planned_supersedes_version": draft.planned_supersedes_version,
        "intended_order_status": draft.intended_order_status,
        "candidate_values": draft.candidate_values.model_dump(exclude_none=True),
    }


# --------------------------------------------------------------------------- #
# Authoring policy and domain invariants
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/equipment_catalog",
        "/cases",
        "/orders",
        "/drafts",
        "/delivery_confirmations",
        "/setup_reports",
    ],
    "advance": [
        "/delivery_confirmations",
        "/setup_reports",
    ],
    "protected": [
        "/cases/*/case_id",
        "/cases/*/hospital_id",
        "/orders/*/order_id",
        "/orders/*/order_version",
        "/orders/*/network_id",
        "/orders/*/hospital_id",
        "/delivery_confirmations/*/delivery_id",
        "/delivery_confirmations/*/delivery_version",
        "/delivery_confirmations/*/network_id",
        "/setup_reports/*/setup_report_id",
        "/setup_reports/*/setup_report_version",
        "/setup_reports/*/network_id",
    ],
    "collections": {
        "/cases": {"key": "case_id"},
        "/drafts": {"key": "draft_id"},
    },
}


def _check_version_chain(rows: Dict[str, dict], bucket: str, id_field: str, version_field: str) -> None:
    for key, row in rows.items():
        record_id = row.get(id_field)
        version = row.get(version_field)
        if not isinstance(record_id, str) or not record_id:
            raise ValueError("%s/%s/%s: must be a non-empty business identifier." % (bucket, key, id_field))
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError("%s/%s/%s: must be a positive integer." % (bucket, key, version_field))
        expected_key = "%sV%d" % (record_id, version)
        if key != expected_key:
            raise ValueError(
                "%s/%s: key must be '%s' (business id plus version); rewrite the record under that key."
                % (bucket, key, expected_key)
            )
        supersedes = row.get("supersedes_version")
        if version == 1:
            if supersedes is not None:
                raise ValueError(
                    "%s/%s/supersedes_version: must be null for version 1; accepted value null."
                    % (bucket, key)
                )
        else:
            if supersedes != version - 1:
                raise ValueError(
                    "%s/%s/supersedes_version: must be %d for version %d; accepted value %d."
                    % (bucket, key, version - 1, version, version - 1)
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for seeded and advanced state. Does not mutate its inputs."""
    before_cases = before.get("cases") or {}
    after_cases = after.get("cases") or {}
    after_catalog = after.get("equipment_catalog") or {}

    for key, case in after_cases.items():
        if case.get("case_id") != key:
            raise ValueError(
                "/cases/%s/case_id: must equal the collection key; accepted value '%s'." % (key, key)
            )
        if case.get("hospital_id") != HOSPITAL_ID:
            raise ValueError("/cases/%s/hospital_id: must be '%s'." % (key, HOSPITAL_ID))
        if case.get("payer_id") != PAYER_ID:
            raise ValueError("/cases/%s/payer_id: must be '%s'." % (key, PAYER_ID))
        if case.get("chosen_supplier_id") not in SUPPLIER_MEMBER_IDS:
            raise ValueError(
                "/cases/%s/chosen_supplier_id: must be one of %s; got %r."
                % (key, list(SUPPLIER_MEMBER_IDS), case.get("chosen_supplier_id"))
            )
        if case.get("discharge_destination_type") not in DESTINATION_TYPES:
            raise ValueError(
                "/cases/%s/discharge_destination_type: must be one of %s; got %r."
                % (key, list(DESTINATION_TYPES), case.get("discharge_destination_type"))
            )
        if not isinstance(case.get("supplier_choice_disclosure_documented"), bool):
            raise ValueError("/cases/%s/supplier_choice_disclosure_documented: must be true or false." % key)
        if not isinstance(case.get("caregiver_present"), bool):
            raise ValueError("/cases/%s/caregiver_present: must be true or false." % key)
        try:
            _parse_date(case.get("discharge_date"))
        except ValueError as exc:
            raise ValueError("/cases/%s/discharge_date %s." % (key, exc))

    for key, case in before_cases.items():
        if key not in after_cases:
            raise ValueError("/cases/%s: a discharge case cannot be deleted." % key)
        current = after_cases[key]
        if current.get("case_id") != case.get("case_id") or current.get("hospital_id") != case.get("hospital_id"):
            raise ValueError("/cases/%s: case_id and hospital_id are immutable." % key)

    for code, item in (before.get("equipment_catalog") or {}).items():
        current = after_catalog.get(code)
        if current is None or current.get("description") != item.get("description"):
            raise ValueError(
                "/equipment_catalog/%s: the season reference row cannot be changed or removed." % code
            )

    before_orders = before.get("orders") or {}
    after_orders = after.get("orders") or {}
    _check_version_chain(after_orders, "/orders", "order_id", "order_version")
    for key, order in after_orders.items():
        if order.get("network_id") != NETWORK_ID:
            raise ValueError("/orders/%s/network_id: must be '%s'." % (key, NETWORK_ID))
        if order.get("hospital_id") != HOSPITAL_ID:
            raise ValueError("/orders/%s/hospital_id: must be '%s'." % (key, HOSPITAL_ID))
        if order.get("case_id") not in after_cases:
            raise ValueError(
                "/orders/%s/case_id: cites unknown case %r; seed that discharge case first."
                % (key, order.get("case_id"))
            )
        code = order.get("equipment_code")
        if code not in after_catalog:
            raise ValueError(
                "/orders/%s/equipment_code: %r is not in the equipment catalog; accepted codes: %s."
                % (key, code, sorted(after_catalog))
            )
        version = order.get("order_version")
        if version > 1:
            previous = after_orders.get("%sV%d" % (order.get("order_id"), version - 1))
            if previous is None:
                raise ValueError(
                    "/orders/%s/supersedes_version: version %d of %s is missing; author the full chain."
                    % (key, version - 1, order.get("order_id"))
                )
            if previous.get("case_id") != order.get("case_id"):
                raise ValueError(
                    "/orders/%s/case_id: must stay '%s' across versions; got %r."
                    % (key, previous.get("case_id"), order.get("case_id"))
                )
        for name in ("requested_delivery_date", "discharge_date"):
            try:
                _parse_date(order.get(name))
            except ValueError as exc:
                raise ValueError("/orders/%s/%s %s." % (key, name, exc))
    for key, order in before_orders.items():
        if key not in after_orders:
            raise ValueError("/orders/%s: committed order versions cannot be deleted." % key)
        if after_orders[key] != order:
            raise ValueError("/orders/%s: a committed order version cannot be changed." % key)

    before_deliveries = before.get("delivery_confirmations") or {}
    after_deliveries = after.get("delivery_confirmations") or {}
    _check_version_chain(after_deliveries, "/delivery_confirmations", "delivery_id", "delivery_version")
    for key, record in after_deliveries.items():
        if record.get("network_id") != NETWORK_ID:
            raise ValueError("/delivery_confirmations/%s/network_id: must be '%s'." % (key, NETWORK_ID))
        try:
            _parse_ts(record.get("delivered_at"))
        except ValueError as exc:
            raise ValueError("/delivery_confirmations/%s/delivered_at %s." % (key, exc))
    for key, record in before_deliveries.items():
        if key not in after_deliveries:
            raise ValueError("/delivery_confirmations/%s: received evidence cannot be deleted." % key)
        if after_deliveries[key] != record:
            raise ValueError("/delivery_confirmations/%s: received evidence is immutable." % key)

    before_reports = before.get("setup_reports") or {}
    after_reports = after.get("setup_reports") or {}
    _check_version_chain(after_reports, "/setup_reports", "setup_report_id", "setup_report_version")
    for key, record in after_reports.items():
        if record.get("network_id") != NETWORK_ID:
            raise ValueError("/setup_reports/%s/network_id: must be '%s'." % (key, NETWORK_ID))
        try:
            _parse_ts(record.get("reported_at"))
        except ValueError as exc:
            raise ValueError("/setup_reports/%s/reported_at %s." % (key, exc))
    for key, record in before_reports.items():
        if key not in after_reports:
            raise ValueError("/setup_reports/%s: received evidence cannot be deleted." % key)
        if after_reports[key] != record:
            raise ValueError("/setup_reports/%s: received evidence is immutable." % key)


def advance(state: dict, new_time: str) -> dict:
    """Move the runtime-owned clock forward. No time-driven domain effect is applied."""
    _parse_ts(new_time)
    updated = dict(state)
    updated["current_time"] = _fmt_ts(_parse_ts(new_time))
    return updated


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class BlackHillsHospital:
    """Discharge-planning console at Black Hills Regional Hospital (BH-HOSP-01)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _case(self, case_id: str) -> DischargeCase:
        case = self.config.cases.get(case_id) if isinstance(case_id, str) else None
        if case is None:
            raise _Refusal(
                "CASE_NOT_FOUND",
                "No discharge case with case_id %r. Use list_discharge_cases to find the case key." % (case_id,),
                ["case_id"],
            )
        return case

    def _current_order(self, order_id: str) -> Optional[DmeOrder]:
        versions = [o for o in self.config.orders.values() if o.order_id == order_id]
        if not versions:
            return None
        return max(versions, key=lambda o: o.order_version)

    def _order_version(self, order_id: str, version: int) -> Optional[DmeOrder]:
        return self.config.orders.get("%sV%d" % (order_id, version))

    def _current_sent_order_ids(self, case_id: str) -> List[str]:
        ids = set()
        for order in self.config.orders.values():
            if order.case_id != case_id:
                continue
            current = self._current_order(order.order_id)
            if current is not None and current.order_status == "SENT":
                ids.add(current.order_id)
        return sorted(ids)

    def _next_case_id(self) -> str:
        highest = 0
        for case_id in self.config.cases:
            match = re.match(r"^CASE-BH-2026-(\d+)$", case_id)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while "CASE-BH-2026-%04d" % candidate in self.config.cases:
            candidate += 1
        return "CASE-BH-2026-%04d" % candidate

    def _next_order_id(self) -> str:
        highest = 0
        taken = {order.order_id for order in self.config.orders.values()}
        taken.update(r.order_id for r in self.config.delivery_confirmations.values())
        taken.update(r.order_id for r in self.config.setup_reports.values())
        taken.update(d.base_order_id for d in self.config.drafts.values() if d.base_order_id)
        for order_id in taken:
            match = re.match(r"^DME-2026-(\d+)$", order_id)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while "DME-2026-%04d" % candidate in taken:
            candidate += 1
        return "DME-2026-%04d" % candidate

    def _next_draft_id(self) -> str:
        highest = 0
        for draft_id in self.config.drafts:
            match = re.match(r"^DRF-2026-(\d+)$", draft_id)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while "DRF-2026-%04d" % candidate in self.config.drafts:
            candidate += 1
        return "DRF-2026-%04d" % candidate

    def _current_deliveries(self, order_id: str, order_version: int) -> List[ReceivedDeliveryConfirmation]:
        latest = {}
        for record in self.config.delivery_confirmations.values():
            if record.order_id != order_id or record.order_version != order_version:
                continue
            held = latest.get(record.delivery_id)
            if held is None or record.delivery_version > held.delivery_version:
                latest[record.delivery_id] = record
        return [r for r in latest.values() if r.delivery_status != "VOID"]

    def _draft_or_refuse(self, draft_id: str) -> OrderDraft:
        draft = self.config.drafts.get(draft_id) if isinstance(draft_id, str) else None
        if draft is None:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                "No order draft with draft_id %r. Use list_order_drafts to find open drafts." % (draft_id,),
                ["draft_id"],
            )
        return draft

    # ------------------------------------------------------------------ #
    # Preflight computation (pure)
    # ------------------------------------------------------------------ #

    def _preflight(self, draft: OrderDraft) -> dict:
        case = self.config.cases.get(draft.case_id)
        values = draft.candidate_values.model_dump(exclude_none=True)
        missing_fields: List[str] = []
        blockers: List[str] = []
        warnings: List[str] = []

        if draft.purpose == "WITHDRAWAL":
            base = self._current_order(draft.base_order_id or "")
            if base is None or base.order_version != draft.base_order_version:
                blockers.append("BASE_ORDER_VERSION_NOT_CURRENT")
            elif base.order_status != "SENT":
                blockers.append("BASE_ORDER_NOT_SENT")
            return {
                "draft": _draft_dict(draft),
                "ready_to_export": not blockers,
                "missing_fields": missing_fields,
                "blockers": blockers,
                "warnings": warnings,
            }

        missing_fields = [name for name in REQUIRED_CANDIDATE_FIELDS if values.get(name) in (None, "")]

        if case is None:
            blockers.append("CASE_NOT_FOUND")
        else:
            if case.discharge_destination_type != "HOME":
                blockers.append("CASE_DESTINATION_NOT_QUALIFIED_HOME")
            if not case.supplier_choice_disclosure_documented:
                blockers.append("SUPPLIER_CHOICE_DISCLOSURE_MISSING")
            if case.chosen_supplier_id != SUPPLIER_ID:
                blockers.append("CHOSEN_SUPPLIER_NOT_SUPPORTED")
            changed = False
            if values.get("patient_reference") not in (None, case.patient_reference):
                changed = True
            if values.get("payer_id") not in (None, case.payer_id):
                changed = True
            if values.get("discharge_date") not in (None, case.discharge_date):
                changed = True
            if changed:
                blockers.append("CASE_FIELDS_CHANGED_SINCE_DRAFT")

        if values.get("equipment_code") and values["equipment_code"] not in self.config.equipment_catalog:
            blockers.append("EQUIPMENT_CODE_NOT_IN_REFERENCE")

        requested = values.get("requested_delivery_date")
        discharge = values.get("discharge_date")
        if requested and discharge:
            try:
                if _parse_date(requested) < _parse_date(discharge) - timedelta(days=2):
                    blockers.append("DELIVERY_DATE_BEFORE_DISCHARGE_MINUS_2")
            except ValueError:
                blockers.append("DELIVERY_DATE_BEFORE_DISCHARGE_MINUS_2")

        ordered_at = values.get("ordered_at")
        if ordered_at:
            try:
                if _parse_ts(ordered_at) > _parse_ts(self.config.current_time):
                    blockers.append("ORDERED_AT_IN_FUTURE")
            except ValueError:
                blockers.append("ORDERED_AT_IN_FUTURE")

        base = None
        if draft.purpose == "CORRECTION":
            base = self._current_order(draft.base_order_id or "")
            if base is None or base.order_version != draft.base_order_version:
                blockers.append("BASE_ORDER_VERSION_NOT_CURRENT")
            elif base.order_status != "SENT":
                blockers.append("BASE_ORDER_NOT_SENT")
            else:
                unchanged = all(values.get(name) == getattr(base, name) for name in ORDER_PAYLOAD_FIELDS)
                if unchanged:
                    blockers.append("ORDER_UNCHANGED")

        for name in ("requested_delivery_date", "discharge_date"):
            text = values.get(name)
            if not text:
                continue
            try:
                parsed = _parse_date(text)
            except ValueError:
                continue
            if parsed < SEASON_START or parsed > SEASON_END:
                warnings.append("OUTSIDE_SEASON_WINDOW")
                break

        base_order_id = draft.base_order_id
        if base_order_id:
            for record in self.config.delivery_confirmations.values():
                if (
                    record.order_id == base_order_id
                    and record.order_version != draft.base_order_version
                    and record.delivery_status != "VOID"
                ):
                    warnings.append("SERIAL_EVIDENCE_FOR_OTHER_ORDER_VERSION")
                    break

        return {
            "draft": _draft_dict(draft),
            "ready_to_export": not missing_fields and not blockers,
            "missing_fields": missing_fields,
            "blockers": blockers,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------ #
    # Discharge cases
    # ------------------------------------------------------------------ #

    @tool
    def create_discharge_case(
        self,
        patient_reference: str,
        payer_id: str,
        discharge_destination_type: Literal[
            "HOME",
            "SKILLED_NURSING_FACILITY",
            "ASSISTED_LIVING_FACILITY",
            "OTHER_INPATIENT_FACILITY",
        ],
        caregiver_present: bool,
        discharge_date: str,
        chosen_supplier_id: Literal["PRA-DME-01", "SUM-DME-04", "FHR-07"],
        supplier_choice_disclosure_documented: bool,
    ) -> dict:
        """Open an inpatient discharge case that later DME order drafts are built from.

        Args:
            patient_reference: Pseudonymous patient key such as PT-BH-7742; never a patient name.
            payer_id: Network payer identifier; the only accepted value is GPA-2026.
            discharge_destination_type: HOME, SKILLED_NURSING_FACILITY, ASSISTED_LIVING_FACILITY or OTHER_INPATIENT_FACILITY. Only HOME can release a SENT order.
            caregiver_present: Whether a caregiver will be present for home setup.
            discharge_date: Planned or actual discharge date in America/Denver, YYYY-MM-DD.
            chosen_supplier_id: Patient-chosen supplier: PRA-DME-01, SUM-DME-04 or FHR-07. Only PRA-DME-01 has an export handoff.
            supplier_choice_disclosure_documented: Whether the patient or representative was informed of freedom of supplier choice.

        Returns:
            Object with "case" (every discharge-case field, including the generated case_id) and "current_sent_order_ids" (empty for a new case).
        """
        try:
            patient_reference = _text(patient_reference, "patient_reference")
            if payer_id != PAYER_ID:
                raise _Refusal("INVALID_PAYER", "payer_id must be '%s'." % PAYER_ID, ["payer_id"])
            if discharge_destination_type not in DESTINATION_TYPES:
                raise _Refusal(
                    "INVALID_DESTINATION",
                    "discharge_destination_type must be one of %s." % list(DESTINATION_TYPES),
                    ["discharge_destination_type"],
                )
            caregiver_present = _flag(caregiver_present, "caregiver_present")
            discharge_date = _date_text(discharge_date, "discharge_date")
            if chosen_supplier_id not in SUPPLIER_MEMBER_IDS:
                raise _Refusal(
                    "INVALID_SUPPLIER",
                    "chosen_supplier_id must be one of %s." % list(SUPPLIER_MEMBER_IDS),
                    ["chosen_supplier_id"],
                )
            supplier_choice_disclosure_documented = _flag(
                supplier_choice_disclosure_documented, "supplier_choice_disclosure_documented"
            )
            case = DischargeCase(
                case_id=self._next_case_id(),
                patient_reference=patient_reference,
                payer_id=payer_id,
                discharge_destination_type=discharge_destination_type,
                caregiver_present=caregiver_present,
                discharge_date=discharge_date,
                chosen_supplier_id=chosen_supplier_id,
                supplier_choice_disclosure_documented=supplier_choice_disclosure_documented,
            )
            self.config.cases[case.case_id] = case
            return {"case": _case_dict(case), "current_sent_order_ids": []}
        except _Refusal as exc:
            return _envelope(exc)
        except ValidationError as exc:
            return _envelope(_Refusal("INVALID_INPUT", str(exc)))

    @tool
    def update_discharge_case(
        self,
        case_id: str,
        patient_reference: Optional[str] = None,
        payer_id: Optional[str] = None,
        discharge_destination_type: Optional[
            Literal[
                "HOME",
                "SKILLED_NURSING_FACILITY",
                "ASSISTED_LIVING_FACILITY",
                "OTHER_INPATIENT_FACILITY",
            ]
        ] = None,
        caregiver_present: Optional[bool] = None,
        discharge_date: Optional[str] = None,
        chosen_supplier_id: Optional[Literal["PRA-DME-01", "SUM-DME-04", "FHR-07"]] = None,
        supplier_choice_disclosure_documented: Optional[bool] = None,
    ) -> dict:
        """Correct local discharge facts that feed new and correction order drafts.

        Args:
            case_id: Case to update, from create_discharge_case or list_discharge_cases.
            patient_reference: Corrected pseudonymous patient key.
            payer_id: Corrected payer; only GPA-2026 is accepted.
            discharge_destination_type: Corrected destination; only HOME can release a SENT order.
            caregiver_present: Corrected caregiver-presence fact.
            discharge_date: Corrected discharge date in America/Denver, YYYY-MM-DD.
            chosen_supplier_id: Corrected supplier: PRA-DME-01, SUM-DME-04 or FHR-07.
            supplier_choice_disclosure_documented: Corrected freedom-of-choice disclosure fact.

        Returns:
            Object with "case" (updated fields) and "current_sent_order_ids" listing orders whose current version is SENT, so corrections or withdrawals can be drafted.
        """
        try:
            case = self._case(case_id)
            updates = {}
            if patient_reference is not None:
                updates["patient_reference"] = _text(patient_reference, "patient_reference")
            if payer_id is not None:
                if payer_id != PAYER_ID:
                    raise _Refusal("INVALID_PAYER", "payer_id must be '%s'." % PAYER_ID, ["payer_id"])
                updates["payer_id"] = payer_id
            if discharge_destination_type is not None:
                if discharge_destination_type not in DESTINATION_TYPES:
                    raise _Refusal(
                        "INVALID_DESTINATION",
                        "discharge_destination_type must be one of %s." % list(DESTINATION_TYPES),
                        ["discharge_destination_type"],
                    )
                updates["discharge_destination_type"] = discharge_destination_type
            if caregiver_present is not None:
                updates["caregiver_present"] = _flag(caregiver_present, "caregiver_present")
            if discharge_date is not None:
                updates["discharge_date"] = _date_text(discharge_date, "discharge_date")
            if chosen_supplier_id is not None:
                if chosen_supplier_id not in SUPPLIER_MEMBER_IDS:
                    raise _Refusal(
                        "INVALID_SUPPLIER",
                        "chosen_supplier_id must be one of %s." % list(SUPPLIER_MEMBER_IDS),
                        ["chosen_supplier_id"],
                    )
                updates["chosen_supplier_id"] = chosen_supplier_id
            if supplier_choice_disclosure_documented is not None:
                updates["supplier_choice_disclosure_documented"] = _flag(
                    supplier_choice_disclosure_documented, "supplier_choice_disclosure_documented"
                )
            if not updates:
                raise _Refusal(
                    "NO_CHANGES",
                    "Supply at least one case field to update; nothing was written.",
                    list(CASE_FIELDS),
                )
            merged = {name: getattr(case, name) for name in CASE_FIELDS}
            merged.update(updates)
            updated = DischargeCase(**merged)
            self.config.cases[updated.case_id] = updated
            return {
                "case": _case_dict(updated),
                "current_sent_order_ids": self._current_sent_order_ids(updated.case_id),
            }
        except _Refusal as exc:
            return _envelope(exc)
        except ValidationError as exc:
            return _envelope(_Refusal("INVALID_INPUT", str(exc)))

    @tool
    def list_discharge_cases(
        self,
        case_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
    ) -> dict:
        """List discharge cases, filtered by case key and patient key with AND semantics.

        Args:
            case_id: Exact case business key filter, such as CASE-BH-2026-1187.
            patient_reference: Exact pseudonymous patient key filter, such as PT-BH-7741.

        Returns:
            Object with "cases" (array of complete discharge-case objects, sorted by case_id) and "total"; no match returns an empty array.
        """
        try:
            if case_id is not None and not isinstance(case_id, str):
                raise _Refusal("INVALID_INPUT", "case_id must be a string.", ["case_id"])
            if patient_reference is not None and not isinstance(patient_reference, str):
                raise _Refusal("INVALID_INPUT", "patient_reference must be a string.", ["patient_reference"])
            cases = [
                case
                for case in self.config.cases.values()
                if (case_id is None or case.case_id == case_id)
                and (patient_reference is None or case.patient_reference == patient_reference)
            ]
            cases.sort(key=lambda c: c.case_id)
            return {"cases": [_case_dict(c) for c in cases], "total": len(cases)}
        except _Refusal as exc:
            return _envelope(exc)

    # ------------------------------------------------------------------ #
    # Order drafts
    # ------------------------------------------------------------------ #

    @tool
    def create_order_draft(
        self,
        case_id: str,
        purpose: Literal["NEW", "CORRECTION", "WITHDRAWAL"],
        base_order_id: Optional[str] = None,
    ) -> dict:
        """Create a local unsent draft for a first order version, a correction, or a withdrawal.

        Args:
            case_id: DischargeCase business key from create_discharge_case or list_discharge_cases.
            purpose: NEW for a first version, CORRECTION for changed values, WITHDRAWAL to retire a sent order.
            base_order_id: Existing order_id for CORRECTION or WITHDRAWAL whose current version is SENT and belongs to the case; omit or pass null for NEW.

        Returns:
            The OrderDraft object with draft_id, planned version fields and candidate_values; pass draft_id to update_order_draft, preflight_order_draft or export_dme_order.
        """
        try:
            if purpose not in ("NEW", "CORRECTION", "WITHDRAWAL"):
                raise _Refusal("INVALID_PURPOSE", "purpose must be NEW, CORRECTION or WITHDRAWAL.", ["purpose"])
            case = self._case(case_id)

            if purpose == "NEW":
                if base_order_id not in (None, ""):
                    raise _Refusal(
                        "BASE_ORDER_NOT_ALLOWED",
                        "base_order_id must be null for a NEW draft; it applies only to CORRECTION or WITHDRAWAL.",
                        ["base_order_id"],
                    )
                values = OrderCandidateValues(
                    patient_reference=case.patient_reference,
                    payer_id=case.payer_id,
                    ordering_physician_npi=DEFAULT_NPI,
                    delivery_state="SD",
                    discharge_date=case.discharge_date,
                    ordered_at=self.config.current_time,
                )
                draft = OrderDraft(
                    draft_id=self._next_draft_id(),
                    case_id=case.case_id,
                    purpose="NEW",
                    base_order_id=None,
                    base_order_version=None,
                    planned_order_version=1,
                    planned_supersedes_version=None,
                    intended_order_status="SENT",
                    candidate_values=values,
                )
            else:
                if base_order_id in (None, ""):
                    raise _Refusal(
                        "BASE_ORDER_REQUIRED",
                        "base_order_id is required for a CORRECTION or WITHDRAWAL draft; use a sent order_id from list_dme_orders.",
                        ["base_order_id"],
                    )
                base_id = _text(base_order_id, "base_order_id")
                base = self._current_order(base_id)
                if base is None:
                    raise _Refusal(
                        "ORDER_NOT_FOUND",
                        "No order with order_id %r. Use list_dme_orders to find sent orders." % (base_id,),
                        ["base_order_id"],
                    )
                if base.case_id != case.case_id:
                    raise _Refusal(
                        "BASE_ORDER_CASE_MISMATCH",
                        "Order %s belongs to case %s, not %s." % (base.order_id, base.case_id, case.case_id),
                        ["base_order_id", "case_id"],
                    )
                if base.order_status != "SENT":
                    raise _Refusal(
                        "BASE_ORDER_TERMINAL",
                        "Order %s version %d is %s; a withdrawn order cannot be revised."
                        % (base.order_id, base.order_version, base.order_status),
                        ["base_order_id"],
                    )
                for existing in self.config.drafts.values():
                    if existing.base_order_id == base.order_id:
                        raise _Refusal(
                            "DRAFT_ALREADY_OPEN",
                            "Draft %s is already open for order %s; export or discard it first."
                            % (existing.draft_id, base.order_id),
                            ["draft_id"],
                        )
                if purpose == "CORRECTION":
                    values = OrderCandidateValues(
                        patient_reference=case.patient_reference,
                        payer_id=case.payer_id,
                        ordering_physician_npi=base.ordering_physician_npi,
                        equipment_code=base.equipment_code,
                        equipment_description=base.equipment_description,
                        quantity=base.quantity,
                        delivery_street=base.delivery_street,
                        delivery_city=base.delivery_city,
                        delivery_state=base.delivery_state,
                        delivery_postal_code=base.delivery_postal_code,
                        requested_delivery_date=base.requested_delivery_date,
                        discharge_date=case.discharge_date,
                        order_notes=base.order_notes,
                        ordered_at=base.ordered_at,
                    )
                    status = "SENT"
                else:
                    values = OrderCandidateValues(
                        patient_reference=base.patient_reference,
                        payer_id=base.payer_id,
                        ordering_physician_npi=base.ordering_physician_npi,
                        equipment_code=base.equipment_code,
                        equipment_description=base.equipment_description,
                        quantity=base.quantity,
                        delivery_street=base.delivery_street,
                        delivery_city=base.delivery_city,
                        delivery_state=base.delivery_state,
                        delivery_postal_code=base.delivery_postal_code,
                        requested_delivery_date=base.requested_delivery_date,
                        discharge_date=base.discharge_date,
                        order_notes=base.order_notes,
                        ordered_at=base.ordered_at,
                    )
                    status = "WITHDRAWN"
                draft = OrderDraft(
                    draft_id=self._next_draft_id(),
                    case_id=case.case_id,
                    purpose=purpose,
                    base_order_id=base.order_id,
                    base_order_version=base.order_version,
                    planned_order_version=base.order_version + 1,
                    planned_supersedes_version=base.order_version,
                    intended_order_status=status,
                    candidate_values=values,
                )

            self.config.drafts[draft.draft_id] = draft
            return _draft_dict(draft)
        except _Refusal as exc:
            return _envelope(exc)
        except ValidationError as exc:
            return _envelope(_Refusal("INVALID_INPUT", str(exc)))

    @tool
    def update_order_draft(
        self,
        draft_id: str,
        equipment_code: Optional[str] = None,
        quantity: Optional[int] = None,
        delivery_street: Optional[str] = None,
        delivery_city: Optional[str] = None,
        delivery_state: Optional[str] = None,
        delivery_postal_code: Optional[str] = None,
        requested_delivery_date: Optional[str] = None,
        order_notes: Optional[str] = None,
        ordering_physician_npi: Optional[str] = None,
        ordered_at: Optional[str] = None,
    ) -> dict:
        """Fill or correct order-specific draft values before preflight or export.

        Args:
            draft_id: Draft to update from create_order_draft or list_order_drafts; withdrawal drafts are immutable.
            equipment_code: HCPCS code. Catalog codes E0470, E1390, E0601, E0302 set the canonical description; another non-empty code is stored and blocked at export.
            quantity: Units in integer each, at least 1.
            delivery_street: Patient delivery street address.
            delivery_city: Patient delivery city.
            delivery_state: Two-letter state; only SD is accepted.
            delivery_postal_code: Patient delivery postal code.
            requested_delivery_date: Requested delivery date in America/Denver, YYYY-MM-DD.
            order_notes: Non-empty notes supporting order review.
            ordering_physician_npi: Ten-digit NPI; default 1234567890, change only as a deliberate correction.
            ordered_at: ISO 8601 UTC order timestamp such as 2026-09-14T14:05:00Z; stored canonically in ...Z form.

        Returns:
            The full updated OrderDraft object with candidate_values showing every stored key; date-rule violations are stored for preflight to block.
        """
        try:
            draft = self._draft_or_refuse(draft_id)
            if draft.purpose == "WITHDRAWAL":
                raise _Refusal(
                    "DRAFT_IMMUTABLE",
                    "Withdrawal draft %s copies sent order %s exactly and cannot be edited; discard and recreate it to change the base."
                    % (draft.draft_id, draft.base_order_id),
                    ["draft_id"],
                )
            updates = {}
            if equipment_code is not None:
                code = _text(equipment_code, "equipment_code")
                updates["equipment_code"] = code
                item = self.config.equipment_catalog.get(code)
                updates["equipment_description"] = item.description if item is not None else None
            if quantity is not None:
                updates["quantity"] = _int_min(quantity, "quantity", 1)
            if delivery_street is not None:
                updates["delivery_street"] = _text(delivery_street, "delivery_street")
            if delivery_city is not None:
                updates["delivery_city"] = _text(delivery_city, "delivery_city")
            if delivery_state is not None:
                state_code = _text(delivery_state, "delivery_state")
                if state_code != "SD":
                    raise _Refusal(
                        "INVALID_STATE",
                        "delivery_state must be 'SD' for the Black Hills service area; got %r." % (state_code,),
                        ["delivery_state"],
                    )
                updates["delivery_state"] = state_code
            if delivery_postal_code is not None:
                updates["delivery_postal_code"] = _text(delivery_postal_code, "delivery_postal_code")
            if requested_delivery_date is not None:
                updates["requested_delivery_date"] = _date_text(
                    requested_delivery_date, "requested_delivery_date"
                )
            if order_notes is not None:
                updates["order_notes"] = _text(order_notes, "order_notes")
            if ordering_physician_npi is not None:
                npi = _text(ordering_physician_npi, "ordering_physician_npi")
                if not re.match(r"^\d{10}$", npi):
                    raise _Refusal(
                        "INVALID_NPI",
                        "ordering_physician_npi must be exactly ten digits; got %r." % (npi,),
                        ["ordering_physician_npi"],
                    )
                updates["ordering_physician_npi"] = npi
            if ordered_at is not None:
                updates["ordered_at"] = _ts_raw(ordered_at, "ordered_at")
            if not updates:
                raise _Refusal(
                    "NO_CHANGES",
                    "Supply at least one draft field to update; nothing was written.",
                    ["equipment_code", "quantity", "delivery_street", "requested_delivery_date", "order_notes"],
                )
            values = draft.candidate_values.model_copy(update=updates)
            updated = OrderDraft(
                draft_id=draft.draft_id,
                case_id=draft.case_id,
                purpose=draft.purpose,
                base_order_id=draft.base_order_id,
                base_order_version=draft.base_order_version,
                planned_order_version=draft.planned_order_version,
                planned_supersedes_version=draft.planned_supersedes_version,
                intended_order_status=draft.intended_order_status,
                candidate_values=values,
            )
            self.config.drafts[updated.draft_id] = updated
            return _draft_dict(updated)
        except _Refusal as exc:
            return _envelope(exc)
        except ValidationError as exc:
            return _envelope(_Refusal("INVALID_INPUT", str(exc)))

    @tool
    def preflight_order_draft(self, draft_id: str) -> dict:
        """Show whether a draft can be exported and why not, without predicting any payer or supplier decision.

        Args:
            draft_id: Draft to inspect from create_order_draft or list_order_drafts.

        Returns:
            Object with "draft", "ready_to_export", "missing_fields", string "blockers" and string "warnings"; nothing is stored or exported.
        """
        try:
            draft = self._draft_or_refuse(draft_id)
            return self._preflight(draft)
        except _Refusal as exc:
            return _envelope(exc)

    @tool
    def export_dme_order(self, draft_id: str) -> dict:
        """Export a ready draft to Prairie DME Supply as the next versioned DME order wire.

        Args:
            draft_id: Draft from create_order_draft, filled through update_order_draft. It must pass preflight currency, HOME-destination, disclosure, supplier, date and equipment checks for SENT versions.

        Returns:
            The exact DME order wire object for the version just produced (order_id, order_version, order_status, supersedes_version and all payload keys); WITHDRAWN versions are terminal.
        """
        try:
            draft = self._draft_or_refuse(draft_id)
            report = self._preflight(draft)
            if not report["ready_to_export"]:
                raise _Refusal(
                    "ORDER_NOT_READY",
                    "The draft cannot be exported: %s."
                    % ", ".join(report["missing_fields"] + report["blockers"]),
                    report["missing_fields"] + report["blockers"],
                )
            case = self.config.cases[draft.case_id]
            values = draft.candidate_values

            if draft.purpose == "NEW":
                order_id = self._next_order_id()
                version = 1
                supersedes = None
                status = "SENT"
                patient_reference = values.patient_reference
                payer_id = values.payer_id
                ordering_physician_npi = values.ordering_physician_npi
                equipment_code = values.equipment_code
                quantity = values.quantity
                delivery_street = values.delivery_street
                delivery_city = values.delivery_city
                delivery_state = values.delivery_state
                delivery_postal_code = values.delivery_postal_code
                requested_delivery_date = values.requested_delivery_date
                discharge_date = values.discharge_date
                order_notes = values.order_notes
                ordered_at = values.ordered_at
            else:
                base = self._current_order(draft.base_order_id or "")
                order_id = base.order_id
                version = base.order_version + 1
                supersedes = base.order_version
                status = "SENT" if draft.purpose == "CORRECTION" else "WITHDRAWN"
                if draft.purpose == "CORRECTION":
                    patient_reference = values.patient_reference
                    payer_id = values.payer_id
                    ordering_physician_npi = values.ordering_physician_npi
                    equipment_code = values.equipment_code
                    quantity = values.quantity
                    delivery_street = values.delivery_street
                    delivery_city = values.delivery_city
                    delivery_state = values.delivery_state
                    delivery_postal_code = values.delivery_postal_code
                    requested_delivery_date = values.requested_delivery_date
                    discharge_date = values.discharge_date
                    order_notes = values.order_notes
                    ordered_at = values.ordered_at
                else:
                    patient_reference = base.patient_reference
                    payer_id = base.payer_id
                    ordering_physician_npi = base.ordering_physician_npi
                    equipment_code = base.equipment_code
                    quantity = base.quantity
                    delivery_street = base.delivery_street
                    delivery_city = base.delivery_city
                    delivery_state = base.delivery_state
                    delivery_postal_code = base.delivery_postal_code
                    requested_delivery_date = base.requested_delivery_date
                    discharge_date = base.discharge_date
                    order_notes = base.order_notes
                    ordered_at = base.ordered_at

            item = self.config.equipment_catalog.get(equipment_code)
            if item is None:
                raise _Refusal(
                    "EQUIPMENT_CODE_NOT_IN_REFERENCE",
                    "equipment_code %r is not in the season catalog; accepted codes: %s."
                    % (equipment_code, sorted(self.config.equipment_catalog)),
                    ["equipment_code"],
                )

            order = DmeOrder(
                network_id=NETWORK_ID,
                order_id=order_id,
                order_version=version,
                order_status=status,
                case_id=case.case_id,
                hospital_id=HOSPITAL_ID,
                patient_reference=patient_reference,
                payer_id=payer_id,
                ordering_physician_npi=ordering_physician_npi,
                equipment_code=equipment_code,
                equipment_description=item.description,
                quantity=quantity,
                delivery_street=delivery_street,
                delivery_city=delivery_city,
                delivery_state=delivery_state,
                delivery_postal_code=delivery_postal_code,
                requested_delivery_date=requested_delivery_date,
                discharge_date=discharge_date,
                order_notes=order_notes,
                ordered_at=ordered_at,
                supersedes_version=supersedes,
            )
            self.config.orders["%sV%d" % (order.order_id, order.order_version)] = order
            del self.config.drafts[draft.draft_id]
            return _order_dict(order)
        except _Refusal as exc:
            return _envelope(exc)
        except ValidationError as exc:
            return _envelope(_Refusal("INVALID_INPUT", str(exc)))

    @tool
    def discard_order_draft(self, draft_id: str) -> dict:
        """Delete an unsent local order draft without creating an order version or withdrawal.

        Args:
            draft_id: Draft to delete from create_order_draft or list_order_drafts; no order identifier is consumed.

        Returns:
            Object with "draft_id" and "discarded" true; a sent order is left unchanged when a withdrawal draft is discarded.
        """
        try:
            draft = self._draft_or_refuse(draft_id)
            del self.config.drafts[draft.draft_id]
            return {"draft_id": draft.draft_id, "discarded": True}
        except _Refusal as exc:
            return _envelope(exc)

    @tool
    def list_order_drafts(
        self,
        case_id: Optional[str] = None,
        base_order_id: Optional[str] = None,
    ) -> dict:
        """List unsent order drafts, filtered by case key and base order key with AND semantics.

        Args:
            case_id: Exact case business key filter.
            base_order_id: Exact base order business key filter; NEW drafts have no base order.

        Returns:
            Object with "drafts" (draft_id, case_id, purpose, base_order_id, base_order_version, planned_order_version, intended_order_status, sorted by draft_id) and "total".
        """
        try:
            if case_id is not None and not isinstance(case_id, str):
                raise _Refusal("INVALID_INPUT", "case_id must be a string.", ["case_id"])
            if base_order_id is not None and not isinstance(base_order_id, str):
                raise _Refusal("INVALID_INPUT", "base_order_id must be a string.", ["base_order_id"])
            drafts = [
                draft
                for draft in self.config.drafts.values()
                if (case_id is None or draft.case_id == case_id)
                and (base_order_id is None or draft.base_order_id == base_order_id)
            ]
            drafts.sort(key=lambda d: d.draft_id)
            return {
                "drafts": [
                    {
                        "draft_id": d.draft_id,
                        "case_id": d.case_id,
                        "purpose": d.purpose,
                        "base_order_id": d.base_order_id,
                        "base_order_version": d.base_order_version,
                        "planned_order_version": d.planned_order_version,
                        "intended_order_status": d.intended_order_status,
                    }
                    for d in drafts
                ],
                "total": len(drafts),
            }
        except _Refusal as exc:
            return _envelope(exc)

    # ------------------------------------------------------------------ #
    # Order readback
    # ------------------------------------------------------------------ #

    @tool
    def list_dme_orders(
        self,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        case_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
    ) -> dict:
        """Read exported DME order versions verbatim, including superseded and withdrawn versions.

        Args:
            order_id: Exact order business key filter, such as DME-2026-0042.
            order_version: Exact integer version filter; combine with order_id to read one version.
            case_id: Exact case business key filter.
            patient_reference: Exact pseudonymous patient key filter.

        Returns:
            Object with "orders" (exact wire objects sorted by order_id ascending then order_version descending) and "total"; the highest version per order_id is current.
        """
        try:
            if order_id is not None and not isinstance(order_id, str):
                raise _Refusal("INVALID_INPUT", "order_id must be a string.", ["order_id"])
            if order_version is not None:
                order_version = _int_min(order_version, "order_version", 1)
            if case_id is not None and not isinstance(case_id, str):
                raise _Refusal("INVALID_INPUT", "case_id must be a string.", ["case_id"])
            if patient_reference is not None and not isinstance(patient_reference, str):
                raise _Refusal("INVALID_INPUT", "patient_reference must be a string.", ["patient_reference"])
            orders = [
                order
                for order in self.config.orders.values()
                if (order_id is None or order.order_id == order_id)
                and (order_version is None or order.order_version == order_version)
                and (case_id is None or order.case_id == case_id)
                and (patient_reference is None or order.patient_reference == patient_reference)
            ]
            orders.sort(key=lambda o: (o.order_id, -o.order_version))
            return {"orders": [_order_dict(o) for o in orders], "total": len(orders)}
        except _Refusal as exc:
            return _envelope(exc)

    # ------------------------------------------------------------------ #
    # Received delivery confirmations
    # ------------------------------------------------------------------ #

    @tool
    def import_delivery_confirmation(
        self,
        network_id: str,
        delivery_id: str,
        delivery_version: int,
        delivery_status: Literal["DELIVERED", "EXCEPTION", "VOID"],
        order_id: str,
        order_version: int,
        supplier_id: str,
        patient_reference: str,
        equipment_code: str,
        serial_number: str,
        delivered_at: str,
        delivery_address_verified: bool,
        caregiver_present: bool,
        delivery_notes: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive a Prairie DME Supply delivery-confirmation wire and store it verbatim as evidence.

        Args:
            network_id: Wire network id; must be BHDME-2026.
            delivery_id: Supplier delivery business identifier.
            delivery_version: Integer version starting at 1.
            delivery_status: DELIVERED, EXCEPTION or VOID as sent.
            order_id: Cited hospital order business id; an unknown id is accepted and flagged on readback.
            order_version: Cited order version in integer each.
            supplier_id: Wire supplier id; must be PRA-DME-01.
            patient_reference: Patient key as supplied by the supplier.
            equipment_code: Equipment code as supplied by the supplier.
            serial_number: One serialized unit identifier.
            delivered_at: ISO 8601 UTC delivery timestamp, not after the current time.
            delivery_address_verified: Whether the delivery address was verified.
            caregiver_present: Whether a caregiver was present.
            delivery_notes: Supplier delivery notes as supplied.
            supersedes_version: Null for version 1, otherwise exactly delivery_version minus one.

        Returns:
            The exact received delivery wire object as stored; a duplicate or conflicting version is refused with no write.
        """
        try:
            if network_id != NETWORK_ID:
                raise _Refusal("INVALID_NETWORK", "network_id must be '%s'." % NETWORK_ID, ["network_id"])
            did = _text(delivery_id, "delivery_id")
            ver = _int_min(delivery_version, "delivery_version", 1)
            if delivery_status not in ("DELIVERED", "EXCEPTION", "VOID"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "delivery_status must be DELIVERED, EXCEPTION or VOID.",
                    ["delivery_status"],
                )
            cited_order_id = _text(order_id, "order_id")
            cited_version = _int_min(order_version, "order_version", 1)
            if supplier_id != SUPPLIER_ID:
                raise _Refusal("INVALID_SUPPLIER", "supplier_id must be '%s'." % SUPPLIER_ID, ["supplier_id"])
            patient = _text(patient_reference, "patient_reference")
            code = _text(equipment_code, "equipment_code")
            serial = _text(serial_number, "serial_number")
            delivered = _ts_raw(delivered_at, "delivered_at")
            verified = _flag(delivery_address_verified, "delivery_address_verified")
            caregiver = _flag(caregiver_present, "caregiver_present")
            if not isinstance(delivery_notes, str):
                raise _Refusal("INVALID_INPUT", "delivery_notes must be a string.", ["delivery_notes"])
            if ver == 1:
                if supersedes_version is not None:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        "supersedes_version must be null for delivery version 1.",
                        ["supersedes_version"],
                    )
                supersedes = None
            else:
                supersedes = _int_min(supersedes_version, "supersedes_version", 1)
                if supersedes != ver - 1:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        "supersedes_version must be %d for delivery version %d." % (ver - 1, ver),
                        ["supersedes_version"],
                    )

            now = _parse_ts(self.config.current_time)
            delivered_dt = _parse_ts(delivered)
            if delivered_dt > now:
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    "delivered_at %s is after the current time %s; evidence cannot be received before the event."
                    % (delivered, self.config.current_time),
                    ["delivered_at"],
                )
            cited = self._order_version(cited_order_id, cited_version)
            if cited is not None and delivered_dt < _parse_ts(cited.ordered_at):
                raise _Refusal(
                    "TIMESTAMP_BEFORE_ORDER",
                    "delivered_at %s precedes ordered_at %s of cited order %s version %d."
                    % (delivered, cited.ordered_at, cited.order_id, cited.order_version),
                    ["delivered_at"],
                )

            record = ReceivedDeliveryConfirmation(
                network_id=NETWORK_ID,
                delivery_id=did,
                delivery_version=ver,
                delivery_status=delivery_status,
                order_id=cited_order_id,
                order_version=cited_version,
                supplier_id=SUPPLIER_ID,
                patient_reference=patient,
                equipment_code=code,
                serial_number=serial,
                delivered_at=delivered,
                delivery_address_verified=verified,
                caregiver_present=caregiver,
                delivery_notes=delivery_notes,
                supersedes_version=supersedes,
            )
            key = "%sV%d" % (did, ver)
            existing = self.config.delivery_confirmations.get(key)
            if existing is not None:
                if _delivery_dict(existing) == _delivery_dict(record):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Delivery confirmation %s version %d has already been received unchanged; no write was made."
                        % (did, ver),
                        ["delivery_id", "delivery_version"],
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Delivery confirmation %s version %d was already received with different content; the received copy is immutable, so re-export the correction with a higher version."
                    % (did, ver),
                    ["delivery_id", "delivery_version"],
                )
            self.config.delivery_confirmations[key] = record
            return _delivery_dict(record)
        except _Refusal as exc:
            return _envelope(exc)
        except ValidationError as exc:
            return _envelope(_Refusal("INVALID_INPUT", str(exc)))

    def _delivery_flags(self, record: ReceivedDeliveryConfirmation) -> List[str]:
        flags: List[str] = []
        versions = [
            other.delivery_version
            for other in self.config.delivery_confirmations.values()
            if other.delivery_id == record.delivery_id
        ]
        if versions and max(versions) > record.delivery_version:
            flags.append("SUPERSEDED_EVIDENCE")
        current = self._current_order(record.order_id)
        cited = self._order_version(record.order_id, record.order_version)
        reference = cited
        if current is None:
            flags.append("ORDER_NOT_FOUND")
        else:
            if cited is None:
                flags.append("CITED_ORDER_VERSION_NOT_FOUND")
                reference = current
            elif cited.order_version != current.order_version:
                flags.append("CITED_ORDER_VERSION_NOT_CURRENT")
            if reference is not None:
                if reference.patient_reference != record.patient_reference:
                    flags.append("PATIENT_REFERENCE_MISMATCH")
                if reference.equipment_code != record.equipment_code:
                    flags.append("EQUIPMENT_CODE_MISMATCH")
                delivered_local = _denver_date(_parse_ts(record.delivered_at))
                try:
                    if delivered_local < _parse_date(reference.discharge_date):
                        flags.append("DELIVERED_BEFORE_DISCHARGE")
                    if delivered_local > _parse_date(reference.requested_delivery_date):
                        flags.append("DELIVERED_AFTER_REQUESTED_DATE")
                except ValueError:
                    flags.append("DELIVERED_AFTER_REQUESTED_DATE")
        if record.delivery_status == "EXCEPTION":
            flags.append("DELIVERY_EXCEPTION")
        if record.delivery_status == "VOID":
            flags.append("VOID_EVIDENCE")
        return flags

    @tool
    def list_delivery_confirmations(
        self,
        order_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
    ) -> dict:
        """Read imported delivery evidence verbatim with computed reconciliation flags.

        Args:
            order_id: Exact cited order business key filter.
            delivery_id: Exact delivery business key filter; every version is returned.
            patient_reference: Exact patient key filter.

        Returns:
            Object with "deliveries" (exact received wire objects, sorted by delivery_id then version descending), "total", and "reconciliation" entries carrying delivery_id, delivery_version and computed flag codes.
        """
        try:
            if order_id is not None and not isinstance(order_id, str):
                raise _Refusal("INVALID_INPUT", "order_id must be a string.", ["order_id"])
            if delivery_id is not None and not isinstance(delivery_id, str):
                raise _Refusal("INVALID_INPUT", "delivery_id must be a string.", ["delivery_id"])
            if patient_reference is not None and not isinstance(patient_reference, str):
                raise _Refusal("INVALID_INPUT", "patient_reference must be a string.", ["patient_reference"])
            records = [
                record
                for record in self.config.delivery_confirmations.values()
                if (order_id is None or record.order_id == order_id)
                and (delivery_id is None or record.delivery_id == delivery_id)
                and (patient_reference is None or record.patient_reference == patient_reference)
            ]
            records.sort(key=lambda r: (r.delivery_id, -r.delivery_version))
            return {
                "deliveries": [_delivery_dict(r) for r in records],
                "total": len(records),
                "reconciliation": [
                    {
                        "delivery_id": r.delivery_id,
                        "delivery_version": r.delivery_version,
                        "flags": self._delivery_flags(r),
                    }
                    for r in records
                ],
            }
        except _Refusal as exc:
            return _envelope(exc)

    # ------------------------------------------------------------------ #
    # Received setup reports
    # ------------------------------------------------------------------ #

    @tool
    def import_setup_report(
        self,
        network_id: str,
        setup_report_id: str,
        setup_report_version: int,
        setup_report_status: Literal["DRAFT", "FINAL", "CORRECTED", "VOID"],
        setup_request_id: str,
        setup_request_version: int,
        order_id: str,
        order_version: int,
        agency_id: str,
        patient_reference: str,
        visit_date: str,
        therapist_name: str,
        therapy_modality: str,
        device_serial_number: str,
        patient_tolerance: Literal["TOLERATED", "PARTIAL", "NOT_TOLERATED"],
        education_completed: bool,
        follow_up_date: str,
        reported_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive a Frontier Home Respiratory setup-report wire and store it verbatim as clinical evidence.

        Args:
            network_id: Wire network id; must be BHDME-2026.
            setup_report_id: Home health report business identifier.
            setup_report_version: Integer version starting at 1.
            setup_report_status: DRAFT, FINAL, CORRECTED or VOID as sent.
            setup_request_id: Cited supplier setup request identifier; may be unknown locally.
            setup_request_version: Cited setup request version.
            order_id: Cited hospital order business id; an unknown id is accepted and flagged on readback.
            order_version: Cited order version.
            agency_id: Wire agency id; must be FHR-07.
            patient_reference: Patient key as supplied by the agency.
            visit_date: Home visit date in America/Denver, YYYY-MM-DD; it cannot follow the report timestamp or precede a received delivery.
            therapist_name: Therapist name as supplied.
            therapy_modality: Therapy modality text as supplied.
            device_serial_number: Serialized device identifier from the visit.
            patient_tolerance: TOLERATED, PARTIAL or NOT_TOLERATED.
            education_completed: Whether patient education was completed.
            follow_up_date: Follow-up date in America/Denver, YYYY-MM-DD.
            reported_at: ISO 8601 UTC report timestamp, not after the current time.
            supersedes_version: Null for version 1, otherwise exactly setup_report_version minus one.

        Returns:
            The exact received setup-report wire object as stored; a duplicate or conflicting version is refused with no write.
        """
        try:
            if network_id != NETWORK_ID:
                raise _Refusal("INVALID_NETWORK", "network_id must be '%s'." % NETWORK_ID, ["network_id"])
            sid = _text(setup_report_id, "setup_report_id")
            ver = _int_min(setup_report_version, "setup_report_version", 1)
            if setup_report_status not in ("DRAFT", "FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "setup_report_status must be DRAFT, FINAL, CORRECTED or VOID.",
                    ["setup_report_status"],
                )
            request_id = _text(setup_request_id, "setup_request_id")
            request_version = _int_min(setup_request_version, "setup_request_version", 1)
            cited_order_id = _text(order_id, "order_id")
            cited_version = _int_min(order_version, "order_version", 1)
            if agency_id != AGENCY_ID:
                raise _Refusal("INVALID_AGENCY", "agency_id must be '%s'." % AGENCY_ID, ["agency_id"])
            patient = _text(patient_reference, "patient_reference")
            visit = _date_text(visit_date, "visit_date")
            therapist = _text(therapist_name, "therapist_name")
            modality = _text(therapy_modality, "therapy_modality")
            serial = _text(device_serial_number, "device_serial_number")
            if patient_tolerance not in ("TOLERATED", "PARTIAL", "NOT_TOLERATED"):
                raise _Refusal(
                    "INVALID_TOLERANCE",
                    "patient_tolerance must be TOLERATED, PARTIAL or NOT_TOLERATED.",
                    ["patient_tolerance"],
                )
            education = _flag(education_completed, "education_completed")
            follow_up = _date_text(follow_up_date, "follow_up_date")
            reported = _ts_raw(reported_at, "reported_at")
            if ver == 1:
                if supersedes_version is not None:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        "supersedes_version must be null for setup report version 1.",
                        ["supersedes_version"],
                    )
                supersedes = None
            else:
                supersedes = _int_min(supersedes_version, "supersedes_version", 1)
                if supersedes != ver - 1:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        "supersedes_version must be %d for setup report version %d." % (ver - 1, ver),
                        ["supersedes_version"],
                    )

            reported_dt = _parse_ts(reported)
            if reported_dt > _parse_ts(self.config.current_time):
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    "reported_at %s is after the current time %s; evidence cannot be received before the event."
                    % (reported, self.config.current_time),
                    ["reported_at"],
                )
            if _parse_date(visit) > _denver_date(reported_dt):
                raise _Refusal(
                    "INVALID_VISIT_DATE",
                    "visit_date %s is later than the America/Denver date of reported_at %s."
                    % (visit, reported),
                    ["visit_date"],
                )
            cited = self._order_version(cited_order_id, cited_version)
            if cited is not None and reported_dt < _parse_ts(cited.ordered_at):
                raise _Refusal(
                    "TIMESTAMP_BEFORE_ORDER",
                    "reported_at %s precedes ordered_at %s of cited order %s version %d."
                    % (reported, cited.ordered_at, cited.order_id, cited.order_version),
                    ["reported_at"],
                )
            for delivery in self._current_deliveries(cited_order_id, cited_version):
                delivery_local = _denver_date(_parse_ts(delivery.delivered_at))
                if _parse_date(visit) < delivery_local:
                    raise _Refusal(
                        "VISIT_BEFORE_DELIVERY",
                        "visit_date %s precedes delivery %s version %d on %s; the setup visit cannot occur before the equipment was received."
                        % (visit, delivery.delivery_id, delivery.delivery_version, delivery_local.isoformat()),
                        ["visit_date"],
                    )

            record = ReceivedSetupReport(
                network_id=NETWORK_ID,
                setup_report_id=sid,
                setup_report_version=ver,
                setup_report_status=setup_report_status,
                setup_request_id=request_id,
                setup_request_version=request_version,
                order_id=cited_order_id,
                order_version=cited_version,
                agency_id=AGENCY_ID,
                patient_reference=patient,
                visit_date=visit,
                therapist_name=therapist,
                therapy_modality=modality,
                device_serial_number=serial,
                patient_tolerance=patient_tolerance,
                education_completed=education,
                follow_up_date=follow_up,
                reported_at=reported,
                supersedes_version=supersedes,
            )
            key = "%sV%d" % (sid, ver)
            existing = self.config.setup_reports.get(key)
            if existing is not None:
                if _setup_dict(existing) == _setup_dict(record):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Setup report %s version %d has already been received unchanged; no write was made."
                        % (sid, ver),
                        ["setup_report_id", "setup_report_version"],
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Setup report %s version %d was already received with different content; the received copy is immutable, so re-export the correction with a higher version."
                    % (sid, ver),
                    ["setup_report_id", "setup_report_version"],
                )
            self.config.setup_reports[key] = record
            return _setup_dict(record)
        except _Refusal as exc:
            return _envelope(exc)
        except ValidationError as exc:
            return _envelope(_Refusal("INVALID_INPUT", str(exc)))

    def _setup_flags(self, record: ReceivedSetupReport) -> List[str]:
        flags: List[str] = []
        versions = [
            other.setup_report_version
            for other in self.config.setup_reports.values()
            if other.setup_report_id == record.setup_report_id
        ]
        if versions and max(versions) > record.setup_report_version:
            flags.append("SUPERSEDED_EVIDENCE")
        current = self._current_order(record.order_id)
        cited = self._order_version(record.order_id, record.order_version)
        reference = cited
        if current is None:
            flags.append("ORDER_NOT_FOUND")
        else:
            if cited is None:
                flags.append("CITED_ORDER_VERSION_NOT_FOUND")
                reference = current
            elif cited.order_version != current.order_version:
                flags.append("CITED_ORDER_VERSION_NOT_CURRENT")
            if reference is not None:
                if reference.patient_reference != record.patient_reference:
                    flags.append("PATIENT_REFERENCE_MISMATCH")
                try:
                    if _parse_date(record.visit_date) < _parse_date(reference.discharge_date):
                        flags.append("VISIT_BEFORE_DISCHARGE")
                except ValueError:
                    pass
        deliveries = self._current_deliveries(record.order_id, record.order_version)
        if deliveries:
            visit = _parse_date(record.visit_date)
            earliest = min(_denver_date(_parse_ts(d.delivered_at)) for d in deliveries)
            if visit < earliest:
                flags.append("VISIT_BEFORE_DELIVERY")
            if not any(d.serial_number == record.device_serial_number for d in deliveries):
                flags.append("DEVICE_SERIAL_MISMATCH_WITH_DELIVERY")
        if record.patient_tolerance == "PARTIAL":
            flags.append("PATIENT_TOLERANCE_PARTIAL")
        if record.patient_tolerance == "NOT_TOLERATED":
            flags.append("PATIENT_TOLERANCE_NOT_TOLERATED")
        if record.setup_report_status == "DRAFT":
            flags.append("DRAFT_EVIDENCE")
        if record.setup_report_status == "VOID":
            flags.append("VOID_EVIDENCE")
        return flags

    @tool
    def list_setup_reports(
        self,
        order_id: Optional[str] = None,
        setup_report_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
    ) -> dict:
        """Read imported home-setup evidence verbatim with computed reconciliation flags.

        Args:
            order_id: Exact cited order business key filter.
            setup_report_id: Exact report business key filter; every version is returned.
            patient_reference: Exact patient key filter.

        Returns:
            Object with "reports" (exact received wire objects, sorted by setup_report_id then version descending), "total", and "reconciliation" entries with report id, version and computed flag codes.
        """
        try:
            if order_id is not None and not isinstance(order_id, str):
                raise _Refusal("INVALID_INPUT", "order_id must be a string.", ["order_id"])
            if setup_report_id is not None and not isinstance(setup_report_id, str):
                raise _Refusal("INVALID_INPUT", "setup_report_id must be a string.", ["setup_report_id"])
            if patient_reference is not None and not isinstance(patient_reference, str):
                raise _Refusal("INVALID_INPUT", "patient_reference must be a string.", ["patient_reference"])
            reports = [
                report
                for report in self.config.setup_reports.values()
                if (order_id is None or report.order_id == order_id)
                and (setup_report_id is None or report.setup_report_id == setup_report_id)
                and (patient_reference is None or report.patient_reference == patient_reference)
            ]
            reports.sort(key=lambda r: (r.setup_report_id, -r.setup_report_version))
            return {
                "reports": [_setup_dict(r) for r in reports],
                "total": len(reports),
                "reconciliation": [
                    {
                        "setup_report_id": r.setup_report_id,
                        "setup_report_version": r.setup_report_version,
                        "flags": self._setup_flags(r),
                    }
                    for r in reports
                ],
            }
        except _Refusal as exc:
            return _envelope(exc)


TOOL_CLASS = BlackHillsHospital
