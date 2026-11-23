"""NanticokePoultry live-production manager console (Nanticoke Complex NTK-04).

Single-operator simulation of the integrator's live-production desk on Delaware's
Delmarva Peninsula during the fall 2026 broiler cycle.  The console authors chick
placements and ration orders, receives grower/mill/hauler/plant evidence verbatim,
gates live-haul releases on readiness plus feed-withdrawal clearance, and settles
growers from processing results.
"""

import math
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

NY = ZoneInfo("America/New_York")
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

COMPLEX_CODE = "NTK-04"


# ---------------------------------------------------------------------------
# helpers: parsing / numeric discipline
# ---------------------------------------------------------------------------
class _ToolError(Exception):
    """Internal refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _need_str(value, field):
    if not isinstance(value, str) or value.strip() == "":
        raise _ToolError("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _need_int(value, field, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("invalid_argument", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _ToolError("invalid_argument", f"{field} must be at least {minimum}.", field)
    if maximum is not None and value > maximum:
        raise _ToolError("invalid_argument", f"{field} must be at most {maximum}.", field)
    return value


def _reject_non_finite(value, field):
    """Refuse NaN, infinities, overflow, numeric text and booleans before any state change.

    Returns silently when the value is a finite real number; ``None`` is left to the caller
    because nullability is a per-parameter decision.
    """
    if value is None:
        return
    if isinstance(value, bool) or isinstance(value, str):
        raise _ToolError(
            "invalid_argument",
            f"{field} must be a finite JSON number; numeric text, null and booleans are not "
            f"accepted.",
            field,
        )
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise _ToolError(
                "invalid_argument",
                f"{field} must be finite; NaN, Infinity and -Infinity are not accepted.",
                field,
            )
        return
    if isinstance(value, int):
        try:
            float(value)
        except OverflowError:
            raise _ToolError(
                "invalid_argument", f"{field} is outside the representable finite range.", field
            )
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _ToolError(
                "invalid_argument",
                f"{field} must be finite; NaN, Infinity and -Infinity are not accepted.",
                field,
            )
        return
    raise _ToolError("invalid_argument", f"{field} must be a finite JSON number.", field)


def _need_number(value, field, minimum=None):
    if value is None:
        raise _ToolError(
            "invalid_argument",
            f"{field} must be a finite JSON number; numeric text, null and booleans are not "
            f"accepted.",
            field,
        )
    _reject_non_finite(value, field)
    if isinstance(value, float):
        number = value
    else:
        number = float(value)
    if not math.isfinite(number):
        raise _ToolError(
            "invalid_argument",
            f"{field} must be finite; NaN, Infinity and -Infinity are not accepted.",
            field,
        )
    if minimum is not None and not (number >= minimum):
        raise _ToolError("invalid_argument", f"{field} must be at least {minimum}.", field)
    return number


def _need_text(value, field):
    if not isinstance(value, str):
        raise _ToolError("invalid_argument", f"{field} must be a string.", field)
    return value


def _guard_finite(pairs):
    """Refuse before any state write when a value is not a finite real number."""
    for field, value in pairs:
        if value is None:
            continue
        try:
            number = float(value)
        except (OverflowError, ValueError, TypeError):
            raise _ToolError(
                "invalid_argument", f"{field} is outside the representable finite range.", field
            )
        if not math.isfinite(number):
            raise _ToolError(
                "invalid_argument",
                f"{field} must be finite; NaN, Infinity and -Infinity are not accepted.",
                field,
            )


def _parse_date(text, field):
    if not isinstance(text, str) or text.strip() == "":
        raise _ToolError("invalid_date", f"{field} must be a calendar date such as 2026-09-01.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _ToolError("invalid_date", f"{field} must be a calendar date such as 2026-09-01.", field)


def _parse_instant(text, field):
    if not isinstance(text, str) or text.strip() == "":
        raise _ToolError(
            "invalid_date_time",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-07T13:00:00Z.",
            field,
        )
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise _ToolError(
            "invalid_date_time",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-07T13:00:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _ToolError("invalid_date_time", f"{field} must include a timezone offset.", field)
    return parsed


def _canonical_instant(text, field):
    """Return the canonical UTC Z spelling of an equivalent ISO 8601 instant."""
    return _parse_instant(text, field).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _round_half_up(value: Decimal, places: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _same_fixed_value(left, right) -> bool:
    """Compare contract-fixed values, tolerating equivalent instant/date spellings."""
    if left == right:
        return True
    if isinstance(left, str) and isinstance(right, str):
        try:
            return _parse_instant(left, "value") == _parse_instant(right, "value")
        except _ToolError:
            pass
        try:
            return date.fromisoformat(left) == date.fromisoformat(right)
        except ValueError:
            return False
    return False


def _current_row(versions, version_field, status_field, excluded=()):
    candidates = [row for row in versions if getattr(row, status_field) not in excluded]
    if not candidates:
        return None
    return max(candidates, key=lambda row: getattr(row, version_field))


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------
class FlockProgram(BaseModel):
    flock_id: str
    complex_code: str = COMPLEX_CODE
    grower_id: str
    house_ids: List[str] = Field(min_length=1)
    breed_code: str
    sex: Literal["MALE", "FEMALE", "MIXED"]
    hatch_date: str
    placement_date: str
    target_age_days: int = Field(ge=1)
    target_live_weight_lb: float = Field(gt=0, allow_inf_nan=False)
    current_placement_id: str
    current_placement_version: int = Field(ge=1)


class PlacementOrder(BaseModel):
    placement_id: str
    placement_version: int = Field(ge=1)
    status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"]
    supersedes_version: Optional[int] = None
    withdrawal_reason: Optional[str] = None
    flock_id: str
    grower_id: str
    house_ids: List[str] = Field(min_length=1)
    placement_date: str
    bird_count: int = Field(ge=1)
    breed_code: str
    sex: Literal["MALE", "FEMALE", "MIXED"]
    hatch_date: str
    target_age_days: int = Field(ge=1)
    target_live_weight_lb: float = Field(gt=0, allow_inf_nan=False)
    issued_at: str


class FeedOrder(BaseModel):
    order_id: str
    order_version: int = Field(ge=1)
    status: Literal["ISSUED", "CORRECTED", "CANCELLED"]
    supersedes_version: Optional[int] = None
    flock_id: str
    grower_id: str
    ration_code: str
    quantity_tons: float = Field(gt=0, allow_inf_nan=False)
    delivery_window_start: str
    delivery_window_end: str
    medication_code: Optional[str] = None
    withdrawal_days: int = Field(ge=0)
    delivery_instruction: str = ""
    issued_at: str


class FeedDeliveryReport(BaseModel):
    report_id: str
    report_version: int = Field(ge=1)
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int] = None
    flock_id: str
    grower_id: str
    week_ending_date: str
    delivery_count: int = Field(ge=0)
    week_tons: float = Field(ge=0, allow_inf_nan=False)
    cumulative_tons_to_date: float = Field(ge=0, allow_inf_nan=False)
    latest_medication_code: Optional[str] = None
    latest_withdrawal_clear_date: Optional[str] = None
    issued_at: str


class FlockStatusReport(BaseModel):
    report_id: str
    report_version: int = Field(ge=1)
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int] = None
    flock_id: str
    grower_id: str
    week_ending_date: str
    age_days: int = Field(ge=0)
    placed_bird_count: int = Field(ge=0)
    mortality_to_date: int = Field(ge=0)
    live_bird_count: int = Field(ge=0)
    average_sample_weight_lb: float = Field(ge=0, allow_inf_nan=False)
    feed_consumed_tons_to_date: float = Field(ge=0, allow_inf_nan=False)
    feed_in_bin_tons: float = Field(ge=0, allow_inf_nan=False)
    last_medicated_feed_date: Optional[str] = None
    litter_condition_code: Literal["DRY", "WET"]
    readiness: Literal["NOT_READY", "ON_TARGET", "READY"]
    projected_live_weight_lb: float = Field(ge=0, allow_inf_nan=False)
    reported_at: str


class LiveHaulRequest(BaseModel):
    request_id: str
    request_version: int = Field(ge=1)
    status: Literal["OPEN", "CANCELLED"]
    supersedes_version: Optional[int] = None
    flock_id: str
    grower_id: str
    house_ids: List[str] = Field(min_length=1)
    plant_establishment: str
    requested_catch_date: str
    catch_window_start: str
    catch_window_end: str
    bird_count: int = Field(ge=1)
    projected_live_weight_lb: float = Field(gt=0, allow_inf_nan=False)
    withdrawal_clear_date: Optional[str] = None
    basis_status_report_id: str
    basis_status_report_version: int = Field(ge=1)
    basis_feed_report_id: str
    basis_feed_report_version: int = Field(ge=1)
    trailer_type: str
    issued_at: str


class DeliveryConfirmation(BaseModel):
    confirmation_id: str
    confirmation_version: int = Field(ge=1)
    status: Literal["DELIVERED", "CORRECTED", "VOID"]
    supersedes_version: Optional[int] = None
    replaces_confirmation_id: Optional[str] = None
    void_reason: Optional[str] = None
    request_id: str
    request_version: int = Field(ge=1)
    flock_id: str
    grower_id: str
    plant_establishment: str
    catch_date: str
    birds_loaded: int = Field(ge=0)
    birds_delivered: int = Field(ge=0)
    doa_count: int = Field(ge=0)
    live_weight_lb: float = Field(ge=0, allow_inf_nan=False)
    scale_ticket_number: str
    trailer_id: str
    seal_number: str
    arrived_at: str
    issued_at: str


class ProcessingResult(BaseModel):
    result_id: str
    result_version: int = Field(ge=1)
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int] = None
    lot_id: str
    flock_id: str
    grower_id: str
    processing_date: str
    kill_started_at: str
    birds_processed: int = Field(ge=0)
    live_weight_lb: float = Field(ge=0, allow_inf_nan=False)
    carcass_weight_lb: float = Field(ge=0, allow_inf_nan=False)
    condemnation_count: int = Field(ge=0)
    condemnation_reason_code: Optional[str] = None
    yield_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    disposition_id: str
    disposition_version: int = Field(ge=1)
    issued_at: str


class SettlementStatement(BaseModel):
    settlement_id: str
    settlement_version: int = Field(ge=1)
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int] = None
    flock_id: str
    grower_id: str
    placement_id: str
    placement_version: int = Field(ge=1)
    birds_placed: int = Field(ge=0)
    birds_processed: int = Field(ge=0)
    live_weight_lb: float = Field(ge=0, allow_inf_nan=False)
    feed_tons: float = Field(ge=0, allow_inf_nan=False)
    feed_conversion_ratio: float = Field(ge=0, allow_inf_nan=False)
    base_rate_usd_per_live_lb: float = Field(ge=0, allow_inf_nan=False)
    performance_adjustment_usd: float = Field(allow_inf_nan=False)
    total_amount_usd: float = Field(allow_inf_nan=False)
    settlement_date: str
    result_id: str
    result_version: int = Field(ge=1)
    issued_at: str


class ReferenceAttributes(BaseModel):
    house_count: Optional[int] = None
    grower_id: Optional[str] = None
    capacity_head: Optional[int] = None
    floor_area_sq_ft: Optional[float] = Field(default=None, allow_inf_nan=False)
    medicated_expected: Optional[bool] = None
    withdrawal_days: Optional[int] = None
    base_rate_usd_per_live_lb: Optional[float] = Field(default=None, allow_inf_nan=False)
    county: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    time_zone: Optional[str] = None
    currency: Optional[str] = None


class ReferenceRow(BaseModel):
    catalog: Literal[
        "complexes",
        "growers",
        "houses",
        "mills",
        "plants",
        "breeds",
        "rations",
        "medications",
        "grower_base_rates",
        "trailer_types",
    ]
    code: str
    name: str
    attributes: ReferenceAttributes = Field(default_factory=ReferenceAttributes)


def _opening_reference_rows() -> Dict[str, ReferenceRow]:
    rows = [
        ReferenceRow(
            catalog="complexes",
            code=COMPLEX_CODE,
            name="Nanticoke Complex",
            attributes=ReferenceAttributes(
                county="Sussex",
                state="Delaware",
                country="United States",
                time_zone="America/New_York",
                currency="USD",
            ),
        ),
        ReferenceRow(
            catalog="growers",
            code="GROWER-0142",
            name="Willow Bend Farm",
            attributes=ReferenceAttributes(house_count=4),
        ),
        ReferenceRow(
            catalog="growers",
            code="GROWER-0157",
            name="Cypress Fork Farm",
            attributes=ReferenceAttributes(house_count=2),
        ),
        ReferenceRow(
            catalog="houses",
            code="HOUSE-1",
            name="Willow Bend House 1",
            attributes=ReferenceAttributes(
                grower_id="GROWER-0142", capacity_head=24000, floor_area_sq_ft=24000.0
            ),
        ),
        ReferenceRow(
            catalog="houses",
            code="HOUSE-2",
            name="Willow Bend House 2",
            attributes=ReferenceAttributes(
                grower_id="GROWER-0142", capacity_head=24000, floor_area_sq_ft=24000.0
            ),
        ),
        ReferenceRow(
            catalog="houses",
            code="HOUSE-3",
            name="Willow Bend House 3",
            attributes=ReferenceAttributes(
                grower_id="GROWER-0142", capacity_head=24000, floor_area_sq_ft=24000.0
            ),
        ),
        ReferenceRow(
            catalog="houses",
            code="HOUSE-4",
            name="Willow Bend House 4",
            attributes=ReferenceAttributes(
                grower_id="GROWER-0142", capacity_head=24000, floor_area_sq_ft=24000.0
            ),
        ),
        ReferenceRow(
            catalog="houses",
            code="HOUSE-5",
            name="Cypress Fork House 1",
            attributes=ReferenceAttributes(
                grower_id="GROWER-0157", capacity_head=22000, floor_area_sq_ft=22000.0
            ),
        ),
        ReferenceRow(
            catalog="houses",
            code="HOUSE-6",
            name="Cypress Fork House 2",
            attributes=ReferenceAttributes(
                grower_id="GROWER-0157", capacity_head=22000, floor_area_sq_ft=22000.0
            ),
        ),
        ReferenceRow(catalog="mills", code="MILL-DE-04", name="Broad Creek Feed Mill"),
        ReferenceRow(catalog="plants", code="P-0142", name="Broadkill Processing"),
        ReferenceRow(catalog="breeds", code="ROSS-708", name="Ross 708"),
        ReferenceRow(
            catalog="rations",
            code="STARTER-2",
            name="Starter 2",
            attributes=ReferenceAttributes(medicated_expected=False),
        ),
        ReferenceRow(
            catalog="rations",
            code="GROWER-1",
            name="Grower 1",
            attributes=ReferenceAttributes(medicated_expected=False),
        ),
        ReferenceRow(
            catalog="rations",
            code="GROWER-2-MED",
            name="Grower 2 medicated",
            attributes=ReferenceAttributes(medicated_expected=True),
        ),
        ReferenceRow(
            catalog="rations",
            code="FINISHER-1",
            name="Finisher 1",
            attributes=ReferenceAttributes(medicated_expected=False),
        ),
        ReferenceRow(
            catalog="medications",
            code="OXYTETRACYCLINE-50",
            name="Oxytetracycline 50",
            attributes=ReferenceAttributes(withdrawal_days=5),
        ),
        ReferenceRow(
            catalog="grower_base_rates",
            code="GROWER-0142",
            name="Willow Bend Farm base rate",
            attributes=ReferenceAttributes(base_rate_usd_per_live_lb=0.0625),
        ),
        ReferenceRow(
            catalog="grower_base_rates",
            code="GROWER-0157",
            name="Cypress Fork Farm base rate",
            attributes=ReferenceAttributes(base_rate_usd_per_live_lb=0.06),
        ),
        ReferenceRow(catalog="trailer_types", code="LIVE_HAUL_MODULE", name="Live-haul module"),
    ]
    return {f"{row.catalog}:{row.code}": row for row in rows}


def _opening_flocks() -> Dict[str, FlockProgram]:
    return {
        "FLK-2026-0142": FlockProgram(
            flock_id="FLK-2026-0142",
            complex_code=COMPLEX_CODE,
            grower_id="GROWER-0142",
            house_ids=["HOUSE-1", "HOUSE-2"],
            breed_code="ROSS-708",
            sex="MIXED",
            hatch_date="2026-08-28",
            placement_date="2026-09-01",
            target_age_days=49,
            target_live_weight_lb=6.8,
            current_placement_id="PLC-2026-0142",
            current_placement_version=1,
        )
    }


def _opening_placements() -> Dict[str, List[PlacementOrder]]:
    return {
        "PLC-2026-0142": [
            PlacementOrder(
                placement_id="PLC-2026-0142",
                placement_version=1,
                status="ISSUED",
                supersedes_version=None,
                withdrawal_reason=None,
                flock_id="FLK-2026-0142",
                grower_id="GROWER-0142",
                house_ids=["HOUSE-1", "HOUSE-2"],
                placement_date="2026-09-01",
                bird_count=46800,
                breed_code="ROSS-708",
                sex="MIXED",
                hatch_date="2026-08-28",
                target_age_days=49,
                target_live_weight_lb=6.8,
                issued_at="2026-08-28T17:30:00Z",
            )
        ]
    }


def _opening_feed_orders() -> Dict[str, List[FeedOrder]]:
    return {
        "FDO-2026-0501": [
            FeedOrder(
                order_id="FDO-2026-0501",
                order_version=1,
                status="ISSUED",
                supersedes_version=None,
                flock_id="FLK-2026-0142",
                grower_id="GROWER-0142",
                ration_code="STARTER-2",
                quantity_tons=12.5,
                delivery_window_start="2026-09-01",
                delivery_window_end="2026-09-01",
                medication_code=None,
                withdrawal_days=0,
                delivery_instruction="One load split evenly between House 1 and House 2 bins.",
                issued_at="2026-08-27T13:00:00Z",
            )
        ],
        "FDO-2026-0518": [
            FeedOrder(
                order_id="FDO-2026-0518",
                order_version=1,
                status="ISSUED",
                supersedes_version=None,
                flock_id="FLK-2026-0142",
                grower_id="GROWER-0142",
                ration_code="GROWER-1",
                quantity_tons=18.5,
                delivery_window_start="2026-09-09",
                delivery_window_end="2026-09-11",
                medication_code=None,
                withdrawal_days=0,
                delivery_instruction="Split 9.25 tons into House 1 and House 2 bins.",
                issued_at="2026-09-07T12:15:00Z",
            )
        ],
    }


class NanticokePoultryState(BaseModel):
    current_time: str = "2026-09-07T13:00:00+00:00"
    flocks: Dict[str, FlockProgram] = Field(default_factory=_opening_flocks)
    placement_orders: Dict[str, List[PlacementOrder]] = Field(default_factory=_opening_placements)
    feed_orders: Dict[str, List[FeedOrder]] = Field(default_factory=_opening_feed_orders)
    feed_delivery_reports: Dict[str, List[FeedDeliveryReport]] = Field(default_factory=dict)
    flock_status_reports: Dict[str, List[FlockStatusReport]] = Field(default_factory=dict)
    live_haul_requests: Dict[str, List[LiveHaulRequest]] = Field(default_factory=dict)
    delivery_confirmations: Dict[str, List[DeliveryConfirmation]] = Field(default_factory=dict)
    processing_results: Dict[str, List[ProcessingResult]] = Field(default_factory=dict)
    settlement_statements: Dict[str, List[SettlementStatement]] = Field(default_factory=dict)
    reference_rows: Dict[str, ReferenceRow] = Field(default_factory=_opening_reference_rows)


DATABASE_SCHEMA = [
    FlockProgram,
    PlacementOrder,
    FeedOrder,
    FeedDeliveryReport,
    FlockStatusReport,
    LiveHaulRequest,
    DeliveryConfirmation,
    ProcessingResult,
    SettlementStatement,
    ReferenceAttributes,
    ReferenceRow,
    NanticokePoultryState,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/flocks",
        "/placement_orders",
        "/feed_orders",
        "/reference_rows",
    ],
    "advance": [
        "/feed_delivery_reports",
        "/flock_status_reports",
        "/delivery_confirmations",
        "/processing_results",
    ],
    "protected": [
        "/current_time",
        "/flocks/*/flock_id",
        "/placement_orders/*/*/placement_id",
        "/feed_orders/*/*/order_id",
        "/live_haul_requests/*/*/request_id",
        "/settlement_statements/*/*/settlement_id",
    ],
    # Versioned wires are stored as Dict[business_id, List[version]] so every version is
    # retained; the outer key is the business ID rather than a row field, so only the
    # plain row collection (/flocks) declares a collection key here.
    "collections": {
        "/flocks": {"key": "flock_id"},
    },
}


def _check_chains(collection, label, version_field, fixed_fields=()):
    for rid, rows in collection.items():
        seen = {}
        for row in rows:
            version = row.get(version_field)
            if version in seen:
                raise ValueError(f"{label} {rid} stores version {version} more than once.")
            seen[version] = row
        for row in rows:
            version = row.get(version_field)
            sup = row.get("supersedes_version")
            if version == 1:
                if sup is not None:
                    raise ValueError(
                        f"{label} {rid} v1 has supersedes_version {sup}; v1 must leave it null."
                    )
                continue
            if sup != version - 1:
                raise ValueError(
                    f"{label} {rid} v{version} has supersedes_version {sup}; corrections must cite "
                    f"the immediate predecessor {version - 1}."
                )
            predecessor = seen.get(version - 1)
            if predecessor is not None:
                for fixed in fixed_fields:
                    if not _same_fixed_value(row.get(fixed), predecessor.get(fixed)):
                        raise ValueError(
                            f"{label} {rid} v{version} changes {fixed} from "
                            f"{predecessor.get(fixed)!r} to {row.get(fixed)!r}; a correction must "
                            f"preserve {fixed} at {predecessor.get(fixed)!r}."
                        )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring. Never mutates its inputs."""
    flocks = after.get("flocks") or {}
    placements = after.get("placement_orders") or {}
    feed_orders = after.get("feed_orders") or {}
    feed_reports = after.get("feed_delivery_reports") or {}
    status_reports = after.get("flock_status_reports") or {}
    requests = after.get("live_haul_requests") or {}
    confirmations = after.get("delivery_confirmations") or {}
    results = after.get("processing_results") or {}
    settlements = after.get("settlement_statements") or {}

    _check_chains(placements, "placement_order", "placement_version")
    _check_chains(feed_orders, "feed_order", "order_version")
    _check_chains(feed_reports, "feed_delivery_report", "report_version", ("week_ending_date",))
    _check_chains(status_reports, "flock_status_report", "report_version", ("week_ending_date",))
    _check_chains(requests, "live_haul_request", "request_version")
    _check_chains(
        confirmations,
        "delivery_confirmation",
        "confirmation_version",
        ("catch_date", "arrived_at"),
    )
    _check_chains(
        results,
        "processing_result",
        "result_version",
        ("processing_date", "kill_started_at"),
    )
    _check_chains(settlements, "settlement_statement", "settlement_version", ("settlement_date",))

    for flock_id, flock in flocks.items():
        placement_id = flock.get("current_placement_id")
        rows = placements.get(placement_id) or []
        if not rows:
            raise ValueError(
                f"flock {flock_id} cites current placement {placement_id} that is not stored; "
                f"author placement {placement_id} v{flock.get('current_placement_version')} first."
            )
        version = flock.get("current_placement_version")
        match = next((row for row in rows if row.get("placement_version") == version), None)
        if match is None:
            stored = sorted(row.get("placement_version") for row in rows)
            raise ValueError(
                f"flock {flock_id} cites placement {placement_id} v{version} that is not stored; "
                f"stored versions are {stored}."
            )
        if match.get("flock_id") != flock_id:
            raise ValueError(
                f"flock {flock_id} cites placement {placement_id} v{version} whose flock_id is "
                f"{match.get('flock_id')!r}; both records must name {flock_id}."
            )
        if match.get("grower_id") != flock.get("grower_id"):
            raise ValueError(
                f"flock {flock_id} grower_id {flock.get('grower_id')!r} disagrees with placement "
                f"{placement_id} v{version} grower_id {match.get('grower_id')!r}."
            )

    for order_id, rows in feed_orders.items():
        for row in rows:
            flock = flocks.get(row.get("flock_id"))
            if flock is None:
                raise ValueError(
                    f"feed_order {order_id} v{row.get('order_version')} names flock "
                    f"{row.get('flock_id')!r} with no flock program; issue the placement first."
                )
            if row.get("grower_id") != flock.get("grower_id"):
                raise ValueError(
                    f"feed_order {order_id} v{row.get('order_version')} grower_id "
                    f"{row.get('grower_id')!r} must equal flock {flock.get('flock_id')} grower "
                    f"{flock.get('grower_id')!r}."
                )

    for request_id, rows in requests.items():
        for row in rows:
            version = row.get("request_version")
            if row.get("flock_id") not in flocks:
                raise ValueError(
                    f"live_haul_request {request_id} v{version} names flock {row.get('flock_id')!r} "
                    f"with no flock program; place the flock first."
                )
            feed_rows = feed_reports.get(row.get("basis_feed_report_id")) or []
            feed_match = next(
                (r for r in feed_rows if r.get("report_version") == row.get("basis_feed_report_version")),
                None,
            )
            if feed_match is None:
                raise ValueError(
                    f"live_haul_request {request_id} v{version} pins feed report "
                    f"{row.get('basis_feed_report_id')} v{row.get('basis_feed_report_version')} that "
                    f"is not stored; import that report version first."
                )
            if feed_match.get("latest_withdrawal_clear_date") != row.get("withdrawal_clear_date"):
                raise ValueError(
                    f"live_haul_request {request_id} v{version} withdrawal_clear_date "
                    f"{row.get('withdrawal_clear_date')!r} must copy basis feed report "
                    f"{row.get('basis_feed_report_id')} v{row.get('basis_feed_report_version')} "
                    f"latest_withdrawal_clear_date "
                    f"{feed_match.get('latest_withdrawal_clear_date')!r}."
                )
            status_rows = status_reports.get(row.get("basis_status_report_id")) or []
            if not any(
                r.get("report_version") == row.get("basis_status_report_version") for r in status_rows
            ):
                raise ValueError(
                    f"live_haul_request {request_id} v{version} pins status report "
                    f"{row.get('basis_status_report_id')} v{row.get('basis_status_report_version')} "
                    f"that is not stored; import that report version first."
                )

    for settlement_id, rows in settlements.items():
        for row in rows:
            version = row.get("settlement_version")
            result_rows = results.get(row.get("result_id")) or []
            result_match = next(
                (r for r in result_rows if r.get("result_version") == row.get("result_version")),
                None,
            )
            if result_match is None:
                raise ValueError(
                    f"settlement_statement {settlement_id} v{version} pins processing result "
                    f"{row.get('result_id')} v{row.get('result_version')} that is not stored."
                )
            if result_match.get("status") == "VOID":
                raise ValueError(
                    f"settlement_statement {settlement_id} v{version} cites processing result "
                    f"{row.get('result_id')} v{row.get('result_version')} with status VOID; cite a "
                    f"non-VOID result version instead."
                )
            if (
                row.get("birds_processed") != result_match.get("birds_processed")
                or row.get("live_weight_lb") != result_match.get("live_weight_lb")
            ):
                raise ValueError(
                    f"settlement_statement {settlement_id} v{version} birds_processed "
                    f"{row.get('birds_processed')} / live_weight_lb {row.get('live_weight_lb')} must "
                    f"equal result {row.get('result_id')} v{row.get('result_version')} "
                    f"{result_match.get('birds_processed')} / {result_match.get('live_weight_lb')}."
                )
            placement_rows = placements.get(row.get("placement_id")) or []
            placement_match = next(
                (r for r in placement_rows if r.get("placement_version") == row.get("placement_version")),
                None,
            )
            if placement_match is None:
                raise ValueError(
                    f"settlement_statement {settlement_id} v{version} pins placement "
                    f"{row.get('placement_id')} v{row.get('placement_version')} that is not stored."
                )
            if row.get("birds_placed") != placement_match.get("bird_count"):
                raise ValueError(
                    f"settlement_statement {settlement_id} v{version} birds_placed "
                    f"{row.get('birds_placed')} must equal placement {row.get('placement_id')} "
                    f"v{row.get('placement_version')} bird_count {placement_match.get('bird_count')}."
                )
            live_weight = row.get("live_weight_lb") or 0
            if live_weight <= 0:
                raise ValueError(
                    f"settlement_statement {settlement_id} v{version} live_weight_lb {live_weight} "
                    f"must be greater than zero to derive feed_conversion_ratio."
                )
            expected_fcr = float(
                _round_half_up(
                    _dec(row.get("feed_tons")) * Decimal(2000) / _dec(live_weight), 3
                )
            )
            if abs(expected_fcr - (row.get("feed_conversion_ratio") or 0)) > 1e-9:
                raise ValueError(
                    f"settlement_statement {settlement_id} v{version} feed_conversion_ratio "
                    f"{row.get('feed_conversion_ratio')} must be {expected_fcr} for feed_tons "
                    f"{row.get('feed_tons')} and live_weight_lb {live_weight}."
                )
            base_amount = _round_half_up(
                _dec(row.get("base_rate_usd_per_live_lb")) * _dec(live_weight), 2
            )
            expected_total = float(
                _round_half_up(base_amount + _dec(row.get("performance_adjustment_usd")), 2)
            )
            if abs(expected_total - (row.get("total_amount_usd") or 0)) > 1e-9:
                raise ValueError(
                    f"settlement_statement {settlement_id} v{version} total_amount_usd "
                    f"{row.get('total_amount_usd')} must be {expected_total} given base rate "
                    f"{row.get('base_rate_usd_per_live_lb')} per live lb and adjustment "
                    f"{row.get('performance_adjustment_usd')}."
                )


