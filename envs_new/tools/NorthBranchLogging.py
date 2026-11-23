"""North Branch Logging harvest-supervisor console for the 2026 Cold Brook Tract 7 timber sale."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

try:  # pragma: no cover - tzdata ships with the runtime image
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Shared reference data
# --------------------------------------------------------------------------------------

SPECIES_CATALOG: Dict[str, str] = {
    "SPF": "spruce-pine-fir",
    "HEM": "eastern hemlock",
    "HWD": "hardwood",
    "WP": "white pine",
}

PRODUCT_CATALOG: Dict[str, str] = {
    "SAWLOG": "sawlog",
    "PULP": "pulpwood",
    "VENEER": "veneer",
}

FIXED_SALE_ID = "TS-2026-014"
FIXED_TRACT_ID = "MR-07"
FIXED_LANDOWNER_ID = "OWN-0042"
FIXED_LOGGER_ID = "LOG-0018"
FIXED_HAULER_ID = "HAUL-0009"
FIXED_MILL_ID = "MILL-0003"

FELLING_ID_PREFIX = "FEL-2026-"
LOAD_TICKET_ID_PREFIX = "LT-2026-"
PRODUCTION_REPORT_ID_PREFIX = "PR-2026-"

STREAM_BUFFER_WARNING = (
    "The town's 50-foot uncut buffer condition along Cold Brook was not acknowledged for this felling."
)
SOIL_SUSPENSION_WARNING = (
    "The town's saturated-soils suspension condition was not acknowledged for this felling."
)


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------


class _ToolError(Exception):
    """Internal refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    @property
    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _refusal_from_validation(exc: ValidationError) -> dict:
    first = exc.errors()[0]
    location = ".".join(str(part) for part in first.get("loc", ()) if part != "__root__")
    message = first.get("msg", "invalid value")
    error: Dict[str, str] = {"code": "INVALID_ARGUMENT", "message": f"{location or 'record'}: {message}"}
    if location:
        error["field"] = location
    return {"error": error}


def _one_decimal(value: float, field: str) -> float:
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError(f"{field} must be a finite number")
    if number.as_tuple().exponent < -1:
        raise ValueError(f"{field} must use at most one decimal place")
    if number <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return float(number)


