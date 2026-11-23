"""Kearsarge Sawmill scale-house and log-procurement environment.

Scope: authoritative scale measurement (International 1/4-inch net scale, mill
weights, grade and acceptance) and periodic settlement statements for the
Cold Brook Tract 7 pay-as-cut sale TS-2026-014. The mill does not harvest,
hold transport custody, issue load tickets, hold town permits or execute
payment.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - deterministic US Eastern fallback
    _EASTERN = None


# ---------------------------------------------------------------------------
# Shared closed vocabularies
# ---------------------------------------------------------------------------

SPECIES_CODES: List[str] = ["SPF", "HEM", "HWD", "WP"]
PRODUCT_CODES: List[str] = ["SAWLOG", "PULP", "VENEER"]
GRADE_CODES: List[str] = ["F1", "F2", "F3", "PULP"]
CUSTODY_STATUSES: List[str] = ["DELIVERED", "REJECTED", "SHORT"]
DISPOSITIONS: List[str] = ["ACCEPTED", "DOWNGRADED", "REJECTED"]
SETTLEMENT_STATUSES: List[str] = ["ISSUED", "VOID"]

GRADE_MAX_DEDUCTION: Dict[str, Decimal] = {
    "F1": Decimal("40"),
    "F2": Decimal("50"),
    "F3": Decimal("50"),
}

_MEASUREMENT_PREFIX = "MS-2026-"
_TICKET_PREFIX = "ST-2026-"
_SETTLEMENT_PREFIX = "SET-2026-"

_STALE_REASON_ORDER = [
    "SUPERSEDED_TICKET_VERSION",
    "RETIRED_TICKET",
    "STALE_DELIVERY_CITATION",
]

_BLOCK_FIELDS = {
    "PERIOD_NOT_CLOSED": "period_end",
    "PERIOD_OVERLAPS_LIVE_SETTLEMENT": "period_end",
    "STALE_DELIVERY_CITATION": "period_start",
    "EMPTY_PERIOD": "period_start",
    "INVALID_DEDUCTION_CODE": "deductions",
    "INVALID_PERIOD": "period_start",
}


class ToolError(Exception):
    """A controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


# ---------------------------------------------------------------------------
# Time helpers (deterministic: the clock is state, never the wall clock)
# ---------------------------------------------------------------------------


def _parse_ts(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-06-18T16:00:00Z.",
            field,
        )
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-06-18T16:00:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC offset, for example a trailing Z.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _stamp(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, nth: int) -> int:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return 1 + offset + 7 * (nth - 1)


def _ny_date(moment: datetime) -> date:
    moment = moment.astimezone(timezone.utc)
    if _EASTERN is not None:
        return moment.astimezone(_EASTERN).date()
    year = moment.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2), 7, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1), 6, tzinfo=timezone.utc)
    hours = -4 if dst_start <= moment < dst_end else -5
    return (moment + timedelta(hours=hours)).date()