# ---------------------------------------------------------------------------
# record registry
# ---------------------------------------------------------------------------
_RECORD_SPECS = {
    "placement_order": {
        "collection": "placement_orders",
        "version_field": "placement_version",
        "status_field": "status",
        "excluded": (),
    },
    "feed_order": {
        "collection": "feed_orders",
        "version_field": "order_version",
        "status_field": "status",
        "excluded": ("CANCELLED",),
    },
    "feed_delivery_report": {
        "collection": "feed_delivery_reports",
        "version_field": "report_version",
        "status_field": "status",
        "excluded": ("VOID",),
    },
    "flock_status_report": {
        "collection": "flock_status_reports",
        "version_field": "report_version",
        "status_field": "status",
        "excluded": ("VOID",),
    },
    "live_haul_request": {
        "collection": "live_haul_requests",
        "version_field": "request_version",
        "status_field": "status",
        "excluded": (),
    },
    "delivery_confirmation": {
        "collection": "delivery_confirmations",
        "version_field": "confirmation_version",
        "status_field": "status",
        "excluded": ("VOID",),
    },
    "processing_result": {
        "collection": "processing_results",
        "version_field": "result_version",
        "status_field": "status",
        "excluded": (),
        "retire_top_void": True,
    },
    "settlement_statement": {
        "collection": "settlement_statements",
        "version_field": "settlement_version",
        "status_field": "status",
        "excluded": (),
        "retire_top_void": True,
    },
}