def _parse_ts(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp string.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp such as 2026-06-18T12:30:00Z.",
            field,
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_date(value: str, field: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("INVALID_DATE", f"{field} must be a calendar date string YYYY-MM-DD.", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise _ToolError(
            "INVALID_DATE",
            f"{field} must be a real calendar date in YYYY-MM-DD form, for example 2026-06-18.",
            field,
        ) from exc


def _ensure_ts(value: str, field: str) -> str:
    """Validate a timestamp inside a model validator, raising ValueError instead of a tool refusal."""
    try:
        _parse_ts(value, field)
    except _ToolError as exc:
        raise ValueError(exc.message) from exc
    return value


def _fmt_ts(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _expect_str(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _expect_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be true or false.", field)
    return value


def _expect_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be {minimum} or greater.", field)
    return value


def _expect_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    return number


def _expect_str_list(value: object, field: str) -> List[str]:
    if not isinstance(value, list) or not value:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty list of strings.", field)
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _ToolError("INVALID_ARGUMENT", f"{field} must contain only non-empty strings.", field)
    return list(value)


def _wo_key(work_order_id: str, version: int) -> str:
    return f"{work_order_id}@v{version}"


def _felling_key(felling_id: str, version: int) -> str:
    return f"{felling_id}@v{version}"


def _ticket_key(load_ticket_id: str, version: int) -> str:
    return f"{load_ticket_id}@v{version}"


def _report_key(production_report_id: str, version: int) -> str:
    return f"{production_report_id}@v{version}"


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------


class HarvestWorkOrder(BaseModel):
    """Work-order version received from Cold Brook Forestry; stored verbatim, never edited."""

    work_order_id: str = Field(description="Work-order business identifier, e.g. WO-2026-014.")
    version: int = Field(ge=1, description="Work-order version; the highest version for the identifier is current.")
    sale_id: Literal["TS-2026-014"] = Field(description="Timber-sale identifier, fixed as TS-2026-014.")
    tract_id: Literal["MR-07"] = Field(description="Tract identifier, fixed as MR-07.")
    landowner_id: Literal["OWN-0042"] = Field(description="Landowner identifier, fixed as OWN-0042.")
    logger_id: Literal["LOG-0018"] = Field(description="Logger identifier, fixed as LOG-0018.")
    intent_id: str = Field(description="Town intent-to-cut identifier cited by the work order.")
    intent_version: int = Field(ge=1, description="Version of the cited intent-to-cut record.")
    intent_decision_id: str = Field(description="Town decision identifier cited by the work order.")
    intent_decision_version: int = Field(ge=1, description="Version of the cited town decision.")
    work_order_status: Literal["ACTIVE", "WITHDRAWN"] = Field(
        description="ACTIVE authorizes new felling and new load-ticket issuance; WITHDRAWN retires that authority."
    )
    start_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Inclusive harvest-window start calendar date in America/New_York.",
    )
    end_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Inclusive harvest-window end calendar date in America/New_York.",
    )
    acres: float = Field(gt=0, description="Authorized sale area in decimal acres to one decimal place.")
    species_codes: List[Literal["SPF", "HEM", "HWD", "WP"]] = Field(
        min_length=1, description="Authorized species codes drawn from the shared catalog."
    )
    product_codes: List[Literal["SAWLOG", "PULP", "VENEER"]] = Field(
        min_length=1, description="Authorized product codes drawn from the shared catalog."
    )
    issued_at: str = Field(description="ISO 8601 UTC timestamp when this work-order version was issued.")

    @field_validator("start_date", "end_date")
    @classmethod
    def _check_calendar_date(cls, value: str) -> str:
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("must be a real calendar date in YYYY-MM-DD form") from exc
        return value

    @field_validator("acres")
    @classmethod
    def _check_acres(cls, value: float) -> float:
        return _one_decimal(value, "acres")

    @field_validator("species_codes")
    @classmethod
    def _check_species_unique(cls, value: List[str]) -> List[str]:
        if len(set(value)) != len(value):
            raise ValueError("species_codes must not repeat a code")
        return value

    @field_validator("product_codes")
    @classmethod
    def _check_products_unique(cls, value: List[str]) -> List[str]:
        if len(set(value)) != len(value):
            raise ValueError("product_codes must not repeat a code")
        return value

    @field_validator("issued_at")
    @classmethod
    def _check_issued_at(cls, value: str) -> str:
        return _ensure_ts(value, "issued_at")

    @model_validator(mode="after")
    def _check_window(self) -> "HarvestWorkOrder":
        if date.fromisoformat(self.end_date) < date.fromisoformat(self.start_date):
            raise ValueError("end_date must be on or after start_date")
        return self


class FellingRecord(BaseModel):
    """Local harvest-supervisor record of felling at a cut block; versioned, VOID is terminal."""

    felling_id: str = Field(description="Local felling business identifier, e.g. FEL-2026-0001.")
    felling_version: int = Field(ge=1, description="Felling version; the highest version is current.")
    work_order_id: str = Field(description="Work-order identifier captured when this version was recorded.")
    work_order_version: int = Field(ge=1, description="Work-order version captured as this felling's authority.")
    cut_block_ref: str = Field(description="Operator's landing or cut-block label.")
    acres_covered: float = Field(gt=0, description="Decimal acres covered by the felling, one decimal place.")
    species_codes: List[Literal["SPF", "HEM", "HWD", "WP"]] = Field(
        min_length=1, description="Species felled in the block; unique subset of the captured work order's species."
    )
    felled_at: str = Field(description="ISO 8601 UTC felling timestamp.")
    stream_buffer_respected: bool = Field(
        description="Operator acknowledgement of the town's 50-foot uncut stream-buffer condition."
    )
    soils_saturated_suspension: bool = Field(
        description="Operator acknowledgement of the town's saturated-soils suspension condition."
    )
    record_status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or VOID; VOID is terminal for the felling_id.")
    voided_at: Optional[str] = Field(default=None, description="ISO 8601 UTC void timestamp; null unless VOID.")

    @field_validator("acres_covered")
    @classmethod
    def _check_acres(cls, value: float) -> float:
        return _one_decimal(value, "acres_covered")

    @field_validator("species_codes")
    @classmethod
    def _check_species_unique(cls, value: List[str]) -> List[str]:
        if len(set(value)) != len(value):
            raise ValueError("species_codes must not repeat a code")
        return value

    @field_validator("felled_at")
    @classmethod
    def _check_felled_at(cls, value: str) -> str:
        return _ensure_ts(value, "felled_at")

    @field_validator("voided_at")
    @classmethod
    def _check_voided_at(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            return _ensure_ts(value, "voided_at")
        return value

    @model_validator(mode="after")
    def _check_void_pair(self) -> "FellingRecord":
        if self.record_status == "VOID" and self.voided_at is None:
            raise ValueError("voided_at is required when record_status is VOID")
        if self.record_status == "ACTIVE" and self.voided_at is not None:
            raise ValueError("voided_at must be null when record_status is ACTIVE")
        return self


class LoadTicket(BaseModel):
    """Versioned load ticket issued to Contoocook Hauling; the twelve wire fields plus local audit detail."""

    load_ticket_id: str = Field(description="Load-ticket business identifier, e.g. LT-2026-0001.")
    ticket_version: int = Field(ge=1, description="Load-ticket version; the highest version is current.")
    sale_id: Literal["TS-2026-014"] = Field(description="Sale identifier copied from the captured work order.")
    tract_id: Literal["MR-07"] = Field(description="Tract identifier copied from the captured work order.")
    logger_id: Literal["LOG-0018"] = Field(description="Logger identifier copied from the captured work order.")
    hauler_id: Literal["HAUL-0009"] = Field(description="Hauler receiving the load; HAUL-0009 in this scope.")
    mill_id: Literal["MILL-0003"] = Field(description="Destination mill; MILL-0003 in this scope.")
    species_code: Literal["SPF", "HEM", "HWD", "WP"] = Field(description="Shared species code for the load.")
    product_code: Literal["SAWLOG", "PULP", "VENEER"] = Field(description="Shared product code for the load.")
    volume_bf: int = Field(gt=0, description="Logger-declared integer board feet under the International 1/4-inch rule.")
    loaded_at: str = Field(description="ISO 8601 UTC loading timestamp, retained verbatim in the wire.")
    load_status: Literal["LOADED", "VOID"] = Field(description="LOADED or VOID.")
    felling_id: str = Field(description="Local felling link; not part of the shared load-ticket wire.")
    felling_version: int = Field(ge=1, description="Felling version captured when this ticket version was exported.")
    work_order_id: str = Field(description="Captured work-order identifier used to validate this ticket.")
    work_order_version: int = Field(ge=1, description="Captured work-order version used to validate this ticket.")
    released_to_carrier_at: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC departure from the landing; null until released and blocking a VOID once set.",
    )

    @field_validator("loaded_at")
    @classmethod
    def _check_loaded_at(cls, value: str) -> str:
        return _ensure_ts(value, "loaded_at")

    @field_validator("released_to_carrier_at")
    @classmethod
    def _check_released_at(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            return _ensure_ts(value, "released_to_carrier_at")
        return value


class ProductionReport(BaseModel):
    """Versioned weekly production report exported to Cold Brook Forestry."""

    production_report_id: str = Field(description="Production-report business identifier, e.g. PR-2026-0001.")
    report_version: int = Field(ge=1, description="Report version; the highest version is current.")
    sale_id: Literal["TS-2026-014"] = Field(description="Sale identifier copied from the stored work order.")
    tract_id: Literal["MR-07"] = Field(description="Tract identifier copied from the stored work order.")
    logger_id: Literal["LOG-0018"] = Field(description="Logger identifier copied from the stored work order.")
    report_period_start: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Inclusive weekly period start calendar date in America/New_York.",
    )
    report_period_end: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Inclusive weekly period end calendar date in America/New_York.",
    )
    loads_dispatched: int = Field(ge=0, description="Count of current LOADED tickets whose loaded_at local date is in the period.")
    volume_bf: int = Field(ge=0, description="Sum of those current LOADED tickets' volume_bf.")
    weight_tons: float = Field(ge=0, description="Supervisor-supplied decimal US short tons to one decimal place.")
    report_status: Literal["SUBMITTED", "VOID"] = Field(description="SUBMITTED or VOID; VOID is terminal.")
    submitted_at: str = Field(description="ISO 8601 UTC timestamp of this report version's submission.")

    @field_validator("report_period_start", "report_period_end")
    @classmethod
    def _check_calendar_date(cls, value: str) -> str:
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("must be a real calendar date in YYYY-MM-DD form") from exc
        return value

    @field_validator("weight_tons")
    @classmethod
    def _check_weight(cls, value: float) -> float:
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError("weight_tons must be a finite number")
        if number.as_tuple().exponent < -1:
            raise ValueError("weight_tons must use at most one decimal place")
        if number < 0:
            raise ValueError("weight_tons must be zero or greater")
        return float(number)

    @field_validator("submitted_at")
    @classmethod
    def _check_submitted_at(cls, value: str) -> str:
        return _ensure_ts(value, "submitted_at")

    @model_validator(mode="after")
    def _check_period(self) -> "ProductionReport":
        if date.fromisoformat(self.report_period_end) < date.fromisoformat(self.report_period_start):
            raise ValueError("report_period_end must be on or after report_period_start")
        return self


def _opening_work_orders() -> Dict[str, HarvestWorkOrder]:
    """The work order Cold Brook Forestry issued at the shared opening instant."""
    work_order = HarvestWorkOrder(
        work_order_id="WO-2026-014",
        version=1,
        sale_id="TS-2026-014",
        tract_id="MR-07",
        landowner_id="OWN-0042",
        logger_id="LOG-0018",
        intent_id="ITC-2026-0031",
        intent_version=1,
        intent_decision_id="ITC-2026-0031-D1",
        intent_decision_version=1,
        work_order_status="ACTIVE",
        start_date="2026-06-15",
        end_date="2026-08-31",
        acres=42.5,
        species_codes=["SPF", "HEM", "HWD"],
        product_codes=["SAWLOG", "PULP"],
        issued_at="2026-06-15T11:00:00Z",
    )
    return {_wo_key(work_order.work_order_id, work_order.version): work_order}


class NorthBranchLoggingState(BaseModel):
    """Complete persistent state of the North Branch Logging console."""

    current_time: str = Field(
        default="2026-06-15T11:00:00Z",
        description="ISO 8601 UTC instant stamped on new records; runtime-owned clock.",
    )
    time_zone: Literal["America/New_York"] = Field(
        default="America/New_York",
        description="IANA time zone in which harvest-window and report-period calendar dates are evaluated.",
    )
    harvest_work_orders: Dict[str, HarvestWorkOrder] = Field(
        default_factory=_opening_work_orders,
        description="Imported work-order versions keyed as <work_order_id>@v<version>.",
    )
    felling_records: Dict[str, FellingRecord] = Field(
        default_factory=dict,
        description="Local felling versions keyed as <felling_id>@v<felling_version>.",
    )
    load_tickets: Dict[str, LoadTicket] = Field(
        default_factory=dict,
        description="Load-ticket versions keyed as <load_ticket_id>@v<ticket_version>.",
    )
    production_reports: Dict[str, ProductionReport] = Field(
        default_factory=dict,
        description="Production-report versions keyed as <production_report_id>@v<report_version>.",
    )


DATABASE_SCHEMA = [
    HarvestWorkOrder,
    FellingRecord,
    LoadTicket,
    ProductionReport,
    NorthBranchLoggingState,
]


AUTHORING_POLICY = {
    "seed": [
        "/harvest_work_orders",
        "/felling_records",
        "/load_tickets",
        "/production_reports",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/time_zone",
        "/harvest_work_orders/*/work_order_id",
        "/harvest_work_orders/*/version",
        "/felling_records/*/felling_id",
        "/felling_records/*/felling_version",
        "/load_tickets/*/load_ticket_id",
        "/load_tickets/*/ticket_version",
        "/production_reports/*/production_report_id",
        "/production_reports/*/report_version",
    ],
    "collections": {},
}


_COLLECTION_IDENTITY = {
    "harvest_work_orders": ("work_order_id", "version"),
    "felling_records": ("felling_id", "felling_version"),
    "load_tickets": ("load_ticket_id", "ticket_version"),
    "production_reports": ("production_report_id", "report_version"),
}


def _rows(state: dict, collection: str) -> Dict[str, dict]:
    rows = state.get(collection) or {}
    return rows if isinstance(rows, dict) else {}


def _highest(rows: Dict[str, dict], id_field: str, version_field: str) -> Dict[str, dict]:
    best: Dict[str, dict] = {}
    for row in rows.values():
        key = row.get(id_field)
        if key not in best or row.get(version_field, 0) > best[key].get(version_field, 0):
            best[key] = row
    return best


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for Seed/Advance authoring without mutating either mapping."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    for collection, (id_field, version_field) in _COLLECTION_IDENTITY.items():
        before_rows = _rows(before, collection)
        after_rows = _rows(after, collection)
        for key, row in before_rows.items():
            if key not in after_rows:
                raise ValueError(
                    f"{collection}['{key}'] is committed history and cannot be deleted; add a new version instead"
                )
            if mode == "advance" and after_rows[key] != row:
                raise ValueError(
                    f"{collection}['{key}'] is committed history and cannot be edited; add a new version instead"
                )
            kept = after_rows[key]
            if kept.get(id_field) != row.get(id_field) or kept.get(version_field) != row.get(version_field):
                raise ValueError(
                    f"{collection}['{key}'] must keep {id_field}={row.get(id_field)} and "
                    f"{version_field}={row.get(version_field)}; accepted key is "
                    f"{row.get(id_field)}@v{row.get(version_field)}"
                )
        for key, row in after_rows.items():
            expected = f"{row.get(id_field)}@v{row.get(version_field)}"
            if key != expected:
                raise ValueError(
                    f"{collection}['{key}'] must be keyed as {expected} so readers can look it up by identity and version"
                )

    work_orders = _rows(after, "harvest_work_orders")
    for key, row in work_orders.items():
        if (
            row.get("sale_id") != FIXED_SALE_ID
            or row.get("tract_id") != FIXED_TRACT_ID
            or row.get("landowner_id") != FIXED_LANDOWNER_ID
            or row.get("logger_id") != FIXED_LOGGER_ID
        ):
            raise ValueError(
                f"harvest_work_orders['{key}'] must be scoped to sale {FIXED_SALE_ID}, tract {FIXED_TRACT_ID}, "
                f"landowner {FIXED_LANDOWNER_ID} and logger {FIXED_LOGGER_ID}"
            )

    fellings = _rows(after, "felling_records")
    for key, row in fellings.items():
        order_key = f"{row.get('work_order_id')}@v{row.get('work_order_version')}"
        if order_key not in work_orders:
            raise ValueError(
                f"felling_records['{key}'] cites work order {order_key}, which is not stored; "
                f"import {row.get('work_order_id')} version {row.get('work_order_version')} first"
            )
        scope = work_orders[order_key].get("species_codes") or []
        outside = [code for code in (row.get("species_codes") or []) if code not in scope]
        if outside:
            raise ValueError(
                f"felling_records['{key}'] species_codes {outside} are outside work order {order_key} scope {scope}"
            )

    current_fellings = _highest(fellings, "felling_id", "felling_version")
    felled_acres: Dict[str, Decimal] = {}
    for row in current_fellings.values():
        if row.get("record_status") != "ACTIVE":
            continue
        order_key = f"{row.get('work_order_id')}@v{row.get('work_order_version')}"
        felled_acres[order_key] = felled_acres.get(order_key, Decimal("0")) + Decimal(str(row.get("acres_covered", 0)))
    for order_key, total in felled_acres.items():
        order = work_orders.get(order_key)
        if order is None:
            continue
        if total > Decimal(str(order.get("acres", 0))):
            raise ValueError(
                f"current ACTIVE felling acreage {total} exceeds work order {order_key} authorized acres "
                f"{order.get('acres')}; reduce acres_covered or void a felling"
            )

    load_tickets = _rows(after, "load_tickets")
    for key, row in load_tickets.items():
        order_key = f"{row.get('work_order_id')}@v{row.get('work_order_version')}"
        if order_key not in work_orders:
            raise ValueError(
                f"load_tickets['{key}'] cites work order {order_key}, which is not stored; "
                f"import {row.get('work_order_id')} version {row.get('work_order_version')} first"
            )
        if row.get("load_status") == "LOADED":
            felling_key = f"{row.get('felling_id')}@v{row.get('felling_version')}"
            if felling_key not in fellings:
                raise ValueError(
                    f"load_tickets['{key}'] cites felling {felling_key}, which is not stored; "
                    f"record that felling or re-point the ticket to a stored felling version"
                )

    current_orders = _highest(work_orders, "work_order_id", "version")
    newest_order: Optional[dict] = None
    for row in current_orders.values():
        if newest_order is None or (row.get("version", 0), row.get("work_order_id", "")) > (
            newest_order.get("version", 0),
            newest_order.get("work_order_id", ""),
        ):
            newest_order = row
    if newest_order is not None:
        for key, row in _rows(after, "production_reports").items():
            for field in ("sale_id", "tract_id", "logger_id"):
                if row.get(field) != newest_order.get(field):
                    raise ValueError(
                        f"production_reports['{key}'] {field} is {row.get(field)}; accepted value is "
                        f"{newest_order.get(field)} from work order "
                        f"{newest_order.get('work_order_id')} version {newest_order.get('version')}"
                    )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class NorthBranchLogging:
    """North Branch Logging's harvest-supervisor console for sale TS-2026-014 on Cold Brook Tract 7."""

    def __init__(self, config: dict):
        self.config = NorthBranchLoggingState(**config)

    # ------------------------------ clock and calendar ------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _zone(self):
        name = self.config.time_zone
        if ZoneInfo is not None:
            try:
                return ZoneInfo(name)
            except Exception:  # pragma: no cover - missing tzdata fallback
                pass
        # Fallback only when the platform tz database is absent; the declared harvest
        # window (June-August 2026) lies entirely in Eastern Daylight Time.
        return timezone(timedelta(hours=-4), name)

    def _local_date(self, timestamp: str) -> date:
        return _parse_ts(timestamp, "timestamp").astimezone(self._zone()).date()

    # ------------------------------ record lookups ------------------------------

    def _current_work_order(self) -> Optional[HarvestWorkOrder]:
        best: Optional[HarvestWorkOrder] = None
        for record in self.config.harvest_work_orders.values():
            if best is None or (record.version, record.work_order_id) > (best.version, best.work_order_id):
                best = record
        return best

    def _authority_work_order(self) -> HarvestWorkOrder:
        record = self._current_work_order()
        if record is None:
            raise _ToolError(
                "NO_CURRENT_ACTIVE_WORK_ORDER",
                "No harvest work order is stored; import the land trust's work order before recording work.",
            )
        if record.work_order_status != "ACTIVE":
            raise _ToolError(
                "NO_CURRENT_ACTIVE_WORK_ORDER",
                f"Work order {record.work_order_id} version {record.version} is {record.work_order_status}; "
                "a higher ACTIVE version must be imported before new felling or load-ticket issuance.",
            )
        return record

    def _current_felling(self, felling_id: str) -> Optional[FellingRecord]:
        best: Optional[FellingRecord] = None
        for record in self.config.felling_records.values():
            if record.felling_id != felling_id:
                continue
            if best is None or record.felling_version > best.felling_version:
                best = record
        return best

    def _current_fellings(self) -> List[FellingRecord]:
        best: Dict[str, FellingRecord] = {}
        for record in self.config.felling_records.values():
            current = best.get(record.felling_id)
            if current is None or record.felling_version > current.felling_version:
                best[record.felling_id] = record
        return sorted(best.values(), key=lambda rec: (rec.felling_id, rec.felling_version))

    def _current_ticket(self, load_ticket_id: str) -> Optional[LoadTicket]:
        best: Optional[LoadTicket] = None
        for record in self.config.load_tickets.values():
            if record.load_ticket_id != load_ticket_id:
                continue
            if best is None or record.ticket_version > best.ticket_version:
                best = record
        return best

    def _current_tickets(self) -> List[LoadTicket]:
        best: Dict[str, LoadTicket] = {}
        for record in self.config.load_tickets.values():
            current = best.get(record.load_ticket_id)
            if current is None or record.ticket_version > current.ticket_version:
                best[record.load_ticket_id] = record
        return sorted(best.values(), key=lambda rec: (rec.load_ticket_id, rec.ticket_version))

    def _current_loaded_tickets(self) -> List[LoadTicket]:
        return [record for record in self._current_tickets() if record.load_status == "LOADED"]

    def _current_report(self, production_report_id: str) -> Optional[ProductionReport]:
        best: Optional[ProductionReport] = None
        for record in self.config.production_reports.values():
            if record.production_report_id != production_report_id:
                continue
            if best is None or record.report_version > best.report_version:
                best = record
        return best

    def _current_reports(self) -> List[ProductionReport]:
        best: Dict[str, ProductionReport] = {}
        for record in self.config.production_reports.values():
            current = best.get(record.production_report_id)
            if current is None or record.report_version > current.report_version:
                best[record.production_report_id] = record
        return sorted(best.values(), key=lambda rec: (rec.production_report_id, rec.report_version))

    def _current_submitted_reports(self) -> List[ProductionReport]:
        return [record for record in self._current_reports() if record.report_status == "SUBMITTED"]

    def _next_business_id(self, collection: Dict[str, object], prefix: str) -> str:
        highest = 0
        for key in collection:
            base = key.split("@v", 1)[0]
            if base.startswith(prefix):
                suffix = base[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        return f"{prefix}{highest + 1:04d}"

    # ------------------------------ derived totals ------------------------------

    def _acres_felled_excluding(self, exclude_felling_id: Optional[str] = None) -> Decimal:
        total = Decimal("0")
        for record in self._current_fellings():
            if record.record_status != "ACTIVE":
                continue
            if exclude_felling_id is not None and record.felling_id == exclude_felling_id:
                continue
            total += Decimal(str(record.acres_covered))
        return total

    def _derive_period(self, start: date, end: date) -> tuple:
        loads = 0
        volume = 0
        for record in self._current_loaded_tickets():
            local = self._local_date(record.loaded_at)
            if start <= local <= end:
                loads += 1
                volume += record.volume_bf
        return loads, volume

    @staticmethod
    def _condition_warnings(stream_buffer: bool, soils: bool) -> List[str]:
        warnings: List[str] = []
        if not stream_buffer:
            warnings.append(STREAM_BUFFER_WARNING)
        if not soils:
            warnings.append(SOIL_SUSPENSION_WARNING)
        return warnings

    # ------------------------------ serializers ------------------------------

    @staticmethod
    def _work_order_wire(record: HarvestWorkOrder, is_current: bool) -> dict:
        return {
            "work_order_id": record.work_order_id,
            "version": record.version,
            "sale_id": record.sale_id,
            "tract_id": record.tract_id,
            "landowner_id": record.landowner_id,
            "logger_id": record.logger_id,
            "intent_id": record.intent_id,
            "intent_version": record.intent_version,
            "intent_decision_id": record.intent_decision_id,
            "intent_decision_version": record.intent_decision_version,
            "work_order_status": record.work_order_status,
            "start_date": record.start_date,
            "end_date": record.end_date,
            "acres": record.acres,
            "species_codes": list(record.species_codes),
            "product_codes": list(record.product_codes),
            "issued_at": record.issued_at,
            "is_current": is_current,
        }

    @staticmethod
    def _felling_payload(record: FellingRecord, is_current: bool) -> dict:
        return {
            "felling_id": record.felling_id,
            "felling_version": record.felling_version,
            "work_order_id": record.work_order_id,
            "work_order_version": record.work_order_version,
            "cut_block_ref": record.cut_block_ref,
            "acres_covered": record.acres_covered,
            "species_codes": list(record.species_codes),
            "felled_at": record.felled_at,
            "stream_buffer_respected": record.stream_buffer_respected,
            "soils_saturated_suspension": record.soils_saturated_suspension,
            "record_status": record.record_status,
            "voided_at": record.voided_at,
            "is_current": is_current,
            "condition_warnings": NorthBranchLogging._condition_warnings(
                record.stream_buffer_respected, record.soils_saturated_suspension
            ),
        }

    @staticmethod
    def _load_wire(record: LoadTicket) -> dict:
        return {
            "load_ticket_id": record.load_ticket_id,
            "ticket_version": record.ticket_version,
            "sale_id": record.sale_id,
            "tract_id": record.tract_id,
            "logger_id": record.logger_id,
            "hauler_id": record.hauler_id,
            "mill_id": record.mill_id,
            "species_code": record.species_code,
            "product_code": record.product_code,
            "volume_bf": record.volume_bf,
            "loaded_at": record.loaded_at,
            "load_status": record.load_status,
        }

    @staticmethod
    def _report_wire(record: ProductionReport) -> dict:
        return {
            "production_report_id": record.production_report_id,
            "report_version": record.report_version,
            "sale_id": record.sale_id,
            "tract_id": record.tract_id,
            "logger_id": record.logger_id,
            "report_period_start": record.report_period_start,
            "report_period_end": record.report_period_end,
            "loads_dispatched": record.loads_dispatched,
            "volume_bf": record.volume_bf,
            "weight_tons": record.weight_tons,
            "report_status": record.report_status,
            "submitted_at": record.submitted_at,
        }

    # ==================================================================================
    # Tools
    # ==================================================================================

    @tool
    def import_harvest_work_order(
        self,
        work_order_id: str,
        version: int,
        sale_id: str,
        tract_id: str,
        landowner_id: str,
        logger_id: str,
        intent_id: str,
        intent_version: int,
        intent_decision_id: str,
        intent_decision_version: int,
        work_order_status: Literal["ACTIVE", "WITHDRAWN"],
        start_date: str,
        end_date: str,
        acres: float,
        species_codes: List[str],
        product_codes: List[str],
        issued_at: str,
    ) -> dict:
        """Receive one Cold Brook Forestry harvest work-order wire and store it verbatim.

        The record supplies harvest authority for as long as its version stays the highest for the
        identifier and its status is ACTIVE. Only sale TS-2026-014, tract MR-07, landowner OWN-0042 and
        logger LOG-0018 are in scope; issued_at may not be later than the console's current_time.

        Args:
            work_order_id: Work-order business identifier, e.g. WO-2026-014.
            version: Work-order version number; the highest stored version is current.
            sale_id: Must be TS-2026-014.
            tract_id: Must be MR-07.
            landowner_id: Must be OWN-0042.
            logger_id: Must be LOG-0018.
            intent_id: Town intent-to-cut identifier cited by the work order.
            intent_version: Version of the cited intent record.
            intent_decision_id: Town decision identifier cited by the work order.
            intent_decision_version: Version of the cited town decision.
            work_order_status: ACTIVE or WITHDRAWN.
            start_date: Inclusive harvest start calendar date, YYYY-MM-DD, America/New_York.
            end_date: Inclusive harvest end calendar date, YYYY-MM-DD, America/New_York.
            acres: Authorized decimal acres to one decimal place, greater than zero.
            species_codes: Authorized species codes, items drawn from SPF, HEM, HWD, WP.
            product_codes: Authorized product codes, items drawn from SAWLOG, PULP, VENEER.
            issued_at: ISO 8601 UTC issue timestamp, not later than current_time.

        Returns:
            The stored wire record with every handoff field plus is_current; a refusal envelope
            (DUPLICATE_IMPORT, VERSION_CONFLICT, OUT_OF_SCOPE, INVALID_ARGUMENT) leaves state unchanged.
        """
        try:
            _expect_str(work_order_id, "work_order_id")
            _expect_int(version, "version", minimum=1)
            _expect_str(intent_id, "intent_id")
            _expect_int(intent_version, "intent_version", minimum=1)
            _expect_str(intent_decision_id, "intent_decision_id")
            _expect_int(intent_decision_version, "intent_decision_version", minimum=1)
            _expect_number(acres, "acres")
            _expect_str_list(species_codes, "species_codes")
            _expect_str_list(product_codes, "product_codes")
            for code in species_codes:
                if code not in SPECIES_CATALOG:
                    raise _ToolError(
                        "UNKNOWN_SPECIES_CODE",
                        f"species_codes item {code} is not in the shared catalog {list(SPECIES_CATALOG)}.",
                        "species_codes",
                    )
            for code in product_codes:
                if code not in PRODUCT_CATALOG:
                    raise _ToolError(
                        "UNKNOWN_PRODUCT_CODE",
                        f"product_codes item {code} is not in the shared catalog {list(PRODUCT_CATALOG)}.",
                        "product_codes",
                    )
            if (
                sale_id != FIXED_SALE_ID
                or tract_id != FIXED_TRACT_ID
                or landowner_id != FIXED_LANDOWNER_ID
                or logger_id != FIXED_LOGGER_ID
            ):
                raise _ToolError(
                    "OUT_OF_SCOPE",
                    f"This console receives only work orders for sale {FIXED_SALE_ID}, tract {FIXED_TRACT_ID}, "
                    f"landowner {FIXED_LANDOWNER_ID} and logger {FIXED_LOGGER_ID}.",
                    "sale_id",
                )
            if work_order_status not in ("ACTIVE", "WITHDRAWN"):
                raise _ToolError(
                    "INVALID_STATUS", "work_order_status must be ACTIVE or WITHDRAWN.", "work_order_status"
                )
            start = _parse_date(start_date, "start_date")
            end = _parse_date(end_date, "end_date")
            if end < start:
                raise _ToolError("INVALID_DATE", "end_date must be on or after start_date.", "end_date")
            issued = _parse_ts(issued_at, "issued_at")
            if issued > self._now():
                raise _ToolError(
                    "FUTURE_TIMESTAMP",
                    f"issued_at {issued_at} is later than current_time {self.config.current_time}.",
                    "issued_at",
                )
            try:
                record = HarvestWorkOrder(
                    work_order_id=work_order_id,
                    version=version,
                    sale_id=sale_id,
                    tract_id=tract_id,
                    landowner_id=landowner_id,
                    logger_id=logger_id,
                    intent_id=intent_id,
                    intent_version=intent_version,
                    intent_decision_id=intent_decision_id,
                    intent_decision_version=intent_decision_version,
                    work_order_status=work_order_status,
                    start_date=start_date,
                    end_date=end_date,
                    acres=acres,
                    species_codes=species_codes,
                    product_codes=product_codes,
                    issued_at=issued_at,
                )
            except ValidationError as exc:
                return _refusal_from_validation(exc)
            key = _wo_key(work_order_id, version)
            stored = self.config.harvest_work_orders.get(key)
            if stored is not None:
                if stored.model_dump() == record.model_dump():
                    raise _ToolError(
                        "DUPLICATE_IMPORT",
                        f"Work order {work_order_id} version {version} is already stored with identical values.",
                        "version",
                    )
                raise _ToolError(
                    "VERSION_CONFLICT",
                    f"Work order {work_order_id} version {version} is already stored with different values; "
                    "issue a higher version instead of re-using this one.",
                    "version",
                )
            payload = self._work_order_wire(record, False)
            self.config.harvest_work_orders[key] = record
            current = self._current_work_order()
            payload["is_current"] = current is not None and (
                current.work_order_id == work_order_id and current.version == version
            )
            return payload
        except _ToolError as exc:
            return exc.envelope

    @tool
    def list_harvest_work_orders(
        self,
        work_order_id: Optional[str] = None,
        version: Optional[int] = None,
        work_order_status: Optional[Literal["ACTIVE", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List stored work-order versions with currentness and the running harvest summary.

        Read-only. Rows are ordered by work_order_id then version and carry every wire field plus
        is_current.

        Args:
            work_order_id: Optional exact work-order identifier filter.
            version: Optional exact version filter.
            work_order_status: Optional ACTIVE or WITHDRAWN filter.
            current_only: When true, return only the highest version of each work_order_id.

        Returns:
            work_orders rows plus current_summary (work_order_id, work_order_version, acres_authorized,
            acres_felled_to_date, acres_remaining, loaded_ticket_count, volume_dispatched_bf), or null
            current_summary when no work order is stored.
        """
        try:
            if work_order_id is not None:
                _expect_str(work_order_id, "work_order_id")
            if version is not None:
                _expect_int(version, "version", minimum=1)
            if work_order_status is not None and work_order_status not in ("ACTIVE", "WITHDRAWN"):
                raise _ToolError(
                    "INVALID_STATUS", "work_order_status must be ACTIVE or WITHDRAWN.", "work_order_status"
                )
            if not isinstance(current_only, bool):
                raise _ToolError("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")

            newest: Dict[str, int] = {}
            for record in self.config.harvest_work_orders.values():
                newest[record.work_order_id] = max(newest.get(record.work_order_id, 0), record.version)

            rows = []
            for record in sorted(
                self.config.harvest_work_orders.values(),
                key=lambda rec: (rec.work_order_id, rec.version),
            ):
                is_current = newest.get(record.work_order_id) == record.version
                if work_order_id is not None and record.work_order_id != work_order_id:
                    continue
                if version is not None and record.version != version:
                    continue
                if work_order_status is not None and record.work_order_status != work_order_status:
                    continue
                if current_only and not is_current:
                    continue
                rows.append(self._work_order_wire(record, is_current))

            summary = None
            current = self._current_work_order()
            if current is not None:
                felled = self._acres_felled_excluding()
                authorized = Decimal(str(current.acres))
                loaded = self._current_loaded_tickets()
                summary = {
                    "work_order_id": current.work_order_id,
                    "work_order_version": current.version,
                    "acres_authorized": current.acres,
                    "acres_felled_to_date": float(felled.quantize(Decimal("0.1"))),
                    "acres_remaining": float((authorized - felled).quantize(Decimal("0.1"))),
                    "loaded_ticket_count": len(loaded),
                    "volume_dispatched_bf": sum(record.volume_bf for record in loaded),
                }
            return {"work_orders": rows, "current_summary": summary}
        except _ToolError as exc:
            return exc.envelope

    @tool
    def preview_harvest_authority(
        self,
        event_at: str,
        species_code: Literal["SPF", "HEM", "HWD", "WP"],
        product_code: Literal["SAWLOG", "PULP", "VENEER"],
        additional_acres: Optional[float] = None,
    ) -> dict:
        """Read-only precheck of a proposed felling or loading event against the current ACTIVE work order.

        Evaluates the event timestamp against work-order issue time, the America/New_York harvest
        window, species and product scope, and the remaining authorized acreage. Never mutates state.

        Args:
            event_at: Proposed ISO 8601 UTC felling or loading timestamp.
            species_code: Proposed species code: SPF, HEM, HWD or WP.
            product_code: Proposed product code: SAWLOG, PULP or VENEER.
            additional_acres: Additional acres proposed for a felling check; default 0.0 for loading.

        Returns:
            allowed plus blocking_reasons drawn from NO_CURRENT_ACTIVE_WORK_ORDER, FUTURE_EVENT,
            BEFORE_WORK_ORDER_ISSUE, OUTSIDE_HARVEST_WINDOW, SPECIES_NOT_AUTHORIZED,
            PRODUCT_NOT_AUTHORIZED and ACREAGE_EXCEEDED, with the work-order scope and acreage figures.
        """
        try:
            if species_code not in SPECIES_CATALOG:
                raise _ToolError(
                    "UNKNOWN_SPECIES_CODE",
                    f"species_code {species_code} is not in the shared catalog {list(SPECIES_CATALOG)}.",
                    "species_code",
                )
            if product_code not in PRODUCT_CATALOG:
                raise _ToolError(
                    "UNKNOWN_PRODUCT_CODE",
                    f"product_code {product_code} is not in the shared catalog {list(PRODUCT_CATALOG)}.",
                    "product_code",
                )
            extra = 0.0 if additional_acres is None else _expect_number(additional_acres, "additional_acres")
            if extra < 0:
                raise _ToolError("INVALID_ARGUMENT", "additional_acres must be zero or greater.", "additional_acres")
            event = _parse_ts(event_at, "event_at")
            now = self._now()
            local_date = event.astimezone(self._zone()).date()

            current = self._current_work_order()
            blockers: List[str] = []
            if current is None or current.work_order_status != "ACTIVE":
                blockers.append("NO_CURRENT_ACTIVE_WORK_ORDER")

            felled = self._acres_felled_excluding()
            if current is not None:
                if event > now:
                    blockers.append("FUTURE_EVENT")
                if event < _parse_ts(current.issued_at, "issued_at"):
                    blockers.append("BEFORE_WORK_ORDER_ISSUE")
                if local_date < date.fromisoformat(current.start_date) or local_date > date.fromisoformat(
                    current.end_date
                ):
                    blockers.append("OUTSIDE_HARVEST_WINDOW")
                if species_code not in current.species_codes:
                    blockers.append("SPECIES_NOT_AUTHORIZED")
                if product_code not in current.product_codes:
                    blockers.append("PRODUCT_NOT_AUTHORIZED")
                if felled + Decimal(str(extra)) > Decimal(str(current.acres)):
                    blockers.append("ACREAGE_EXCEEDED")
            else:
                if event > now:
                    blockers.append("FUTURE_EVENT")

            return {
                "allowed": not blockers,
                "blocking_reasons": blockers,
                "work_order_id": current.work_order_id if current is not None else None,
                "work_order_version": current.version if current is not None else None,
                "authorized_species_codes": list(current.species_codes) if current is not None else [],
                "authorized_product_codes": list(current.product_codes) if current is not None else [],
                "acres_authorized": current.acres if current is not None else None,
                "acres_felled_to_date": float(felled.quantize(Decimal("0.1"))),
                "acres_remaining": (
                    float((Decimal(str(current.acres)) - felled).quantize(Decimal("0.1")))
                    if current is not None
                    else None
                ),
                "event_local_date": local_date.isoformat(),
            }
        except _ToolError as exc:
            return exc.envelope

    @tool
    def record_felling(
        self,
        cut_block_ref: str,
        acres_covered: float,
        species_codes: List[str],
        felled_at: str,
        stream_buffer_respected: bool,
        soils_saturated_suspension: bool,
    ) -> dict:
        """Record a felling at a cut block as version 1 ACTIVE under the current ACTIVE work order.

        The felling must fall inside the work order's America/New_York window, use only species the work
        order authorizes, and keep cumulative ACTIVE felling acreage within the authorized acres.
        Condition acknowledgements left false are recorded with warnings but do not block the record.

        Args:
            cut_block_ref: Operator's landing or cut-block label.
            acres_covered: Decimal acres covered, one decimal place, greater than zero.
            species_codes: Non-empty unique species codes (SPF, HEM, HWD, WP) within the work order scope.
            felled_at: ISO 8601 UTC felling timestamp, not later than current_time.
            stream_buffer_respected: True when the 50-foot uncut Cold Brook buffer was maintained.
            soils_saturated_suspension: True when operations were suspended for saturated soils.

        Returns:
            The new felling record with is_current and condition_warnings; the felling_id and
            felling_version it returns are what load tickets cite next.
        """
        try:
            _expect_str(cut_block_ref, "cut_block_ref")
            acres = _expect_number(acres_covered, "acres_covered")
            try:
                acres = _one_decimal(acres, "acres_covered")
            except ValueError as exc:
                raise _ToolError("INVALID_ARGUMENT", str(exc), "acres_covered") from exc
            species = _expect_str_list(species_codes, "species_codes")
            for code in species:
                if code not in SPECIES_CATALOG:
                    raise _ToolError(
                        "UNKNOWN_SPECIES_CODE",
                        f"species_codes item {code} is not in the shared catalog {list(SPECIES_CATALOG)}.",
                        "species_codes",
                    )
            if len(set(species)) != len(species):
                raise _ToolError("INVALID_ARGUMENT", "species_codes must not repeat a code.", "species_codes")
            stream_buffer = _expect_bool(stream_buffer_respected, "stream_buffer_respected")
            soils = _expect_bool(soils_saturated_suspension, "soils_saturated_suspension")
            event = _parse_ts(felled_at, "felled_at")

            work_order = self._authority_work_order()
            outside = [code for code in species if code not in work_order.species_codes]
            if outside:
                raise _ToolError(
                    "SPECIES_NOT_AUTHORIZED",
                    f"species_codes {outside} are outside work order {work_order.work_order_id} version "
                    f"{work_order.version} scope {list(work_order.species_codes)}.",
                    "species_codes",
                )
            if event > self._now():
                raise _ToolError(
                    "FUTURE_EVENT", f"felled_at {felled_at} is later than current_time {self.config.current_time}.", "felled_at"
                )
            if event < _parse_ts(work_order.issued_at, "issued_at"):
                raise _ToolError(
                    "BEFORE_WORK_ORDER_ISSUE",
                    f"felled_at {felled_at} is earlier than work order {work_order.work_order_id} issued_at "
                    f"{work_order.issued_at}.",
                    "felled_at",
                )
            local_date = event.astimezone(self._zone()).date()
            if local_date < date.fromisoformat(work_order.start_date) or local_date > date.fromisoformat(
                work_order.end_date
            ):
                raise _ToolError(
                    "OUTSIDE_HARVEST_WINDOW",
                    f"felled_at falls on local date {local_date.isoformat()} (America/New_York), outside the "
                    f"harvest window {work_order.start_date}..{work_order.end_date}.",
                    "felled_at",
                )
            felled_total = self._acres_felled_excluding()
            if felled_total + Decimal(str(acres)) > Decimal(str(work_order.acres)):
                raise _ToolError(
                    "ACREAGE_EXCEEDED",
                    f"felling {acres} acres would bring ACTIVE felling acreage to "
                    f"{felled_total + Decimal(str(acres))} against {work_order.acres} authorized acres.",
                    "acres_covered",
                )

            felling_id = self._next_business_id(self.config.felling_records, FELLING_ID_PREFIX)
            try:
                record = FellingRecord(
                    felling_id=felling_id,
                    felling_version=1,
                    work_order_id=work_order.work_order_id,
                    work_order_version=work_order.version,
                    cut_block_ref=cut_block_ref,
                    acres_covered=acres,
                    species_codes=species,
                    felled_at=felled_at,
                    stream_buffer_respected=stream_buffer,
                    soils_saturated_suspension=soils,
                    record_status="ACTIVE",
                    voided_at=None,
                )
            except ValidationError as exc:
                return _refusal_from_validation(exc)
            payload = self._felling_payload(record, True)
            self.config.felling_records[_felling_key(felling_id, 1)] = record
            return payload
        except _ToolError as exc:
            return exc.envelope

    @tool
    def correct_felling_record(
        self,
        felling_id: str,
        cut_block_ref: str,
        acres_covered: float,
        species_codes: List[str],
        felled_at: str,
        stream_buffer_respected: bool,
        soils_saturated_suspension: bool,
    ) -> dict:
        """Add the next felling version, correcting block, acreage, species, event time or acknowledgements.

        The corrected version is validated against the work-order version captured on the record, so
        corrections remain available after a later withdrawal. It is refused while any current LOADED
        load ticket citing this felling would be invalidated by the new felled_at or species scope.

        Args:
            felling_id: Existing felling identifier whose current version is ACTIVE.
            cut_block_ref: Replacement landing or cut-block label.
            acres_covered: Replacement decimal acres, one decimal place, greater than zero.
            species_codes: Replacement non-empty unique species codes within the captured work-order scope.
            felled_at: Replacement ISO 8601 UTC felling timestamp, not later than current_time.
            stream_buffer_respected: Replacement acknowledgement of the stream-buffer condition.
            soils_saturated_suspension: Replacement acknowledgement of the saturated-soils condition.

        Returns:
            The new felling version with is_current and condition_warnings; its felling_version is the
            one a correcting load ticket must cite.
        """
        try:
            _expect_str(felling_id, "felling_id")
            _expect_str(cut_block_ref, "cut_block_ref")
            acres = _expect_number(acres_covered, "acres_covered")
            try:
                acres = _one_decimal(acres, "acres_covered")
            except ValueError as exc:
                raise _ToolError("INVALID_ARGUMENT", str(exc), "acres_covered") from exc
            species = _expect_str_list(species_codes, "species_codes")
            for code in species:
                if code not in SPECIES_CATALOG:
                    raise _ToolError(
                        "UNKNOWN_SPECIES_CODE",
                        f"species_codes item {code} is not in the shared catalog {list(SPECIES_CATALOG)}.",
                        "species_codes",
                    )
            if len(set(species)) != len(species):
                raise _ToolError("INVALID_ARGUMENT", "species_codes must not repeat a code.", "species_codes")
            stream_buffer = _expect_bool(stream_buffer_respected, "stream_buffer_respected")
            soils = _expect_bool(soils_saturated_suspension, "soils_saturated_suspension")
            event = _parse_ts(felled_at, "felled_at")

            current = self._current_felling(felling_id)
            if current is None:
                raise _ToolError(
                    "NOT_FOUND", f"No felling {felling_id} is stored; record the felling first.", "felling_id"
                )
            if current.record_status != "ACTIVE":
                raise _ToolError(
                    "FELLING_VOID",
                    f"Felling {felling_id} version {current.felling_version} is VOID; the identifier is terminal, "
                    "so record a new felling instead.",
                    "felling_id",
                )
            order_key = _wo_key(current.work_order_id, current.work_order_version)
            work_order = self.config.harvest_work_orders.get(order_key)
            if work_order is None:
                raise _ToolError(
                    "WORK_ORDER_NOT_FOUND",
                    f"Felling {felling_id} cites work order {order_key}, which is not stored.",
                    "work_order_id",
                )
            outside = [code for code in species if code not in work_order.species_codes]
            if outside:
                raise _ToolError(
                    "SPECIES_NOT_AUTHORIZED",
                    f"species_codes {outside} are outside work order {order_key} scope "
                    f"{list(work_order.species_codes)}.",
                    "species_codes",
                )
            if event > self._now():
                raise _ToolError(
                    "FUTURE_EVENT", f"felled_at {felled_at} is later than current_time {self.config.current_time}.", "felled_at"
                )
            if event < _parse_ts(work_order.issued_at, "issued_at"):
                raise _ToolError(
                    "BEFORE_WORK_ORDER_ISSUE",
                    f"felled_at {felled_at} is earlier than work order {order_key} issued_at {work_order.issued_at}.",
                    "felled_at",
                )
            local_date = event.astimezone(self._zone()).date()
            if local_date < date.fromisoformat(work_order.start_date) or local_date > date.fromisoformat(
                work_order.end_date
            ):
                raise _ToolError(
                    "OUTSIDE_HARVEST_WINDOW",
                    f"felled_at falls on local date {local_date.isoformat()} (America/New_York), outside the "
                    f"harvest window {work_order.start_date}..{work_order.end_date}.",
                    "felled_at",
                )
            felled_others = self._acres_felled_excluding(exclude_felling_id=felling_id)
            if felled_others + Decimal(str(acres)) > Decimal(str(work_order.acres)):
                raise _ToolError(
                    "ACREAGE_EXCEEDED",
                    f"corrected acreage {acres} would bring ACTIVE felling acreage to "
                    f"{felled_others + Decimal(str(acres))} against {work_order.acres} authorized acres.",
                    "acres_covered",
                )
            for ticket in self._current_loaded_tickets():
                if ticket.felling_id != felling_id:
                    continue
                if _parse_ts(ticket.loaded_at, "loaded_at") < event:
                    raise _ToolError(
                        "CURRENT_LOAD_CONFLICT",
                        f"Load ticket {ticket.load_ticket_id} version {ticket.ticket_version} has loaded_at "
                        f"{ticket.loaded_at}, earlier than the corrected felled_at {felled_at}; correct or void "
                        "that ticket first.",
                        "felled_at",
                    )
                if ticket.species_code not in species:
                    raise _ToolError(
                        "CURRENT_LOAD_CONFLICT",
                        f"Load ticket {ticket.load_ticket_id} version {ticket.ticket_version} carries species_code "
                        f"{ticket.species_code}, which would leave the felling's species_codes {species}; correct "
                        "or void that ticket first.",
                        "species_codes",
                    )

            try:
                record = FellingRecord(
                    felling_id=felling_id,
                    felling_version=current.felling_version + 1,
                    work_order_id=current.work_order_id,
                    work_order_version=current.work_order_version,
                    cut_block_ref=cut_block_ref,
                    acres_covered=acres,
                    species_codes=species,
                    felled_at=felled_at,
                    stream_buffer_respected=stream_buffer,
                    soils_saturated_suspension=soils,
                    record_status="ACTIVE",
                    voided_at=None,
                )
            except ValidationError as exc:
                return _refusal_from_validation(exc)
            payload = self._felling_payload(record, True)
            self.config.felling_records[_felling_key(felling_id, record.felling_version)] = record
            return payload
        except _ToolError as exc:
            return exc.envelope

    @tool
    def void_felling_record(self, felling_id: str) -> dict:
        """Terminally withdraw a local felling record that no current load ticket should rely on.

        Refused while any current LOADED load ticket cites the felling; clearance is to void the
        unreleased ticket or re-point a corrected ticket version to another felling first.

        Args:
            felling_id: Existing felling identifier whose current version is ACTIVE.

        Returns:
            The new VOID felling version with voided_at set to current_time and condition_warnings; the
            felling_id is terminal afterwards, so genuine new felling uses record_felling.
        """
        try:
            _expect_str(felling_id, "felling_id")
            current = self._current_felling(felling_id)
            if current is None:
                raise _ToolError(
                    "NOT_FOUND", f"No felling {felling_id} is stored; record the felling first.", "felling_id"
                )
            if current.record_status != "ACTIVE":
                raise _ToolError(
                    "FELLING_VOID",
                    f"Felling {felling_id} version {current.felling_version} is already VOID; the identifier is terminal.",
                    "felling_id",
                )
            for ticket in self._current_loaded_tickets():
                if ticket.felling_id == felling_id:
                    raise _ToolError(
                        "FELLING_REFERENCED_BY_LOAD",
                        f"Load ticket {ticket.load_ticket_id} version {ticket.ticket_version} is current LOADED and "
                        f"cites felling {felling_id}; void that unreleased ticket or issue a corrected ticket "
                        "version pointing at another felling first.",
                        "felling_id",
                    )
            try:
                record = FellingRecord(
                    **{
                        **current.model_dump(),
                        "felling_version": current.felling_version + 1,
                        "record_status": "VOID",
                        "voided_at": _fmt_ts(self._now()),
                    }
                )
            except ValidationError as exc:
                return _refusal_from_validation(exc)
            payload = self._felling_payload(record, True)
            self.config.felling_records[_felling_key(felling_id, record.felling_version)] = record
            return payload
        except _ToolError as exc:
            return exc.envelope

    @tool
    def list_felling_records(
        self,
        felling_id: Optional[str] = None,
        felling_version: Optional[int] = None,
        record_status: Optional[Literal["ACTIVE", "VOID"]] = None,
        current_only: bool = False,
        felled_from: Optional[str] = None,
        felled_to: Optional[str] = None,
    ) -> dict:
        """List local felling versions with currentness, condition warnings and current load references.

        Read-only. Rows are ordered by felling_id then felling_version; felled_from and felled_to are
        inclusive America/New_York calendar dates applied to the felling's local date.

        Args:
            felling_id: Optional exact felling identifier filter.
            felling_version: Optional exact felling version filter.
            record_status: Optional ACTIVE or VOID filter.
            current_only: When true, return only the highest version of each felling_id.
            felled_from: Optional inclusive local start date YYYY-MM-DD for felled_at.
            felled_to: Optional inclusive local end date YYYY-MM-DD for felled_at.

        Returns:
            felling_records rows carrying every felling field plus is_current, condition_warnings and
            referenced_by_current_load_count, the count of current LOADED tickets citing the felling.
        """
        try:
            if felling_id is not None:
                _expect_str(felling_id, "felling_id")
            if felling_version is not None:
                _expect_int(felling_version, "felling_version", minimum=1)
            if record_status is not None and record_status not in ("ACTIVE", "VOID"):
                raise _ToolError("INVALID_STATUS", "record_status must be ACTIVE or VOID.", "record_status")
            if not isinstance(current_only, bool):
                raise _ToolError("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")
            lower = _parse_date(felled_from, "felled_from") if felled_from is not None else None
            upper = _parse_date(felled_to, "felled_to") if felled_to is not None else None

            newest: Dict[str, int] = {}
            for record in self.config.felling_records.values():
                newest[record.felling_id] = max(newest.get(record.felling_id, 0), record.felling_version)
            load_counts: Dict[str, int] = {}
            for ticket in self._current_loaded_tickets():
                load_counts[ticket.felling_id] = load_counts.get(ticket.felling_id, 0) + 1

            rows = []
            for record in sorted(
                self.config.felling_records.values(),
                key=lambda rec: (rec.felling_id, rec.felling_version),
            ):
                is_current = newest.get(record.felling_id) == record.felling_version
                if felling_id is not None and record.felling_id != felling_id:
                    continue
                if felling_version is not None and record.felling_version != felling_version:
                    continue
                if record_status is not None and record.record_status != record_status:
                    continue
                if current_only and not is_current:
                    continue
                local = self._local_date(record.felled_at)
                if lower is not None and local < lower:
                    continue
                if upper is not None and local > upper:
                    continue
                row = self._felling_payload(record, is_current)
                row["referenced_by_current_load_count"] = load_counts.get(record.felling_id, 0)
                rows.append(row)
            return {"felling_records": rows}
        except _ToolError as exc:
            return exc.envelope

    @tool
    def export_load_ticket(
        self,
        load_ticket_id: Optional[str] = None,
        load_status: Literal["LOADED", "VOID"] = "LOADED",
        felling_id: Optional[str] = None,
        hauler_id: str = FIXED_HAULER_ID,
        mill_id: str = FIXED_MILL_ID,
        species_code: Optional[Literal["SPF", "HEM", "HWD", "WP"]] = None,
        product_code: Optional[Literal["SAWLOG", "PULP", "VENEER"]] = None,
        volume_bf: Optional[int] = None,
        loaded_at: Optional[str] = None,
    ) -> dict:
        """Issue, correct or withdraw a load ticket on the North Branch Logging to Contoocook Hauling handoff.

        With load_status LOADED and no load_ticket_id this issues version 1 under the current ACTIVE work
        order, citing only a current ACTIVE felling inside the America/New_York harvest window. With an
        existing load_ticket_id it emits the next LOADED version, validated against the work-order version
        captured on the ticket. A VOID version requires an existing ticket that is current LOADED and not
        yet released to the carrier; after release only a corrected LOADED version is accepted.

        Args:
            load_ticket_id: Omit to issue a new ticket; supply an existing identifier to correct or void it.
            load_status: LOADED to issue or correct, VOID to withdraw an unreleased current ticket.
            felling_id: Current ACTIVE felling identifier; required and scope-checked when LOADED.
            hauler_id: Receiving hauler; must be HAUL-0009 and is ignored on VOID.
            mill_id: Destination mill; must be MILL-0003 and is ignored on VOID.
            species_code: One of SPF, HEM, HWD, WP; required when LOADED.
            product_code: One of SAWLOG, PULP, VENEER; required when LOADED.
            volume_bf: Positive integer board feet under the International 1/4-inch rule; required when LOADED.
            loaded_at: ISO 8601 UTC loading timestamp, not later than current_time; required when LOADED.

        Returns:
            The flat twelve-key load-ticket wire at payload_path [] for the new version, including
            load_ticket_id, ticket_version and load_status; refusals leave state unchanged.
        """
        try:
            if load_status not in ("LOADED", "VOID"):
                raise _ToolError("INVALID_STATUS", "load_status must be LOADED or VOID.", "load_status")
            if load_ticket_id is not None:
                _expect_str(load_ticket_id, "load_ticket_id")

            if load_status == "VOID":
                if load_ticket_id is None:
                    raise _ToolError(
                        "MISSING_ARGUMENT", "load_ticket_id is required to withdraw a load ticket.", "load_ticket_id"
                    )
                current = self._current_ticket(load_ticket_id)
                if current is None:
                    raise _ToolError(
                        "NOT_FOUND",
                        f"No load ticket {load_ticket_id} is stored; issue it before withdrawing it.",
                        "load_ticket_id",
                    )
                if current.load_status != "LOADED":
                    raise _ToolError(
                        "TICKET_VOID",
                        f"Load ticket {load_ticket_id} version {current.ticket_version} is already VOID; the "
                        "identifier is terminal.",
                        "load_ticket_id",
                    )
                if current.released_to_carrier_at is not None:
                    raise _ToolError(
                        "CUSTODY_PASSED",
                        f"Load ticket {load_ticket_id} was released to the carrier at "
                        f"{current.released_to_carrier_at}; issue a corrected LOADED version instead of a VOID.",
                        "load_ticket_id",
                    )
                try:
                    record = LoadTicket(
                        **{
                            **current.model_dump(),
                            "ticket_version": current.ticket_version + 1,
                            "load_status": "VOID",
                        }
                    )
                except ValidationError as exc:
                    return _refusal_from_validation(exc)
                payload = self._load_wire(record)
                self.config.load_tickets[_ticket_key(load_ticket_id, record.ticket_version)] = record
                return payload

            # load_status == "LOADED"
            _expect_str(felling_id, "felling_id")
            _expect_int(volume_bf, "volume_bf", minimum=1)
            if species_code is None or species_code not in SPECIES_CATALOG:
                raise _ToolError(
                    "UNKNOWN_SPECIES_CODE",
                    f"species_code must be one of {list(SPECIES_CATALOG)}.",
                    "species_code",
                )
            if product_code is None or product_code not in PRODUCT_CATALOG:
                raise _ToolError(
                    "UNKNOWN_PRODUCT_CODE",
                    f"product_code must be one of {list(PRODUCT_CATALOG)}.",
                    "product_code",
                )
            if hauler_id != FIXED_HAULER_ID:
                raise _ToolError(
                    "OUT_OF_SCOPE", f"hauler_id must be {FIXED_HAULER_ID} for this console.", "hauler_id"
                )
            if mill_id != FIXED_MILL_ID:
                raise _ToolError("OUT_OF_SCOPE", f"mill_id must be {FIXED_MILL_ID} for this console.", "mill_id")
            event = _parse_ts(loaded_at, "loaded_at")
            if event > self._now():
                raise _ToolError(
                    "FUTURE_EVENT", f"loaded_at {loaded_at} is later than current_time {self.config.current_time}.", "loaded_at"
                )

            felling = self._current_felling(felling_id)
            if felling is None:
                raise _ToolError(
                    "FELLING_NOT_FOUND",
                    f"No felling {felling_id} is stored; record the felling before loading it.",
                    "felling_id",
                )
            if felling.record_status != "ACTIVE":
                raise _ToolError(
                    "FELLING_VOID",
                    f"Felling {felling_id} version {felling.felling_version} is VOID; record a new felling first.",
                    "felling_id",
                )

            if load_ticket_id is None:
                work_order = self._authority_work_order()
                if felling.work_order_id != work_order.work_order_id:
                    raise _ToolError(
                        "WORK_ORDER_MISMATCH",
                        f"Felling {felling_id} cites work order {felling.work_order_id}, but the current authority "
                        f"is {work_order.work_order_id}; record the felling under the active work order.",
                        "felling_id",
                    )
                version = 1
                ticket_id = self._next_business_id(self.config.load_tickets, LOAD_TICKET_ID_PREFIX)
                released = None
            else:
                current = self._current_ticket(load_ticket_id)
                if current is None:
                    raise _ToolError(
                        "NOT_FOUND",
                        f"No load ticket {load_ticket_id} is stored; omit load_ticket_id to issue a new ticket.",
                        "load_ticket_id",
                    )
                if current.load_status != "LOADED":
                    raise _ToolError(
                        "TICKET_VOID",
                        f"Load ticket {load_ticket_id} version {current.ticket_version} is VOID; the identifier is "
                        "terminal, so issue a new load_ticket_id.",
                        "load_ticket_id",
                    )
                order_key = _wo_key(current.work_order_id, current.work_order_version)
                work_order = self.config.harvest_work_orders.get(order_key)
                if work_order is None:
                    raise _ToolError(
                        "WORK_ORDER_NOT_FOUND",
                        f"Load ticket {load_ticket_id} cites work order {order_key}, which is not stored.",
                        "work_order_id",
                    )
                if felling.work_order_id != current.work_order_id:
                    raise _ToolError(
                        "WORK_ORDER_MISMATCH",
                        f"Felling {felling_id} cites work order {felling.work_order_id}, but load ticket "
                        f"{load_ticket_id} is validated under {current.work_order_id}; cite a felling under the "
                        "same work order.",
                        "felling_id",
                    )
                if (
                    current.species_code == species_code
                    and current.product_code == product_code
                    and current.volume_bf == volume_bf
                    and current.loaded_at == loaded_at
                    and current.hauler_id == hauler_id
                    and current.mill_id == mill_id
                    and current.felling_id == felling_id
                ):
                    raise _ToolError(
                        "NO_CHANGE",
                        f"Load ticket {load_ticket_id} version {current.ticket_version} already carries these "
                        "values; change a wire value or the felling_id to issue a corrected version.",
                        "load_ticket_id",
                    )
                if current.released_to_carrier_at is not None and event > _parse_ts(
                    current.released_to_carrier_at, "released_to_carrier_at"
                ):
                    raise _ToolError(
                        "RELEASE_CONFLICT",
                        f"corrected loaded_at {loaded_at} is later than the recorded departure "
                        f"{current.released_to_carrier_at}.",
                        "loaded_at",
                    )
                version = current.ticket_version + 1
                ticket_id = load_ticket_id
                released = current.released_to_carrier_at

            if species_code not in work_order.species_codes or species_code not in felling.species_codes:
                raise _ToolError(
                    "SPECIES_NOT_AUTHORIZED",
                    f"species_code {species_code} must be in work order {work_order.work_order_id} version "
                    f"{work_order.version} species_codes {list(work_order.species_codes)} and in felling "
                    f"{felling_id} species_codes {list(felling.species_codes)}.",
                    "species_code",
                )
            if product_code not in work_order.product_codes:
                raise _ToolError(
                    "PRODUCT_NOT_AUTHORIZED",
                    f"product_code {product_code} is outside work order {work_order.work_order_id} version "
                    f"{work_order.version} product_codes {list(work_order.product_codes)}.",
                    "product_code",
                )
            if event < _parse_ts(felling.felled_at, "felled_at"):
                raise _ToolError(
                    "LOAD_BEFORE_FELLING",
                    f"loaded_at {loaded_at} is earlier than felling {felling_id} felled_at {felling.felled_at}.",
                    "loaded_at",
                )
            if event < _parse_ts(work_order.issued_at, "issued_at"):
                raise _ToolError(
                    "BEFORE_WORK_ORDER_ISSUE",
                    f"loaded_at {loaded_at} is earlier than work order {work_order.work_order_id} issued_at "
                    f"{work_order.issued_at}.",
                    "loaded_at",
                )
            local_date = event.astimezone(self._zone()).date()
            if local_date < date.fromisoformat(work_order.start_date) or local_date > date.fromisoformat(
                work_order.end_date
            ):
                raise _ToolError(
                    "OUTSIDE_HARVEST_WINDOW",
                    f"loaded_at falls on local date {local_date.isoformat()} (America/New_York), outside the "
                    f"harvest window {work_order.start_date}..{work_order.end_date}.",
                    "loaded_at",
                )

            try:
                record = LoadTicket(
                    load_ticket_id=ticket_id,
                    ticket_version=version,
                    sale_id=work_order.sale_id,
                    tract_id=work_order.tract_id,
                    logger_id=work_order.logger_id,
                    hauler_id=FIXED_HAULER_ID,
                    mill_id=FIXED_MILL_ID,
                    species_code=species_code,
                    product_code=product_code,
                    volume_bf=volume_bf,
                    loaded_at=loaded_at,
                    load_status="LOADED",
                    felling_id=felling_id,
                    felling_version=felling.felling_version,
                    work_order_id=work_order.work_order_id,
                    work_order_version=work_order.version,
                    released_to_carrier_at=released,
                )
            except ValidationError as exc:
                return _refusal_from_validation(exc)
            payload = self._load_wire(record)
            self.config.load_tickets[_ticket_key(ticket_id, version)] = record
            return payload
        except _ToolError as exc:
            return exc.envelope

    @tool
    def release_load_to_carrier(self, load_ticket_id: str, released_at: str) -> dict:
        """Record the loaded truck's departure from the landing, closing the ticket's VOID window.

        After a release the ticket can no longer be voided; repairs require a new LOADED version, which
        preserves this departure timestamp. The departure may not precede the current loaded_at nor be
        later than current_time.

        Args:
            load_ticket_id: Existing load-ticket identifier.
            released_at: ISO 8601 UTC departure timestamp at or after loaded_at and not later than current_time.

        Returns:
            load_ticket_id, ticket_version, load_status, loaded_at, released_to_carrier_at and
            void_window_open false; refusals leave state unchanged.
        """
        try:
            _expect_str(load_ticket_id, "load_ticket_id")
            released = _parse_ts(released_at, "released_at")
            current = self._current_ticket(load_ticket_id)
            if current is None:
                raise _ToolError(
                    "NOT_FOUND", f"No load ticket {load_ticket_id} is stored; issue it before releasing it.", "load_ticket_id"
                )
            if current.load_status != "LOADED":
                raise _ToolError(
                    "TICKET_VOID",
                    f"Load ticket {load_ticket_id} version {current.ticket_version} is VOID; nothing is in custody.",
                    "load_ticket_id",
                )
            if released > self._now():
                raise _ToolError(
                    "FUTURE_EVENT",
                    f"released_at {released_at} is later than current_time {self.config.current_time}.",
                    "released_at",
                )
            if released < _parse_ts(current.loaded_at, "loaded_at"):
                raise _ToolError(
                    "RELEASE_BEFORE_LOAD",
                    f"released_at {released_at} is earlier than the current loaded_at {current.loaded_at}.",
                    "released_at",
                )
            updated: Dict[str, LoadTicket] = {}
            for key, record in self.config.load_tickets.items():
                if record.load_ticket_id != load_ticket_id:
                    continue
                try:
                    updated[key] = LoadTicket(**{**record.model_dump(), "released_to_carrier_at": released_at})
                except ValidationError as exc:
                    return _refusal_from_validation(exc)
            for key, record in updated.items():
                self.config.load_tickets[key] = record
            return {
                "load_ticket_id": load_ticket_id,
                "ticket_version": current.ticket_version,
                "load_status": current.load_status,
                "loaded_at": current.loaded_at,
                "released_to_carrier_at": released_at,
                "void_window_open": False,
            }
        except _ToolError as exc:
            return exc.envelope

    @tool
    def list_load_tickets(
        self,
        load_ticket_id: Optional[str] = None,
        ticket_version: Optional[int] = None,
        load_status: Optional[Literal["LOADED", "VOID"]] = None,
        current_only: bool = False,
        loaded_from: Optional[str] = None,
        loaded_to: Optional[str] = None,
    ) -> dict:
        """List load-ticket versions with every wire value plus felling, work-order and release detail.

        Read-only. Rows are ordered by load_ticket_id then ticket_version; loaded_from and loaded_to are
        inclusive America/New_York calendar dates applied to loaded_at.

        Args:
            load_ticket_id: Optional exact load-ticket identifier filter.
            ticket_version: Optional exact ticket version filter.
            load_status: Optional LOADED or VOID filter.
            current_only: When true, return only the highest ticket_version for each load_ticket_id.
            loaded_from: Optional inclusive local start date YYYY-MM-DD for loaded_at.
            loaded_to: Optional inclusive local end date YYYY-MM-DD for loaded_at.

        Returns:
            load_tickets rows carrying the twelve wire fields plus felling_id, felling_version,
            work_order_id, work_order_version, released_to_carrier_at, is_current and void_window_open.
        """
        try:
            if load_ticket_id is not None:
                _expect_str(load_ticket_id, "load_ticket_id")
            if ticket_version is not None:
                _expect_int(ticket_version, "ticket_version", minimum=1)
            if load_status is not None and load_status not in ("LOADED", "VOID"):
                raise _ToolError("INVALID_STATUS", "load_status must be LOADED or VOID.", "load_status")
            if not isinstance(current_only, bool):
                raise _ToolError("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")
            lower = _parse_date(loaded_from, "loaded_from") if loaded_from is not None else None
            upper = _parse_date(loaded_to, "loaded_to") if loaded_to is not None else None

            newest: Dict[str, int] = {}
            for record in self.config.load_tickets.values():
                newest[record.load_ticket_id] = max(newest.get(record.load_ticket_id, 0), record.ticket_version)

            rows = []
            for record in sorted(
                self.config.load_tickets.values(),
                key=lambda rec: (rec.load_ticket_id, rec.ticket_version),
            ):
                is_current = newest.get(record.load_ticket_id) == record.ticket_version
                if load_ticket_id is not None and record.load_ticket_id != load_ticket_id:
                    continue
                if ticket_version is not None and record.ticket_version != ticket_version:
                    continue
                if load_status is not None and record.load_status != load_status:
                    continue
                if current_only and not is_current:
                    continue
                local = self._local_date(record.loaded_at)
                if lower is not None and local < lower:
                    continue
                if upper is not None and local > upper:
                    continue
                row = self._load_wire(record)
                row.update(
                    {
                        "felling_id": record.felling_id,
                        "felling_version": record.felling_version,
                        "work_order_id": record.work_order_id,
                        "work_order_version": record.work_order_version,
                        "released_to_carrier_at": record.released_to_carrier_at,
                        "is_current": is_current,
                        "void_window_open": bool(
                            is_current
                            and record.load_status == "LOADED"
                            and record.released_to_carrier_at is None
                        ),
                    }
                )
                rows.append(row)
            return {"load_tickets": rows}
        except _ToolError as exc:
            return exc.envelope

    @tool
    def preview_production_report(
        self,
        report_period_start: str,
        report_period_end: str,
        production_report_id: Optional[str] = None,
    ) -> dict:
        """Read-only preview of a weekly production-report period before export.

        Derives loads and volume from current LOADED load tickets whose loaded_at America/New_York local
        date lies in the period, checks that the period has ended, and looks for overlapping current
        SUBMITTED reports owned by other report identifiers. Never mutates state.

        Args:
            report_period_start: Inclusive weekly period start calendar date, YYYY-MM-DD.
            report_period_end: Inclusive weekly period end calendar date, YYYY-MM-DD.
            production_report_id: Optional existing report identifier when previewing a correction or void.

        Returns:
            can_submit with blocking_reasons (PERIOD_NOT_ENDED, OVERLAPPING_REPORT, REPORT_NOT_FOUND,
            REPORT_VOID), period_ended, derived_loads_dispatched, derived_volume_bf,
            overlapping_report_ids and next_report_version.
        """
        try:
            start = _parse_date(report_period_start, "report_period_start")
            end = _parse_date(report_period_end, "report_period_end")
            if end < start:
                raise _ToolError(
                    "INVALID_DATE", "report_period_end must be on or after report_period_start.", "report_period_end"
                )
            if production_report_id is not None:
                _expect_str(production_report_id, "production_report_id")

            blockers: List[str] = []
            next_version = 1
            if production_report_id is not None:
                current = self._current_report(production_report_id)
                if current is None:
                    blockers.append("REPORT_NOT_FOUND")
                else:
                    next_version = current.report_version + 1
                    if current.report_status != "SUBMITTED":
                        blockers.append("REPORT_VOID")

            period_ended = self._now().astimezone(self._zone()).date() > end
            if not period_ended:
                blockers.append("PERIOD_NOT_ENDED")

            overlapping = [
                record.production_report_id
                for record in self._current_submitted_reports()
                if record.production_report_id != production_report_id
                and start <= date.fromisoformat(record.report_period_end)
                and date.fromisoformat(record.report_period_start) <= end
            ]
            if overlapping:
                blockers.append("OVERLAPPING_REPORT")

            loads, volume = self._derive_period(start, end)
            return {
                "production_report_id": production_report_id,
                "can_submit": not blockers,
                "blocking_reasons": blockers,
                "period_ended": period_ended,
                "derived_loads_dispatched": loads,
                "derived_volume_bf": volume,
                "overlapping_report_ids": sorted(overlapping),
                "next_report_version": next_version,
            }
        except _ToolError as exc:
            return exc.envelope

    @tool
    def export_production_report(
        self,
        production_report_id: Optional[str] = None,
        report_status: Literal["SUBMITTED", "VOID"] = "SUBMITTED",
        report_period_start: Optional[str] = None,
        report_period_end: Optional[str] = None,
        weight_tons: Optional[float] = None,
    ) -> dict:
        """Submit, correct or terminally withdraw a weekly production report to Cold Brook Forestry.

        SUBMITTED requires a stored work order and a period that has ended in America/New_York; loads and
        volume are derived from current LOADED tickets in the period and may not be supplied. weight_tons
        is the supervisor's own one-decimal observation: greater than 0.0 when loads exist, exactly 0.0
        otherwise. Current SUBMITTED reports with different identifiers may not overlap. VOID requires an
        existing SUBMITTED identifier and copies its period, loads, volume and weight.

        Args:
            production_report_id: Omit for a new report; supply an existing identifier to correct or void it.
            report_status: SUBMITTED to create or correct, VOID to retire terminally.
            report_period_start: Inclusive weekly start calendar date, required when SUBMITTED.
            report_period_end: Inclusive weekly end calendar date, required when SUBMITTED.
            weight_tons: Supervisor-supplied US short tons to one decimal place, required when SUBMITTED.

        Returns:
            The flat twelve-key production-report wire at payload_path [] for the new version, including
            production_report_id, report_version and report_status; refusals leave state unchanged.
        """
        try:
            if report_status not in ("SUBMITTED", "VOID"):
                raise _ToolError("INVALID_STATUS", "report_status must be SUBMITTED or VOID.", "report_status")
            if production_report_id is not None:
                _expect_str(production_report_id, "production_report_id")

            if report_status == "VOID":
                if production_report_id is None:
                    raise _ToolError(
                        "MISSING_ARGUMENT",
                        "production_report_id is required to withdraw a production report.",
                        "production_report_id",
                    )
                current = self._current_report(production_report_id)
                if current is None:
                    raise _ToolError(
                        "NOT_FOUND",
                        f"No production report {production_report_id} is stored; submit it before withdrawing it.",
                        "production_report_id",
                    )
                if current.report_status != "SUBMITTED":
                    raise _ToolError(
                        "REPORT_VOID",
                        f"Production report {production_report_id} version {current.report_version} is already "
                        "VOID; the identifier is terminal.",
                        "production_report_id",
                    )
                if report_period_start is not None or report_period_end is not None or weight_tons is not None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "report_period_start, report_period_end and weight_tons must be omitted for a VOID version; "
                        "the current period, loads, volume and weight are copied.",
                        "report_status",
                    )
                try:
                    record = ProductionReport(
                        **{
                            **current.model_dump(),
                            "report_version": current.report_version + 1,
                            "report_status": "VOID",
                            "submitted_at": _fmt_ts(self._now()),
                        }
                    )
                except ValidationError as exc:
                    return _refusal_from_validation(exc)
                payload = self._report_wire(record)
                self.config.production_reports[
                    _report_key(production_report_id, record.report_version)
                ] = record
                return payload

            if report_period_start is None or report_period_end is None:
                raise _ToolError(
                    "MISSING_ARGUMENT",
                    "report_period_start and report_period_end are required for a SUBMITTED report.",
                    "report_period_start",
                )
            start = _parse_date(report_period_start, "report_period_start")
            end = _parse_date(report_period_end, "report_period_end")
            if end < start:
                raise _ToolError(
                    "INVALID_DATE", "report_period_end must be on or after report_period_start.", "report_period_end"
                )
            if weight_tons is None:
                raise _ToolError(
                    "MISSING_ARGUMENT", "weight_tons is required for a SUBMITTED report.", "weight_tons"
                )
            weight = _expect_number(weight_tons, "weight_tons")
            if Decimal(str(weight)).as_tuple().exponent < -1:
                raise _ToolError(
                    "INVALID_ARGUMENT", "weight_tons must use at most one decimal place.", "weight_tons"
                )

            work_order = self._current_work_order()
            if work_order is None:
                raise _ToolError(
                    "NO_WORK_ORDER",
                    "No harvest work order is stored, so sale, tract and logger cannot be copied onto the report.",
                )
            now = self._now()
            if now.astimezone(self._zone()).date() <= end:
                raise _ToolError(
                    "PERIOD_NOT_ENDED",
                    f"The report period ends on {report_period_end}; a report may be submitted only on or after "
                    f"{end + timedelta(days=1):%Y-%m-%d} in America/New_York.",
                    "report_period_end",
                )
            loads, volume = self._derive_period(start, end)
            if loads == 0:
                if Decimal(str(weight)) != 0:
                    raise _ToolError(
                        "INVALID_WEIGHT",
                        "weight_tons must be exactly 0.0 because the period contains no current LOADED load tickets.",
                        "weight_tons",
                    )
            elif Decimal(str(weight)) <= 0:
                raise _ToolError(
                    "INVALID_WEIGHT",
                    f"weight_tons must be greater than 0.0 because the period contains {loads} current LOADED load "
                    "tickets.",
                    "weight_tons",
                )

            overlapping = [
                record.production_report_id
                for record in self._current_submitted_reports()
                if record.production_report_id != production_report_id
                and start <= date.fromisoformat(record.report_period_end)
                and date.fromisoformat(record.report_period_start) <= end
            ]
            if overlapping:
                raise _ToolError(
                    "OVERLAPPING_REPORT",
                    f"Current SUBMITTED reports {sorted(overlapping)} already cover an overlapping period; correct or "
                    "void them before reporting this period.",
                    "report_period_start",
                )

            if production_report_id is None:
                report_id = self._next_business_id(self.config.production_reports, PRODUCTION_REPORT_ID_PREFIX)
                version = 1
            else:
                current = self._current_report(production_report_id)
                if current is None:
                    raise _ToolError(
                        "NOT_FOUND",
                        f"No production report {production_report_id} is stored; omit production_report_id to submit "
                        "a new report.",
                        "production_report_id",
                    )
                if current.report_status != "SUBMITTED":
                    raise _ToolError(
                        "REPORT_VOID",
                        f"Production report {production_report_id} version {current.report_version} is VOID; the "
                        "identifier is terminal, so submit a new report instead.",
                        "production_report_id",
                    )
                if (
                    current.report_period_start == report_period_start
                    and current.report_period_end == report_period_end
                    and current.loads_dispatched == loads
                    and current.volume_bf == volume
                    and Decimal(str(current.weight_tons)) == Decimal(str(weight))
                ):
                    raise _ToolError(
                        "NO_CHANGE",
                        f"Production report {production_report_id} version {current.report_version} already carries "
                        "this period, loads, volume and weight; change a value to issue a corrected version.",
                        "production_report_id",
                    )
                report_id = production_report_id
                version = current.report_version + 1

            try:
                record = ProductionReport(
                    production_report_id=report_id,
                    report_version=version,
                    sale_id=work_order.sale_id,
                    tract_id=work_order.tract_id,
                    logger_id=work_order.logger_id,
                    report_period_start=report_period_start,
                    report_period_end=report_period_end,
                    loads_dispatched=loads,
                    volume_bf=volume,
                    weight_tons=weight,
                    report_status="SUBMITTED",
                    submitted_at=_fmt_ts(now),
                )
            except ValidationError as exc:
                return _refusal_from_validation(exc)
            payload = self._report_wire(record)
            self.config.production_reports[_report_key(report_id, version)] = record
            return payload
        except _ToolError as exc:
            return exc.envelope

    @tool
    def list_production_reports(
        self,
        production_report_id: Optional[str] = None,
        report_version: Optional[int] = None,
        report_status: Optional[Literal["SUBMITTED", "VOID"]] = None,
        current_only: bool = False,
        report_period_start: Optional[str] = None,
        report_period_end: Optional[str] = None,
    ) -> dict:
        """List production-report versions with currentness and staleness against current load tickets.

        Read-only. Rows are ordered by production_report_id then report_version. A current SUBMITTED report
        is stale when the loads or volume re-derived for its stored period differ from the stored figures,
        which happens after a load ticket is voided or corrected.

        Args:
            production_report_id: Optional exact report identifier filter.
            report_version: Optional exact report version filter.
            report_status: Optional SUBMITTED or VOID filter.
            current_only: When true, return only the highest report_version for each production_report_id.
            report_period_start: Optional exact report_period_start date filter, YYYY-MM-DD.
            report_period_end: Optional exact report_period_end date filter, YYYY-MM-DD.

        Returns:
            production_reports rows carrying the twelve wire fields plus is_current, is_stale,
            current_derived_loads_dispatched and current_derived_volume_bf for each row's stored period.
        """
        try:
            if production_report_id is not None:
                _expect_str(production_report_id, "production_report_id")
            if report_version is not None:
                _expect_int(report_version, "report_version", minimum=1)
            if report_status is not None and report_status not in ("SUBMITTED", "VOID"):
                raise _ToolError("INVALID_STATUS", "report_status must be SUBMITTED or VOID.", "report_status")
            if not isinstance(current_only, bool):
                raise _ToolError("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")
            if report_period_start is not None:
                _parse_date(report_period_start, "report_period_start")
            if report_period_end is not None:
                _parse_date(report_period_end, "report_period_end")

            newest: Dict[str, int] = {}
            for record in self.config.production_reports.values():
                newest[record.production_report_id] = max(
                    newest.get(record.production_report_id, 0), record.report_version
                )

            rows = []
            for record in sorted(
                self.config.production_reports.values(),
                key=lambda rec: (rec.production_report_id, rec.report_version),
            ):
                is_current = newest.get(record.production_report_id) == record.report_version
                if production_report_id is not None and record.production_report_id != production_report_id:
                    continue
                if report_version is not None and record.report_version != report_version:
                    continue
                if report_status is not None and record.report_status != report_status:
                    continue
                if current_only and not is_current:
                    continue
                if report_period_start is not None and record.report_period_start != report_period_start:
                    continue
                if report_period_end is not None and record.report_period_end != report_period_end:
                    continue
                derived_loads, derived_volume = self._derive_period(
                    date.fromisoformat(record.report_period_start),
                    date.fromisoformat(record.report_period_end),
                )
                row = self._report_wire(record)
                row.update(
                    {
                        "is_current": is_current,
                        "is_stale": bool(
                            is_current
                            and record.report_status == "SUBMITTED"
                            and (
                                record.loads_dispatched != derived_loads
                                or record.volume_bf != derived_volume
                            )
                        ),
                        "current_derived_loads_dispatched": derived_loads,
                        "current_derived_volume_bf": derived_volume,
                    }
                )
                rows.append(row)
            return {"production_reports": rows}
        except _ToolError as exc:
            return exc.envelope


TOOL_CLASS = NorthBranchLogging
