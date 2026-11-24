"""ValleySeedConditioning — conditioning plant supervisor's console for SkagitSeed 2026."""

import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PROGRAM_ID = "SKAGIT-SEED-2026"
TIME_ZONE_NAME = "America/Los_Angeles"
TZ = ZoneInfo(TIME_ZONE_NAME)
INITIAL_TIME = "2026-07-01T15:00:00+00:00"
OPERATOR_ID = "VSC-SUP-001"

CropCode = Literal["SPINACH", "BEET", "CABBAGE"]
VarietyName = Literal["Olympia"]
CertificationClass = Literal["CERTIFIED", "BREEDER", "FOUNDATION", "REGISTERED"]
LabMethod = Literal["AOSA-2026"]
SeedTest = Literal["PURITY", "GERMINATION", "NOXIOUS_WEED"]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------


class ReferenceField(BaseModel):
    field_id: str
    field_name: str
    acreage: float = Field(ge=0)
    grower: str


class Counterparty(BaseModel):
    role: Literal["grower", "lab", "certification", "dealer"]
    name: str
    city: str
    state: str


class ApprovedFacility(BaseModel):
    name: str
    city: str
    state: str
    permit_status: Literal["ACTIVE", "SUSPENDED"]


def _default_fields() -> List[ReferenceField]:
    return [
        ReferenceField(
            field_id="FLD-SK-0142",
            field_name="Riverbend Spinach Block 7",
            acreage=12.5,
            grower="Skagit Growers Cooperative",
        )
    ]


def _default_facility() -> ApprovedFacility:
    return ApprovedFacility(
        name="Valley Seed Conditioning",
        city="Mount Vernon",
        state="WA",
        permit_status="ACTIVE",
    )


def _default_counterparties() -> List[Counterparty]:
    return [
        Counterparty(role="grower", name="SkagitGrowersCoop", city="Mount Vernon", state="WA"),
        Counterparty(role="lab", name="PugetSeedLab", city="Burlington", state="WA"),
        Counterparty(role="certification", name="WashingtonSeedCertification", city="Mount Vernon", state="WA"),
        Counterparty(role="dealer", name="CascadeSeedTrade", city="Mount Vernon", state="WA"),
    ]


class ReferenceData(BaseModel):
    program_id: str = PROGRAM_ID
    fields: List[ReferenceField] = Field(default_factory=_default_fields)
    crop_codes: List[CropCode] = Field(default_factory=lambda: ["SPINACH", "BEET", "CABBAGE"])
    varieties: List[VarietyName] = Field(default_factory=lambda: ["Olympia"])
    certification_classes: List[CertificationClass] = Field(
        default_factory=lambda: ["CERTIFIED", "BREEDER", "FOUNDATION", "REGISTERED"]
    )
    lab_methods: List[LabMethod] = Field(default_factory=lambda: ["AOSA-2026"])
    seed_tests: List[SeedTest] = Field(default_factory=lambda: ["PURITY", "GERMINATION", "NOXIOUS_WEED"])
    approved_facility: ApprovedFacility = Field(default_factory=_default_facility)
    package_size_lb: float = 50.0
    counterparties: List[Counterparty] = Field(default_factory=_default_counterparties)
    time_zone: str = TIME_ZONE_NAME
    currency: str = "USD"


class LotDelivery(BaseModel):
    delivery_id: str
    delivery_version: int = Field(ge=1)
    program_id: str
    field_id: str
    lot_id: str
    crop_code: CropCode
    variety: VarietyName
    gross_weight_lb: float = Field(gt=0)
    moisture_percent: float = Field(ge=0, le=100)
    field_inspection_result_id: str
    field_inspection_result_version: int = Field(ge=1)
    delivered_at: str
    status: Literal["DELIVERED", "WITHDRAWN"]
    supersedes_delivery_version: Optional[int] = None


class ConditioningRun(BaseModel):
    run_id: str
    run_version: int = Field(ge=1)
    supersedes_run_version: Optional[int] = None
    delivery_id: str
    delivery_version: int = Field(ge=1)
    lot_id: str
    field_id: str
    crop_code: CropCode
    variety: VarietyName
    conditioned_quantity_lb: float = Field(gt=0)
    screenings_lb: float = Field(ge=0)
    conditioned_at: str
    operator_id: str
    status: Literal["RECORDED", "VOID"]


class SampleOrder(BaseModel):
    sample_order_id: str
    sample_order_version: int = Field(ge=1)
    program_id: str
    lot_id: str
    delivery_id: str
    delivery_version: int = Field(ge=1)
    sample_type: Literal["OFFICIAL", "CHECK", "RETEST"]
    tests: List[SeedTest] = Field(min_length=1)
    sample_weight_g: float = Field(gt=0)
    sampled_at: str
    status: Literal["SUBMITTED", "WITHDRAWN"]
    supersedes_sample_order_version: Optional[int] = None
    local_conditioning_run_id: str
    local_conditioning_run_version: int = Field(ge=1)


class AnalysisReport(BaseModel):
    report_id: str
    report_version: int = Field(ge=1)
    sample_order_id: str
    sample_order_version: int = Field(ge=1)
    program_id: str
    lot_id: str
    purity_percent: Optional[float] = Field(default=None, ge=0, le=100)
    germination_percent: Optional[float] = Field(default=None, ge=0, le=100)
    noxious_weed_seeds_per_lb: Optional[float] = Field(default=None, ge=0)
    method_code: LabMethod
    status: Literal["FINAL", "CORRECTED", "VOID"]
    issued_at: str
    supersedes_report_version: Optional[int] = None


class CertificationDecision(BaseModel):
    decision_id: str
    decision_version: int = Field(ge=1)
    program_id: str
    lot_id: str
    field_id: str
    crop_code: CropCode
    variety: VarietyName
    certification_class: CertificationClass
    decision: Literal["CERTIFIED", "CONDITIONAL", "REJECTED", "WITHDRAWN"]
    analysis_report_id: str
    analysis_report_version: int = Field(ge=1)
    field_inspection_result_id: str
    field_inspection_result_version: int = Field(ge=1)
    tag_prefix: str
    tag_start_number: int = Field(ge=0)
    tag_end_number: int = Field(ge=0)
    tag_count: int = Field(ge=0)
    valid_through: str
    conditions: Optional[str] = None
    decided_at: str
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_decision_version: Optional[int] = None


class SeedAvailability(BaseModel):
    availability_id: str
    availability_version: int = Field(ge=1)
    program_id: str
    lot_id: str
    crop_code: CropCode
    variety: VarietyName
    quantity_lb: float = Field(ge=0)
    package_size_lb: float = Field(gt=0)
    package_count: int = Field(ge=0)
    certification_decision_id: str
    certification_decision_version: int = Field(ge=1)
    certification_class: CertificationClass
    tag_prefix: str
    tag_start_number: int = Field(ge=0)
    tag_end_number: int = Field(ge=0)
    tag_count: int = Field(ge=0)
    status: Literal["AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN"]
    as_of: str
    supersedes_availability_version: Optional[int] = None


class SeedOrder(BaseModel):
    order_id: str
    order_version: int = Field(ge=1)
    program_id: str
    lot_id: str
    availability_id: str
    availability_version: int = Field(ge=1)
    quantity_lb: float = Field(gt=0)
    package_size_lb: float = Field(gt=0)
    package_count: int = Field(gt=0)
    requested_ship_date: str
    ship_to_name: str
    ship_to_city: str
    ship_to_state: str
    status: Literal["SUBMITTED", "CONFIRMED", "CANCELLED"]
    submitted_at: str
    supersedes_order_version: Optional[int] = None
    confirmation_status: Literal["UNCONFIRMED", "CONFIRMED", "SHIPPED", "CANCELLED"] = "UNCONFIRMED"
    confirmed_at: Optional[str] = None


class ShipmentConfirmation(BaseModel):
    shipment_id: str
    shipment_version: int = Field(ge=1)
    order_id: str
    order_version: int = Field(ge=1)
    program_id: str
    lot_id: str
    crop_code: CropCode
    variety: VarietyName
    certification_decision_id: str
    certification_decision_version: int = Field(ge=1)
    quantity_lb: float = Field(gt=0)
    package_size_lb: float = Field(gt=0)
    package_count: int = Field(gt=0)
    carrier: str
    tracking_number: str
    tag_prefix: str
    tag_start_number: int = Field(ge=0)
    tag_end_number: int = Field(ge=0)
    tag_count: int = Field(ge=0)
    shipped_at: str
    status: Literal["SHIPPED", "CORRECTED", "VOID"]
    supersedes_shipment_version: Optional[int] = None


class ValleySeedMain(BaseModel):
    current_time: str = INITIAL_TIME
    operator_id: str = OPERATOR_ID
    reference: ReferenceData = Field(default_factory=ReferenceData)
    run_seq: int = 0
    sample_order_seq: int = 0
    availability_seq: int = 0
    shipment_seq: int = 0
    lot_deliveries: Dict[str, LotDelivery] = Field(default_factory=dict)
    conditioning_runs: Dict[str, ConditioningRun] = Field(default_factory=dict)
    sample_orders: Dict[str, SampleOrder] = Field(default_factory=dict)
    analysis_reports: Dict[str, AnalysisReport] = Field(default_factory=dict)
    certification_decisions: Dict[str, CertificationDecision] = Field(default_factory=dict)
    seed_availabilities: Dict[str, SeedAvailability] = Field(default_factory=dict)
    seed_orders: Dict[str, SeedOrder] = Field(default_factory=dict)
    shipments: Dict[str, ShipmentConfirmation] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    ReferenceField,
    Counterparty,
    ApprovedFacility,
    ReferenceData,
    LotDelivery,
    ConditioningRun,
    SampleOrder,
    AnalysisReport,
    CertificationDecision,
    SeedAvailability,
    SeedOrder,
    ShipmentConfirmation,
    ValleySeedMain,
]


AUTHORING_POLICY = {
    "seed": ["/reference"],
    "advance": [
        "/lot_deliveries",
        "/conditioning_runs",
        "/sample_orders",
        "/analysis_reports",
        "/certification_decisions",
        "/seed_availabilities",
        "/seed_orders",
        "/shipments",
    ],
    "protected": [
        "/operator_id",
        "/run_seq",
        "/sample_order_seq",
        "/availability_seq",
        "/shipment_seq",
        "/lot_deliveries/*/delivery_id",
        "/conditioning_runs/*/run_id",
        "/sample_orders/*/sample_order_id",
        "/analysis_reports/*/report_id",
        "/certification_decisions/*/decision_id",
        "/seed_availabilities/*/availability_id",
        "/seed_orders/*/order_id",
        "/shipments/*/shipment_id",
    ],
    "collections": {},
}


# --------------------------------------------------------------------------
# authoring validation
# --------------------------------------------------------------------------

_COLLECTION_SPECS = (
    ("lot_deliveries", "delivery_id", "delivery_version", "supersedes_delivery_version"),
    ("conditioning_runs", "run_id", "run_version", "supersedes_run_version"),
    ("sample_orders", "sample_order_id", "sample_order_version", "supersedes_sample_order_version"),
    ("analysis_reports", "report_id", "report_version", "supersedes_report_version"),
    ("certification_decisions", "decision_id", "decision_version", "supersedes_decision_version"),
    ("seed_availabilities", "availability_id", "availability_version", "supersedes_availability_version"),
    ("seed_orders", "order_id", "order_version", "supersedes_order_version"),
    ("shipments", "shipment_id", "shipment_version", "supersedes_shipment_version"),
)


def _rows_of(state: dict, collection: str) -> List[dict]:
    value = state.get(collection)
    if isinstance(value, dict):
        return [row for row in value.values() if isinstance(row, dict)]
    return []


def _sorted_ids(rows: List[dict], id_field: str) -> List[str]:
    found: List[str] = []
    for row in rows:
        value = row.get(id_field)
        if isinstance(value, str) and value not in found:
            found.append(value)
    found.sort()
    return found


def _chain(rows: List[dict], id_field: str, ver_field: str, business_id: str) -> List[dict]:
    found = [row for row in rows if row.get(id_field) == business_id]
    found.sort(key=lambda row: row.get(ver_field) if isinstance(row.get(ver_field), int) else 0)
    return found