def _spec_current(versions, spec):
    """Current version for a record spec; a retired series has no current version."""
    if not versions:
        return None
    top = max(versions, key=lambda row: getattr(row, spec["version_field"]))
    if spec.get("retire_top_void") and getattr(top, spec["status_field"]) == "VOID":
        return None
    candidates = [
        row for row in versions if getattr(row, spec["status_field"]) not in spec["excluded"]
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda row: getattr(row, spec["version_field"]))


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class NanticokePoultry:
    """Live-production manager console for Nanticoke Poultry's Nanticoke Complex."""

    def __init__(self, config: dict):
        self.config = NanticokePoultryState(**(config or {}))

    # -- internals ---------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _local_today(self) -> date:
        return self._now().astimezone(NY).date()

    def _require_effective(self, text: str, field: str) -> str:
        """Canonical UTC spelling of a producer timestamp that must not postdate current_time."""
        instant = _parse_instant(text, field)
        if instant > self._now():
            canonical = instant.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            raise _ToolError(
                "evidence_not_yet_effective",
                f"{field} {canonical} is later than current_time {self.config.current_time}; this "
                f"console cannot receive evidence before it is effective.",
                field,
            )
        return instant.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    def _effective(self, text: str) -> bool:
        """True when a received timestamp is at or before current_time, so the row is in force."""
        try:
            return _parse_instant(text, "instant") <= self._now()
        except _ToolError:
            return True

    def _ref(self, catalog: str, code: str) -> Optional[ReferenceRow]:
        return self.config.reference_rows.get(f"{catalog}:{code}")

    def _validate_houses(self, house_ids, grower_id: str) -> List[str]:
        if not isinstance(house_ids, list) or not house_ids:
            raise _ToolError(
                "invalid_argument", "house_ids must be a non-empty list of house identifiers.", "house_ids"
            )
        cleaned: List[str] = []
        for house_id in house_ids:
            if not isinstance(house_id, str) or house_id.strip() == "":
                raise _ToolError(
                    "invalid_argument", "house_ids must contain non-empty strings.", "house_ids"
                )
            row = self._ref("houses", house_id)
            if row is None:
                raise _ToolError(
                    "unknown_house", f"House {house_id} is not in the local houses catalog.", "house_ids"
                )
            if row.attributes.grower_id != grower_id:
                raise _ToolError(
                    "house_not_owned",
                    f"House {house_id} belongs to grower {row.attributes.grower_id}, not {grower_id}.",
                    "house_ids",
                )
            if house_id not in cleaned:
                cleaned.append(house_id)
        return cleaned

    def _validate_medication(self, medication_code, withdrawal_days):
        if medication_code is None:
            days = _need_int(withdrawal_days, "withdrawal_days", minimum=0)
            if days != 0:
                raise _ToolError(
                    "withdrawal_days_mismatch",
                    "medication_code null means non-medicated feed and requires withdrawal_days 0.",
                    "withdrawal_days",
                )
            return None, 0
        code = _need_str(medication_code, "medication_code")
        row = self._ref("medications", code)
        if row is None:
            raise _ToolError(
                "unknown_medication",
                f"Medication {code} is not in the local medications catalog.",
                "medication_code",
            )
        days = _need_int(withdrawal_days, "withdrawal_days", minimum=0)
        label = row.attributes.withdrawal_days
        if label is not None and days != label:
            raise _ToolError(
                "withdrawal_days_mismatch",
                f"Medication {code} carries label withdrawal_days {label}; {days} contradicts the label.",
                "withdrawal_days",
            )
        return code, days

    def _validate_window(self, start_text, end_text):
        start = _parse_date(start_text, "delivery_window_start")
        end = _parse_date(end_text, "delivery_window_end")
        if end < start:
            raise _ToolError(
                "invalid_window",
                f"delivery_window_end {end.isoformat()} must not precede delivery_window_start "
                f"{start.isoformat()}.",
                "delivery_window_end",
            )
        return start, end

    def _current_placement(self, flock: FlockProgram) -> Optional[PlacementOrder]:
        versions = self.config.placement_orders.get(flock.current_placement_id) or []
        row = _current_row(versions, "placement_version", "status")
        if row is None or row.status == "WITHDRAWN":
            return None
        return row

    def _current_feed_report(self, flock_id: str) -> Optional[FeedDeliveryReport]:
        best = None
        best_key = None
        for index, (report_id, versions) in enumerate(self.config.feed_delivery_reports.items()):
            row = _current_row(versions, "report_version", "status", ("VOID",))
            if row is None or row.flock_id != flock_id:
                continue
            if not self._effective(row.issued_at):
                continue
            key = (
                _parse_date(row.week_ending_date, "week_ending_date"),
                _parse_instant(row.issued_at, "issued_at"),
                index,
                report_id,
            )
            if best_key is None or key > best_key:
                best, best_key = row, key
        return best

    def _current_status_report(self, flock_id: str) -> Optional[FlockStatusReport]:
        best = None
        best_key = None
        for index, (report_id, versions) in enumerate(self.config.flock_status_reports.items()):
            row = _current_row(versions, "report_version", "status", ("VOID",))
            if row is None or row.flock_id != flock_id:
                continue
            if not self._effective(row.reported_at):
                continue
            key = (
                _parse_date(row.week_ending_date, "week_ending_date"),
                _parse_instant(row.reported_at, "reported_at"),
                index,
                report_id,
            )
            if best_key is None or key > best_key:
                best, best_key = row, key
        return best

    def _feed_report_through(self, flock_id: str, harvest_text: str) -> Optional[FeedDeliveryReport]:
        harvest = _parse_date(harvest_text, "processing_date")
        best = None
        best_key = None
        for index, (report_id, versions) in enumerate(self.config.feed_delivery_reports.items()):
            row = _current_row(versions, "report_version", "status", ("VOID",))
            if row is None or row.flock_id != flock_id:
                continue
            if not self._effective(row.issued_at):
                continue
            week_ending = _parse_date(row.week_ending_date, "week_ending_date")
            if week_ending > harvest:
                continue
            key = (week_ending, _parse_instant(row.issued_at, "issued_at"), index, report_id)
            if best_key is None or key > best_key:
                best, best_key = row, key
        return best

    def _current_result(self, flock_id: str) -> Optional[ProcessingResult]:
        best = None
        best_key = None
        spec = _RECORD_SPECS["processing_result"]
        for index, (result_id, versions) in enumerate(self.config.processing_results.items()):
            row = _spec_current(versions, spec)
            if row is None or row.flock_id != flock_id:
                continue
            if not self._effective(row.issued_at):
                continue
            key = (
                _parse_date(row.processing_date, "processing_date"),
                _parse_instant(row.issued_at, "issued_at"),
                index,
                result_id,
            )
            if best_key is None or key > best_key:
                best, best_key = row, key
        return best

    def _flock_current_confirmations(self, flock_id: str) -> List[DeliveryConfirmation]:
        rows: List[DeliveryConfirmation] = []
        for versions in self.config.delivery_confirmations.values():
            row = _current_row(versions, "confirmation_version", "status", ("VOID",))
            if row is not None and row.flock_id == flock_id and self._effective(row.issued_at):
                rows.append(row)
        return rows

    def _flock_current_results(self, flock_id: str) -> List[ProcessingResult]:
        rows: List[ProcessingResult] = []
        spec = _RECORD_SPECS["processing_result"]
        for versions in self.config.processing_results.values():
            row = _spec_current(versions, spec)
            if row is not None and row.flock_id == flock_id and self._effective(row.issued_at):
                rows.append(row)
        return rows

    def _bird_balance(
        self,
        flock_id: str,
        placement: PlacementOrder,
        status_report: Optional[FlockStatusReport],
        exclude_request_id: Optional[str] = None,
    ):
        """Bird cap, accounted head, reserved head and available head for one flock."""
        confirmations = self._flock_current_confirmations(flock_id)
        if status_report is not None:
            bird_cap = status_report.live_bird_count
        else:
            bird_cap = placement.bird_count - sum(row.doa_count for row in confirmations)
        accounted = max(
            sum(row.birds_loaded for row in confirmations),
            sum(row.birds_processed for row in self._flock_current_results(flock_id)),
        )
        picked = [row.request_id for row in confirmations]
        reserved = 0
        for request_id, versions in self.config.live_haul_requests.items():
            if exclude_request_id is not None and request_id == exclude_request_id:
                continue
            current = _current_row(versions, "request_version", "status")
            if current is None or current.flock_id != flock_id:
                continue
            if current.status != "OPEN" or request_id in picked:
                continue
            reserved += current.bird_count
        return bird_cap, accounted, reserved, max(0, bird_cap - accounted - reserved)

    def _require_balance(
        self,
        flock_id: str,
        placement: PlacementOrder,
        status_report: FlockStatusReport,
        birds: int,
        exclude_request_id: Optional[str],
    ) -> None:
        bird_cap, accounted, reserved, available = self._bird_balance(
            flock_id, placement, status_report, exclude_request_id
        )
        if accounted + reserved + birds > bird_cap:
            raise _ToolError(
                "bird_balance_exceeded",
                f"Flock {flock_id} has bird_cap {bird_cap} and only {available} uncommitted live "
                f"birds (accounted_head {accounted}, reserved_head {reserved}); releasing {birds} "
                f"more would exceed the flock bird balance.",
                "bird_count",
            )

    def _release_basis(self, flock_id: str, catch_date: date):
        status_report = self._current_status_report(flock_id)
        feed_report = self._current_feed_report(flock_id)
        reasons: List[str] = []
        if status_report is None:
            reasons.append("NO_CURRENT_STATUS_REPORT")
        elif status_report.readiness not in ("ON_TARGET", "READY"):
            reasons.append("STATUS_NOT_READY")
        if feed_report is None:
            reasons.append("NO_CURRENT_FEED_REPORT")
        elif feed_report.latest_withdrawal_clear_date is not None:
            clear = _parse_date(feed_report.latest_withdrawal_clear_date, "latest_withdrawal_clear_date")
            if clear > catch_date:
                reasons.append("WITHDRAWAL_NOT_CLEARED")
        return status_report, feed_report, reasons

    def _settlement_basis(self, flock_id: str, settlement_date: Optional[date], adjustment: float):
        flock = self.config.flocks[flock_id]
        reasons: List[str] = []
        placement = self._current_placement(flock)
        if placement is None:
            reasons.append("NO_CURRENT_PLACEMENT")
        result = self._current_result(flock_id)
        if result is None:
            reasons.append("NO_CURRENT_RESULT")
        feed_report = None
        if result is not None:
            feed_report = self._feed_report_through(flock_id, result.processing_date)
            if feed_report is None:
                reasons.append("NO_FEED_REPORT_THROUGH_HARVEST")
        base_row = self._ref("grower_base_rates", flock.grower_id)
        base_rate = base_row.attributes.base_rate_usd_per_live_lb if base_row is not None else None
        if base_rate is None:
            reasons.append("NO_BASE_RATE")
        if result is not None and settlement_date is not None:
            if settlement_date < _parse_date(result.processing_date, "processing_date"):
                reasons.append("SETTLEMENT_BEFORE_PROCESSING")
        computed = {
            "placement_id": placement.placement_id if placement else None,
            "placement_version": placement.placement_version if placement else None,
            "result_id": result.result_id if result else None,
            "result_version": result.result_version if result else None,
            "feed_report_id": feed_report.report_id if feed_report else None,
            "feed_report_version": feed_report.report_version if feed_report else None,
            "feed_tons": None,
            "feed_conversion_ratio": None,
            "base_rate_usd_per_live_lb": base_rate,
            "performance_adjustment_usd": adjustment,
            "base_amount_usd": None,
            "total_amount_usd": None,
        }
        if not reasons and result is not None:
            live_weight = result.live_weight_lb
            if live_weight <= 0:
                raise _ToolError(
                    "settlement_unavailable",
                    f"Processing result {result.result_id} v{result.result_version} has live_weight_lb "
                    f"{live_weight}; settlement needs a positive live weight.",
                    "flock_id",
                )
            feed_tons = feed_report.cumulative_tons_to_date
            base_amount = _round_half_up(_dec(base_rate) * _dec(live_weight), 2)
            total_amount = _round_half_up(base_amount + _dec(adjustment), 2)
            computed["feed_tons"] = feed_tons
            computed["feed_conversion_ratio"] = float(
                _round_half_up(_dec(feed_tons) * Decimal(2000) / _dec(live_weight), 3)
            )
            computed["base_amount_usd"] = float(base_amount)
            computed["total_amount_usd"] = float(total_amount)
        return placement, result, feed_report, base_rate, computed, reasons

    # -- placement ---------------------------------------------------------
    @tool
    def export_placement_order(
        self,
        action: Literal["ISSUE", "CORRECT", "WITHDRAW"],
        placement_id: str,
        flock_id: Optional[str] = None,
        grower_id: Optional[str] = None,
        house_ids: Optional[List[str]] = None,
        placement_date: Optional[str] = None,
        bird_count: Optional[int] = None,
        breed_code: Optional[str] = None,
        sex: Optional[Literal["MALE", "FEMALE", "MIXED"]] = None,
        hatch_date: Optional[str] = None,
        target_age_days: Optional[int] = None,
        target_live_weight_lb: Optional[float] = None,
        withdrawal_reason: Optional[str] = None,
    ) -> dict:
        """Issue, correct or withdraw a versioned chick placement to Willow Bend Farm.

        ISSUE writes placement v1 ISSUED against a new placement_id and creates the flock
        program (a flock whose current placement is WITHDRAWN may be re-placed). CORRECT and
        WITHDRAW append the next version and are accepted only before 00:00
        America/New_York on the current placement_date; WITHDRAWN is terminal with a
        non-empty reason. At or after that instant the placement is read-only and
        discrepancies belong in the grower's weekly status report.

        Args:
            action: ISSUE, CORRECT or WITHDRAW.
            placement_id: Business placement identifier; new on ISSUE, existing later.
            flock_id: Flock identifier, e.g. FLK-2026-0158; required on ISSUE, ignored after.
            grower_id: Grower code from the growers catalog (GROWER-0142); required on ISSUE.
            house_ids: Non-empty list of houses owned by grower_id; required on ISSUE,
                optional on CORRECT (omitted copies the current houses).
            placement_date: Chick delivery date as YYYY-MM-DD in America/New_York.
            bird_count: Chicks placed, integer head.
            breed_code: Breed code from the breeds catalog, e.g. ROSS-708.
            sex: MALE, FEMALE or MIXED.
            hatch_date: Hatch date as YYYY-MM-DD, on or before placement_date.
            target_age_days: Marketing target age in days from placement_date.
            target_live_weight_lb: Marketing target live weight in decimal lb.
            withdrawal_reason: Non-empty reason, required on WITHDRAW only.

        Returns:
            The emitted placement_order wire object with its version, status and predecessor
            pointer; placement_id and flock_id feed feed orders, releases and settlement.
        """
        try:
            _reject_non_finite(target_live_weight_lb, "target_live_weight_lb")
            return self._export_placement(
                action,
                placement_id,
                flock_id,
                grower_id,
                house_ids,
                placement_date,
                bird_count,
                breed_code,
                sex,
                hatch_date,
                target_age_days,
                target_live_weight_lb,
                withdrawal_reason,
            )
        except _ToolError as exc:
            return exc.envelope()
        except (ArithmeticError, TypeError, ValueError) as exc:
            return _ToolError(
                "invalid_argument",
                f"The supplied placement values are not acceptable: {exc}.",
                "target_live_weight_lb",
            ).envelope()

    def _export_placement(
        self,
        action,
        placement_id,
        flock_id,
        grower_id,
        house_ids,
        placement_date,
        bird_count,
        breed_code,
        sex,
        hatch_date,
        target_age_days,
        target_live_weight_lb,
        withdrawal_reason,
    ):
        if action not in ("ISSUE", "CORRECT", "WITHDRAW"):
            raise _ToolError("invalid_argument", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
        placement_id = _need_str(placement_id, "placement_id")
        versions = self.config.placement_orders.get(placement_id)

        if action == "ISSUE":
            if versions:
                raise _ToolError(
                    "placement_exists",
                    f"Placement {placement_id} already exists; use CORRECT or WITHDRAW for later "
                    f"versions.",
                    "placement_id",
                )
            flock_key = _need_str(flock_id, "flock_id")
            grower_key = _need_str(grower_id, "grower_id")
            if self._ref("growers", grower_key) is None:
                raise _ToolError(
                    "unknown_grower",
                    f"Grower {grower_key} is not in the local growers catalog.",
                    "grower_id",
                )
            houses = self._validate_houses(house_ids, grower_key)
            breed = _need_str(breed_code, "breed_code")
            if self._ref("breeds", breed) is None:
                raise _ToolError(
                    "unknown_breed", f"Breed {breed} is not in the local breeds catalog.", "breed_code"
                )
            if sex not in ("MALE", "FEMALE", "MIXED"):
                raise _ToolError("invalid_argument", "sex must be MALE, FEMALE or MIXED.", "sex")
            placed = _parse_date(placement_date, "placement_date")
            hatched = _parse_date(hatch_date, "hatch_date")
            if hatched > placed:
                raise _ToolError(
                    "invalid_dates",
                    f"hatch_date {hatched.isoformat()} must be on or before placement_date "
                    f"{placed.isoformat()}.",
                    "hatch_date",
                )
            bird_total = _need_int(bird_count, "bird_count", minimum=1)
            age = _need_int(target_age_days, "target_age_days", minimum=1)
            weight = _need_number(target_live_weight_lb, "target_live_weight_lb", minimum=0.0001)

            existing_flock = self.config.flocks.get(flock_key)
            if existing_flock is not None:
                if existing_flock.grower_id != grower_key:
                    raise _ToolError(
                        "flock_grower_mismatch",
                        f"Flock {flock_key} belongs to grower {existing_flock.grower_id}, not "
                        f"{grower_key}.",
                        "grower_id",
                    )
                current = _current_row(
                    self.config.placement_orders.get(existing_flock.current_placement_id) or [],
                    "placement_version",
                    "status",
                )
                if current is not None and current.status != "WITHDRAWN":
                    raise _ToolError(
                        "flock_already_placed",
                        f"Flock {flock_key} already has current placement {current.placement_id} "
                        f"v{current.placement_version} with status {current.status}; only a WITHDRAWN "
                        f"placement can be replaced.",
                        "flock_id",
                    )

            record = PlacementOrder(
                placement_id=placement_id,
                placement_version=1,
                status="ISSUED",
                supersedes_version=None,
                withdrawal_reason=None,
                flock_id=flock_key,
                grower_id=grower_key,
                house_ids=houses,
                placement_date=placed.isoformat(),
                bird_count=bird_total,
                breed_code=breed,
                sex=sex,
                hatch_date=hatched.isoformat(),
                target_age_days=age,
                target_live_weight_lb=weight,
                issued_at=self.config.current_time,
            )
            flock = FlockProgram(
                flock_id=flock_key,
                complex_code=COMPLEX_CODE,
                grower_id=grower_key,
                house_ids=houses,
                breed_code=breed,
                sex=sex,
                hatch_date=hatched.isoformat(),
                placement_date=placed.isoformat(),
                target_age_days=age,
                target_live_weight_lb=weight,
                current_placement_id=placement_id,
                current_placement_version=1,
            )
            self.config.placement_orders[placement_id] = [record]
            self.config.flocks[flock_key] = flock
            return record.model_dump()

        if not versions:
            raise _ToolError(
                "placement_not_found",
                f"No placement {placement_id} exists; use ISSUE for version 1.",
                "placement_id",
            )
        current = _current_row(versions, "placement_version", "status")
        if current.status == "WITHDRAWN":
            raise _ToolError(
                "placement_withdrawn",
                f"Placement {placement_id} v{current.placement_version} is WITHDRAWN and terminal; "
                f"issue a new placement_id instead.",
                "placement_id",
            )
        current_date = _parse_date(current.placement_date, "placement_date")
        if self._local_today() >= current_date:
            raise _ToolError(
                "placement_read_only",
                f"Placement is read-only after its placement date in America/New_York; "
                f"{current.placement_date} has begun, so record discrepancies in the grower's status "
                f"report.",
                "action",
            )

        predecessor_version = max(row.placement_version for row in versions)
        houses = list(current.house_ids)
        if house_ids is not None:
            houses = self._validate_houses(house_ids, current.grower_id)
        breed = current.breed_code
        if breed_code is not None:
            breed = _need_str(breed_code, "breed_code")
            if self._ref("breeds", breed) is None:
                raise _ToolError(
                    "unknown_breed", f"Breed {breed} is not in the local breeds catalog.", "breed_code"
                )
        new_sex = current.sex if sex is None else sex
        if new_sex not in ("MALE", "FEMALE", "MIXED"):
            raise _ToolError("invalid_argument", "sex must be MALE, FEMALE or MIXED.", "sex")
        placed = current_date if placement_date is None else _parse_date(placement_date, "placement_date")
        hatched = (
            _parse_date(current.hatch_date, "hatch_date")
            if hatch_date is None
            else _parse_date(hatch_date, "hatch_date")
        )
        if hatched > placed:
            raise _ToolError(
                "invalid_dates",
                f"hatch_date {hatched.isoformat()} must be on or before placement_date "
                f"{placed.isoformat()}.",
                "hatch_date",
            )
        bird_total = current.bird_count if bird_count is None else _need_int(bird_count, "bird_count", minimum=1)
        age = (
            current.target_age_days
            if target_age_days is None
            else _need_int(target_age_days, "target_age_days", minimum=1)
        )
        weight = (
            current.target_live_weight_lb
            if target_live_weight_lb is None
            else _need_number(target_live_weight_lb, "target_live_weight_lb", minimum=0.0001)
        )

        if action == "WITHDRAW":
            reason = _need_str(withdrawal_reason, "withdrawal_reason")
            status = "WITHDRAWN"
        else:
            reason = None
            status = "CORRECTED"

        record = PlacementOrder(
            placement_id=placement_id,
            placement_version=predecessor_version + 1,
            status=status,
            supersedes_version=predecessor_version,
            withdrawal_reason=reason,
            flock_id=current.flock_id,
            grower_id=current.grower_id,
            house_ids=houses,
            placement_date=placed.isoformat(),
            bird_count=bird_total,
            breed_code=breed,
            sex=new_sex,
            hatch_date=hatched.isoformat(),
            target_age_days=age,
            target_live_weight_lb=weight,
            issued_at=self.config.current_time,
        )
        flock = self.config.flocks.get(record.flock_id)
        updated_flock = None
        if flock is not None and flock.current_placement_id == placement_id:
            updated_flock = FlockProgram(
                flock_id=flock.flock_id,
                complex_code=flock.complex_code,
                grower_id=flock.grower_id,
                house_ids=houses,
                breed_code=breed,
                sex=new_sex,
                hatch_date=hatched.isoformat(),
                placement_date=placed.isoformat(),
                target_age_days=age,
                target_live_weight_lb=weight,
                current_placement_id=placement_id,
                current_placement_version=record.placement_version,
            )
        versions.append(record)
        if updated_flock is not None:
            self.config.flocks[updated_flock.flock_id] = updated_flock
        return record.model_dump()

    # -- feed orders -------------------------------------------------------
    @tool
    def export_feed_order(
        self,
        action: Literal["ISSUE", "CORRECT", "CANCEL"],
        order_id: str,
        flock_id: Optional[str] = None,
        ration_code: Optional[str] = None,
        quantity_tons: Optional[float] = None,
        delivery_window_start: Optional[str] = None,
        delivery_window_end: Optional[str] = None,
        medication_code: Optional[str] = None,
        withdrawal_days: Optional[int] = None,
        delivery_instruction: Optional[str] = None,
    ) -> dict:
        """Issue, correct or cancel a versioned ration order to Broad Creek Feed Mill.

        ISSUE writes order v1 ISSUED for a new order_id; the grower is derived from the
        flock's current non-WITHDRAWN placement. medication_code null (or omitted) means
        non-medicated feed and forces withdrawal_days 0; a known medication must carry its
        catalog label withdrawal days. CORRECT and CANCEL append the next version and are
        refused at or after 00:00 America/New_York on the current delivery_window_start;
        CANCELLED is terminal.

        Args:
            action: ISSUE, CORRECT or CANCEL.
            order_id: Business feed order identifier; new on ISSUE, existing later.
            flock_id: Flock receiving the ration; required on ISSUE, ignored after.
            ration_code: STARTER-2, GROWER-1, GROWER-2-MED or FINISHER-1.
            quantity_tons: Ordered quantity in decimal US short tons, greater than zero.
            delivery_window_start: Inclusive start date as YYYY-MM-DD, America/New_York.
            delivery_window_end: Inclusive end date as YYYY-MM-DD, not before the start.
            medication_code: Medication catalog code, or null for non-medicated feed.
            withdrawal_days: Label withdrawal days; 0 when medication_code is null.
            delivery_instruction: Free-text mill instruction; omitted means empty on ISSUE and
                copies the current instruction on CORRECT.

        Returns:
            The emitted feed_order wire object with version, status and predecessor pointer;
            order_id and order_version identify the dispatch the mill will cite on its tickets.
        """
        try:
            _reject_non_finite(quantity_tons, "quantity_tons")
            _reject_non_finite(withdrawal_days, "withdrawal_days")
            return self._export_feed_order(
                action,
                order_id,
                flock_id,
                ration_code,
                quantity_tons,
                delivery_window_start,
                delivery_window_end,
                medication_code,
                withdrawal_days,
                delivery_instruction,
            )
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError(
                "invalid_argument",
                "The supplied feed order values are not acceptable: "
                + "; ".join(error.get("msg", "invalid value") for error in exc.errors())
                + ".",
                "quantity_tons",
            ).envelope()
        except (ArithmeticError, TypeError, ValueError) as exc:
            return _ToolError(
                "invalid_argument",
                f"The supplied feed order values are not acceptable: {exc}.",
                "quantity_tons",
            ).envelope()

    def _export_feed_order(
        self,
        action,
        order_id,
        flock_id,
        ration_code,
        quantity_tons,
        delivery_window_start,
        delivery_window_end,
        medication_code,
        withdrawal_days,
        delivery_instruction,
    ):
        if action not in ("ISSUE", "CORRECT", "CANCEL"):
            raise _ToolError("invalid_argument", "action must be ISSUE, CORRECT or CANCEL.", "action")
        order_id = _need_str(order_id, "order_id")
        versions = self.config.feed_orders.get(order_id)

        if action == "ISSUE":
            if versions:
                raise _ToolError(
                    "order_exists",
                    f"Feed order {order_id} already exists; use CORRECT or CANCEL for later versions.",
                    "order_id",
                )
            flock_key = _need_str(flock_id, "flock_id")
            flock = self.config.flocks.get(flock_key)
            if flock is None:
                raise _ToolError(
                    "flock_not_found",
                    f"No flock program exists for {flock_key}; issue the placement first.",
                    "flock_id",
                )
            if self._current_placement(flock) is None:
                raise _ToolError(
                    "flock_not_placed",
                    f"Flock {flock_key} has no current non-WITHDRAWN placement; a ration order needs a "
                    f"live placement.",
                    "flock_id",
                )
            ration = _need_str(ration_code, "ration_code")
            if self._ref("rations", ration) is None:
                raise _ToolError(
                    "unknown_ration",
                    f"Ration {ration} is not in the local rations catalog.",
                    "ration_code",
                )
            tons = _need_number(quantity_tons, "quantity_tons", minimum=0.0001)
            start, end = self._validate_window(delivery_window_start, delivery_window_end)
            med_code, days = self._validate_medication(medication_code, withdrawal_days)
            instruction = "" if delivery_instruction is None else _need_text(
                delivery_instruction, "delivery_instruction"
            )
            record = FeedOrder(
                order_id=order_id,
                order_version=1,
                status="ISSUED",
                supersedes_version=None,
                flock_id=flock_key,
                grower_id=flock.grower_id,
                ration_code=ration,
                quantity_tons=tons,
                delivery_window_start=start.isoformat(),
                delivery_window_end=end.isoformat(),
                medication_code=med_code,
                withdrawal_days=days,
                delivery_instruction=instruction,
                issued_at=self.config.current_time,
            )
            _guard_finite([("quantity_tons", record.quantity_tons)])
            self.config.feed_orders[order_id] = [record]
            return record.model_dump()

        if not versions:
            raise _ToolError(
                "order_not_found", f"No feed order {order_id} exists; use ISSUE first.", "order_id"
            )
        current = _current_row(versions, "order_version", "status", ("CANCELLED",))
        if max(row.order_version for row in versions) != (
            current.order_version if current is not None else -1
        ):
            top = max(versions, key=lambda row: row.order_version)
            raise _ToolError(
                "order_cancelled",
                f"Feed order {order_id} v{top.order_version} is CANCELLED and terminal; issue a new "
                f"order_id instead.",
                "order_id",
            )
        start_date = _parse_date(current.delivery_window_start, "delivery_window_start")
        if self._local_today() >= start_date:
            raise _ToolError(
                "feed_order_cutoff",
                f"Feed order correction or cancellation is closed at 00:00 America/New_York on "
                f"delivery_window_start {current.delivery_window_start}.",
                "action",
            )

        predecessor_version = max(row.order_version for row in versions)
        if action == "CANCEL":
            record = FeedOrder(
                order_id=order_id,
                order_version=predecessor_version + 1,
                status="CANCELLED",
                supersedes_version=predecessor_version,
                flock_id=current.flock_id,
                grower_id=current.grower_id,
                ration_code=current.ration_code,
                quantity_tons=current.quantity_tons,
                delivery_window_start=current.delivery_window_start,
                delivery_window_end=current.delivery_window_end,
                medication_code=current.medication_code,
                withdrawal_days=current.withdrawal_days,
                delivery_instruction=current.delivery_instruction,
                issued_at=self.config.current_time,
            )
            versions.append(record)
            return record.model_dump()

        ration = current.ration_code
        if ration_code is not None:
            ration = _need_str(ration_code, "ration_code")
            if self._ref("rations", ration) is None:
                raise _ToolError(
                    "unknown_ration",
                    f"Ration {ration} is not in the local rations catalog.",
                    "ration_code",
                )
        tons = (
            current.quantity_tons
            if quantity_tons is None
            else _need_number(quantity_tons, "quantity_tons", minimum=0.0001)
        )
        start_text = current.delivery_window_start if delivery_window_start is None else delivery_window_start
        end_text = current.delivery_window_end if delivery_window_end is None else delivery_window_end
        start, end = self._validate_window(start_text, end_text)
        med_code = current.medication_code if medication_code is None else medication_code
        days_input = current.withdrawal_days if withdrawal_days is None else withdrawal_days
        med_code, days = self._validate_medication(med_code, days_input)
        instruction = (
            current.delivery_instruction
            if delivery_instruction is None
            else _need_text(delivery_instruction, "delivery_instruction")
        )
        record = FeedOrder(
            order_id=order_id,
            order_version=predecessor_version + 1,
            status="CORRECTED",
            supersedes_version=predecessor_version,
            flock_id=current.flock_id,
            grower_id=current.grower_id,
            ration_code=ration,
            quantity_tons=tons,
            delivery_window_start=start.isoformat(),
            delivery_window_end=end.isoformat(),
            medication_code=med_code,
            withdrawal_days=days,
            delivery_instruction=instruction,
            issued_at=self.config.current_time,
        )
        _guard_finite([("quantity_tons", record.quantity_tons)])
        versions.append(record)
        return record.model_dump()

    # -- inbound: feed delivery report -------------------------------------
    @tool
    def import_feed_delivery_report(
        self,
        report_id: str,
        report_version: int,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
        flock_id: str,
        grower_id: str,
        week_ending_date: str,
        delivery_count: int,
        week_tons: float,
        cumulative_tons_to_date: float,
        latest_medication_code: Optional[str],
        latest_withdrawal_clear_date: Optional[str],
        issued_at: DateTimeStr,
    ) -> dict:
        """Receive the mill's weekly feed-delivery report verbatim.

        Each non-duplicate version is stored unchanged and currentness is the highest
        non-VOID version; corrections cite the immediate predecessor and preserve
        week_ending_date, and a VOID series is never resurrected. latest_medication_code and
        latest_withdrawal_clear_date are both null when no medicated feed has been delivered.
        An issued_at later than the console's current_time is refused, because evidence cannot
        be received before it is effective. An exact duplicate of an existing report_id and
        report_version is refused with no write.

        Args:
            report_id: Mill report identifier, e.g. FDR-2026-0142-06.
            report_version: Version number, starting at 1.
            status: FINAL, CORRECTED or VOID.
            supersedes_version: Immediate predecessor version, or null on version 1.
            flock_id: Flock the weekly evidence covers.
            grower_id: Grower the mill delivered to.
            week_ending_date: Week-ending date as YYYY-MM-DD in America/New_York.
            delivery_count: Number of deliveries in the week.
            week_tons: Feed delivered in the week in decimal US short tons.
            cumulative_tons_to_date: Cumulative tons delivered to the flock to date.
            latest_medication_code: Medication code of the most recent medicated delivery, or
                null when none has been delivered.
            latest_withdrawal_clear_date: Delivery date plus label withdrawal days as
                YYYY-MM-DD, or null when none has been delivered.
            issued_at: Timezone-aware ISO 8601 instant the mill issued the report.

        Returns:
            {record, is_current}: the stored wire object with every received value and null,
            plus whether it is the current non-VOID version of that report_id.
        """
        try:
            return self._import_feed_delivery_report(
                report_id,
                report_version,
                status,
                supersedes_version,
                flock_id,
                grower_id,
                week_ending_date,
                delivery_count,
                week_tons,
                cumulative_tons_to_date,
                latest_medication_code,
                latest_withdrawal_clear_date,
                issued_at,
            )
        except _ToolError as exc:
            return exc.envelope()

    def _import_feed_delivery_report(
        self,
        report_id,
        report_version,
        status,
        supersedes_version,
        flock_id,
        grower_id,
        week_ending_date,
        delivery_count,
        week_tons,
        cumulative_tons_to_date,
        latest_medication_code,
        latest_withdrawal_clear_date,
        issued_at,
    ):
        report_id = _need_str(report_id, "report_id")
        version = _need_int(report_version, "report_version", minimum=1)
        if status not in ("FINAL", "CORRECTED", "VOID"):
            raise _ToolError("invalid_argument", "status must be FINAL, CORRECTED or VOID.", "status")
        flock_key = _need_str(flock_id, "flock_id")
        grower_key = _need_str(grower_id, "grower_id")
        week_end = _parse_date(week_ending_date, "week_ending_date")
        count = _need_int(delivery_count, "delivery_count", minimum=0)
        week = _need_number(week_tons, "week_tons", minimum=0)
        cumulative = _need_number(cumulative_tons_to_date, "cumulative_tons_to_date", minimum=0)
        med = None if latest_medication_code is None else _need_str(
            latest_medication_code, "latest_medication_code"
        )
        clear = None
        if latest_withdrawal_clear_date is not None:
            clear = _parse_date(latest_withdrawal_clear_date, "latest_withdrawal_clear_date").isoformat()
        if (med is None) != (clear is None):
            raise _ToolError(
                "medication_pair_invalid",
                "latest_medication_code and latest_withdrawal_clear_date must both be null when no "
                "medicated feed has been delivered, and both populated otherwise.",
                "latest_withdrawal_clear_date",
            )
        issued_at = self._require_effective(issued_at, "issued_at")
        record = FeedDeliveryReport(
            report_id=report_id,
            report_version=version,
            status=status,
            supersedes_version=supersedes_version,
            flock_id=flock_key,
            grower_id=grower_key,
            week_ending_date=week_end.isoformat(),
            delivery_count=count,
            week_tons=week,
            cumulative_tons_to_date=cumulative,
            latest_medication_code=med,
            latest_withdrawal_clear_date=clear,
            issued_at=issued_at,
        )
        self._store_version(
            self.config.feed_delivery_reports,
            report_id,
            record,
            "feed delivery report",
            "report_version",
            ("week_ending_date",),
        )
        versions = self.config.feed_delivery_reports[report_id]
        current = _current_row(versions, "report_version", "status", ("VOID",))
        return {
            "record": record.model_dump(),
            "is_current": current is not None and current.report_version == version,
        }

    # -- inbound: flock status report --------------------------------------
    @tool
    def import_flock_status_report(
        self,
        report_id: str,
        report_version: int,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
        flock_id: str,
        grower_id: str,
        week_ending_date: str,
        age_days: int,
        placed_bird_count: int,
        mortality_to_date: int,
        live_bird_count: int,
        average_sample_weight_lb: float,
        feed_consumed_tons_to_date: float,
        feed_in_bin_tons: float,
        last_medicated_feed_date: Optional[str],
        litter_condition_code: Literal["DRY", "WET"],
        readiness: Literal["NOT_READY", "ON_TARGET", "READY"],
        projected_live_weight_lb: float,
        reported_at: DateTimeStr,
    ) -> dict:
        """Receive the grower's weekly flock-status report verbatim.

        Each non-duplicate version is stored unchanged and currentness is the highest
        non-VOID version; corrections cite the immediate predecessor and preserve
        week_ending_date. readiness is the grower's weight-and-health assessment only and
        never asserts feed-withdrawal clearance; last_medicated_feed_date is null before any
        medicated feed. live_bird_count must equal placed_bird_count minus mortality_to_date,
        and a reported_at later than current_time is refused as not-yet-effective evidence.
        An exact duplicate of an existing report_id and report_version is refused with no
        write.

        Args:
            report_id: Grower report identifier, e.g. FSR-2026-0142-06.
            report_version: Version number, starting at 1.
            status: FINAL, CORRECTED or VOID.
            supersedes_version: Immediate predecessor version, or null on version 1.
            flock_id: Flock the weekly status covers.
            grower_id: Grower reporting the status, e.g. GROWER-0142.
            week_ending_date: Week-ending date as YYYY-MM-DD in America/New_York.
            age_days: Flock age in days from placement_date.
            placed_bird_count: Chicks placed for the flock, integer head.
            mortality_to_date: Cumulative mortality, integer head.
            live_bird_count: Live birds remaining, integer head.
            average_sample_weight_lb: Average sample weight in decimal lb.
            feed_consumed_tons_to_date: Feed consumed to date in decimal US short tons.
            feed_in_bin_tons: Feed remaining in bins in decimal US short tons.
            last_medicated_feed_date: Date of the last medicated feed as YYYY-MM-DD, or null.
            litter_condition_code: DRY or WET.
            readiness: NOT_READY, ON_TARGET or READY.
            projected_live_weight_lb: Projected live weight per bird in decimal lb.
            reported_at: Timezone-aware ISO 8601 instant the grower reported.

        Returns:
            {record, is_current}: the stored wire object with every received value and null,
            plus whether it is the current non-VOID version of that report_id.
        """
        try:
            return self._import_flock_status_report(
                report_id,
                report_version,
                status,
                supersedes_version,
                flock_id,
                grower_id,
                week_ending_date,
                age_days,
                placed_bird_count,
                mortality_to_date,
                live_bird_count,
                average_sample_weight_lb,
                feed_consumed_tons_to_date,
                feed_in_bin_tons,
                last_medicated_feed_date,
                litter_condition_code,
                readiness,
                projected_live_weight_lb,
                reported_at,
            )
        except _ToolError as exc:
            return exc.envelope()

    def _import_flock_status_report(
        self,
        report_id,
        report_version,
        status,
        supersedes_version,
        flock_id,
        grower_id,
        week_ending_date,
        age_days,
        placed_bird_count,
        mortality_to_date,
        live_bird_count,
        average_sample_weight_lb,
        feed_consumed_tons_to_date,
        feed_in_bin_tons,
        last_medicated_feed_date,
        litter_condition_code,
        readiness,
        projected_live_weight_lb,
        reported_at,
    ):
        report_id = _need_str(report_id, "report_id")
        version = _need_int(report_version, "report_version", minimum=1)
        if status not in ("FINAL", "CORRECTED", "VOID"):
            raise _ToolError("invalid_argument", "status must be FINAL, CORRECTED or VOID.", "status")
        if readiness not in ("NOT_READY", "ON_TARGET", "READY"):
            raise _ToolError(
                "invalid_argument", "readiness must be NOT_READY, ON_TARGET or READY.", "readiness"
            )
        if litter_condition_code not in ("DRY", "WET"):
            raise _ToolError(
                "invalid_argument", "litter_condition_code must be DRY or WET.", "litter_condition_code"
            )
        flock_key = _need_str(flock_id, "flock_id")
        grower_key = _need_str(grower_id, "grower_id")
        week_end = _parse_date(week_ending_date, "week_ending_date")
        med_date = None
        if last_medicated_feed_date is not None:
            med_date = _parse_date(last_medicated_feed_date, "last_medicated_feed_date").isoformat()
        reported_at = self._require_effective(reported_at, "reported_at")
        placed = _need_int(placed_bird_count, "placed_bird_count", minimum=0)
        mortality = _need_int(mortality_to_date, "mortality_to_date", minimum=0)
        live = _need_int(live_bird_count, "live_bird_count", minimum=0)
        if live != placed - mortality:
            raise _ToolError(
                "live_count_mismatch",
                f"live_bird_count {live} must equal placed_bird_count {placed} minus "
                f"mortality_to_date {mortality} = {placed - mortality}.",
                "live_bird_count",
            )
        record = FlockStatusReport(
            report_id=report_id,
            report_version=version,
            status=status,
            supersedes_version=supersedes_version,
            flock_id=flock_key,
            grower_id=grower_key,
            week_ending_date=week_end.isoformat(),
            age_days=_need_int(age_days, "age_days", minimum=0),
            placed_bird_count=placed,
            mortality_to_date=mortality,
            live_bird_count=live,
            average_sample_weight_lb=_need_number(
                average_sample_weight_lb, "average_sample_weight_lb", minimum=0
            ),
            feed_consumed_tons_to_date=_need_number(
                feed_consumed_tons_to_date, "feed_consumed_tons_to_date", minimum=0
            ),
            feed_in_bin_tons=_need_number(feed_in_bin_tons, "feed_in_bin_tons", minimum=0),
            last_medicated_feed_date=med_date,
            litter_condition_code=litter_condition_code,
            readiness=readiness,
            projected_live_weight_lb=_need_number(
                projected_live_weight_lb, "projected_live_weight_lb", minimum=0
            ),
            reported_at=reported_at,
        )
        self._store_version(
            self.config.flock_status_reports,
            report_id,
            record,
            "flock status report",
            "report_version",
            ("week_ending_date",),
        )
        versions = self.config.flock_status_reports[report_id]
        current = _current_row(versions, "report_version", "status", ("VOID",))
        return {
            "record": record.model_dump(),
            "is_current": current is not None and current.report_version == version,
        }

    # -- shared inbound storage -------------------------------------------
    def _store_version(self, collection, key, record, label, version_field, fixed_fields):
        """Validate one received version against the stored chain, then append it.

        All checks run against the existing stored versions before anything is written, so a
        refused import leaves the complete state unchanged, including no empty collection
        entry for the incoming business identifier.
        """
        versions = collection.get(key) or []
        version = getattr(record, version_field)
        existing = next((row for row in versions if getattr(row, version_field) == version), None)
        if existing is not None:
            if existing.model_dump() == record.model_dump():
                raise _ToolError(
                    "duplicate_import",
                    f"An identical {label} version already exists; no write was made.",
                    version_field,
                )
            raise _ToolError(
                "conflicting_import",
                f"{label} {getattr(record, version_field)} version {version} is already stored with "
                f"different values; a producer must use a new version number.",
                version_field,
            )
        voided = [row for row in versions if getattr(row, "status") == "VOID"]
        if voided:
            raise _ToolError(
                "series_void",
                f"{label} version {min(getattr(row, version_field) for row in voided)} is VOID and "
                f"terminal; the producer must issue a new record identifier instead of version {version}.",
                version_field,
            )
        if version == 1:
            if record.supersedes_version is not None:
                raise _ToolError(
                    "invalid_version_chain",
                    f"Version 1 must have supersedes_version null, not {record.supersedes_version}.",
                    "supersedes_version",
                )
        else:
            if record.supersedes_version != version - 1:
                raise _ToolError(
                    "invalid_version_chain",
                    f"Version {version} must name supersedes_version {version - 1}, not "
                    f"{record.supersedes_version}.",
                    "supersedes_version",
                )
            predecessor = next(
                (row for row in versions if getattr(row, version_field) == version - 1), None
            )
            if predecessor is not None:
                for field in fixed_fields:
                    if not _same_fixed_value(getattr(record, field), getattr(predecessor, field)):
                        raise _ToolError(
                            "fixed_field_changed",
                            f"Version {version} changes {field} from "
                            f"{getattr(predecessor, field)!r} to {getattr(record, field)!r}; a "
                            f"correction must preserve {field}.",
                            field,
                        )
        if key not in collection:
            collection[key] = versions
        versions.append(record)

    # -- live haul ---------------------------------------------------------
    @tool
    def preview_live_haul(
        self,
        flock_id: str,
        requested_catch_date: str,
        bird_count: Optional[int] = None,
    ) -> dict:
        """Check whether a live-haul release for a flock would pass the release gate.

        Read-only. Uses the flock's current non-VOID flock status report (greatest
        week_ending_date, then reported_at, then receipt order) and its current non-VOID feed
        delivery report (greatest week_ending_date, then issued_at, then receipt order).
        Eligible only when that status report is ON_TARGET or READY, the feed report's
        latest_withdrawal_clear_date is null or on or before requested_catch_date, and the
        flock bird balance covers the proposed head count. bird_cap is the status report's
        live_bird_count, or the placement bird_count minus DOA when no status report exists;
        accounted_head is the greater of confirmed birds_loaded and processed birds;
        reserved_head is OPEN live-haul head not yet covered by a current confirmation. Nothing
        is created or changed.

        Args:
            flock_id: Flock to evaluate, e.g. FLK-2026-0142.
            requested_catch_date: Proposed catch date as YYYY-MM-DD in America/New_York.
            bird_count: Optional proposed release head count; when supplied it is included in
                the bird-balance check.

        Returns:
            {flock_id, requested_catch_date, bird_count, eligible, basis_status_report_id,
            basis_status_report_version, basis_feed_report_id, basis_feed_report_version,
            withdrawal_clear_date, bird_cap, accounted_head, reserved_head,
            available_bird_count, blocking_reasons}; the same catch date feeds
            export_live_haul_request.
        """
        try:
            flock_key = _need_str(flock_id, "flock_id")
            flock = self.config.flocks.get(flock_key)
            if flock is None:
                raise _ToolError(
                    "flock_not_found",
                    f"No flock program exists for the supplied flock_id {flock_key}.",
                    "flock_id",
                )
            catch = _parse_date(requested_catch_date, "requested_catch_date")
            proposed = None
            if bird_count is not None:
                proposed = _need_int(bird_count, "bird_count", minimum=0)
            status_report, feed_report, reasons = self._release_basis(flock_key, catch)
            placement = self._current_placement(flock)
            bird_cap = accounted = reserved = available = None
            if placement is None:
                if "NO_CURRENT_PLACEMENT" not in reasons:
                    reasons.append("NO_CURRENT_PLACEMENT")
            else:
                bird_cap, accounted, reserved, available = self._bird_balance(
                    flock_key, placement, status_report
                )
                if accounted + reserved + (proposed or 0) > bird_cap:
                    reasons.append("BIRD_BALANCE_EXCEEDED")
            return {
                "flock_id": flock_key,
                "requested_catch_date": catch.isoformat(),
                "bird_count": proposed,
                "eligible": not reasons,
                "basis_status_report_id": status_report.report_id if status_report else None,
                "basis_status_report_version": status_report.report_version if status_report else None,
                "basis_feed_report_id": feed_report.report_id if feed_report else None,
                "basis_feed_report_version": feed_report.report_version if feed_report else None,
                "withdrawal_clear_date": feed_report.latest_withdrawal_clear_date if feed_report else None,
                "bird_cap": bird_cap,
                "accounted_head": accounted,
                "reserved_head": reserved,
                "available_bird_count": available,
                "blocking_reasons": reasons,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def export_live_haul_request(
        self,
        action: Literal["ISSUE", "CORRECT", "CANCEL"],
        request_id: str,
        flock_id: Optional[str] = None,
        house_ids: Optional[List[str]] = None,
        plant_establishment: Optional[str] = None,
        requested_catch_date: Optional[str] = None,
        catch_window_start: Optional[DateTimeStr] = None,
        catch_window_end: Optional[DateTimeStr] = None,
        bird_count: Optional[int] = None,
        projected_live_weight_lb: Optional[float] = None,
        trailer_type: Optional[str] = None,
    ) -> dict:
        """Issue, correct or cancel a versioned live-haul release to Delmarva Live Haul.

        ISSUE writes request v1 OPEN and is refused unless the flock's current non-VOID
        status report is ON_TARGET or READY and its current non-VOID feed report shows
        latest_withdrawal_clear_date null or on or before requested_catch_date; that clear
        date is copied onto the wire and both basis report IDs and versions are pinned. It is
        also refused when the proposed head would exceed the flock bird balance (bird cap less
        already accounted and reserved birds).
        CORRECT appends the next OPEN version, re-evaluating the gate against current
        evidence; CANCEL appends a terminal CANCELLED version. Both are refused once any
        delivery confirmation naming request_id has been imported, whether or not it was
        later voided.

        Args:
            action: ISSUE, CORRECT or CANCEL.
            request_id: Business release identifier, e.g. LH-2026-0142; new on ISSUE.
            flock_id: Flock to release; required on ISSUE, ignored after.
            house_ids: Non-empty subset of the current placement's houses.
            plant_establishment: Receiving plant code from the plants catalog, e.g. P-0142.
            requested_catch_date: Catch date as YYYY-MM-DD in America/New_York.
            catch_window_start: Catch window start as a timezone-aware ISO 8601 instant.
            catch_window_end: Catch window end instant, after the start and on the same
                America/New_York date as requested_catch_date.
            bird_count: Birds requested for release, integer head.
            projected_live_weight_lb: Projected total live weight in decimal lb.
            trailer_type: Trailer type from the trailer_types catalog, e.g. LIVE_HAUL_MODULE.

        Returns:
            The emitted live_haul_request wire object with status, pinned basis report IDs and
            versions, copied withdrawal_clear_date and every catch instruction value.
        """
        try:
            _reject_non_finite(projected_live_weight_lb, "projected_live_weight_lb")
            _reject_non_finite(bird_count, "bird_count")
            return self._export_live_haul(
                action,
                request_id,
                flock_id,
                house_ids,
                plant_establishment,
                requested_catch_date,
                catch_window_start,
                catch_window_end,
                bird_count,
                projected_live_weight_lb,
                trailer_type,
            )
        except _ToolError as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _ToolError(
                "invalid_argument",
                "The supplied live-haul values are not acceptable: "
                + "; ".join(error.get("msg", "invalid value") for error in exc.errors())
                + ".",
                "projected_live_weight_lb",
            ).envelope()
        except (ArithmeticError, TypeError, ValueError) as exc:
            return _ToolError(
                "invalid_argument",
                f"The supplied live-haul values are not acceptable: {exc}.",
                "projected_live_weight_lb",
            ).envelope()

    def _export_live_haul(
        self,
        action,
        request_id,
        flock_id,
        house_ids,
        plant_establishment,
        requested_catch_date,
        catch_window_start,
        catch_window_end,
        bird_count,
        projected_live_weight_lb,
        trailer_type,
    ):
        if action not in ("ISSUE", "CORRECT", "CANCEL"):
            raise _ToolError("invalid_argument", "action must be ISSUE, CORRECT or CANCEL.", "action")
        request_id = _need_str(request_id, "request_id")
        versions = self.config.live_haul_requests.get(request_id)

        if action == "ISSUE":
            if versions:
                raise _ToolError(
                    "request_exists",
                    f"Live-haul request {request_id} already exists; use CORRECT or CANCEL.",
                    "request_id",
                )
            flock_key = _need_str(flock_id, "flock_id")
            flock = self.config.flocks.get(flock_key)
            if flock is None:
                raise _ToolError(
                    "flock_not_found",
                    f"No flock program exists for {flock_key}; issue the placement first.",
                    "flock_id",
                )
            placement = self._current_placement(flock)
            if placement is None:
                raise _ToolError(
                    "flock_not_placed",
                    f"Flock {flock_key} has no current non-WITHDRAWN placement; a release needs a live "
                    f"placement.",
                    "flock_id",
                )
            houses = self._release_houses(house_ids, placement)
            establishment = _need_str(plant_establishment, "plant_establishment")
            if self._ref("plants", establishment) is None:
                raise _ToolError(
                    "unknown_establishment",
                    f"Establishment {establishment} is not in the local plants catalog.",
                    "plant_establishment",
                )
            catch = _parse_date(requested_catch_date, "requested_catch_date")
            self._validate_catch_window(catch_window_start, catch_window_end, catch)
            birds = _need_int(bird_count, "bird_count", minimum=1)
            weight = _need_number(projected_live_weight_lb, "projected_live_weight_lb", minimum=0.0001)
            trailer = _need_str(trailer_type, "trailer_type")
            if self._ref("trailer_types", trailer) is None:
                raise _ToolError(
                    "unknown_trailer_type",
                    f"Trailer type {trailer} is not in the local trailer_types catalog.",
                    "trailer_type",
                )
            status_report, feed_report, reasons = self._release_basis(flock_key, catch)
            if reasons:
                raise _ToolError(
                    "release_gate_failed",
                    "Live-haul release requires a current ON_TARGET or READY status report and feed "
                    "withdrawal clear on or before the catch date; blocked by "
                    + ", ".join(reasons)
                    + ".",
                    "requested_catch_date",
                )
            self._require_balance(flock_key, placement, status_report, birds, None)
            record = LiveHaulRequest(
                request_id=request_id,
                request_version=1,
                status="OPEN",
                supersedes_version=None,
                flock_id=flock_key,
                grower_id=flock.grower_id,
                house_ids=houses,
                plant_establishment=establishment,
                requested_catch_date=catch.isoformat(),
                catch_window_start=catch_window_start,
                catch_window_end=catch_window_end,
                bird_count=birds,
                projected_live_weight_lb=weight,
                withdrawal_clear_date=feed_report.latest_withdrawal_clear_date,
                basis_status_report_id=status_report.report_id,
                basis_status_report_version=status_report.report_version,
                basis_feed_report_id=feed_report.report_id,
                basis_feed_report_version=feed_report.report_version,
                trailer_type=trailer,
                issued_at=self.config.current_time,
            )
            _guard_finite([("projected_live_weight_lb", record.projected_live_weight_lb)])
            self.config.live_haul_requests[request_id] = [record]
            return record.model_dump()

        if not versions:
            raise _ToolError(
                "request_not_found",
                f"No live-haul request {request_id} exists; use ISSUE first.",
                "request_id",
            )
        if self._request_frozen(request_id):
            raise _ToolError(
                "request_frozen",
                f"A delivery confirmation naming {request_id} has been received; the request version "
                f"pinned there authorizes the haul and no further version is accepted.",
                "request_id",
            )
        current = _current_row(versions, "request_version", "status")
        if current.status == "CANCELLED":
            raise _ToolError(
                "request_cancelled",
                f"Live-haul request {request_id} v{current.request_version} is CANCELLED and terminal; "
                f"issue a new request_id instead.",
                "request_id",
            )
        predecessor_version = max(row.request_version for row in versions)

        if action == "CANCEL":
            record = LiveHaulRequest(
                request_id=request_id,
                request_version=predecessor_version + 1,
                status="CANCELLED",
                supersedes_version=predecessor_version,
                flock_id=current.flock_id,
                grower_id=current.grower_id,
                house_ids=list(current.house_ids),
                plant_establishment=current.plant_establishment,
                requested_catch_date=current.requested_catch_date,
                catch_window_start=current.catch_window_start,
                catch_window_end=current.catch_window_end,
                bird_count=current.bird_count,
                projected_live_weight_lb=current.projected_live_weight_lb,
                withdrawal_clear_date=current.withdrawal_clear_date,
                basis_status_report_id=current.basis_status_report_id,
                basis_status_report_version=current.basis_status_report_version,
                basis_feed_report_id=current.basis_feed_report_id,
                basis_feed_report_version=current.basis_feed_report_version,
                trailer_type=current.trailer_type,
                issued_at=self.config.current_time,
            )
            versions.append(record)
            return record.model_dump()

        flock = self.config.flocks.get(current.flock_id)
        if flock is None:
            raise _ToolError(
                "flock_not_found",
                f"Flock program {current.flock_id} is missing; the request cannot be corrected.",
                "flock_id",
            )
        placement = self._current_placement(flock)
        if placement is None:
            raise _ToolError(
                "flock_not_placed",
                f"Flock {flock.flock_id} has no current non-WITHDRAWN placement; the release cannot be "
                f"corrected.",
                "flock_id",
            )
        houses = (
            list(current.house_ids)
            if house_ids is None
            else self._release_houses(house_ids, placement)
        )
        establishment = (
            current.plant_establishment
            if plant_establishment is None
            else _need_str(plant_establishment, "plant_establishment")
        )
        if self._ref("plants", establishment) is None:
            raise _ToolError(
                "unknown_establishment",
                f"Establishment {establishment} is not in the local plants catalog.",
                "plant_establishment",
            )
        catch = (
            _parse_date(current.requested_catch_date, "requested_catch_date")
            if requested_catch_date is None
            else _parse_date(requested_catch_date, "requested_catch_date")
        )
        window_start = (
            current.catch_window_start if catch_window_start is None else catch_window_start
        )
        window_end = current.catch_window_end if catch_window_end is None else catch_window_end
        self._validate_catch_window(window_start, window_end, catch)
        birds = (
            current.bird_count
            if bird_count is None
            else _need_int(bird_count, "bird_count", minimum=1)
        )
        weight = (
            current.projected_live_weight_lb
            if projected_live_weight_lb is None
            else _need_number(projected_live_weight_lb, "projected_live_weight_lb", minimum=0.0001)
        )
        trailer = current.trailer_type
        if trailer_type is not None:
            trailer = _need_str(trailer_type, "trailer_type")
            if self._ref("trailer_types", trailer) is None:
                raise _ToolError(
                    "unknown_trailer_type",
                    f"Trailer type {trailer} is not in the local trailer_types catalog.",
                    "trailer_type",
                )
        status_report, feed_report, reasons = self._release_basis(current.flock_id, catch)
        if reasons:
            raise _ToolError(
                "release_gate_failed",
                "Live-haul release requires a current ON_TARGET or READY status report and feed "
                "withdrawal clear on or before the catch date; blocked by " + ", ".join(reasons) + ".",
                "requested_catch_date",
            )
        self._require_balance(current.flock_id, placement, status_report, birds, request_id)
        record = LiveHaulRequest(
            request_id=request_id,
            request_version=predecessor_version + 1,
            status="OPEN",
            supersedes_version=predecessor_version,
            flock_id=current.flock_id,
            grower_id=flock.grower_id,
            house_ids=houses,
            plant_establishment=establishment,
            requested_catch_date=catch.isoformat(),
            catch_window_start=window_start,
            catch_window_end=window_end,
            bird_count=birds,
            projected_live_weight_lb=weight,
            withdrawal_clear_date=feed_report.latest_withdrawal_clear_date,
            basis_status_report_id=status_report.report_id,
            basis_status_report_version=status_report.report_version,
            basis_feed_report_id=feed_report.report_id,
            basis_feed_report_version=feed_report.report_version,
            trailer_type=trailer,
            issued_at=self.config.current_time,
        )
        _guard_finite([("projected_live_weight_lb", record.projected_live_weight_lb)])
        versions.append(record)
        return record.model_dump()

    def _release_houses(self, house_ids, placement: PlacementOrder) -> List[str]:
        if not isinstance(house_ids, list) or not house_ids:
            raise _ToolError(
                "invalid_argument", "house_ids must be a non-empty list of house identifiers.", "house_ids"
            )
        cleaned: List[str] = []
        for house_id in house_ids:
            if not isinstance(house_id, str) or house_id.strip() == "":
                raise _ToolError(
                    "invalid_argument", "house_ids must contain non-empty strings.", "house_ids"
                )
            if house_id not in placement.house_ids:
                raise _ToolError(
                    "house_not_in_placement",
                    f"House {house_id} is not in current placement {placement.placement_id} "
                    f"v{placement.placement_version} houses {placement.house_ids}.",
                    "house_ids",
                )
            if house_id not in cleaned:
                cleaned.append(house_id)
        return cleaned

    def _validate_catch_window(self, window_start, window_end, catch: date) -> None:
        start = _parse_instant(window_start, "catch_window_start")
        end = _parse_instant(window_end, "catch_window_end")
        if end <= start:
            raise _ToolError(
                "catch_window_invalid", "catch_window_end must be after catch_window_start.", "catch_window_end"
            )
        if start.astimezone(NY).date() != catch or end.astimezone(NY).date() != catch:
            raise _ToolError(
                "catch_window_invalid",
                f"The catch window must fall wholly on requested_catch_date {catch.isoformat()} in "
                f"America/New_York.",
                "requested_catch_date",
            )

    def _request_frozen(self, request_id: str) -> bool:
        for versions in self.config.delivery_confirmations.values():
            for row in versions:
                if row.request_id == request_id:
                    return True
        return False

    # -- inbound: delivery confirmation ------------------------------------
    @tool
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        confirmation_version: int,
        status: Literal["DELIVERED", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
        replaces_confirmation_id: Optional[str],
        void_reason: Optional[str],
        request_id: str,
        request_version: int,
        flock_id: str,
        grower_id: str,
        plant_establishment: str,
        catch_date: str,
        birds_loaded: int,
        birds_delivered: int,
        doa_count: int,
        live_weight_lb: float,
        scale_ticket_number: str,
        trailer_id: str,
        seal_number: str,
        arrived_at: DateTimeStr,
        issued_at: DateTimeStr,
    ) -> dict:
        """Receive the hauler's delivery confirmation verbatim.

        Records pickup and plant certified-scale receipt. doa_count must equal birds_loaded
        minus birds_delivered. Each non-duplicate version is stored unchanged and currentness
        is the highest non-VOID version; corrections cite the immediate predecessor and
        preserve catch_date and arrived_at. Any stored confirmation naming request_id freezes
        that live-haul request, whatever its status. An issued_at later than current_time is
        refused as not-yet-effective evidence. An exact duplicate is refused with no write.

        Args:
            confirmation_id: Hauler confirmation identifier, e.g. DC-2026-1019-04.
            confirmation_version: Version number, starting at 1.
            status: DELIVERED, CORRECTED or VOID.
            supersedes_version: Immediate predecessor version, or null on version 1.
            replaces_confirmation_id: Voided confirmation replaced by this new identifier, or
                null.
            void_reason: Non-empty reason on VOID, otherwise null.
            request_id: Live-haul request identifier cited at pickup.
            request_version: Live-haul request version pinned at pickup (the authorizing one).
            flock_id: Flock delivered.
            grower_id: Grower of origin.
            plant_establishment: Receiving plant code, e.g. P-0142.
            catch_date: Catch date as YYYY-MM-DD in America/New_York.
            birds_loaded: Birds loaded at the farm, integer head.
            birds_delivered: Birds delivered live at the plant, integer head.
            doa_count: Dead on arrival; must equal birds_loaded minus birds_delivered.
            live_weight_lb: Plant certified-scale live weight in decimal lb.
            scale_ticket_number: Plant scale ticket number.
            trailer_id: Hauler trailer identifier.
            seal_number: Trailer seal number.
            arrived_at: Timezone-aware ISO 8601 arrival instant.
            issued_at: Timezone-aware ISO 8601 instant the hauler issued the record.

        Returns:
            {record, is_current}: the stored wire object with every received value and null,
            plus whether it is the current non-VOID version of that confirmation_id.
        """
        try:
            return self._import_delivery_confirmation(
                confirmation_id,
                confirmation_version,
                status,
                supersedes_version,
                replaces_confirmation_id,
                void_reason,
                request_id,
                request_version,
                flock_id,
                grower_id,
                plant_establishment,
                catch_date,
                birds_loaded,
                birds_delivered,
                doa_count,
                live_weight_lb,
                scale_ticket_number,
                trailer_id,
                seal_number,
                arrived_at,
                issued_at,
            )
        except _ToolError as exc:
            return exc.envelope()

    def _import_delivery_confirmation(
        self,
        confirmation_id,
        confirmation_version,
        status,
        supersedes_version,
        replaces_confirmation_id,
        void_reason,
        request_id,
        request_version,
        flock_id,
        grower_id,
        plant_establishment,
        catch_date,
        birds_loaded,
        birds_delivered,
        doa_count,
        live_weight_lb,
        scale_ticket_number,
        trailer_id,
        seal_number,
        arrived_at,
        issued_at,
    ):
        confirmation_id = _need_str(confirmation_id, "confirmation_id")
        version = _need_int(confirmation_version, "confirmation_version", minimum=1)
        if status not in ("DELIVERED", "CORRECTED", "VOID"):
            raise _ToolError("invalid_argument", "status must be DELIVERED, CORRECTED or VOID.", "status")
        loaded = _need_int(birds_loaded, "birds_loaded", minimum=0)
        delivered = _need_int(birds_delivered, "birds_delivered", minimum=0)
        doa = _need_int(doa_count, "doa_count", minimum=0)
        if doa != loaded - delivered:
            raise _ToolError(
                "doa_mismatch",
                f"doa_count {doa} must equal birds_loaded {loaded} minus birds_delivered "
                f"{delivered} = {loaded - delivered}.",
                "doa_count",
            )
        if status == "VOID":
            reason = _need_str(void_reason, "void_reason")
        else:
            if void_reason is not None:
                raise _ToolError(
                    "invalid_argument", "void_reason must be null unless status is VOID.", "void_reason"
                )
            reason = None
        catch = _parse_date(catch_date, "catch_date")
        arrived_at = _canonical_instant(arrived_at, "arrived_at")
        issued_at = self._require_effective(issued_at, "issued_at")
        record = DeliveryConfirmation(
            confirmation_id=confirmation_id,
            confirmation_version=version,
            status=status,
            supersedes_version=supersedes_version,
            replaces_confirmation_id=replaces_confirmation_id,
            void_reason=reason,
            request_id=_need_str(request_id, "request_id"),
            request_version=_need_int(request_version, "request_version", minimum=1),
            flock_id=_need_str(flock_id, "flock_id"),
            grower_id=_need_str(grower_id, "grower_id"),
            plant_establishment=_need_str(plant_establishment, "plant_establishment"),
            catch_date=catch.isoformat(),
            birds_loaded=loaded,
            birds_delivered=delivered,
            doa_count=doa,
            live_weight_lb=_need_number(live_weight_lb, "live_weight_lb", minimum=0),
            scale_ticket_number=_need_str(scale_ticket_number, "scale_ticket_number"),
            trailer_id=_need_str(trailer_id, "trailer_id"),
            seal_number=_need_str(seal_number, "seal_number"),
            arrived_at=arrived_at,
            issued_at=issued_at,
        )
        self._store_version(
            self.config.delivery_confirmations,
            confirmation_id,
            record,
            "delivery confirmation",
            "confirmation_version",
            ("catch_date", "arrived_at"),
        )
        versions = self.config.delivery_confirmations[confirmation_id]
        current = _current_row(versions, "confirmation_version", "status", ("VOID",))
        return {
            "record": record.model_dump(),
            "is_current": current is not None and current.confirmation_version == version,
        }

    # -- inbound: processing result ---------------------------------------
    @tool
    def import_processing_result(
        self,
        result_id: str,
        result_version: int,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
        lot_id: str,
        flock_id: str,
        grower_id: str,
        processing_date: str,
        kill_started_at: DateTimeStr,
        birds_processed: int,
        live_weight_lb: float,
        carcass_weight_lb: float,
        condemnation_count: int,
        condemnation_reason_code: Optional[str],
        yield_pct: float,
        disposition_id: str,
        disposition_version: int,
        issued_at: DateTimeStr,
    ) -> dict:
        """Receive the plant's processing result verbatim.

        The current non-VOID result is the only settlement basis. yield_pct must reconcile
        with carcass_weight_lb divided by live_weight_lb and condemnation_reason_code is null
        exactly when condemnation_count is 0. Each non-duplicate version is stored unchanged
        and currentness is the highest non-VOID version; corrections cite the immediate
        predecessor and preserve processing_date and kill_started_at. The pinned
        disposition_id and disposition_version are preserved as received and never re-judged
        here. An issued_at later than current_time is refused as not-yet-effective evidence.
        An exact duplicate is refused with no write.

        Args:
            result_id: Plant processing-result identifier, e.g. PRC-2026-1019-04.
            result_version: Version number, starting at 1.
            status: FINAL, CORRECTED or VOID.
            supersedes_version: Immediate predecessor version, or null on version 1.
            lot_id: Plant kill-lot identifier.
            flock_id: Flock processed.
            grower_id: Grower of origin.
            processing_date: Processing date as YYYY-MM-DD in America/New_York.
            kill_started_at: Timezone-aware ISO 8601 kill start instant.
            birds_processed: Birds processed, integer head.
            live_weight_lb: Live weight in decimal lb, greater than zero.
            carcass_weight_lb: Carcass weight in decimal lb.
            condemnation_count: Individual birds condemned, integer head.
            condemnation_reason_code: Plant/inspection reason code, or null when none.
            yield_pct: Carcass yield percent, 0-100 to 2 decimals.
            disposition_id: Pinned inspection disposition identifier.
            disposition_version: Pinned inspection disposition version.
            issued_at: Timezone-aware ISO 8601 instant the plant issued the record.

        Returns:
            {record, is_current}: the stored wire object with every received value and null,
            plus whether it is the current non-VOID version of that result_id.
        """
        try:
            return self._import_processing_result(
                result_id,
                result_version,
                status,
                supersedes_version,
                lot_id,
                flock_id,
                grower_id,
                processing_date,
                kill_started_at,
                birds_processed,
                live_weight_lb,
                carcass_weight_lb,
                condemnation_count,
                condemnation_reason_code,
                yield_pct,
                disposition_id,
                disposition_version,
                issued_at,
            )
        except _ToolError as exc:
            return exc.envelope()

    def _import_processing_result(
        self,
        result_id,
        result_version,
        status,
        supersedes_version,
        lot_id,
        flock_id,
        grower_id,
        processing_date,
        kill_started_at,
        birds_processed,
        live_weight_lb,
        carcass_weight_lb,
        condemnation_count,
        condemnation_reason_code,
        yield_pct,
        disposition_id,
        disposition_version,
        issued_at,
    ):
        result_id = _need_str(result_id, "result_id")
        version = _need_int(result_version, "result_version", minimum=1)
        if status not in ("FINAL", "CORRECTED", "VOID"):
            raise _ToolError("invalid_argument", "status must be FINAL, CORRECTED or VOID.", "status")
        processing = _parse_date(processing_date, "processing_date")
        kill_started_at = _canonical_instant(kill_started_at, "kill_started_at")
        issued_at = self._require_effective(issued_at, "issued_at")
        live = _need_number(live_weight_lb, "live_weight_lb", minimum=0)
        carcass = _need_number(carcass_weight_lb, "carcass_weight_lb", minimum=0)
        condemnations = _need_int(condemnation_count, "condemnation_count", minimum=0)
        reason_code = None
        if condemnation_reason_code is not None:
            reason_code = _need_str(condemnation_reason_code, "condemnation_reason_code")
        if condemnations == 0 and reason_code is not None:
            raise _ToolError(
                "condemnation_pair_invalid",
                f"condemnation_reason_code must be null when condemnation_count is 0.",
                "condemnation_reason_code",
            )
        if condemnations > 0 and reason_code is None:
            raise _ToolError(
                "condemnation_pair_invalid",
                f"condemnation_reason_code is required when condemnation_count is {condemnations}.",
                "condemnation_reason_code",
            )
        reported_yield = _need_number(yield_pct, "yield_pct", minimum=0)
        if reported_yield > 100:
            raise _ToolError("invalid_argument", "yield_pct must be between 0 and 100.", "yield_pct")
        if live <= 0:
            raise _ToolError(
                "invalid_live_weight",
                "live_weight_lb must be greater than zero so yield_pct can be reconciled.",
                "live_weight_lb",
            )
        expected_yield = _round_half_up(_dec(carcass) * Decimal(100) / _dec(live), 2)
        if _dec(reported_yield).quantize(Decimal("0.01")) != expected_yield:
            raise _ToolError(
                "yield_mismatch",
                f"yield_pct {reported_yield} must equal carcass_weight_lb {carcass} divided by "
                f"live_weight_lb {live} times 100 = {expected_yield}.",
                "yield_pct",
            )
        record = ProcessingResult(
            result_id=result_id,
            result_version=version,
            status=status,
            supersedes_version=supersedes_version,
            lot_id=_need_str(lot_id, "lot_id"),
            flock_id=_need_str(flock_id, "flock_id"),
            grower_id=_need_str(grower_id, "grower_id"),
            processing_date=processing.isoformat(),
            kill_started_at=kill_started_at,
            birds_processed=_need_int(birds_processed, "birds_processed", minimum=0),
            live_weight_lb=live,
            carcass_weight_lb=carcass,
            condemnation_count=condemnations,
            condemnation_reason_code=reason_code,
            yield_pct=reported_yield,
            disposition_id=_need_str(disposition_id, "disposition_id"),
            disposition_version=_need_int(disposition_version, "disposition_version", minimum=1),
            issued_at=issued_at,
        )
        self._store_version(
            self.config.processing_results,
            result_id,
            record,
            "processing result",
            "result_version",
            ("processing_date", "kill_started_at"),
        )
        versions = self.config.processing_results[result_id]
        current = _current_row(versions, "result_version", "status", ("VOID",))
        return {
            "record": record.model_dump(),
            "is_current": current is not None and current.result_version == version,
        }

    # -- settlement --------------------------------------------------------
    @tool
    def preview_settlement(
        self,
        flock_id: str,
        settlement_date: Optional[str] = None,
        performance_adjustment_usd: Optional[float] = None,
    ) -> dict:
        """Compute a grower settlement without issuing it.

        Read-only. Uses the flock's current non-WITHDRAWN placement version, its current
        non-VOID processing result (greatest processing_date, then higher version), and the
        current non-VOID feed delivery report with the greatest week_ending_date on or before
        that processing date. feed_tons is that report's cumulative_tons_to_date; the FCR is
        feed_tons * 2000 / live_weight_lb to 3 decimals; the total is the rounded base rate
        amount plus the adjustment. Nothing is written.

        Args:
            flock_id: Flock to preview, e.g. FLK-2026-0142.
            settlement_date: Optional proposed payment date as YYYY-MM-DD in America/New_York;
                when supplied it must not precede the processing date.
            performance_adjustment_usd: Performance adjustment in USD, may be negative;
                omitted means 0.00.

        Returns:
            {flock_id, eligible, placement_id, placement_version, result_id, result_version,
            feed_report_id, feed_report_version, feed_tons, feed_conversion_ratio,
            base_rate_usd_per_live_lb, performance_adjustment_usd, base_amount_usd,
            total_amount_usd, blocking_reasons}.
        """
        try:
            flock_key = _need_str(flock_id, "flock_id")
            if self.config.flocks.get(flock_key) is None:
                raise _ToolError(
                    "flock_not_found",
                    f"No flock program exists for the supplied flock_id {flock_key}.",
                    "flock_id",
                )
            payment_date = None
            if settlement_date is not None:
                payment_date = _parse_date(settlement_date, "settlement_date")
            adjustment = 0.0
            if performance_adjustment_usd is not None:
                adjustment = _need_number(performance_adjustment_usd, "performance_adjustment_usd")
            _, _, _, _, computed, reasons = self._settlement_basis(
                flock_key, payment_date, adjustment
            )
            result = {
                "flock_id": flock_key,
                "eligible": not reasons,
                "blocking_reasons": reasons,
            }
            result.update(computed)
            return result
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def export_settlement_statement(
        self,
        action: Literal["ISSUE", "CORRECT", "VOID"],
        settlement_id: str,
        flock_id: Optional[str] = None,
        settlement_date: Optional[str] = None,
        performance_adjustment_usd: Optional[float] = None,
    ) -> dict:
        """Issue, correct or void a versioned grower settlement statement.

        ISSUE writes settlement v1 FINAL and is refused unless a current non-WITHDRAWN
        placement, a current non-VOID processing result and a current non-VOID feed delivery
        report covering the harvest all exist; it pins the exact placement and result versions
        and derives feed tons, FCR and amounts. CORRECT appends the next version only when the
        current result version differs from the cited one, preserves settlement_date and
        re-pins the new result. VOID retires the settlement_id: it then has no current version
        and accepts no further CORRECT or VOID version, so a wrong grower or flock needs a new
        settlement_id.

        Args:
            action: ISSUE, CORRECT or VOID.
            settlement_id: Business settlement identifier, e.g. STL-2026-0142; new on ISSUE.
            flock_id: Flock to settle; required on ISSUE, ignored after.
            settlement_date: Payment date as YYYY-MM-DD in America/New_York, on or after the
                processing date; required on ISSUE and preserved on CORRECT.
            performance_adjustment_usd: Performance adjustment in USD, may be negative;
                omitted means 0.00 on ISSUE and copies the current adjustment on CORRECT.

        Returns:
            The emitted settlement_statement wire object: pinned placement and result versions,
            birds, live weight, feed tons, FCR, base rate, adjustment and total amount in USD.
        """
        try:
            if performance_adjustment_usd is not None:
                performance_adjustment_usd = _need_number(
                    performance_adjustment_usd, "performance_adjustment_usd"
                )
            return self._export_settlement(
                action, settlement_id, flock_id, settlement_date, performance_adjustment_usd
            )
        except _ToolError as exc:
            return exc.envelope()

    def _export_settlement(self, action, settlement_id, flock_id, settlement_date, performance_adjustment_usd):
        if action not in ("ISSUE", "CORRECT", "VOID"):
            raise _ToolError("invalid_argument", "action must be ISSUE, CORRECT or VOID.", "action")
        settlement_id = _need_str(settlement_id, "settlement_id")
        versions = self.config.settlement_statements.get(settlement_id)

        if action == "ISSUE":
            if versions:
                raise _ToolError(
                    "settlement_exists",
                    f"Settlement {settlement_id} already exists; use CORRECT or VOID.",
                    "settlement_id",
                )
            flock_key = _need_str(flock_id, "flock_id")
            flock = self.config.flocks.get(flock_key)
            if flock is None:
                raise _ToolError(
                    "flock_not_found",
                    f"No flock program exists for {flock_key}; place and process the flock first.",
                    "flock_id",
                )
            payment_date = _parse_date(settlement_date, "settlement_date")
            adjustment = 0.0
            if performance_adjustment_usd is not None:
                adjustment = _need_number(performance_adjustment_usd, "performance_adjustment_usd")
            placement, result, feed_report, base_rate, computed, reasons = self._settlement_basis(
                flock_key, payment_date, adjustment
            )
            if reasons:
                raise _ToolError(
                    "settlement_unavailable",
                    "Settlement requires a current non-VOID processing result and a current feed report "
                    "covering harvest; blocked by " + ", ".join(reasons) + ".",
                    "flock_id",
                )
            record = SettlementStatement(
                settlement_id=settlement_id,
                settlement_version=1,
                status="FINAL",
                supersedes_version=None,
                flock_id=flock_key,
                grower_id=flock.grower_id,
                placement_id=placement.placement_id,
                placement_version=placement.placement_version,
                birds_placed=placement.bird_count,
                birds_processed=result.birds_processed,
                live_weight_lb=result.live_weight_lb,
                feed_tons=computed["feed_tons"],
                feed_conversion_ratio=computed["feed_conversion_ratio"],
                base_rate_usd_per_live_lb=base_rate,
                performance_adjustment_usd=adjustment,
                total_amount_usd=computed["total_amount_usd"],
                settlement_date=payment_date.isoformat(),
                result_id=result.result_id,
                result_version=result.result_version,
                issued_at=self.config.current_time,
            )
            self.config.settlement_statements[settlement_id] = [record]
            return record.model_dump()

        if not versions:
            raise _ToolError(
                "settlement_not_found",
                f"No settlement {settlement_id} exists; use ISSUE first.",
                "settlement_id",
            )
        current = _spec_current(versions, _RECORD_SPECS["settlement_statement"])
        if current is None:
            raise _ToolError(
                "settlement_void",
                f"Settlement {settlement_id} is VOID and terminal; issue a new settlement_id instead.",
                "settlement_id",
            )
        predecessor_version = max(row.settlement_version for row in versions)

        if action == "VOID":
            record = SettlementStatement(
                settlement_id=settlement_id,
                settlement_version=predecessor_version + 1,
                status="VOID",
                supersedes_version=predecessor_version,
                flock_id=current.flock_id,
                grower_id=current.grower_id,
                placement_id=current.placement_id,
                placement_version=current.placement_version,
                birds_placed=current.birds_placed,
                birds_processed=current.birds_processed,
                live_weight_lb=current.live_weight_lb,
                feed_tons=current.feed_tons,
                feed_conversion_ratio=current.feed_conversion_ratio,
                base_rate_usd_per_live_lb=current.base_rate_usd_per_live_lb,
                performance_adjustment_usd=current.performance_adjustment_usd,
                total_amount_usd=current.total_amount_usd,
                settlement_date=current.settlement_date,
                result_id=current.result_id,
                result_version=current.result_version,
                issued_at=self.config.current_time,
            )
            versions.append(record)
            return record.model_dump()

        flock = self.config.flocks.get(current.flock_id)
        if flock is None:
            raise _ToolError(
                "flock_not_found",
                f"Flock program {current.flock_id} is missing; the settlement cannot be corrected.",
                "flock_id",
            )
        payment_date = _parse_date(current.settlement_date, "settlement_date")
        adjustment = current.performance_adjustment_usd
        if performance_adjustment_usd is not None:
            adjustment = _need_number(performance_adjustment_usd, "performance_adjustment_usd")
        placement, result, feed_report, base_rate, computed, reasons = self._settlement_basis(
            current.flock_id, payment_date, adjustment
        )
        if reasons:
            raise _ToolError(
                "settlement_unavailable",
                "Settlement requires a current non-VOID processing result and a current feed report "
                "covering harvest; blocked by " + ", ".join(reasons) + ".",
                "flock_id",
            )
        if result.result_id == current.result_id and result.result_version == current.result_version:
            raise _ToolError(
                "no_correction_basis",
                f"Settlement {settlement_id} v{current.settlement_version} already cites current result "
                f"{current.result_id} v{current.result_version}; a CORRECTED settlement needs a newer "
                f"processing result version.",
                "settlement_id",
            )
        record = SettlementStatement(
            settlement_id=settlement_id,
            settlement_version=predecessor_version + 1,
            status="CORRECTED",
            supersedes_version=predecessor_version,
            flock_id=current.flock_id,
            grower_id=flock.grower_id,
            placement_id=placement.placement_id,
            placement_version=placement.placement_version,
            birds_placed=placement.bird_count,
            birds_processed=result.birds_processed,
            live_weight_lb=result.live_weight_lb,
            feed_tons=computed["feed_tons"],
            feed_conversion_ratio=computed["feed_conversion_ratio"],
            base_rate_usd_per_live_lb=base_rate,
            performance_adjustment_usd=adjustment,
            total_amount_usd=computed["total_amount_usd"],
            settlement_date=current.settlement_date,
            result_id=result.result_id,
            result_version=result.result_version,
            issued_at=self.config.current_time,
        )
        versions.append(record)
        return record.model_dump()

    # -- readback ----------------------------------------------------------
    @tool
    def get_record(self, record_type: str, record_id: str, version: Optional[int] = None) -> dict:
        """Read one local or received record by business ID, optionally by version.

        Returns every retained wire field including nulls and predecessor values. With a
        version, returns {record, is_current}; without one, returns {record_type, record_id,
        current_version, versions} for all stored versions. Current is the highest version for
        placements and live-haul requests; highest non-CANCELLED for feed orders; highest
        non-VOID for received feed reports, status reports and delivery confirmations. A
        processing_result or settlement_statement whose highest stored version is VOID is
        retired: current_version is null and no further version is accepted. flock_program
        returns {record}. Nothing is written.

        Args:
            record_type: placement_order, feed_order, feed_delivery_report,
                flock_status_report, live_haul_request, delivery_confirmation,
                processing_result, settlement_statement or flock_program.
            record_id: Business identifier of the record; the flock_id for flock_program.
            version: Optional version number; omitted returns all stored versions.

        Returns:
            {record, is_current} for a versioned read, {record_type, record_id,
            current_version, versions} for a full history, or {record} for flock_program.
        """
        try:
            return self._get_record(record_type, record_id, version)
        except _ToolError as exc:
            return exc.envelope()

    def _get_record(self, record_type, record_id, version):
        record_id = _need_str(record_id, "record_id")
        if record_type == "flock_program":
            flock = self.config.flocks.get(record_id)
            if flock is None:
                raise _ToolError(
                    "record_not_found",
                    f"No flock program exists for the supplied record_id {record_id}.",
                    "record_id",
                )
            return {"record": flock.model_dump()}
        spec = _RECORD_SPECS.get(record_type)
        if spec is None:
            raise _ToolError(
                "invalid_record_type",
                f"record_type {record_type!r} is not supported by this console.",
                "record_type",
            )
        versions = getattr(self.config, spec["collection"]).get(record_id)
        if not versions:
            raise _ToolError(
                "record_not_found",
                f"No {record_type} exists for the supplied record_id {record_id}.",
                "record_id",
            )
        ordered = sorted(versions, key=lambda row: getattr(row, spec["version_field"]))
        current = _spec_current(ordered, spec)
        if version is not None:
            wanted = _need_int(version, "version", minimum=1)
            match = next(
                (row for row in ordered if getattr(row, spec["version_field"]) == wanted), None
            )
            if match is None:
                stored = [getattr(row, spec["version_field"]) for row in ordered]
                raise _ToolError(
                    "record_not_found",
                    f"{record_type} {record_id} has no version {wanted}; stored versions are {stored}.",
                    "version",
                )
            return {
                "record": match.model_dump(),
                "is_current": current is not None
                and getattr(current, spec["version_field"]) == wanted,
            }
        return {
            "record_type": record_type,
            "record_id": record_id,
            "current_version": getattr(current, spec["version_field"]) if current else None,
            "versions": [row.model_dump() for row in ordered],
        }

    @tool
    def list_records(
        self,
        record_type: str,
        flock_id: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """List record identifiers for a record type, optionally filtered by flock.

        Returns {records: [{record_id, version, status, is_current, flock_id}], count} sorted
        by record_id. Only current versions are returned unless include_superseded is true,
        which returns every stored version. For flock_program the record_id is the flock_id,
        version is the current placement version and status the current placement status. A
        processing_result or settlement_statement ID whose highest stored version is VOID has
        no current version and is omitted unless include_superseded is true. Nothing is
        written.

        Args:
            record_type: placement_order, feed_order, feed_delivery_report,
                flock_status_report, live_haul_request, delivery_confirmation,
                processing_result, settlement_statement or flock_program.
            flock_id: Optional flock identifier to keep only records linked to that flock.
            include_superseded: True returns superseded and voided versions too; default false.

        Returns:
            {records, count} where each entry carries record_id, version, status, is_current
            and flock_id; use record_id with get_record to read full wire values.
        """
        try:
            return self._list_records(record_type, flock_id, include_superseded)
        except _ToolError as exc:
            return exc.envelope()

    def _list_records(self, record_type, flock_id, include_superseded):
        if flock_id is not None:
            flock_id = _need_str(flock_id, "flock_id")
        if not isinstance(include_superseded, bool):
            raise _ToolError("invalid_argument", "include_superseded must be a boolean.", "include_superseded")
        if record_type == "flock_program":
            entries = []
            for key in sorted(self.config.flocks):
                flock = self.config.flocks[key]
                if flock_id is not None and flock.flock_id != flock_id:
                    continue
                placement = _current_row(
                    self.config.placement_orders.get(flock.current_placement_id) or [],
                    "placement_version",
                    "status",
                )
                entries.append(
                    {
                        "record_id": flock.flock_id,
                        "version": flock.current_placement_version,
                        "status": placement.status if placement is not None else None,
                        "is_current": True,
                        "flock_id": flock.flock_id,
                    }
                )
            return {"records": entries, "count": len(entries)}
        spec = _RECORD_SPECS.get(record_type)
        if spec is None:
            raise _ToolError(
                "invalid_record_type",
                f"record_type {record_type!r} is not supported by this console.",
                "record_type",
            )
        collection = getattr(self.config, spec["collection"])
        entries = []
        for key in sorted(collection):
            versions = collection[key]
            if include_superseded:
                ordered = sorted(versions, key=lambda row: getattr(row, spec["version_field"]))
                for row in ordered:
                    if flock_id is not None and getattr(row, "flock_id", None) != flock_id:
                        continue
                    current = _spec_current(versions, spec)
                    entries.append(
                        {
                            "record_id": key,
                            "version": getattr(row, spec["version_field"]),
                            "status": getattr(row, spec["status_field"]),
                            "is_current": current is not None
                            and getattr(current, spec["version_field"])
                            == getattr(row, spec["version_field"]),
                            "flock_id": getattr(row, "flock_id", None),
                        }
                    )
                continue
            current = _spec_current(versions, spec)
            if current is None:
                continue
            if flock_id is not None and getattr(current, "flock_id", None) != flock_id:
                continue
            entries.append(
                {
                    "record_id": key,
                    "version": getattr(current, spec["version_field"]),
                    "status": getattr(current, spec["status_field"]),
                    "is_current": True,
                    "flock_id": getattr(current, "flock_id", None),
                }
            )
        return {"records": entries, "count": len(entries)}

    @tool
    def list_reference_rows(self, catalog: str, code: Optional[str] = None) -> dict:
        """Read the local reference catalog used by placements, orders, releases and settlements.

        Ships with complexes, growers, houses, mills, plants, breeds, rations, medications,
        grower_base_rates and trailer_types. Rows are returned sorted by code; rows: [] with
        count 0 when an optional code filter matches nothing. Nothing is written.

        Args:
            catalog: complexes, growers, houses, mills, plants, breeds, rations, medications,
                grower_base_rates or trailer_types.
            code: Optional business code to return one row, e.g. GROWER-0142 or HOUSE-1.

        Returns:
            {rows: [{catalog, code, name, attributes}], count}; attributes carries
            catalog-specific values such as house grower_id, medication withdrawal_days or the
            grower base_rate_usd_per_live_lb.
        """
        try:
            if not isinstance(catalog, str):
                raise _ToolError(
                    "invalid_catalog", "catalog must be one of the supported reference catalogs.", "catalog"
                )
            supported = (
                "complexes",
                "growers",
                "houses",
                "mills",
                "plants",
                "breeds",
                "rations",
                "medications",
                "grower_base_rates",
                "trailer_types",
            )
            if catalog not in supported:
                raise _ToolError(
                    "invalid_catalog",
                    f"The supplied reference catalog {catalog!r} is not supported; choose one of "
                    + ", ".join(supported)
                    + ".",
                    "catalog",
                )
            if code is not None:
                code = _need_str(code, "code")
            rows = [
                row
                for key, row in sorted(self.config.reference_rows.items())
                if row.catalog == catalog and (code is None or row.code == code)
            ]
            payload = [row.model_dump() for row in rows]
            return {"rows": payload, "count": len(payload)}
        except _ToolError as exc:
            return exc.envelope()


TOOL_CLASS = NanticokePoultry
