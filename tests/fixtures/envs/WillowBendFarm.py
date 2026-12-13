"""WillowBendFarm — contract broiler grower manager console (GROWER-0142).

The grower console receives Nanticoke Complex placements, Broad Creek Feed Mill
delivery tickets and Nanticoke settlement statements, records house-level chick
and feed custody plus flock evidence, exports weekly flock-status reports and
records local settlement acceptance.
"""

import math
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Dict, List, Literal, Optional, TypedDict
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY = ZoneInfo("America/New_York")
GROWER_ID = "GROWER-0142"
HOUSE_IDS = ["HOUSE-1", "HOUSE-2", "HOUSE-3", "HOUSE-4"]
COMPLEX_ID = "NTK-04"
MILL_ID = "MILL-DE-04"
PLANT_ID = "P-0142"
BREED_CODE = "ROSS-708"
TIME_ZONE = "America/New_York"
OPENING_TIME = "2026-09-07T13:00:00+00:00"

DateField = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeField = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------
# small value helpers
# --------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal control-flow exception carrying a public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        error.update(self.extra)
        return {"success": False, "error": error}


def _parse_dt(text: str) -> datetime:
    body = text.strip()
    if body.endswith("Z") or body.endswith("z"):
        body = body[:-1] + "+00:00"
    parsed = datetime.fromisoformat(body)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a timezone offset")
    return parsed


def _dt_arg(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 instant string.",
            field,
        )
    try:
        _parse_dt(value)
    except Exception:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-07T13:00:00Z.",
            field,
        )
    return value


def _date_arg(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be a calendar date string such as 2026-09-06.", field
        )
    try:
        return date.fromisoformat(value).isoformat()
    except Exception:
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be a calendar date string such as 2026-09-06.", field
        )