def _row_at(rows: List[dict], id_field: str, ver_field: str, business_id, version):
    for row in rows:
        if row.get(id_field) == business_id and row.get(ver_field) == version:
            return row
    return None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored SkagitSeed conditioning-plant state (pure)."""

    for collection, id_field, ver_field, sup_field in _COLLECTION_SPECS:
        rows = _rows_of(after, collection)
        for business_id in _sorted_ids(rows, id_field):
            previous = None
            seen: List[int] = []
            for row in _chain(rows, id_field, ver_field, business_id):
                version = row.get(ver_field)
                if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                    raise ValueError(
                        f"{collection}[{business_id}] has {ver_field}={version!r}; every version must be an "
                        f"integer of 1 or higher."
                    )
                if version in seen:
                    raise ValueError(
                        f"{collection}[{business_id}] holds {ver_field}={version} more than once; keep exactly "
                        f"one row per version."
                    )
                seen.append(version)
                supersedes = row.get(sup_field)
                if previous is None:
                    if supersedes is not None:
                        raise ValueError(
                            f"{collection}[{business_id}] v{version} sets {sup_field}={supersedes!r}; the first "
                            f"version must set {sup_field} to null."
                        )
                elif supersedes != previous:
                    raise ValueError(
                        f"{collection}[{business_id}] v{version} sets {sup_field}={supersedes!r}; it must name "
                        f"the immediately preceding version {previous}."
                    )
                previous = version

    deliveries = _rows_of(after, "lot_deliveries")
    runs = _rows_of(after, "conditioning_runs")
    samples = _rows_of(after, "sample_orders")
    reports = _rows_of(after, "analysis_reports")
    decisions = _rows_of(after, "certification_decisions")
    availabilities = _rows_of(after, "seed_availabilities")
    orders = _rows_of(after, "seed_orders")
    shipments = _rows_of(after, "shipments")

    for run in runs:
        delivery = _row_at(
            deliveries, "delivery_id", "delivery_version", run.get("delivery_id"), run.get("delivery_version")
        )
        label = f"conditioning run {run.get('run_id')} v{run.get('run_version')}"
        if delivery is None:
            raise ValueError(
                f"{label} cites delivery {run.get('delivery_id')} v{run.get('delivery_version')}, which is not "
                f"held; author that delivery version first."
            )
        for field in ("lot_id", "field_id", "crop_code", "variety"):
            if run.get(field) != delivery.get(field):
                raise ValueError(
                    f"{label} has {field}={run.get(field)!r}, but delivery {delivery.get('delivery_id')} "
                    f"v{delivery.get('delivery_version')} has {field}={delivery.get(field)!r}; copy the delivery value."
                )

    for sample in samples:
        delivery = _row_at(
            deliveries, "delivery_id", "delivery_version", sample.get("delivery_id"), sample.get("delivery_version")
        )
        label = f"sample order {sample.get('sample_order_id')} v{sample.get('sample_order_version')}"
        if delivery is None:
            raise ValueError(
                f"{label} cites delivery {sample.get('delivery_id')} v{sample.get('delivery_version')}, which is "
                f"not held; author that delivery version first."
            )
        if sample.get("lot_id") != delivery.get("lot_id"):
            raise ValueError(
                f"{label} has lot_id={sample.get('lot_id')!r}, but delivery {delivery.get('delivery_id')} "
                f"v{delivery.get('delivery_version')} has lot_id={delivery.get('lot_id')!r}; copy the delivery lot."
            )

    for report in reports:
        sample = _row_at(
            samples, "sample_order_id", "sample_order_version", report.get("sample_order_id"),
            report.get("sample_order_version"),
        )
        label = f"analysis report {report.get('report_id')} v{report.get('report_version')}"
        if sample is None:
            raise ValueError(
                f"{label} cites sample order {report.get('sample_order_id')} "
                f"v{report.get('sample_order_version')}, which is not held; author that sample order version first."
            )
        if report.get("lot_id") != sample.get("lot_id"):
            raise ValueError(
                f"{label} has lot_id={report.get('lot_id')!r}, but sample order {sample.get('sample_order_id')} "
                f"v{sample.get('sample_order_version')} has lot_id={sample.get('lot_id')!r}; copy the sampled lot."
            )

    for decision in decisions:
        label = f"certification decision {decision.get('decision_id')} v{decision.get('decision_version')}"
        lot_id = decision.get("lot_id")
        matches = [row for row in deliveries if row.get("lot_id") == lot_id]
        if not matches:
            raise ValueError(
                f"{label} covers lot {lot_id!r}, which has no held lot delivery; import the grower delivery first."
            )
        if not any(
            row.get("field_id") == decision.get("field_id")
            and row.get("crop_code") == decision.get("crop_code")
            and row.get("variety") == decision.get("variety")
            for row in matches
        ):
            raise ValueError(
                f"{label} cites field {decision.get('field_id')!r} "
                f"({decision.get('crop_code')}/{decision.get('variety')}); the held deliveries for lot {lot_id!r} "
                f"carry field {matches[0].get('field_id')!r} "
                f"({matches[0].get('crop_code')}/{matches[0].get('variety')})."
            )
        tag_count = decision.get("tag_count")
        start = decision.get("tag_start_number")
        end = decision.get("tag_end_number")
        if isinstance(tag_count, int) and tag_count > 0:
            if not isinstance(start, int) or not isinstance(end, int) or end - start + 1 != tag_count:
                raise ValueError(
                    f"{label} has tag_start_number={start!r}, tag_end_number={end!r}, tag_count={tag_count}; "
                    f"a positive tag_count must equal tag_end_number - tag_start_number + 1."
                )

    for availability in availabilities:
        label = f"seed availability {availability.get('availability_id')} v{availability.get('availability_version')}"
        decision = _row_at(
            decisions, "decision_id", "decision_version",
            availability.get("certification_decision_id"), availability.get("certification_decision_version"),
        )
        if decision is None:
            raise ValueError(
                f"{label} cites certification decision {availability.get('certification_decision_id')} "
                f"v{availability.get('certification_decision_version')}, which is not held; import that decision "
                f"version first."
            )
        if decision.get("lot_id") != availability.get("lot_id"):
            raise ValueError(
                f"{label} has lot_id={availability.get('lot_id')!r}, but decision {decision.get('decision_id')} "
                f"v{decision.get('decision_version')} covers lot {decision.get('lot_id')!r}."
            )
        if not any(row.get("lot_id") == availability.get("lot_id") for row in deliveries):
            raise ValueError(
                f"{label} offers lot {availability.get('lot_id')!r}, which has no held lot delivery."
            )

    for order in orders:
        label = f"seed order {order.get('order_id')} v{order.get('order_version')}"
        availability = _row_at(
            availabilities, "availability_id", "availability_version",
            order.get("availability_id"), order.get("availability_version"),
        )
        if availability is None:
            raise ValueError(
                f"{label} cites availability {order.get('availability_id')} v{order.get('availability_version')}, "
                f"which is not held; export that availability version first."
            )
        if availability.get("lot_id") != order.get("lot_id"):
            raise ValueError(
                f"{label} has lot_id={order.get('lot_id')!r}, but availability {availability.get('availability_id')} "
                f"v{availability.get('availability_version')} offers lot {availability.get('lot_id')!r}."
            )

    for shipment in shipments:
        label = f"shipment {shipment.get('shipment_id')} v{shipment.get('shipment_version')}"
        order = _row_at(orders, "order_id", "order_version", shipment.get("order_id"), shipment.get("order_version"))
        if order is None:
            raise ValueError(
                f"{label} cites seed order {shipment.get('order_id')} v{shipment.get('order_version')}, which is "
                f"not held; import that order version first."
            )
        decision = _row_at(
            decisions, "decision_id", "decision_version",
            shipment.get("certification_decision_id"), shipment.get("certification_decision_version"),
        )
        if decision is None:
            raise ValueError(
                f"{label} cites certification decision {shipment.get('certification_decision_id')} "
                f"v{shipment.get('certification_decision_version')}, which is not held."
            )
        if decision.get("tag_prefix") != shipment.get("tag_prefix"):
            raise ValueError(
                f"{label} has tag_prefix={shipment.get('tag_prefix')!r}, but decision "
                f"{decision.get('decision_id')} v{decision.get('decision_version')} allocates prefix "
                f"{decision.get('tag_prefix')!r}."
            )
        package_count = shipment.get("package_count")
        tag_count = shipment.get("tag_count")
        start = shipment.get("tag_start_number")
        end = shipment.get("tag_end_number")
        if tag_count != package_count:
            raise ValueError(
                f"{label} has tag_count={tag_count!r} but package_count={package_count!r}; one tag is affixed per "
                f"package, so tag_count must equal package_count."
            )
        if not isinstance(start, int) or not isinstance(end, int) or not isinstance(tag_count, int):
            raise ValueError(f"{label} must carry integer tag_start_number, tag_end_number and tag_count.")
        if end - start + 1 != tag_count:
            raise ValueError(
                f"{label} has tag_start_number={start}, tag_end_number={end}, tag_count={tag_count}; a shipment "
                f"must carry tag_end_number - tag_start_number + 1 == tag_count."
            )

    latest_shipments = []
    for business_id in _sorted_ids(shipments, "shipment_id"):
        latest_shipments.append(_chain(shipments, "shipment_id", "shipment_version", business_id)[-1])
    for index, left in enumerate(latest_shipments):
        for right in latest_shipments[index + 1:]:
            if left.get("tag_prefix") != right.get("tag_prefix"):
                continue
            bounds = (
                left.get("tag_start_number"), left.get("tag_end_number"),
                right.get("tag_start_number"), right.get("tag_end_number"),
            )
            if not all(isinstance(value, int) for value in bounds):
                continue
            if left["tag_start_number"] <= right["tag_end_number"] and right["tag_start_number"] <= left["tag_end_number"]:
                raise ValueError(
                    f"shipments {left.get('shipment_id')} and {right.get('shipment_id')} reuse overlapping tags "
                    f"under prefix {left.get('tag_prefix')!r}; tag numbers are consumed once and never re-issued, "
                    f"so a replacement shipment must take the next unused numbers."
                )


# --------------------------------------------------------------------------
# input helpers and errors
# --------------------------------------------------------------------------


class _ToolError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self):
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _type_name(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError(
            "INVALID_REQUEST", f"{field} must be a non-empty JSON string; received {_type_name(value)}.", field
        )
    return value


def _optional_str(value, field: str):
    if value is None:
        return None
    return _require_str(value, field)


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError(
            "INVALID_REQUEST", f"{field} must be a JSON integer; received {_type_name(value)}.", field
        )
    return value


def _optional_int(value, field: str):
    if value is None:
        return None
    return _require_int(value, field)


def _require_number(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError(
            "INVALID_REQUEST", f"{field} must be a JSON number; received {_type_name(value)}.", field
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise _ToolError("INVALID_NUMBER", f"{field} must be a finite number.", field)
    return Decimal(str(value))


def _optional_number(value, field: str):
    if value is None:
        return None
    return _require_number(value, field)


def _require_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _ToolError(
            "INVALID_REQUEST", f"{field} must be one of {', '.join(allowed)}; received {value!r}.", field
        )
    return value


def _parse_instant(value, field: str) -> datetime:
    text = _require_str(value, field).strip()
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-07-06T15:00:00Z; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must include a UTC offset such as Z or -07:00; received {value!r}.",
            field,
        )
    return parsed


def _parse_calendar_date(value, field: str) -> date:
    text = _require_str(value, field).strip()
    if not _DATE_RE.match(text):
        raise _ToolError(
            "INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form; received {value!r}.", field
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _ToolError("INVALID_DATE", f"{field} must be a real calendar date; received {value!r}.", field)


def _same_instant(left: str, right: str) -> bool:
    try:
        return _parse_instant(left, "timestamp") == _parse_instant(right, "timestamp")
    except _ToolError:
        return left == right


def _wire(record: BaseModel, keys: Tuple[str, ...]):
    dump = record.model_dump()
    return {key: dump[key] for key in keys}


_DELIVERY_KEYS = (
    "delivery_id", "delivery_version", "program_id", "field_id", "lot_id", "crop_code", "variety",
    "gross_weight_lb", "moisture_percent", "field_inspection_result_id", "field_inspection_result_version",
    "delivered_at", "status", "supersedes_delivery_version",
)

_RUN_KEYS = (
    "run_id", "run_version", "supersedes_run_version", "delivery_id", "delivery_version", "lot_id", "field_id",
    "crop_code", "variety", "conditioned_quantity_lb", "screenings_lb", "conditioned_at", "operator_id", "status",
)

_SAMPLE_KEYS = (
    "sample_order_id", "sample_order_version", "program_id", "lot_id", "delivery_id", "delivery_version",
    "sample_type", "tests", "sample_weight_g", "sampled_at", "status", "supersedes_sample_order_version",
)

_REPORT_KEYS = (
    "report_id", "report_version", "sample_order_id", "sample_order_version", "program_id", "lot_id",
    "purity_percent", "germination_percent", "noxious_weed_seeds_per_lb", "method_code", "status", "issued_at",
    "supersedes_report_version",
)

_DECISION_KEYS = (
    "decision_id", "decision_version", "program_id", "lot_id", "field_id", "crop_code", "variety",
    "certification_class", "decision", "analysis_report_id", "analysis_report_version",
    "field_inspection_result_id", "field_inspection_result_version", "tag_prefix", "tag_start_number",
    "tag_end_number", "tag_count", "valid_through", "conditions", "decided_at", "status",
    "supersedes_decision_version",
)

_AVAILABILITY_KEYS = (
    "availability_id", "availability_version", "program_id", "lot_id", "crop_code", "variety", "quantity_lb",
    "package_size_lb", "package_count", "certification_decision_id", "certification_decision_version",
    "certification_class", "tag_prefix", "tag_start_number", "tag_end_number", "tag_count", "status", "as_of",
    "supersedes_availability_version",
)

_ORDER_KEYS = (
    "order_id", "order_version", "program_id", "lot_id", "availability_id", "availability_version", "quantity_lb",
    "package_size_lb", "package_count", "requested_ship_date", "ship_to_name", "ship_to_city", "ship_to_state",
    "status", "submitted_at", "supersedes_order_version",
)

_SHIPMENT_KEYS = (
    "shipment_id", "shipment_version", "order_id", "order_version", "program_id", "lot_id", "crop_code", "variety",
    "certification_decision_id", "certification_decision_version", "quantity_lb", "package_size_lb",
    "package_count", "carrier", "tracking_number", "tag_prefix", "tag_start_number", "tag_end_number", "tag_count",
    "shipped_at", "status", "supersedes_shipment_version",
)

_ORDER_RESPONSE_KEYS = _ORDER_KEYS + ("confirmation_status", "confirmed_at")


class ValleySeedConditioning:
    def __init__(self, config: dict):
        self.config = ValleySeedMain(**config)

    # -- generic state helpers ------------------------------------------------

    @staticmethod
    def _versions(rows, id_attr: str, ver_attr: str, business_id: str):
        found = [row for row in rows.values() if getattr(row, id_attr) == business_id]
        found.sort(key=lambda row: getattr(row, ver_attr))
        return found

    @classmethod
    def _latest(cls, rows, id_attr: str, ver_attr: str, business_id: str):
        found = cls._versions(rows, id_attr, ver_attr, business_id)
        return found[-1] if found else None

    @staticmethod
    def _row(rows, id_attr: str, ver_attr: str, business_id: str, version: int):
        for row in rows.values():
            if getattr(row, id_attr) == business_id and getattr(row, ver_attr) == version:
                return row
        return None

    @staticmethod
    def _ids(rows, id_attr: str):
        return sorted({getattr(row, id_attr) for row in rows.values()})

    @staticmethod
    def _limit(value) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _ToolError("INVALID_REQUEST", "limit must be an integer between 1 and 200.", "limit")
        if value < 1 or value > 200:
            raise _ToolError("INVALID_REQUEST", "limit must be between 1 and 200.", "limit")
        return value

    @staticmethod
    def _offset(value) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _ToolError("INVALID_REQUEST", "offset must be an integer of 0 or higher.", "offset")
        if value < 0:
            raise _ToolError("INVALID_REQUEST", "offset must be an integer of 0 or higher.", "offset")
        return value

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return self._now().astimezone(TZ).date()

    def _next_id(self, counter_name: str, prefix: str, taken, width: int = 4) -> Tuple[str, int]:
        sequence = getattr(self.config, counter_name)
        while True:
            sequence += 1
            candidate = f"{prefix}{sequence:0{width}d}"
            if candidate not in taken:
                return candidate, sequence

    # -- domain lookups -------------------------------------------------------

    def _current_delivery(self, delivery_id: str):
        return self._latest(self.config.lot_deliveries, "delivery_id", "delivery_version", delivery_id)

    def _current_delivered_delivery(self, lot_id: str):
        best = None
        best_key = None
        for delivery_id in self._ids(self.config.lot_deliveries, "delivery_id"):
            latest = self._current_delivery(delivery_id)
            if latest is None or latest.lot_id != lot_id or latest.status != "DELIVERED":
                continue
            key = (_parse_instant(latest.delivered_at, "delivered_at"), latest.delivery_id)
            if best_key is None or key > best_key:
                best, best_key = latest, key
        if best is None:
            raise _ToolError(
                "LOT_NOT_DELIVERED",
                f"lot {lot_id} has no current DELIVERED delivery; import the grower delivery for that lot first.",
                "lot_id",
            )
        return best

    def _active_run_for_lot(self, lot_id: str):
        best = None
        best_key = None
        for run_id in self._ids(self.config.conditioning_runs, "run_id"):
            latest = self._latest(self.config.conditioning_runs, "run_id", "run_version", run_id)
            if latest is None or latest.lot_id != lot_id or latest.status != "RECORDED":
                continue
            key = (_parse_instant(latest.conditioned_at, "conditioned_at"), latest.run_id)
            if best_key is None or key > best_key:
                best, best_key = latest, key
        if best is None:
            raise _ToolError(
                "NOT_CONDITIONED",
                f"lot {lot_id} has no active non-VOID conditioning run; record the conditioning run first.",
                "lot_id",
            )
        return best

    def _current_decision_for_lot(self, lot_id: str):
        best = None
        best_key = None
        for decision_id in self._ids(self.config.certification_decisions, "decision_id"):
            latest = self._latest(
                self.config.certification_decisions, "decision_id", "decision_version", decision_id
            )
            if latest is None or latest.lot_id != lot_id or latest.status == "VOID":
                continue
            key = (_parse_instant(latest.decided_at, "decided_at"), latest.decision_version, latest.decision_id)
            if best_key is None or key > best_key:
                best, best_key = latest, key
        return best

    def _require_current_decision(self, decision_id, decision_version, lot_id: str, today: date):
        decision = self._row(
            self.config.certification_decisions, "decision_id", "decision_version", decision_id, decision_version
        )
        if decision is None:
            raise _ToolError(
                "UNKNOWN_CERTIFICATION_DECISION",
                f"certification decision {decision_id} v{decision_version} is not held; import that decision "
                f"version before citing it.",
                "certification_decision_id",
            )
        latest = self._current_decision(decision_id)
        if latest is None or latest.decision_version != decision_version:
            current = f"v{latest.decision_version}" if latest is not None else "none"
            raise _ToolError(
                "CERTIFICATION_NOT_CURRENT",
                f"decision {decision_id} v{decision_version} is superseded; the current version of that decision is "
                f"{current}.",
                "certification_decision_version",
            )
        if decision.status == "VOID":
            raise _ToolError(
                "CERTIFICATION_NOT_CURRENT",
                f"decision {decision_id} v{decision_version} is VOID; a current non-VOID decision is required.",
                "certification_decision_version",
            )
        if decision.lot_id != lot_id:
            raise _ToolError(
                "LOT_MISMATCH",
                f"decision {decision_id} v{decision_version} covers lot {decision.lot_id}, not {lot_id}.",
                "lot_id",
            )
        if decision.decision not in ("CERTIFIED", "CONDITIONAL"):
            raise _ToolError(
                "CERTIFICATION_NOT_ACTIVE",
                f"decision {decision_id} v{decision_version} is {decision.decision}; only CERTIFIED or CONDITIONAL "
                f"authorises stock release.",
                "certification_decision_id",
            )
        if decision.conditions is not None:
            raise _ToolError(
                "CONDITIONS_UNSUPPORTED",
                f"decision {decision_id} v{decision_version} carries the conditions {decision.conditions!r}, which "
                f"this console cannot clear; only an unconditional decision may back stock release.",
                "certification_decision_id",
            )
        if _parse_calendar_date(decision.valid_through, "valid_through") < today:
            raise _ToolError(
                "CERTIFICATION_EXPIRED",
                f"decision {decision_id} v{decision_version} is valid through {decision.valid_through}, which has "
                f"passed in {TIME_ZONE_NAME}.",
                "certification_decision_id",
            )
        current = self._current_decision_for_lot(lot_id)
        if current is None or current.decision_id != decision_id or current.decision_version != decision_version:
            raise _ToolError(
                "CERTIFICATION_NOT_CURRENT",
                f"decision {decision_id} v{decision_version} is not the current non-VOID decision for lot {lot_id}; "
                f"cite the newest non-VOID decision for that lot.",
                "certification_decision_version",
            )
        return decision

    def _current_decision(self, decision_id: str):
        return self._latest(
            self.config.certification_decisions, "decision_id", "decision_version", decision_id
        )

    def _conditioned_on_hand(self, lot_id: str) -> Decimal:
        total = Decimal("0")
        for run_id in self._ids(self.config.conditioning_runs, "run_id"):
            latest = self._latest(self.config.conditioning_runs, "run_id", "run_version", run_id)
            if latest is None or latest.status != "RECORDED" or latest.lot_id != lot_id:
                continue
            total += Decimal(str(latest.conditioned_quantity_lb))
        return total

    def _shipped_quantity(self, lot_id: str, exclude_shipment_id: Optional[str] = None) -> Decimal:
        total = Decimal("0")
        for shipment_id in self._ids(self.config.shipments, "shipment_id"):
            if shipment_id == exclude_shipment_id:
                continue
            latest = self._latest(self.config.shipments, "shipment_id", "shipment_version", shipment_id)
            if latest is None or latest.status == "VOID" or latest.lot_id != lot_id:
                continue
            total += Decimal(str(latest.quantity_lb))
        return total

    def _confirmed_orders_for_lot(self, lot_id: str, exclude_order_id: Optional[str] = None):
        found = []
        for order_id in self._ids(self.config.seed_orders, "order_id"):
            if order_id == exclude_order_id:
                continue
            latest = self._latest(self.config.seed_orders, "order_id", "order_version", order_id)
            if latest is None or latest.lot_id != lot_id:
                continue
            if latest.status == "CANCELLED" or latest.confirmation_status != "CONFIRMED":
                continue
            found.append(latest)
        return found

    def _shipment_tag_intervals(self):
        intervals = []
        for shipment_id in self._ids(self.config.shipments, "shipment_id"):
            latest = self._latest(self.config.shipments, "shipment_id", "shipment_version", shipment_id)
            if latest is None:
                continue
            intervals.append((latest.tag_prefix, latest.tag_start_number, latest.tag_end_number))
        return intervals

    def _used_tags_in_range(self, prefix: str, start: int, end: int) -> int:
        used = 0
        for tag_prefix, first, last in self._shipment_tag_intervals():
            if tag_prefix != prefix:
                continue
            low = max(first, start)
            high = min(last, end)
            if high >= low:
                used += high - low + 1
        return used

    def _allocate_tags(self, prefix: str, start: int, end: int, count: int) -> Tuple[int, int]:
        blocked = []
        for tag_prefix, first, last in self._shipment_tag_intervals():
            if tag_prefix != prefix:
                continue
            low = max(first, start)
            high = min(last, end)
            if high >= low:
                blocked.append((low, high))
        blocked.sort()
        merged: List[Tuple[int, int]] = []
        for low, high in blocked:
            if merged and low <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], high))
            else:
                merged.append((low, high))
        candidate = start
        for low, high in merged:
            if candidate + count - 1 < low:
                break
            if high + 1 > candidate:
                candidate = high + 1
        if candidate + count - 1 > end:
            free = end - start + 1 - self._used_tags_in_range(prefix, start, end)
            raise _ToolError(
                "INSUFFICIENT_TAG_CAPACITY",
                f"decision range {prefix}{start}-{prefix}{end} has {free} unused tag numbers left, fewer than the "
                f"{count} packages being shipped; tags are consumed once and are never re-issued.",
                "package_count",
            )
        return candidate, candidate + count - 1

    def _decision_tag_capacity(self, decision) -> int:
        used = self._used_tags_in_range(decision.tag_prefix, decision.tag_start_number, decision.tag_end_number)
        return decision.tag_count - used

    # ------------------------------------------------------------------
    # imports
    # ------------------------------------------------------------------

    @tool
    def import_lot_delivery(
        self,
        delivery_id: str,
        delivery_version: int,
        program_id: str,
        field_id: str,
        lot_id: str,
        crop_code: Literal["SPINACH", "BEET", "CABBAGE"],
        variety: Literal["Olympia"],
        gross_weight_lb: float,
        moisture_percent: float,
        field_inspection_result_id: str,
        field_inspection_result_version: int,
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["DELIVERED", "WITHDRAWN"],
        supersedes_delivery_version: Optional[int],
    ):
        """Receive SkagitGrowersCoop's flat lot-delivery wire and establish the lot intake authority.

        The wire is stored verbatim as one retained version; the field-inspection result it cites is recorded
        as received and is never verified against peer state. A later version must exceed every held version
        and keep the lot, field, crop, variety and delivery event time, because a wrong lot or event time is
        retired with WITHDRAWN and replaced under a new delivery_id.

        Args:
            delivery_id: Grower delivery business ID, e.g. DEL-2026-0017.
            delivery_version: Version of this delivery; 1 or higher.
            program_id: Must be SKAGIT-SEED-2026.
            field_id: Reference field the lot was grown on, e.g. FLD-SK-0142.
            lot_id: Grower lot business ID carried by every downstream record.
            crop_code: SPINACH, BEET or CABBAGE.
            variety: Reference variety, Olympia for the 2026 crop.
            gross_weight_lb: Gross delivered weight in pounds, greater than 0.
            moisture_percent: Moisture percentage as a JSON number 0-100.
            field_inspection_result_id: Field-inspection result the grower cites as harvest permission.
            field_inspection_result_version: Version of that cited result, 1 or higher.
            delivered_at: Timezone-aware ISO 8601 delivery instant, not later than current_time.
            status: DELIVERED, or WITHDRAWN to retire the delivery; WITHDRAWN is terminal for the delivery_id.
            supersedes_delivery_version: Null on version 1; otherwise the exact held predecessor version.

        Returns:
            The stored delivery wire (delivery_id, delivery_version, status, supersedes_delivery_version).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            did = _require_str(delivery_id, "delivery_id")
            dver = _require_int(delivery_version, "delivery_version")
            if dver < 1:
                raise _ToolError("INVALID_VERSION", "delivery_version must be 1 or higher.", "delivery_version")
            pid = _require_str(program_id, "program_id")
            if pid != PROGRAM_ID:
                raise _ToolError("INVALID_PROGRAM", f"program_id must be {PROGRAM_ID}.", "program_id")
            fid = _require_str(field_id, "field_id")
            known_fields = [row.field_id for row in self.config.reference.fields]
            if fid not in known_fields:
                raise _ToolError(
                    "UNKNOWN_FIELD",
                    f"field_id {fid} is not a reference field; known fields are {', '.join(known_fields)}.",
                    "field_id",
                )
            lot = _require_str(lot_id, "lot_id")
            crop = _require_enum(crop_code, tuple(self.config.reference.crop_codes), "crop_code")
            variety_value = _require_enum(variety, tuple(self.config.reference.varieties), "variety")
            gross = _require_number(gross_weight_lb, "gross_weight_lb")
            if gross <= 0:
                raise _ToolError("INVALID_QUANTITY", "gross_weight_lb must be greater than 0.", "gross_weight_lb")
            moisture = _require_number(moisture_percent, "moisture_percent")
            if moisture < 0 or moisture > 100:
                raise _ToolError(
                    "INVALID_QUANTITY", "moisture_percent must be between 0 and 100.", "moisture_percent"
                )
            inspection_id = _require_str(field_inspection_result_id, "field_inspection_result_id")
            inspection_version = _require_int(field_inspection_result_version, "field_inspection_result_version")
            if inspection_version < 1:
                raise _ToolError(
                    "INVALID_VERSION",
                    "field_inspection_result_version must be 1 or higher.",
                    "field_inspection_result_version",
                )
            delivered_dt = _parse_instant(delivered_at, "delivered_at")
            wire_status = _require_enum(status, ("DELIVERED", "WITHDRAWN"), "status")
            supersedes = _optional_int(supersedes_delivery_version, "supersedes_delivery_version")
            if delivered_dt > self._now():
                raise _ToolError(
                    "FUTURE_EVENT",
                    f"delivered_at {delivered_at!r} is later than current_time {self.config.current_time}; a "
                    f"physical delivery cannot be recorded ahead of the clock.",
                    "delivered_at",
                )
            candidate = LotDelivery(
                delivery_id=did,
                delivery_version=dver,
                program_id=pid,
                field_id=fid,
                lot_id=lot,
                crop_code=crop,
                variety=variety_value,
                gross_weight_lb=float(gross),
                moisture_percent=float(moisture),
                field_inspection_result_id=inspection_id,
                field_inspection_result_version=inspection_version,
                delivered_at=delivered_at,
                status=wire_status,
                supersedes_delivery_version=supersedes,
            )
            held = self._versions(self.config.lot_deliveries, "delivery_id", "delivery_version", did)
            if not held:
                if supersedes is not None:
                    raise _ToolError(
                        "INVALID_PREDECESSOR",
                        f"delivery {did} has no held version, so supersedes_delivery_version must be null for "
                        f"version {dver}.",
                        "supersedes_delivery_version",
                    )
                if dver != 1:
                    raise _ToolError(
                        "INVALID_VERSION",
                        f"the first held version of delivery {did} must be version 1; received {dver}.",
                        "delivery_version",
                    )
            else:
                for row in held:
                    if row.delivery_version == dver:
                        if row.model_dump() == candidate.model_dump():
                            raise _ToolError(
                                "DUPLICATE_IMPORT",
                                f"delivery {did} v{dver} is already held with identical values.",
                                "delivery_id",
                            )
                        raise _ToolError(
                            "VERSION_CONFLICT",
                            f"delivery {did} v{dver} is already held with different values; keep the held row and "
                            f"send version {held[-1].delivery_version + 1} or higher.",
                            "delivery_version",
                        )
                latest = held[-1]
                if latest.status == "WITHDRAWN":
                    raise _ToolError(
                        "TERMINAL_RECORD",
                        f"delivery {did} v{latest.delivery_version} is WITHDRAWN and terminal; a replacement "
                        f"delivery must use a new delivery_id.",
                        "delivery_id",
                    )
                if dver <= latest.delivery_version:
                    raise _ToolError(
                        "STALE_VERSION",
                        f"delivery {did} v{dver} is not newer than the held v{latest.delivery_version}; send "
                        f"version {latest.delivery_version + 1} or higher.",
                        "delivery_version",
                    )
                if supersedes != latest.delivery_version:
                    raise _ToolError(
                        "INVALID_PREDECESSOR",
                        f"supersedes_delivery_version must name the current version "
                        f"{latest.delivery_version} of delivery {did}; received {supersedes!r}.",
                        "supersedes_delivery_version",
                    )
                if (latest.lot_id, latest.field_id, latest.crop_code, latest.variety) != (
                    lot, fid, crop, variety_value
                ):
                    raise _ToolError(
                        "LOT_IDENTITY_CONFLICT",
                        f"delivery {did} v{latest.delivery_version} is lot {latest.lot_id} on field "
                        f"{latest.field_id} ({latest.crop_code}/{latest.variety}); a version that changes lot, "
                        f"field, crop or variety must be withdrawn and re-delivered under a new delivery_id.",
                        "lot_id",
                    )
                if not _same_instant(latest.delivered_at, delivered_at):
                    raise _ToolError(
                        "EVENT_TIME_IMMUTABLE",
                        f"delivery {did} v{latest.delivery_version} records delivered_at {latest.delivered_at!r}; a "
                        f"later version keeps that physical event time. Withdraw the delivery and send a new "
                        f"delivery_id for a corrected delivery time.",
                        "delivered_at",
                    )
            response = _wire(candidate, _DELIVERY_KEYS)
            self.config.lot_deliveries[f"{did}|v{dver}"] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def import_analysis_report(
        self,
        report_id: str,
        report_version: int,
        sample_order_id: str,
        sample_order_version: int,
        program_id: str,
        lot_id: str,
        purity_percent: Optional[float],
        germination_percent: Optional[float],
        noxious_weed_seeds_per_lb: Optional[float],
        method_code: Literal["AOSA-2026"],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        supersedes_report_version: Optional[int],
    ):
        """Receive PugetSeedLab's flat analysis-report wire as lot-level evidence.

        The cited sample order must already be held with the matching lot. A FINAL or CORRECTED report must
        carry a result for every test that sample order ordered and null for every test it did not order. The
        report is evidence only: it never authorises certification, conditioning or shipment.

        Args:
            report_id: Lab report business ID, e.g. SAR-2026-0214.
            report_version: Version of this report; 1 or higher.
            sample_order_id: Held sample-order business ID the report cites.
            sample_order_version: Exact cited sample-order version.
            program_id: Must be SKAGIT-SEED-2026.
            lot_id: Lot the report covers; must equal the cited sample order's lot.
            purity_percent: Purity percentage 0-100, or null when not ordered or not resulted.
            germination_percent: Germination percentage 0-100, or null when not ordered or not resulted.
            noxious_weed_seeds_per_lb: Noxious-weed seeds per pound, 0 or higher, or null when not resulted.
            method_code: AOSA-2026.
            status: FINAL on a first version; later versions are CORRECTED or VOID.
            issued_at: Timezone-aware ISO 8601 issuance instant, at or after the cited draw and not future.
            supersedes_report_version: Null on version 1; otherwise the exact held predecessor version.

        Returns:
            The stored report wire (report_id, report_version, lot_id, the three result fields, status).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            rid = _require_str(report_id, "report_id")
            rver = _require_int(report_version, "report_version")
            if rver < 1:
                raise _ToolError("INVALID_VERSION", "report_version must be 1 or higher.", "report_version")
            soid = _require_str(sample_order_id, "sample_order_id")
            sover = _require_int(sample_order_version, "sample_order_version")
            if sover < 1:
                raise _ToolError(
                    "INVALID_VERSION", "sample_order_version must be 1 or higher.", "sample_order_version"
                )
            pid = _require_str(program_id, "program_id")
            if pid != PROGRAM_ID:
                raise _ToolError("INVALID_PROGRAM", f"program_id must be {PROGRAM_ID}.", "program_id")
            lot = _require_str(lot_id, "lot_id")
            sample = self._row(self.config.sample_orders, "sample_order_id", "sample_order_version", soid, sover)
            if sample is None:
                raise _ToolError(
                    "UNKNOWN_SAMPLE_ORDER",
                    f"sample order {soid} v{sover} is not held; import or export that order version before "
                    f"recording its report.",
                    "sample_order_id",
                )
            if sample.lot_id != lot:
                raise _ToolError(
                    "LOT_MISMATCH",
                    f"sample order {soid} v{sover} covers lot {sample.lot_id}, not {lot}.",
                    "lot_id",
                )
            method = _require_enum(method_code, tuple(self.config.reference.lab_methods), "method_code")
            wire_status = _require_enum(status, ("FINAL", "CORRECTED", "VOID"), "status")
            purity = _optional_number(purity_percent, "purity_percent")
            germination = _optional_number(germination_percent, "germination_percent")
            noxious = _optional_number(noxious_weed_seeds_per_lb, "noxious_weed_seeds_per_lb")
            if purity is not None and (purity < 0 or purity > 100):
                raise _ToolError("INVALID_QUANTITY", "purity_percent must be between 0 and 100.", "purity_percent")
            if germination is not None and (germination < 0 or germination > 100):
                raise _ToolError(
                    "INVALID_QUANTITY", "germination_percent must be between 0 and 100.", "germination_percent"
                )
            if noxious is not None and noxious < 0:
                raise _ToolError(
                    "INVALID_QUANTITY",
                    "noxious_weed_seeds_per_lb must be 0 or higher.",
                    "noxious_weed_seeds_per_lb",
                )
            issued_dt = _parse_instant(issued_at, "issued_at")
            sampled_dt = _parse_instant(sample.sampled_at, "sampled_at")
            if issued_dt < sampled_dt:
                raise _ToolError(
                    "INVALID_EVENT_TIME",
                    f"issued_at {issued_at!r} is before the cited sample draw {sample.sampled_at!r} on sample order "
                    f"{soid} v{sover}.",
                    "issued_at",
                )
            if issued_dt > self._now():
                raise _ToolError(
                    "FUTURE_EVENT",
                    f"issued_at {issued_at!r} is later than current_time {self.config.current_time}.",
                    "issued_at",
                )
            supersedes = _optional_int(supersedes_report_version, "supersedes_report_version")
            result_fields = {
                "PURITY": ("purity_percent", purity),
                "GERMINATION": ("germination_percent", germination),
                "NOXIOUS_WEED": ("noxious_weed_seeds_per_lb", noxious),
            }
            if wire_status in ("FINAL", "CORRECTED"):
                for test in sample.tests:
                    field_name, value = result_fields[test]
                    if value is None:
                        raise _ToolError(
                            "INCOMPLETE_REPORT",
                            f"sample order {soid} v{sover} ordered {test}, so {field_name} must be a number on a "
                            f"{wire_status} report.",
                            field_name,
                        )
                for test, (field_name, value) in result_fields.items():
                    if test not in sample.tests and value is not None:
                        raise _ToolError(
                            "UNORDERED_TEST_RESULT",
                            f"sample order {soid} v{sover} did not order {test}, so {field_name} must be null.",
                            field_name,
                        )
            candidate = AnalysisReport(
                report_id=rid,
                report_version=rver,
                sample_order_id=soid,
                sample_order_version=sover,
                program_id=pid,
                lot_id=lot,
                purity_percent=None if purity is None else float(purity),
                germination_percent=None if germination is None else float(germination),
                noxious_weed_seeds_per_lb=None if noxious is None else float(noxious),
                method_code=method,
                status=wire_status,
                issued_at=issued_at,
                supersedes_report_version=supersedes,
            )
            held = self._versions(self.config.analysis_reports, "report_id", "report_version", rid)
            if not held:
                if supersedes is not None:
                    raise _ToolError(
                        "INVALID_PREDECESSOR",
                        f"report {rid} has no held version, so supersedes_report_version must be null for version "
                        f"{rver}.",
                        "supersedes_report_version",
                    )
                if rver != 1:
                    raise _ToolError(
                        "INVALID_VERSION",
                        f"the first held version of report {rid} must be version 1; received {rver}.",
                        "report_version",
                    )
                if wire_status != "FINAL":
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"the first version of report {rid} must be FINAL; {wire_status} requires a held "
                        f"predecessor version.",
                        "status",
                    )
            else:
                for row in held:
                    if row.report_version == rver:
                        if row.model_dump() == candidate.model_dump():
                            raise _ToolError(
                                "DUPLICATE_IMPORT",
                                f"report {rid} v{rver} is already held with identical values.",
                                "report_id",
                            )
                        raise _ToolError(
                            "VERSION_CONFLICT",
                            f"report {rid} v{rver} is already held with different values; send version "
                            f"{held[-1].report_version + 1} or higher.",
                            "report_version",
                        )
                latest = held[-1]
                if latest.status == "VOID":
                    raise _ToolError(
                        "TERMINAL_RECORD",
                        f"report {rid} v{latest.report_version} is VOID and terminal; a replacement report must use "
                        f"a new report_id.",
                        "report_id",
                    )
                if rver <= latest.report_version:
                    raise _ToolError(
                        "STALE_VERSION",
                        f"report {rid} v{rver} is not newer than the held v{latest.report_version}; send version "
                        f"{latest.report_version + 1} or higher.",
                        "report_version",
                    )
                if supersedes != latest.report_version:
                    raise _ToolError(
                        "INVALID_PREDECESSOR",
                        f"supersedes_report_version must name the current version {latest.report_version} of report "
                        f"{rid}; received {supersedes!r}.",
                        "supersedes_report_version",
                    )
                if wire_status == "FINAL":
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"a later version of report {rid} must be CORRECTED or VOID, not FINAL.",
                        "status",
                    )
                if (latest.sample_order_id, latest.sample_order_version, latest.lot_id) != (soid, sover, lot):
                    raise _ToolError(
                        "SUBJECT_IMMUTABLE",
                        f"report {rid} v{latest.report_version} covers sample order "
                        f"{latest.sample_order_id} v{latest.sample_order_version} of lot {latest.lot_id}; a report "
                        f"on another sample or lot must be voided and issued under a new report_id.",
                        "sample_order_id",
                    )
            response = _wire(candidate, _REPORT_KEYS)
            self.config.analysis_reports[f"{rid}|v{rver}"] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def import_certification_decision(
        self,
        decision_id: str,
        decision_version: int,
        program_id: str,
        lot_id: str,
        field_id: str,
        crop_code: Literal["SPINACH", "BEET", "CABBAGE"],
        variety: Literal["Olympia"],
        certification_class: Literal["CERTIFIED", "BREEDER", "FOUNDATION", "REGISTERED"],
        decision: Literal["CERTIFIED", "CONDITIONAL", "REJECTED", "WITHDRAWN"],
        analysis_report_id: str,
        analysis_report_version: int,
        field_inspection_result_id: str,
        field_inspection_result_version: int,
        tag_prefix: str,
        tag_start_number: int,
        tag_end_number: int,
        tag_count: int,
        valid_through: Annotated[str, Field(json_schema_extra={"format": "date"})],
        conditions: Optional[str],
        decided_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_decision_version: Optional[int],
    ):
        """Receive WashingtonSeedCertification's flat certification-decision wire and its tag range.

        The decision must land on a lot this plant currently holds as DELIVERED, with the same field, crop and
        variety. Cited analysis-report and field-inspection IDs are stored as cited references and are not
        re-verified. The current non-VOID version is the sole authority for CERTIFIED status and the tag range.

        Args:
            decision_id: Certification business ID, e.g. CD-2026-0088.
            decision_version: Version of this decision; 1 or higher.
            program_id: Must be SKAGIT-SEED-2026.
            lot_id: Lot being certified; must match a current delivered lot.
            field_id: Field the certified lot was grown on.
            crop_code: SPINACH, BEET or CABBAGE.
            variety: Reference variety, Olympia for the 2026 crop.
            certification_class: CERTIFIED, BREEDER, FOUNDATION or REGISTERED.
            decision: CERTIFIED, CONDITIONAL, REJECTED or WITHDRAWN.
            analysis_report_id: Lab report ID the certifier cites.
            analysis_report_version: Cited lab report version.
            field_inspection_result_id: Field-inspection result ID the certifier cites.
            field_inspection_result_version: Cited field-inspection result version.
            tag_prefix: Tag prefix allocated by the certifying agency, e.g. WA-2026-.
            tag_start_number: First tag number in the allocated range.
            tag_end_number: Last tag number; with a positive tag_count it equals start + tag_count - 1.
            tag_count: Number of tags allocated; positive for CERTIFIED or CONDITIONAL.
            valid_through: Inclusive calendar date YYYY-MM-DD in America/Los_Angeles.
            conditions: Null when unconditional, otherwise the certifier's condition text verbatim.
            decided_at: Timezone-aware ISO 8601 decision instant, not later than current_time.
            status: FINAL on a first version; later versions are CORRECTED or VOID.
            supersedes_decision_version: Null on version 1; otherwise the exact held predecessor version.

        Returns:
            The stored decision wire (decision_id, decision_version, decision, tag range, valid_through, status).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            cid = _require_str(decision_id, "decision_id")
            dver = _require_int(decision_version, "decision_version")
            if dver < 1:
                raise _ToolError("INVALID_VERSION", "decision_version must be 1 or higher.", "decision_version")
            pid = _require_str(program_id, "program_id")
            if pid != PROGRAM_ID:
                raise _ToolError("INVALID_PROGRAM", f"program_id must be {PROGRAM_ID}.", "program_id")
            lot = _require_str(lot_id, "lot_id")
            fid = _require_str(field_id, "field_id")
            crop = _require_enum(crop_code, tuple(self.config.reference.crop_codes), "crop_code")
            variety_value = _require_enum(variety, tuple(self.config.reference.varieties), "variety")
            cert_class = _require_enum(
                certification_class, tuple(self.config.reference.certification_classes), "certification_class"
            )
            decision_value = _require_enum(
                decision, ("CERTIFIED", "CONDITIONAL", "REJECTED", "WITHDRAWN"), "decision"
            )
            report_id = _require_str(analysis_report_id, "analysis_report_id")
            report_version = _require_int(analysis_report_version, "analysis_report_version")
            if report_version < 1:
                raise _ToolError(
                    "INVALID_VERSION", "analysis_report_version must be 1 or higher.", "analysis_report_version"
                )
            inspection_id = _require_str(field_inspection_result_id, "field_inspection_result_id")
            inspection_version = _require_int(field_inspection_result_version, "field_inspection_result_version")
            if inspection_version < 1:
                raise _ToolError(
                    "INVALID_VERSION",
                    "field_inspection_result_version must be 1 or higher.",
                    "field_inspection_result_version",
                )
            prefix = _require_str(tag_prefix, "tag_prefix")
            start = _require_int(tag_start_number, "tag_start_number")
            end = _require_int(tag_end_number, "tag_end_number")
            count = _require_int(tag_count, "tag_count")
            if start < 0 or end < 0 or count < 0:
                raise _ToolError(
                    "INVALID_TAG_RANGE",
                    "tag_start_number, tag_end_number and tag_count must be 0 or higher.",
                    "tag_count",
                )
            if count > 0 and end - start + 1 != count:
                raise _ToolError(
                    "TAG_RANGE_MISMATCH",
                    f"tag_start_number {start}, tag_end_number {end} and tag_count {count} disagree; tag_count must "
                    f"equal tag_end_number - tag_start_number + 1.",
                    "tag_count",
                )
            if decision_value in ("CERTIFIED", "CONDITIONAL") and count <= 0:
                raise _ToolError(
                    "MISSING_TAG_RANGE",
                    f"a {decision_value} decision must allocate at least one tag; tag_count is {count}.",
                    "tag_count",
                )
            valid_date = _parse_calendar_date(valid_through, "valid_through")
            conditions_value = _optional_str(conditions, "conditions")
            decided_dt = _parse_instant(decided_at, "decided_at")
            if decided_dt > self._now():
                raise _ToolError(
                    "FUTURE_EVENT",
                    f"decided_at {decided_at!r} is later than current_time {self.config.current_time}.",
                    "decided_at",
                )
            wire_status = _require_enum(status, ("FINAL", "CORRECTED", "VOID"), "status")
            supersedes = _optional_int(supersedes_decision_version, "supersedes_decision_version")
            delivery = self._current_delivered_delivery(lot)
            if (
                delivery.field_id != fid
                or delivery.crop_code != crop
                or delivery.variety != variety_value
            ):
                raise _ToolError(
                    "LOT_MISMATCH",
                    f"lot {lot} is held as field {delivery.field_id} "
                    f"({delivery.crop_code}/{delivery.variety}), not field {fid} ({crop}/{variety_value}).",
                    "field_id",
                )
            candidate = CertificationDecision(
                decision_id=cid,
                decision_version=dver,
                program_id=pid,
                lot_id=lot,
                field_id=fid,
                crop_code=crop,
                variety=variety_value,
                certification_class=cert_class,
                decision=decision_value,
                analysis_report_id=report_id,
                analysis_report_version=report_version,
                field_inspection_result_id=inspection_id,
                field_inspection_result_version=inspection_version,
                tag_prefix=prefix,
                tag_start_number=start,
                tag_end_number=end,
                tag_count=count,
                valid_through=valid_date.isoformat(),
                conditions=conditions_value,
                decided_at=decided_at,
                status=wire_status,
                supersedes_decision_version=supersedes,
            )
            held = self._versions(
                self.config.certification_decisions, "decision_id", "decision_version", cid
            )
            if not held:
                if supersedes is not None:
                    raise _ToolError(
                        "INVALID_PREDECESSOR",
                        f"decision {cid} has no held version, so supersedes_decision_version must be null for "
                        f"version {dver}.",
                        "supersedes_decision_version",
                    )
                if dver != 1:
                    raise _ToolError(
                        "INVALID_VERSION",
                        f"the first held version of decision {cid} must be version 1; received {dver}.",
                        "decision_version",
                    )
                if wire_status != "FINAL":
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"the first version of decision {cid} must be FINAL; {wire_status} requires a held "
                        f"predecessor version.",
                        "status",
                    )
            else:
                for row in held:
                    if row.decision_version == dver:
                        if row.model_dump() == candidate.model_dump():
                            raise _ToolError(
                                "DUPLICATE_IMPORT",
                                f"decision {cid} v{dver} is already held with identical values.",
                                "decision_id",
                            )
                        raise _ToolError(
                            "VERSION_CONFLICT",
                            f"decision {cid} v{dver} is already held with different values; send version "
                            f"{held[-1].decision_version + 1} or higher.",
                            "decision_version",
                        )
                latest = held[-1]
                if latest.status == "VOID":
                    raise _ToolError(
                        "TERMINAL_RECORD",
                        f"decision {cid} v{latest.decision_version} is VOID and terminal; a replacement decision "
                        f"must use a new decision_id.",
                        "decision_id",
                    )
                if dver <= latest.decision_version:
                    raise _ToolError(
                        "STALE_VERSION",
                        f"decision {cid} v{dver} is not newer than the held v{latest.decision_version}; send "
                        f"version {latest.decision_version + 1} or higher.",
                        "decision_version",
                    )
                if supersedes != latest.decision_version:
                    raise _ToolError(
                        "INVALID_PREDECESSOR",
                        f"supersedes_decision_version must name the current version "
                        f"{latest.decision_version} of decision {cid}; received {supersedes!r}.",
                        "supersedes_decision_version",
                    )
                if wire_status == "FINAL":
                    raise _ToolError(
                        "INVALID_STATUS",
                        f"a later version of decision {cid} must be CORRECTED or VOID, not FINAL.",
                        "status",
                    )
                if (latest.lot_id, latest.field_id, latest.crop_code, latest.variety) != (
                    lot, fid, crop, variety_value
                ):
                    raise _ToolError(
                        "SUBJECT_IMMUTABLE",
                        f"decision {cid} v{latest.decision_version} covers lot {latest.lot_id} on field "
                        f"{latest.field_id} ({latest.crop_code}/{latest.variety}); a decision on another lot, field, "
                        f"crop or variety must be voided and issued under a new decision_id.",
                        "lot_id",
                    )
            response = _wire(candidate, _DECISION_KEYS)
            self.config.certification_decisions[f"{cid}|v{dver}"] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def import_seed_order(
        self,
        order_id: str,
        order_version: int,
        program_id: str,
        lot_id: str,
        availability_id: str,
        availability_version: int,
        quantity_lb: float,
        package_size_lb: float,
        package_count: int,
        requested_ship_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        ship_to_name: str,
        ship_to_city: str,
        ship_to_state: str,
        status: Literal["SUBMITTED", "CONFIRMED", "CANCELLED"],
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        supersedes_order_version: Optional[int],
    ):
        """Receive CascadeSeedTrade's flat seed-order wire and set the local reservation state.

        The order must cite a held availability version for the same lot. The new current version's local
        confirmation status follows the wire: CANCELLED for a cancelled order, CONFIRMED for a dealer-confirmed
        order, otherwise UNCONFIRMED. The dealer order reserves no custody and no stock until it is confirmed
        here; only the current version counts toward reservations.

        Args:
            order_id: Dealer order business ID, e.g. SO-2026-1120.
            order_version: Version of this order; 1 or higher.
            program_id: Must be SKAGIT-SEED-2026.
            lot_id: Ordered lot; must equal the cited availability's lot.
            availability_id: Held availability business ID the order cites.
            availability_version: Exact cited availability version.
            quantity_lb: Ordered quantity in pounds, greater than 0.
            package_size_lb: Package unit size in pounds, greater than 0.
            package_count: Ordered package count, a positive integer.
            requested_ship_date: Calendar date YYYY-MM-DD in America/Los_Angeles.
            ship_to_name: Ship-to name.
            ship_to_city: Ship-to city.
            ship_to_state: Two-letter ship-to state.
            status: SUBMITTED, CONFIRMED or CANCELLED as sent by the dealer.
            submitted_at: Timezone-aware ISO 8601 submission instant, not later than current_time.
            supersedes_order_version: Null on version 1; otherwise the exact held predecessor version.

        Returns:
            The stored order wire (order_id, order_version, lot_id, quantity_lb, package_count, status).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            oid = _require_str(order_id, "order_id")
            over = _require_int(order_version, "order_version")
            if over < 1:
                raise _ToolError("INVALID_VERSION", "order_version must be 1 or higher.", "order_version")
            pid = _require_str(program_id, "program_id")
            if pid != PROGRAM_ID:
                raise _ToolError("INVALID_PROGRAM", f"program_id must be {PROGRAM_ID}.", "program_id")
            lot = _require_str(lot_id, "lot_id")
            aid = _require_str(availability_id, "availability_id")
            aver = _require_int(availability_version, "availability_version")
            availability = self._row(
                self.config.seed_availabilities, "availability_id", "availability_version", aid, aver
            )
            if availability is None:
                raise _ToolError(
                    "UNKNOWN_AVAILABILITY",
                    f"availability {aid} v{aver} is not held; export or review that availability version before "
                    f"the dealer can order against it.",
                    "availability_id",
                )
            if availability.lot_id != lot:
                raise _ToolError(
                    "LOT_MISMATCH",
                    f"availability {aid} v{aver} offers lot {availability.lot_id}, not {lot}.",
                    "lot_id",
                )
            quantity = _require_number(quantity_lb, "quantity_lb")
            if quantity <= 0:
                raise _ToolError("INVALID_QUANTITY", "quantity_lb must be greater than 0.", "quantity_lb")
            package_size = _require_number(package_size_lb, "package_size_lb")
            if package_size <= 0:
                raise _ToolError("INVALID_QUANTITY", "package_size_lb must be greater than 0.", "package_size_lb")
            packages = _require_int(package_count, "package_count")
            if packages <= 0:
                raise _ToolError("INVALID_QUANTITY", "package_count must be greater than 0.", "package_count")
            ship_date = _parse_calendar_date(requested_ship_date, "requested_ship_date")
            ship_name = _require_str(ship_to_name, "ship_to_name")
            ship_city = _require_str(ship_to_city, "ship_to_city")
            ship_state = _require_str(ship_to_state, "ship_to_state")
            wire_status = _require_enum(status, ("SUBMITTED", "CONFIRMED", "CANCELLED"), "status")
            submitted_dt = _parse_instant(submitted_at, "submitted_at")
            if submitted_dt > self._now():
                raise _ToolError(
                    "FUTURE_EVENT",
                    f"submitted_at {submitted_at!r} is later than current_time {self.config.current_time}.",
                    "submitted_at",
                )
            supersedes = _optional_int(supersedes_order_version, "supersedes_order_version")
            if wire_status == "CANCELLED":
                confirmation = "CANCELLED"
            elif wire_status == "CONFIRMED":
                confirmation = "CONFIRMED"
            else:
                confirmation = "UNCONFIRMED"
            candidate = SeedOrder(
                order_id=oid,
                order_version=over,
                program_id=pid,
                lot_id=lot,
                availability_id=aid,
                availability_version=aver,
                quantity_lb=float(quantity),
                package_size_lb=float(package_size),
                package_count=packages,
                requested_ship_date=ship_date.isoformat(),
                ship_to_name=ship_name,
                ship_to_city=ship_city,
                ship_to_state=ship_state,
                status=wire_status,
                submitted_at=submitted_at,
                supersedes_order_version=supersedes,
                confirmation_status=confirmation,
                confirmed_at=None,
            )
            held = self._versions(self.config.seed_orders, "order_id", "order_version", oid)
            if not held:
                if supersedes is not None:
                    raise _ToolError(
                        "INVALID_PREDECESSOR",
                        f"order {oid} has no held version, so supersedes_order_version must be null for version "
                        f"{over}.",
                        "supersedes_order_version",
                    )
                if over != 1:
                    raise _ToolError(
                        "INVALID_VERSION",
                        f"the first held version of order {oid} must be version 1; received {over}.",
                        "order_version",
                    )
            else:
                for row in held:
                    if row.order_version == over:
                        if row.model_dump() == candidate.model_dump():
                            raise _ToolError(
                                "DUPLICATE_IMPORT",
                                f"order {oid} v{over} is already held with identical values.",
                                "order_id",
                            )
                        raise _ToolError(
                            "VERSION_CONFLICT",
                            f"order {oid} v{over} is already held with different values; send version "
                            f"{held[-1].order_version + 1} or higher.",
                            "order_version",
                        )
                latest = held[-1]
                if over <= latest.order_version:
                    raise _ToolError(
                        "STALE_VERSION",
                        f"order {oid} v{over} is not newer than the held v{latest.order_version}; send version "
                        f"{latest.order_version + 1} or higher.",
                        "order_version",
                    )
                if supersedes != latest.order_version:
                    raise _ToolError(
                        "INVALID_PREDECESSOR",
                        f"supersedes_order_version must name the current version {latest.order_version} of order "
                        f"{oid}; received {supersedes!r}.",
                        "supersedes_order_version",
                    )
                if latest.confirmation_status == "SHIPPED":
                    raise _ToolError(
                        "TERMINAL_RECORD",
                        f"order {oid} v{latest.order_version} has already shipped; a new dealer version cannot "
                        f"replace a shipped order. Void the shipment first.",
                        "order_id",
                    )
            response = _wire(candidate, _ORDER_KEYS)
            self.config.seed_orders[f"{oid}|v{over}"] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # local writing and exports
    # ------------------------------------------------------------------

    @tool
    def record_conditioning_run(
        self,
        delivery_id: str,
        delivery_version: int,
        conditioned_quantity_lb: float,
        screenings_lb: float,
        conditioned_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        run_id: Optional[str] = None,
        supersedes_run_version: Optional[int] = None,
    ):
        """Record the plant's conditioning of a delivered lot and the quantities it yields.

        Omit run_id and supersedes_run_version to create a new RUN-2026 series run for the current DELIVERED
        delivery version; only one non-VOID run may cover a delivery version. Supply both to correct the
        quantities of the current run: the delivery, lot and conditioning event time are preserved and only
        conditioned_quantity_lb and screenings_lb may change.

        Args:
            delivery_id: Source delivery business ID.
            delivery_version: Exact current DELIVERED delivery version.
            conditioned_quantity_lb: Saleable conditioned quantity in pounds, greater than 0.
            screenings_lb: Removed screenings quantity in pounds, 0 or higher.
            conditioned_at: Timezone-aware conditioning instant, at or after delivered_at and not future.
            run_id: Omit to allocate a new run ID; required to correct an existing run.
            supersedes_run_version: Omit for a new run; required to correct and must equal the current version.

        Returns:
            The conditioning-run record (run_id, run_version, lot_id, both quantities, conditioning time, status).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            did = _require_str(delivery_id, "delivery_id")
            dver = _require_int(delivery_version, "delivery_version")
            conditioned = _require_number(conditioned_quantity_lb, "conditioned_quantity_lb")
            if conditioned <= 0:
                raise _ToolError(
                    "INVALID_QUANTITY",
                    "conditioned_quantity_lb must be greater than 0.",
                    "conditioned_quantity_lb",
                )
            screenings = _require_number(screenings_lb, "screenings_lb")
            if screenings < 0:
                raise _ToolError("INVALID_QUANTITY", "screenings_lb must be 0 or higher.", "screenings_lb")
            conditioned_dt = _parse_instant(conditioned_at, "conditioned_at")
            if conditioned_dt > self._now():
                raise _ToolError(
                    "FUTURE_EVENT",
                    f"conditioned_at {conditioned_at!r} is later than current_time {self.config.current_time}.",
                    "conditioned_at",
                )
            run_value = _optional_str(run_id, "run_id")
            supersedes = _optional_int(supersedes_run_version, "supersedes_run_version")
            if (run_value is None) != (supersedes is None):
                raise _ToolError(
                    "INVALID_REQUEST",
                    "run_id and supersedes_run_version must be supplied together to correct a run, or both "
                    "omitted to record a new run.",
                    "run_id" if run_value is None else "supersedes_run_version",
                )
            delivery = self._row(self.config.lot_deliveries, "delivery_id", "delivery_version", did, dver)
            if delivery is None:
                raise _ToolError(
                    "UNKNOWN_DELIVERY",
                    f"delivery {did} v{dver} is not held; import the grower delivery before conditioning it.",
                    "delivery_id",
                )
            chain = self._versions(self.config.lot_deliveries, "delivery_id", "delivery_version", did)
            latest_delivery = chain[-1]
            if latest_delivery.delivery_version != dver:
                raise _ToolError(
                    "STALE_DELIVERY",
                    f"delivery {did} v{dver} is superseded by v{latest_delivery.delivery_version}; condition the "
                    f"current delivered version.",
                    "delivery_version",
                )
            if delivery.status != "DELIVERED":
                raise _ToolError(
                    "DELIVERY_WITHDRAWN",
                    f"delivery {did} v{dver} is {delivery.status}; a withdrawn delivery cannot be conditioned.",
                    "delivery_id",
                )
            gross = Decimal(str(delivery.gross_weight_lb))
            if conditioned + screenings > gross:
                raise _ToolError(
                    "QUANTITY_EXCEEDS_DELIVERY",
                    f"conditioned_quantity_lb {conditioned} plus screenings_lb {screenings} exceeds delivery "
                    f"gross_weight_lb {gross} for {did} v{dver}.",
                    "conditioned_quantity_lb",
                )
            if conditioned_dt < _parse_instant(delivery.delivered_at, "delivered_at"):
                raise _ToolError(
                    "INVALID_EVENT_TIME",
                    f"conditioned_at {conditioned_at!r} is before the delivery event {delivery.delivered_at!r} on "
                    f"{did} v{dver}.",
                    "conditioned_at",
                )
            if run_value is None:
                for existing_id in self._ids(self.config.conditioning_runs, "run_id"):
                    active = self._latest(
                        self.config.conditioning_runs, "run_id", "run_version", existing_id
                    )
                    if active is None or active.status != "RECORDED":
                        continue
                    if active.delivery_id == did and active.delivery_version == dver:
                        raise _ToolError(
                            "RUN_EXISTS",
                            f"delivery {did} v{dver} is already covered by active run {active.run_id} "
                            f"v{active.run_version}; correct that run or void it before recording a replacement.",
                            "delivery_id",
                        )
                taken = set(self._ids(self.config.conditioning_runs, "run_id"))
                new_run_id, sequence = self._next_id("run_seq", "RUN-2026-", taken)
                candidate = ConditioningRun(
                    run_id=new_run_id,
                    run_version=1,
                    supersedes_run_version=None,
                    delivery_id=did,
                    delivery_version=dver,
                    lot_id=delivery.lot_id,
                    field_id=delivery.field_id,
                    crop_code=delivery.crop_code,
                    variety=delivery.variety,
                    conditioned_quantity_lb=float(conditioned),
                    screenings_lb=float(screenings),
                    conditioned_at=conditioned_at,
                    operator_id=self.config.operator_id,
                    status="RECORDED",
                )
                response = _wire(candidate, _RUN_KEYS)
                self.config.run_seq = sequence
                self.config.conditioning_runs[f"{new_run_id}|v1"] = candidate
                return response
            prefix = self._versions(self.config.conditioning_runs, "run_id", "run_version", run_value)
            if not prefix:
                raise _ToolError(
                    "UNKNOWN_RUN",
                    f"conditioning run {run_value} is not held; omit run_id to record a new run.",
                    "run_id",
                )
            latest = prefix[-1]
            if latest.status == "VOID":
                raise _ToolError(
                    "TERMINAL_RECORD",
                    f"conditioning run {run_value} v{latest.run_version} is VOID and terminal; record a "
                    f"replacement run under a new run_id.",
                    "run_id",
                )
            if supersedes != latest.run_version:
                raise _ToolError(
                    "INVALID_PREDECESSOR",
                    f"supersedes_run_version must name the current version {latest.run_version} of run {run_value}; "
                    f"received {supersedes!r}.",
                    "supersedes_run_version",
                )
            if (latest.delivery_id, latest.delivery_version) != (did, dver):
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"run {run_value} v{latest.run_version} conditions delivery {latest.delivery_id} "
                    f"v{latest.delivery_version}; a run on another delivery must be voided and recorded under a new "
                    f"run_id.",
                    "delivery_id",
                )
            if not _same_instant(latest.conditioned_at, conditioned_at):
                raise _ToolError(
                    "EVENT_TIME_IMMUTABLE",
                    f"run {run_value} v{latest.run_version} records conditioned_at {latest.conditioned_at!r}; a "
                    f"correction keeps that physical event time. Void the run and record a replacement under a new "
                    f"run_id to repair a wrong conditioning time.",
                    "conditioned_at",
                )
            candidate = ConditioningRun(
                run_id=latest.run_id,
                run_version=latest.run_version + 1,
                supersedes_run_version=latest.run_version,
                delivery_id=latest.delivery_id,
                delivery_version=latest.delivery_version,
                lot_id=latest.lot_id,
                field_id=latest.field_id,
                crop_code=latest.crop_code,
                variety=latest.variety,
                conditioned_quantity_lb=float(conditioned),
                screenings_lb=float(screenings),
                conditioned_at=latest.conditioned_at,
                operator_id=latest.operator_id,
                status="RECORDED",
            )
            response = _wire(candidate, _RUN_KEYS)
            self.config.conditioning_runs[f"{candidate.run_id}|v{candidate.run_version}"] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def void_conditioning_run(self, run_id: str, run_version: int):
        """Retire a wrong conditioning run while preserving its audit record.

        Creates a VOID version of the exact current non-VOID run, copying its quantities and conditioning event
        time. The run stops counting toward conditioned on-hand. A current SUBMITTED sample order citing the run
        must be withdrawn first; sent sample orders and lab reports are never rewritten.

        Args:
            run_id: Conditioning-run business ID.
            run_version: Exact current non-VOID run version to void.

        Returns:
            The VOID run record (run_id, new run_version, supersedes_run_version, quantities, status VOID).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            rid = _require_str(run_id, "run_id")
            rver = _require_int(run_version, "run_version")
            chain = self._versions(self.config.conditioning_runs, "run_id", "run_version", rid)
            if not chain:
                raise _ToolError("UNKNOWN_RUN", f"conditioning run {rid} is not held.", "run_id")
            latest = chain[-1]
            if latest.status == "VOID":
                raise _ToolError(
                    "TERMINAL_RECORD",
                    f"conditioning run {rid} v{latest.run_version} is already VOID and terminal.",
                    "run_id",
                )
            if rver != latest.run_version:
                raise _ToolError(
                    "STALE_VERSION",
                    f"run {rid} v{rver} is not the current version; the current non-VOID version is "
                    f"v{latest.run_version}.",
                    "run_version",
                )
            for sample_order_id in self._ids(self.config.sample_orders, "sample_order_id"):
                current = self._latest(
                    self.config.sample_orders, "sample_order_id", "sample_order_version", sample_order_id
                )
                if current is None or current.status != "SUBMITTED":
                    continue
                if current.local_conditioning_run_id == rid:
                    raise _ToolError(
                        "ACTIVE_SAMPLE_ORDER",
                        f"sample order {sample_order_id} v{current.sample_order_version} still cites run {rid}; "
                        f"withdraw that sample order before voiding the run.",
                        "run_id",
                    )
            candidate = ConditioningRun(
                run_id=latest.run_id,
                run_version=latest.run_version + 1,
                supersedes_run_version=latest.run_version,
                delivery_id=latest.delivery_id,
                delivery_version=latest.delivery_version,
                lot_id=latest.lot_id,
                field_id=latest.field_id,
                crop_code=latest.crop_code,
                variety=latest.variety,
                conditioned_quantity_lb=latest.conditioned_quantity_lb,
                screenings_lb=latest.screenings_lb,
                conditioned_at=latest.conditioned_at,
                operator_id=latest.operator_id,
                status="VOID",
            )
            response = _wire(candidate, _RUN_KEYS)
            self.config.conditioning_runs[f"{candidate.run_id}|v{candidate.run_version}"] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def export_sample_order(
        self,
        status: Literal["SUBMITTED", "WITHDRAWN"],
        sample_order_id: Optional[str] = None,
        supersedes_sample_order_version: Optional[int] = None,
        lot_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        delivery_version: Optional[int] = None,
        sample_type: Optional[Literal["OFFICIAL", "CHECK", "RETEST"]] = None,
        tests: Optional[List[str]] = None,
        sample_weight_g: Optional[float] = None,
        sampled_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ):
        """Create, correct or withdraw the flat sample-order wire sent to PugetSeedLab.

        A new SUBMITTED order needs an active non-VOID conditioning run for the exact current DELIVERED
        delivery, a draw at or after the conditioning event, a non-empty duplicate-free test set, and no other
        open SUBMITTED order for the same lot with identical tests that has no report. Supply sample_order_id
        and supersedes_sample_order_version to withdraw (status WITHDRAWN) or to correct sample_weight_g and
        tests only; a wrong lot, delivery, sample type or draw time must be withdrawn and replaced under a new
        sample_order_id.

        Args:
            status: SUBMITTED for a new order or a weight/test correction; WITHDRAWN to retire the current version.
            sample_order_id: Omit to allocate a new SMP-2026 ID; required with supersedes for a later version.
            supersedes_sample_order_version: Omit for a first version; otherwise the exact current version.
            lot_id: Conditioned lot being sampled; required for a new order.
            delivery_id: Source delivery business ID; required for a new order.
            delivery_version: Exact current delivered version; required for a new order.
            sample_type: OFFICIAL, CHECK or RETEST; required for a new order.
            tests: Non-empty list without duplicates drawn from PURITY, GERMINATION, NOXIOUS_WEED.
            sample_weight_g: Sample weight in grams, greater than 0; may be corrected on a later version.
            sampled_at: Timezone-aware draw instant, at or after conditioning and not future.

        Returns:
            The flat sample-order wire (sample_order_id, version, tests, weight, sampled_at, status, predecessor).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            wire_status = _require_enum(status, ("SUBMITTED", "WITHDRAWN"), "status")
            soid = _optional_str(sample_order_id, "sample_order_id")
            supersedes = _optional_int(supersedes_sample_order_version, "supersedes_sample_order_version")
            if soid is None and supersedes is not None:
                raise _ToolError(
                    "INVALID_REQUEST",
                    "supersedes_sample_order_version requires the sample_order_id it belongs to.",
                    "sample_order_id",
                )
            if soid is not None and supersedes is None and wire_status != "SUBMITTED":
                raise _ToolError(
                    "INVALID_REQUEST",
                    "a first version must be SUBMITTED; supply supersedes_sample_order_version to withdraw an "
                    "existing order.",
                    "status",
                )
            if soid is None:
                if wire_status != "SUBMITTED":
                    raise _ToolError(
                        "INVALID_REQUEST",
                        "a new sample order must be SUBMITTED; there is nothing to withdraw.",
                        "status",
                    )
                lot = _require_str(lot_id, "lot_id")
                did = _require_str(delivery_id, "delivery_id")
                dver = _require_int(delivery_version, "delivery_version")
                sample_kind = _require_enum(sample_type, ("OFFICIAL", "CHECK", "RETEST"), "sample_type")
                if not isinstance(tests, list) or not tests:
                    raise _ToolError(
                        "INVALID_REQUEST",
                        "tests must be a non-empty JSON array drawn from PURITY, GERMINATION and NOXIOUS_WEED.",
                        "tests",
                    )
                checked_tests = [
                    _require_enum(item, tuple(self.config.reference.seed_tests), "tests") for item in tests
                ]
                if len(set(checked_tests)) != len(checked_tests):
                    raise _ToolError("INVALID_REQUEST", "tests must not repeat a test code.", "tests")
                weight = _require_number(sample_weight_g, "sample_weight_g")
                if weight <= 0:
                    raise _ToolError(
                        "INVALID_QUANTITY", "sample_weight_g must be greater than 0.", "sample_weight_g"
                    )
                sampled_dt = _parse_instant(sampled_at, "sampled_at")
                if sampled_dt > self._now():
                    raise _ToolError(
                        "FUTURE_EVENT",
                        f"sampled_at {sampled_at!r} is later than current_time {self.config.current_time}.",
                        "sampled_at",
                    )
                delivery = self._row(self.config.lot_deliveries, "delivery_id", "delivery_version", did, dver)
                if delivery is None:
                    raise _ToolError(
                        "UNKNOWN_DELIVERY",
                        f"delivery {did} v{dver} is not held; import the grower delivery first.",
                        "delivery_id",
                    )
                latest_delivery = self._versions(
                    self.config.lot_deliveries, "delivery_id", "delivery_version", did
                )[-1]
                if latest_delivery.delivery_version != dver:
                    raise _ToolError(
                        "STALE_DELIVERY",
                        f"delivery {did} v{dver} is superseded by v{latest_delivery.delivery_version}; sample the "
                        f"current delivered version.",
                        "delivery_version",
                    )
                if delivery.status != "DELIVERED":
                    raise _ToolError(
                        "DELIVERY_WITHDRAWN",
                        f"delivery {did} v{dver} is {delivery.status}; a withdrawn delivery cannot be sampled.",
                        "delivery_id",
                    )
                if delivery.lot_id != lot:
                    raise _ToolError(
                        "LOT_MISMATCH",
                        f"delivery {did} v{dver} carries lot {delivery.lot_id}, not {lot}.",
                        "lot_id",
                    )
                run = self._active_run_for_lot(lot)
                if run.delivery_id != did or run.delivery_version != dver:
                    raise _ToolError(
                        "NOT_CONDITIONED",
                        f"lot {lot} has no active conditioning run for delivery {did} v{dver}; active run "
                        f"{run.run_id} v{run.run_version} covers delivery {run.delivery_id} v{run.delivery_version}.",
                        "delivery_version",
                    )
                if sampled_dt < _parse_instant(run.conditioned_at, "conditioned_at"):
                    raise _ToolError(
                        "INVALID_EVENT_TIME",
                        f"sampled_at {sampled_at!r} is before conditioning event {run.conditioned_at!r} on run "
                        f"{run.run_id} v{run.run_version}; sample only conditioned seed.",
                        "sampled_at",
                    )
                requested = set(checked_tests)
                for other_id in self._ids(self.config.sample_orders, "sample_order_id"):
                    other = self._latest(
                        self.config.sample_orders, "sample_order_id", "sample_order_version", other_id
                    )
                    if other is None or other.status != "SUBMITTED" or other.lot_id != lot:
                        continue
                    if set(other.tests) != requested:
                        continue
                    reported = any(
                        report.sample_order_id == other_id and report.status != "VOID"
                        for report in self.config.analysis_reports.values()
                    )
                    if not reported:
                        raise _ToolError(
                            "DUPLICATE_SAMPLE_ORDER",
                            f"lot {lot} already has open sample order {other_id} v{other.sample_order_version} with "
                            f"the same tests and no report; wait for its report or choose different tests.",
                            "tests",
                        )
                if soid is None:
                    taken = set(self._ids(self.config.sample_orders, "sample_order_id"))
                    new_id, sequence = self._next_id("sample_order_seq", "SMP-2026-", taken)
                else:
                    if self._versions(self.config.sample_orders, "sample_order_id", "sample_order_version", soid):
                        raise _ToolError(
                            "ID_IN_USE",
                            f"sample order {soid} is already held; omit sample_order_id to allocate a new ID.",
                            "sample_order_id",
                        )
                    new_id, sequence = soid, None
                candidate = SampleOrder(
                    sample_order_id=new_id,
                    sample_order_version=1,
                    program_id=PROGRAM_ID,
                    lot_id=lot,
                    delivery_id=did,
                    delivery_version=dver,
                    sample_type=sample_kind,
                    tests=checked_tests,
                    sample_weight_g=float(weight),
                    sampled_at=sampled_at,
                    status="SUBMITTED",
                    supersedes_sample_order_version=None,
                    local_conditioning_run_id=run.run_id,
                    local_conditioning_run_version=run.run_version,
                )
                response = _wire(candidate, _SAMPLE_KEYS)
                if sequence is not None:
                    self.config.sample_order_seq = sequence
                self.config.sample_orders[f"{new_id}|v1"] = candidate
                return response
            chain = self._versions(self.config.sample_orders, "sample_order_id", "sample_order_version", soid)
            if not chain:
                raise _ToolError(
                    "UNKNOWN_SAMPLE_ORDER",
                    f"sample order {soid} is not held; omit sample_order_id to create a new order.",
                    "sample_order_id",
                )
            latest = chain[-1]
            if latest.status == "WITHDRAWN":
                raise _ToolError(
                    "TERMINAL_RECORD",
                    f"sample order {soid} v{latest.sample_order_version} is WITHDRAWN and terminal; a replacement "
                    f"sample must use a new sample_order_id.",
                    "sample_order_id",
                )
            if supersedes != latest.sample_order_version:
                raise _ToolError(
                    "INVALID_PREDECESSOR",
                    f"supersedes_sample_order_version must name the current version "
                    f"{latest.sample_order_version} of order {soid}; received {supersedes!r}.",
                    "supersedes_sample_order_version",
                )
            lot = latest.lot_id
            did = latest.delivery_id
            dver = latest.delivery_version
            sample_kind = latest.sample_type
            if lot_id is not None and _require_str(lot_id, "lot_id") != latest.lot_id:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"sample order {soid} v{latest.sample_order_version} samples lot {latest.lot_id}; a wrong lot "
                    f"must be withdrawn and replaced under a new sample_order_id.",
                    "lot_id",
                )
            if delivery_id is not None and _require_str(delivery_id, "delivery_id") != latest.delivery_id:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"sample order {soid} v{latest.sample_order_version} cites delivery {latest.delivery_id}; a "
                    f"wrong delivery must be withdrawn and replaced under a new sample_order_id.",
                    "delivery_id",
                )
            if delivery_version is not None and _require_int(delivery_version, "delivery_version") != latest.delivery_version:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"sample order {soid} v{latest.sample_order_version} cites delivery version "
                    f"{latest.delivery_version}; a wrong delivery version must be withdrawn and replaced under a new "
                    f"sample_order_id.",
                    "delivery_version",
                )
            if sample_type is not None and _require_enum(
                sample_type, ("OFFICIAL", "CHECK", "RETEST"), "sample_type"
            ) != latest.sample_type:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"sample order {soid} v{latest.sample_order_version} is {latest.sample_type}; a wrong sample "
                    f"type must be withdrawn and replaced under a new sample_order_id.",
                    "sample_type",
                )
            if sampled_at is not None and not _same_instant(sampled_at, latest.sampled_at):
                raise _ToolError(
                    "EVENT_TIME_IMMUTABLE",
                    f"sample order {soid} v{latest.sample_order_version} records sampled_at {latest.sampled_at!r}; "
                    f"a wrong draw time must be withdrawn and replaced under a new sample_order_id.",
                    "sampled_at",
                )
            if wire_status == "WITHDRAWN":
                new_tests = list(latest.tests)
                new_weight = Decimal(str(latest.sample_weight_g))
            else:
                if tests is not None:
                    if not isinstance(tests, list) or not tests:
                        raise _ToolError(
                            "INVALID_REQUEST",
                            "tests must be a non-empty JSON array drawn from PURITY, GERMINATION and NOXIOUS_WEED.",
                            "tests",
                        )
                    new_tests = [
                        _require_enum(item, tuple(self.config.reference.seed_tests), "tests") for item in tests
                    ]
                    if len(set(new_tests)) != len(new_tests):
                        raise _ToolError("INVALID_REQUEST", "tests must not repeat a test code.", "tests")
                else:
                    new_tests = list(latest.tests)
                if sample_weight_g is not None:
                    new_weight = _require_number(sample_weight_g, "sample_weight_g")
                    if new_weight <= 0:
                        raise _ToolError(
                            "INVALID_QUANTITY", "sample_weight_g must be greater than 0.", "sample_weight_g"
                        )
                else:
                    new_weight = Decimal(str(latest.sample_weight_g))
                reported = any(
                    report.sample_order_id == soid
                    and report.sample_order_version == latest.sample_order_version
                    and report.status != "VOID"
                    for report in self.config.analysis_reports.values()
                )
                if reported:
                    raise _ToolError(
                        "REPORT_ISSUED",
                        f"report evidence already cites sample order {soid} v{latest.sample_order_version}; it can "
                        f"only be withdrawn now, and a corrected sample needs a new sample_order_id.",
                        "sample_order_id",
                    )
            candidate = SampleOrder(
                sample_order_id=latest.sample_order_id,
                sample_order_version=latest.sample_order_version + 1,
                program_id=latest.program_id,
                lot_id=latest.lot_id,
                delivery_id=latest.delivery_id,
                delivery_version=latest.delivery_version,
                sample_type=latest.sample_type,
                tests=new_tests,
                sample_weight_g=float(new_weight),
                sampled_at=latest.sampled_at,
                status=wire_status,
                supersedes_sample_order_version=latest.sample_order_version,
                local_conditioning_run_id=latest.local_conditioning_run_id,
                local_conditioning_run_version=latest.local_conditioning_run_version,
            )
            response = _wire(candidate, _SAMPLE_KEYS)
            self.config.sample_orders[f"{candidate.sample_order_id}|v{candidate.sample_order_version}"] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def export_seed_availability(
        self,
        status: Literal["AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN"],
        availability_id: Optional[str] = None,
        supersedes_availability_version: Optional[int] = None,
        lot_id: Optional[str] = None,
        crop_code: Optional[Literal["SPINACH", "BEET", "CABBAGE"]] = None,
        variety: Optional[Literal["Olympia"]] = None,
        quantity_lb: Optional[float] = None,
        package_size_lb: Optional[float] = None,
        package_count: Optional[int] = None,
        certification_decision_id: Optional[str] = None,
        certification_decision_version: Optional[int] = None,
    ):
        """Create or amend the flat availability wire sent to CascadeSeedTrade.

        AVAILABLE and HOLD need a lot, crop, variety, positive quantity and package fields, and the current
        non-VOID certification decision for that lot with decision CERTIFIED or CONDITIONAL, no conditions and
        an unexpired valid_through; the class and tag range are copied from that decision. Quantity may not
        exceed conditioned on-hand minus non-VOID shipped pounds, and package_count may not exceed the unused
        tag numbers in the decision range. EXHAUSTED carries zero quantity and packages; WITHDRAWN is terminal.
        Availability is a local stock statement, never a certification or a reservation.

        Args:
            status: AVAILABLE, HOLD, EXHAUSTED or WITHDRAWN.
            availability_id: Omit to allocate an AVAIL-2026 ID; required with supersedes for a later version.
            supersedes_availability_version: Omit for a first version; otherwise the exact current version.
            lot_id: Lot being offered; required when issuing AVAILABLE or HOLD.
            crop_code: Must match the lot delivery.
            variety: Must match the lot delivery.
            quantity_lb: Available pounds, greater than 0 for AVAILABLE and HOLD, 0 for EXHAUSTED.
            package_size_lb: Package unit size in pounds, greater than 0.
            package_count: Available packages, 0 or higher; 0 for EXHAUSTED.
            certification_decision_id: Certification decision ID to cite.
            certification_decision_version: Exact decision version; it must be the current non-VOID one.

        Returns:
            The flat availability wire (availability_id, version, quantities, cited decision, tag range, status,
            as_of, predecessor). Refusals return {"success": false, "error": {...}} and change no state.
        """
        try:
            wire_status = _require_enum(
                status, ("AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN"), "status"
            )
            aid = _optional_str(availability_id, "availability_id")
            supersedes = _optional_int(supersedes_availability_version, "supersedes_availability_version")
            if aid is None and supersedes is not None:
                raise _ToolError(
                    "INVALID_REQUEST",
                    "supersedes_availability_version requires the availability_id it belongs to.",
                    "availability_id",
                )
            if supersedes is None and wire_status not in ("AVAILABLE", "HOLD"):
                raise _ToolError(
                    "INVALID_REQUEST",
                    "a first availability version must be AVAILABLE or HOLD; EXHAUSTED and WITHDRAWN describe an "
                    "issued availability.",
                    "status",
                )
            if aid is None:
                lot = _require_str(lot_id, "lot_id")
                crop = _require_enum(crop_code, tuple(self.config.reference.crop_codes), "crop_code")
                variety_value = _require_enum(variety, tuple(self.config.reference.varieties), "variety")
                quantity = _require_number(quantity_lb, "quantity_lb")
                if quantity <= 0:
                    raise _ToolError(
                        "INVALID_QUANTITY", "quantity_lb must be greater than 0 for AVAILABLE or HOLD.", "quantity_lb"
                    )
                package_size = _require_number(package_size_lb, "package_size_lb")
                if package_size <= 0:
                    raise _ToolError(
                        "INVALID_QUANTITY", "package_size_lb must be greater than 0.", "package_size_lb"
                    )
                packages = _require_int(package_count, "package_count")
                if packages <= 0:
                    raise _ToolError(
                        "INVALID_QUANTITY",
                        "package_count must be greater than 0 for AVAILABLE or HOLD.",
                        "package_count",
                    )
                decision = self._require_current_decision(
                    _require_str(certification_decision_id, "certification_decision_id"),
                    _require_int(certification_decision_version, "certification_decision_version"),
                    lot,
                    self._today(),
                )
                delivery = self._current_delivered_delivery(lot)
                if delivery.crop_code != crop or delivery.variety != variety_value:
                    raise _ToolError(
                        "LOT_MISMATCH",
                        f"lot {lot} is held as {delivery.crop_code}/{delivery.variety}, not {crop}/{variety_value}.",
                        "crop_code",
                    )
                on_hand = self._conditioned_on_hand(lot)
                shipped = self._shipped_quantity(lot)
                if quantity > on_hand - shipped:
                    raise _ToolError(
                        "INSUFFICIENT_STOCK",
                        f"lot {lot} has {on_hand - shipped} lb available after conditioning and shipment; "
                        f"quantity_lb {quantity} exceeds it.",
                        "quantity_lb",
                    )
                capacity = self._decision_tag_capacity(decision)
                if packages > capacity:
                    raise _ToolError(
                        "INSUFFICIENT_TAG_CAPACITY",
                        f"decision {decision.decision_id} v{decision.decision_version} has {capacity} unused tag "
                        f"numbers in range {decision.tag_prefix}{decision.tag_start_number}-"
                        f"{decision.tag_prefix}{decision.tag_end_number}; {packages} packages were offered.",
                        "package_count",
                    )
                if aid is None:
                    taken = set(self._ids(self.config.seed_availabilities, "availability_id"))
                    new_id, sequence = self._next_id("availability_seq", "AVAIL-2026-", taken, width=3)
                candidate = SeedAvailability(
                    availability_id=new_id,
                    availability_version=1,
                    program_id=PROGRAM_ID,
                    lot_id=lot,
                    crop_code=crop,
                    variety=variety_value,
                    quantity_lb=float(quantity),
                    package_size_lb=float(package_size),
                    package_count=packages,
                    certification_decision_id=decision.decision_id,
                    certification_decision_version=decision.decision_version,
                    certification_class=decision.certification_class,
                    tag_prefix=decision.tag_prefix,
                    tag_start_number=decision.tag_start_number,
                    tag_end_number=decision.tag_end_number,
                    tag_count=decision.tag_count,
                    status=wire_status,
                    as_of=self.config.current_time,
                    supersedes_availability_version=None,
                )
                response = _wire(candidate, _AVAILABILITY_KEYS)
                if sequence is not None:
                    self.config.availability_seq = sequence
                self.config.seed_availabilities[f"{new_id}|v1"] = candidate
                return response
            chain = self._versions(
                self.config.seed_availabilities, "availability_id", "availability_version", aid
            )
            if not chain:
                raise _ToolError(
                    "UNKNOWN_AVAILABILITY",
                    f"availability {aid} is not held; omit availability_id to issue a new statement.",
                    "availability_id",
                )
            latest = chain[-1]
            if latest.status == "WITHDRAWN":
                raise _ToolError(
                    "TERMINAL_RECORD",
                    f"availability {aid} v{latest.availability_version} is WITHDRAWN and terminal; a new statement "
                    f"needs a new availability_id.",
                    "availability_id",
                )
            if supersedes != latest.availability_version:
                raise _ToolError(
                    "INVALID_PREDECESSOR",
                    f"supersedes_availability_version must name the current version "
                    f"{latest.availability_version} of availability {aid}; received {supersedes!r}.",
                    "supersedes_availability_version",
                )
            if lot_id is not None and _require_str(lot_id, "lot_id") != latest.lot_id:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"availability {aid} v{latest.availability_version} offers lot {latest.lot_id}; a statement on "
                    f"another lot must use a new availability_id.",
                    "lot_id",
                )
            if crop_code is not None and _require_enum(
                crop_code, tuple(self.config.reference.crop_codes), "crop_code"
            ) != latest.crop_code:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"availability {aid} v{latest.availability_version} is {latest.crop_code}; a statement on "
                    f"another crop must use a new availability_id.",
                    "crop_code",
                )
            if variety is not None and _require_enum(
                variety, tuple(self.config.reference.varieties), "variety"
            ) != latest.variety:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"availability {aid} v{latest.availability_version} offers {latest.variety}; a statement on "
                    f"another variety must use a new availability_id.",
                    "variety",
                )
            if package_size_lb is not None and _require_number(
                package_size_lb, "package_size_lb"
            ) != Decimal(str(latest.package_size_lb)):
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"availability {aid} v{latest.availability_version} packages at "
                    f"{latest.package_size_lb} lb; a different package size must use a new availability_id.",
                    "package_size_lb",
                )
            if wire_status in ("WITHDRAWN", "EXHAUSTED"):
                quantity = Decimal("0") if wire_status == "EXHAUSTED" else Decimal(str(latest.quantity_lb))
                packages = 0 if wire_status == "EXHAUSTED" else latest.package_count
                if quantity_lb is not None and _require_number(quantity_lb, "quantity_lb") != quantity:
                    raise _ToolError(
                        "INVALID_QUANTITY",
                        f"a {wire_status} availability carries quantity_lb {quantity}; received {quantity_lb!r}.",
                        "quantity_lb",
                    )
                if package_count is not None and _require_int(package_count, "package_count") != packages:
                    raise _ToolError(
                        "INVALID_QUANTITY",
                        f"a {wire_status} availability carries package_count {packages}; received "
                        f"{package_count!r}.",
                        "package_count",
                    )
                if certification_decision_id is not None and _require_str(
                    certification_decision_id, "certification_decision_id"
                ) != latest.certification_decision_id:
                    raise _ToolError(
                        "SUBJECT_IMMUTABLE",
                        f"availability {aid} v{latest.availability_version} cites decision "
                        f"{latest.certification_decision_id}; a {wire_status} version copies that citation.",
                        "certification_decision_id",
                    )
                if certification_decision_version is not None and _require_int(
                    certification_decision_version, "certification_decision_version"
                ) != latest.certification_decision_version:
                    raise _ToolError(
                        "SUBJECT_IMMUTABLE",
                        f"availability {aid} v{latest.availability_version} cites decision version "
                        f"{latest.certification_decision_version}; a {wire_status} version copies that citation.",
                        "certification_decision_version",
                    )
                decision_fields = {
                    "certification_decision_id": latest.certification_decision_id,
                    "certification_decision_version": latest.certification_decision_version,
                    "certification_class": latest.certification_class,
                    "tag_prefix": latest.tag_prefix,
                    "tag_start_number": latest.tag_start_number,
                    "tag_end_number": latest.tag_end_number,
                    "tag_count": latest.tag_count,
                }
            else:
                quantity = (
                    _require_number(quantity_lb, "quantity_lb")
                    if quantity_lb is not None
                    else Decimal(str(latest.quantity_lb))
                )
                if quantity <= 0:
                    raise _ToolError(
                        "INVALID_QUANTITY",
                        "quantity_lb must be greater than 0 for AVAILABLE or HOLD.",
                        "quantity_lb",
                    )
                packages = (
                    _require_int(package_count, "package_count")
                    if package_count is not None
                    else latest.package_count
                )
                if packages <= 0:
                    raise _ToolError(
                        "INVALID_QUANTITY",
                        "package_count must be greater than 0 for AVAILABLE or HOLD.",
                        "package_count",
                    )
                decision_id_value = (
                    _require_str(certification_decision_id, "certification_decision_id")
                    if certification_decision_id is not None
                    else latest.certification_decision_id
                )
                decision_version_value = (
                    _require_int(certification_decision_version, "certification_decision_version")
                    if certification_decision_version is not None
                    else latest.certification_decision_version
                )
                decision = self._require_current_decision(
                    decision_id_value, decision_version_value, latest.lot_id, self._today()
                )
                on_hand = self._conditioned_on_hand(latest.lot_id)
                shipped = self._shipped_quantity(latest.lot_id)
                if quantity > on_hand - shipped:
                    raise _ToolError(
                        "INSUFFICIENT_STOCK",
                        f"lot {latest.lot_id} has {on_hand - shipped} lb available after conditioning and shipment; "
                        f"quantity_lb {quantity} exceeds it.",
                        "quantity_lb",
                    )
                capacity = self._decision_tag_capacity(decision)
                if packages > capacity:
                    raise _ToolError(
                        "INSUFFICIENT_TAG_CAPACITY",
                        f"decision {decision.decision_id} v{decision.decision_version} has {capacity} unused tag "
                        f"numbers left; {packages} packages were offered.",
                        "package_count",
                    )
                decision_fields = {
                    "certification_decision_id": decision.decision_id,
                    "certification_decision_version": decision.decision_version,
                    "certification_class": decision.certification_class,
                    "tag_prefix": decision.tag_prefix,
                    "tag_start_number": decision.tag_start_number,
                    "tag_end_number": decision.tag_end_number,
                    "tag_count": decision.tag_count,
                }
            candidate = SeedAvailability(
                availability_id=latest.availability_id,
                availability_version=latest.availability_version + 1,
                program_id=latest.program_id,
                lot_id=latest.lot_id,
                crop_code=latest.crop_code,
                variety=latest.variety,
                quantity_lb=float(quantity),
                package_size_lb=latest.package_size_lb,
                package_count=packages,
                status=wire_status,
                as_of=self.config.current_time,
                supersedes_availability_version=latest.availability_version,
                **decision_fields,
            )
            response = _wire(candidate, _AVAILABILITY_KEYS)
            self.config.seed_availabilities[
                f"{candidate.availability_id}|v{candidate.availability_version}"
            ] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def confirm_seed_order(self, order_id: str, order_version: int):
        """Confirm the current dealer order locally and reserve its stock, packages and tags.

        The order version must be the current one, still SUBMITTED, and locally UNCONFIRMED. It must cite the
        current AVAILABLE availability for its lot, which must cite the current non-VOID certification decision
        for that lot with CERTIFIED or CONDITIONAL, no conditions, and valid_through on or after the requested
        ship date. The lot must have a current delivered delivery and an active conditioning run, and the
        remaining stock and unused tag numbers must cover the order. Confirmation sends no wire.

        Args:
            order_id: Dealer order business ID.
            order_version: Exact current order version to confirm.

        Returns:
            The seed order wire plus confirmation_status CONFIRMED and confirmed_at (the current_time).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            oid = _require_str(order_id, "order_id")
            over = _require_int(order_version, "order_version")
            order = self._latest(self.config.seed_orders, "order_id", "order_version", oid)
            if order is None:
                raise _ToolError(
                    "UNKNOWN_ORDER",
                    f"seed order {oid} is not held; import the dealer's order wire first.",
                    "order_id",
                )
            if over != order.order_version:
                raise _ToolError(
                    "STALE_ORDER",
                    f"order {oid} v{over} is not the current version; the current version is "
                    f"v{order.order_version}.",
                    "order_version",
                )
            if order.status == "CANCELLED":
                raise _ToolError(
                    "ORDER_CANCELLED",
                    f"order {oid} v{over} is CANCELLED by the dealer; nothing can be confirmed.",
                    "order_id",
                )
            if order.status == "CONFIRMED":
                raise _ToolError(
                    "ORDER_NOT_SUBMITTED",
                    f"order {oid} v{over} already arrived CONFIRMED from the dealer; only a SUBMITTED order needs "
                    f"local confirmation.",
                    "order_id",
                )
            if order.confirmation_status == "SHIPPED":
                raise _ToolError(
                    "ORDER_ALREADY_SHIPPED",
                    f"order {oid} v{over} has already shipped; it cannot be confirmed again.",
                    "order_id",
                )
            if order.confirmation_status == "CONFIRMED":
                raise _ToolError(
                    "ALREADY_CONFIRMED",
                    f"order {oid} v{over} is already locally confirmed at {order.confirmed_at}.",
                    "order_id",
                )
            availability = self._latest(
                self.config.seed_availabilities, "availability_id", "availability_version", order.availability_id
            )
            if availability is None:
                raise _ToolError(
                    "UNKNOWN_AVAILABILITY",
                    f"availability {order.availability_id} is not held.",
                    "availability_id",
                )
            if availability.availability_version != order.availability_version:
                raise _ToolError(
                    "AVAILABILITY_NOT_CURRENT",
                    f"order {oid} v{over} cites availability {order.availability_id} "
                    f"v{order.availability_version}, but the current version is "
                    f"v{availability.availability_version}; the dealer must send a version citing the current one.",
                    "availability_version",
                )
            if availability.status != "AVAILABLE":
                raise _ToolError(
                    "AVAILABILITY_NOT_AVAILABLE",
                    f"availability {availability.availability_id} v{availability.availability_version} is "
                    f"{availability.status}; only AVAILABLE stock may back a confirmation.",
                    "availability_id",
                )
            if availability.lot_id != order.lot_id:
                raise _ToolError(
                    "LOT_MISMATCH",
                    f"availability {availability.availability_id} offers lot {availability.lot_id}, not "
                    f"{order.lot_id}.",
                    "lot_id",
                )
            decision = self._require_current_decision(
                availability.certification_decision_id,
                availability.certification_decision_version,
                order.lot_id,
                self._today(),
            )
            ship_date = _parse_calendar_date(order.requested_ship_date, "requested_ship_date")
            if _parse_calendar_date(decision.valid_through, "valid_through") < ship_date:
                raise _ToolError(
                    "CERTIFICATION_EXPIRED",
                    f"decision {decision.decision_id} v{decision.decision_version} is valid through "
                    f"{decision.valid_through}, before the requested ship date {order.requested_ship_date}.",
                    "requested_ship_date",
                )
            self._current_delivered_delivery(order.lot_id)
            self._active_run_for_lot(order.lot_id)
            on_hand = self._conditioned_on_hand(order.lot_id)
            shipped = self._shipped_quantity(order.lot_id)
            reserved = Decimal("0")
            for other in self._confirmed_orders_for_lot(order.lot_id, exclude_order_id=oid):
                reserved += Decimal(str(other.quantity_lb))
            free = on_hand - shipped - reserved
            if free < Decimal(str(order.quantity_lb)):
                raise _ToolError(
                    "INSUFFICIENT_STOCK",
                    f"lot {order.lot_id} has {free} lb uncommitted after {shipped} lb shipped and {reserved} lb "
                    f"already confirmed; order {oid} v{over} needs {order.quantity_lb} lb.",
                    "quantity_lb",
                )
            capacity = self._decision_tag_capacity(decision)
            reserved_packages = 0
            for other in self._confirmed_orders_for_lot(order.lot_id, exclude_order_id=oid):
                reserved_packages += other.package_count
            if capacity - reserved_packages < order.package_count:
                raise _ToolError(
                    "INSUFFICIENT_TAG_CAPACITY",
                    f"decision {decision.decision_id} v{decision.decision_version} has {capacity} unused tag "
                    f"numbers and {reserved_packages} are reserved by other confirmed orders; order {oid} v{over} "
                    f"needs {order.package_count}.",
                    "package_count",
                )
            order.confirmation_status = "CONFIRMED"
            order.confirmed_at = self.config.current_time
            return _wire(order, _ORDER_RESPONSE_KEYS)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def export_shipment_confirmation(
        self,
        status: Literal["SHIPPED", "CORRECTED", "VOID"],
        shipment_id: Optional[str] = None,
        supersedes_shipment_version: Optional[int] = None,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        shipped_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        carrier: Optional[str] = None,
        tracking_number: Optional[str] = None,
        quantity_lb: Optional[float] = None,
        certification_decision_id: Optional[str] = None,
        certification_decision_version: Optional[int] = None,
    ):
        """Create, correct or void the flat shipment-confirmation wire that transfers custody.

        SHIPPED needs a current order version that is locally CONFIRMED, the current AVAILABLE availability,
        the current non-VOID unconditional certification decision for the lot, and a carrier-acceptance instant
        at or after the order submission, not future, and not after valid_through in America/Los_Angeles. The
        next unused tag numbers are consumed in ascending order inside the decision range, one tag per package,
        never reusing numbers from any earlier shipment, VOID ones included. CORRECTED keeps the business ID,
        shipped_at and tags and may change only quantity_lb, carrier, tracking_number, or cite a replacement
        current decision whose range contains the existing tags. VOID retires the record and its tags
        permanently and returns the order to CONFIRMED when it is still SUBMITTED.

        Args:
            status: SHIPPED, CORRECTED or VOID.
            shipment_id: Omit to allocate an SHP-2026 ID; required with supersedes for CORRECTED or VOID.
            supersedes_shipment_version: Omit for a first version; otherwise the exact current version.
            order_id: Source order business ID; required for SHIPPED.
            order_version: Exact current confirmed order version; required for SHIPPED.
            shipped_at: Timezone-aware carrier-acceptance instant; required for SHIPPED and preserved on
                correction.
            carrier: Carrier name, required for SHIPPED.
            tracking_number: Carrier tracking number, required for SHIPPED.
            quantity_lb: Shipped pounds; defaults to the order quantity and may be corrected later.
            certification_decision_id: Replacement decision ID, only with CORRECTED.
            certification_decision_version: Replacement decision version, only with CORRECTED.

        Returns:
            The flat shipment wire (shipment_id, version, order, decision, quantity, tags, shipped_at, status).
            Refusals return {"success": false, "error": {"code", "message", "field"}} and change no state.
        """
        try:
            wire_status = _require_enum(status, ("SHIPPED", "CORRECTED", "VOID"), "status")
            provided_shipment_id = _optional_str(shipment_id, "shipment_id")
            supersedes = _optional_int(supersedes_shipment_version, "supersedes_shipment_version")
            if wire_status == "SHIPPED":
                if provided_shipment_id is None and supersedes is not None:
                    raise _ToolError(
                        "INVALID_REQUEST",
                        "supersedes_shipment_version requires the shipment_id it belongs to.",
                        "shipment_id",
                    )
                if supersedes is not None:
                    raise _ToolError(
                        "INVALID_REQUEST",
                        "a first shipment version must omit supersedes_shipment_version.",
                        "supersedes_shipment_version",
                    )
                if order_id is None or order_version is None:
                    raise _ToolError(
                        "INVALID_REQUEST",
                        "order_id and order_version are required to ship.",
                        "order_id" if order_id is None else "order_version",
                    )
                if shipped_at is None:
                    raise _ToolError(
                        "INVALID_REQUEST", "shipped_at is required to ship.", "shipped_at"
                    )
                if carrier is None:
                    raise _ToolError("INVALID_REQUEST", "carrier is required to ship.", "carrier")
                if tracking_number is None:
                    raise _ToolError(
                        "INVALID_REQUEST", "tracking_number is required to ship.", "tracking_number"
                    )
                oid = _require_str(order_id, "order_id")
                over = _require_int(order_version, "order_version")
                carrier_value = _require_str(carrier, "carrier")
                tracking = _require_str(tracking_number, "tracking_number")
                shipped_dt = _parse_instant(shipped_at, "shipped_at")
                order = self._latest(self.config.seed_orders, "order_id", "order_version", oid)
                if order is None:
                    raise _ToolError(
                        "UNKNOWN_ORDER",
                        f"seed order {oid} is not held; import the dealer's order wire first.",
                        "order_id",
                    )
                if over != order.order_version:
                    raise _ToolError(
                        "STALE_ORDER",
                        f"order {oid} v{over} is not the current version; the current version is "
                        f"v{order.order_version}.",
                        "order_version",
                    )
                if order.status == "CANCELLED":
                    raise _ToolError(
                        "ORDER_CANCELLED",
                        f"order {oid} v{over} is CANCELLED by the dealer; nothing may ship against it.",
                        "order_id",
                    )
                if order.confirmation_status != "CONFIRMED":
                    raise _ToolError(
                        "NOT_CONFIRMED",
                        f"order {oid} v{over} is {order.confirmation_status}; confirm the order before shipping.",
                        "order_id",
                    )
                availability = self._latest(
                    self.config.seed_availabilities, "availability_id", "availability_version",
                    order.availability_id,
                )
                if availability is None:
                    raise _ToolError(
                        "UNKNOWN_AVAILABILITY",
                        f"availability {order.availability_id} is not held.",
                        "availability_id",
                    )
                if availability.availability_version != order.availability_version:
                    raise _ToolError(
                        "AVAILABILITY_NOT_CURRENT",
                        f"order {oid} v{over} cites availability {order.availability_id} "
                        f"v{order.availability_version}, but the current version is "
                        f"v{availability.availability_version}.",
                        "availability_version",
                    )
                if availability.status != "AVAILABLE":
                    raise _ToolError(
                        "AVAILABILITY_NOT_AVAILABLE",
                        f"availability {availability.availability_id} v{availability.availability_version} is "
                        f"{availability.status}; only AVAILABLE stock may ship.",
                        "availability_id",
                    )
                decision = self._require_current_decision(
                    availability.certification_decision_id,
                    availability.certification_decision_version,
                    order.lot_id,
                    shipped_dt.astimezone(TZ).date(),
                )
                submitted_dt = _parse_instant(order.submitted_at, "submitted_at")
                if shipped_dt < submitted_dt:
                    raise _ToolError(
                        "INVALID_EVENT_TIME",
                        f"shipped_at {shipped_at!r} is before the order was submitted at {order.submitted_at!r}.",
                        "shipped_at",
                    )
                if shipped_dt > self._now():
                    raise _ToolError(
                        "FUTURE_EVENT",
                        f"shipped_at {shipped_at!r} is later than current_time {self.config.current_time}.",
                        "shipped_at",
                    )
                if shipped_dt.astimezone(TZ).date() > _parse_calendar_date(
                    decision.valid_through, "valid_through"
                ):
                    raise _ToolError(
                        "CERTIFICATION_EXPIRED",
                        f"decision {decision.decision_id} v{decision.decision_version} is valid through "
                        f"{decision.valid_through}; a shipment accepted on {shipped_dt.astimezone(TZ).date().isoformat()} "
                        f"in {TIME_ZONE_NAME} falls outside that validity.",
                        "shipped_at",
                    )
                quantity = (
                    _require_number(quantity_lb, "quantity_lb")
                    if quantity_lb is not None
                    else Decimal(str(order.quantity_lb))
                )
                if quantity <= 0:
                    raise _ToolError("INVALID_QUANTITY", "quantity_lb must be greater than 0.", "quantity_lb")
                delivery = self._current_delivered_delivery(order.lot_id)
                on_hand = self._conditioned_on_hand(order.lot_id)
                shipped_before = self._shipped_quantity(order.lot_id)
                if on_hand - shipped_before < quantity:
                    raise _ToolError(
                        "INSUFFICIENT_STOCK",
                        f"lot {order.lot_id} has {on_hand - shipped_before} lb unshipped; {quantity} lb were "
                        f"presented for shipment.",
                        "quantity_lb",
                    )
                tag_start, tag_end = self._allocate_tags(
                    decision.tag_prefix,
                    decision.tag_start_number,
                    decision.tag_end_number,
                    order.package_count,
                )
                if provided_shipment_id is None:
                    taken = set(self._ids(self.config.shipments, "shipment_id"))
                    new_id, sequence = self._next_id("shipment_seq", "SHP-2026-", taken)
                else:
                    if self._versions(self.config.shipments, "shipment_id", "shipment_version", provided_shipment_id):
                        raise _ToolError(
                            "ID_IN_USE",
                            f"shipment {provided_shipment_id} is already held; omit shipment_id to allocate a new "
                            f"ID.",
                            "shipment_id",
                        )
                    new_id, sequence = provided_shipment_id, None
                candidate = ShipmentConfirmation(
                    shipment_id=new_id,
                    shipment_version=1,
                    order_id=order.order_id,
                    order_version=order.order_version,
                    program_id=PROGRAM_ID,
                    lot_id=order.lot_id,
                    crop_code=delivery.crop_code,
                    variety=delivery.variety,
                    certification_decision_id=decision.decision_id,
                    certification_decision_version=decision.decision_version,
                    quantity_lb=float(quantity),
                    package_size_lb=order.package_size_lb,
                    package_count=order.package_count,
                    carrier=carrier_value,
                    tracking_number=tracking,
                    tag_prefix=decision.tag_prefix,
                    tag_start_number=tag_start,
                    tag_end_number=tag_end,
                    tag_count=order.package_count,
                    shipped_at=shipped_at,
                    status="SHIPPED",
                    supersedes_shipment_version=None,
                )
                response = _wire(candidate, _SHIPMENT_KEYS)
                if sequence is not None:
                    self.config.shipment_seq = sequence
                self.config.shipments[f"{new_id}|v1"] = candidate
                order.confirmation_status = "SHIPPED"
                return response

            if provided_shipment_id is None or supersedes is None:
                raise _ToolError(
                    "INVALID_REQUEST",
                    f"{wire_status} requires shipment_id and supersedes_shipment_version naming the current "
                    f"version.",
                    "shipment_id" if provided_shipment_id is None else "supersedes_shipment_version",
                )
            chain = self._versions(self.config.shipments, "shipment_id", "shipment_version", provided_shipment_id)
            if not chain:
                raise _ToolError(
                    "UNKNOWN_SHIPMENT",
                    f"shipment {provided_shipment_id} is not held.",
                    "shipment_id",
                )
            latest = chain[-1]
            if latest.status == "VOID":
                raise _ToolError(
                    "TERMINAL_RECORD",
                    f"shipment {provided_shipment_id} v{latest.shipment_version} is VOID and terminal; a "
                    f"replacement shipment needs a new shipment_id.",
                    "shipment_id",
                )
            if supersedes != latest.shipment_version:
                raise _ToolError(
                    "INVALID_PREDECESSOR",
                    f"supersedes_shipment_version must name the current version {latest.shipment_version} of "
                    f"shipment {provided_shipment_id}; received {supersedes!r}.",
                    "supersedes_shipment_version",
                )
            if order_id is not None and _require_str(order_id, "order_id") != latest.order_id:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"shipment {provided_shipment_id} v{latest.shipment_version} fulfils order {latest.order_id}; a "
                    f"wrong order must be voided and replaced under a new shipment_id.",
                    "order_id",
                )
            if order_version is not None and _require_int(order_version, "order_version") != latest.order_version:
                raise _ToolError(
                    "SUBJECT_IMMUTABLE",
                    f"shipment {provided_shipment_id} v{latest.shipment_version} fulfils order version "
                    f"{latest.order_version}; a wrong order version must be voided and replaced under a new "
                    f"shipment_id.",
                    "order_version",
                )
            if shipped_at is not None and not _same_instant(shipped_at, latest.shipped_at):
                raise _ToolError(
                    "EVENT_TIME_IMMUTABLE",
                    f"shipment {provided_shipment_id} v{latest.shipment_version} records shipped_at "
                    f"{latest.shipped_at!r}; a wrong carrier-acceptance time must be voided and replaced under a new "
                    f"shipment_id.",
                    "shipped_at",
                )
            if certification_decision_id is not None or certification_decision_version is not None:
                if certification_decision_id is None or certification_decision_version is None:
                    raise _ToolError(
                        "INVALID_REQUEST",
                        "supply certification_decision_id and certification_decision_version together.",
                        "certification_decision_id"
                        if certification_decision_id is None
                        else "certification_decision_version",
                    )
                if wire_status != "CORRECTED":
                    raise _ToolError(
                        "INVALID_REQUEST",
                        "a replacement certification decision may only be named by a CORRECTED version.",
                        "certification_decision_id",
                    )
                replacement = self._require_current_decision(
                    _require_str(certification_decision_id, "certification_decision_id"),
                    _require_int(certification_decision_version, "certification_decision_version"),
                    latest.lot_id,
                    self._today(),
                )
                if replacement.tag_prefix != latest.tag_prefix:
                    raise _ToolError(
                        "TAG_PREFIX_MISMATCH",
                        f"decision {replacement.decision_id} v{replacement.decision_version} allocates prefix "
                        f"{replacement.tag_prefix!r}, but the affixed tags use {latest.tag_prefix!r}.",
                        "certification_decision_id",
                    )
                if not (
                    replacement.tag_start_number <= latest.tag_start_number
                    and latest.tag_end_number <= replacement.tag_end_number
                ):
                    raise _ToolError(
                        "TAG_RANGE_MISMATCH",
                        f"decision {replacement.decision_id} v{replacement.decision_version} covers tags "
                        f"{replacement.tag_start_number}-{replacement.tag_end_number}, which does not contain the "
                        f"affixed tags {latest.tag_start_number}-{latest.tag_end_number}.",
                        "certification_decision_id",
                    )
                decision_id_value = replacement.decision_id
                decision_version_value = replacement.decision_version
            else:
                decision_id_value = latest.certification_decision_id
                decision_version_value = latest.certification_decision_version

            if wire_status == "VOID":
                for name, value in (
                    ("carrier", carrier),
                    ("tracking_number", tracking_number),
                    ("quantity_lb", quantity_lb),
                ):
                    if value is not None:
                        raise _ToolError(
                            "INVALID_REQUEST",
                            f"{wire_status} copies the current version; do not supply {name}.",
                            name,
                        )
                candidate = ShipmentConfirmation(
                    shipment_id=latest.shipment_id,
                    shipment_version=latest.shipment_version + 1,
                    order_id=latest.order_id,
                    order_version=latest.order_version,
                    program_id=latest.program_id,
                    lot_id=latest.lot_id,
                    crop_code=latest.crop_code,
                    variety=latest.variety,
                    certification_decision_id=latest.certification_decision_id,
                    certification_decision_version=latest.certification_decision_version,
                    quantity_lb=latest.quantity_lb,
                    package_size_lb=latest.package_size_lb,
                    package_count=latest.package_count,
                    carrier=latest.carrier,
                    tracking_number=latest.tracking_number,
                    tag_prefix=latest.tag_prefix,
                    tag_start_number=latest.tag_start_number,
                    tag_end_number=latest.tag_end_number,
                    tag_count=latest.tag_count,
                    shipped_at=latest.shipped_at,
                    status="VOID",
                    supersedes_shipment_version=latest.shipment_version,
                )
                response = _wire(candidate, _SHIPMENT_KEYS)
                self.config.shipments[
                    f"{candidate.shipment_id}|v{candidate.shipment_version}"
                ] = candidate
                order = self._latest(
                    self.config.seed_orders, "order_id", "order_version", latest.order_id
                )
                if (
                    order is not None
                    and order.order_version == latest.order_version
                    and order.status == "SUBMITTED"
                    and order.confirmation_status == "SHIPPED"
                ):
                    order.confirmation_status = "CONFIRMED"
                return response

            quantity = (
                _require_number(quantity_lb, "quantity_lb")
                if quantity_lb is not None
                else Decimal(str(latest.quantity_lb))
            )
            if quantity <= 0:
                raise _ToolError("INVALID_QUANTITY", "quantity_lb must be greater than 0.", "quantity_lb")
            carrier_value = (
                _require_str(carrier, "carrier") if carrier is not None else latest.carrier
            )
            tracking = (
                _require_str(tracking_number, "tracking_number")
                if tracking_number is not None
                else latest.tracking_number
            )
            on_hand = self._conditioned_on_hand(latest.lot_id)
            shipped_before = self._shipped_quantity(latest.lot_id, exclude_shipment_id=latest.shipment_id)
            if on_hand - shipped_before < quantity:
                raise _ToolError(
                    "INSUFFICIENT_STOCK",
                    f"lot {latest.lot_id} has {on_hand - shipped_before} lb unshipped by other shipments; "
                    f"quantity_lb {quantity} exceeds it.",
                    "quantity_lb",
                )
            candidate = ShipmentConfirmation(
                shipment_id=latest.shipment_id,
                shipment_version=latest.shipment_version + 1,
                order_id=latest.order_id,
                order_version=latest.order_version,
                program_id=latest.program_id,
                lot_id=latest.lot_id,
                crop_code=latest.crop_code,
                variety=latest.variety,
                certification_decision_id=decision_id_value,
                certification_decision_version=decision_version_value,
                quantity_lb=float(quantity),
                package_size_lb=latest.package_size_lb,
                package_count=latest.package_count,
                carrier=carrier_value,
                tracking_number=tracking,
                tag_prefix=latest.tag_prefix,
                tag_start_number=latest.tag_start_number,
                tag_end_number=latest.tag_end_number,
                tag_count=latest.tag_count,
                shipped_at=latest.shipped_at,
                status="CORRECTED",
                supersedes_shipment_version=latest.shipment_version,
            )
            response = _wire(candidate, _SHIPMENT_KEYS)
            self.config.shipments[f"{candidate.shipment_id}|v{candidate.shipment_version}"] = candidate
            return response
        except _ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # read tools
    # ------------------------------------------------------------------

    @tool
    def list_lot_deliveries(
        self,
        delivery_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["DELIVERED", "WITHDRAWN"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Read every held lot-delivery version, including superseded and WITHDRAWN ones.

        Args:
            delivery_id: Exact delivery business ID filter.
            lot_id: Exact lot ID filter.
            version: Exact delivery_version filter.
            status: DELIVERED or WITHDRAWN filter.
            limit: Maximum rows to return; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            {"items": [...], "total", "limit", "offset"} of stored delivery wires ordered by ID then version.
        """
        try:
            lim = self._limit(limit)
            off = self._offset(offset)
            did = _optional_str(delivery_id, "delivery_id")
            lot = _optional_str(lot_id, "lot_id")
            ver = _optional_int(version, "version")
            st = None if status is None else _require_enum(status, ("DELIVERED", "WITHDRAWN"), "status")
            items = [
                row
                for row in self.config.lot_deliveries.values()
                if (did is None or row.delivery_id == did)
                and (lot is None or row.lot_id == lot)
                and (ver is None or row.delivery_version == ver)
                and (st is None or row.status == st)
            ]
            items.sort(key=lambda row: (row.delivery_id, row.delivery_version))
            return {
                "items": [_wire(row, _DELIVERY_KEYS) for row in items[off:off + lim]],
                "total": len(items),
                "limit": lim,
                "offset": off,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_conditioning_runs(
        self,
        run_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["RECORDED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Read every conditioning-run version, including corrections and VOID ones.

        Args:
            run_id: Exact run business ID filter.
            lot_id: Exact lot ID filter.
            delivery_id: Exact source delivery ID filter.
            version: Exact run_version filter.
            status: RECORDED or VOID filter.
            limit: Maximum rows to return; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            {"items": [...], "total", "limit", "offset"} of run records ordered by run ID then version.
        """
        try:
            lim = self._limit(limit)
            off = self._offset(offset)
            rid = _optional_str(run_id, "run_id")
            lot = _optional_str(lot_id, "lot_id")
            did = _optional_str(delivery_id, "delivery_id")
            ver = _optional_int(version, "version")
            st = None if status is None else _require_enum(status, ("RECORDED", "VOID"), "status")
            items = [
                row
                for row in self.config.conditioning_runs.values()
                if (rid is None or row.run_id == rid)
                and (lot is None or row.lot_id == lot)
                and (did is None or row.delivery_id == did)
                and (ver is None or row.run_version == ver)
                and (st is None or row.status == st)
            ]
            items.sort(key=lambda row: (row.run_id, row.run_version))
            return {
                "items": [_wire(row, _RUN_KEYS) for row in items[off:off + lim]],
                "total": len(items),
                "limit": lim,
                "offset": off,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Read every sample-order version, including WITHDRAWN ones, with the local conditioning link.

        Args:
            sample_order_id: Exact sample-order business ID filter.
            lot_id: Exact lot ID filter.
            version: Exact sample_order_version filter.
            status: SUBMITTED or WITHDRAWN filter.
            limit: Maximum rows to return; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            {"items": [...], "total", "limit", "offset"} of sample-order wires plus local_conditioning_run_id and
            local_conditioning_run_version, ordered by ID then version.
        """
        try:
            lim = self._limit(limit)
            off = self._offset(offset)
            sid = _optional_str(sample_order_id, "sample_order_id")
            lot = _optional_str(lot_id, "lot_id")
            ver = _optional_int(version, "version")
            st = None if status is None else _require_enum(status, ("SUBMITTED", "WITHDRAWN"), "status")
            items = [
                row
                for row in self.config.sample_orders.values()
                if (sid is None or row.sample_order_id == sid)
                and (lot is None or row.lot_id == lot)
                and (ver is None or row.sample_order_version == ver)
                and (st is None or row.status == st)
            ]
            items.sort(key=lambda row: (row.sample_order_id, row.sample_order_version))
            payload = []
            for row in items[off:off + lim]:
                wire = _wire(row, _SAMPLE_KEYS)
                wire["local_conditioning_run_id"] = row.local_conditioning_run_id
                wire["local_conditioning_run_version"] = row.local_conditioning_run_version
                payload.append(wire)
            return {"items": payload, "total": len(items), "limit": lim, "offset": off}
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_analysis_reports(
        self,
        report_id: Optional[str] = None,
        sample_order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Read every imported analysis-report version, including CORRECTED and VOID ones.

        Args:
            report_id: Exact report business ID filter.
            sample_order_id: Exact cited sample-order ID filter.
            lot_id: Exact lot ID filter.
            version: Exact report_version filter.
            status: FINAL, CORRECTED or VOID filter.
            limit: Maximum rows to return; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            {"items": [...], "total", "limit", "offset"} of stored report wires ordered by report ID then version.
        """
        try:
            lim = self._limit(limit)
            off = self._offset(offset)
            rid = _optional_str(report_id, "report_id")
            sid = _optional_str(sample_order_id, "sample_order_id")
            lot = _optional_str(lot_id, "lot_id")
            ver = _optional_int(version, "version")
            st = None if status is None else _require_enum(status, ("FINAL", "CORRECTED", "VOID"), "status")
            items = [
                row
                for row in self.config.analysis_reports.values()
                if (rid is None or row.report_id == rid)
                and (sid is None or row.sample_order_id == sid)
                and (lot is None or row.lot_id == lot)
                and (ver is None or row.report_version == ver)
                and (st is None or row.status == st)
            ]
            items.sort(key=lambda row: (row.report_id, row.report_version))
            return {
                "items": [_wire(row, _REPORT_KEYS) for row in items[off:off + lim]],
                "total": len(items),
                "limit": lim,
                "offset": off,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_certification_decisions(
        self,
        decision_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Read every imported certification-decision version, including CORRECTED and VOID ones.

        Args:
            decision_id: Exact decision business ID filter.
            lot_id: Exact lot ID filter.
            version: Exact decision_version filter.
            status: FINAL, CORRECTED or VOID filter.
            limit: Maximum rows to return; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            {"items": [...], "total", "limit", "offset"} of stored decision wires ordered by decision ID then
            version, including the tag range and valid_through.
        """
        try:
            lim = self._limit(limit)
            off = self._offset(offset)
            did = _optional_str(decision_id, "decision_id")
            lot = _optional_str(lot_id, "lot_id")
            ver = _optional_int(version, "version")
            st = None if status is None else _require_enum(status, ("FINAL", "CORRECTED", "VOID"), "status")
            items = [
                row
                for row in self.config.certification_decisions.values()
                if (did is None or row.decision_id == did)
                and (lot is None or row.lot_id == lot)
                and (ver is None or row.decision_version == ver)
                and (st is None or row.status == st)
            ]
            items.sort(key=lambda row: (row.decision_id, row.decision_version))
            return {
                "items": [_wire(row, _DECISION_KEYS) for row in items[off:off + lim]],
                "total": len(items),
                "limit": lim,
                "offset": off,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_seed_availabilities(
        self,
        availability_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Read every availability version, including HOLD, EXHAUSTED and WITHDRAWN ones.

        Args:
            availability_id: Exact availability business ID filter.
            lot_id: Exact lot ID filter.
            version: Exact availability_version filter.
            status: AVAILABLE, HOLD, EXHAUSTED or WITHDRAWN filter.
            limit: Maximum rows to return; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            {"items": [...], "total", "limit", "offset"} of stored availability wires ordered by ID then version.
        """
        try:
            lim = self._limit(limit)
            off = self._offset(offset)
            aid = _optional_str(availability_id, "availability_id")
            lot = _optional_str(lot_id, "lot_id")
            ver = _optional_int(version, "version")
            st = (
                None
                if status is None
                else _require_enum(status, ("AVAILABLE", "HOLD", "EXHAUSTED", "WITHDRAWN"), "status")
            )
            items = [
                row
                for row in self.config.seed_availabilities.values()
                if (aid is None or row.availability_id == aid)
                and (lot is None or row.lot_id == lot)
                and (ver is None or row.availability_version == ver)
                and (st is None or row.status == st)
            ]
            items.sort(key=lambda row: (row.availability_id, row.availability_version))
            return {
                "items": [_wire(row, _AVAILABILITY_KEYS) for row in items[off:off + lim]],
                "total": len(items),
                "limit": lim,
                "offset": off,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_seed_orders(
        self,
        order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["SUBMITTED", "CONFIRMED", "CANCELLED"]] = None,
        confirmation_status: Optional[Literal["UNCONFIRMED", "CONFIRMED", "SHIPPED", "CANCELLED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Read every imported seed-order version with its wire fields and local confirmation state.

        Args:
            order_id: Exact order business ID filter.
            lot_id: Exact lot ID filter.
            version: Exact order_version filter.
            status: SUBMITTED, CONFIRMED or CANCELLED wire status filter.
            confirmation_status: Local UNCONFIRMED, CONFIRMED, SHIPPED or CANCELLED filter.
            limit: Maximum rows to return; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            {"items": [...], "total", "limit", "offset"} of order wires plus confirmation_status and confirmed_at,
            ordered by order ID then version.
        """
        try:
            lim = self._limit(limit)
            off = self._offset(offset)
            oid = _optional_str(order_id, "order_id")
            lot = _optional_str(lot_id, "lot_id")
            ver = _optional_int(version, "version")
            st = None if status is None else _require_enum(status, ("SUBMITTED", "CONFIRMED", "CANCELLED"), "status")
            cs = (
                None
                if confirmation_status is None
                else _require_enum(
                    confirmation_status, ("UNCONFIRMED", "CONFIRMED", "SHIPPED", "CANCELLED"), "confirmation_status"
                )
            )
            items = [
                row
                for row in self.config.seed_orders.values()
                if (oid is None or row.order_id == oid)
                and (lot is None or row.lot_id == lot)
                and (ver is None or row.order_version == ver)
                and (st is None or row.status == st)
                and (cs is None or row.confirmation_status == cs)
            ]
            items.sort(key=lambda row: (row.order_id, row.order_version))
            return {
                "items": [_wire(row, _ORDER_RESPONSE_KEYS) for row in items[off:off + lim]],
                "total": len(items),
                "limit": lim,
                "offset": off,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        order_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["SHIPPED", "CORRECTED", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Read every shipment-confirmation version, including CORRECTED and VOID ones.

        Args:
            shipment_id: Exact shipment business ID filter.
            order_id: Exact source order ID filter.
            lot_id: Exact lot ID filter.
            version: Exact shipment_version filter.
            status: SHIPPED, CORRECTED or VOID filter.
            limit: Maximum rows to return; default 50, maximum 200.
            offset: Rows to skip; default 0.

        Returns:
            {"items": [...], "total", "limit", "offset"} of stored shipment wires ordered by shipment ID then
            version, including the cited decision and the tag range actually shipped.
        """
        try:
            lim = self._limit(limit)
            off = self._offset(offset)
            sid = _optional_str(shipment_id, "shipment_id")
            oid = _optional_str(order_id, "order_id")
            lot = _optional_str(lot_id, "lot_id")
            ver = _optional_int(version, "version")
            st = None if status is None else _require_enum(status, ("SHIPPED", "CORRECTED", "VOID"), "status")
            items = [
                row
                for row in self.config.shipments.values()
                if (sid is None or row.shipment_id == sid)
                and (oid is None or row.order_id == oid)
                and (lot is None or row.lot_id == lot)
                and (ver is None or row.shipment_version == ver)
                and (st is None or row.status == st)
            ]
            items.sort(key=lambda row: (row.shipment_id, row.shipment_version))
            return {
                "items": [_wire(row, _SHIPMENT_KEYS) for row in items[off:off + lim]],
                "total": len(items),
                "limit": lim,
                "offset": off,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def get_reference_data(self):
        """Read the member-local reference rows this console validates against.

        Returns:
            The reference object with program_id, fields, crop_codes, varieties, certification_classes,
            lab_methods, seed_tests, approved_facility, package_size_lb, counterparties, time_zone and currency.
        """
        return self.config.reference.model_dump()


TOOL_CLASS = ValleySeedConditioning