def _parse_date(value: str, field: str, code: str = "INVALID_PERIOD") -> date:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(code, f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ToolError(code, f"{field} must be a calendar date in YYYY-MM-DD form.", field)


# ---------------------------------------------------------------------------
# Argument contract helpers (annotations alone do not validate at runtime)
# ---------------------------------------------------------------------------


def _require_str(value, field: str, code: str = "INVALID_ARGUMENT") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(code, f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None, code: str = "INVALID_ARGUMENT") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(code, f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise ToolError(code, f"{field} must be at least {minimum}.", field)
    return value


def _require_number(value, field: str, exclusive_min=None, code: str = "INVALID_ARGUMENT") -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError(code, f"{field} must be a number.", field)
    dec = Decimal(str(value))
    if not dec.is_finite():
        raise ToolError(code, f"{field} must be a finite number.", field)
    if exclusive_min is not None and dec <= Decimal(str(exclusive_min)):
        raise ToolError(code, f"{field} must be greater than {exclusive_min}.", field)
    return dec


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _tons(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class DeliveryConfirmation(BaseModel):
    delivery_id: str = Field(description="Hauler business ID of the delivery, e.g. DEL-2026-0001.")
    delivery_version: int = Field(ge=1, description="Version of the delivery_id; the highest received version is current.")
    load_ticket_id: str = Field(description="Echoed citation of the logger's load ticket, e.g. LT-2026-0001.")
    load_ticket_version: int = Field(ge=1, description="Echoed citation of the load-ticket version.")
    sale_id: str = Field(description="Sale identifier, TS-2026-014.")
    tract_id: str = Field(description="Tract identifier, MR-07.")
    logger_id: str = Field(description="Timber producer, LOG-0018.")
    hauler_id: str = Field(description="Delivering hauler, HAUL-0009.")
    mill_id: str = Field(description="Receiving mill, MILL-0003.")
    species_code: Literal["SPF", "HEM", "HWD", "WP"] = Field(description="Species code declared by the hauler.")
    product_code: Literal["SAWLOG", "PULP", "VENEER"] = Field(description="Product code declared by the hauler.")
    volume_bf: int = Field(ge=0, description="Hauler-declared board feet; a claim, not a measurement.")
    weight_tons: float = Field(gt=0, description="Hauler-declared US short tons to one decimal place.")
    seal_number: Optional[str] = Field(default=None, description="Seal applied at the landing; null when none was applied.")
    delivered_at: str = Field(description="ISO 8601 UTC custody-transfer timestamp at the scale house.")
    custody_status: Literal["DELIVERED", "REJECTED", "SHORT"] = Field(description="Custody status reported by the hauler.")


class ScalingEntry(BaseModel):
    scaling_length_ft: float = Field(gt=0, description="Scaling length in feet for one log.")
    small_end_diameter_in: float = Field(gt=0, description="Small-end scaling diameter inside bark, inches.")
    gross_board_feet: int = Field(ge=0, description="International 1/4-inch gross scale for the log.")
    defect_deduction_bf: int = Field(ge=0, description="Board-foot deduction for scaling defects on the log.")
    deduction_percent: float = Field(ge=0, description="Derived deduction as a percentage of the log's gross scale.")


class ScaleMeasurement(BaseModel):
    measurement_id: str = Field(description="Mill-local measurement identifier, e.g. MS-2026-0001.")
    delivery_id: str = Field(description="Received delivery that was on the truck.")
    delivery_version: int = Field(ge=1, description="Delivery version on the truck when scaled.")
    measured_at: str = Field(description="ISO 8601 UTC scale-house time; becomes the scale ticket's scaled_at.")
    gross_weight_lb: int = Field(gt=0, description="Loaded vehicle weight in pounds from the mill scale.")
    tare_weight_lb: int = Field(gt=0, description="Empty vehicle weight in pounds.")
    net_weight_lb: int = Field(ge=0, description="Derived gross minus tare in pounds.")
    net_weight_tons: float = Field(ge=0, description="Derived net pounds over 2000, half-up to one decimal.")
    scaling_entries: List[ScalingEntry] = Field(description="One entry per scaled log.")
    gross_board_feet: int = Field(ge=0, description="Sum of the entries' gross_board_feet.")
    defect_deduction_bf: int = Field(ge=0, description="Sum of the entries' defect_deduction_bf.")
    net_board_feet: int = Field(ge=0, description="Gross board feet minus defect deductions.")


class ScaleTicket(BaseModel):
    scale_ticket_id: str = Field(description="Mill-issued scale ticket business ID, e.g. ST-2026-0042.")
    scale_version: int = Field(ge=1, description="Version of the scale ticket; the highest version is current.")
    delivery_id: str = Field(description="Delivery whose current version was scaled.")
    delivery_version: int = Field(ge=1, description="Delivery version the ticket cites.")
    load_ticket_id: str = Field(description="Load ticket ID echoed from the cited delivery version.")
    load_ticket_version: int = Field(ge=1, description="Load ticket version echoed from the cited delivery version.")
    sale_id: str = Field(description="Sale identifier, TS-2026-014.")
    tract_id: str = Field(description="Tract identifier, MR-07.")
    logger_id: str = Field(description="Timber producer, LOG-0018.")
    hauler_id: str = Field(description="Hauler recipient of the ticket, HAUL-0009.")
    mill_id: str = Field(description="Issuing mill, MILL-0003.")
    species_code: Literal["SPF", "HEM", "HWD", "WP"] = Field(description="Species echoed from the delivery.")
    product_code: Literal["SAWLOG", "PULP", "VENEER"] = Field(description="Product echoed from the delivery.")
    scale_volume_bf: int = Field(ge=0, description="Net board feet under the International 1/4-inch rule.")
    weight_tons: float = Field(ge=0, description="Mill scale net short tons to one decimal place.")
    grade_code: Literal["F1", "F2", "F3", "PULP"] = Field(description="Grade assigned to the load.")
    disposition: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"] = Field(description="Mill disposition of the load.")
    rejection_reason: Optional[str] = Field(default=None, description="Reason code; null for ACCEPTED.")
    scaled_at: str = Field(description="ISO 8601 UTC scale event time taken from the measurement.")
    measurement_id: str = Field(description="Mill-local measurement this version was issued from.")
    retired: bool = Field(default=False, description="Mill-local retirement of this exact version; never transmitted.")
    retired_at: Optional[str] = Field(default=None, description="ISO 8601 UTC retirement time; null while not retired.")


class SettlementStatement(BaseModel):
    settlement_id: str = Field(description="Settlement business ID, e.g. SET-2026-0007.")
    settlement_version: int = Field(ge=1, description="Version of the settlement; the highest version is current.")
    sale_id: str = Field(description="Sale identifier, TS-2026-014.")
    tract_id: str = Field(description="Tract identifier, MR-07.")
    landowner_id: str = Field(description="Landowner paid by the obligation, OWN-0042.")
    mill_id: str = Field(description="Issuing mill, MILL-0003.")
    period_start: str = Field(description="Inclusive first calendar date of the period, America/New_York.")
    period_end: str = Field(description="Inclusive last calendar date of the period, America/New_York.")
    load_count: int = Field(ge=0, description="Number of included current scale-ticket versions.")
    total_volume_bf: int = Field(ge=0, description="Sum of included net board feet.")
    total_weight_tons: float = Field(ge=0, description="Sum of included tons, half-up to one decimal.")
    gross_amount_usd: float = Field(ge=0, description="Sum of the rounded ticket line amounts, USD.")
    deductions_usd: float = Field(ge=0, description="Sum of the deduction lines, USD.")
    net_amount_usd: float = Field(description="Gross amount minus deductions, USD.")
    currency: str = Field(description="Always USD.")
    settlement_status: Literal["ISSUED", "VOID"] = Field(description="ISSUED obligation or terminal VOID.")
    issued_at: str = Field(description="ISO 8601 UTC time this version was issued or voided.")


class SettlementLine(BaseModel):
    settlement_id: str = Field(description="Owning settlement business ID.")
    settlement_version: int = Field(ge=1, description="Owning settlement version.")
    line_type: Literal["TICKET", "DEDUCTION"] = Field(description="TICKET line or DEDUCTION line.")
    scale_ticket_id: Optional[str] = Field(default=None, description="Included ticket ID; null on DEDUCTION lines.")
    scale_version: Optional[int] = Field(default=None, description="Included ticket version; null on DEDUCTION lines.")
    species_code: Optional[str] = Field(default=None, description="Species of the included ticket.")
    product_code: Optional[str] = Field(default=None, description="Product of the included ticket.")
    grade_code: Optional[str] = Field(default=None, description="Grade of the included ticket.")
    scale_volume_bf: Optional[int] = Field(default=None, description="Net board feet contributed by the ticket.")
    weight_tons: Optional[float] = Field(default=None, description="Tons contributed by the ticket, one decimal.")
    rate_usd_per_mbf: Optional[float] = Field(default=None, description="Rate applied, USD per 1,000 board feet.")
    deduction_code: Optional[str] = Field(default=None, description="Deduction reason code; null on TICKET lines.")
    amount_usd: float = Field(description="Ticket line amount or deduction amount, USD to two decimals.")


class RateCardEntry(BaseModel):
    species_code: str = Field(description="Species code the row prices.")
    product_code: str = Field(description="Product code the row prices.")
    grade_code: str = Field(description="Grade code the row prices.")
    rate_usd_per_mbf: float = Field(ge=0, description="Pay-as-cut rate in USD per 1,000 board feet.")
    currency: str = Field(description="Always USD.")
    sale_id: str = Field(description="Sale the rate applies to, TS-2026-014.")


class GradeCodeEntry(BaseModel):
    code: str = Field(description="Grade code: F1, F2, F3 or PULP.")
    criteria: str = Field(description="Short description of the yard's grading criteria for the code.")


class ReasonCode(BaseModel):
    code: str = Field(description="Mill-local reason code.")
    kind: Literal["REJECTION", "DEDUCTION"] = Field(description="REJECTION for ticket reasons, DEDUCTION for settlement deductions.")
    description: str = Field(description="Short human-readable meaning used at the scale house.")


class MillProfile(BaseModel):
    mill_id: str = Field(description="MILL-0003.")
    mill_name: str = Field(description="Kearsarge Sawmill.")
    scale_house_id: str = Field(description="Scale-house identity used on local measurement records.")
    sale_id: str = Field(description="TS-2026-014, the mill's only sale.")
    tract_id: str = Field(description="MR-07.")
    landowner_id: str = Field(description="OWN-0042.")
    currency: str = Field(description="USD.")
    time_zone: str = Field(description="America/New_York, the zone used for settlement period dates.")


def _default_mill_profile() -> MillProfile:
    return MillProfile(
        mill_id="MILL-0003",
        mill_name="Kearsarge Sawmill",
        scale_house_id="SCALE-MILL-0003",
        sale_id="TS-2026-014",
        tract_id="MR-07",
        landowner_id="OWN-0042",
        currency="USD",
        time_zone="America/New_York",
    )


_RATE_ROWS = [
    ("SPF", "SAWLOG", "F1", "430.00"),
    ("SPF", "SAWLOG", "F2", "385.00"),
    ("SPF", "SAWLOG", "F3", "330.00"),
    ("SPF", "PULP", "PULP", "95.00"),
    ("HEM", "SAWLOG", "F2", "350.00"),
    ("HEM", "SAWLOG", "F3", "300.00"),
    ("HEM", "PULP", "PULP", "85.00"),
    ("HWD", "SAWLOG", "F1", "620.00"),
    ("HWD", "SAWLOG", "F2", "540.00"),
    ("HWD", "SAWLOG", "F3", "470.00"),
    ("WP", "SAWLOG", "F1", "560.00"),
    ("WP", "SAWLOG", "F2", "460.00"),
    ("WP", "SAWLOG", "F3", "390.00"),
]


def _default_rate_card() -> Dict[str, RateCardEntry]:
    rows: Dict[str, RateCardEntry] = {}
    for species, product, grade, rate in _RATE_ROWS:
        rows[f"{species}|{product}|{grade}"] = RateCardEntry(
            species_code=species,
            product_code=product,
            grade_code=grade,
            rate_usd_per_mbf=float(rate),
            currency="USD",
            sale_id="TS-2026-014",
        )
    return rows


def _default_grade_codes() -> List[GradeCodeEntry]:
    return [
        GradeCodeEntry(
            code="F1",
            criteria="Smallest scaling diameter class with the longest clear cuttings, max scaling deduction 40 percent",
        ),
        GradeCodeEntry(
            code="F2",
            criteria="Mid diameter and clear-cuttings requirements, max scaling deduction 50 percent",
        ),
        GradeCodeEntry(
            code="F3",
            criteria="Lowest sawlog class, max scaling deduction 50 percent",
        ),
        GradeCodeEntry(
            code="PULP",
            criteria="Below F3 thresholds or no merchantable sawlog content",
        ),
    ]


def _default_reason_codes() -> Dict[str, ReasonCode]:
    rows = [
        ("DEFECT_DEDUCTION_EXCEEDED", "REJECTION", "Scaling deductions leave less merchantable content than the grade allows"),
        ("SWEEP_BEYOND_LIMIT", "REJECTION", "Sweep or crook exceeds the allowance for the assigned grade"),
        ("UNDERSIZE_SCALING_DIAMETER", "REJECTION", "Small-end scaling diameter is below the minimum for the grade"),
        ("SHORT_LENGTH", "REJECTION", "Scaling length is below the minimum for the grade"),
        ("ROT_OR_SHAKE", "REJECTION", "Decay or shake makes the log unmerchantable"),
        ("SPECIES_NOT_IN_PURCHASE_SPEC", "REJECTION", "Species is outside the mill's purchase spec for the sale"),
        ("PRODUCT_MISMATCH", "REJECTION", "Product is outside the mill's purchase spec for the sale"),
        ("HAUL_ALLOWANCE", "DEDUCTION", "Agreed hauling allowance withheld from the statement"),
        ("DAMAGE_CHARGEBACK", "DEDUCTION", "Chargeback for damage attributed to the harvest operation"),
        ("SCALE_ADJUSTMENT", "DEDUCTION", "Agreed scale reconciliation adjustment"),
    ]
    return {
        code: ReasonCode(code=code, kind=kind, description=description)
        for code, kind, description in rows
    }


class KearsargeSawmillState(BaseModel):
    current_time: str = Field(
        default="2026-06-15T11:00:00+00:00",
        description="ISO 8601 UTC instant the environment reads as now; advanced only by the runtime.",
    )
    mill_profile: MillProfile = Field(default_factory=_default_mill_profile, description="Seeded mill identity.")
    species_codes: List[str] = Field(default_factory=lambda: list(SPECIES_CODES), description="Seeded species catalog.")
    product_codes: List[str] = Field(default_factory=lambda: list(PRODUCT_CODES), description="Seeded product catalog.")
    grade_codes: List[GradeCodeEntry] = Field(default_factory=_default_grade_codes, description="Seeded grade catalog.")
    rate_card: Dict[str, RateCardEntry] = Field(
        default_factory=_default_rate_card,
        description="Seeded purchase spec and pay-as-cut rate card keyed species|product|grade.",
    )
    reason_codes: Dict[str, ReasonCode] = Field(
        default_factory=_default_reason_codes,
        description="Seeded rejection and deduction reason catalogs keyed by code.",
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Received delivery-confirmation versions keyed delivery_id#delivery_version.",
    )
    scale_measurements: Dict[str, ScaleMeasurement] = Field(
        default_factory=dict,
        description="Immutable scale-house measurements keyed by measurement_id.",
    )
    scale_tickets: Dict[str, ScaleTicket] = Field(
        default_factory=dict,
        description="Scale-ticket versions keyed scale_ticket_id#scale_version.",
    )
    settlements: Dict[str, SettlementStatement] = Field(
        default_factory=dict,
        description="Settlement-statement versions keyed settlement_id#settlement_version.",
    )
    settlement_lines: Dict[str, SettlementLine] = Field(
        default_factory=dict,
        description="Version-specific settlement lines keyed settlement_id#version#index.",
    )
    measurement_seq: int = Field(default=0, ge=0, description="Last measurement serial allocated.")
    scale_ticket_seq: int = Field(default=0, ge=0, description="Last scale-ticket serial allocated.")
    settlement_seq: int = Field(default=0, ge=0, description="Last settlement serial allocated.")


DATABASE_SCHEMA = [
    DeliveryConfirmation,
    ScalingEntry,
    ScaleMeasurement,
    ScaleTicket,
    SettlementStatement,
    SettlementLine,
    RateCardEntry,
    GradeCodeEntry,
    ReasonCode,
    MillProfile,
    KearsargeSawmillState,
]


AUTHORING_POLICY = {
    "seed": [
        "/mill_profile",
        "/species_codes",
        "/product_codes",
        "/grade_codes",
        "/rate_card",
        "/reason_codes",
        "/delivery_confirmations",
    ],
    "advance": [],
    "protected": ["/measurement_seq", "/scale_ticket_seq", "/settlement_seq"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject seed edits that break mill links or rewrite committed records."""
    profile = after.get("mill_profile") or {}
    species = after.get("species_codes") or []
    products = after.get("product_codes") or []
    for key, row in (after.get("delivery_confirmations") or {}).items():
        if row.get("mill_id") != profile.get("mill_id"):
            raise ValueError(
                f"delivery_confirmations[{key}].mill_id is {row.get('mill_id')!r}; "
                f"the mill profile requires {profile.get('mill_id')!r}."
            )
        if row.get("sale_id") != profile.get("sale_id"):
            raise ValueError(
                f"delivery_confirmations[{key}].sale_id is {row.get('sale_id')!r}; "
                f"the mill profile requires {profile.get('sale_id')!r}."
            )
        if row.get("tract_id") != profile.get("tract_id"):
            raise ValueError(
                f"delivery_confirmations[{key}].tract_id is {row.get('tract_id')!r}; "
                f"the mill profile requires {profile.get('tract_id')!r}."
            )
        if row.get("species_code") not in species:
            raise ValueError(
                f"delivery_confirmations[{key}].species_code is {row.get('species_code')!r}; "
                f"accepted values are {species}."
            )
        if row.get("product_code") not in products:
            raise ValueError(
                f"delivery_confirmations[{key}].product_code is {row.get('product_code')!r}; "
                f"accepted values are {products}."
            )
    for key, row in (after.get("rate_card") or {}).items():
        if row.get("sale_id") != profile.get("sale_id"):
            raise ValueError(
                f"rate_card[{key}].sale_id is {row.get('sale_id')!r}; "
                f"the mill profile requires {profile.get('sale_id')!r}."
            )
        if row.get("currency") != profile.get("currency"):
            raise ValueError(
                f"rate_card[{key}].currency is {row.get('currency')!r}; "
                f"the mill profile requires {profile.get('currency')!r}."
            )
    for collection in ("scale_measurements", "scale_tickets", "settlements", "settlement_lines"):
        previous = before.get(collection) or {}
        current = after.get(collection) or {}
        for key, row in previous.items():
            if key not in current:
                raise ValueError(
                    f"{collection}[{key}] is committed history and cannot be removed; "
                    "correct a record by adding a new version instead."
                )
            if current[key] != row:
                raise ValueError(
                    f"{collection}[{key}] is committed history and cannot be rewritten; "
                    "issue a new version and keep this row unchanged."
                )


class KearsargeSawmill:
    """Scale-house and log-procurement desk for Kearsarge Sawmill (MILL-0003)."""

    def __init__(self, config: dict):
        self.config = KearsargeSawmillState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _state(self) -> dict:
        return self.config.model_dump()

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _now_stamp(self) -> str:
        return _stamp(self._now())

    def _current_delivery(self, state: dict, delivery_id: str) -> Optional[dict]:
        rows = [row for row in state["delivery_confirmations"].values() if row["delivery_id"] == delivery_id]
        if not rows:
            return None
        return max(rows, key=lambda row: row["delivery_version"])

    def _current_ticket_map(self, state: dict) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for row in state["scale_tickets"].values():
            tid = row["scale_ticket_id"]
            known = out.get(tid)
            if known is None or row["scale_version"] > known["scale_version"]:
                out[tid] = row
        return out

    def _current_settlement_map(self, state: dict) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for row in state["settlements"].values():
            sid = row["settlement_id"]
            known = out.get(sid)
            if known is None or row["settlement_version"] > known["settlement_version"]:
                out[sid] = row
        return out

    def _live_settlements(self, state: dict) -> List[dict]:
        rows = [
            row
            for row in self._current_settlement_map(state).values()
            if row["settlement_status"] == "ISSUED"
        ]
        return sorted(rows, key=lambda row: row["settlement_id"])

    def _settlement_lines(self, state: dict, settlement_id: str, version: int) -> List[dict]:
        rows = [
            row
            for row in state["settlement_lines"].values()
            if row["settlement_id"] == settlement_id and row["settlement_version"] == version
        ]
        return sorted(
            rows,
            key=lambda row: (
                row["line_type"] != "TICKET",
                row["scale_ticket_id"] or "",
                row["scale_version"] or 0,
                row["deduction_code"] or "",
                row["amount_usd"],
            ),
        )

    def _delivery_citation_current(self, state: dict, ticket: dict) -> bool:
        current = self._current_delivery(state, ticket["delivery_id"])
        return current is not None and current["delivery_version"] == ticket["delivery_version"]

    def _settlement_membership(self, state: dict, ticket_id: str, version: int) -> Optional[dict]:
        for statement in self._live_settlements(state):
            for line in self._settlement_lines(state, statement["settlement_id"], statement["settlement_version"]):
                if (
                    line["line_type"] == "TICKET"
                    and line["scale_ticket_id"] == ticket_id
                    and line["scale_version"] == version
                ):
                    return {
                        "settlement_id": statement["settlement_id"],
                        "settlement_version": statement["settlement_version"],
                        "settlement_status": statement["settlement_status"],
                    }
        return None

    @staticmethod
    def _codes_of_kind(state: dict, kind: str) -> List[str]:
        return sorted(
            row["code"] for row in state["reason_codes"].values() if row["kind"] == kind
        )

    @staticmethod
    def _next_serial(existing_ids: List[str], prefix: str, counter: int):
        highest = 0
        for identifier in existing_ids:
            if isinstance(identifier, str) and identifier.startswith(prefix):
                suffix = identifier[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        serial = max(highest, counter) + 1
        return f"{prefix}{serial:04d}", serial

    @staticmethod
    def _rate_for(state: dict, species: str, product: str, grade: str) -> Optional[Decimal]:
        row = state["rate_card"].get(f"{species}|{product}|{grade}")
        if row is None:
            return None
        return Decimal(str(row["rate_usd_per_mbf"]))

    @staticmethod
    def _purchase_spec(state: dict, species: str, product: str) -> str:
        rows = list(state["rate_card"].values())
        if not any(row["species_code"] == species for row in rows):
            return "SPECIES_NOT_IN_PURCHASE_SPEC"
        if not any(
            row["species_code"] == species and row["product_code"] == product for row in rows
        ):
            return "PRODUCT_NOT_IN_PURCHASE_SPEC"
        return ""

    @staticmethod
    def _ticket_wire(row: dict) -> dict:
        return {
            "scale_ticket_id": row["scale_ticket_id"],
            "scale_version": row["scale_version"],
            "delivery_id": row["delivery_id"],
            "delivery_version": row["delivery_version"],
            "load_ticket_id": row["load_ticket_id"],
            "load_ticket_version": row["load_ticket_version"],
            "sale_id": row["sale_id"],
            "tract_id": row["tract_id"],
            "logger_id": row["logger_id"],
            "hauler_id": row["hauler_id"],
            "mill_id": row["mill_id"],
            "species_code": row["species_code"],
            "product_code": row["product_code"],
            "scale_volume_bf": row["scale_volume_bf"],
            "weight_tons": row["weight_tons"],
            "grade_code": row["grade_code"],
            "disposition": row["disposition"],
            "rejection_reason": row["rejection_reason"],
            "scaled_at": row["scaled_at"],
        }

    @staticmethod
    def _settlement_wire(row: dict) -> dict:
        return {
            "settlement_id": row["settlement_id"],
            "settlement_version": row["settlement_version"],
            "sale_id": row["sale_id"],
            "tract_id": row["tract_id"],
            "landowner_id": row["landowner_id"],
            "mill_id": row["mill_id"],
            "period_start": row["period_start"],
            "period_end": row["period_end"],
            "load_count": row["load_count"],
            "total_volume_bf": row["total_volume_bf"],
            "total_weight_tons": row["total_weight_tons"],
            "gross_amount_usd": row["gross_amount_usd"],
            "deductions_usd": row["deductions_usd"],
            "net_amount_usd": row["net_amount_usd"],
            "currency": row["currency"],
            "settlement_status": row["settlement_status"],
            "issued_at": row["issued_at"],
        }

    def _ticket_listing(self, state: dict, row: dict) -> dict:
        current = self._current_ticket_map(state).get(row["scale_ticket_id"])
        versions = [
            other["scale_version"]
            for other in state["scale_tickets"].values()
            if other["scale_ticket_id"] == row["scale_ticket_id"]
        ]
        lower = [version for version in versions if version < row["scale_version"]]
        payload = self._ticket_wire(row)
        payload.update(
            {
                "current": current is not None and current["scale_version"] == row["scale_version"],
                "predecessor_version": max(lower) if lower else None,
                "measurement_id": row["measurement_id"],
                "retired": row["retired"],
                "retired_at": row["retired_at"],
                "delivery_citation_current": self._delivery_citation_current(state, row),
                "settlement_membership": self._settlement_membership(
                    state, row["scale_ticket_id"], row["scale_version"]
                ),
            }
        )
        return payload

    def _settlement_listing(self, state: dict, row: dict) -> dict:
        versions = [
            other["settlement_version"]
            for other in state["settlements"].values()
            if other["settlement_id"] == row["settlement_id"]
        ]
        lower = [version for version in versions if version < row["settlement_version"]]
        current_version = max(versions) if versions else row["settlement_version"]

        lines = []
        stale_reasons: List[str] = []
        current_tickets = self._current_ticket_map(state)
        for line in self._settlement_lines(state, row["settlement_id"], row["settlement_version"]):
            if line["line_type"] == "TICKET":
                lines.append(
                    {
                        "line_type": "TICKET",
                        "scale_ticket_id": line["scale_ticket_id"],
                        "scale_version": line["scale_version"],
                        "species_code": line["species_code"],
                        "product_code": line["product_code"],
                        "grade_code": line["grade_code"],
                        "scale_volume_bf": line["scale_volume_bf"],
                        "weight_tons": line["weight_tons"],
                        "rate_usd_per_mbf": line["rate_usd_per_mbf"],
                        "amount_usd": line["amount_usd"],
                    }
                )
                ticket = current_tickets.get(line["scale_ticket_id"] or "")
                if ticket is None or ticket["scale_version"] != line["scale_version"]:
                    if "SUPERSEDED_TICKET_VERSION" not in stale_reasons:
                        stale_reasons.append("SUPERSEDED_TICKET_VERSION")
                stored = state["scale_tickets"].get(
                    f"{line['scale_ticket_id']}#{line['scale_version']}"
                )
                if stored is not None:
                    if stored["retired"] and "RETIRED_TICKET" not in stale_reasons:
                        stale_reasons.append("RETIRED_TICKET")
                    if not self._delivery_citation_current(state, stored):
                        if "STALE_DELIVERY_CITATION" not in stale_reasons:
                            stale_reasons.append("STALE_DELIVERY_CITATION")
            else:
                lines.append(
                    {
                        "line_type": "DEDUCTION",
                        "deduction_code": line["deduction_code"],
                        "amount_usd": line["amount_usd"],
                    }
                )

        stale_reasons.sort(key=lambda reason: _STALE_REASON_ORDER.index(reason) if reason in _STALE_REASON_ORDER else len(_STALE_REASON_ORDER))
        is_void = row["settlement_status"] == "VOID"
        payload = self._settlement_wire(row)
        payload.update(
            {
                "current": row["settlement_version"] == current_version,
                "predecessor_version": max(lower) if lower else None,
                "stale": False if is_void else bool(stale_reasons),
                "stale_reasons": [] if is_void else stale_reasons,
                "lines": lines,
            }
        )
        return payload

    def _plan_settlement(
        self,
        state: dict,
        period_start: date,
        period_end: date,
        exclude_settlement_id: Optional[str],
        deductions_raw: Optional[List[dict]],
    ) -> dict:
        blocking: List[dict] = []
        excluded: List[dict] = []
        ticket_lines: List[dict] = []
        deduction_lines: List[dict] = []

        deduction_pairs = []
        for item in deductions_raw or []:
            if not isinstance(item, dict):
                blocking.append(
                    {
                        "code": "INVALID_DEDUCTION_CODE",
                        "message": "Each deduction must be an object with code and amount_usd.",
                    }
                )
                continue
            code = item.get("code")
            amount = item.get("amount_usd")
            deduction_codes = self._codes_of_kind(state, "DEDUCTION")
            if code not in deduction_codes:
                blocking.append(
                    {
                        "code": "INVALID_DEDUCTION_CODE",
                        "message": f"Deduction code {code!r} is not a deduction reason code; accepted values are {deduction_codes}.",
                    }
                )
                continue
            if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                blocking.append(
                    {
                        "code": "INVALID_DEDUCTION_CODE",
                        "message": f"Deduction {code} requires amount_usd as a number of USD.",
                    }
                )
                continue
            dec = Decimal(str(amount))
            if not dec.is_finite() or dec <= 0:
                blocking.append(
                    {
                        "code": "INVALID_DEDUCTION_CODE",
                        "message": f"Deduction {code} requires amount_usd greater than zero.",
                    }
                )
                continue
            deduction_pairs.append((code, _money(dec)))

        today = _ny_date(self._now())
        if period_end > today:
            blocking.append(
                {
                    "code": "PERIOD_NOT_CLOSED",
                    "message": (
                        f"period_end {period_end.isoformat()} is later than the current "
                        f"America/New_York date {today.isoformat()}; a period cannot be settled before it closes."
                    ),
                }
            )

        for statement in self._live_settlements(state):
            if exclude_settlement_id and statement["settlement_id"] == exclude_settlement_id:
                continue
            other_start = date.fromisoformat(statement["period_start"])
            other_end = date.fromisoformat(statement["period_end"])
            if period_start <= other_end and other_start <= period_end:
                blocking.append(
                    {
                        "code": "PERIOD_OVERLAPS_LIVE_SETTLEMENT",
                        "message": (
                            f"Period {period_start.isoformat()} to {period_end.isoformat()} overlaps current "
                            f"statement {statement['settlement_id']} ({statement['period_start']} to "
                            f"{statement['period_end']}); correct or void that statement instead."
                        ),
                    }
                )

        committed = {}
        for statement in self._live_settlements(state):
            if exclude_settlement_id and statement["settlement_id"] == exclude_settlement_id:
                continue
            for line in self._settlement_lines(state, statement["settlement_id"], statement["settlement_version"]):
                if line["line_type"] == "TICKET":
                    committed[(line["scale_ticket_id"], line["scale_version"])] = statement["settlement_id"]

        current_tickets = self._current_ticket_map(state)
        for ticket_id in sorted(current_tickets):
            row = current_tickets[ticket_id]
            scaled_at = _parse_ts(row["scaled_at"], "scaled_at")
            if not (period_start <= _ny_date(scaled_at) <= period_end):
                continue
            label = {"scale_ticket_id": ticket_id, "scale_version": row["scale_version"]}
            if row["disposition"] == "REJECTED":
                excluded.append(dict(label, reason="REJECTED_NO_TITLE"))
                continue
            if row["retired"]:
                excluded.append(dict(label, reason="RETIRED"))
                continue
            if (ticket_id, row["scale_version"]) in committed:
                excluded.append(dict(label, reason="COMMITTED_TO_SETTLEMENT"))
                continue
            if not self._delivery_citation_current(state, row):
                blocking.append(
                    {
                        "code": "STALE_DELIVERY_CITATION",
                        "message": (
                            f"Scale ticket {ticket_id} version {row['scale_version']} cites delivery "
                            f"{row['delivery_id']} version {row['delivery_version']}, which is no longer current; "
                            "issue a new scale version before settling."
                        ),
                    }
                )
                continue
            rate = self._rate_for(state, row["species_code"], row["product_code"], row["grade_code"])
            if rate is None:
                blocking.append(
                    {
                        "code": "NO_RATE_ROW",
                        "message": (
                            f"No rate row for {row['species_code']}/{row['product_code']}/{row['grade_code']}; "
                            "the mill's rate card cannot price this ticket."
                        ),
                    }
                )
                continue
            amount = _money(Decimal(row["scale_volume_bf"]) / Decimal(1000) * rate)
            ticket_lines.append(
                {
                    "scale_ticket_id": ticket_id,
                    "scale_version": row["scale_version"],
                    "species_code": row["species_code"],
                    "product_code": row["product_code"],
                    "grade_code": row["grade_code"],
                    "scale_volume_bf": row["scale_volume_bf"],
                    "weight_tons": row["weight_tons"],
                    "rate_usd_per_mbf": float(rate),
                    "amount_usd": float(amount),
                    "scaled_at": row["scaled_at"],
                    "_amount": amount,
                    "_weight": Decimal(str(row["weight_tons"])),
                }
            )

        ticket_lines.sort(key=lambda line: (line["scaled_at"], line["scale_ticket_id"], line["scale_version"]))

        gross = Decimal("0.00")
        weight = Decimal("0")
        volume = 0
        for line in ticket_lines:
            gross += line["_amount"]
            weight += line["_weight"]
            volume += line["scale_volume_bf"]

        deductions_total = Decimal("0.00")
        for code, amount in deduction_pairs:
            deductions_total += amount
            deduction_lines.append(
                {
                    "line_type": "DEDUCTION",
                    "deduction_code": code,
                    "amount_usd": float(amount),
                    "_amount": amount,
                }
            )
        deductions_total = _money(deductions_total)
        gross = _money(gross)
        net = _money(gross - deductions_total)

        if not ticket_lines:
            blocking.append(
                {
                    "code": "EMPTY_PERIOD",
                    "message": (
                        f"No eligible current scale tickets fall in {period_start.isoformat()} to "
                        f"{period_end.isoformat()}; a statement needs at least one ACCEPTED or DOWNGRADED ticket."
                    ),
                }
            )

        public_lines = [
            {
                "scale_ticket_id": line["scale_ticket_id"],
                "scale_version": line["scale_version"],
                "species_code": line["species_code"],
                "product_code": line["product_code"],
                "grade_code": line["grade_code"],
                "scale_volume_bf": line["scale_volume_bf"],
                "weight_tons": line["weight_tons"],
                "rate_usd_per_mbf": line["rate_usd_per_mbf"],
                "amount_usd": line["amount_usd"],
            }
            for line in ticket_lines
        ]
        public_deductions = [
            {
                "line_type": line["line_type"],
                "deduction_code": line["deduction_code"],
                "amount_usd": line["amount_usd"],
            }
            for line in deduction_lines
        ]

        return {
            "lines": public_lines,
            "deduction_lines": public_deductions,
            "load_count": len(ticket_lines),
            "total_volume_bf": volume,
            "total_weight_tons": float(_tons(weight)),
            "gross_amount_usd": float(gross),
            "deductions_usd": float(deductions_total),
            "net_amount_usd": float(net),
            "currency": "USD",
            "excluded_tickets": excluded,
            "blocking_reasons": blocking,
            "_ticket_lines": ticket_lines,
            "_deduction_lines": deduction_lines,
        }

    def _raise_blocking(self, plan: dict, field_overrides: Optional[Dict[str, str]] = None) -> None:
        if not plan["blocking_reasons"]:
            return
        first = plan["blocking_reasons"][0]
        field = (field_overrides or {}).get(first["code"]) or _BLOCK_FIELDS.get(first["code"], "period_start")
        raise ToolError(first["code"], first["message"], field)

    # ------------------------------------------------------------------
    # delivery confirmations
    # ------------------------------------------------------------------

    @tool
    def import_delivery_confirmation(
        self,
        delivery_id: str,
        delivery_version: int,
        load_ticket_id: str,
        load_ticket_version: int,
        sale_id: str,
        tract_id: str,
        logger_id: str,
        hauler_id: str,
        mill_id: str,
        species_code: Literal["SPF", "HEM", "HWD", "WP"],
        product_code: Literal["SAWLOG", "PULP", "VENEER"],
        volume_bf: int,
        weight_tons: float,
        delivered_at: str,
        custody_status: Literal["DELIVERED", "REJECTED", "SHORT"],
        seal_number: Optional[str] = None,
    ) -> dict:
        """Receive one Contoocook Hauling delivery-confirmation version into the mill's records.

        Each received version is stored verbatim; the highest delivery_version for a delivery_id is
        current and lower versions stay readable. Refuses an exact duplicate, a version that is not
        newer than the stored current version, a mill_id other than MILL-0003, a sale or tract outside
        the mill profile, and a delivered_at later than the current clock.

        Args:
            delivery_id: Hauler business ID, e.g. DEL-2026-0001.
            delivery_version: Version of this delivery_id, one or more; must exceed the stored current version.
            load_ticket_id: Cited logger load-ticket ID, echoed verbatim, e.g. LT-2026-0001.
            load_ticket_version: Cited load-ticket version, echoed verbatim.
            sale_id: Must be TS-2026-014.
            tract_id: Must be MR-07.
            logger_id: Producer identifier, LOG-0018.
            hauler_id: Delivering hauler, HAUL-0009.
            mill_id: Receiving mill; must be MILL-0003.
            species_code: One of SPF, HEM, HWD, WP.
            product_code: One of SAWLOG, PULP, VENEER.
            volume_bf: Hauler-declared board feet, zero or more; a claim, not a measurement.
            weight_tons: Hauler-declared US short tons, greater than zero, one decimal place.
            delivered_at: ISO 8601 UTC custody-transfer timestamp, not later than the current clock.
            custody_status: DELIVERED, REJECTED or SHORT.
            seal_number: Seal applied at the landing; omit or pass null when no seal was applied.

        Returns:
            The stored wire object plus current and predecessor_version, or an error envelope.
        """
        try:
            profile = self.config.mill_profile
            did = _require_str(delivery_id, "delivery_id")
            dver = _require_int(delivery_version, "delivery_version", 1)
            ldid = _require_str(load_ticket_id, "load_ticket_id")
            ldver = _require_int(load_ticket_version, "load_ticket_version", 1)
            sale = _require_str(sale_id, "sale_id")
            tract = _require_str(tract_id, "tract_id")
            logger = _require_str(logger_id, "logger_id")
            hauler = _require_str(hauler_id, "hauler_id")
            mill = _require_str(mill_id, "mill_id")
            if species_code not in SPECIES_CODES:
                raise ToolError(
                    "INVALID_SPECIES_CODE",
                    f"species_code must be one of {SPECIES_CODES}; got {species_code!r}.",
                    "species_code",
                )
            if product_code not in PRODUCT_CODES:
                raise ToolError(
                    "INVALID_PRODUCT_CODE",
                    f"product_code must be one of {PRODUCT_CODES}; got {product_code!r}.",
                    "product_code",
                )
            if custody_status not in CUSTODY_STATUSES:
                raise ToolError(
                    "INVALID_CUSTODY_STATUS",
                    f"custody_status must be one of {CUSTODY_STATUSES}; got {custody_status!r}.",
                    "custody_status",
                )
            volume = _require_int(volume_bf, "volume_bf", 0)
            weight = _require_number(weight_tons, "weight_tons", exclusive_min=0)
            if seal_number is not None and not isinstance(seal_number, str):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "seal_number must be a string or null.",
                    "seal_number",
                )
            delivered = _parse_ts(delivered_at, "delivered_at")
            if delivered > self._now():
                raise ToolError(
                    "DELIVERED_AT_IN_FUTURE",
                    f"delivered_at {delivered_at} is later than the current clock {self._now_stamp()}.",
                    "delivered_at",
                )
            if mill != profile.mill_id:
                raise ToolError(
                    "MILL_MISMATCH",
                    f"mill_id {mill!r} is not this scale house; MILL-0003 is the only receiving mill.",
                    "mill_id",
                )
            if sale != profile.sale_id or tract != profile.tract_id:
                raise ToolError(
                    "SALE_NOT_IN_MILL_PROFILE",
                    f"Delivery {did} cites sale_id {sale!r} and tract_id {tract!r}; the mill profile requires "
                    f"{profile.sale_id!r} and {profile.tract_id!r}.",
                    "sale_id",
                )

            state = self._state()
            row = {
                "delivery_id": did,
                "delivery_version": dver,
                "load_ticket_id": ldid,
                "load_ticket_version": ldver,
                "sale_id": sale,
                "tract_id": tract,
                "logger_id": logger,
                "hauler_id": hauler,
                "mill_id": mill,
                "species_code": species_code,
                "product_code": product_code,
                "volume_bf": volume,
                "weight_tons": float(weight),
                "seal_number": seal_number,
                "delivered_at": delivered_at,
                "custody_status": custody_status,
            }
            stored = [
                other
                for other in state["delivery_confirmations"].values()
                if other["delivery_id"] == did
            ]
            same = [other for other in stored if other["delivery_version"] == dver]
            if same:
                if same[0] == row:
                    raise ToolError(
                        "DUPLICATE_IMPORT",
                        f"Delivery confirmation {did} version {dver} has already been received with identical values.",
                        "delivery_id",
                    )
                raise ToolError(
                    "VERSION_NOT_NEW",
                    f"Delivery confirmation {did} version {dver} was already received with different values; "
                    f"send a version higher than {dver}.",
                    "delivery_version",
                )
            current = max(stored, key=lambda other: other["delivery_version"]) if stored else None
            if current is not None and dver <= current["delivery_version"]:
                raise ToolError(
                    "VERSION_NOT_NEW",
                    f"Delivery confirmation {did} version {dver} is not newer than the stored current version "
                    f"{current['delivery_version']}.",
                    "delivery_version",
                )
            lower = [other["delivery_version"] for other in stored if other["delivery_version"] < dver]
            predecessor = max(lower) if lower else None

            state["delivery_confirmations"][f"{did}#{dver}"] = row
            self.config = KearsargeSawmillState(**state)
            return dict(row, current=True, predecessor_version=predecessor)
        except ToolError as exc:
            return exc.payload()

    @tool
    def list_delivery_confirmations(
        self,
        delivery_id: Optional[str] = None,
        custody_status: Optional[Literal["DELIVERED", "REJECTED", "SHORT"]] = None,
        current_only: bool = True,
        delivered_from: Optional[str] = None,
        delivered_to: Optional[str] = None,
    ) -> dict:
        """List received delivery confirmations with currentness and any current scale-ticket citation.

        Read-only. Dates filter on the America/New_York calendar date of delivered_at and are inclusive.
        Use this to find a delivery_id worth scaling and to read back every retained wire value.

        Args:
            delivery_id: Restrict to one delivery business ID; omit for all deliveries.
            custody_status: Restrict to DELIVERED, REJECTED or SHORT.
            current_only: True (default) returns only the current version of each delivery; false returns superseded versions too.
            delivered_from: Inclusive start calendar date YYYY-MM-DD, America/New_York.
            delivered_to: Inclusive end calendar date YYYY-MM-DD, America/New_York.

        Returns:
            A deliveries list ordered by delivered_at, delivery_id and delivery_version with all wire keys,
            current, predecessor_version and current_scale_ticket, plus count.
        """
        try:
            state = self._state()
            if custody_status is not None and custody_status not in CUSTODY_STATUSES:
                raise ToolError(
                    "INVALID_FILTER",
                    f"custody_status must be one of {CUSTODY_STATUSES}.",
                    "custody_status",
                )
            wanted = _require_str(delivery_id, "delivery_id", code="INVALID_FILTER") if delivery_id is not None else None
            if not isinstance(current_only, bool):
                raise ToolError("INVALID_FILTER", "current_only must be true or false.", "current_only")
            start = (
                _parse_date(delivered_from, "delivered_from", code="INVALID_FILTER")
                if delivered_from is not None
                else None
            )
            end = (
                _parse_date(delivered_to, "delivered_to", code="INVALID_FILTER")
                if delivered_to is not None
                else None
            )
            if start is not None and end is not None and start > end:
                raise ToolError(
                    "INVALID_FILTER",
                    f"delivered_from {start.isoformat()} must not be later than delivered_to {end.isoformat()}.",
                    "delivered_from",
                )

            current_versions: Dict[str, int] = {}
            for row in state["delivery_confirmations"].values():
                key = row["delivery_id"]
                current_versions[key] = max(current_versions.get(key, 0), row["delivery_version"])

            current_tickets = self._current_ticket_map(state)
            rows = []
            for row in state["delivery_confirmations"].values():
                if current_only and row["delivery_version"] != current_versions[row["delivery_id"]]:
                    continue
                if wanted is not None and row["delivery_id"] != wanted:
                    continue
                if custody_status is not None and row["custody_status"] != custody_status:
                    continue
                delivered = _parse_ts(row["delivered_at"], "delivered_at")
                if start is not None and _ny_date(delivered) < start:
                    continue
                if end is not None and _ny_date(delivered) > end:
                    continue
                rows.append(row)

            rows.sort(key=lambda row: (_parse_ts(row["delivered_at"], "delivered_at"), row["delivery_id"], row["delivery_version"]))

            out = []
            for row in rows:
                versions = [
                    other["delivery_version"]
                    for other in state["delivery_confirmations"].values()
                    if other["delivery_id"] == row["delivery_id"]
                ]
                lower = [version for version in versions if version < row["delivery_version"]]
                citation = None
                candidates = [
                    ticket
                    for ticket in current_tickets.values()
                    if ticket["delivery_id"] == row["delivery_id"]
                    and ticket["delivery_version"] == row["delivery_version"]
                ]
                live = [ticket for ticket in candidates if not ticket["retired"]]
                pool = live or candidates
                if pool:
                    chosen = sorted(pool, key=lambda ticket: (ticket["scale_ticket_id"], ticket["scale_version"]))[0]
                    citation = {
                        "scale_ticket_id": chosen["scale_ticket_id"],
                        "scale_version": chosen["scale_version"],
                        "disposition": chosen["disposition"],
                        "retired": chosen["retired"],
                    }
                payload = dict(row)
                payload.update(
                    {
                        "current": row["delivery_version"] == current_versions[row["delivery_id"]],
                        "predecessor_version": max(lower) if lower else None,
                        "current_scale_ticket": citation,
                    }
                )
                out.append(payload)
            return {"deliveries": out, "count": len(out)}
        except ToolError as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # measurements
    # ------------------------------------------------------------------

    @tool
    def record_scale_measurement(
        self,
        delivery_id: str,
        gross_weight_lb: int,
        tare_weight_lb: int,
        measured_at: str,
        scaling_entries: List[dict],
    ) -> dict:
        """Record the scale-house evidence (truck weights and per-log scaling) behind a future scale ticket.

        Requires the delivery's current version to be DELIVERED or SHORT. Weights must be positive with
        gross above tare; each scaling entry needs scaling_length_ft, small_end_diameter_in,
        gross_board_feet and defect_deduction_bf, with the deduction not exceeding that entry's gross.
        measured_at must be at or after the delivery's delivered_at and not after the current clock.
        Net board feet must be greater than zero. Records are immutable: a re-measure is a new record.

        Args:
            delivery_id: Delivery being scaled; must have a current DELIVERED or SHORT version.
            gross_weight_lb: Loaded vehicle weight in pounds from the mill scale, greater than zero.
            tare_weight_lb: Empty vehicle weight in pounds, greater than zero and below gross_weight_lb.
            measured_at: ISO 8601 UTC scale-house time; becomes the ticket's scaled_at.
            scaling_entries: At least one object with scaling_length_ft (feet, >0), small_end_diameter_in
                (inches inside bark at the small end, >0), gross_board_feet (integer >=0, International
                1/4-inch gross) and defect_deduction_bf (integer >=0, not above that entry's gross).

        Returns:
            The stored measurement with measurement_id, net_weight_lb, net_weight_tons, per-entry
            deduction_percent, gross_board_feet, defect_deduction_bf and net_board_feet, or an error envelope.
        """
        try:
            did = _require_str(delivery_id, "delivery_id")
            gross_lb = _require_int(gross_weight_lb, "gross_weight_lb", 1)
            tare_lb = _require_int(tare_weight_lb, "tare_weight_lb", 1)
            if gross_lb <= tare_lb:
                raise ToolError(
                    "INVALID_WEIGHTS",
                    f"gross_weight_lb {gross_lb} must be greater than tare_weight_lb {tare_lb}.",
                    "gross_weight_lb",
                )
            measured = _parse_ts(measured_at, "measured_at")
            if not isinstance(scaling_entries, list) or not scaling_entries:
                raise ToolError(
                    "INVALID_SCALING_ENTRY",
                    "scaling_entries must be a list with at least one scaled log.",
                    "scaling_entries",
                )

            entries = []
            gross_sum = 0
            deduction_sum = 0
            for index, item in enumerate(scaling_entries):
                if not isinstance(item, dict):
                    raise ToolError(
                        "INVALID_SCALING_ENTRY",
                        f"scaling_entries[{index}] must be an object with scaling_length_ft, "
                        "small_end_diameter_in, gross_board_feet and defect_deduction_bf.",
                        "scaling_entries",
                    )
                length = _require_number(
                    item.get("scaling_length_ft"),
                    f"scaling_entries[{index}].scaling_length_ft",
                    exclusive_min=0,
                    code="INVALID_SCALING_ENTRY",
                )
                diameter = _require_number(
                    item.get("small_end_diameter_in"),
                    f"scaling_entries[{index}].small_end_diameter_in",
                    exclusive_min=0,
                    code="INVALID_SCALING_ENTRY",
                )
                gross_bf = _require_int(
                    item.get("gross_board_feet"),
                    f"scaling_entries[{index}].gross_board_feet",
                    0,
                    code="INVALID_SCALING_ENTRY",
                )
                defect_bf = _require_int(
                    item.get("defect_deduction_bf"),
                    f"scaling_entries[{index}].defect_deduction_bf",
                    0,
                    code="INVALID_SCALING_ENTRY",
                )
                if defect_bf > gross_bf:
                    raise ToolError(
                        "INVALID_SCALING_ENTRY",
                        f"scaling_entries[{index}].defect_deduction_bf {defect_bf} exceeds its "
                        f"gross_board_feet {gross_bf}.",
                        "scaling_entries",
                    )
                percent = (
                    _money(Decimal(defect_bf) * Decimal(100) / Decimal(gross_bf))
                    if gross_bf > 0
                    else Decimal("0.00")
                )
                entries.append(
                    {
                        "scaling_length_ft": float(length),
                        "small_end_diameter_in": float(diameter),
                        "gross_board_feet": gross_bf,
                        "defect_deduction_bf": defect_bf,
                        "deduction_percent": float(percent),
                    }
                )
                gross_sum += gross_bf
                deduction_sum += defect_bf

            net_bf = gross_sum - deduction_sum
            if net_bf <= 0:
                raise ToolError(
                    "ZERO_NET_SCALE",
                    f"The scaling entries leave net_board_feet {net_bf}; a scale ticket needs net board feet above zero.",
                    "scaling_entries",
                )

            state = self._state()
            delivery = self._current_delivery(state, did)
            if delivery is None:
                raise ToolError(
                    "DELIVERY_NOT_FOUND",
                    f"No delivery confirmation {did} has been received by this mill.",
                    "delivery_id",
                )
            if delivery["custody_status"] not in ("DELIVERED", "SHORT"):
                raise ToolError(
                    "NOTHING_TO_SCALE",
                    f"The current version of delivery {did} has custody_status {delivery['custody_status']}; "
                    "no load reached the scale house to measure.",
                    "delivery_id",
                )
            delivered = _parse_ts(delivery["delivered_at"], "delivered_at")
            if measured < delivered:
                raise ToolError(
                    "INVALID_MEASURED_AT",
                    f"measured_at {measured_at} precedes the delivery's delivered_at {delivery['delivered_at']}.",
                    "measured_at",
                )
            if measured > self._now():
                raise ToolError(
                    "INVALID_MEASURED_AT",
                    f"measured_at {measured_at} is later than the current clock {self._now_stamp()}.",
                    "measured_at",
                )

            net_lb = gross_lb - tare_lb
            measurement_id, serial = self._next_serial(
                [row["measurement_id"] for row in state["scale_measurements"].values()],
                _MEASUREMENT_PREFIX,
                state["measurement_seq"],
            )
            row = {
                "measurement_id": measurement_id,
                "delivery_id": delivery["delivery_id"],
                "delivery_version": delivery["delivery_version"],
                "measured_at": measured_at,
                "gross_weight_lb": gross_lb,
                "tare_weight_lb": tare_lb,
                "net_weight_lb": net_lb,
                "net_weight_tons": float(_tons(Decimal(net_lb) / Decimal(2000))),
                "scaling_entries": entries,
                "gross_board_feet": gross_sum,
                "defect_deduction_bf": deduction_sum,
                "net_board_feet": net_bf,
            }
            state["scale_measurements"][measurement_id] = row
            state["measurement_seq"] = serial
            self.config = KearsargeSawmillState(**state)
            return dict(row)
        except ToolError as exc:
            return exc.payload()

    @tool
    def list_scale_measurements(
        self,
        delivery_id: Optional[str] = None,
        unused_only: bool = False,
    ) -> dict:
        """List recorded scale evidence, including truck weights and per-log entries never sent on the wire.

        Read-only. Use it to verify derived values before issuing a ticket, to find an unused measurement,
        or to diagnose a stale ticket.

        Args:
            delivery_id: Restrict to measurements of one delivery; omit for all.
            unused_only: True returns only measurements never cited by any scale-ticket version; default false.

        Returns:
            A measurements list ordered by measured_at with all stored and derived values plus used_by
            ({scale_ticket_id, scale_version} entries), and count.
        """
        try:
            state = self._state()
            wanted = _require_str(delivery_id, "delivery_id", code="INVALID_FILTER") if delivery_id is not None else None
            if not isinstance(unused_only, bool):
                raise ToolError("INVALID_FILTER", "unused_only must be true or false.", "unused_only")

            out = []
            for row in state["scale_measurements"].values():
                if wanted is not None and row["delivery_id"] != wanted:
                    continue
                used_by = sorted(
                    (
                        {
                            "scale_ticket_id": ticket["scale_ticket_id"],
                            "scale_version": ticket["scale_version"],
                        }
                        for ticket in state["scale_tickets"].values()
                        if ticket["measurement_id"] == row["measurement_id"]
                    ),
                    key=lambda item: (item["scale_ticket_id"], item["scale_version"]),
                )
                if unused_only and used_by:
                    continue
                payload = dict(row)
                payload["used_by"] = used_by
                out.append(payload)

            out.sort(key=lambda row: (_parse_ts(row["measured_at"], "measured_at"), row["measurement_id"]))
            return {"measurements": out, "count": len(out)}
        except ToolError as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # scale tickets
    # ------------------------------------------------------------------

    @tool
    def export_scale_ticket(
        self,
        measurement_id: str,
        grade_code: Literal["F1", "F2", "F3", "PULP"],
        disposition: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"],
        rejection_reason: Optional[str] = None,
        scale_ticket_id: Optional[str] = None,
    ) -> dict:
        """Issue the measured and graded scale ticket to Contoocook Hauling for a recorded measurement.

        The measurement must cite the delivery's current version, whose custody_status must be DELIVERED
        or SHORT. rejection_reason is required for DOWNGRADED and REJECTED and must be null for ACCEPTED.
        ACCEPTED and DOWNGRADED loads must sit inside the mill's purchase spec with a rate row for the
        assigned grade, and no scaling entry may exceed that grade's maximum scaling deduction (F1 40
        percent, F2 and F3 50 percent). Omitting scale_ticket_id allocates a new ticket at version 1 and
        is refused when a current non-retired ticket already covers this delivery version; supplying an
        existing ID issues its next version as a correction, which also clears a mill-local retirement of
        the current version (the retirement state is itself the change), and the hauler only receives the
        new version when this tool is called. On ACCEPTED or DOWNGRADED this act passes title to the mill.

        Args:
            measurement_id: Measurement to issue from (from record_scale_measurement or list_scale_measurements).
            grade_code: Assigned load grade: F1, F2, F3 or PULP.
            disposition: ACCEPTED, DOWNGRADED or REJECTED.
            rejection_reason: Reason code from list_mill_reference_data; omit or null for ACCEPTED.
            scale_ticket_id: Omit to allocate a new ticket; supply an existing ID to issue its next version.

        Returns:
            Exactly the scale-ticket wire object (no extra keys) that Contoocook Hauling receives, or an error envelope.
        """
        try:
            mid = _require_str(measurement_id, "measurement_id")
            state = self._state()
            measurement = state["scale_measurements"].get(mid)
            if measurement is None:
                raise ToolError(
                    "MEASUREMENT_NOT_FOUND",
                    f"Scale measurement {mid} does not exist; record the measurement first.",
                    "measurement_id",
                )
            delivery = self._current_delivery(state, measurement["delivery_id"])
            if delivery is None or delivery["delivery_version"] != measurement["delivery_version"]:
                current_version = delivery["delivery_version"] if delivery else "none"
                raise ToolError(
                    "DELIVERY_VERSION_SUPERSEDED",
                    f"The measurement cites delivery {measurement['delivery_id']} version "
                    f"{measurement['delivery_version']}, but version {current_version} is current; "
                    f"record a new measurement against version {current_version}.",
                    "measurement_id",
                )
            if delivery["custody_status"] not in ("DELIVERED", "SHORT"):
                raise ToolError(
                    "CUSTODY_REJECTED",
                    f"Delivery {delivery['delivery_id']} version {delivery['delivery_version']} has custody_status "
                    f"{delivery['custody_status']}; no scale ticket may cite it.",
                    "measurement_id",
                )
            if grade_code not in GRADE_CODES:
                raise ToolError(
                    "INVALID_GRADE_CODE",
                    f"grade_code must be one of {GRADE_CODES}; got {grade_code!r}.",
                    "grade_code",
                )
            if disposition not in DISPOSITIONS:
                raise ToolError(
                    "INVALID_DISPOSITION",
                    f"disposition must be one of {DISPOSITIONS}; got {disposition!r}.",
                    "disposition",
                )
            if disposition == "ACCEPTED":
                if rejection_reason is not None:
                    raise ToolError(
                        "REASON_NOT_ALLOWED",
                        "rejection_reason must be null for an ACCEPTED load.",
                        "rejection_reason",
                    )
            else:
                if rejection_reason is None:
                    raise ToolError(
                        "REASON_REQUIRED",
                        f"rejection_reason is required for a {disposition} load; use a code from list_mill_reference_data.",
                        "rejection_reason",
                    )
                allowed = self._codes_of_kind(state, "REJECTION")
                if rejection_reason not in allowed:
                    raise ToolError(
                        "INVALID_REASON_CODE",
                        f"rejection_reason {rejection_reason!r} is not a rejection reason code; accepted values are {allowed}.",
                        "rejection_reason",
                    )
            if disposition in ("ACCEPTED", "DOWNGRADED"):
                spec_problem = self._purchase_spec(state, delivery["species_code"], delivery["product_code"])
                if spec_problem:
                    raise ToolError(
                        spec_problem,
                        f"Delivery {delivery['delivery_id']} carries {delivery['species_code']}/{delivery['product_code']}, "
                        "which is outside the mill's purchase spec for TS-2026-014.",
                        "grade_code",
                    )
                if self._rate_for(state, delivery["species_code"], delivery["product_code"], grade_code) is None:
                    raise ToolError(
                        "NO_RATE_ROW",
                        f"The rate card has no row for {delivery['species_code']}/{delivery['product_code']}/"
                        f"{grade_code}; the load cannot be priced.",
                        "grade_code",
                    )
                limit = GRADE_MAX_DEDUCTION.get(grade_code)
                if limit is not None:
                    for entry in measurement["scaling_entries"]:
                        if entry["gross_board_feet"] <= 0:
                            continue
                        percent = (
                            Decimal(entry["defect_deduction_bf"])
                            * Decimal(100)
                            / Decimal(entry["gross_board_feet"])
                        )
                        if percent > limit:
                            raise ToolError(
                                "GRADE_DEDUCTION_EXCEEDED",
                                f"A scaling entry deducts {percent} percent, above the {grade_code} maximum of "
                                f"{limit} percent; assign a lower grade.",
                                "grade_code",
                            )

            current_tickets = self._current_ticket_map(state)
            row = {
                "scale_ticket_id": "",
                "scale_version": 1,
                "delivery_id": delivery["delivery_id"],
                "delivery_version": delivery["delivery_version"],
                "load_ticket_id": delivery["load_ticket_id"],
                "load_ticket_version": delivery["load_ticket_version"],
                "sale_id": delivery["sale_id"],
                "tract_id": delivery["tract_id"],
                "logger_id": delivery["logger_id"],
                "hauler_id": delivery["hauler_id"],
                "mill_id": delivery["mill_id"],
                "species_code": delivery["species_code"],
                "product_code": delivery["product_code"],
                "scale_volume_bf": measurement["net_board_feet"],
                "weight_tons": measurement["net_weight_tons"],
                "grade_code": grade_code,
                "disposition": disposition,
                "rejection_reason": rejection_reason,
                "scaled_at": measurement["measured_at"],
                "measurement_id": mid,
                "retired": False,
                "retired_at": None,
            }

            if scale_ticket_id is None:
                for ticket in current_tickets.values():
                    if (
                        ticket["delivery_id"] == delivery["delivery_id"]
                        and ticket["delivery_version"] == delivery["delivery_version"]
                        and not ticket["retired"]
                    ):
                        raise ToolError(
                            "DELIVERY_ALREADY_SCALED",
                            f"Current scale ticket {ticket['scale_ticket_id']} version {ticket['scale_version']} already "
                            f"covers delivery {delivery['delivery_id']} version {delivery['delivery_version']}; "
                            "correct that ticket instead of issuing a new one.",
                            "scale_ticket_id",
                        )
                new_id, serial = self._next_serial(
                    [ticket["scale_ticket_id"] for ticket in state["scale_tickets"].values()],
                    _TICKET_PREFIX,
                    state["scale_ticket_seq"],
                )
                row["scale_ticket_id"] = new_id
                row["scale_version"] = 1
                state["scale_ticket_seq"] = serial
            else:
                tid = _require_str(scale_ticket_id, "scale_ticket_id")
                current = current_tickets.get(tid)
                if current is None:
                    raise ToolError(
                        "TICKET_NOT_FOUND",
                        f"Scale ticket {tid} does not exist; omit scale_ticket_id to allocate a new ticket.",
                        "scale_ticket_id",
                    )
                row["scale_ticket_id"] = tid
                row["scale_version"] = current["scale_version"] + 1
                comparable = (
                    "delivery_id",
                    "delivery_version",
                    "grade_code",
                    "disposition",
                    "rejection_reason",
                    "scale_volume_bf",
                    "weight_tons",
                )
                if not current["retired"] and all(current[key] == row[key] for key in comparable):
                    raise ToolError(
                        "NO_CHANGE_TO_TICKET",
                        f"Scale ticket {tid} version {current['scale_version']} already records this grade, disposition, "
                        "reason, delivery citation, volume and weight.",
                        "scale_ticket_id",
                    )

            state["scale_tickets"][f"{row['scale_ticket_id']}#{row['scale_version']}"] = row
            self.config = KearsargeSawmillState(**state)
            return self._ticket_wire(row)
        except ToolError as exc:
            return exc.payload()

    @tool
    def list_scale_tickets(
        self,
        scale_ticket_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        disposition: Optional[Literal["ACCEPTED", "DOWNGRADED", "REJECTED"]] = None,
        current_only: bool = True,
    ) -> dict:
        """List scale-ticket versions with currentness, retirement, stale citation and settlement membership.

        Read-only. delivery_citation_current is true when the cited delivery_version is still the current
        version of that delivery_id; settlement_membership names the current ISSUED statement that includes
        this exact version.

        Args:
            scale_ticket_id: Restrict to one ticket business ID; omit for all.
            delivery_id: Restrict to tickets citing one delivery.
            disposition: Restrict to ACCEPTED, DOWNGRADED or REJECTED.
            current_only: True (default) returns only current versions; false returns superseded versions too.

        Returns:
            A scale_tickets list ordered by scale_ticket_id then scale_version with all wire keys plus
            current, predecessor_version, measurement_id, retired, retired_at, delivery_citation_current,
            settlement_membership, and count.
        """
        try:
            state = self._state()
            wanted_ticket = (
                _require_str(scale_ticket_id, "scale_ticket_id", code="INVALID_FILTER")
                if scale_ticket_id is not None
                else None
            )
            wanted_delivery = (
                _require_str(delivery_id, "delivery_id", code="INVALID_FILTER")
                if delivery_id is not None
                else None
            )
            if disposition is not None and disposition not in DISPOSITIONS:
                raise ToolError(
                    "INVALID_FILTER",
                    f"disposition must be one of {DISPOSITIONS}.",
                    "disposition",
                )
            if not isinstance(current_only, bool):
                raise ToolError("INVALID_FILTER", "current_only must be true or false.", "current_only")

            current_tickets = self._current_ticket_map(state)
            out = []
            for row in state["scale_tickets"].values():
                if wanted_ticket is not None and row["scale_ticket_id"] != wanted_ticket:
                    continue
                if wanted_delivery is not None and row["delivery_id"] != wanted_delivery:
                    continue
                if disposition is not None and row["disposition"] != disposition:
                    continue
                current = current_tickets.get(row["scale_ticket_id"])
                if current_only and (current is None or current["scale_version"] != row["scale_version"]):
                    continue
                out.append(self._ticket_listing(state, row))
            out.sort(key=lambda row: (row["scale_ticket_id"], row["scale_version"]))
            return {"scale_tickets": out, "count": len(out)}
        except ToolError as exc:
            return exc.payload()

    @tool
    def retire_scale_ticket(self, scale_ticket_id: str) -> dict:
        """Retire a mistaken or superseded measurement so it stops contributing to settlements.

        Sets retired and retired_at on the current version, leaving every wire value unchanged and unsent;
        the fixed scale-ticket payload has no status key, so Contoocook Hauling is not automatically
        notified. Any current ISSUED statement that included the version is returned as affected and must
        be corrected or voided. Issuing a later version of the same ticket restores a live current version.

        Args:
            scale_ticket_id: Ticket whose current version should be retired, from list_scale_tickets or export_scale_ticket.

        Returns:
            The retired ticket listing plus affected_settlements ({settlement_id, settlement_version}), or an error envelope.
        """
        try:
            tid = _require_str(scale_ticket_id, "scale_ticket_id")
            state = self._state()
            current = self._current_ticket_map(state).get(tid)
            if current is None:
                raise ToolError(
                    "TICKET_NOT_FOUND",
                    f"Scale ticket {tid} does not exist.",
                    "scale_ticket_id",
                )
            if current["retired"]:
                raise ToolError(
                    "ALREADY_RETIRED",
                    f"The current version {current['scale_version']} of scale ticket {tid} is already retired.",
                    "scale_ticket_id",
                )
            updated = dict(current)
            updated["retired"] = True
            updated["retired_at"] = self._now_stamp()
            state["scale_tickets"][f"{tid}#{current['scale_version']}"] = updated

            affected = []
            for statement in self._live_settlements(state):
                for line in self._settlement_lines(state, statement["settlement_id"], statement["settlement_version"]):
                    if (
                        line["line_type"] == "TICKET"
                        and line["scale_ticket_id"] == tid
                        and line["scale_version"] == current["scale_version"]
                    ):
                        affected.append(
                            {
                                "settlement_id": statement["settlement_id"],
                                "settlement_version": statement["settlement_version"],
                            }
                        )
                        break

            self.config = KearsargeSawmillState(**state)
            payload = self._ticket_listing(state, updated)
            payload["affected_settlements"] = affected
            return payload
        except ToolError as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # settlements
    # ------------------------------------------------------------------

    @tool
    def preview_settlement(
        self,
        period_start: str,
        period_end: str,
        settlement_id: Optional[str] = None,
        deductions: Optional[List[dict]] = None,
    ) -> dict:
        """Preview which current scale tickets a proposed settlement period would include and at what rate.

        Read-only. A ticket qualifies when it is the current non-retired version of its ticket, is ACCEPTED
        or DOWNGRADED, still cites the current delivery version, scaled on an America/New_York calendar date
        inside the inclusive period, and is not committed to another current ISSUED statement. Each line
        amount is volume/1000 times the rate-card rate rounded to two decimals. Nothing is written.

        Args:
            period_start: Inclusive first calendar date YYYY-MM-DD, evaluated in America/New_York.
            period_end: Inclusive last calendar date YYYY-MM-DD; may not be later than the current New_York date.
            settlement_id: When planning a correction, the statement whose own current version must not block its tickets.
            deductions: Mill-side deduction lines as objects with code (a DEDUCTION reason code) and
                amount_usd (USD greater than zero); omit for none.

        Returns:
            period_start, period_end, lines, deduction_lines, load_count, total_volume_bf, total_weight_tons,
            gross_amount_usd, deductions_usd, net_amount_usd, currency, excluded_tickets and blocking_reasons.
        """
        try:
            start = _parse_date(period_start, "period_start")
            end = _parse_date(period_end, "period_end")
            if start > end:
                raise ToolError(
                    "INVALID_PERIOD",
                    f"period_start {start.isoformat()} is later than period_end {end.isoformat()}.",
                    "period_start",
                )
            if settlement_id is not None:
                exclude = _require_str(settlement_id, "settlement_id")
            else:
                exclude = None
            state = self._state()
            plan = self._plan_settlement(state, start, end, exclude, deductions)
            return {
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "lines": plan["lines"],
                "deduction_lines": plan["deduction_lines"],
                "load_count": plan["load_count"],
                "total_volume_bf": plan["total_volume_bf"],
                "total_weight_tons": plan["total_weight_tons"],
                "gross_amount_usd": plan["gross_amount_usd"],
                "deductions_usd": plan["deductions_usd"],
                "net_amount_usd": plan["net_amount_usd"],
                "currency": plan["currency"],
                "excluded_tickets": plan["excluded_tickets"],
                "blocking_reasons": plan["blocking_reasons"],
            }
        except ToolError as exc:
            return exc.payload()

    @tool
    def export_settlement_statement(
        self,
        period_start: str,
        period_end: str,
        deductions: Optional[List[dict]] = None,
    ) -> dict:
        """Issue the settlement statement to Cold Brook Forestry for a closed, non-overlapping period.

        Totals are computed from the included current ACCEPTED and DOWNGRADED scale tickets, so the issued
        amounts always reconcile to the itemized local lines. The period must be closed in America/New_York
        (period_end not later than today there), contain at least one eligible ticket, and not overlap any
        other current ISSUED statement for TS-2026-014. A statement is a payment obligation, never proof of
        payment, and it does not complete the harvest.

        Args:
            period_start: Inclusive first calendar date YYYY-MM-DD, evaluated in America/New_York.
            period_end: Inclusive last calendar date YYYY-MM-DD; must already have closed.
            deductions: Mill-side deduction lines as objects with code (a DEDUCTION reason code) and
                amount_usd (USD greater than zero); omit for none.

        Returns:
            Exactly the settlement wire object (no extra keys) that Cold Brook Forestry receives, or an error envelope.
        """
        try:
            start = _parse_date(period_start, "period_start")
            end = _parse_date(period_end, "period_end")
            if start > end:
                raise ToolError(
                    "INVALID_PERIOD",
                    f"period_start {start.isoformat()} is later than period_end {end.isoformat()}.",
                    "period_start",
                )
            state = self._state()
            plan = self._plan_settlement(state, start, end, None, deductions)
            self._raise_blocking(plan)

            profile = state["mill_profile"]
            settlement_id, serial = self._next_serial(
                [row["settlement_id"] for row in state["settlements"].values()],
                _SETTLEMENT_PREFIX,
                state["settlement_seq"],
            )
            row = {
                "settlement_id": settlement_id,
                "settlement_version": 1,
                "sale_id": profile["sale_id"],
                "tract_id": profile["tract_id"],
                "landowner_id": profile["landowner_id"],
                "mill_id": profile["mill_id"],
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "load_count": plan["load_count"],
                "total_volume_bf": plan["total_volume_bf"],
                "total_weight_tons": plan["total_weight_tons"],
                "gross_amount_usd": plan["gross_amount_usd"],
                "deductions_usd": plan["deductions_usd"],
                "net_amount_usd": plan["net_amount_usd"],
                "currency": profile["currency"],
                "settlement_status": "ISSUED",
                "issued_at": self._now_stamp(),
            }
            state["settlements"][f"{settlement_id}#1"] = row
            state["settlement_seq"] = serial
            self._write_lines(state, settlement_id, 1, plan)
            self.config = KearsargeSawmillState(**state)
            return self._settlement_wire(row)
        except ToolError as exc:
            return exc.payload()

    @tool
    def correct_settlement_statement(
        self,
        settlement_id: str,
        period_start: str,
        period_end: str,
        deductions: Optional[List[dict]] = None,
    ) -> dict:
        """Supersede a live settlement statement with a recomputed ISSUED version.

        Use this when a constituent scale ticket was corrected or retired, or when the period, deductions
        or totals were wrong. The statement's own current version no longer blocks its tickets, all other
        current ISSUED statements still do. Refuses when nothing remains eligible (void the statement
        instead), when the period is not closed, when it overlaps another live statement, or when an
        included ticket still cites a superseded delivery version.

        Args:
            settlement_id: Statement being superseded, from list_settlement_statements or an earlier export.
            period_start: Inclusive first calendar date YYYY-MM-DD, America/New_York.
            period_end: Inclusive last calendar date YYYY-MM-DD; must already have closed.
            deductions: Replacement deduction lines as objects with code and amount_usd; omit to reuse the
                deduction lines of the version being superseded.

        Returns:
            Exactly the settlement wire object (no extra keys) for the new version, or an error envelope.
        """
        try:
            sid = _require_str(settlement_id, "settlement_id")
            state = self._state()
            current = self._current_settlement_map(state).get(sid)
            if current is None:
                raise ToolError(
                    "SETTLEMENT_NOT_FOUND",
                    f"Settlement statement {sid} does not exist.",
                    "settlement_id",
                )
            if current["settlement_status"] == "VOID":
                raise ToolError(
                    "SETTLEMENT_VOID",
                    f"The current version {current['settlement_version']} of settlement {sid} is VOID; "
                    "issue a new statement instead of correcting it.",
                    "settlement_id",
                )
            if current["settlement_status"] != "ISSUED":
                raise ToolError(
                    "SETTLEMENT_NOT_CURRENT",
                    f"The current version of settlement {sid} is {current['settlement_status']}.",
                    "settlement_id",
                )
            start = _parse_date(period_start, "period_start")
            end = _parse_date(period_end, "period_end")
            if start > end:
                raise ToolError(
                    "INVALID_PERIOD",
                    f"period_start {start.isoformat()} is later than period_end {end.isoformat()}.",
                    "period_start",
                )
            if deductions is None:
                deduction_raw = [
                    {"code": line["deduction_code"], "amount_usd": line["amount_usd"]}
                    for line in self._settlement_lines(state, sid, current["settlement_version"])
                    if line["line_type"] == "DEDUCTION"
                ]
            else:
                deduction_raw = deductions

            plan = self._plan_settlement(state, start, end, sid, deduction_raw)
            self._raise_blocking(plan, field_overrides={"STALE_DELIVERY_CITATION": "settlement_id"})

            profile = state["mill_profile"]
            version = current["settlement_version"] + 1
            row = {
                "settlement_id": sid,
                "settlement_version": version,
                "sale_id": profile["sale_id"],
                "tract_id": profile["tract_id"],
                "landowner_id": profile["landowner_id"],
                "mill_id": profile["mill_id"],
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "load_count": plan["load_count"],
                "total_volume_bf": plan["total_volume_bf"],
                "total_weight_tons": plan["total_weight_tons"],
                "gross_amount_usd": plan["gross_amount_usd"],
                "deductions_usd": plan["deductions_usd"],
                "net_amount_usd": plan["net_amount_usd"],
                "currency": profile["currency"],
                "settlement_status": "ISSUED",
                "issued_at": self._now_stamp(),
            }
            state["settlements"][f"{sid}#{version}"] = row
            self._write_lines(state, sid, version, plan)
            self.config = KearsargeSawmillState(**state)
            return self._settlement_wire(row)
        except ToolError as exc:
            return exc.payload()

    @tool
    def void_settlement_statement(self, settlement_id: str) -> dict:
        """Terminally withdraw a settlement obligation while keeping its period, amounts and lines readable.

        Writes the next version with settlement_status VOID at the current clock, copying the superseded
        version's period, load count, totals and lines unchanged. A VOID version never includes, blocks or
        pays any ticket, so its tickets are released for a corrected statement.

        Args:
            settlement_id: Statement to withdraw, from list_settlement_statements.

        Returns:
            Exactly the settlement wire object (no extra keys) for the VOID version, or an error envelope.
        """
        try:
            sid = _require_str(settlement_id, "settlement_id")
            state = self._state()
            current = self._current_settlement_map(state).get(sid)
            if current is None:
                raise ToolError(
                    "SETTLEMENT_NOT_FOUND",
                    f"Settlement statement {sid} does not exist.",
                    "settlement_id",
                )
            if current["settlement_status"] == "VOID":
                raise ToolError(
                    "ALREADY_VOID",
                    f"The current version {current['settlement_version']} of settlement {sid} is already VOID.",
                    "settlement_id",
                )
            version = current["settlement_version"] + 1
            row = dict(current)
            row["settlement_version"] = version
            row["settlement_status"] = "VOID"
            row["issued_at"] = self._now_stamp()
            state["settlements"][f"{sid}#{version}"] = row

            lines = self._settlement_lines(state, sid, current["settlement_version"])
            for index, line in enumerate(lines):
                copied = dict(line)
                copied["settlement_version"] = version
                state["settlement_lines"][f"{sid}#{version}#{index:03d}"] = copied

            self.config = KearsargeSawmillState(**state)
            return self._settlement_wire(row)
        except ToolError as exc:
            return exc.payload()

    @tool
    def list_settlement_statements(
        self,
        settlement_id: Optional[str] = None,
        current_only: bool = True,
        settlement_status: Optional[Literal["ISSUED", "VOID"]] = None,
    ) -> dict:
        """List settlement versions with wire aggregates, itemized lines, currentness and stale flags.

        Read-only. stale is true for an ISSUED version whose included ticket version has been superseded or
        retired, or whose cited delivery_version is no longer the current delivery version; stale_reasons
        holds SUPERSEDED_TICKET_VERSION, RETIRED_TICKET and STALE_DELIVERY_CITATION. A stale statement must
        then be corrected (after issuing a new scale version where the citation is stale) or voided. A VOID
        version is never stale.

        Args:
            settlement_id: Restrict to one statement business ID; omit for all.
            current_only: True (default) returns only current versions; false returns superseded versions and earlier VOIDs.
            settlement_status: Restrict to ISSUED or VOID.

        Returns:
            A settlements list ordered by settlement_id then settlement_version with all wire keys plus
            current, predecessor_version, stale, stale_reasons and lines, and count.
        """
        try:
            state = self._state()
            wanted = (
                _require_str(settlement_id, "settlement_id", code="INVALID_FILTER")
                if settlement_id is not None
                else None
            )
            if settlement_status is not None and settlement_status not in SETTLEMENT_STATUSES:
                raise ToolError(
                    "INVALID_FILTER",
                    f"settlement_status must be one of {SETTLEMENT_STATUSES}.",
                    "settlement_status",
                )
            if not isinstance(current_only, bool):
                raise ToolError("INVALID_FILTER", "current_only must be true or false.", "current_only")

            current_map = self._current_settlement_map(state)
            out = []
            for row in state["settlements"].values():
                if wanted is not None and row["settlement_id"] != wanted:
                    continue
                current = current_map.get(row["settlement_id"])
                if current_only and (current is None or current["settlement_version"] != row["settlement_version"]):
                    continue
                if settlement_status is not None and row["settlement_status"] != settlement_status:
                    continue
                out.append(self._settlement_listing(state, row))
            out.sort(key=lambda row: (row["settlement_id"], row["settlement_version"]))
            return {"settlements": out, "count": len(out)}
        except ToolError as exc:
            return exc.payload()

    def _write_lines(self, state: dict, settlement_id: str, version: int, plan: dict) -> None:
        index = 0
        for line in plan["_ticket_lines"]:
            state["settlement_lines"][f"{settlement_id}#{version}#{index:03d}"] = {
                "settlement_id": settlement_id,
                "settlement_version": version,
                "line_type": "TICKET",
                "scale_ticket_id": line["scale_ticket_id"],
                "scale_version": line["scale_version"],
                "species_code": line["species_code"],
                "product_code": line["product_code"],
                "grade_code": line["grade_code"],
                "scale_volume_bf": line["scale_volume_bf"],
                "weight_tons": line["weight_tons"],
                "rate_usd_per_mbf": line["rate_usd_per_mbf"],
                "deduction_code": None,
                "amount_usd": line["amount_usd"],
            }
            index += 1
        for line in plan["_deduction_lines"]:
            state["settlement_lines"][f"{settlement_id}#{version}#{index:03d}"] = {
                "settlement_id": settlement_id,
                "settlement_version": version,
                "line_type": "DEDUCTION",
                "scale_ticket_id": None,
                "scale_version": None,
                "species_code": None,
                "product_code": None,
                "grade_code": None,
                "scale_volume_bf": None,
                "weight_tons": None,
                "rate_usd_per_mbf": None,
                "deduction_code": line["deduction_code"],
                "amount_usd": line["amount_usd"],
            }
            index += 1

    # ------------------------------------------------------------------
    # reference data
    # ------------------------------------------------------------------

    @tool
    def list_mill_reference_data(self) -> dict:
        """Read the mill profile, purchase spec and pay-as-cut rate card, grade catalog and reason codes.

        Read-only and takes no parameters. Use it to discover the mill identity, which species and product
        combinations the mill buys for TS-2026-014, the rate per species, product and grade in USD per 1,000
        board feet, the grade criteria, and the rejection and deduction reason codes.

        Returns:
            mill_profile, rate_card rows (species_code, product_code, grade_code, rate_usd_per_mbf,
            currency, sale_id), species_codes, product_codes, grade_codes and reason-code catalogs.
        """
        try:
            state = self._state()
            return {
                "mill_profile": dict(state["mill_profile"]),
                "rate_card": sorted(
                    (dict(row) for row in state["rate_card"].values()),
                    key=lambda row: (row["species_code"], row["product_code"], row["grade_code"]),
                ),
                "species_codes": list(state["species_codes"]),
                "product_codes": list(state["product_codes"]),
                "grade_codes": [dict(row) for row in state["grade_codes"]],
                "rejection_reason_codes": [
                    dict(row)
                    for row in sorted(state["reason_codes"].values(), key=lambda row: row["code"])
                    if row["kind"] == "REJECTION"
                ],
                "deduction_codes": [
                    dict(row)
                    for row in sorted(state["reason_codes"].values(), key=lambda row: row["code"])
                    if row["kind"] == "DEDUCTION"
                ],
            }
        except ToolError as exc:  # pragma: no cover - reference data is seeded
            return exc.payload()


TOOL_CLASS = KearsargeSawmill
