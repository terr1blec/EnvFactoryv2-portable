"""SkagitGrowersCoop: field production manager console for the 2026 Skagit Valley spinach-seed program."""

import math
import re
from datetime import date, datetime
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field as PField, field_validator, model_validator

from src.utils.decorator import tool

PROGRAM_ID = "SKAGIT-SEED-2026"
LOCAL_TZ = ZoneInfo("America/Los_Angeles")
INSPECTION_WINDOW_START = date(2026, 6, 1)
INSPECTION_WINDOW_END = date(2026, 7, 31)
CROP_CODES = ("SPINACH", "BEET", "CABBAGE")
CERTIFICATION_CLASSES = ("CERTIFIED", "BREEDER", "FOUNDATION", "REGISTERED")

DateTimeStr = Annotated[str, PField(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, PField(json_schema_extra={"format": "date"})]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------- #
# refusal + argument validation helpers
# --------------------------------------------------------------------------- #
class ToolRefusal(Exception):
    """Raised inside a tool when the request cannot be accepted; leaves state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timezone offset required")
    return parsed


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise ToolRefusal("invalid_string", field + " must be a non-empty string.", field)
    return value


def _require_name(value, field: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise ToolRefusal("invalid_string", field + " must be a non-empty string.", field)
    return value


def _require_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolRefusal("invalid_number", field + " must be a JSON number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise ToolRefusal("invalid_number", field + " must be a finite JSON number.", field)
    return number


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolRefusal("invalid_integer", field + " must be a JSON integer.", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise ToolRefusal("invalid_boolean", field + " must be a JSON boolean.", field)
    return value


def _require_optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolRefusal("invalid_string", field + " must be a string or null.", field)
    return value


def _require_optional_int(value, field: str) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field)


def _require_choice(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ToolRefusal(
            "invalid_value", field + " must be one of " + ", ".join(allowed) + ".", field
        )
    return value


def _require_date_text(value, field: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ToolRefusal(
            "invalid_date", field + " must be a calendar date in YYYY-MM-DD format.", field
        )
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ToolRefusal("invalid_date", field + " is not a real calendar date.", field)
    return value


def _require_instant_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise ToolRefusal(
            "invalid_datetime", field + " must be a timezone-aware ISO 8601 instant string.", field
        )
    try:
        _parse_instant(value)
    except ValueError:
        raise ToolRefusal(
            "invalid_datetime", field + " must be a timezone-aware ISO 8601 instant.", field
        )
    return value


def _validate_date_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError(field + " must be a calendar date in YYYY-MM-DD format.")
    date.fromisoformat(value)
    return value


def _validate_instant_text(value: str, field: str) -> str:
    try:
        _parse_instant(value)
    except ValueError:
        raise ValueError(field + " must be a timezone-aware ISO 8601 instant.")
    return value


def _request_key(request_id: str, request_version: int) -> str:
    return str(request_id) + "#" + str(request_version)


def _result_key(inspection_id: str, result_version: int) -> str:
    return str(inspection_id) + "#" + str(result_version)


def _delivery_key(delivery_id: str, delivery_version: int) -> str:
    return str(delivery_id) + "#" + str(delivery_version)


def _decision_key(decision_id: str, decision_version: int) -> str:
    return str(decision_id) + "#" + str(decision_version)


def _allocate(prefix: str, counter: int, width: int, taken) -> Tuple[str, int]:
    """Return the next free ``prefix`` + zero-padded number and the last issued sequence."""
    seq = counter if isinstance(counter, int) else 0
    for existing in taken:
        if isinstance(existing, str) and existing.startswith(prefix):
            suffix = existing[len(prefix):]
            if suffix.isdigit():
                seq = max(seq, int(suffix))
    taken_set = set(taken)
    while True:
        seq += 1
        candidate = prefix + str(seq).zfill(width)
        if candidate not in taken_set:
            return candidate, seq


# --------------------------------------------------------------------------- #
# database schema
# --------------------------------------------------------------------------- #
class MemberFarm(BaseModel):
    farm_id: str
    name: str


class Field(BaseModel):
    field_id: str
    program_id: str = PROGRAM_ID
    member_farm_id: str
    name: str
    acreage: float = PField(gt=0, description="Field acreage in acres as a JSON number.")


class Planting(BaseModel):
    planting_id: str
    field_id: str
    program_id: str = PROGRAM_ID
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"]
    variety: str
    acres_planted: float = PField(gt=0, description="Planted acres as a JSON number.")
    planting_date: str

    @field_validator("planting_date")
    @classmethod
    def _check_planting_date(cls, value: str) -> str:
        return _validate_date_text(value, "planting_date")


class FieldInspectionRequest(BaseModel):
    draft_id: Optional[str] = None
    request_id: Optional[str] = None
    request_version: Optional[int] = None
    program_id: str = PROGRAM_ID
    field_id: str
    planting_id: str
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"]
    variety: str
    acreage: float = PField(gt=0)
    planting_date: str
    requested_inspection_date: str
    isolation_declaration: bool
    status: Literal["DRAFT", "SUBMITTED", "WITHDRAWN"]
    submitted_at: Optional[str] = None
    supersedes_request_version: Optional[int] = None

    @field_validator("planting_date", "requested_inspection_date")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_date_text(value, "date")

    @field_validator("submitted_at")
    @classmethod
    def _check_submitted_at(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _validate_instant_text(value, "submitted_at")

    @model_validator(mode="after")
    def _check_shape(self):
        if self.status == "DRAFT":
            if self.draft_id is None:
                raise ValueError("a DRAFT row requires draft_id.")
            if (
                self.request_id is not None
                or self.request_version is not None
                or self.submitted_at is not None
                or self.supersedes_request_version is not None
            ):
                raise ValueError(
                    "a DRAFT row carries no request_id, request_version, submitted_at "
                    "or supersedes_request_version."
                )
            return self
        if self.draft_id is not None:
            raise ValueError("a sent request version must not carry draft_id.")
        if self.request_id is None or self.request_version is None or self.submitted_at is None:
            raise ValueError(
                "a sent request version requires request_id, request_version and submitted_at."
            )
        if self.request_version < 1:
            raise ValueError("request_version must be at least 1.")
        if self.request_version == 1:
            if self.supersedes_request_version is not None:
                raise ValueError("supersedes_request_version is null only on the first version.")
        elif self.supersedes_request_version != self.request_version - 1:
            raise ValueError(
                "supersedes_request_version must name the exact predecessor version."
            )
        return self


class FieldInspectionResult(BaseModel):
    inspection_id: str
    result_version: int
    request_id: str
    request_version: int
    program_id: str = PROGRAM_ID
    field_id: str
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"]
    variety: str
    result: Literal["PASS", "CONDITIONAL", "FAIL"]
    inspected_on: str
    inspector_id: str
    conditions: Optional[str] = None
    status: Literal["FINAL", "CORRECTED", "VOID"]
    issued_at: str
    supersedes_result_version: Optional[int] = None

    @field_validator("inspected_on")
    @classmethod
    def _check_inspected_on(cls, value: str) -> str:
        return _validate_date_text(value, "inspected_on")

    @field_validator("issued_at")
    @classmethod
    def _check_issued_at(cls, value: str) -> str:
        return _validate_instant_text(value, "issued_at")

    @model_validator(mode="after")
    def _check_chain(self):
        if self.result_version < 1:
            raise ValueError("result_version must be at least 1.")
        if self.result_version == 1:
            if self.supersedes_result_version is not None:
                raise ValueError("supersedes_result_version is null only on the first version.")
            if self.status != "FINAL":
                raise ValueError("the first version of an inspection result must be FINAL.")
        else:
            if self.supersedes_result_version != self.result_version - 1:
                raise ValueError(
                    "supersedes_result_version must name the exact predecessor version."
                )
            if self.status not in ("CORRECTED", "VOID"):
                raise ValueError("a later inspection result version must be CORRECTED or VOID.")
        return self


class HarvestLot(BaseModel):
    lot_id: str
    field_id: str
    planting_id: str
    program_id: str = PROGRAM_ID
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"]
    variety: str
    harvest_date: str
    gross_weight_lb: float = PField(gt=0)
    moisture_percent: float = PField(ge=0, le=100)
    field_inspection_result_id: str
    field_inspection_result_version: int
    status: Literal["ACTIVE", "VOID"] = "ACTIVE"

    @field_validator("harvest_date")
    @classmethod
    def _check_harvest_date(cls, value: str) -> str:
        return _validate_date_text(value, "harvest_date")


class LotDelivery(BaseModel):
    draft_id: Optional[str] = None
    delivery_id: Optional[str] = None
    delivery_version: Optional[int] = None
    program_id: str = PROGRAM_ID
    field_id: Optional[str] = None
    lot_id: str
    crop_code: Optional[Literal["SPINACH", "BEET", "CABBAGE"]] = None
    variety: Optional[str] = None
    gross_weight_lb: Optional[float] = PField(default=None, gt=0)
    moisture_percent: Optional[float] = PField(default=None, ge=0, le=100)
    field_inspection_result_id: Optional[str] = None
    field_inspection_result_version: Optional[int] = None
    delivered_at: str
    status: Literal["DRAFT", "DELIVERED", "WITHDRAWN"]
    supersedes_delivery_version: Optional[int] = None

    @field_validator("delivered_at")
    @classmethod
    def _check_delivered_at(cls, value: str) -> str:
        return _validate_instant_text(value, "delivered_at")

    @model_validator(mode="after")
    def _check_shape(self):
        if self.status == "DRAFT":
            if self.draft_id is None:
                raise ValueError("a DRAFT row requires draft_id.")
            if (
                self.delivery_id is not None
                or self.delivery_version is not None
                or self.supersedes_delivery_version is not None
            ):
                raise ValueError(
                    "a DRAFT row carries no delivery_id, delivery_version or "
                    "supersedes_delivery_version."
                )
            return self
        if self.draft_id is not None:
            raise ValueError("a sent delivery version must not carry draft_id.")
        if self.delivery_id is None or self.delivery_version is None:
            raise ValueError("a sent delivery version requires delivery_id and delivery_version.")
        required = (
            self.field_id,
            self.crop_code,
            self.variety,
            self.gross_weight_lb,
            self.moisture_percent,
            self.field_inspection_result_id,
            self.field_inspection_result_version,
        )
        if any(value is None for value in required):
            raise ValueError(
                "a sent delivery version requires field_id, crop_code, variety, "
                "gross_weight_lb, moisture_percent and the inspection reference."
            )
        if self.delivery_version < 1:
            raise ValueError("delivery_version must be at least 1.")
        if self.delivery_version == 1:
            if self.supersedes_delivery_version is not None:
                raise ValueError("supersedes_delivery_version is null only on the first version.")
        elif self.supersedes_delivery_version != self.delivery_version - 1:
            raise ValueError(
                "supersedes_delivery_version must name the exact predecessor version."
            )
        return self


class CertificationDecision(BaseModel):
    decision_id: str
    decision_version: int
    program_id: str = PROGRAM_ID
    lot_id: str
    field_id: str
    crop_code: Literal["SPINACH", "BEET", "CABBAGE"]
    variety: str
    certification_class: Literal["CERTIFIED", "BREEDER", "FOUNDATION", "REGISTERED"]
    decision: Literal["CERTIFIED", "CONDITIONAL", "REJECTED", "WITHDRAWN"]
    analysis_report_id: str
    analysis_report_version: int
    field_inspection_result_id: str
    field_inspection_result_version: int
    tag_prefix: str
    tag_start_number: int
    tag_end_number: int
    tag_count: int
    valid_through: str
    conditions: Optional[str] = None
    decided_at: str
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_decision_version: Optional[int] = None

    @field_validator("valid_through")
    @classmethod
    def _check_valid_through(cls, value: str) -> str:
        return _validate_date_text(value, "valid_through")

    @field_validator("decided_at")
    @classmethod
    def _check_decided_at(cls, value: str) -> str:
        return _validate_instant_text(value, "decided_at")

    @model_validator(mode="after")
    def _check_chain(self):
        if self.decision_version < 1:
            raise ValueError("decision_version must be at least 1.")
        if self.decision_version == 1:
            if self.supersedes_decision_version is not None:
                raise ValueError("supersedes_decision_version is null only on the first version.")
            if self.status != "FINAL":
                raise ValueError("the first version of a certification decision must be FINAL.")
        else:
            if self.supersedes_decision_version != self.decision_version - 1:
                raise ValueError(
                    "supersedes_decision_version must name the exact predecessor version."
                )
            if self.status not in ("CORRECTED", "VOID"):
                raise ValueError("a later decision version must be CORRECTED or VOID.")
        return self


# --------------------------------------------------------------------------- #
# opening world
# --------------------------------------------------------------------------- #
def _opening_farms() -> Dict[str, MemberFarm]:
    return {"FARM-SGC": MemberFarm(farm_id="FARM-SGC", name="Skagit Growers Cooperative")}


def _opening_fields() -> Dict[str, Field]:
    return {
        "FLD-SK-0142": Field(
            field_id="FLD-SK-0142",
            member_farm_id="FARM-SGC",
            name="Riverbend Spinach Block 7",
            acreage=12.5,
        )
    }


def _opening_plantings() -> Dict[str, Planting]:
    return {
        "PLT-2026-0142": Planting(
            planting_id="PLT-2026-0142",
            field_id="FLD-SK-0142",
            crop_code="SPINACH",
            variety="Olympia",
            acres_planted=12.5,
            planting_date="2025-09-12",
        )
    }


def _opening_requests() -> Dict[str, FieldInspectionRequest]:
    row = FieldInspectionRequest(
        request_id="FIR-2026-0042",
        request_version=1,
        field_id="FLD-SK-0142",
        planting_id="PLT-2026-0142",
        crop_code="SPINACH",
        variety="Olympia",
        acreage=12.5,
        planting_date="2025-09-12",
        requested_inspection_date="2026-07-06",
        isolation_declaration=True,
        status="SUBMITTED",
        submitted_at="2026-06-29T15:00:00+00:00",
        supersedes_request_version=None,
    )
    return {_request_key("FIR-2026-0042", 1): row}


class MainModel(BaseModel):
    current_time: str = "2026-07-01T15:00:00+00:00"
    farms: Dict[str, MemberFarm] = PField(default_factory=_opening_farms)
    fields: Dict[str, Field] = PField(default_factory=_opening_fields)
    plantings: Dict[str, Planting] = PField(default_factory=_opening_plantings)
    request_drafts: Dict[str, FieldInspectionRequest] = PField(default_factory=dict)
    requests: Dict[str, FieldInspectionRequest] = PField(default_factory=_opening_requests)
    inspection_results: Dict[str, FieldInspectionResult] = PField(default_factory=dict)
    harvest_lots: Dict[str, HarvestLot] = PField(default_factory=dict)
    delivery_drafts: Dict[str, LotDelivery] = PField(default_factory=dict)
    deliveries: Dict[str, LotDelivery] = PField(default_factory=dict)
    certification_decisions: Dict[str, CertificationDecision] = PField(default_factory=dict)
    field_seq: int = 142
    planting_seq: int = 142
    lot_seq: int = 0
    request_seq: int = 42
    delivery_seq: int = 0
    request_draft_seq: int = 0
    delivery_draft_seq: int = 0


# --------------------------------------------------------------------------- #
# public wire serializers (exact agreed keys, nothing local)
# --------------------------------------------------------------------------- #
def _request_wire(row: FieldInspectionRequest) -> dict:
    return {
        "request_id": row.request_id,
        "request_version": row.request_version,
        "program_id": row.program_id,
        "field_id": row.field_id,
        "crop_code": row.crop_code,
        "variety": row.variety,
        "acreage": row.acreage,
        "planting_date": row.planting_date,
        "requested_inspection_date": row.requested_inspection_date,
        "isolation_declaration": row.isolation_declaration,
        "status": row.status,
        "submitted_at": row.submitted_at,
        "supersedes_request_version": row.supersedes_request_version,
    }


def _result_wire(row: FieldInspectionResult) -> dict:
    return {
        "inspection_id": row.inspection_id,
        "result_version": row.result_version,
        "request_id": row.request_id,
        "request_version": row.request_version,
        "program_id": row.program_id,
        "field_id": row.field_id,
        "crop_code": row.crop_code,
        "variety": row.variety,
        "result": row.result,
        "inspected_on": row.inspected_on,
        "inspector_id": row.inspector_id,
        "conditions": row.conditions,
        "status": row.status,
        "issued_at": row.issued_at,
        "supersedes_result_version": row.supersedes_result_version,
    }


def _delivery_wire(row: LotDelivery) -> dict:
    return {
        "delivery_id": row.delivery_id,
        "delivery_version": row.delivery_version,
        "program_id": row.program_id,
        "field_id": row.field_id,
        "lot_id": row.lot_id,
        "crop_code": row.crop_code,
        "variety": row.variety,
        "gross_weight_lb": row.gross_weight_lb,
        "moisture_percent": row.moisture_percent,
        "field_inspection_result_id": row.field_inspection_result_id,
        "field_inspection_result_version": row.field_inspection_result_version,
        "delivered_at": row.delivered_at,
        "status": row.status,
        "supersedes_delivery_version": row.supersedes_delivery_version,
    }


def _decision_wire(row: CertificationDecision) -> dict:
    return {
        "decision_id": row.decision_id,
        "decision_version": row.decision_version,
        "program_id": row.program_id,
        "lot_id": row.lot_id,
        "field_id": row.field_id,
        "crop_code": row.crop_code,
        "variety": row.variety,
        "certification_class": row.certification_class,
        "decision": row.decision,
        "analysis_report_id": row.analysis_report_id,
        "analysis_report_version": row.analysis_report_version,
        "field_inspection_result_id": row.field_inspection_result_id,
        "field_inspection_result_version": row.field_inspection_result_version,
        "tag_prefix": row.tag_prefix,
        "tag_start_number": row.tag_start_number,
        "tag_end_number": row.tag_end_number,
        "tag_count": row.tag_count,
        "valid_through": row.valid_through,
        "conditions": row.conditions,
        "decided_at": row.decided_at,
        "status": row.status,
        "supersedes_decision_version": row.supersedes_decision_version,
    }


# --------------------------------------------------------------------------- #
# authoring policy + domain invariant hook
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/fields",
        "/plantings",
        "/harvest_lots",
        "/requests",
        "/request_drafts",
        "/deliveries",
        "/delivery_drafts",
    ],
    "advance": [
        "/inspection_results",
        "/certification_decisions",
    ],
    "protected": [
        "/current_time",
        "/farms",
        "/field_seq",
        "/planting_seq",
        "/lot_seq",
        "/request_seq",
        "/delivery_seq",
        "/request_draft_seq",
        "/delivery_draft_seq",
    ],
    "collections": {
        "/fields": {
            "key": "field_id",
            "counter": "/field_seq",
            "counter_prefix": "FLD-SK-",
            "counter_offset": 0,
        },
        "/plantings": {
            "key": "planting_id",
            "counter": "/planting_seq",
            "counter_prefix": "PLT-2026-",
            "counter_offset": 0,
        },
        "/harvest_lots": {
            "key": "lot_id",
            "counter": "/lot_seq",
            "counter_prefix": "LOT-SK-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the cross-record links and identity copies Seed or Advance could break."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'.")

    fields = after.get("fields") or {}
    plantings = after.get("plantings") or {}
    requests = after.get("requests") or {}
    results = after.get("inspection_results") or {}
    lots = after.get("harvest_lots") or {}
    deliveries = after.get("deliveries") or {}
    delivery_drafts = after.get("delivery_drafts") or {}
    decisions = after.get("certification_decisions") or {}

    for planting_id in sorted(plantings):
        planting = plantings[planting_id]
        if planting["field_id"] not in fields:
            raise ValueError(
                "planting " + str(planting_id) + " names field_id " + str(planting["field_id"])
                + ", which is not in /fields; add the field row first."
            )

    for key in sorted(requests):
        row = requests[key]
        label = (
            "request " + str(row["request_id"]) + " v" + str(row["request_version"])
        )
        if row["field_id"] not in fields:
            raise ValueError(
                label + " names field_id " + str(row["field_id"]) + ", which is not in /fields."
            )
        planting = plantings.get(row["planting_id"])
        if planting is None:
            raise ValueError(
                label + " names planting_id " + str(row["planting_id"])
                + ", which is not in /plantings."
            )
        if planting["field_id"] != row["field_id"]:
            raise ValueError(
                label + " names field_id " + str(row["field_id"]) + " but planting "
                + str(row["planting_id"]) + " belongs to field " + str(planting["field_id"]) + "."
            )
        if planting["crop_code"] != row["crop_code"] or planting["variety"] != row["variety"]:
            raise ValueError(
                label + " copies crop_code/variety " + str(row["crop_code"]) + "/"
                + str(row["variety"]) + " but planting " + str(row["planting_id"]) + " is "
                + str(planting["crop_code"]) + "/" + str(planting["variety"]) + "."
            )

    for key in sorted(results):
        row = results[key]
        ref = _request_key(row["request_id"], row["request_version"])
        if ref not in requests:
            raise ValueError(
                "inspection result " + str(row["inspection_id"]) + " v"
                + str(row["result_version"]) + " cites request " + str(row["request_id"])
                + " v" + str(row["request_version"]) + ", which is not in /requests."
            )

    for lot_id in sorted(lots):
        lot = lots[lot_id]
        if lot["field_id"] not in fields:
            raise ValueError(
                "harvest lot " + str(lot_id) + " names field_id " + str(lot["field_id"])
                + ", which is not in /fields."
            )
        planting = plantings.get(lot["planting_id"])
        if planting is None:
            raise ValueError(
                "harvest lot " + str(lot_id) + " names planting_id " + str(lot["planting_id"])
                + ", which is not in /plantings."
            )
        if planting["field_id"] != lot["field_id"]:
            raise ValueError(
                "harvest lot " + str(lot_id) + " names field_id " + str(lot["field_id"])
                + " but planting " + str(lot["planting_id"]) + " belongs to field "
                + str(planting["field_id"]) + "."
            )
        if planting["crop_code"] != lot["crop_code"] or planting["variety"] != lot["variety"]:
            raise ValueError(
                "harvest lot " + str(lot_id) + " copies crop_code/variety " + str(lot["crop_code"])
                + "/" + str(lot["variety"]) + " but planting " + str(lot["planting_id"]) + " is "
                + str(planting["crop_code"]) + "/" + str(planting["variety"]) + "."
            )

    for key in sorted(deliveries):
        row = deliveries[key]
        if row["lot_id"] not in lots:
            raise ValueError(
                "delivery " + str(row["delivery_id"]) + " v" + str(row["delivery_version"])
                + " names lot_id " + str(row["lot_id"]) + ", which is not in /harvest_lots."
            )

    for key in sorted(delivery_drafts):
        row = delivery_drafts[key]
        if row["lot_id"] not in lots:
            raise ValueError(
                "delivery draft " + str(row["draft_id"]) + " names lot_id " + str(row["lot_id"])
                + ", which is not in /harvest_lots."
            )

    for key in sorted(decisions):
        row = decisions[key]
        if row["lot_id"] not in lots:
            raise ValueError(
                "certification decision " + str(row["decision_id"]) + " v"
                + str(row["decision_version"]) + " names lot_id " + str(row["lot_id"])
                + ", which is not in /harvest_lots."
            )

    current_by_lot: Dict[str, str] = {}
    delivery_ids = sorted(
        {row["delivery_id"] for row in deliveries.values() if row.get("delivery_id")}
    )
    for delivery_id in delivery_ids:
        rows = sorted(
            (row for row in deliveries.values() if row["delivery_id"] == delivery_id),
            key=lambda row: row["delivery_version"] or 0,
        )
        current = rows[-1]
        if current["status"] != "DELIVERED":
            continue
        lot_id = current["lot_id"]
        if lot_id in current_by_lot:
            raise ValueError(
                "harvest lot " + str(lot_id) + " has two current DELIVERED deliveries ("
                + current_by_lot[lot_id] + " and " + str(delivery_id)
                + "); withdraw one before authoring another."
            )
        current_by_lot[lot_id] = str(delivery_id)


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class SkagitGrowersCoop:
    """Field production manager's console for Skagit Growers Cooperative."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _request_rows(self, request_id: str) -> List[FieldInspectionRequest]:
        return sorted(
            (row for row in self.config.requests.values() if row.request_id == request_id),
            key=lambda row: row.request_version or 0,
        )

    def _current_request(self, request_id: str) -> Optional[FieldInspectionRequest]:
        rows = self._request_rows(request_id)
        return rows[-1] if rows else None

    def _has_non_void_result(self, request_id: str) -> bool:
        return any(
            row.request_id == request_id and row.status != "VOID"
            for row in self.config.inspection_results.values()
        )

    def _result_rows(self, inspection_id: str) -> List[FieldInspectionResult]:
        return sorted(
            (row for row in self.config.inspection_results.values() if row.inspection_id == inspection_id),
            key=lambda row: row.result_version,
        )

    def _current_result(self, inspection_id: str) -> Optional[FieldInspectionResult]:
        rows = self._result_rows(inspection_id)
        if not rows:
            return None
        if any(row.status == "VOID" for row in rows):
            return None
        return rows[-1]

    def _pass_evidence(
        self,
        inspection_id: str,
        result_version: int,
        field_id: str,
        crop_code: str,
        variety: str,
        planting_id: str,
    ) -> Optional[FieldInspectionResult]:
        current = self._current_result(inspection_id)
        if current is None or current.result_version != result_version:
            return None
        if current.status not in ("FINAL", "CORRECTED"):
            return None
        if current.result != "PASS":
            return None
        if (
            current.field_id != field_id
            or current.crop_code != crop_code
            or current.variety != variety
        ):
            return None
        request = self.config.requests.get(
            _request_key(current.request_id, current.request_version)
        )
        if request is None or request.planting_id != planting_id:
            return None
        return current

    def _lot_evidence(self, lot: HarvestLot) -> Optional[FieldInspectionResult]:
        return self._pass_evidence(
            lot.field_inspection_result_id,
            lot.field_inspection_result_version,
            lot.field_id,
            lot.crop_code,
            lot.variety,
            lot.planting_id,
        )

    def _delivery_rows(self, delivery_id: str) -> List[LotDelivery]:
        return sorted(
            (row for row in self.config.deliveries.values() if row.delivery_id == delivery_id),
            key=lambda row: row.delivery_version or 0,
        )

    def _current_delivery(self, delivery_id: str) -> Optional[LotDelivery]:
        rows = self._delivery_rows(delivery_id)
        return rows[-1] if rows else None

    def _lot_has_current_delivery(self, lot_id: str) -> bool:
        delivery_ids = sorted(
            {
                row.delivery_id
                for row in self.config.deliveries.values()
                if row.lot_id == lot_id and row.delivery_id
            }
        )
        for delivery_id in delivery_ids:
            current = self._current_delivery(delivery_id)
            if current is not None and current.status == "DELIVERED":
                return True
        return False

    def _check_delivery_dates(
        self, delivered_at: str, lot: HarvestLot, evidence: FieldInspectionResult
    ) -> None:
        local_date = _parse_instant(delivered_at).astimezone(LOCAL_TZ).date()
        harvest = date.fromisoformat(lot.harvest_date)
        inspected = date.fromisoformat(evidence.inspected_on)
        if local_date < harvest:
            raise ToolRefusal(
                "delivery_before_harvest",
                "delivered_at " + delivered_at + " is before harvest_date "
                + lot.harvest_date + ".",
                "delivered_at",
            )
        if local_date < inspected:
            raise ToolRefusal(
                "delivery_before_inspection",
                "delivered_at " + delivered_at + " is before the cited inspected_on "
                + evidence.inspected_on + ".",
                "delivered_at",
            )

    # ------------------------------------------------------------------ #
    # fields and plantings
    # ------------------------------------------------------------------ #
    @tool
    def save_field(
        self,
        member_farm_id: str,
        name: str,
        acreage: float,
        field_id: Optional[str] = None,
    ) -> dict:
        """Create or update a grower field.

        A field is the unit of certification and the anchor for plantings, inspection
        requests, harvest lots and lot deliveries. Updating a field never alters a
        request or delivery wire that was already sent.

        Args:
            member_farm_id: Known member farm ID; FARM-SGC is Skagit Growers Cooperative.
            name: Field name exactly as it should appear on records.
            acreage: Field acreage in acres as a JSON number greater than zero.
            field_id: Existing field ID to update; omit to create a new FLD-SK-#### field.

        Returns:
            The stored field with field_id, program_id, member_farm_id, name and acreage.
        """
        try:
            farm_id = _require_text(member_farm_id, "member_farm_id")
            field_name = _require_name(name, "name")
            acres = _require_number(acreage, "acreage")
            if acres <= 0:
                raise ToolRefusal(
                    "invalid_acreage", "acreage must be greater than zero.", "acreage"
                )
            if farm_id not in self.config.farms:
                raise ToolRefusal(
                    "unknown_member_farm",
                    "member_farm_id is not a known member farm; known farms: "
                    + ", ".join(sorted(self.config.farms.keys())) + ".",
                    "member_farm_id",
                )
            if field_id is not None:
                fid = _require_text(field_id, "field_id")
                if fid not in self.config.fields:
                    raise ToolRefusal(
                        "unknown_field",
                        "No field is held with field_id " + fid + ".",
                        "field_id",
                    )
                record = Field(
                    field_id=fid,
                    member_farm_id=farm_id,
                    name=field_name,
                    acreage=acres,
                )
                self.config.fields[fid] = record
                return record.model_dump()
            new_id, seq = _allocate(
                "FLD-SK-", self.config.field_seq, 4, set(self.config.fields.keys())
            )
            record = Field(
                field_id=new_id,
                member_farm_id=farm_id,
                name=field_name,
                acreage=acres,
            )
            self.config.fields[new_id] = record
            self.config.field_seq = seq
            return record.model_dump()
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def save_planting(
        self,
        field_id: str,
        crop_code: Literal["SPINACH", "BEET", "CABBAGE"],
        variety: str,
        acres_planted: float,
        planting_date: DateStr,
        planting_id: Optional[str] = None,
    ) -> dict:
        """Create or update the crop-year planting of a field.

        The planting supplies crop, variety, planted acres and planting date for a new
        field-inspection request. Editing a planting never retroactively changes a wire
        that was already sent.

        Args:
            field_id: Owning field ID from list_fields.
            crop_code: One of SPINACH, BEET, CABBAGE.
            variety: Variety name; Olympia for the seeded spinach planting.
            acres_planted: Planted acres as a JSON number greater than zero.
            planting_date: Planting date YYYY-MM-DD in America/Los_Angeles.
            planting_id: Existing planting ID to update; omit to create a new PLT-2026-####.

        Returns:
            The stored planting with planting_id, field_id, program_id, crop_code,
            variety, acres_planted and planting_date.
        """
        try:
            fid = _require_text(field_id, "field_id")
            crop = _require_choice(crop_code, CROP_CODES, "crop_code")
            var = _require_name(variety, "variety")
            acres = _require_number(acres_planted, "acres_planted")
            if acres <= 0:
                raise ToolRefusal(
                    "invalid_acreage", "acres_planted must be greater than zero.", "acres_planted"
                )
            pdate = _require_date_text(planting_date, "planting_date")
            if fid not in self.config.fields:
                raise ToolRefusal(
                    "unknown_field", "No field is held with field_id " + fid + ".", "field_id"
                )
            if planting_id is not None:
                pid = _require_text(planting_id, "planting_id")
                existing = self.config.plantings.get(pid)
                if existing is None:
                    raise ToolRefusal(
                        "unknown_planting",
                        "No planting is held with planting_id " + pid + ".",
                        "planting_id",
                    )
                if existing.field_id != fid:
                    raise ToolRefusal(
                        "field_change_not_allowed",
                        "Planting " + pid + " belongs to field " + existing.field_id
                        + "; field_id cannot change. Create a new planting instead.",
                        "field_id",
                    )
                record = Planting(
                    planting_id=pid,
                    field_id=fid,
                    crop_code=crop,
                    variety=var,
                    acres_planted=acres,
                    planting_date=pdate,
                )
                self.config.plantings[pid] = record
                return record.model_dump()
            new_id, seq = _allocate(
                "PLT-2026-", self.config.planting_seq, 4, set(self.config.plantings.keys())
            )
            record = Planting(
                planting_id=new_id,
                field_id=fid,
                crop_code=crop,
                variety=var,
                acres_planted=acres,
                planting_date=pdate,
            )
            self.config.plantings[new_id] = record
            self.config.planting_seq = seq
            return record.model_dump()
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_fields(self, field_id: Optional[str] = None) -> dict:
        """Read fields with their nested plantings.

        Args:
            field_id: Optional field ID to filter; an unknown ID returns an empty list.

        Returns:
            A fields list without pagination; each row carries field_id, program_id,
            member_farm_id, name, acreage and its plantings with planting_id, crop_code,
            variety, acres_planted and planting_date.
        """
        try:
            filter_id = None
            if field_id is not None:
                filter_id = _require_text(field_id, "field_id")
            rows = []
            for key in sorted(self.config.fields.keys()):
                field = self.config.fields[key]
                if filter_id is not None and field.field_id != filter_id:
                    continue
                plantings = [
                    {
                        "planting_id": planting.planting_id,
                        "crop_code": planting.crop_code,
                        "variety": planting.variety,
                        "acres_planted": planting.acres_planted,
                        "planting_date": planting.planting_date,
                    }
                    for planting in sorted(
                        (
                            row
                            for row in self.config.plantings.values()
                            if row.field_id == field.field_id
                        ),
                        key=lambda row: row.planting_id,
                    )
                ]
                rows.append({**field.model_dump(), "plantings": plantings})
            return {"fields": rows}
        except ToolRefusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ #
    # field-inspection request drafts and wire
    # ------------------------------------------------------------------ #
    @tool
    def save_field_inspection_request_draft(
        self,
        field_id: str,
        planting_id: str,
        requested_inspection_date: DateStr,
        isolation_declaration: bool,
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent field-inspection request draft.

        Drafts are invisible to WashingtonSeedCertification until
        export_field_inspection_request sends them, and no wire or business ID is
        consumed while drafting.

        Args:
            field_id: Field ID from list_fields; must match the planting's field.
            planting_id: Planting ID from list_fields for that field.
            requested_inspection_date: YYYY-MM-DD, 2026-06-01 through 2026-07-31 inclusive.
            isolation_declaration: Applicant isolation attestation as a JSON boolean.
            draft_id: Existing unsent draft to update; omit to create a new DRF-2026-####.

        Returns:
            The draft with draft_id, status DRAFT, field_id, planting_id,
            requested_inspection_date and isolation_declaration.
        """
        try:
            fid = _require_text(field_id, "field_id")
            pid = _require_text(planting_id, "planting_id")
            rdate = _require_date_text(requested_inspection_date, "requested_inspection_date")
            isolation = _require_bool(isolation_declaration, "isolation_declaration")
            if fid not in self.config.fields:
                raise ToolRefusal(
                    "unknown_field", "No field is held with field_id " + fid + ".", "field_id"
                )
            planting = self.config.plantings.get(pid)
            if planting is None:
                raise ToolRefusal(
                    "unknown_planting",
                    "No planting is held with planting_id " + pid + ".",
                    "planting_id",
                )
            if planting.field_id != fid:
                raise ToolRefusal(
                    "field_planting_mismatch",
                    "Planting " + pid + " belongs to field " + planting.field_id + ", not "
                    + fid + ".",
                    "planting_id",
                )
            wanted = date.fromisoformat(rdate)
            if not (INSPECTION_WINDOW_START <= wanted <= INSPECTION_WINDOW_END):
                raise ToolRefusal(
                    "date_outside_inspection_window",
                    "requested_inspection_date " + rdate + " is outside 2026-06-01 through "
                    "2026-07-31.",
                    "requested_inspection_date",
                )
            values = {
                "field_id": fid,
                "planting_id": pid,
                "crop_code": planting.crop_code,
                "variety": planting.variety,
                "acreage": planting.acres_planted,
                "planting_date": planting.planting_date,
                "requested_inspection_date": rdate,
                "isolation_declaration": isolation,
                "status": "DRAFT",
            }
            if draft_id is not None:
                did = _require_text(draft_id, "draft_id")
                if did not in self.config.request_drafts:
                    raise ToolRefusal(
                        "unknown_draft",
                        "No unsent field-inspection request draft is held with draft_id "
                        + did + "; sent versions cannot be edited.",
                        "draft_id",
                    )
                record = FieldInspectionRequest(draft_id=did, **values)
                self.config.request_drafts[did] = record
            else:
                new_id, seq = _allocate(
                    "DRF-2026-",
                    self.config.request_draft_seq,
                    4,
                    set(self.config.request_drafts.keys()),
                )
                record = FieldInspectionRequest(draft_id=new_id, **values)
                self.config.request_drafts[new_id] = record
                self.config.request_draft_seq = seq
            return {
                "draft_id": record.draft_id,
                "status": "DRAFT",
                "field_id": record.field_id,
                "planting_id": record.planting_id,
                "requested_inspection_date": record.requested_inspection_date,
                "isolation_declaration": record.isolation_declaration,
            }
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def discard_field_inspection_request_draft(self, draft_id: str) -> dict:
        """Discard an unsent field-inspection request draft.

        No wire is produced and no request business ID is consumed.

        Args:
            draft_id: Unsent draft ID returned by save_field_inspection_request_draft.

        Returns:
            draft_id and discarded=true for the removed draft.
        """
        try:
            did = _require_text(draft_id, "draft_id")
            if did not in self.config.request_drafts:
                raise ToolRefusal(
                    "unknown_draft",
                    "No unsent field-inspection request draft is held with draft_id " + did
                    + "; exported drafts no longer exist locally.",
                    "draft_id",
                )
            del self.config.request_drafts[did]
            return {"draft_id": did, "discarded": True}
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def export_field_inspection_request(
        self,
        status: Literal["SUBMITTED", "WITHDRAWN"],
        draft_id: Optional[str] = None,
        request_id: Optional[str] = None,
        requested_inspection_date: Optional[DateStr] = None,
        isolation_declaration: Optional[bool] = None,
    ) -> dict:
        """Send a new or versioned field-inspection request wire to WashingtonSeedCertification.

        Exactly one of draft_id or request_id is required. A request may gain a version
        only while its current version is SUBMITTED and no non-VOID inspection result
        exists for it; a SUBMITTED correction must change something.

        Args:
            status: SUBMITTED or WITHDRAWN; a new request from a draft accepts only SUBMITTED.
            draft_id: Unsent draft to send as request version 1.
            request_id: Existing request business ID to correct or withdraw.
            requested_inspection_date: Optional SUBMITTED-correction override, YYYY-MM-DD.
            isolation_declaration: Optional SUBMITTED-correction override.

        Returns:
            The complete request wire with request_id, request_version, status,
            submitted_at, supersedes_request_version and payload keys.
        """
        try:
            if (draft_id is None) == (request_id is None):
                raise ToolRefusal(
                    "invalid_selector",
                    "Exactly one of draft_id or request_id must be supplied.",
                    "draft_id",
                )
            wire_status = _require_choice(status, ("SUBMITTED", "WITHDRAWN"), "status")
            if draft_id is not None:
                return self._export_new_request(
                    draft_id, wire_status, requested_inspection_date, isolation_declaration
                )
            return self._export_request_version(
                request_id, wire_status, requested_inspection_date, isolation_declaration
            )
        except ToolRefusal as exc:
            return exc.envelope()

    def _export_new_request(
        self,
        draft_id,
        status: str,
        date_override,
        isolation_override,
    ) -> dict:
        if status != "SUBMITTED":
            raise ToolRefusal(
                "invalid_status",
                "A new field-inspection request can only be SUBMITTED; withdraw an existing "
                "request_id instead.",
                "status",
            )
        if date_override is not None or isolation_override is not None:
            raise ToolRefusal(
                "overrides_not_allowed",
                "requested_inspection_date and isolation_declaration overrides are only "
                "accepted with request_id; edit the draft instead.",
                "requested_inspection_date",
            )
        did = _require_text(draft_id, "draft_id")
        draft = self.config.request_drafts.get(did)
        if draft is None:
            raise ToolRefusal(
                "unknown_draft",
                "No unsent field-inspection request draft is held with draft_id " + did + ".",
                "draft_id",
            )
        if draft.field_id not in self.config.fields:
            raise ToolRefusal(
                "unknown_field",
                "Draft " + did + " names field_id " + draft.field_id + ", which is not held.",
                "field_id",
            )
        planting = self.config.plantings.get(draft.planting_id)
        if planting is None:
            raise ToolRefusal(
                "unknown_planting",
                "Draft " + did + " names planting_id " + draft.planting_id
                + ", which is not held.",
                "planting_id",
            )
        wanted = date.fromisoformat(draft.requested_inspection_date)
        if not (INSPECTION_WINDOW_START <= wanted <= INSPECTION_WINDOW_END):
            raise ToolRefusal(
                "date_outside_inspection_window",
                "requested_inspection_date " + draft.requested_inspection_date
                + " is outside 2026-06-01 through 2026-07-31.",
                "requested_inspection_date",
            )
        if wanted < self._today():
            raise ToolRefusal(
                "date_in_past",
                "requested_inspection_date " + draft.requested_inspection_date
                + " is before the current America/Los_Angeles date "
                + self._today().isoformat() + ".",
                "requested_inspection_date",
            )
        for row in self.config.requests.values():
            if row.field_id != draft.field_id or row.planting_id != draft.planting_id:
                continue
            current = self._current_request(row.request_id)
            if (
                current is not None
                and current.status == "SUBMITTED"
                and not self._has_non_void_result(row.request_id)
            ):
                raise ToolRefusal(
                    "duplicate_submitted_request",
                    "Field " + draft.field_id + " and planting " + draft.planting_id
                    + " already have unresulted SUBMITTED request " + str(row.request_id)
                    + " v" + str(current.request_version) + "; withdraw it first.",
                    "planting_id",
                )
        taken = {
            row.request_id for row in self.config.requests.values() if row.request_id
        }
        new_id, seq = _allocate("FIR-2026-", self.config.request_seq, 4, taken)
        record = FieldInspectionRequest(
            request_id=new_id,
            request_version=1,
            field_id=draft.field_id,
            planting_id=draft.planting_id,
            crop_code=planting.crop_code,
            variety=planting.variety,
            acreage=planting.acres_planted,
            planting_date=planting.planting_date,
            requested_inspection_date=draft.requested_inspection_date,
            isolation_declaration=draft.isolation_declaration,
            status="SUBMITTED",
            submitted_at=self.config.current_time,
            supersedes_request_version=None,
        )
        del self.config.request_drafts[did]
        self.config.requests[_request_key(new_id, 1)] = record
        self.config.request_seq = seq
        return _request_wire(record)

    def _export_request_version(
        self,
        request_id,
        status: str,
        date_override,
        isolation_override,
    ) -> dict:
        rid = _require_text(request_id, "request_id")
        current = self._current_request(rid)
        if current is None:
            raise ToolRefusal(
                "unknown_request",
                "No field-inspection request is held with request_id " + rid + ".",
                "request_id",
            )
        if current.status == "WITHDRAWN":
            raise ToolRefusal(
                "request_withdrawn",
                "Request " + rid + " v" + str(current.request_version)
                + " is WITHDRAWN and cannot gain another version.",
                "request_id",
            )
        if self._has_non_void_result(rid):
            raise ToolRefusal(
                "request_consumed",
                "Request " + rid + " already has a non-VOID inspection result; a changed "
                "request needs a new request ID.",
                "request_id",
            )
        next_version = (current.request_version or 0) + 1
        if status == "WITHDRAWN":
            if date_override is not None or isolation_override is not None:
                raise ToolRefusal(
                    "overrides_not_allowed",
                    "A withdrawal carries the current payload; overrides are not accepted.",
                    "status",
                )
            payload = current.model_dump()
            payload.update(
                request_version=next_version,
                status="WITHDRAWN",
                submitted_at=self.config.current_time,
                supersedes_request_version=current.request_version,
            )
            record = FieldInspectionRequest(**payload)
            self.config.requests[_request_key(rid, next_version)] = record
            return _request_wire(record)
        target_date = current.requested_inspection_date
        if date_override is not None:
            target_date = _require_date_text(date_override, "requested_inspection_date")
        target_isolation = current.isolation_declaration
        if isolation_override is not None:
            target_isolation = _require_bool(isolation_override, "isolation_declaration")
        if (
            target_date == current.requested_inspection_date
            and target_isolation == current.isolation_declaration
        ):
            raise ToolRefusal(
                "no_change",
                "A SUBMITTED correction must change requested_inspection_date or "
                "isolation_declaration from v" + str(current.request_version) + ".",
                "requested_inspection_date",
            )
        wanted = date.fromisoformat(target_date)
        if not (INSPECTION_WINDOW_START <= wanted <= INSPECTION_WINDOW_END):
            raise ToolRefusal(
                "date_outside_inspection_window",
                "requested_inspection_date " + target_date
                + " is outside 2026-06-01 through 2026-07-31.",
                "requested_inspection_date",
            )
        if wanted < self._today():
            raise ToolRefusal(
                "date_in_past",
                "requested_inspection_date " + target_date
                + " is before the current America/Los_Angeles date "
                + self._today().isoformat() + ".",
                "requested_inspection_date",
            )
        payload = current.model_dump()
        payload.update(
            request_version=next_version,
            requested_inspection_date=target_date,
            isolation_declaration=target_isolation,
            status="SUBMITTED",
            submitted_at=self.config.current_time,
            supersedes_request_version=current.request_version,
        )
        record = FieldInspectionRequest(**payload)
        self.config.requests[_request_key(rid, next_version)] = record
        return _request_wire(record)

    @tool
    def import_field_inspection_result(
        self,
        inspection_id: str,
        result_version: int,
        request_id: str,
        request_version: int,
        program_id: str,
        field_id: str,
        crop_code: Literal["SPINACH", "BEET", "CABBAGE"],
        variety: str,
        result: Literal["PASS", "CONDITIONAL", "FAIL"],
        inspected_on: DateStr,
        inspector_id: str,
        conditions: Optional[str],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        issued_at: DateTimeStr,
        supersedes_result_version: Optional[int],
    ) -> dict:
        """Store a field-inspection result wire received from WashingtonSeedCertification.

        Every version is kept verbatim; v1 must be FINAL and a later version must be the
        next CORRECTED or VOID version naming its exact predecessor, keeping the original
        inspected_on. A current PASS result is what later gates harvest-lot release.

        Args:
            inspection_id: Peer business ID such as INSP-2026-0088.
            result_version: Peer version, at least 1; higher is newer.
            request_id: Grower request business ID held by this console.
            request_version: Exact sent request version cited by the result.
            program_id: Must be SKAGIT-SEED-2026.
            field_id: Inspected field; must match the cited request version.
            crop_code: SPINACH, BEET or CABBAGE; must match the cited request version.
            variety: Variety; must match the cited request version.
            result: PASS, CONDITIONAL or FAIL.
            inspected_on: Physical inspection date YYYY-MM-DD in America/Los_Angeles.
            inspector_id: Program inspector identifier.
            conditions: Free text when conditions apply, otherwise null.
            status: FINAL, CORRECTED or VOID.
            issued_at: Timezone-aware ISO 8601 instant the result was issued.
            supersedes_result_version: Null only on v1; exact predecessor version later.

        Returns:
            The stored result wire with every received key, current among its own versions.
        """
        try:
            iid = _require_text(inspection_id, "inspection_id")
            ver = _require_int(result_version, "result_version")
            rid = _require_text(request_id, "request_id")
            rver = _require_int(request_version, "request_version")
            pid = _require_text(program_id, "program_id")
            fid = _require_text(field_id, "field_id")
            crop = _require_choice(crop_code, CROP_CODES, "crop_code")
            var = _require_name(variety, "variety")
            res = _require_choice(result, ("PASS", "CONDITIONAL", "FAIL"), "result")
            insp = _require_date_text(inspected_on, "inspected_on")
            inspector = _require_text(inspector_id, "inspector_id")
            cond = _require_optional_text(conditions, "conditions")
            st = _require_choice(status, ("FINAL", "CORRECTED", "VOID"), "status")
            issued = _require_instant_text(issued_at, "issued_at")
            sup = _require_optional_int(supersedes_result_version, "supersedes_result_version")
            if pid != PROGRAM_ID:
                raise ToolRefusal(
                    "invalid_program", "program_id must be " + PROGRAM_ID + ".", "program_id"
                )
            if ver < 1:
                raise ToolRefusal(
                    "invalid_version", "result_version must be at least 1.", "result_version"
                )
            if rver < 1:
                raise ToolRefusal(
                    "invalid_version", "request_version must be at least 1.", "request_version"
                )
            request = self.config.requests.get(_request_key(rid, rver))
            if request is None:
                if not any(row.request_id == rid for row in self.config.requests.values()):
                    raise ToolRefusal(
                        "unknown_request",
                        "No field-inspection request is held with request_id " + rid + ".",
                        "request_id",
                    )
                raise ToolRefusal(
                    "unknown_request_version",
                    "Field-inspection request " + rid + " has no sent version " + str(rver)
                    + " in this console.",
                    "request_version",
                )
            if request.field_id != fid or request.crop_code != crop or request.variety != var:
                raise ToolRefusal(
                    "request_mismatch",
                    "Result names " + fid + "/" + crop + "/" + var + " but request " + rid
                    + " v" + str(rver) + " is " + request.field_id + "/" + request.crop_code
                    + "/" + request.variety + ".",
                    "field_id",
                )
            key = _result_key(iid, ver)
            if key in self.config.inspection_results:
                raise ToolRefusal(
                    "duplicate_import",
                    "Inspection result " + iid + " v" + str(ver) + " has already been imported.",
                    "inspection_id",
                )
            existing = self._result_rows(iid)
            if any(row.status == "VOID" for row in existing):
                raise ToolRefusal(
                    "inspection_void",
                    "Inspection result " + iid + " already has a VOID version, which is "
                    "terminal; a wrong inspection needs a new inspection_id.",
                    "inspection_id",
                )
            if existing:
                prior = existing[-1]
                expected = prior.result_version + 1
                if ver != expected or sup != prior.result_version:
                    raise ToolRefusal(
                        "invalid_version_chain",
                        "Inspection result " + iid + " expects result_version " + str(expected)
                        + " with supersedes_result_version " + str(prior.result_version) + ".",
                        "result_version",
                    )
                if st == "FINAL":
                    raise ToolRefusal(
                        "invalid_status",
                        "A later inspection result version must be CORRECTED or VOID.",
                        "status",
                    )
                if insp != prior.inspected_on:
                    raise ToolRefusal(
                        "inspection_date_changed",
                        "A correction preserves inspected_on " + prior.inspected_on
                        + "; a wrong inspection date needs a new inspection_id.",
                        "inspected_on",
                    )
            elif ver != 1 or st != "FINAL" or sup is not None:
                raise ToolRefusal(
                    "invalid_version_chain",
                    "The first version of an inspection result is result_version 1, status "
                    "FINAL, with supersedes_result_version null.",
                    "result_version",
                )
            submitted_on = _parse_instant(request.submitted_at).astimezone(LOCAL_TZ).date()
            inspected_date = date.fromisoformat(insp)
            issued_instant = _parse_instant(issued)
            if inspected_date < submitted_on:
                raise ToolRefusal(
                    "inspection_before_request",
                    "inspected_on " + insp + " is before request " + rid + " v" + str(rver)
                    + " was submitted on " + submitted_on.isoformat() + ".",
                    "inspected_on",
                )
            if inspected_date > self._today():
                raise ToolRefusal(
                    "future_inspection",
                    "inspected_on " + insp + " is after the current America/Los_Angeles date "
                    + self._today().isoformat() + ".",
                    "inspected_on",
                )
            if issued_instant.astimezone(LOCAL_TZ).date() < inspected_date:
                raise ToolRefusal(
                    "issue_before_inspection",
                    "issued_at must be on or after inspected_on " + insp + ".",
                    "issued_at",
                )
            if issued_instant > self._now():
                raise ToolRefusal(
                    "future_issued_at",
                    "issued_at is after current_time " + self.config.current_time + ".",
                    "issued_at",
                )
            record = FieldInspectionResult(
                inspection_id=iid,
                result_version=ver,
                request_id=rid,
                request_version=rver,
                program_id=pid,
                field_id=fid,
                crop_code=crop,
                variety=var,
                result=res,
                inspected_on=insp,
                inspector_id=inspector,
                conditions=cond,
                status=st,
                issued_at=issued,
                supersedes_result_version=sup,
            )
            self.config.inspection_results[key] = record
            return _result_wire(record)
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_field_inspection_requests(
        self,
        request_id: Optional[str] = None,
        field_id: Optional[str] = None,
    ) -> dict:
        """Read unsent request drafts and every sent request version.

        Args:
            request_id: Optional sent request ID to filter; drafts then list empty.
            field_id: Optional field ID to filter.

        Returns:
            drafts (draft_id, status DRAFT, field_id, planting_id, dates, isolation) and
            requests ordered by request_id and request_version with every wire key.
        """
        try:
            rid_filter = None if request_id is None else _require_text(request_id, "request_id")
            fid_filter = None if field_id is None else _require_text(field_id, "field_id")
            drafts = []
            for key in sorted(self.config.request_drafts.keys()):
                draft = self.config.request_drafts[key]
                if fid_filter is not None and draft.field_id != fid_filter:
                    continue
                if rid_filter is not None:
                    continue
                drafts.append(
                    {
                        "draft_id": draft.draft_id,
                        "status": "DRAFT",
                        "field_id": draft.field_id,
                        "planting_id": draft.planting_id,
                        "crop_code": draft.crop_code,
                        "variety": draft.variety,
                        "acreage": draft.acreage,
                        "planting_date": draft.planting_date,
                        "requested_inspection_date": draft.requested_inspection_date,
                        "isolation_declaration": draft.isolation_declaration,
                    }
                )
            requests = []
            for row in sorted(
                self.config.requests.values(),
                key=lambda row: (row.request_id, row.request_version or 0),
            ):
                if rid_filter is not None and row.request_id != rid_filter:
                    continue
                if fid_filter is not None and row.field_id != fid_filter:
                    continue
                requests.append(_request_wire(row))
            return {"drafts": drafts, "requests": requests}
        except ToolRefusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ #
    # harvest lots
    # ------------------------------------------------------------------ #
    @tool
    def create_harvest_lot(
        self,
        field_id: str,
        planting_id: str,
        harvest_date: DateStr,
        gross_weight_lb: float,
        moisture_percent: float,
        field_inspection_result_id: str,
        field_inspection_result_version: int,
    ) -> dict:
        """Record a harvest lot cut from a field and planting.

        The lot may only be created against the current non-VOID PASS field-inspection
        result for that exact field and planting; CONDITIONAL, FAIL, VOID or superseded
        results never release a lot. Weights are stored without rounding.

        Args:
            field_id: Field ID from list_fields.
            planting_id: Planting ID for the same field.
            harvest_date: Physical harvest date YYYY-MM-DD, not after today.
            gross_weight_lb: Gross weight in pounds as a JSON number greater than zero.
            moisture_percent: Moisture percentage as a JSON number 0-100.
            field_inspection_result_id: Inspection ID from list_received_field_inspection_results.
            field_inspection_result_version: Exact result version selected for the lot.

        Returns:
            The stored lot with lot_id LOT-SK-2026-####, field and planting links,
            harvest_date, weights, evidence reference and status ACTIVE.
        """
        try:
            fid = _require_text(field_id, "field_id")
            pid = _require_text(planting_id, "planting_id")
            hdate = _require_date_text(harvest_date, "harvest_date")
            weight = _require_number(gross_weight_lb, "gross_weight_lb")
            moisture = _require_number(moisture_percent, "moisture_percent")
            iid = _require_text(field_inspection_result_id, "field_inspection_result_id")
            iver = _require_int(field_inspection_result_version, "field_inspection_result_version")
            if weight <= 0:
                raise ToolRefusal(
                    "invalid_weight", "gross_weight_lb must be greater than zero.", "gross_weight_lb"
                )
            if moisture < 0 or moisture > 100:
                raise ToolRefusal(
                    "invalid_moisture",
                    "moisture_percent must be between 0 and 100 inclusive.",
                    "moisture_percent",
                )
            if fid not in self.config.fields:
                raise ToolRefusal(
                    "unknown_field", "No field is held with field_id " + fid + ".", "field_id"
                )
            planting = self.config.plantings.get(pid)
            if planting is None:
                raise ToolRefusal(
                    "unknown_planting",
                    "No planting is held with planting_id " + pid + ".",
                    "planting_id",
                )
            if planting.field_id != fid:
                raise ToolRefusal(
                    "field_planting_mismatch",
                    "Planting " + pid + " belongs to field " + planting.field_id + ", not "
                    + fid + ".",
                    "planting_id",
                )
            harvested = date.fromisoformat(hdate)
            if harvested > self._today():
                raise ToolRefusal(
                    "future_harvest",
                    "harvest_date " + hdate + " is after the current America/Los_Angeles date "
                    + self._today().isoformat() + ".",
                    "harvest_date",
                )
            evidence = self._pass_evidence(
                iid, iver, fid, planting.crop_code, planting.variety, pid
            )
            if evidence is None:
                raise ToolRefusal(
                    "inspection_not_pass",
                    "The cited field-inspection result is not the current non-VOID PASS for "
                    "field " + fid + " and planting " + pid + ".",
                    "field_inspection_result_id",
                )
            if harvested < date.fromisoformat(evidence.inspected_on):
                raise ToolRefusal(
                    "harvest_before_inspection",
                    "harvest_date " + hdate + " is before the cited inspected_on "
                    + evidence.inspected_on + ".",
                    "harvest_date",
                )
            new_id, seq = _allocate(
                "LOT-SK-2026-", self.config.lot_seq, 4, set(self.config.harvest_lots.keys())
            )
            record = HarvestLot(
                lot_id=new_id,
                field_id=fid,
                planting_id=pid,
                crop_code=planting.crop_code,
                variety=planting.variety,
                harvest_date=hdate,
                gross_weight_lb=weight,
                moisture_percent=moisture,
                field_inspection_result_id=iid,
                field_inspection_result_version=iver,
                status="ACTIVE",
            )
            self.config.harvest_lots[new_id] = record
            self.config.lot_seq = seq
            return record.model_dump()
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def update_harvest_lot(
        self,
        lot_id: str,
        gross_weight_lb: float,
        moisture_percent: float,
        field_inspection_result_id: Optional[str] = None,
        field_inspection_result_version: Optional[int] = None,
    ) -> dict:
        """Correct a harvest lot's weight, moisture or current-PASS evidence reference.

        Lot identity, field, planting, crop, variety and harvest_date never change here;
        a wrong field, planting or harvest date is retired by void_harvest_lot and a new
        lot ID. New weight or moisture reaches the conditioner only through a new
        delivery draft or a versioned delivery correction.

        Args:
            lot_id: ACTIVE harvest lot ID from list_harvest_lots.
            gross_weight_lb: Replacement gross weight in pounds, greater than zero.
            moisture_percent: Replacement moisture percentage, 0-100.
            field_inspection_result_id: Optional replacement inspection ID, current PASS only.
            field_inspection_result_version: Version that must accompany the replacement ID.

        Returns:
            The updated lot with its lot_id, links, harvest_date, stored weights, evidence
            reference and status.
        """
        try:
            lid = _require_text(lot_id, "lot_id")
            weight = _require_number(gross_weight_lb, "gross_weight_lb")
            moisture = _require_number(moisture_percent, "moisture_percent")
            if weight <= 0:
                raise ToolRefusal(
                    "invalid_weight", "gross_weight_lb must be greater than zero.", "gross_weight_lb"
                )
            if moisture < 0 or moisture > 100:
                raise ToolRefusal(
                    "invalid_moisture",
                    "moisture_percent must be between 0 and 100 inclusive.",
                    "moisture_percent",
                )
            lot = self.config.harvest_lots.get(lid)
            if lot is None:
                raise ToolRefusal(
                    "unknown_lot", "No harvest lot is held with lot_id " + lid + ".", "lot_id"
                )
            if lot.status != "ACTIVE":
                raise ToolRefusal(
                    "lot_not_active",
                    "Harvest lot " + lid + " is VOID; create a replacement lot under a new ID.",
                    "lot_id",
                )
            if (field_inspection_result_id is None) != (
                field_inspection_result_version is None
            ):
                raise ToolRefusal(
                    "mismatched_evidence",
                    "field_inspection_result_id and field_inspection_result_version must be "
                    "supplied together.",
                    "field_inspection_result_id",
                )
            payload = lot.model_dump()
            payload.update(gross_weight_lb=weight, moisture_percent=moisture)
            if field_inspection_result_id is not None:
                iid = _require_text(field_inspection_result_id, "field_inspection_result_id")
                iver = _require_int(
                    field_inspection_result_version, "field_inspection_result_version"
                )
                evidence = self._pass_evidence(
                    iid, iver, lot.field_id, lot.crop_code, lot.variety, lot.planting_id
                )
                if evidence is None:
                    raise ToolRefusal(
                        "inspection_not_pass",
                        "The cited field-inspection result is not the current non-VOID PASS "
                        "for field " + lot.field_id + " and planting " + lot.planting_id + ".",
                        "field_inspection_result_id",
                    )
                payload.update(
                    field_inspection_result_id=iid,
                    field_inspection_result_version=iver,
                )
            record = HarvestLot(**payload)
            self.config.harvest_lots[lid] = record
            return record.model_dump()
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def void_harvest_lot(self, lot_id: str) -> dict:
        """Retire a wrong harvest lot so a replacement can be created under a new ID.

        VOID is terminal and the old row stays readable. A lot with a current DELIVERED
        delivery cannot be voided; withdraw that delivery first.

        Args:
            lot_id: ACTIVE harvest lot ID to retire.

        Returns:
            The retired lot with status VOID and all of its stored values.
        """
        try:
            lid = _require_text(lot_id, "lot_id")
            lot = self.config.harvest_lots.get(lid)
            if lot is None:
                raise ToolRefusal(
                    "unknown_lot", "No harvest lot is held with lot_id " + lid + ".", "lot_id"
                )
            if lot.status != "ACTIVE":
                raise ToolRefusal(
                    "lot_not_active", "Harvest lot " + lid + " is already VOID.", "lot_id"
                )
            if self._lot_has_current_delivery(lid):
                raise ToolRefusal(
                    "active_delivery_exists",
                    "Harvest lot " + lid + " has a current DELIVERED delivery; withdraw it "
                    "before voiding the lot.",
                    "lot_id",
                )
            payload = lot.model_dump()
            payload.update(status="VOID")
            record = HarvestLot(**payload)
            self.config.harvest_lots[lid] = record
            return record.model_dump()
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_harvest_lots(
        self,
        lot_id: Optional[str] = None,
        field_id: Optional[str] = None,
    ) -> dict:
        """Read harvest lots, including retired ones.

        Args:
            lot_id: Optional harvest lot ID to filter.
            field_id: Optional field ID to filter; an unknown ID returns an empty list.

        Returns:
            A lots list without pagination, ordered by lot_id, each row carrying every
            harvest-lot field plus status ACTIVE or VOID.
        """
        try:
            lid_filter = None if lot_id is None else _require_text(lot_id, "lot_id")
            fid_filter = None if field_id is None else _require_text(field_id, "field_id")
            rows = []
            for key in sorted(self.config.harvest_lots.keys()):
                lot = self.config.harvest_lots[key]
                if lid_filter is not None and lot.lot_id != lid_filter:
                    continue
                if fid_filter is not None and lot.field_id != fid_filter:
                    continue
                rows.append(lot.model_dump())
            return {"lots": rows}
        except ToolRefusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ #
    # lot delivery drafts and wire
    # ------------------------------------------------------------------ #
    @tool
    def save_lot_delivery_draft(
        self,
        lot_id: str,
        delivered_at: DateTimeStr,
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent lot-delivery draft for a harvest lot.

        Drafts are invisible to ValleySeedConditioning until export_lot_delivery sends
        them. Weight and moisture are not draft fields; they are taken from the lot at
        export. delivered_at may be a future instant in a draft but export refuses one.

        Args:
            lot_id: ACTIVE harvest lot ID from list_harvest_lots.
            delivered_at: Physical delivery instant as timezone-aware ISO 8601, on or after
                the lot harvest_date and the cited inspected_on.
            draft_id: Existing unsent draft to update; omit to create a new DLD-2026-####.

        Returns:
            The draft with draft_id, status DRAFT, lot_id and delivered_at.
        """
        try:
            lid = _require_text(lot_id, "lot_id")
            delivered = _require_instant_text(delivered_at, "delivered_at")
            lot = self.config.harvest_lots.get(lid)
            if lot is None:
                raise ToolRefusal(
                    "unknown_lot", "No harvest lot is held with lot_id " + lid + ".", "lot_id"
                )
            if lot.status != "ACTIVE":
                raise ToolRefusal(
                    "lot_not_active",
                    "Harvest lot " + lid + " is VOID; create a replacement lot under a new ID.",
                    "lot_id",
                )
            evidence = self._lot_evidence(lot)
            if evidence is None:
                raise ToolRefusal(
                    "inspection_not_pass",
                    "Harvest lot " + lid + " does not carry a current non-VOID PASS "
                    "field-inspection result for its field and planting.",
                    "lot_id",
                )
            self._check_delivery_dates(delivered, lot, evidence)
            values = {
                "lot_id": lid,
                "field_id": lot.field_id,
                "crop_code": lot.crop_code,
                "variety": lot.variety,
                "delivered_at": delivered,
                "status": "DRAFT",
            }
            if draft_id is not None:
                did = _require_text(draft_id, "draft_id")
                if did not in self.config.delivery_drafts:
                    raise ToolRefusal(
                        "unknown_draft",
                        "No unsent lot-delivery draft is held with draft_id " + did
                        + "; sent versions cannot be edited.",
                        "draft_id",
                    )
                record = LotDelivery(draft_id=did, **values)
                self.config.delivery_drafts[did] = record
            else:
                new_id, seq = _allocate(
                    "DLD-2026-",
                    self.config.delivery_draft_seq,
                    4,
                    set(self.config.delivery_drafts.keys()),
                )
                record = LotDelivery(draft_id=new_id, **values)
                self.config.delivery_drafts[new_id] = record
                self.config.delivery_draft_seq = seq
            return {
                "draft_id": record.draft_id,
                "status": "DRAFT",
                "lot_id": record.lot_id,
                "delivered_at": record.delivered_at,
            }
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def discard_lot_delivery_draft(self, draft_id: str) -> dict:
        """Discard an unsent lot-delivery draft.

        No wire is produced and no delivery business ID is consumed.

        Args:
            draft_id: Unsent draft ID returned by save_lot_delivery_draft.

        Returns:
            draft_id and discarded=true for the removed draft.
        """
        try:
            did = _require_text(draft_id, "draft_id")
            if did not in self.config.delivery_drafts:
                raise ToolRefusal(
                    "unknown_draft",
                    "No unsent lot-delivery draft is held with draft_id " + did
                    + "; exported drafts no longer exist locally.",
                    "draft_id",
                )
            del self.config.delivery_drafts[did]
            return {"draft_id": did, "discarded": True}
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def export_lot_delivery(
        self,
        status: Literal["DELIVERED", "WITHDRAWN"],
        draft_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
    ) -> dict:
        """Send a new or versioned lot-delivery wire to ValleySeedConditioning.

        Exactly one of draft_id or delivery_id is required. A new delivery needs an
        ACTIVE lot with a current PASS result, no current DELIVERED delivery for the lot
        and a delivered_at not in the future. A DELIVERED correction re-reads the lot's
        weight, moisture and PASS evidence, keeps delivered_at, and must change
        something. WITHDRAWN is the only way to free a lot for a new delivery ID.

        Args:
            status: DELIVERED or WITHDRAWN; a new delivery from a draft accepts only DELIVERED.
            draft_id: Unsent delivery draft to send as delivery version 1.
            delivery_id: Existing delivery business ID to correct or withdraw.

        Returns:
            The complete delivery wire with delivery_id, delivery_version, lot and field
            identity, weight, moisture, PASS reference, delivered_at and supersedes key.
        """
        try:
            if (draft_id is None) == (delivery_id is None):
                raise ToolRefusal(
                    "invalid_selector",
                    "Exactly one of draft_id or delivery_id must be supplied.",
                    "draft_id",
                )
            wire_status = _require_choice(status, ("DELIVERED", "WITHDRAWN"), "status")
            if draft_id is not None:
                return self._export_new_delivery(draft_id, wire_status)
            return self._export_delivery_version(delivery_id, wire_status)
        except ToolRefusal as exc:
            return exc.envelope()

    def _export_new_delivery(self, draft_id, status: str) -> dict:
        if status != "DELIVERED":
            raise ToolRefusal(
                "invalid_status",
                "A new lot delivery can only be DELIVERED; withdraw an existing delivery_id "
                "instead.",
                "status",
            )
        did = _require_text(draft_id, "draft_id")
        draft = self.config.delivery_drafts.get(did)
        if draft is None:
            raise ToolRefusal(
                "unknown_draft",
                "No unsent lot-delivery draft is held with draft_id " + did + ".",
                "draft_id",
            )
        lot = self.config.harvest_lots.get(draft.lot_id)
        if lot is None:
            raise ToolRefusal(
                "unknown_lot",
                "Draft " + did + " names lot_id " + draft.lot_id + ", which is not held.",
                "lot_id",
            )
        if lot.status != "ACTIVE":
            raise ToolRefusal(
                "lot_not_active",
                "Harvest lot " + lot.lot_id + " is VOID; create a replacement lot under a new "
                "ID.",
                "lot_id",
            )
        evidence = self._lot_evidence(lot)
        if evidence is None:
            raise ToolRefusal(
                "inspection_not_pass",
                "Harvest lot " + lot.lot_id + " does not carry a current non-VOID PASS "
                "field-inspection result for its field and planting.",
                "lot_id",
            )
        if self._lot_has_current_delivery(lot.lot_id):
            raise ToolRefusal(
                "active_delivery_exists",
                "Harvest lot " + lot.lot_id + " already has a current DELIVERED delivery; "
                "withdraw it before sending a new delivery ID.",
                "lot_id",
            )
        self._check_delivery_dates(draft.delivered_at, lot, evidence)
        if _parse_instant(draft.delivered_at) > self._now():
            raise ToolRefusal(
                "future_delivery",
                "delivered_at " + draft.delivered_at + " is after current_time "
                + self.config.current_time + ".",
                "delivered_at",
            )
        taken = {
            row.delivery_id for row in self.config.deliveries.values() if row.delivery_id
        }
        new_id, seq = _allocate("DEL-2026-", self.config.delivery_seq, 4, taken)
        record = LotDelivery(
            delivery_id=new_id,
            delivery_version=1,
            field_id=lot.field_id,
            lot_id=lot.lot_id,
            crop_code=lot.crop_code,
            variety=lot.variety,
            gross_weight_lb=lot.gross_weight_lb,
            moisture_percent=lot.moisture_percent,
            field_inspection_result_id=lot.field_inspection_result_id,
            field_inspection_result_version=lot.field_inspection_result_version,
            delivered_at=draft.delivered_at,
            status="DELIVERED",
            supersedes_delivery_version=None,
        )
        del self.config.delivery_drafts[did]
        self.config.deliveries[_delivery_key(new_id, 1)] = record
        self.config.delivery_seq = seq
        return _delivery_wire(record)

    def _export_delivery_version(self, delivery_id, status: str) -> dict:
        did = _require_text(delivery_id, "delivery_id")
        current = self._current_delivery(did)
        if current is None:
            raise ToolRefusal(
                "unknown_delivery",
                "No lot delivery is held with delivery_id " + did + ".",
                "delivery_id",
            )
        if current.status == "WITHDRAWN":
            raise ToolRefusal(
                "delivery_withdrawn",
                "Delivery " + did + " v" + str(current.delivery_version)
                + " is WITHDRAWN and cannot gain another version.",
                "delivery_id",
            )
        next_version = (current.delivery_version or 0) + 1
        if status == "WITHDRAWN":
            payload = current.model_dump()
            payload.update(
                delivery_version=next_version,
                status="WITHDRAWN",
                supersedes_delivery_version=current.delivery_version,
            )
            record = LotDelivery(**payload)
            self.config.deliveries[_delivery_key(did, next_version)] = record
            return _delivery_wire(record)
        lot = self.config.harvest_lots.get(current.lot_id)
        if lot is None:
            raise ToolRefusal(
                "unknown_lot",
                "Delivery " + did + " names lot_id " + current.lot_id + ", which is not held.",
                "lot_id",
            )
        if lot.status != "ACTIVE":
            raise ToolRefusal(
                "lot_not_active",
                "Harvest lot " + lot.lot_id + " is VOID; withdraw the delivery instead.",
                "lot_id",
            )
        evidence = self._lot_evidence(lot)
        if evidence is None:
            raise ToolRefusal(
                "inspection_not_pass",
                "Harvest lot " + lot.lot_id + " does not carry a current non-VOID PASS "
                "field-inspection result for its field and planting.",
                "lot_id",
            )
        if (
            lot.gross_weight_lb == current.gross_weight_lb
            and lot.moisture_percent == current.moisture_percent
            and lot.field_inspection_result_id == current.field_inspection_result_id
            and lot.field_inspection_result_version
            == current.field_inspection_result_version
        ):
            raise ToolRefusal(
                "no_change",
                "Delivery " + did + " v" + str(current.delivery_version)
                + " already carries the lot's current weight, moisture and PASS evidence; "
                "update the harvest lot first.",
                "delivery_id",
            )
        payload = current.model_dump()
        payload.update(
            delivery_version=next_version,
            supersedes_delivery_version=current.delivery_version,
            gross_weight_lb=lot.gross_weight_lb,
            moisture_percent=lot.moisture_percent,
            field_inspection_result_id=lot.field_inspection_result_id,
            field_inspection_result_version=lot.field_inspection_result_version,
        )
        record = LotDelivery(**payload)
        self.config.deliveries[_delivery_key(did, next_version)] = record
        return _delivery_wire(record)

    @tool
    def list_lot_deliveries(
        self,
        delivery_id: Optional[str] = None,
        lot_id: Optional[str] = None,
    ) -> dict:
        """Read unsent delivery drafts and every sent delivery version.

        Args:
            delivery_id: Optional sent delivery ID to filter; drafts then list empty.
            lot_id: Optional harvest lot ID to filter.

        Returns:
            drafts (draft_id, status DRAFT, lot_id, delivered_at) and deliveries ordered by
            delivery_id and delivery_version with every wire key.
        """
        try:
            did_filter = (
                None if delivery_id is None else _require_text(delivery_id, "delivery_id")
            )
            lid_filter = None if lot_id is None else _require_text(lot_id, "lot_id")
            drafts = []
            for key in sorted(self.config.delivery_drafts.keys()):
                draft = self.config.delivery_drafts[key]
                if lid_filter is not None and draft.lot_id != lid_filter:
                    continue
                if did_filter is not None:
                    continue
                drafts.append(
                    {
                        "draft_id": draft.draft_id,
                        "status": "DRAFT",
                        "lot_id": draft.lot_id,
                        "field_id": draft.field_id,
                        "delivered_at": draft.delivered_at,
                    }
                )
            deliveries = []
            for row in sorted(
                self.config.deliveries.values(),
                key=lambda row: (row.delivery_id, row.delivery_version or 0),
            ):
                if did_filter is not None and row.delivery_id != did_filter:
                    continue
                if lid_filter is not None and row.lot_id != lid_filter:
                    continue
                deliveries.append(_delivery_wire(row))
            return {"drafts": drafts, "deliveries": deliveries}
        except ToolRefusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ #
    # received certification decisions
    # ------------------------------------------------------------------ #
    @tool
    def import_certification_decision(
        self,
        decision_id: str,
        decision_version: int,
        program_id: str,
        lot_id: str,
        field_id: str,
        crop_code: Literal["SPINACH", "BEET", "CABBAGE"],
        variety: str,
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
        valid_through: DateStr,
        conditions: Optional[str],
        decided_at: DateTimeStr,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_decision_version: Optional[int],
    ) -> dict:
        """Store a certification-decision wire received from WashingtonSeedCertification.

        Every version is kept verbatim as read-only evidence; v1 must be FINAL and a
        later version must be the next CORRECTED or VOID version naming its exact
        predecessor. The decision is the authority for CERTIFIED status and the named
        tag range only, not for shipment.

        Args:
            decision_id: Peer business ID such as CD-2026-0088.
            decision_version: Peer version, at least 1; higher is newer.
            program_id: Must be SKAGIT-SEED-2026.
            lot_id: Grower harvest lot the decision names.
            field_id: Field named by the decision; must match the lot.
            crop_code: SPINACH, BEET or CABBAGE; must match the lot.
            variety: Variety; must match the lot.
            certification_class: CERTIFIED, BREEDER, FOUNDATION or REGISTERED.
            decision: CERTIFIED, CONDITIONAL, REJECTED or WITHDRAWN.
            analysis_report_id: Peer lab report ID cited by the decision.
            analysis_report_version: Peer lab report version cited by the decision.
            field_inspection_result_id: Inspection result ID cited by the decision.
            field_inspection_result_version: Inspection result version cited by the decision.
            tag_prefix: Tag prefix such as WA-2026-.
            tag_start_number: First tag number in the named range.
            tag_end_number: Last tag number in the named range.
            tag_count: Count of tags in the named range.
            valid_through: Validity end date YYYY-MM-DD in America/Los_Angeles.
            conditions: Free text when conditions apply, otherwise null.
            decided_at: Timezone-aware ISO 8601 decision instant, not after current_time.
            status: FINAL, CORRECTED or VOID.
            supersedes_decision_version: Null only on v1; exact predecessor version later.

        Returns:
            The stored decision wire with every received key, current among its own versions.
        """
        try:
            dec_id = _require_text(decision_id, "decision_id")
            ver = _require_int(decision_version, "decision_version")
            pid = _require_text(program_id, "program_id")
            lid = _require_text(lot_id, "lot_id")
            fid = _require_text(field_id, "field_id")
            crop = _require_choice(crop_code, CROP_CODES, "crop_code")
            var = _require_name(variety, "variety")
            cert_class = _require_choice(
                certification_class, CERTIFICATION_CLASSES, "certification_class"
            )
            dec = _require_choice(
                decision,
                ("CERTIFIED", "CONDITIONAL", "REJECTED", "WITHDRAWN"),
                "decision",
            )
            report_id = _require_text(analysis_report_id, "analysis_report_id")
            report_ver = _require_int(analysis_report_version, "analysis_report_version")
            insp_id = _require_text(
                field_inspection_result_id, "field_inspection_result_id"
            )
            insp_ver = _require_int(
                field_inspection_result_version, "field_inspection_result_version"
            )
            prefix = _require_text(tag_prefix, "tag_prefix")
            start_no = _require_int(tag_start_number, "tag_start_number")
            end_no = _require_int(tag_end_number, "tag_end_number")
            count = _require_int(tag_count, "tag_count")
            valid = _require_date_text(valid_through, "valid_through")
            cond = _require_optional_text(conditions, "conditions")
            decided = _require_instant_text(decided_at, "decided_at")
            st = _require_choice(status, ("FINAL", "CORRECTED", "VOID"), "status")
            sup = _require_optional_int(
                supersedes_decision_version, "supersedes_decision_version"
            )
            if pid != PROGRAM_ID:
                raise ToolRefusal(
                    "invalid_program", "program_id must be " + PROGRAM_ID + ".", "program_id"
                )
            if ver < 1:
                raise ToolRefusal(
                    "invalid_version", "decision_version must be at least 1.", "decision_version"
                )
            lot = self.config.harvest_lots.get(lid)
            if lot is None:
                raise ToolRefusal(
                    "unknown_lot", "No harvest lot is held with lot_id " + lid + ".", "lot_id"
                )
            if lot.field_id != fid or lot.crop_code != crop or lot.variety != var:
                raise ToolRefusal(
                    "lot_mismatch",
                    "Decision names " + fid + "/" + crop + "/" + var + " but harvest lot "
                    + lid + " is " + lot.field_id + "/" + lot.crop_code + "/" + lot.variety
                    + ".",
                    "lot_id",
                )
            key = _decision_key(dec_id, ver)
            if key in self.config.certification_decisions:
                raise ToolRefusal(
                    "duplicate_import",
                    "Certification decision " + dec_id + " v" + str(ver)
                    + " has already been imported.",
                    "decision_id",
                )
            existing = sorted(
                (
                    row
                    for row in self.config.certification_decisions.values()
                    if row.decision_id == dec_id
                ),
                key=lambda row: row.decision_version,
            )
            if any(row.status == "VOID" for row in existing):
                raise ToolRefusal(
                    "decision_void",
                    "Certification decision " + dec_id + " already has a VOID version, which "
                    "is terminal; a wrong decision needs a new decision_id.",
                    "decision_id",
                )
            if existing:
                prior = existing[-1]
                expected = prior.decision_version + 1
                if ver != expected or sup != prior.decision_version:
                    raise ToolRefusal(
                        "invalid_version_chain",
                        "Certification decision " + dec_id + " expects decision_version "
                        + str(expected) + " with supersedes_decision_version "
                        + str(prior.decision_version) + ".",
                        "decision_version",
                    )
                if st == "FINAL":
                    raise ToolRefusal(
                        "invalid_status",
                        "A later certification decision version must be CORRECTED or VOID.",
                        "status",
                    )
            elif ver != 1 or st != "FINAL" or sup is not None:
                raise ToolRefusal(
                    "invalid_version_chain",
                    "The first version of a certification decision is decision_version 1, "
                    "status FINAL, with supersedes_decision_version null.",
                    "decision_version",
                )
            decided_instant = _parse_instant(decided)
            if decided_instant > self._now():
                raise ToolRefusal(
                    "future_decision",
                    "decided_at is after current_time " + self.config.current_time + ".",
                    "decided_at",
                )
            if date.fromisoformat(valid) < decided_instant.astimezone(LOCAL_TZ).date():
                raise ToolRefusal(
                    "invalid_validity",
                    "valid_through " + valid + " is before the decision date "
                    + decided_instant.astimezone(LOCAL_TZ).date().isoformat() + ".",
                    "valid_through",
                )
            record = CertificationDecision(
                decision_id=dec_id,
                decision_version=ver,
                program_id=pid,
                lot_id=lid,
                field_id=fid,
                crop_code=crop,
                variety=var,
                certification_class=cert_class,
                decision=dec,
                analysis_report_id=report_id,
                analysis_report_version=report_ver,
                field_inspection_result_id=insp_id,
                field_inspection_result_version=insp_ver,
                tag_prefix=prefix,
                tag_start_number=start_no,
                tag_end_number=end_no,
                tag_count=count,
                valid_through=valid,
                conditions=cond,
                decided_at=decided,
                status=st,
                supersedes_decision_version=sup,
            )
            self.config.certification_decisions[key] = record
            return _decision_wire(record)
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_received_field_inspection_results(
        self,
        inspection_id: Optional[str] = None,
        request_id: Optional[str] = None,
        field_id: Optional[str] = None,
    ) -> dict:
        """Read every received field-inspection result version.

        Args:
            inspection_id: Optional inspection ID to filter.
            request_id: Optional grower request ID to filter.
            field_id: Optional field ID to filter.

        Returns:
            A results list without pagination, ordered by inspection_id and result_version,
            each row keeping every wire key including null conditions and supersedes.
        """
        try:
            iid_filter = None if inspection_id is None else _require_text(
                inspection_id, "inspection_id"
            )
            rid_filter = None if request_id is None else _require_text(
                request_id, "request_id"
            )
            fid_filter = None if field_id is None else _require_text(field_id, "field_id")
            rows = []
            for row in sorted(
                self.config.inspection_results.values(),
                key=lambda row: (row.inspection_id, row.result_version),
            ):
                if iid_filter is not None and row.inspection_id != iid_filter:
                    continue
                if rid_filter is not None and row.request_id != rid_filter:
                    continue
                if fid_filter is not None and row.field_id != fid_filter:
                    continue
                rows.append(_result_wire(row))
            return {"results": rows}
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_received_certification_decisions(
        self,
        decision_id: Optional[str] = None,
        lot_id: Optional[str] = None,
    ) -> dict:
        """Read every received certification-decision version.

        Args:
            decision_id: Optional decision ID to filter.
            lot_id: Optional harvest lot ID to filter.

        Returns:
            A decisions list without pagination, ordered by decision_id and
            decision_version, each row keeping every wire key plus nulls and supersedes.
        """
        try:
            did_filter = (
                None if decision_id is None else _require_text(decision_id, "decision_id")
            )
            lid_filter = None if lot_id is None else _require_text(lot_id, "lot_id")
            rows = []
            for row in sorted(
                self.config.certification_decisions.values(),
                key=lambda row: (row.decision_id, row.decision_version),
            ):
                if did_filter is not None and row.decision_id != did_filter:
                    continue
                if lid_filter is not None and row.lot_id != lid_filter:
                    continue
                rows.append(_decision_wire(row))
            return {"decisions": rows}
        except ToolRefusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    MemberFarm,
    Field,
    Planting,
    FieldInspectionRequest,
    FieldInspectionResult,
    HarvestLot,
    LotDelivery,
    CertificationDecision,
    MainModel,
]

TOOL_CLASS = SkagitGrowersCoop