def _str_arg(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _opt_str_arg(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _str_arg(value, field)


def _reason_arg(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty explanation.", field)
    return value


def _opt_reason_arg(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _reason_arg(value, field)


def _int_arg(value, field: str, minimum: Optional[int] = None, strictly_greater: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None:
        if strictly_greater and not value > minimum:
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be greater than {minimum}.", field)
        if not strictly_greater and value < minimum:
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return value


def _num_arg(value, field: str, minimum=None, strictly_greater: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if minimum is not None:
        if strictly_greater and not number > minimum:
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be greater than {minimum}.", field)
        if not strictly_greater and number < minimum:
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return number


def _bool_arg(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be true or false.", field)
    return value


def _house_ids_arg(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an array of house identifiers.", field)
    if not value:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must name at least one house.", field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str) or item == "":
            raise _Refusal("INVALID_ARGUMENT", f"{field} must contain house identifier strings.", field)
        if item not in HOUSE_IDS:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} contains unknown house {item!r}; allowed houses are HOUSE-1, HOUSE-2, HOUSE-3 and HOUSE-4.",
                field,
            )
        if item in out:
            raise _Refusal("INVALID_ARGUMENT", f"{field} repeats house {item}.", field)
        out.append(item)
    return out


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _ny_date_of(instant: str) -> date:
    return _parse_dt(instant).astimezone(NY).date()


def _latest(entries):
    return max(entries, key=lambda e: (e.evidence_date, e.recorded_at, e.evidence_id))


# --------------------------------------------------------------------------
# reference data
# --------------------------------------------------------------------------
class FarmReference(BaseModel):
    """Shared reference rows for the grower, its houses and counterparties."""

    grower_id: str = GROWER_ID
    farm_name: str = "Willow Bend Farm"
    county: str = "Sussex County"
    state: str = "Delaware"
    country: str = "United States"
    complex_id: str = COMPLEX_ID
    mill_id: str = MILL_ID
    plant_establishment: str = PLANT_ID
    breed_code: str = BREED_CODE
    time_zone: str = TIME_ZONE
    house_ids: List[str] = Field(default_factory=lambda: list(HOUSE_IDS))
    ration_codes: List[str] = Field(
        default_factory=lambda: ["STARTER-2", "GROWER-1", "GROWER-2-MED"]
    )
    medication_codes: List[str] = Field(default_factory=lambda: ["OXYTETRACYCLINE-50"])


class HouseCount(BaseModel):
    house_id: str
    bird_count: int = Field(ge=0)


class HouseSplit(BaseModel):
    house_id: str
    tons: float = Field(gt=0)


class HouseCountInput(TypedDict):
    """One per-house chick count supplied when recording chick custody."""

    house_id: str
    bird_count: int


class HouseSplitInput(TypedDict):
    """One per-house feed ton split supplied when recording bin custody."""

    house_id: str
    tons: float


# --------------------------------------------------------------------------
# received (peer-owned) wire records
# --------------------------------------------------------------------------
class ReceivedPlacementOrder(BaseModel):
    """Immutable placement-order wire version received from NanticokePoultry."""

    placement_id: str
    placement_version: int = Field(ge=1)
    status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"]
    supersedes_version: Optional[int] = None
    withdrawal_reason: Optional[str] = None
    flock_id: str
    grower_id: str
    house_ids: List[str] = Field(default_factory=list)
    placement_date: str
    bird_count: int = Field(ge=0)
    breed_code: str
    sex: Literal["MALE", "FEMALE", "MIXED"]
    hatch_date: str
    target_age_days: int = Field(ge=1)
    target_live_weight_lb: float = Field(gt=0)
    issued_at: str


class ReceivedFeedDeliveryTicket(BaseModel):
    """Immutable mill delivery-ticket wire version received from BroadCreekFeedMill."""

    ticket_id: str
    ticket_version: int = Field(ge=1)
    status: Literal["DELIVERED", "CORRECTED", "VOID"]
    supersedes_version: Optional[int] = None
    replaces_ticket_id: Optional[str] = None
    void_reason: Optional[str] = None
    order_id: str
    order_version: int = Field(ge=1)
    flock_id: str
    grower_id: str
    house_ids: List[str] = Field(default_factory=list)
    ration_code: str
    quantity_tons: float = Field(gt=0)
    medication_code: Optional[str] = None
    withdrawal_days: int = Field(ge=0)
    delivery_date: str
    delivered_at: str
    truck_id: str
    driver_id: str
    issued_at: str


class ReceivedSettlementStatement(BaseModel):
    """Immutable settlement-statement wire version received from NanticokePoultry."""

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
    live_weight_lb: float = Field(gt=0)
    feed_tons: float = Field(ge=0)
    feed_conversion_ratio: float = Field(ge=0)
    base_rate_usd_per_live_lb: float = Field(gt=0)
    performance_adjustment_usd: float
    total_amount_usd: float
    settlement_date: str
    result_id: str
    result_version: int = Field(ge=1)
    issued_at: str


# --------------------------------------------------------------------------
# grower-owned local records
# --------------------------------------------------------------------------
class ChickPlacementReceipt(BaseModel):
    """Grower custody of chicks received against one current placement version."""

    receipt_id: str
    placement_id: str
    placement_version: int = Field(ge=1)
    flock_id: str
    grower_id: str = GROWER_ID
    house_counts: List[HouseCount] = Field(default_factory=list)
    placed_at: str
    discrepancy_note: Optional[str] = None
    status: Literal["ACTIVE", "VOID"] = "ACTIVE"
    void_reason: Optional[str] = None
    recorded_at: str


class FeedReceipt(BaseModel):
    """Grower bin custody of feed received against one non-VOID ticket version."""

    receipt_id: str
    ticket_id: str
    ticket_version: int = Field(ge=1)
    flock_id: str
    grower_id: str = GROWER_ID
    house_splits: List[HouseSplit] = Field(default_factory=list)
    received_tons: float = Field(ge=0)
    received_at: str
    shortage_damage_note: Optional[str] = None
    status: Literal["ACTIVE", "VOID"] = "ACTIVE"
    void_reason: Optional[str] = None
    recorded_at: str


class FlockEvidenceEntry(BaseModel):
    """One grower observation used to derive weekly flock status."""

    evidence_id: str
    flock_id: str
    house_id: str
    evidence_date: str
    evidence_type: Literal["MORTALITY", "SAMPLE_WEIGHT", "FEED_IN_BIN", "LITTER", "HEALTH_HOLD"]
    count: Optional[int] = None
    sample_bird_count: Optional[int] = None
    average_sample_weight_lb: Optional[float] = None
    feed_in_bin_tons: Optional[float] = None
    litter_condition_code: Optional[Literal["DRY", "WET"]] = None
    health_hold_active: Optional[bool] = None
    health_hold_reason: Optional[str] = None
    status: Literal["ACTIVE", "VOID"] = "ACTIVE"
    void_reason: Optional[str] = None
    recorded_at: str


class FlockStatusDraft(BaseModel):
    """Unsent working draft that pins report identity, flock, week ending and projection."""

    report_id: str
    flock_id: str
    week_ending_date: str
    projected_live_weight_lb: Optional[float] = None
    updated_at: str


class FlockStatusReport(BaseModel):
    """Exported weekly flock-status wire version sent to NanticokePoultry."""

    report_id: str
    report_version: int = Field(ge=1)
    status: Literal["FINAL", "CORRECTED", "VOID"]
    supersedes_version: Optional[int] = None
    flock_id: str
    grower_id: str
    week_ending_date: str
    age_days: int
    placed_bird_count: int
    mortality_to_date: int
    live_bird_count: int
    average_sample_weight_lb: float
    feed_consumed_tons_to_date: float
    feed_in_bin_tons: float
    last_medicated_feed_date: Optional[str] = None
    litter_condition_code: Literal["DRY", "WET"]
    readiness: Literal["NOT_READY", "ON_TARGET", "READY"]
    projected_live_weight_lb: float
    reported_at: str


class SettlementAcceptance(BaseModel):
    """Local acceptance that pins one received settlement version."""

    acceptance_id: str
    settlement_id: str
    settlement_version: int = Field(ge=1)
    accepted_at: str
    status: Literal["ACTIVE", "VOID"] = "ACTIVE"
    void_reason: Optional[str] = None


# --------------------------------------------------------------------------
# opening world
# --------------------------------------------------------------------------
def _opening_placements() -> Dict[str, List[ReceivedPlacementOrder]]:
    return {
        "PLC-2026-0142": [
            ReceivedPlacementOrder(
                placement_id="PLC-2026-0142",
                placement_version=1,
                status="ISSUED",
                supersedes_version=None,
                withdrawal_reason=None,
                flock_id="FLK-2026-0142",
                grower_id=GROWER_ID,
                house_ids=["HOUSE-1", "HOUSE-2"],
                placement_date="2026-09-01",
                bird_count=46800,
                breed_code=BREED_CODE,
                sex="MIXED",
                hatch_date="2026-08-28",
                target_age_days=49,
                target_live_weight_lb=6.8,
                issued_at="2026-08-28T17:30:00Z",
            )
        ]
    }


def _opening_tickets() -> Dict[str, List[ReceivedFeedDeliveryTicket]]:
    return {
        "FDT-2026-1181": [
            ReceivedFeedDeliveryTicket(
                ticket_id="FDT-2026-1181",
                ticket_version=1,
                status="DELIVERED",
                supersedes_version=None,
                replaces_ticket_id=None,
                void_reason=None,
                order_id="FDO-2026-0501",
                order_version=1,
                flock_id="FLK-2026-0142",
                grower_id=GROWER_ID,
                house_ids=["HOUSE-1", "HOUSE-2"],
                ration_code="STARTER-2",
                quantity_tons=12.5,
                medication_code=None,
                withdrawal_days=0,
                delivery_date="2026-09-01",
                delivered_at="2026-09-01T14:05:00Z",
                truck_id="TRK-27",
                driver_id="DRV-118",
                issued_at="2026-09-01T14:20:00Z",
            )
        ]
    }


def _opening_drafts() -> Dict[str, FlockStatusDraft]:
    return {
        "FSR-2026-0142-01": FlockStatusDraft(
            report_id="FSR-2026-0142-01",
            flock_id="FLK-2026-0142",
            week_ending_date="2026-09-06",
            projected_live_weight_lb=None,
            updated_at=OPENING_TIME,
        )
    }


class MainModel(BaseModel):
    """Complete WillowBendFarm state; a valid world from an empty dict."""

    current_time: str = OPENING_TIME
    farm: FarmReference = Field(default_factory=FarmReference)
    placements: Dict[str, List[ReceivedPlacementOrder]] = Field(default_factory=_opening_placements)
    tickets: Dict[str, List[ReceivedFeedDeliveryTicket]] = Field(default_factory=_opening_tickets)
    settlements: Dict[str, List[ReceivedSettlementStatement]] = Field(default_factory=dict)
    chick_receipts: Dict[str, ChickPlacementReceipt] = Field(default_factory=dict)
    feed_receipts: Dict[str, FeedReceipt] = Field(default_factory=dict)
    evidence: Dict[str, FlockEvidenceEntry] = Field(default_factory=dict)
    status_drafts: Dict[str, FlockStatusDraft] = Field(default_factory=_opening_drafts)
    status_reports: Dict[str, List[FlockStatusReport]] = Field(default_factory=dict)
    settlement_acceptances: Dict[str, SettlementAcceptance] = Field(default_factory=dict)
    chick_receipt_seq: int = 0
    feed_receipt_seq: int = 0
    evidence_seq: int = 0
    acceptance_seq: int = 0


# --------------------------------------------------------------------------
# authoring policy
# --------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/placements",
        "/tickets",
        "/settlements",
        "/chick_receipts",
        "/feed_receipts",
        "/evidence",
        "/status_drafts",
        "/status_reports",
        "/settlement_acceptances",
    ],
    "advance": ["/placements", "/tickets", "/settlements"],
    "protected": ["/farm/grower_id", "/farm/complex_id", "/farm/time_zone"],
    "collections": {
        "/chick_receipts": {
            "key": "receipt_id",
            "counter": "/chick_receipt_seq",
            "counter_prefix": "CPR-",
            "counter_offset": 0,
        },
        "/feed_receipts": {
            "key": "receipt_id",
            "counter": "/feed_receipt_seq",
            "counter_prefix": "FR-",
            "counter_offset": 0,
        },
        "/evidence": {
            "key": "evidence_id",
            "counter": "/evidence_seq",
            "counter_prefix": "FE-",
            "counter_offset": 0,
        },
        "/settlement_acceptances": {
            "key": "acceptance_id",
            "counter": "/acceptance_seq",
            "counter_prefix": "SA-",
            "counter_offset": 0,
        },
    },
}


# --------------------------------------------------------------------------
# authoring validation
# --------------------------------------------------------------------------
def _rows(state: dict, key: str) -> dict:
    return state.get(key) or {}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for Seed/Advance authoring without mutating inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    placements = _rows(after, "placements")
    for pid, versions in placements.items():
        if not versions:
            raise ValueError(f"placement {pid} has no versions; a version chain needs at least v1")
        order = sorted(versions, key=lambda v: v["placement_version"])
        if order[0]["placement_version"] != 1 or order[0]["status"] != "ISSUED" or order[0]["supersedes_version"] is not None:
            raise ValueError(
                f"placement {pid} version 1 must be ISSUED with supersedes_version null; "
                f"got status {order[0]['status']!r} and supersedes_version {order[0]['supersedes_version']!r}"
            )
        for prev, cur in zip(order, order[1:]):
            if cur["supersedes_version"] != prev["placement_version"]:
                raise ValueError(
                    f"placement {pid} v{cur['placement_version']} must set supersedes_version to "
                    f"v{prev['placement_version']}, not {cur['supersedes_version']!r}"
                )
            if prev["status"] == "WITHDRAWN":
                raise ValueError(
                    f"placement {pid} v{prev['placement_version']} is WITHDRAWN and terminal; "
                    f"v{cur['placement_version']} is not allowed"
                )
        for v in order:
            if v["grower_id"] != GROWER_ID:
                raise ValueError(
                    f"placement {pid} v{v['placement_version']} grower_id {v['grower_id']!r} must be {GROWER_ID}"
                )
            if not v["house_ids"] or any(h not in HOUSE_IDS for h in v["house_ids"]):
                raise ValueError(
                    f"placement {pid} v{v['placement_version']} house_ids {v['house_ids']!r} must be a "
                    f"non-empty subset of HOUSE-1, HOUSE-2, HOUSE-3, HOUSE-4"
                )
            if v["status"] == "WITHDRAWN" and not (v["withdrawal_reason"] or "").strip():
                raise ValueError(
                    f"placement {pid} v{v['placement_version']} is WITHDRAWN so withdrawal_reason must be non-empty"
                )

    tickets = _rows(after, "tickets")
    for tid, versions in tickets.items():
        if not versions:
            raise ValueError(f"ticket {tid} has no versions; a version chain needs at least v1")
        order = sorted(versions, key=lambda v: v["ticket_version"])
        if order[0]["ticket_version"] != 1 or order[0]["status"] != "DELIVERED" or order[0]["supersedes_version"] is not None:
            raise ValueError(
                f"ticket {tid} version 1 must be DELIVERED with supersedes_version null; "
                f"got status {order[0]['status']!r}"
            )
        for prev, cur in zip(order, order[1:]):
            if cur["supersedes_version"] != prev["ticket_version"]:
                raise ValueError(
                    f"ticket {tid} v{cur['ticket_version']} must set supersedes_version to "
                    f"v{prev['ticket_version']}, not {cur['supersedes_version']!r}"
                )
            if prev["status"] == "VOID":
                raise ValueError(
                    f"ticket {tid} v{prev['ticket_version']} is VOID and terminal; "
                    f"v{cur['ticket_version']} is not allowed"
                )
            if cur["delivery_date"] != prev["delivery_date"] or cur["delivered_at"] != prev["delivered_at"]:
                raise ValueError(
                    f"ticket {tid} v{cur['ticket_version']} must preserve delivery_date "
                    f"{prev['delivery_date']} and delivered_at {prev['delivered_at']}"
                )
        for v in order:
            if v["grower_id"] != GROWER_ID:
                raise ValueError(
                    f"ticket {tid} v{v['ticket_version']} grower_id {v['grower_id']!r} must be {GROWER_ID}"
                )
            if v["medication_code"] is None and v["withdrawal_days"] != 0:
                raise ValueError(
                    f"ticket {tid} v{v['ticket_version']} is non-medicated, so withdrawal_days must be 0, "
                    f"not {v['withdrawal_days']}"
                )
            if not v["house_ids"] or any(h not in HOUSE_IDS for h in v["house_ids"]):
                raise ValueError(
                    f"ticket {tid} v{v['ticket_version']} house_ids {v['house_ids']!r} must be a "
                    f"non-empty subset of HOUSE-1, HOUSE-2, HOUSE-3, HOUSE-4"
                )

    settlements = _rows(after, "settlements")
    for sid, versions in settlements.items():
        if not versions:
            raise ValueError(f"settlement {sid} has no versions; a version chain needs at least v1")
        order = sorted(versions, key=lambda v: v["settlement_version"])
        if order[0]["settlement_version"] != 1 or order[0]["status"] != "FINAL" or order[0]["supersedes_version"] is not None:
            raise ValueError(
                f"settlement {sid} version 1 must be FINAL with supersedes_version null; "
                f"got status {order[0]['status']!r}"
            )
        for prev, cur in zip(order, order[1:]):
            if cur["supersedes_version"] != prev["settlement_version"]:
                raise ValueError(
                    f"settlement {sid} v{cur['settlement_version']} must set supersedes_version to "
                    f"v{prev['settlement_version']}, not {cur['supersedes_version']!r}"
                )
            if prev["status"] == "VOID":
                raise ValueError(
                    f"settlement {sid} v{prev['settlement_version']} is VOID and terminal; "
                    f"v{cur['settlement_version']} is not allowed"
                )
            if cur["settlement_date"] != prev["settlement_date"]:
                raise ValueError(
                    f"settlement {sid} v{cur['settlement_version']} must preserve settlement_date "
                    f"{prev['settlement_date']}"
                )
        for v in order:
            if v["grower_id"] != GROWER_ID:
                raise ValueError(
                    f"settlement {sid} v{v['settlement_version']} grower_id {v['grower_id']!r} must be {GROWER_ID}"
                )

    for rid, rec in _rows(after, "chick_receipts").items():
        versions = placements.get(rec["placement_id"]) or []
        match = [v for v in versions if v["placement_version"] == rec["placement_version"]]
        if not match:
            raise ValueError(
                f"chick placement receipt {rid} cites placement {rec['placement_id']} "
                f"v{rec['placement_version']}, which is not stored"
            )
        source = match[0]
        if source["flock_id"] != rec["flock_id"]:
            raise ValueError(
                f"chick placement receipt {rid} flock_id {rec['flock_id']!r} must equal the placement "
                f"flock {source['flock_id']!r}"
            )
        houses = sorted(hc["house_id"] for hc in rec["house_counts"])
        if houses != sorted(source["house_ids"]):
            raise ValueError(
                f"chick placement receipt {rid} house_counts {houses} must cover exactly the placement "
                f"houses {sorted(source['house_ids'])}"
            )
        total = sum(hc["bird_count"] for hc in rec["house_counts"])
        if total > source["bird_count"]:
            raise ValueError(
                f"chick placement receipt {rid} counts sum to {total}, above the placed bird_count "
                f"{source['bird_count']}"
            )
        if _ny_date_of(rec["placed_at"]).isoformat() < source["placement_date"]:
            raise ValueError(
                f"chick placement receipt {rid} placed_at {rec['placed_at']} is before placement_date "
                f"{source['placement_date']}"
            )

    for rid, rec in _rows(after, "feed_receipts").items():
        versions = tickets.get(rec["ticket_id"]) or []
        match = [v for v in versions if v["ticket_version"] == rec["ticket_version"]]
        if not match:
            raise ValueError(
                f"feed receipt {rid} cites ticket {rec['ticket_id']} v{rec['ticket_version']}, which is not stored"
            )
        source = match[0]
        if source["status"] == "VOID":
            raise ValueError(
                f"feed receipt {rid} cites ticket {rec['ticket_id']} v{rec['ticket_version']}, which is VOID"
            )
        houses = sorted(hs["house_id"] for hs in rec["house_splits"])
        if houses != sorted(source["house_ids"]):
            raise ValueError(
                f"feed receipt {rid} house_splits {houses} must cover exactly the ticket houses "
                f"{sorted(source['house_ids'])}"
            )
        split_total = sum(_dec(hs["tons"]) for hs in rec["house_splits"])
        if split_total.quantize(Decimal("0.000001")) != _dec(rec["received_tons"]).quantize(Decimal("0.000001")):
            raise ValueError(
                f"feed receipt {rid} received_tons {rec['received_tons']} must equal the house split sum {split_total}"
            )
        if split_total > _dec(source["quantity_tons"]):
            raise ValueError(
                f"feed receipt {rid} received_tons {split_total} exceeds the ticket quantity_tons "
                f"{source['quantity_tons']}"
            )

    for rid, rec in _rows(after, "evidence").items():
        chains = [v for versions in placements.values() for v in versions if v["flock_id"] == rec["flock_id"]]
        if not chains:
            raise ValueError(
                f"evidence {rid} names flock {rec['flock_id']!r}, which has no received placement"
            )
        source = max(chains, key=lambda v: (v["placement_date"], v["placement_version"]))
        if rec["house_id"] not in source["house_ids"]:
            raise ValueError(
                f"evidence {rid} house_id {rec['house_id']!r} must be one of the placement houses "
                f"{source['house_ids']}"
            )
        if rec["evidence_date"] < source["placement_date"]:
            raise ValueError(
                f"evidence {rid} evidence_date {rec['evidence_date']} is before placement_date "
                f"{source['placement_date']}"
            )

    reports = _rows(after, "status_reports")
    current_by_week = {}
    for rid, versions in reports.items():
        if not versions:
            raise ValueError(f"status report {rid} has no versions; a version chain needs at least v1")
        order = sorted(versions, key=lambda v: v["report_version"])
        if order[0]["report_version"] != 1 or order[0]["status"] != "FINAL" or order[0]["supersedes_version"] is not None:
            raise ValueError(
                f"status report {rid} version 1 must be FINAL with supersedes_version null; "
                f"got status {order[0]['status']!r}"
            )
        for prev, cur in zip(order, order[1:]):
            if cur["supersedes_version"] != prev["report_version"]:
                raise ValueError(
                    f"status report {rid} v{cur['report_version']} must set supersedes_version to "
                    f"v{prev['report_version']}, not {cur['supersedes_version']!r}"
                )
            if prev["status"] == "VOID":
                raise ValueError(
                    f"status report {rid} v{prev['report_version']} is VOID and terminal; "
                    f"v{cur['report_version']} is not allowed"
                )
            if cur["week_ending_date"] != prev["week_ending_date"]:
                raise ValueError(
                    f"status report {rid} v{cur['report_version']} must preserve week_ending_date "
                    f"{prev['week_ending_date']}"
                )
        for v in order:
            if v["live_bird_count"] != v["placed_bird_count"] - v["mortality_to_date"]:
                raise ValueError(
                    f"status report {rid} v{v['report_version']} live_bird_count {v['live_bird_count']} must equal "
                    f"placed_bird_count {v['placed_bird_count']} minus mortality_to_date {v['mortality_to_date']}"
                )
            if date.fromisoformat(v["week_ending_date"]).weekday() != 6:
                raise ValueError(
                    f"status report {rid} v{v['report_version']} week_ending_date {v['week_ending_date']} "
                    f"must be a Sunday"
                )
        head = order[-1]
        if head["status"] != "VOID":
            key = (head["flock_id"], head["week_ending_date"])
            if key in current_by_week:
                raise ValueError(
                    f"flock {key[0]} already has current status report {current_by_week[key]} for week ending "
                    f"{key[1]}; report {rid} would duplicate it"
                )
            current_by_week[key] = rid

    for aid, rec in _rows(after, "settlement_acceptances").items():
        versions = settlements.get(rec["settlement_id"]) or []
        match = [v for v in versions if v["settlement_version"] == rec["settlement_version"]]
        if not match:
            raise ValueError(
                f"settlement acceptance {aid} cites settlement {rec['settlement_id']} "
                f"v{rec['settlement_version']}, which is not stored"
            )
        if match[0]["status"] == "VOID":
            raise ValueError(
                f"settlement acceptance {aid} cites settlement {rec['settlement_id']} "
                f"v{rec['settlement_version']}, which is VOID"
            )

    # committed history: received wire versions are immutable, local records only void
    wire_pairs = [
        ("placements", "placement_id", "placement_version"),
        ("tickets", "ticket_id", "ticket_version"),
        ("settlements", "settlement_id", "settlement_version"),
        ("status_reports", "report_id", "report_version"),
    ]
    for key, id_field, version_field in wire_pairs:
        after_rows = _rows(after, key)
        for chain_id, versions in _rows(before, key).items():
            after_chain = after_rows.get(chain_id) or []
            after_index = {(row[version_field]): row for row in after_chain}
            for row in versions:
                got = after_index.get(row[version_field])
                if got is None or got != row:
                    raise ValueError(
                        f"/{key}/{chain_id} {id_field} {chain_id} {version_field} {row[version_field]} "
                        f"is already committed history and cannot be removed or changed"
                    )

    mutable = {"status", "void_reason"}
    for key, id_field in [
        ("chick_receipts", "receipt_id"),
        ("feed_receipts", "receipt_id"),
        ("evidence", "evidence_id"),
        ("settlement_acceptances", "acceptance_id"),
    ]:
        after_rows = _rows(after, key)
        for row_id, row in _rows(before, key).items():
            got = after_rows.get(row_id)
            if got is None:
                raise ValueError(f"/{key}/{row_id} {id_field} {row_id} cannot be deleted; void it instead")
            if {k: v for k, v in row.items() if k not in mutable} != {
                k: v for k, v in got.items() if k not in mutable
            }:
                raise ValueError(
                    f"/{key}/{row_id} {id_field} {row_id} fields other than status and void_reason are "
                    f"immutable once recorded"
                )
            if row["status"] == "VOID" and got["status"] != "VOID":
                raise ValueError(f"/{key}/{row_id} {id_field} {row_id} is VOID and cannot be reactivated")
            if got["status"] == "VOID" and not (got.get("void_reason") or "").strip():
                raise ValueError(
                    f"/{key}/{row_id} {id_field} {row_id} is VOID so void_reason must be non-empty"
                )

    if mode == "advance":
        for key in (
            "chick_receipts",
            "feed_receipts",
            "evidence",
            "status_drafts",
            "status_reports",
            "settlement_acceptances",
        ):
            if _rows(before, key) != _rows(after, key):
                raise ValueError(
                    f"advance mode may not change /{key}; received wires are external effects, "
                    f"grower records are operator outcomes"
                )


# --------------------------------------------------------------------------
# the environment
# --------------------------------------------------------------------------
class WillowBendFarm:
    """Contract broiler grower manager console for Willow Bend Farm (GROWER-0142)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _today(self) -> date:
        return self._now().astimezone(NY).date()

    @staticmethod
    def _current_placement_of(versions: List[ReceivedPlacementOrder]):
        if not versions:
            return None
        head = max(versions, key=lambda v: v.placement_version)
        return None if head.status == "WITHDRAWN" else head

    @staticmethod
    def _current_ticket_of(versions: List[ReceivedFeedDeliveryTicket]):
        if not versions:
            return None
        head = max(versions, key=lambda v: v.ticket_version)
        return None if head.status == "VOID" else head

    @staticmethod
    def _current_settlement_of(versions: List[ReceivedSettlementStatement]):
        if not versions:
            return None
        head = max(versions, key=lambda v: v.settlement_version)
        return None if head.status == "VOID" else head

    @staticmethod
    def _current_report_of(versions: List[FlockStatusReport]):
        if not versions:
            return None
        head = max(versions, key=lambda v: v.report_version)
        return None if head.status == "VOID" else head

    def _flock_placement_chain(self, flock_id: str) -> List[ReceivedPlacementOrder]:
        ids = [
            pid
            for pid, versions in self.config.placements.items()
            if versions and versions[0].flock_id == flock_id
        ]
        if not ids:
            return []
        ids.sort(key=lambda pid: (self.config.placements[pid][0].placement_date, pid))
        return self.config.placements[ids[-1]]

    def _flock_placement(self, flock_id: str):
        chain = self._flock_placement_chain(flock_id)
        return self._current_placement_of(chain) if chain else None

    def _chick_receipt_current(self, rec: ChickPlacementReceipt) -> bool:
        if rec.status != "ACTIVE":
            return False
        current = self._current_placement_of(self.config.placements.get(rec.placement_id, []))
        return current is not None and current.placement_version == rec.placement_version

    def _feed_receipt_current(self, rec: FeedReceipt) -> bool:
        if rec.status != "ACTIVE":
            return False
        current = self._current_ticket_of(self.config.tickets.get(rec.ticket_id, []))
        return current is not None and current.ticket_version == rec.ticket_version

    def _acceptance_current(self, rec: SettlementAcceptance) -> bool:
        if rec.status != "ACTIVE":
            return False
        current = self._current_settlement_of(self.config.settlements.get(rec.settlement_id, []))
        return current is not None and current.settlement_version == rec.settlement_version

    def _alloc_id(self, counter_name: str, prefix: str, taken) -> tuple:
        seq = getattr(self.config, counter_name) + 1
        while f"{prefix}-{seq:04d}" in taken:
            seq += 1
        return seq, f"{prefix}-{seq:04d}"

    # -- placement import ---------------------------------------------------
    @tool
    def import_placement_order(
        self,
        placement_id: str,
        placement_version: int,
        status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"],
        supersedes_version: Optional[int],
        withdrawal_reason: Optional[str],
        flock_id: str,
        grower_id: str,
        house_ids: List[str],
        placement_date: DateField,
        bird_count: int,
        breed_code: str,
        sex: Literal["MALE", "FEMALE", "MIXED"],
        hatch_date: DateField,
        target_age_days: int,
        target_live_weight_lb: float,
        issued_at: DateTimeField,
    ) -> dict:
        """Receive one NanticokePoultry placement-order wire version and store it immutably.

        Args:
            placement_id: Placement wire identifier; versions of the same id form one chain.
            placement_version: Producer version number; v1 is the first wire for an id.
            status: ISSUED (v1 only), CORRECTED (pre-placement correction) or WITHDRAWN (terminal).
            supersedes_version: null on v1, otherwise the version being superseded.
            withdrawal_reason: Required non-empty text only when status is WITHDRAWN, else null.
            flock_id: Flock identity carried on the placement.
            grower_id: Must be GROWER-0142 for Willow Bend Farm.
            house_ids: Non-empty unique subset of HOUSE-1 through HOUSE-4.
            placement_date: America/New_York calendar date chicks are placed (YYYY-MM-DD).
            bird_count: Placed bird count in integer head.
            breed_code: Breed code such as ROSS-708.
            sex: MALE, FEMALE or MIXED.
            hatch_date: Hatch calendar date (YYYY-MM-DD).
            target_age_days: Target harvest age in days from placement_date.
            target_live_weight_lb: Target live weight in decimal lb.
            issued_at: Timezone-aware ISO 8601 instant; must not be after current_time.

        Returns:
            The complete stored wire object with is_current true only when this is the highest stored
            version and it is not WITHDRAWN; a WITHDRAWN placement id has no current version.
        """
        try:
            pid = _str_arg(placement_id, "placement_id")
            version = _int_arg(placement_version, "placement_version", minimum=0, strictly_greater=True)
            if status not in ("ISSUED", "CORRECTED", "WITHDRAWN"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"status {status!r} is not one of ISSUED, CORRECTED, WITHDRAWN.",
                    "status",
                )
            supersedes = (
                None
                if supersedes_version is None
                else _int_arg(supersedes_version, "supersedes_version", minimum=0, strictly_greater=True)
            )
            reason = _opt_reason_arg(withdrawal_reason, "withdrawal_reason")
            flock = _str_arg(flock_id, "flock_id")
            grower = _str_arg(grower_id, "grower_id")
            if grower != GROWER_ID:
                raise _Refusal(
                    "GROWER_MISMATCH",
                    f"grower_id {grower!r} is not this grower; Willow Bend Farm is {GROWER_ID}.",
                    "grower_id",
                )
            houses = _house_ids_arg(house_ids, "house_ids")
            pdate = _date_arg(placement_date, "placement_date")
            birds = _int_arg(bird_count, "bird_count", minimum=0, strictly_greater=True)
            breed = _str_arg(breed_code, "breed_code")
            if sex not in ("MALE", "FEMALE", "MIXED"):
                raise _Refusal(
                    "INVALID_ARGUMENT", f"sex {sex!r} is not one of MALE, FEMALE, MIXED.", "sex"
                )
            hdate = _date_arg(hatch_date, "hatch_date")
            target_age = _int_arg(target_age_days, "target_age_days", minimum=0, strictly_greater=True)
            target_weight = _num_arg(target_live_weight_lb, "target_live_weight_lb", minimum=0, strictly_greater=True)
            issued = _dt_arg(issued_at, "issued_at")
            if _parse_dt(issued) > self._now():
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"issued_at {issued} is after current_time {self.config.current_time}.",
                    "issued_at",
                )
            if status == "WITHDRAWN":
                if reason is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "withdrawal_reason must be non-empty when status is WITHDRAWN.",
                        "withdrawal_reason",
                    )
            else:
                if reason is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"withdrawal_reason must be null when status is {status}.",
                        "withdrawal_reason",
                    )

            record = ReceivedPlacementOrder(
                placement_id=pid,
                placement_version=version,
                status=status,
                supersedes_version=supersedes,
                withdrawal_reason=reason,
                flock_id=flock,
                grower_id=grower,
                house_ids=houses,
                placement_date=pdate,
                bird_count=birds,
                breed_code=breed,
                sex=sex,
                hatch_date=hdate,
                target_age_days=target_age,
                target_live_weight_lb=target_weight,
                issued_at=issued,
            )

            versions = self.config.placements.get(pid, [])
            stored = [v for v in versions if v.placement_version == version]
            if stored:
                if stored[0].model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Placement {pid} v{version} was already received with an identical payload.",
                        "placement_version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Placement {pid} v{version} was already received with a different payload; "
                    f"send a higher placement_version instead.",
                    "placement_version",
                )
            if versions:
                highest = max(v.placement_version for v in versions)
                if version <= highest:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"placement_version {version} must be higher than the stored version {highest}.",
                        "placement_version",
                    )
                current = self._current_placement_of(versions)
                if current is None:
                    raise _Refusal(
                        "TERMINAL_VERSION",
                        f"Placement {pid} is WITHDRAWN and terminal; a new placement needs a new placement_id.",
                        "placement_id",
                    )
                if status == "ISSUED":
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"status ISSUED is only valid for version 1; send CORRECTED or WITHDRAWN.",
                        "status",
                    )
                if supersedes != current.placement_version:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"supersedes_version {supersedes} must be the current version "
                        f"{current.placement_version} of placement {pid}.",
                        "supersedes_version",
                    )
                if _parse_dt(issued) < _parse_dt(current.issued_at):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"issued_at {issued} is before the superseded version issued_at {current.issued_at}.",
                        "issued_at",
                    )
                if status == "CORRECTED" and _ny_date_of(issued).isoformat() >= pdate:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"A correction must be issued before placement_date {pdate}; issued_at {issued} falls on "
                        f"or after it, so report discrepancies in the weekly flock-status report instead.",
                        "issued_at",
                    )
            else:
                if version != 1:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"Placement {pid} has no stored versions, so the first wire must be placement_version 1.",
                        "placement_version",
                    )
                if status != "ISSUED":
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"Version 1 must be ISSUED, not {status}.",
                        "status",
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "supersedes_version must be null for version 1.",
                        "supersedes_version",
                    )

            self.config.placements[pid] = versions + [record]
            payload = record.model_dump()
            payload["is_current"] = (self._current_placement_of(self.config.placements[pid]) is record)
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    # -- feed delivery ticket import ---------------------------------------
    @tool
    def import_feed_delivery_ticket(
        self,
        ticket_id: str,
        ticket_version: int,
        status: Literal["DELIVERED", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
        replaces_ticket_id: Optional[str],
        void_reason: Optional[str],
        order_id: str,
        order_version: int,
        flock_id: str,
        grower_id: str,
        house_ids: List[str],
        ration_code: str,
        quantity_tons: float,
        medication_code: Optional[str],
        withdrawal_days: int,
        delivery_date: DateField,
        delivered_at: DateTimeField,
        truck_id: str,
        driver_id: str,
        issued_at: DateTimeField,
    ) -> dict:
        """Receive one BroadCreekFeedMill delivery-ticket wire version and store it immutably.

        Args:
            ticket_id: Delivery-ticket wire identifier; versions of the same id form one chain.
            ticket_version: Producer version number; v1 is the first wire for an id.
            status: DELIVERED (v1 only), CORRECTED (quantity, ration, medication or withdrawal change)
                or VOID (terminal).
            supersedes_version: null on v1, otherwise the version being superseded.
            replaces_ticket_id: null unless this new ticket_id replaces an existing VOID ticket.
            void_reason: Required non-empty text only when status is VOID, else null.
            order_id: Cited feed-order identifier; preserved verbatim, not validated by the grower.
            order_version: Cited feed-order version; preserved verbatim, not validated.
            flock_id: Flock receiving the feed; must have a received placement.
            grower_id: Must be GROWER-0142.
            house_ids: Non-empty unique subset of HOUSE-1 through HOUSE-4.
            ration_code: Ration code carried from the mill ticket, e.g. STARTER-2.
            quantity_tons: Dispatched feed quantity in decimal US short tons, greater than 0.
            medication_code: Medication code or null for non-medicated feed.
            withdrawal_days: 0 when medication_code is null, otherwise a non-negative day count.
            delivery_date: America/New_York delivery calendar date (YYYY-MM-DD).
            delivered_at: Timezone-aware ISO 8601 instant of mill delivery.
            truck_id: Mill truck identifier, preserved verbatim.
            driver_id: Mill driver identifier, preserved verbatim.
            issued_at: Timezone-aware ISO 8601 instant; must not be after current_time.

        Returns:
            The complete stored wire object with is_current true only when this is the highest stored
            version and it is not VOID; a VOID terminal ticket id has no current version.
        """
        try:
            tid = _str_arg(ticket_id, "ticket_id")
            version = _int_arg(ticket_version, "ticket_version", minimum=0, strictly_greater=True)
            if status not in ("DELIVERED", "CORRECTED", "VOID"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"status {status!r} is not one of DELIVERED, CORRECTED, VOID.",
                    "status",
                )
            supersedes = (
                None
                if supersedes_version is None
                else _int_arg(supersedes_version, "supersedes_version", minimum=0, strictly_greater=True)
            )
            replaces = _opt_str_arg(replaces_ticket_id, "replaces_ticket_id")
            reason = _opt_reason_arg(void_reason, "void_reason")
            order = _str_arg(order_id, "order_id")
            order_ver = _int_arg(order_version, "order_version", minimum=0, strictly_greater=True)
            flock = _str_arg(flock_id, "flock_id")
            grower = _str_arg(grower_id, "grower_id")
            if grower != GROWER_ID:
                raise _Refusal(
                    "GROWER_MISMATCH",
                    f"grower_id {grower!r} is not this grower; Willow Bend Farm is {GROWER_ID}.",
                    "grower_id",
                )
            houses = _house_ids_arg(house_ids, "house_ids")
            ration = _str_arg(ration_code, "ration_code")
            tons = _num_arg(quantity_tons, "quantity_tons", minimum=0, strictly_greater=True)
            medication = _opt_str_arg(medication_code, "medication_code")
            days = _int_arg(withdrawal_days, "withdrawal_days", minimum=0)
            if medication is None and days != 0:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"medication_code is null, so withdrawal_days must be 0, not {days}.",
                    "withdrawal_days",
                )
            ddate = _date_arg(delivery_date, "delivery_date")
            dat = _dt_arg(delivered_at, "delivered_at")
            truck = _str_arg(truck_id, "truck_id")
            driver = _str_arg(driver_id, "driver_id")
            issued = _dt_arg(issued_at, "issued_at")
            if _parse_dt(issued) > self._now():
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"issued_at {issued} is after current_time {self.config.current_time}.",
                    "issued_at",
                )
            chain = self._flock_placement_chain(flock)
            if not chain:
                raise _Refusal(
                    "UNKNOWN_FLOCK",
                    f"No received placement for flock {flock}; the grower cannot hold a ticket for an unplaced flock.",
                    "flock_id",
                )
            if self._current_placement_of(chain) is None:
                raise _Refusal(
                    "PLACEMENT_WITHDRAWN",
                    f"The placement for flock {flock} is WITHDRAWN, so no feed ticket can be received for it.",
                    "flock_id",
                )
            if status == "VOID":
                if reason is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT", "void_reason must be non-empty when status is VOID.", "void_reason"
                    )
            elif reason is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT", f"void_reason must be null when status is {status}.", "void_reason"
                )
            if version != 1 and replaces is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "replaces_ticket_id belongs to the first version of a replacement ticket_id only.",
                    "replaces_ticket_id",
                )
            if replaces is not None:
                replaced_versions = self.config.tickets.get(replaces, [])
                if not replaced_versions:
                    raise _Refusal(
                        "UNKNOWN_RECORD",
                        f"replaces_ticket_id {replaces!r} does not name a received ticket.",
                        "replaces_ticket_id",
                    )
                if replaced_versions[-1].status != "VOID":
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"replaces_ticket_id {replaces!r} is not VOID; only a voided ticket may be replaced.",
                        "replaces_ticket_id",
                    )
                if any(v.grower_id != GROWER_ID for v in replaced_versions):
                    raise _Refusal(
                        "GROWER_MISMATCH",
                        f"replaces_ticket_id {replaces!r} was issued for another grower.",
                        "replaces_ticket_id",
                    )

            record = ReceivedFeedDeliveryTicket(
                ticket_id=tid,
                ticket_version=version,
                status=status,
                supersedes_version=supersedes,
                replaces_ticket_id=replaces,
                void_reason=reason,
                order_id=order,
                order_version=order_ver,
                flock_id=flock,
                grower_id=grower,
                house_ids=houses,
                ration_code=ration,
                quantity_tons=tons,
                medication_code=medication,
                withdrawal_days=days,
                delivery_date=ddate,
                delivered_at=dat,
                truck_id=truck,
                driver_id=driver,
                issued_at=issued,
            )

            versions = self.config.tickets.get(tid, [])
            stored = [v for v in versions if v.ticket_version == version]
            if stored:
                if stored[0].model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Ticket {tid} v{version} was already received with an identical payload.",
                        "ticket_version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Ticket {tid} v{version} was already received with a different payload; "
                    f"send a higher ticket_version instead.",
                    "ticket_version",
                )
            if versions:
                highest = max(v.ticket_version for v in versions)
                if version <= highest:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"ticket_version {version} must be higher than the stored version {highest}.",
                        "ticket_version",
                    )
                current = self._current_ticket_of(versions)
                if current is None:
                    raise _Refusal(
                        "TERMINAL_VERSION",
                        f"Ticket {tid} is VOID and terminal; recovery needs a new ticket_id whose "
                        f"replaces_ticket_id names {tid}.",
                        "ticket_id",
                    )
                if status == "DELIVERED":
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "status DELIVERED is only valid for version 1; send CORRECTED or VOID.",
                        "status",
                    )
                if supersedes != current.ticket_version:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"supersedes_version {supersedes} must be the current version "
                        f"{current.ticket_version} of ticket {tid}.",
                        "supersedes_version",
                    )
                if _parse_dt(issued) < _parse_dt(current.issued_at):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"issued_at {issued} is before the superseded version issued_at {current.issued_at}.",
                        "issued_at",
                    )
                if ddate != current.delivery_date or dat != current.delivered_at:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"A new version must preserve delivery_date {current.delivery_date} and delivered_at "
                        f"{current.delivered_at}; a wrong delivery date is VOIDed and replaced under a new ticket_id.",
                        "delivery_date",
                    )
                if status == "CORRECTED":
                    if replaces is not None:
                        raise _Refusal(
                            "INVALID_ARGUMENT",
                            "replaces_ticket_id must be null on a CORRECTED version of the same ticket_id.",
                            "replaces_ticket_id",
                        )
            else:
                if version != 1:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"Ticket {tid} has no stored versions, so the first wire must be ticket_version 1.",
                        "ticket_version",
                    )
                if status != "DELIVERED":
                    raise _Refusal(
                        "INVALID_ARGUMENT", f"Version 1 must be DELIVERED, not {status}.", "status"
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "supersedes_version must be null for version 1.",
                        "supersedes_version",
                    )

            self.config.tickets[tid] = versions + [record]
            payload = record.model_dump()
            payload["is_current"] = (self._current_ticket_of(self.config.tickets[tid]) is record)
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    # -- settlement statement import ---------------------------------------
    @tool
    def import_settlement_statement(
        self,
        settlement_id: str,
        settlement_version: int,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
        flock_id: str,
        grower_id: str,
        placement_id: str,
        placement_version: int,
        birds_placed: int,
        birds_processed: int,
        live_weight_lb: float,
        feed_tons: float,
        feed_conversion_ratio: float,
        base_rate_usd_per_live_lb: float,
        performance_adjustment_usd: float,
        total_amount_usd: float,
        settlement_date: DateField,
        result_id: str,
        result_version: int,
        issued_at: DateTimeField,
    ) -> dict:
        """Receive one NanticokePoultry settlement-statement wire version and store it immutably.

        Args:
            settlement_id: Settlement wire identifier; versions of the same id form one chain.
            settlement_version: Producer version number; v1 is the first wire for an id.
            status: FINAL (v1 only), CORRECTED or VOID (terminal).
            supersedes_version: null on v1, otherwise the version being superseded.
            flock_id: Settled flock identity.
            grower_id: Must be GROWER-0142.
            placement_id: Cited placement identifier; preserved verbatim.
            placement_version: Cited placement version; preserved verbatim.
            birds_placed: Placed bird count in integer head.
            birds_processed: Processed bird count in integer head.
            live_weight_lb: Live weight in decimal lb, greater than 0.
            feed_tons: Feed delivered through harvest in decimal US short tons.
            feed_conversion_ratio: lb feed per lb live weight to 3 decimals; must equal
                feed_tons * 2000 / live_weight_lb rounded half-up.
            base_rate_usd_per_live_lb: USD per live lb to 4 decimals, greater than 0.
            performance_adjustment_usd: Performance adjustment in USD, may be negative.
            total_amount_usd: USD to 2 decimals; must equal live_weight_lb * base rate plus adjustment.
            settlement_date: America/New_York settlement calendar date (YYYY-MM-DD).
            result_id: Cited processing-result identifier; preserved verbatim, not validated.
            result_version: Cited processing-result version; preserved verbatim, not validated.
            issued_at: Timezone-aware ISO 8601 instant; must not be after current_time.

        Returns:
            The complete stored wire object with is_current true only when this is the highest stored
            version and it is not VOID; a VOID terminal settlement id has no current version.
        """
        try:
            sid = _str_arg(settlement_id, "settlement_id")
            version = _int_arg(settlement_version, "settlement_version", minimum=0, strictly_greater=True)
            if status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"status {status!r} is not one of FINAL, CORRECTED, VOID.",
                    "status",
                )
            supersedes = (
                None
                if supersedes_version is None
                else _int_arg(supersedes_version, "supersedes_version", minimum=0, strictly_greater=True)
            )
            flock = _str_arg(flock_id, "flock_id")
            grower = _str_arg(grower_id, "grower_id")
            if grower != GROWER_ID:
                raise _Refusal(
                    "GROWER_MISMATCH",
                    f"grower_id {grower!r} is not this grower; Willow Bend Farm is {GROWER_ID}.",
                    "grower_id",
                )
            pid = _str_arg(placement_id, "placement_id")
            pver = _int_arg(placement_version, "placement_version", minimum=0, strictly_greater=True)
            placed = _int_arg(birds_placed, "birds_placed", minimum=0)
            processed = _int_arg(birds_processed, "birds_processed", minimum=0)
            live = _num_arg(live_weight_lb, "live_weight_lb", minimum=0, strictly_greater=True)
            tons = _num_arg(feed_tons, "feed_tons", minimum=0)
            fcr = _num_arg(feed_conversion_ratio, "feed_conversion_ratio", minimum=0)
            rate = _num_arg(base_rate_usd_per_live_lb, "base_rate_usd_per_live_lb", minimum=0, strictly_greater=True)
            adjustment = _num_arg(performance_adjustment_usd, "performance_adjustment_usd")
            total = _num_arg(total_amount_usd, "total_amount_usd")
            sdate = _date_arg(settlement_date, "settlement_date")
            result = _str_arg(result_id, "result_id")
            rver = _int_arg(result_version, "result_version", minimum=0, strictly_greater=True)
            issued = _dt_arg(issued_at, "issued_at")
            if _parse_dt(issued) > self._now():
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"issued_at {issued} is after current_time {self.config.current_time}.",
                    "issued_at",
                )

            expected_fcr = (_dec(tons) * Decimal(2000) / _dec(live)).quantize(
                Decimal("0.001"), rounding=ROUND_HALF_UP
            )
            if expected_fcr != _dec(fcr).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP):
                raise _Refusal(
                    "ARITHMETIC_MISMATCH",
                    f"feed_conversion_ratio {fcr} must equal feed_tons * 2000 / live_weight_lb = {expected_fcr} "
                    f"(3 decimals, half-up).",
                    "feed_conversion_ratio",
                )
            expected_total = (_dec(live) * _dec(rate) + _dec(adjustment)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if expected_total != _dec(total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):
                raise _Refusal(
                    "ARITHMETIC_MISMATCH",
                    f"total_amount_usd {total} must equal live_weight_lb * base_rate_usd_per_live_lb + "
                    f"performance_adjustment_usd = {expected_total} (2 decimals, half-up).",
                    "total_amount_usd",
                )

            record = ReceivedSettlementStatement(
                settlement_id=sid,
                settlement_version=version,
                status=status,
                supersedes_version=supersedes,
                flock_id=flock,
                grower_id=grower,
                placement_id=pid,
                placement_version=pver,
                birds_placed=placed,
                birds_processed=processed,
                live_weight_lb=live,
                feed_tons=tons,
                feed_conversion_ratio=fcr,
                base_rate_usd_per_live_lb=rate,
                performance_adjustment_usd=adjustment,
                total_amount_usd=total,
                settlement_date=sdate,
                result_id=result,
                result_version=rver,
                issued_at=issued,
            )

            versions = self.config.settlements.get(sid, [])
            stored = [v for v in versions if v.settlement_version == version]
            if stored:
                if stored[0].model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Settlement {sid} v{version} was already received with an identical payload.",
                        "settlement_version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Settlement {sid} v{version} was already received with a different payload; "
                    f"send a higher settlement_version instead.",
                    "settlement_version",
                )
            if versions:
                highest = max(v.settlement_version for v in versions)
                if version <= highest:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"settlement_version {version} must be higher than the stored version {highest}.",
                        "settlement_version",
                    )
                current = self._current_settlement_of(versions)
                if current is None:
                    raise _Refusal(
                        "TERMINAL_VERSION",
                        f"Settlement {sid} is VOID and terminal; a replacement needs a new settlement_id.",
                        "settlement_id",
                    )
                if status == "FINAL":
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "status FINAL is only valid for version 1; send CORRECTED or VOID.",
                        "status",
                    )
                if supersedes != current.settlement_version:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"supersedes_version {supersedes} must be the current version "
                        f"{current.settlement_version} of settlement {sid}.",
                        "supersedes_version",
                    )
                if _parse_dt(issued) < _parse_dt(current.issued_at):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"issued_at {issued} is before the superseded version issued_at {current.issued_at}.",
                        "issued_at",
                    )
                if sdate != current.settlement_date:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"A new version must preserve settlement_date {current.settlement_date}.",
                        "settlement_date",
                    )
            else:
                if version != 1:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"Settlement {sid} has no stored versions, so the first wire must be settlement_version 1.",
                        "settlement_version",
                    )
                if status != "FINAL":
                    raise _Refusal("INVALID_ARGUMENT", f"Version 1 must be FINAL, not {status}.", "status")
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "supersedes_version must be null for version 1.",
                        "supersedes_version",
                    )

            self.config.settlements[sid] = versions + [record]
            payload = record.model_dump()
            payload["is_current"] = (self._current_settlement_of(self.config.settlements[sid]) is record)
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    # -- chick custody ------------------------------------------------------
    @tool
    def record_chick_placement(
        self,
        placement_id: str,
        placement_version: int,
        house_counts: List[HouseCountInput],
        placed_at: DateTimeField,
        discrepancy_note: Optional[str] = None,
    ) -> dict:
        """Record the grower's custody of chicks for one current placement version.

        Args:
            placement_id: Received placement identifier.
            placement_version: Received placement version; it must be the current non-WITHDRAWN version.
            house_counts: Array of objects {house_id, bird_count} covering exactly the placement
                house_ids, each with a positive integer bird count summing to at most placement bird_count.
            placed_at: Timezone-aware ISO 8601 instant of chick custody, on or after placement_date and
                not after current_time.
            discrepancy_note: Required non-empty text when the received birds fall short of the
                placement bird_count; null or omitted when the counts match.

        Returns:
            The stored receipt with receipt_id, derived flock_id, status ACTIVE, recorded_at and
            is_current; a shortfall should also be recorded as dead-on-arrival mortality evidence.
        """
        try:
            pid = _str_arg(placement_id, "placement_id")
            version = _int_arg(placement_version, "placement_version", minimum=0, strictly_greater=True)
            placed = _dt_arg(placed_at, "placed_at")
            note = _opt_reason_arg(discrepancy_note, "discrepancy_note")
            if not isinstance(house_counts, list) or not house_counts:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "house_counts must be a non-empty array of {house_id, bird_count} objects.",
                    "house_counts",
                )
            parsed: List[HouseCount] = []
            for item in house_counts:
                if not isinstance(item, dict):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "each house_counts entry must be an object with house_id and bird_count.",
                        "house_counts",
                    )
                extra = set(item) - {"house_id", "bird_count"}
                if extra:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"house_counts entry has unsupported keys {sorted(extra)}; use house_id and bird_count.",
                        "house_counts",
                    )
                house = _house_ids_arg([item.get("house_id")], "house_counts")
                birds = _int_arg(item.get("bird_count"), "house_counts.bird_count", minimum=0, strictly_greater=True)
                if any(p.house_id == house[0] for p in parsed):
                    raise _Refusal(
                        "INVALID_ARGUMENT", f"house_counts repeats house {house[0]}.", "house_counts"
                    )
                parsed.append(HouseCount(house_id=house[0], bird_count=birds))

            versions = self.config.placements.get(pid, [])
            match = [v for v in versions if v.placement_version == version]
            if not match:
                raise _Refusal(
                    "UNKNOWN_RECORD",
                    f"Placement {pid} v{version} has not been received.",
                    "placement_version",
                )
            source = match[0]
            current = self._current_placement_of(versions)
            if current is None:
                raise _Refusal(
                    "PLACEMENT_WITHDRAWN",
                    f"Placement {pid} is WITHDRAWN and terminal, so no chick custody can be recorded for any "
                    f"of its versions; a new placement with a new placement_id and flock_id is required.",
                    "placement_version",
                )
            if current.placement_version != version:
                raise _Refusal(
                    "SOURCE_NOT_CURRENT",
                    f"Placement {pid} v{version} is not the current version (current is "
                    f"v{current.placement_version}); record custody against the current placement version.",
                    "placement_version",
                )
            if source.grower_id != GROWER_ID:
                raise _Refusal(
                    "GROWER_MISMATCH",
                    f"Placement {pid} v{version} belongs to grower {source.grower_id!r}, not {GROWER_ID}.",
                    "placement_id",
                )
            if sorted(hc.house_id for hc in parsed) != sorted(source.house_ids):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"house_counts must cover exactly the placement houses {source.house_ids}.",
                    "house_counts",
                )
            total = sum(hc.bird_count for hc in parsed)
            if total > source.bird_count:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"house_counts sum to {total}, above the placed bird_count {source.bird_count}.",
                    "house_counts",
                )
            if total < source.bird_count and note is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"house_counts sum to {total} but the placement bird_count is {source.bird_count}; "
                    f"a discrepancy_note is required and the shortfall should be recorded as mortality evidence.",
                    "discrepancy_note",
                )
            if total == source.bird_count and note is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"discrepancy_note must be null or omitted when the received count matches the "
                    f"placement bird_count {source.bird_count}.",
                    "discrepancy_note",
                )
            if _ny_date_of(placed).isoformat() < source.placement_date:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"placed_at {placed} is before placement_date {source.placement_date}.",
                    "placed_at",
                )
            if _parse_dt(placed) > self._now():
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"placed_at {placed} is after current_time {self.config.current_time}.",
                    "placed_at",
                )
            for existing in self.config.chick_receipts.values():
                if (
                    existing.status == "ACTIVE"
                    and existing.placement_id == pid
                    and existing.placement_version == version
                ):
                    raise _Refusal(
                        "CUSTODY_ALREADY_RECORDED",
                        f"Receipt {existing.receipt_id} already records chick custody for placement {pid} "
                        f"v{version}; void it first to re-record.",
                        "placement_version",
                    )

            seq, receipt_id = self._alloc_id("chick_receipt_seq", "CPR", self.config.chick_receipts)
            receipt = ChickPlacementReceipt(
                receipt_id=receipt_id,
                placement_id=pid,
                placement_version=version,
                flock_id=source.flock_id,
                grower_id=GROWER_ID,
                house_counts=parsed,
                placed_at=placed,
                discrepancy_note=note,
                status="ACTIVE",
                void_reason=None,
                recorded_at=self.config.current_time,
            )
            self.config.chick_receipt_seq = seq
            self.config.chick_receipts[receipt_id] = receipt
            payload = receipt.model_dump()
            payload["is_current"] = self._chick_receipt_current(receipt)
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    # -- feed custody -------------------------------------------------------
    @tool
    def record_feed_receipt(
        self,
        ticket_id: str,
        ticket_version: int,
        house_splits: List[HouseSplitInput],
        received_at: DateTimeField,
        shortage_damage_note: Optional[str] = None,
    ) -> dict:
        """Record the grower's bin custody of feed against one non-VOID delivery-ticket version.

        Args:
            ticket_id: Received delivery-ticket identifier.
            ticket_version: Received delivery-ticket version; it must not be VOID, and its ticket_id must
                not be a VOID terminal chain.
            house_splits: Array of objects {house_id, tons} covering exactly the ticket house_ids, each
                with a positive ton quantity no greater in total than the ticket quantity_tons.
            received_at: Timezone-aware ISO 8601 instant of bin receipt, on or after the ticket
                delivered_at and not after current_time.
            shortage_damage_note: Required non-empty text when received tons fall below the ticket
                quantity_tons; null or omitted when they match.

        Returns:
            The stored receipt with receipt_id, received_tons, derived flock_id, status ACTIVE,
            recorded_at and is_current.
        """
        try:
            tid = _str_arg(ticket_id, "ticket_id")
            version = _int_arg(ticket_version, "ticket_version", minimum=0, strictly_greater=True)
            received = _dt_arg(received_at, "received_at")
            note = _opt_reason_arg(shortage_damage_note, "shortage_damage_note")
            if not isinstance(house_splits, list) or not house_splits:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "house_splits must be a non-empty array of {house_id, tons} objects.",
                    "house_splits",
                )
            parsed: List[HouseSplit] = []
            for item in house_splits:
                if not isinstance(item, dict):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "each house_splits entry must be an object with house_id and tons.",
                        "house_splits",
                    )
                extra = set(item) - {"house_id", "tons"}
                if extra:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"house_splits entry has unsupported keys {sorted(extra)}; use house_id and tons.",
                        "house_splits",
                    )
                house = _house_ids_arg([item.get("house_id")], "house_splits")
                tons = _num_arg(item.get("tons"), "house_splits.tons", minimum=0, strictly_greater=True)
                if any(p.house_id == house[0] for p in parsed):
                    raise _Refusal(
                        "INVALID_ARGUMENT", f"house_splits repeats house {house[0]}.", "house_splits"
                    )
                parsed.append(HouseSplit(house_id=house[0], tons=tons))

            versions = self.config.tickets.get(tid, [])
            match = [v for v in versions if v.ticket_version == version]
            if not match:
                raise _Refusal(
                    "UNKNOWN_RECORD",
                    f"Ticket {tid} v{version} has not been received.",
                    "ticket_version",
                )
            source = match[0]
            if source.status == "VOID" or self._current_ticket_of(versions) is None:
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"Ticket {tid} is VOID and terminal, so feed custody cannot be recorded against any of its "
                    f"versions; record against the replacement ticket_id instead.",
                    "ticket_version",
                )
            if source.grower_id != GROWER_ID:
                raise _Refusal(
                    "GROWER_MISMATCH",
                    f"Ticket {tid} v{version} belongs to grower {source.grower_id!r}, not {GROWER_ID}.",
                    "ticket_id",
                )
            if not self._flock_placement_chain(source.flock_id):
                raise _Refusal(
                    "UNKNOWN_FLOCK",
                    f"No received placement for flock {source.flock_id}.",
                    "ticket_id",
                )
            if sorted(hs.house_id for hs in parsed) != sorted(source.house_ids):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"house_splits must cover exactly the ticket houses {source.house_ids}.",
                    "house_splits",
                )
            total = sum(_dec(hs.tons) for hs in parsed)
            if total > _dec(source.quantity_tons):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"house_splits sum to {total}, above the ticket quantity_tons {source.quantity_tons}.",
                    "house_splits",
                )
            if total < _dec(source.quantity_tons) and note is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"house_splits sum to {total} but the ticket quantity_tons is {source.quantity_tons}; "
                    f"a shortage_damage_note is required.",
                    "shortage_damage_note",
                )
            if total == _dec(source.quantity_tons) and note is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"shortage_damage_note must be null or omitted when received tons match the ticket "
                    f"quantity_tons {source.quantity_tons}.",
                    "shortage_damage_note",
                )
            if _parse_dt(received) < _parse_dt(source.delivered_at):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"received_at {received} is before the ticket delivered_at {source.delivered_at}.",
                    "received_at",
                )
            if _parse_dt(received) > self._now():
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"received_at {received} is after current_time {self.config.current_time}.",
                    "received_at",
                )
            for existing in self.config.feed_receipts.values():
                if (
                    existing.status == "ACTIVE"
                    and existing.ticket_id == tid
                    and existing.ticket_version == version
                ):
                    raise _Refusal(
                        "CUSTODY_ALREADY_RECORDED",
                        f"Receipt {existing.receipt_id} already records bin custody for ticket {tid} "
                        f"v{version}; void it first to re-record.",
                        "ticket_version",
                    )

            seq, receipt_id = self._alloc_id("feed_receipt_seq", "FR", self.config.feed_receipts)
            receipt = FeedReceipt(
                receipt_id=receipt_id,
                ticket_id=tid,
                ticket_version=version,
                flock_id=source.flock_id,
                grower_id=GROWER_ID,
                house_splits=parsed,
                received_tons=float(total.quantize(Decimal("0.000001"))),
                received_at=received,
                shortage_damage_note=note,
                status="ACTIVE",
                void_reason=None,
                recorded_at=self.config.current_time,
            )
            self.config.feed_receipt_seq = seq
            self.config.feed_receipts[receipt_id] = receipt
            payload = receipt.model_dump()
            payload["is_current"] = self._feed_receipt_current(receipt)
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    # -- flock evidence -----------------------------------------------------
    @tool
    def record_flock_evidence(
        self,
        flock_id: str,
        house_id: str,
        evidence_date: DateField,
        evidence_type: Literal["MORTALITY", "SAMPLE_WEIGHT", "FEED_IN_BIN", "LITTER", "HEALTH_HOLD"],
        count: Optional[int] = None,
        sample_bird_count: Optional[int] = None,
        average_sample_weight_lb: Optional[float] = None,
        feed_in_bin_tons: Optional[float] = None,
        litter_condition_code: Optional[Literal["DRY", "WET"]] = None,
        health_hold_active: Optional[bool] = None,
        health_hold_reason: Optional[str] = None,
    ) -> dict:
        """Record one grower observation used to derive weekly flock status.

        Args:
            flock_id: Flock observed; it must have a current non-WITHDRAWN placement.
            house_id: House observed; it must be one of the current placement house_ids.
            evidence_date: America/New_York observation calendar date (YYYY-MM-DD), on or after
                placement_date and not after today.
            evidence_type: MORTALITY, SAMPLE_WEIGHT, FEED_IN_BIN, LITTER or HEALTH_HOLD; it selects
                exactly one payload and all other payload fields must be null.
            count: MORTALITY only, non-negative integer head.
            sample_bird_count: SAMPLE_WEIGHT only, integer greater than 0.
            average_sample_weight_lb: SAMPLE_WEIGHT only, decimal lb greater than 0.
            feed_in_bin_tons: FEED_IN_BIN only, decimal US short tons at or above 0.
            litter_condition_code: LITTER only, DRY or WET.
            health_hold_active: HEALTH_HOLD only, true for a hold and false for a clearance.
            health_hold_reason: HEALTH_HOLD only, required non-empty text when health_hold_active is
                true and null when it is false.

        Returns:
            The stored evidence entry with evidence_id, status ACTIVE and recorded_at; voided entries
            stay readable but drop out of weekly derivations.
        """
        try:
            flock = _str_arg(flock_id, "flock_id")
            house = _house_ids_arg([house_id], "house_id")[0]
            edate = _date_arg(evidence_date, "evidence_date")
            if evidence_type not in ("MORTALITY", "SAMPLE_WEIGHT", "FEED_IN_BIN", "LITTER", "HEALTH_HOLD"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"evidence_type {evidence_type!r} is not one of MORTALITY, SAMPLE_WEIGHT, FEED_IN_BIN, "
                    f"LITTER, HEALTH_HOLD.",
                    "evidence_type",
                )

            payload_fields = {
                "count": count,
                "sample_bird_count": sample_bird_count,
                "average_sample_weight_lb": average_sample_weight_lb,
                "feed_in_bin_tons": feed_in_bin_tons,
                "litter_condition_code": litter_condition_code,
                "health_hold_active": health_hold_active,
                "health_hold_reason": health_hold_reason,
            }
            allowed = {
                "MORTALITY": {"count"},
                "SAMPLE_WEIGHT": {"sample_bird_count", "average_sample_weight_lb"},
                "FEED_IN_BIN": {"feed_in_bin_tons"},
                "LITTER": {"litter_condition_code"},
                "HEALTH_HOLD": {"health_hold_active", "health_hold_reason"},
            }[evidence_type]
            supplied = {name for name, value in payload_fields.items() if value is not None}
            unexpected = supplied - allowed
            if unexpected:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"{evidence_type} evidence does not accept {sorted(unexpected)}; supply only "
                    f"{sorted(allowed)}.",
                    sorted(unexpected)[0],
                )

            resolved = {
                "count": None,
                "sample_bird_count": None,
                "average_sample_weight_lb": None,
                "feed_in_bin_tons": None,
                "litter_condition_code": None,
                "health_hold_active": None,
                "health_hold_reason": None,
            }
            if evidence_type == "MORTALITY":
                resolved["count"] = _int_arg(count, "count", minimum=0)
            elif evidence_type == "SAMPLE_WEIGHT":
                resolved["sample_bird_count"] = _int_arg(
                    sample_bird_count, "sample_bird_count", minimum=0, strictly_greater=True
                )
                resolved["average_sample_weight_lb"] = _num_arg(
                    average_sample_weight_lb, "average_sample_weight_lb", minimum=0, strictly_greater=True
                )
            elif evidence_type == "FEED_IN_BIN":
                resolved["feed_in_bin_tons"] = _num_arg(feed_in_bin_tons, "feed_in_bin_tons", minimum=0)
            elif evidence_type == "LITTER":
                if litter_condition_code not in ("DRY", "WET"):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"litter_condition_code {litter_condition_code!r} is not DRY or WET.",
                        "litter_condition_code",
                    )
                resolved["litter_condition_code"] = litter_condition_code
            else:
                active = _bool_arg(health_hold_active, "health_hold_active")
                if active:
                    resolved["health_hold_active"] = True
                    resolved["health_hold_reason"] = _reason_arg(health_hold_reason, "health_hold_reason")
                else:
                    resolved["health_hold_active"] = False
                    if health_hold_reason is not None:
                        raise _Refusal(
                            "INVALID_ARGUMENT",
                            "health_hold_reason must be null when health_hold_active is false.",
                            "health_hold_reason",
                        )

            chain = self._flock_placement_chain(flock)
            if not chain:
                raise _Refusal(
                    "UNKNOWN_FLOCK",
                    f"No received placement for flock {flock}.",
                    "flock_id",
                )
            placement = self._current_placement_of(chain)
            if placement is None:
                raise _Refusal(
                    "PLACEMENT_WITHDRAWN",
                    f"The placement for flock {flock} is WITHDRAWN, so no evidence can be recorded.",
                    "flock_id",
                )
            if house not in placement.house_ids:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"house_id {house} is not one of the current placement houses {placement.house_ids}.",
                    "house_id",
                )
            if edate < placement.placement_date:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"evidence_date {edate} is before placement_date {placement.placement_date}.",
                    "evidence_date",
                )
            if date.fromisoformat(edate) > self._today():
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"evidence_date {edate} is after the current America/New_York date {self._today().isoformat()}.",
                    "evidence_date",
                )

            seq, evidence_id = self._alloc_id("evidence_seq", "FE", self.config.evidence)
            entry = FlockEvidenceEntry(
                evidence_id=evidence_id,
                flock_id=flock,
                house_id=house,
                evidence_date=edate,
                evidence_type=evidence_type,
                status="ACTIVE",
                void_reason=None,
                recorded_at=self.config.current_time,
                **resolved,
            )
            self.config.evidence_seq = seq
            self.config.evidence[evidence_id] = entry
            return entry.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    # -- void a local record ------------------------------------------------
    @tool
    def void_local_record(
        self,
        record_type: Literal[
            "CHICK_PLACEMENT_RECEIPT", "FEED_RECEIPT", "FLOCK_EVIDENCE", "SETTLEMENT_ACCEPTANCE"
        ],
        record_id: str,
        void_reason: str,
    ) -> dict:
        """Void a mistaken local custody record, evidence entry or settlement acceptance.

        Args:
            record_type: CHICK_PLACEMENT_RECEIPT, FEED_RECEIPT, FLOCK_EVIDENCE or SETTLEMENT_ACCEPTANCE.
            record_id: Identifier of the ACTIVE local record to void, as returned when it was recorded.
            void_reason: Non-empty explanation stored on the voided record.

        Returns:
            The record_type and the voided record with status VOID and void_reason; a receipt or
            acceptance also carries is_current false.
        """
        try:
            if record_type not in (
                "CHICK_PLACEMENT_RECEIPT",
                "FEED_RECEIPT",
                "FLOCK_EVIDENCE",
                "SETTLEMENT_ACCEPTANCE",
            ):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"record_type {record_type!r} is not one of CHICK_PLACEMENT_RECEIPT, FEED_RECEIPT, "
                    f"FLOCK_EVIDENCE, SETTLEMENT_ACCEPTANCE.",
                    "record_type",
                )
            rid = _str_arg(record_id, "record_id")
            reason = _reason_arg(void_reason, "void_reason")

            if record_type == "CHICK_PLACEMENT_RECEIPT":
                store = self.config.chick_receipts
            elif record_type == "FEED_RECEIPT":
                store = self.config.feed_receipts
            elif record_type == "FLOCK_EVIDENCE":
                store = self.config.evidence
            else:
                store = self.config.settlement_acceptances
            record = store.get(rid)
            if record is None:
                raise _Refusal(
                    "RECORD_NOT_FOUND",
                    f"No {record_type} record with id {rid!r}.",
                    "record_id",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "ALREADY_VOID",
                    f"{record_type} {rid} is already VOID with reason {record.void_reason!r}.",
                    "record_id",
                )

            record.status = "VOID"
            record.void_reason = reason
            payload = record.model_dump()
            if record_type == "CHICK_PLACEMENT_RECEIPT":
                payload["is_current"] = self._chick_receipt_current(record)
            elif record_type == "FEED_RECEIPT":
                payload["is_current"] = self._feed_receipt_current(record)
            elif record_type == "SETTLEMENT_ACCEPTANCE":
                payload["is_current"] = self._acceptance_current(record)
            return {"record_type": record_type, "record": payload}
        except _Refusal as refusal:
            return refusal.payload()

    # -- weekly status draft ------------------------------------------------
    @tool
    def save_flock_status_draft(
        self,
        report_id: str,
        flock_id: str,
        week_ending_date: DateField,
        projected_live_weight_lb: float,
    ) -> dict:
        """Create or update the unsent weekly flock-status draft for one report_id.

        Args:
            report_id: Status-report identifier the draft will use when exported.
            flock_id: Flock the report covers; it must have a current non-WITHDRAWN placement.
            week_ending_date: America/New_York Sunday week-ending date (YYYY-MM-DD), on or after
                placement_date and not after today.
            projected_live_weight_lb: Grower projected live weight in decimal lb, greater than 0.

        Returns:
            The draft with report_id, flock_id, week_ending_date, projected_live_weight_lb and
            updated_at; it consumes no wire version until it is exported.
        """
        try:
            rid = _str_arg(report_id, "report_id")
            flock = _str_arg(flock_id, "flock_id")
            week = _date_arg(week_ending_date, "week_ending_date")
            projected = _num_arg(projected_live_weight_lb, "projected_live_weight_lb", minimum=0, strictly_greater=True)

            chain = self._flock_placement_chain(flock)
            if not chain:
                raise _Refusal(
                    "UNKNOWN_FLOCK", f"No received placement for flock {flock}.", "flock_id"
                )
            placement = self._current_placement_of(chain)
            if placement is None:
                raise _Refusal(
                    "PLACEMENT_WITHDRAWN",
                    f"The placement for flock {flock} is WITHDRAWN, so no weekly report can be drafted.",
                    "flock_id",
                )
            if date.fromisoformat(week).weekday() != 6:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"week_ending_date {week} is not a Sunday; grower weeks end on Sunday.",
                    "week_ending_date",
                )
            if week < placement.placement_date:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"week_ending_date {week} is before placement_date {placement.placement_date}.",
                    "week_ending_date",
                )
            if date.fromisoformat(week) > self._today():
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"week_ending_date {week} is after the current America/New_York date "
                    f"{self._today().isoformat()}.",
                    "week_ending_date",
                )

            report_versions = self.config.status_reports.get(rid, [])
            if report_versions and self._current_report_of(report_versions) is None:
                raise _Refusal(
                    "REPORT_ID_TERMINAL",
                    f"Every version of status report {rid} is VOID and terminal; use a new report_id for this "
                    f"flock and week.",
                    "report_id",
                )
            draft = self.config.status_drafts.get(rid)
            if draft is not None:
                if draft.flock_id != flock or draft.week_ending_date != week:
                    raise _Refusal(
                        "DRAFT_IDENTITY_LOCKED",
                        f"Draft {rid} already covers flock {draft.flock_id} for week ending "
                        f"{draft.week_ending_date}; only projected_live_weight_lb can be updated, otherwise "
                        f"discard the draft and create it again.",
                        "report_id",
                    )
            else:
                versions = self.config.status_reports.get(rid, [])
                if versions:
                    current = self._current_report_of(versions)
                    if current is None:
                        raise _Refusal(
                            "REPORT_ID_TERMINAL",
                            f"Every version of status report {rid} is VOID; use a new report_id for this flock "
                            f"and week.",
                            "report_id",
                        )
                    if current.flock_id != flock or current.week_ending_date != week:
                        raise _Refusal(
                            "DRAFT_IDENTITY_LOCKED",
                            f"Current report {rid} v{current.report_version} covers flock {current.flock_id} "
                            f"for week ending {current.week_ending_date}; a correction must keep that identity.",
                            "report_id",
                        )
                for other_id, other_versions in self.config.status_reports.items():
                    if other_id == rid:
                        continue
                    other = self._current_report_of(other_versions) if other_versions else None
                    if other is not None and other.flock_id == flock and other.week_ending_date == week:
                        raise _Refusal(
                            "REPORT_ALREADY_CURRENT",
                            f"Status report {other_id} v{other.report_version} is already current for flock "
                            f"{flock} week ending {week}; correct that report instead.",
                            "report_id",
                        )
                draft = FlockStatusDraft(
                    report_id=rid,
                    flock_id=flock,
                    week_ending_date=week,
                    projected_live_weight_lb=projected,
                    updated_at=self.config.current_time,
                )
                self.config.status_drafts[rid] = draft
                return draft.model_dump()

            draft.projected_live_weight_lb = projected
            draft.updated_at = self.config.current_time
            return draft.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def discard_flock_status_draft(self, report_id: str) -> dict:
        """Discard an unsent weekly flock-status draft without creating a wire version.

        Args:
            report_id: Status-report identifier of the unsent draft to discard.

        Returns:
            report_id and discarded true; exported versions of the same report_id are untouched.
        """
        try:
            rid = _str_arg(report_id, "report_id")
            if rid not in self.config.status_drafts:
                raise _Refusal(
                    "RECORD_NOT_FOUND",
                    f"No unsent status draft with report_id {rid!r}.",
                    "report_id",
                )
            del self.config.status_drafts[rid]
            return {"report_id": rid, "discarded": True}
        except _Refusal as refusal:
            return refusal.payload()

    # -- derivation shared by preview and export ----------------------------
    def _derive_candidate(self, draft: FlockStatusDraft, report_id: str) -> tuple:
        cfg = self.config
        issues: List[str] = []
        versions = cfg.status_reports.get(report_id, [])
        current_report = self._current_report_of(versions) if versions else None
        candidate = {
            "report_id": report_id,
            "report_version": (max(v.report_version for v in versions) + 1) if versions else 1,
            "status": "CORRECTED" if versions else "FINAL",
            "supersedes_version": current_report.report_version if current_report else None,
            "flock_id": draft.flock_id,
            "grower_id": GROWER_ID,
            "week_ending_date": draft.week_ending_date,
            "age_days": None,
            "placed_bird_count": None,
            "mortality_to_date": None,
            "live_bird_count": None,
            "average_sample_weight_lb": None,
            "feed_consumed_tons_to_date": None,
            "feed_in_bin_tons": None,
            "last_medicated_feed_date": None,
            "litter_condition_code": None,
            "readiness": None,
            "projected_live_weight_lb": draft.projected_live_weight_lb,
            "reported_at": cfg.current_time,
        }
        week = date.fromisoformat(draft.week_ending_date)
        week_text = draft.week_ending_date
        if week > self._today():
            issues.append(
                f"week ending {week_text} is after the current America/New_York date {self._today().isoformat()}"
            )

        chain = self._flock_placement_chain(draft.flock_id)
        if not chain:
            issues.append(f"no received placement for flock {draft.flock_id}")
            return candidate, issues
        placement = self._current_placement_of(chain)
        if placement is None:
            issues.append(f"the current placement for flock {draft.flock_id} is WITHDRAWN")
            return candidate, issues
        if placement.grower_id != GROWER_ID:
            issues.append(
                f"current placement belongs to grower {placement.grower_id}, not {GROWER_ID}"
            )
        placement_date = date.fromisoformat(placement.placement_date)
        if week < placement_date:
            issues.append(f"week ending {week_text} is before placement_date {placement.placement_date}")
        candidate["age_days"] = (week - placement_date).days
        candidate["placed_bird_count"] = placement.bird_count

        houses = list(placement.house_ids)
        entries = [
            e
            for e in cfg.evidence.values()
            if e.flock_id == draft.flock_id
            and e.status == "ACTIVE"
            and date.fromisoformat(e.evidence_date) <= week
        ]

        mortality = sum(e.count for e in entries if e.evidence_type == "MORTALITY" and e.count is not None)
        candidate["mortality_to_date"] = mortality
        candidate["live_bird_count"] = placement.bird_count - mortality
        if mortality > placement.bird_count:
            issues.append(
                f"mortality_to_date {mortality} exceeds the placed bird count {placement.bird_count}"
            )

        samples = [e for e in entries if e.evidence_type == "SAMPLE_WEIGHT"]
        if samples:
            candidate["average_sample_weight_lb"] = _latest(samples).average_sample_weight_lb
        else:
            issues.append("active sample weight missing on or before the week ending")

        bin_total = Decimal("0")
        bins_complete = True
        litter_codes: List[str] = []
        litter_complete = True
        for house in houses:
            readings = [e for e in entries if e.evidence_type == "FEED_IN_BIN" and e.house_id == house]
            if readings:
                bin_total += _dec(_latest(readings).feed_in_bin_tons)
            else:
                bins_complete = False
                issues.append(f"feed-in-bin reading missing for {house}")
            observations = [e for e in entries if e.evidence_type == "LITTER" and e.house_id == house]
            if observations:
                litter_codes.append(_latest(observations).litter_condition_code)
            else:
                litter_complete = False
                issues.append(f"litter observation missing for {house}")
        if bins_complete:
            candidate["feed_in_bin_tons"] = float(bin_total.quantize(Decimal("0.000001")))
        if litter_complete:
            candidate["litter_condition_code"] = "WET" if "WET" in litter_codes else "DRY"

        delivered = Decimal("0")
        medicated_dates: List[date] = []
        for versions_chain in cfg.tickets.values():
            current = self._current_ticket_of(versions_chain)
            if current is None or current.status == "VOID":
                continue
            if current.flock_id != draft.flock_id:
                continue
            if date.fromisoformat(current.delivery_date) > week:
                continue
            delivered += _dec(current.quantity_tons)
            if current.medication_code:
                medicated_dates.append(date.fromisoformat(current.delivery_date))
        if medicated_dates:
            candidate["last_medicated_feed_date"] = max(medicated_dates).isoformat()

        if bins_complete:
            consumed = delivered - bin_total
            if consumed < 0:
                issues.append(
                    f"feed consumed would be negative ({consumed} tons): delivered feed through {week_text} "
                    f"is {delivered} tons but bin readings total {bin_total} tons"
                )
            candidate["feed_consumed_tons_to_date"] = float(consumed.quantize(Decimal("0.000001")))

        holds = [e for e in entries if e.evidence_type == "HEALTH_HOLD"]
        hold_active = bool(holds) and _latest(holds).health_hold_active is True

        projected = draft.projected_live_weight_lb
        if projected is None:
            issues.append("projected live weight missing on the draft")
            if hold_active:
                candidate["readiness"] = "NOT_READY"
        else:
            projection = _dec(projected)
            target = _dec(placement.target_live_weight_lb)
            if hold_active or projection < target - Decimal("0.25"):
                candidate["readiness"] = "NOT_READY"
            elif projection >= target:
                candidate["readiness"] = "READY"
            else:
                candidate["readiness"] = "ON_TARGET"

        earlier = []
        later = []
        for other_id, other_versions in cfg.status_reports.items():
            if other_id == report_id:
                continue
            other = self._current_report_of(other_versions) if other_versions else None
            if other is None or other.flock_id != draft.flock_id:
                continue
            if other.week_ending_date < week_text:
                earlier.append(other)
            elif other.week_ending_date > week_text:
                later.append(other)
            else:
                issues.append(
                    f"status report {other_id} v{other.report_version} is already current for flock "
                    f"{draft.flock_id} week ending {week_text}"
                )
        if earlier:
            previous = max(earlier, key=lambda r: r.week_ending_date)
            if candidate["mortality_to_date"] < previous.mortality_to_date:
                issues.append(
                    f"mortality_to_date {candidate['mortality_to_date']} is below the earlier current report "
                    f"{previous.report_id} v{previous.report_version} ({previous.mortality_to_date} on week "
                    f"ending {previous.week_ending_date})"
                )
        if later:
            following = min(later, key=lambda r: r.week_ending_date)
            if candidate["mortality_to_date"] > following.mortality_to_date:
                issues.append(
                    f"mortality_to_date {candidate['mortality_to_date']} exceeds the later current report "
                    f"{following.report_id} v{following.report_version} ({following.mortality_to_date} on week "
                    f"ending {following.week_ending_date}); correct the later report first"
                )
        return candidate, issues

    @tool
    def preview_flock_status_report(self, report_id: str) -> dict:
        """Compute the candidate weekly status wire and export validity without writing state.

        Args:
            report_id: Status-report identifier of the unsent draft to preview.

        Returns:
            candidate (the complete wire-shaped object with nulls where not yet derivable),
            report_version, status, valid_for_export and issues; a missing draft or a report_id whose
            versions are all VOID is refused.
        """
        try:
            rid = _str_arg(report_id, "report_id")
            versions = self.config.status_reports.get(rid, [])
            if versions and self._current_report_of(versions) is None:
                raise _Refusal(
                    "REPORT_ID_TERMINAL",
                    f"Every version of status report {rid} is VOID; use a new report_id.",
                    "report_id",
                )
            draft = self.config.status_drafts.get(rid)
            if draft is None:
                raise _Refusal(
                    "RECORD_NOT_FOUND",
                    f"No unsent status draft with report_id {rid!r}.",
                    "report_id",
                )
            candidate, issues = self._derive_candidate(draft, rid)
            return {
                "candidate": candidate,
                "report_version": candidate["report_version"],
                "status": candidate["status"],
                "valid_for_export": not issues,
                "issues": issues,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def export_flock_status_report(
        self,
        report_id: str,
        mode: Literal["EXPORT", "VOID"] = "EXPORT",
    ) -> dict:
        """Emit the next weekly flock-status wire version, or a terminal VOID version, to NanticokePoultry.

        Args:
            report_id: Status-report identifier of the draft to export, or of the current report to void.
            mode: EXPORT (default) emits FINAL for the first version and CORRECTED afterwards from the
                draft and current evidence; VOID emits a terminal VOID version of the current report.

        Returns:
            Exactly the flat wire keys of the new status report version, including report_version,
            status, supersedes_version, readiness and reported_at; the draft is consumed.
        """
        try:
            rid = _str_arg(report_id, "report_id")
            if mode not in ("EXPORT", "VOID"):
                raise _Refusal("INVALID_ARGUMENT", f"mode {mode!r} is not EXPORT or VOID.", "mode")
            versions = self.config.status_reports.get(rid, [])

            if mode == "VOID":
                if not versions:
                    raise _Refusal(
                        "RECORD_NOT_FOUND",
                        f"No exported status report with report_id {rid!r}.",
                        "report_id",
                    )
                current = self._current_report_of(versions)
                if current is None:
                    raise _Refusal(
                        "REPORT_ID_TERMINAL",
                        f"Every version of status report {rid} is already VOID.",
                        "report_id",
                    )
                voided = FlockStatusReport(
                    report_id=rid,
                    report_version=max(v.report_version for v in versions) + 1,
                    status="VOID",
                    supersedes_version=current.report_version,
                    flock_id=current.flock_id,
                    grower_id=current.grower_id,
                    week_ending_date=current.week_ending_date,
                    age_days=current.age_days,
                    placed_bird_count=current.placed_bird_count,
                    mortality_to_date=current.mortality_to_date,
                    live_bird_count=current.live_bird_count,
                    average_sample_weight_lb=current.average_sample_weight_lb,
                    feed_consumed_tons_to_date=current.feed_consumed_tons_to_date,
                    feed_in_bin_tons=current.feed_in_bin_tons,
                    last_medicated_feed_date=current.last_medicated_feed_date,
                    litter_condition_code=current.litter_condition_code,
                    readiness=current.readiness,
                    projected_live_weight_lb=current.projected_live_weight_lb,
                    reported_at=self.config.current_time,
                )
                self.config.status_reports[rid] = versions + [voided]
                self.config.status_drafts.pop(rid, None)
                return voided.model_dump()

            if versions and self._current_report_of(versions) is None:
                raise _Refusal(
                    "REPORT_ID_TERMINAL",
                    f"Every version of status report {rid} is VOID; use a new report_id for this flock and week.",
                    "report_id",
                )
            draft = self.config.status_drafts.get(rid)
            if draft is None:
                raise _Refusal(
                    "RECORD_NOT_FOUND",
                    f"No unsent status draft with report_id {rid!r}; save the draft before exporting.",
                    "report_id",
                )
            candidate, issues = self._derive_candidate(draft, rid)
            if issues:
                raise _Refusal(
                    "REPORT_NOT_READY",
                    "The weekly status report cannot be exported yet: " + "; ".join(issues) + ".",
                    "report_id",
                    issues=issues,
                )
            report = FlockStatusReport(**candidate)
            self.config.status_reports[rid] = versions + [report]
            self.config.status_drafts.pop(rid, None)
            return report.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    # -- settlement acceptance ---------------------------------------------
    @tool
    def record_settlement_acceptance(self, settlement_id: str, settlement_version: int) -> dict:
        """Record the grower's local acceptance of one received settlement version.

        Args:
            settlement_id: Received settlement identifier.
            settlement_version: Received settlement version; it must exist, must not be VOID, and its
                settlement_id must not be a VOID terminal chain.

        Returns:
            The stored acceptance with acceptance_id, accepted_at, status ACTIVE and is_current true
            only when that settlement version is still the current non-VOID version.
        """
        try:
            sid = _str_arg(settlement_id, "settlement_id")
            version = _int_arg(settlement_version, "settlement_version", minimum=0, strictly_greater=True)
            versions = self.config.settlements.get(sid, [])
            match = [v for v in versions if v.settlement_version == version]
            if not match:
                raise _Refusal(
                    "UNKNOWN_RECORD",
                    f"Settlement {sid} v{version} has not been received.",
                    "settlement_version",
                )
            source = match[0]
            if source.status == "VOID" or self._current_settlement_of(versions) is None:
                raise _Refusal(
                    "TERMINAL_VERSION",
                    f"Settlement {sid} is VOID and terminal; no version of it can be accepted.",
                    "settlement_version",
                )
            if source.grower_id != GROWER_ID:
                raise _Refusal(
                    "GROWER_MISMATCH",
                    f"Settlement {sid} v{version} belongs to grower {source.grower_id!r}, not {GROWER_ID}.",
                    "settlement_id",
                )
            for existing in self.config.settlement_acceptances.values():
                if (
                    existing.status == "ACTIVE"
                    and existing.settlement_id == sid
                    and existing.settlement_version == version
                ):
                    raise _Refusal(
                        "ACCEPTANCE_ALREADY_RECORDED",
                        f"Acceptance {existing.acceptance_id} already pins settlement {sid} v{version}; "
                        f"void it first to re-accept.",
                        "settlement_version",
                    )
            seq, acceptance_id = self._alloc_id(
                "acceptance_seq", "SA", self.config.settlement_acceptances
            )
            acceptance = SettlementAcceptance(
                acceptance_id=acceptance_id,
                settlement_id=sid,
                settlement_version=version,
                accepted_at=self.config.current_time,
                status="ACTIVE",
                void_reason=None,
            )
            self.config.acceptance_seq = seq
            self.config.settlement_acceptances[acceptance_id] = acceptance
            payload = acceptance.model_dump()
            payload["is_current"] = self._acceptance_current(acceptance)
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    # -- reads --------------------------------------------------------------
    @tool
    def get_farm_reference(self) -> dict:
        """Read the grower, house, mill, plant, breed, ration and medication reference rows.

        Returns:
            grower_id, farm_name, county, state, country, complex_id, mill_id, plant_establishment,
            breed_code, time_zone, houses (house_id plus current_flock_id derived from current
            non-WITHDRAWN placements), ration_codes and medication_codes.
        """
        cfg = self.config
        occupancy: Dict[str, tuple] = {}
        for pid in sorted(cfg.placements):
            current = self._current_placement_of(cfg.placements[pid])
            if current is None or current.status == "WITHDRAWN":
                continue
            for house in current.house_ids:
                rank = (current.placement_date, current.placement_id)
                if house not in occupancy or rank > occupancy[house][0]:
                    occupancy[house] = (rank, current.flock_id)
        return {
            "grower_id": cfg.farm.grower_id,
            "farm_name": cfg.farm.farm_name,
            "county": cfg.farm.county,
            "state": cfg.farm.state,
            "country": cfg.farm.country,
            "complex_id": cfg.farm.complex_id,
            "mill_id": cfg.farm.mill_id,
            "plant_establishment": cfg.farm.plant_establishment,
            "breed_code": cfg.farm.breed_code,
            "time_zone": cfg.farm.time_zone,
            "houses": [
                {
                    "house_id": house,
                    "current_flock_id": occupancy[house][1] if house in occupancy else None,
                }
                for house in cfg.farm.house_ids
            ],
            "ration_codes": list(cfg.farm.ration_codes),
            "medication_codes": list(cfg.farm.medication_codes),
        }

    @tool
    def list_received_wire(
        self,
        record_type: Literal["PLACEMENT_ORDER", "FEED_DELIVERY_TICKET", "SETTLEMENT_STATEMENT"],
        record_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        include_all_versions: bool = True,
    ) -> dict:
        """Read stored received wire versions with every wire field, predecessor chain and current flag.

        Args:
            record_type: PLACEMENT_ORDER, FEED_DELIVERY_TICKET or SETTLEMENT_STATEMENT.
            record_id: Optional business id restricting the read to one version chain.
            flock_id: Optional flock filter applied to each record.
            include_all_versions: True (default) returns every version; false returns only the current
                version of each id, and nothing for an id that is terminal.

        Returns:
            record_type and records ordered by business id then version, each carrying every wire key
            plus is_current; terminal WITHDRAWN or VOID versions keep their stored reason.
        """
        try:
            if record_type not in ("PLACEMENT_ORDER", "FEED_DELIVERY_TICKET", "SETTLEMENT_STATEMENT"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"record_type {record_type!r} is not one of PLACEMENT_ORDER, FEED_DELIVERY_TICKET, "
                    f"SETTLEMENT_STATEMENT.",
                    "record_type",
                )
            rid = _opt_str_arg(record_id, "record_id")
            flock = _opt_str_arg(flock_id, "flock_id")
            all_versions = _bool_arg(include_all_versions, "include_all_versions")

            records: List[dict] = []
            if record_type == "PLACEMENT_ORDER":
                store = self.config.placements
                for pid in sorted(store):
                    if rid is not None and pid != rid:
                        continue
                    current = self._current_placement_of(store[pid])
                    selected = store[pid] if all_versions else ([current] if current else [])
                    for record in sorted(selected, key=lambda v: v.placement_version):
                        if flock is not None and record.flock_id != flock:
                            continue
                        payload = record.model_dump()
                        payload["is_current"] = current is not None and current.placement_version == record.placement_version
                        records.append(payload)
            elif record_type == "FEED_DELIVERY_TICKET":
                store = self.config.tickets
                for tid in sorted(store):
                    if rid is not None and tid != rid:
                        continue
                    current = self._current_ticket_of(store[tid])
                    selected = store[tid] if all_versions else ([current] if current else [])
                    for record in sorted(selected, key=lambda v: v.ticket_version):
                        if flock is not None and record.flock_id != flock:
                            continue
                        payload = record.model_dump()
                        payload["is_current"] = current is not None and current.ticket_version == record.ticket_version
                        records.append(payload)
            else:
                store = self.config.settlements
                for sid in sorted(store):
                    if rid is not None and sid != rid:
                        continue
                    current = self._current_settlement_of(store[sid])
                    selected = store[sid] if all_versions else ([current] if current else [])
                    for record in sorted(selected, key=lambda v: v.settlement_version):
                        if flock is not None and record.flock_id != flock:
                            continue
                        payload = record.model_dump()
                        payload["is_current"] = (
                            current is not None and current.settlement_version == record.settlement_version
                        )
                        records.append(payload)
            return {"record_type": record_type, "records": records}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_flock_status_reports(
        self,
        report_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        week_ending_date: Optional[DateField] = None,
        include_all_versions: bool = True,
    ) -> dict:
        """Read exported weekly status report versions and unsent drafts.

        Args:
            report_id: Optional status-report identifier.
            flock_id: Optional flock filter.
            week_ending_date: Optional America/New_York week-ending date (YYYY-MM-DD).
            include_all_versions: True (default) returns every version; false returns only the current
                version of each report_id.

        Returns:
            reports (every wire key plus is_current, ordered by report_id then version) and drafts
            (report_id, flock_id, week_ending_date, projected_live_weight_lb, updated_at).
        """
        try:
            rid = _opt_str_arg(report_id, "report_id")
            flock = _opt_str_arg(flock_id, "flock_id")
            week = None if week_ending_date is None else _date_arg(week_ending_date, "week_ending_date")
            all_versions = _bool_arg(include_all_versions, "include_all_versions")

            reports: List[dict] = []
            for chain_id in sorted(self.config.status_reports):
                if rid is not None and chain_id != rid:
                    continue
                versions = self.config.status_reports[chain_id]
                current = self._current_report_of(versions)
                selected = versions if all_versions else ([current] if current else [])
                for record in sorted(selected, key=lambda v: v.report_version):
                    if flock is not None and record.flock_id != flock:
                        continue
                    if week is not None and record.week_ending_date != week:
                        continue
                    payload = record.model_dump()
                    payload["is_current"] = current is not None and current.report_version == record.report_version
                    reports.append(payload)

            drafts: List[dict] = []
            for draft_id in sorted(self.config.status_drafts):
                draft = self.config.status_drafts[draft_id]
                if rid is not None and draft_id != rid:
                    continue
                if flock is not None and draft.flock_id != flock:
                    continue
                if week is not None and draft.week_ending_date != week:
                    continue
                drafts.append(draft.model_dump())
            return {"reports": reports, "drafts": drafts}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_flock_evidence(
        self,
        flock_id: str,
        evidence_type: Optional[
            Literal["MORTALITY", "SAMPLE_WEIGHT", "FEED_IN_BIN", "LITTER", "HEALTH_HOLD"]
        ] = None,
        from_date: Optional[DateField] = None,
        to_date: Optional[DateField] = None,
        include_voided: bool = False,
    ) -> dict:
        """Read grower evidence entries for a flock, filtered by type and inclusive date bounds.

        Args:
            flock_id: Flock whose evidence is read.
            evidence_type: Optional MORTALITY, SAMPLE_WEIGHT, FEED_IN_BIN, LITTER or HEALTH_HOLD filter.
            from_date: Optional inclusive lower evidence_date bound (YYYY-MM-DD).
            to_date: Optional inclusive upper evidence_date bound (YYYY-MM-DD).
            include_voided: True includes VOID entries; false (default) returns only ACTIVE entries.

        Returns:
            evidence: entries with evidence_id, flock_id, house_id, evidence_date, evidence_type,
            type-specific fields, status, void_reason and recorded_at, sorted by evidence_date then
            recorded_at.
        """
        try:
            flock = _str_arg(flock_id, "flock_id")
            if evidence_type is not None and evidence_type not in (
                "MORTALITY",
                "SAMPLE_WEIGHT",
                "FEED_IN_BIN",
                "LITTER",
                "HEALTH_HOLD",
            ):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"evidence_type {evidence_type!r} is not one of MORTALITY, SAMPLE_WEIGHT, FEED_IN_BIN, "
                    f"LITTER, HEALTH_HOLD.",
                    "evidence_type",
                )
            lower = None if from_date is None else _date_arg(from_date, "from_date")
            upper = None if to_date is None else _date_arg(to_date, "to_date")
            voided = _bool_arg(include_voided, "include_voided")
            if lower is not None and upper is not None and lower > upper:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"from_date {lower} is after to_date {upper}.",
                    "from_date",
                )
            rows = []
            for entry in self.config.evidence.values():
                if entry.flock_id != flock:
                    continue
                if evidence_type is not None and entry.evidence_type != evidence_type:
                    continue
                if lower is not None and entry.evidence_date < lower:
                    continue
                if upper is not None and entry.evidence_date > upper:
                    continue
                if entry.status == "VOID" and not voided:
                    continue
                rows.append(entry.model_dump())
            rows.sort(key=lambda r: (r["evidence_date"], r["recorded_at"], r["evidence_id"]))
            return {"evidence": rows}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_custody_records(self, flock_id: str, include_voided: bool = False) -> dict:
        """Read chick-placement receipts and feed-bin receipts recorded for a flock.

        Args:
            flock_id: Flock whose custody records are read.
            include_voided: True includes VOID receipts; false (default) returns only ACTIVE receipts.

        Returns:
            chick_placement_receipts and feed_receipts with all local fields plus is_current, sorted by
            recorded_at; a receipt is current only when ACTIVE and its cited wire version is current.
        """
        try:
            flock = _str_arg(flock_id, "flock_id")
            voided = _bool_arg(include_voided, "include_voided")
            chick_rows = []
            for record in self.config.chick_receipts.values():
                if record.flock_id != flock:
                    continue
                if record.status == "VOID" and not voided:
                    continue
                payload = record.model_dump()
                payload["is_current"] = self._chick_receipt_current(record)
                chick_rows.append(payload)
            feed_rows = []
            for record in self.config.feed_receipts.values():
                if record.flock_id != flock:
                    continue
                if record.status == "VOID" and not voided:
                    continue
                payload = record.model_dump()
                payload["is_current"] = self._feed_receipt_current(record)
                feed_rows.append(payload)
            chick_rows.sort(key=lambda r: (r["recorded_at"], r["receipt_id"]))
            feed_rows.sort(key=lambda r: (r["recorded_at"], r["receipt_id"]))
            return {"chick_placement_receipts": chick_rows, "feed_receipts": feed_rows}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_settlement_acceptances(
        self,
        settlement_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        include_voided: bool = False,
    ) -> dict:
        """Read local settlement acceptances by settlement or flock.

        Args:
            settlement_id: Optional settlement identifier filter.
            flock_id: Optional flock filter, resolved through the cited settlement.
            include_voided: True includes VOID acceptances; false (default) returns only ACTIVE ones.

        Returns:
            acceptances with acceptance_id, settlement_id, settlement_version, accepted_at, status,
            void_reason and is_current (true only when ACTIVE and the settlement version is current).
        """
        try:
            sid = _opt_str_arg(settlement_id, "settlement_id")
            flock = _opt_str_arg(flock_id, "flock_id")
            voided = _bool_arg(include_voided, "include_voided")
            rows = []
            for record in self.config.settlement_acceptances.values():
                if sid is not None and record.settlement_id != sid:
                    continue
                if record.status == "VOID" and not voided:
                    continue
                if flock is not None:
                    versions = self.config.settlements.get(record.settlement_id, [])
                    match = [v for v in versions if v.settlement_version == record.settlement_version]
                    if not match or match[0].flock_id != flock:
                        continue
                payload = record.model_dump()
                payload["is_current"] = self._acceptance_current(record)
                rows.append(payload)
            rows.sort(key=lambda r: (r["accepted_at"], r["acceptance_id"]))
            return {"acceptances": rows}
        except _Refusal as refusal:
            return refusal.payload()


DATABASE_SCHEMA = [
    FarmReference,
    HouseCount,
    HouseSplit,
    ReceivedPlacementOrder,
    ReceivedFeedDeliveryTicket,
    ReceivedSettlementStatement,
    ChickPlacementReceipt,
    FeedReceipt,
    FlockEvidenceEntry,
    FlockStatusDraft,
    FlockStatusReport,
    SettlementAcceptance,
    MainModel,
]

TOOL_CLASS = WillowBendFarm
