"""CattaraugusWastewater - industrial pretreatment coordinator's console for the Cattaraugus
Wastewater Treatment Plant (industrial user POTW-FRR-0142, Frost Ridge Regional Airport).

The console receives the airport's versioned batch discharge requests and Lake View
Analytical's versioned lab results, applies the plant's local limits, daily capacity and
validity-window rules, exports versioned ACCEPTED/CONDITIONAL/REJECTED acceptance
determinations with authorized volume, surcharge and discharge window, and records local
custody when product physically arrives.
"""

import math
import re
from datetime import date, datetime, timedelta
from datetime import time as clock_time
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PROGRAM_TIMEZONE = "America/New_York"
LOCAL_TZ = ZoneInfo(PROGRAM_TIMEZONE)
_SORT_EPOCH = datetime(1970, 1, 1, tzinfo=LOCAL_TZ)

AIRPORT_ID = "FRR-2026"
INDUSTRIAL_USER_ID = "POTW-FRR-0142"
LABORATORY_ID = "LAKEVIEW-LAB-07"

LB_PER_MG_L_GALLON = Decimal("8.34") / Decimal("1000000")
WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

ReviewReason = Literal[
    "AIRPORT_ID_MISMATCH",
    "INDUSTRIAL_USER_MISMATCH",
    "CONTAINER_MISMATCH",
    "LIMIT_BOD5_EXCEEDED",
    "LIMIT_PH_EXCEEDED",
    "LIMIT_GLYCOL_EXCEEDED",
    "WINDOW_UNUSABLE",
    "WINDOW_NARROWED",
    "VOLUME_REDUCED",
    "CAPACITY_GALLONS_EXHAUSTED",
    "CAPACITY_BOD5_EXHAUSTED",
    "PEER_VOID",
    "VOIDED_BY_OPERATOR",
]
VoidReason = Literal["MISTAKEN_ENTRY", "WRONG_DETERMINATION", "VOLUME_ERROR"]
WeekdayName = Literal[
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
]

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal that never writes state."""

    def __init__(self, code: str, message: str, field: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, Dict[str, str]]:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _record_key(identifier: str, version: int) -> str:
    return "{}#v{}".format(identifier, version)


def _try_instant(raw: str) -> Optional[datetime]:
    if not isinstance(raw, str) or not raw:
        return None
    text = raw.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _floor_tenth(value: Decimal) -> Decimal:
    return (value * 10).to_integral_value(rounding=ROUND_FLOOR) / Decimal(10)


def _round2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _surcharge_for(
    bod5: Decimal, gallons: Decimal, baseline: Decimal, charge: Decimal, rate: Decimal
) -> Decimal:
    excess = bod5 - baseline
    if excess < 0:
        excess = Decimal(0)
    pounds_excess = excess * gallons * LB_PER_MG_L_GALLON
    return _round2(charge + rate * pounds_excess)


def _subtract_intervals(
    start: datetime, end: datetime, occupied: List[Tuple[datetime, datetime]]
) -> List[Tuple[datetime, datetime]]:
    gaps: List[Tuple[datetime, datetime]] = []
    cursor = start
    for busy_start, busy_end in sorted(occupied, key=lambda item: (item[0], item[1])):
        if busy_end <= cursor:
            continue
        if busy_start >= end:
            break
        if busy_start > cursor:
            gaps.append((cursor, min(busy_start, end)))
        if busy_end > cursor:
            cursor = busy_end
        if cursor >= end:
            break
    if cursor < end:
        gaps.append((cursor, end))
    return [(gap_start, gap_end) for gap_start, gap_end in gaps if gap_end > gap_start]


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise _Refusal("invalid_argument", "{} must be a non-empty string.".format(field), field)
    return value


def _require_int(value: int, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", "{} must be an integer.".format(field), field)
    if value < minimum:
        raise _Refusal(
            "invalid_argument",
            "{} must be greater than or equal to {}.".format(field, minimum),
            field,
        )
    return value


def _require_number(value: float, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", "{} must be a number.".format(field), field)
    if not math.isfinite(float(value)):
        raise _Refusal("invalid_argument", "{} must be a finite number.".format(field), field)
    return Decimal(str(value))


def _require_bool(value: bool, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_argument", "{} must be a boolean.".format(field), field)
    return value


# --------------------------------------------------------------------------------------
# reference data models
# --------------------------------------------------------------------------------------
class DischargeProgram(BaseModel):
    """Plant-owned reference row binding the POTW-FRR-0142 seasonal airport program."""

    industrial_user_id: str = Field(description="POTW-FRR-0142, the airport industrial-user account.")
    airport_id: str = Field(description="FRR-2026, the airport served by this program.")
    discharge_point: str = Field(description="Designated high-strength batch discharge connection.")
    discharge_route: Literal["SEWER"] = Field(description="Designated route; SEWER only.")
    season_start: str = Field(description="Season opening local calendar date, YYYY-MM-DD.")
    season_end: str = Field(description="Season closing local calendar date, YYYY-MM-DD.")
    discharge_hours_start: str = Field(description="Daily permitted start, HH:MM America/New_York.")
    discharge_hours_end: str = Field(description="Daily permitted end, HH:MM America/New_York.")
    discharge_days: List[WeekdayName] = Field(description="Permitted local weekdays.")
    max_authorization_gallons: float = Field(gt=0, description="Maximum gallons per authorization.")
    max_authorization_hours: int = Field(gt=0, description="Maximum hours per authorization.")
    daily_gallons_cap: float = Field(gt=0, description="Total daily gallon allowance at the point.")
    daily_bod5_lb_cap: float = Field(gt=0, description="Total daily BOD5 pound allowance at the point.")
    bod5_baseline_mg_l: int = Field(ge=0, description="Normal-strength BOD5 billing baseline.")
    acceptance_charge_usd: float = Field(ge=0, description="Flat acceptance charge per discharge.")
    strength_rate_usd_per_lb: float = Field(ge=0, description="USD per pound of BOD5 above baseline.")
    authorization_horizon_days: int = Field(gt=0, description="Days from determined_at a window may start.")


class LocalLimit(BaseModel):
    """Plant-owned enforceable local concentration limit for the airport account."""

    limit_code: str = Field(description="LL-BOD5, LL-PH or LL-GLY.")
    analyte: Literal["BOD5", "PH", "GLYCOL_PERCENT"] = Field(description="Analyte the limit governs.")
    min_value: Optional[float] = Field(description="Inclusive minimum, or null when no minimum applies.")
    max_value: Optional[float] = Field(description="Inclusive maximum, or null when no maximum applies.")
    unit: Literal["mg/L", "pH", "percent"] = Field(description="Unit of the limit values.")


# --------------------------------------------------------------------------------------
# received peer records
# --------------------------------------------------------------------------------------
class DischargeRequest(BaseModel):
    """Immutable plant-held copy of one FrostRidgeAirport discharge-request version."""

    discharge_request_id: str = Field(description="Airport business ID from the wire.")
    discharge_request_version: int = Field(ge=1, description="Integer version, starting at 1.")
    airport_id: str = Field(description="Airport identifier from the wire, stored unchanged.")
    industrial_user_id: str = Field(description="Industrial-user account from the wire.")
    container_id: str = Field(description="Container identifier from the wire.")
    volume_gallons: float = Field(gt=0, description="Requested volume in decimal gallons.")
    discharge_route: Literal["SEWER"] = Field(description="Wire route enum; SEWER only.")
    lab_result_id: str = Field(description="Laboratory result business ID cited by the request.")
    lab_result_version: int = Field(ge=1, description="Laboratory result version cited by the request.")
    requested_discharge_start: str = Field(description="Requested start instant, ISO 8601 with offset.")
    requested_discharge_end: str = Field(description="Requested end instant, ISO 8601 with offset.")
    status: Literal["SENT", "VOID"] = Field(description="Wire status; VOID is terminal for the ID.")
    supersedes_discharge_request_version: Optional[int] = Field(
        description="Null on version 1, otherwise the immediate predecessor version."
    )


class AnalyteReading(BaseModel):
    """One analyte/value/unit triple on a laboratory result wire."""

    analyte: Literal["GLYCOL_PERCENT", "BOD5", "PH"] = Field(description="Program analyte code.")
    value: Union[int, float] = Field(description="Measured value; BOD5 is an integer mg/L.")
    unit: Literal["percent", "mg/L", "pH"] = Field(description="Unit that matches the analyte.")


class LabResult(BaseModel):
    """Immutable plant-held copy of one LakeViewAnalytical laboratory-result version."""

    result_id: str = Field(description="Laboratory result business ID from the wire.")
    result_version: int = Field(ge=1, description="Integer version, starting at 1.")
    lab_id: Literal["LAKEVIEW-LAB-07"] = Field(description="Laboratory identifier from the wire.")
    sample_order_id: str = Field(description="Sample-order business ID, preserved for traceability.")
    sample_order_version: int = Field(ge=1, description="Sample-order integer version, preserved unchanged.")
    airport_id: str = Field(description="Airport identifier from the wire, stored unchanged.")
    container_id: str = Field(description="Container identifier from the wire.")
    results: List[AnalyteReading] = Field(
        min_length=3, max_length=3, description="GLYCOL_PERCENT percent, BOD5 mg/L, PH pH."
    )
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire status; VOID is terminal.")
    resulted_at: str = Field(description="Original analysis instant, preserved across corrections.")
    supersedes_result_version: Optional[int] = Field(
        description="Null on version 1, otherwise the immediate predecessor version."
    )


# --------------------------------------------------------------------------------------
# plant-owned records
# --------------------------------------------------------------------------------------
class AcceptanceDetermination(BaseModel):
    """One plant-owned, versioned acceptance determination (FINAL, CORRECTED or VOID)."""

    determination_id: str = Field(description="Plant business ID, POTW-DET-2026-####.")
    determination_version: int = Field(ge=1, description="Integer version, starting at 1.")
    discharge_request_id: str = Field(description="The exact discharge_request_id covered.")
    discharge_request_version: int = Field(ge=1, description="The exact request version covered.")
    industrial_user_id: str = Field(description="Industrial-user account echoed from the request.")
    lab_result_id: str = Field(description="The exact lab_result_id evaluated.")
    lab_result_version: int = Field(ge=1, description="The exact lab result version evaluated.")
    decision: Literal["ACCEPTED", "CONDITIONAL", "REJECTED"] = Field(description="Wire decision enum.")
    authorized_volume_gallons: float = Field(ge=0, description="Authorized gallons floored to 0.1 gal.")
    surcharge_usd: float = Field(ge=0, description="Decimal USD rounded half-up to cents.")
    valid_from: str = Field(description="Inclusive authorization start instant.")
    valid_through: str = Field(description="Inclusive authorization end instant.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire status; VOID is terminal.")
    determined_at: str = Field(description="Export instant, set to current_time when created.")
    supersedes_determination_version: Optional[int] = Field(
        description="Null on version 1, otherwise the immediate predecessor version."
    )
    review_reasons: List[ReviewReason] = Field(
        default_factory=list, description="Local-only closed-set review reasons."
    )


class DischargeReceipt(BaseModel):
    """Plant-owned local custody record of an actual physical discharge."""

    receipt_id: str = Field(description="Plant-local ID, RCPT-2026-####.")
    determination_id: str = Field(description="Determination business ID under which product arrived.")
    determination_version: int = Field(ge=1, description="Exact determination version authorizing receipt.")
    received_volume_gallons: float = Field(gt=0, description="Actual received volume in decimal gallons.")
    received_at: str = Field(description="Actual physical receipt instant, ISO 8601 with offset.")
    bod5_mg_l: int = Field(ge=0, description="BOD5 mg/L copied from the determination's cited result.")
    status: Literal["ACTIVE", "VOID"] = Field(description="Local status; VOID releases capacity.")
    voided_at: Optional[str] = Field(description="Null while ACTIVE; else the voiding instant.")
    void_reason: Optional[VoidReason] = Field(description="Null while ACTIVE; else the local void reason.")


# --------------------------------------------------------------------------------------
# database
# --------------------------------------------------------------------------------------
def _default_program() -> DischargeProgram:
    return DischargeProgram(
        industrial_user_id=INDUSTRIAL_USER_ID,
        airport_id=AIRPORT_ID,
        discharge_point="airport interceptor high-strength connection",
        discharge_route="SEWER",
        season_start="2026-11-01",
        season_end="2027-03-31",
        discharge_hours_start="06:00",
        discharge_hours_end="16:00",
        discharge_days=[
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
        ],
        max_authorization_gallons=12000.0,
        max_authorization_hours=24,
        daily_gallons_cap=40000.0,
        daily_bod5_lb_cap=45.0,
        bod5_baseline_mg_l=250,
        acceptance_charge_usd=150.0,
        strength_rate_usd_per_lb=4.17,
        authorization_horizon_days=14,
    )


def _default_limits() -> Dict[str, LocalLimit]:
    return {
        "LL-BOD5": LocalLimit(
            limit_code="LL-BOD5", analyte="BOD5", min_value=None, max_value=600.0, unit="mg/L"
        ),
        "LL-GLY": LocalLimit(
            limit_code="LL-GLY",
            analyte="GLYCOL_PERCENT",
            min_value=None,
            max_value=5.0,
            unit="percent",
        ),
        "LL-PH": LocalLimit(
            limit_code="LL-PH", analyte="PH", min_value=5.0, max_value=11.0, unit="pH"
        ),
    }


class MainModel(BaseModel):
    """Complete CattaraugusWastewater state: evidence, determinations, receipts, references."""

    current_time: str = Field(
        default="2026-11-16T14:00:00+00:00",
        description="Authoritative plant clock as a timezone-aware ISO 8601 instant.",
    )
    discharge_requests: Dict[str, DischargeRequest] = Field(
        default_factory=dict, description="Received discharge-request versions keyed ID#vN."
    )
    lab_results: Dict[str, LabResult] = Field(
        default_factory=dict, description="Received laboratory-result versions keyed ID#vN."
    )
    acceptance_determinations: Dict[str, AcceptanceDetermination] = Field(
        default_factory=dict, description="Exported determination versions keyed ID#vN."
    )
    discharge_receipts: Dict[str, DischargeReceipt] = Field(
        default_factory=dict, description="Local custody receipts keyed by receipt_id."
    )
    discharge_program: DischargeProgram = Field(
        default_factory=_default_program, description="POTW-FRR-0142 airport program reference row."
    )
    local_limits: Dict[str, LocalLimit] = Field(
        default_factory=_default_limits, description="Local concentration limits keyed by limit_code."
    )
    determination_seq: int = Field(default=0, ge=0, description="Last issued determination number.")
    receipt_seq: int = Field(default=0, ge=0, description="Last issued receipt number.")


AUTHORING_POLICY = {
    "seed": [
        "/discharge_requests",
        "/lab_results",
        "/acceptance_determinations",
        "/discharge_receipts",
        "/discharge_program",
        "/local_limits",
    ],
    "advance": [
        "/discharge_requests",
        "/lab_results",
        "/acceptance_determinations",
        "/discharge_receipts",
    ],
    "protected": [
        "/discharge_requests/*/discharge_request_id",
        "/lab_results/*/result_id",
        "/acceptance_determinations/*/determination_id",
        "/discharge_receipts/*/receipt_id",
    ],
    "collections": {
        "/discharge_receipts": {
            "key": "receipt_id",
            "counter": "/receipt_seq",
            "counter_prefix": "RCPT-2026-",
        }
    },
}


# --------------------------------------------------------------------------------------
# authoring validation
# --------------------------------------------------------------------------------------
def _instant_or_die(raw: str, label: str) -> datetime:
    parsed = _try_instant(raw)
    if parsed is None:
        raise ValueError("{} must be a timezone-aware ISO 8601 instant, got {!r}".format(label, raw))
    return parsed


def _check_request_rows(state: MainModel) -> None:
    by_id: Dict[str, List[DischargeRequest]] = {}
    for key, row in state.discharge_requests.items():
        expected = _record_key(row.discharge_request_id, row.discharge_request_version)
        if key != expected:
            raise ValueError(
                "discharge request row {} must be stored under {}".format(key, expected)
            )
        by_id.setdefault(row.discharge_request_id, []).append(row)
    for request_id, rows in by_id.items():
        rows.sort(key=lambda r: r.discharge_request_version)
        versions = [r.discharge_request_version for r in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                "discharge request {} versions {} must be contiguous from 1".format(
                    request_id, versions
                )
            )
        for row in rows:
            if row.discharge_request_version == 1:
                if row.supersedes_discharge_request_version is not None:
                    raise ValueError(
                        "discharge request {} version 1 must have supersedes_discharge_request_version null".format(
                            request_id
                        )
                    )
            elif row.supersedes_discharge_request_version != row.discharge_request_version - 1:
                raise ValueError(
                    "discharge request {} version {} must supersede version {}".format(
                        request_id, row.discharge_request_version, row.discharge_request_version - 1
                    )
                )
        voided = [r for r in rows if r.status == "VOID"]
        if voided and voided[0].discharge_request_version != rows[-1].discharge_request_version:
            raise ValueError(
                "discharge request {} has a VOID version at {}; a VOID version is terminal for the ID".format(
                    request_id, voided[0].discharge_request_version
                )
            )
        for row in rows:
            start = _instant_or_die(
                row.requested_discharge_start,
                "{} v{} requested_discharge_start".format(request_id, row.discharge_request_version),
            )
            end = _instant_or_die(
                row.requested_discharge_end,
                "{} v{} requested_discharge_end".format(request_id, row.discharge_request_version),
            )
            if end <= start:
                raise ValueError(
                    "discharge request {} v{} requested_discharge_end must be after requested_discharge_start".format(
                        request_id, row.discharge_request_version
                    )
                )
            if row.volume_gallons <= 0:
                raise ValueError(
                    "discharge request {} v{} volume_gallons must be greater than zero".format(
                        request_id, row.discharge_request_version
                    )
                )


def _check_result_rows(state: MainModel) -> None:
    by_id: Dict[str, List[LabResult]] = {}
    for key, row in state.lab_results.items():
        expected = _record_key(row.result_id, row.result_version)
        if key != expected:
            raise ValueError("lab result row {} must be stored under {}".format(key, expected))
        by_id.setdefault(row.result_id, []).append(row)
    for result_id, rows in by_id.items():
        rows.sort(key=lambda r: r.result_version)
        versions = [r.result_version for r in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                "lab result {} versions {} must be contiguous from 1".format(result_id, versions)
            )
        for row in rows:
            seen: Dict[str, str] = {}
            for reading in row.results:
                if reading.analyte in seen:
                    raise ValueError(
                        "lab result {} v{} repeats analyte {}".format(
                            result_id, row.result_version, reading.analyte
                        )
                    )
                seen[reading.analyte] = reading.unit
            if set(seen) != {"GLYCOL_PERCENT", "BOD5", "PH"}:
                raise ValueError(
                    "lab result {} v{} must carry exactly GLYCOL_PERCENT, BOD5 and PH".format(
                        result_id, row.result_version
                    )
                )
            if row.result_version == 1:
                if row.supersedes_result_version is not None:
                    raise ValueError(
                        "lab result {} version 1 must have supersedes_result_version null".format(
                            result_id
                        )
                    )
                if row.status not in ("FINAL", "VOID"):
                    raise ValueError(
                        "lab result {} version 1 status must be FINAL or VOID".format(result_id)
                    )
            else:
                if row.supersedes_result_version != row.result_version - 1:
                    raise ValueError(
                        "lab result {} version {} must supersede version {}".format(
                            result_id, row.result_version, row.result_version - 1
                        )
                    )
                if row.status not in ("CORRECTED", "VOID"):
                    raise ValueError(
                        "lab result {} version {} status must be CORRECTED or VOID".format(
                            result_id, row.result_version
                        )
                    )
        for row in rows[1:]:
            predecessor = rows[row.result_version - 2]
            if _instant_or_die(row.resulted_at, "resulted_at") != _instant_or_die(
                predecessor.resulted_at, "resulted_at"
            ):
                raise ValueError(
                    "lab result {} v{} must preserve resulted_at from v{}".format(
                        result_id, row.result_version, predecessor.result_version
                    )
                )
        voided = [r for r in rows if r.status == "VOID"]
        if voided and voided[0].result_version != rows[-1].result_version:
            raise ValueError(
                "lab result {} has a VOID version at {}; a VOID version is terminal for the ID".format(
                    result_id, voided[0].result_version
                )
            )


def _check_determinations(state: MainModel) -> None:
    by_id: Dict[str, List[AcceptanceDetermination]] = {}
    for key, row in state.acceptance_determinations.items():
        expected = _record_key(row.determination_id, row.determination_version)
        if key != expected:
            raise ValueError(
                "acceptance determination row {} must be stored under {}".format(key, expected)
            )
        by_id.setdefault(row.determination_id, []).append(row)
    for determination_id, rows in by_id.items():
        rows.sort(key=lambda r: r.determination_version)
        versions = [r.determination_version for r in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                "acceptance determination {} versions {} must be contiguous from 1".format(
                    determination_id, versions
                )
            )
        for row in rows:
            if row.determination_version == 1:
                if row.supersedes_determination_version is not None:
                    raise ValueError(
                        "determination {} version 1 must have supersedes_determination_version null".format(
                            determination_id
                        )
                    )
            elif row.supersedes_determination_version != row.determination_version - 1:
                raise ValueError(
                    "determination {} version {} must supersede version {}".format(
                        determination_id, row.determination_version, row.determination_version - 1
                    )
                )
            request_key = _record_key(row.discharge_request_id, row.discharge_request_version)
            if request_key not in state.discharge_requests:
                raise ValueError(
                    "determination {} v{} cites discharge request {} which the plant does not hold".format(
                        determination_id, row.determination_version, request_key
                    )
                )
            result_key = _record_key(row.lab_result_id, row.lab_result_version)
            if result_key not in state.lab_results:
                raise ValueError(
                    "determination {} v{} cites lab result {} which the plant does not hold".format(
                        determination_id, row.determination_version, result_key
                    )
                )
            if row.decision == "REJECTED":
                if row.authorized_volume_gallons != 0 or row.surcharge_usd != 0:
                    raise ValueError(
                        "determination {} v{} is REJECTED and must carry 0.0 gallons and 0.00 USD".format(
                            determination_id, row.determination_version
                        )
                    )
            elif row.authorized_volume_gallons <= 0:
                raise ValueError(
                    "determination {} v{} is {} and must authorize a positive volume".format(
                        determination_id, row.determination_version, row.decision
                    )
                )
            start = _instant_or_die(row.valid_from, "valid_from")
            end = _instant_or_die(row.valid_through, "valid_through")
            if end <= start:
                raise ValueError(
                    "determination {} v{} valid_through must be after valid_from".format(
                        determination_id, row.determination_version
                    )
                )
            _instant_or_die(row.determined_at, "determined_at")
        voided = [r for r in rows if r.status == "VOID"]
        if voided and voided[0].determination_version != rows[-1].determination_version:
            raise ValueError(
                "determination {} has a VOID version at {}; a VOID version is terminal".format(
                    determination_id, voided[0].determination_version
                )
            )


def _check_receipts(state: MainModel) -> None:
    active_totals: Dict[str, Decimal] = {}
    for key, receipt in state.discharge_receipts.items():
        if key != receipt.receipt_id:
            raise ValueError("discharge receipt row {} must be keyed by its receipt_id".format(key))
        determination_key = _record_key(receipt.determination_id, receipt.determination_version)
        determination = state.acceptance_determinations.get(determination_key)
        if determination is None:
            raise ValueError(
                "discharge receipt {} names determination {} which was never exported".format(
                    receipt.receipt_id, determination_key
                )
            )
        if receipt.status == "VOID":
            if receipt.voided_at is None or receipt.void_reason is None:
                raise ValueError(
                    "discharge receipt {} is VOID and must carry voided_at and void_reason".format(
                        receipt.receipt_id
                    )
                )
            continue
        if receipt.voided_at is not None or receipt.void_reason is not None:
            raise ValueError(
                "discharge receipt {} is ACTIVE and must have null voided_at and void_reason".format(
                    receipt.receipt_id
                )
            )
        if determination.decision not in ("ACCEPTED", "CONDITIONAL"):
            raise ValueError(
                "discharge receipt {} is ACTIVE under a {} determination".format(
                    receipt.receipt_id, determination.decision
                )
            )
        received_at = _instant_or_die(receipt.received_at, "received_at")
        valid_from = _instant_or_die(determination.valid_from, "valid_from")
        valid_through = _instant_or_die(determination.valid_through, "valid_through")
        if received_at < valid_from or received_at > valid_through:
            raise ValueError(
                "discharge receipt {} received_at {} falls outside the authorized window {} - {}".format(
                    receipt.receipt_id, receipt.received_at, determination.valid_from, determination.valid_through
                )
            )
        result = state.lab_results.get(
            _record_key(determination.lab_result_id, determination.lab_result_version)
        )
        if result is not None:
            bod5 = next((int(r.value) for r in result.results if r.analyte == "BOD5"), None)
            if bod5 is not None and bod5 != receipt.bod5_mg_l:
                raise ValueError(
                    "discharge receipt {} bod5_mg_l must be {} from the cited lab result, got {}".format(
                        receipt.receipt_id, bod5, receipt.bod5_mg_l
                    )
                )
        active_totals[determination_key] = active_totals.get(
            determination_key, Decimal(0)
        ) + Decimal(str(receipt.received_volume_gallons))
    for determination_key, total in active_totals.items():
        determination = state.acceptance_determinations[determination_key]
        authorized = Decimal(str(determination.authorized_volume_gallons))
        if total > authorized:
            raise ValueError(
                "acting receipts for determination {} total {} gal, above the authorized {}".format(
                    determination_key, total, authorized
                )
            )


def _check_history_preserved(before: MainModel, after: MainModel) -> None:
    for field_name in ("discharge_requests", "lab_results", "acceptance_determinations"):
        before_rows = getattr(before, field_name)
        after_rows = getattr(after, field_name)
        for key, row in before_rows.items():
            other = after_rows.get(key)
            if other is None:
                raise ValueError(
                    "{} row {} was removed; received and exported versions are permanent".format(
                        field_name, key
                    )
                )
            if other.model_dump() != row.model_dump():
                raise ValueError(
                    "{} row {} was edited; record a new version instead of changing committed history".format(
                        field_name, key
                    )
                )
    for key, row in before.discharge_receipts.items():
        other = after.discharge_receipts.get(key)
        if other is None:
            raise ValueError(
                "discharge receipt {} was removed; void it instead of deleting committed history".format(key)
            )
        if row.status == other.status:
            if other.model_dump() != row.model_dump():
                raise ValueError(
                    "discharge receipt {} was edited while {}; void it and record a new receipt".format(
                        key, row.status
                    )
                )
        else:
            if row.status != "ACTIVE" or other.status != "VOID":
                raise ValueError(
                    "discharge receipt {} may only move ACTIVE -> VOID, not {} -> {}".format(
                        key, row.status, other.status
                    )
                )
            for field_name in (
                "determination_id",
                "determination_version",
                "received_volume_gallons",
                "received_at",
                "bod5_mg_l",
            ):
                if getattr(other, field_name) != getattr(row, field_name):
                    raise ValueError(
                        "discharge receipt {} changed {} while being voided".format(key, field_name)
                    )
            if other.voided_at is None or other.void_reason is None:
                raise ValueError(
                    "discharge receipt {} must record voided_at and void_reason when voided".format(key)
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check cross-record invariants for Seed and Advance edits without mutating inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance', got {!r}".format(mode))
    before_state = MainModel(**before)
    after_state = MainModel(**after)
    _check_request_rows(after_state)
    _check_result_rows(after_state)
    _check_determinations(after_state)
    _check_receipts(after_state)
    _check_history_preserved(before_state, after_state)


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class CattaraugusWastewater:
    """Industrial pretreatment console of the Cattaraugus Wastewater Treatment Plant."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- clock and parsing ----------------
    def _now(self) -> datetime:
        parsed = _try_instant(self.config.current_time)
        if parsed is None:
            raise ValueError("current_time must be a timezone-aware ISO 8601 instant")
        return parsed

    @staticmethod
    def _fmt_local(moment: datetime) -> str:
        return moment.astimezone(LOCAL_TZ).isoformat()

    @staticmethod
    def _instant(raw: str, field: str) -> datetime:
        parsed = _try_instant(raw) if isinstance(raw, str) else None
        if parsed is None:
            raise _Refusal(
                "invalid_instant",
                "{} must be a timezone-aware ISO 8601 date-time string.".format(field),
                field,
            )
        return parsed

    # ---------------- collection helpers ----------------
    def _requests_for(self, request_id: str) -> List[DischargeRequest]:
        rows = [
            r
            for r in self.config.discharge_requests.values()
            if r.discharge_request_id == request_id
        ]
        return sorted(rows, key=lambda r: r.discharge_request_version)

    def _results_for(self, result_id: str) -> List[LabResult]:
        rows = [r for r in self.config.lab_results.values() if r.result_id == result_id]
        return sorted(rows, key=lambda r: r.result_version)

    def _determinations_for(self, determination_id: str) -> List[AcceptanceDetermination]:
        rows = [
            d
            for d in self.config.acceptance_determinations.values()
            if d.determination_id == determination_id
        ]
        return sorted(rows, key=lambda d: d.determination_version)

    def _request_current_version(self, request_id: str) -> Optional[int]:
        rows = self._requests_for(request_id)
        if not rows:
            return None
        if any(r.status == "VOID" for r in rows):
            return None
        return rows[-1].discharge_request_version

    def _result_current_version(self, result_id: str) -> Optional[int]:
        rows = self._results_for(result_id)
        if not rows:
            return None
        if any(r.status == "VOID" for r in rows):
            return None
        return rows[-1].result_version

    def _determination_current_version(self, determination_id: str) -> Optional[int]:
        rows = self._determinations_for(determination_id)
        if not rows:
            return None
        if any(d.status == "VOID" for d in rows):
            return None
        return rows[-1].determination_version

    @staticmethod
    def _next_version(versions: List[int], version: int) -> Optional[int]:
        return version + 1 if (version + 1) in versions else None

    # ---------------- serializers ----------------
    def _request_view(self, row: DischargeRequest) -> dict:
        versions = [r.discharge_request_version for r in self._requests_for(row.discharge_request_id)]
        current = self._request_current_version(row.discharge_request_id)
        return {
            "discharge_request_id": row.discharge_request_id,
            "discharge_request_version": row.discharge_request_version,
            "airport_id": row.airport_id,
            "industrial_user_id": row.industrial_user_id,
            "container_id": row.container_id,
            "volume_gallons": row.volume_gallons,
            "discharge_route": row.discharge_route,
            "lab_result_id": row.lab_result_id,
            "lab_result_version": row.lab_result_version,
            "requested_discharge_start": row.requested_discharge_start,
            "requested_discharge_end": row.requested_discharge_end,
            "status": row.status,
            "supersedes_discharge_request_version": row.supersedes_discharge_request_version,
            "is_current": current is not None and current == row.discharge_request_version,
            "superseded_by_version": self._next_version(versions, row.discharge_request_version),
        }

    def _result_view(self, row: LabResult) -> dict:
        versions = [r.result_version for r in self._results_for(row.result_id)]
        current = self._result_current_version(row.result_id)
        return {
            "result_id": row.result_id,
            "result_version": row.result_version,
            "lab_id": row.lab_id,
            "sample_order_id": row.sample_order_id,
            "sample_order_version": row.sample_order_version,
            "airport_id": row.airport_id,
            "container_id": row.container_id,
            "results": [
                {"analyte": reading.analyte, "value": reading.value, "unit": reading.unit}
                for reading in row.results
            ],
            "status": row.status,
            "resulted_at": row.resulted_at,
            "supersedes_result_version": row.supersedes_result_version,
            "is_current": current is not None and current == row.result_version,
            "superseded_by_version": self._next_version(versions, row.result_version),
        }

    def _determination_stale(self, row: AcceptanceDetermination) -> bool:
        return (
            self._request_current_version(row.discharge_request_id)
            != row.discharge_request_version
            or self._result_current_version(row.lab_result_id) != row.lab_result_version
        )

    def _determination_view(self, row: AcceptanceDetermination) -> dict:
        versions = [
            d.determination_version
            for d in self._determinations_for(row.determination_id)
        ]
        current = self._determination_current_version(row.determination_id)
        payload = self._determination_wire(row)
        payload["is_current"] = current is not None and current == row.determination_version
        payload["superseded_by_version"] = self._next_version(versions, row.determination_version)
        payload["evidence_stale"] = self._determination_stale(row)
        payload["review_reasons"] = list(row.review_reasons)
        return payload

    @staticmethod
    def _determination_wire(row: AcceptanceDetermination) -> dict:
        return {
            "determination_id": row.determination_id,
            "determination_version": row.determination_version,
            "discharge_request_id": row.discharge_request_id,
            "discharge_request_version": row.discharge_request_version,
            "industrial_user_id": row.industrial_user_id,
            "lab_result_id": row.lab_result_id,
            "lab_result_version": row.lab_result_version,
            "decision": row.decision,
            "authorized_volume_gallons": row.authorized_volume_gallons,
            "surcharge_usd": row.surcharge_usd,
            "valid_from": row.valid_from,
            "valid_through": row.valid_through,
            "status": row.status,
            "determined_at": row.determined_at,
            "supersedes_determination_version": row.supersedes_determination_version,
        }

    @staticmethod
    def _receipt_view(row: DischargeReceipt) -> dict:
        return {
            "receipt_id": row.receipt_id,
            "determination_id": row.determination_id,
            "determination_version": row.determination_version,
            "received_volume_gallons": row.received_volume_gallons,
            "received_at": row.received_at,
            "bod5_mg_l": row.bod5_mg_l,
            "status": row.status,
            "voided_at": row.voided_at,
            "void_reason": row.void_reason,
        }

    # ---------------- id allocation ----------------
    def _allocate_determination_id(self) -> Tuple[str, int]:
        sequence = self.config.determination_seq
        taken = {d.determination_id for d in self.config.acceptance_determinations.values()}
        while True:
            sequence += 1
            candidate = "POTW-DET-2026-{:04d}".format(sequence)
            if candidate not in taken:
                return candidate, sequence

    def _allocate_receipt_id(self) -> Tuple[str, int]:
        sequence = self.config.receipt_seq
        taken = set(self.config.discharge_receipts.keys())
        while True:
            sequence += 1
            candidate = "RCPT-2026-{:04d}".format(sequence)
            if candidate not in taken:
                return candidate, sequence

    # ---------------- evidence loading ----------------
    def _load_evidence(
        self,
        discharge_request_id: str,
        discharge_request_version: int,
        lab_result_id: str,
        lab_result_version: int,
    ) -> Tuple[DischargeRequest, LabResult]:
        request_id = _require_text(discharge_request_id, "discharge_request_id")
        request_version = _require_int(discharge_request_version, "discharge_request_version")
        result_id = _require_text(lab_result_id, "lab_result_id")
        result_version = _require_int(lab_result_version, "lab_result_version")
        request = self.config.discharge_requests.get(_record_key(request_id, request_version))
        if request is None:
            raise _Refusal(
                "evidence_not_received",
                "Discharge request {} version {} has not been received.".format(
                    request_id, request_version
                ),
                "discharge_request_version",
            )
        if self._request_current_version(request_id) != request_version:
            raise _Refusal(
                "evidence_not_current",
                "Discharge request {} version {} is not the current non-VOID version.".format(
                    request_id, request_version
                ),
                "discharge_request_version",
            )
        if request.lab_result_id != result_id:
            raise _Refusal(
                "lab_result_mismatch",
                "lab_result_id must equal the laboratory result cited by discharge request {} version {} ({}).".format(
                    request_id, request_version, request.lab_result_id
                ),
                "lab_result_id",
            )
        result = self.config.lab_results.get(_record_key(result_id, result_version))
        if result is None:
            raise _Refusal(
                "evidence_not_received",
                "Lab result {} version {} has not been received.".format(result_id, result_version),
                "lab_result_version",
            )
        if self._result_current_version(result_id) != result_version:
            raise _Refusal(
                "evidence_not_current",
                "Lab result {} version {} is not the current non-VOID version.".format(
                    result_id, result_version
                ),
                "lab_result_version",
            )
        return request, result

    # ---------------- limits and capacity ----------------
    def _limit_reason(self, analyte: str, value: Decimal) -> Optional[str]:
        reasons = {
            "BOD5": "LIMIT_BOD5_EXCEEDED",
            "PH": "LIMIT_PH_EXCEEDED",
            "GLYCOL_PERCENT": "LIMIT_GLYCOL_EXCEEDED",
        }
        code = reasons[analyte]
        limits = sorted(
            (l for l in self.config.local_limits.values() if l.analyte == analyte),
            key=lambda l: l.limit_code,
        )
        for limit in limits:
            if limit.min_value is not None and value < Decimal(str(limit.min_value)):
                return code
            if limit.max_value is not None and value > Decimal(str(limit.max_value)):
                return code
        return None

    def _live_determinations(
        self, exclude: Optional[Tuple[str, int]]
    ) -> List[AcceptanceDetermination]:
        live: List[AcceptanceDetermination] = []
        identifiers = sorted(
            {d.determination_id for d in self.config.acceptance_determinations.values()}
        )
        for determination_id in identifiers:
            current = self._determination_current_version(determination_id)
            if current is None:
                continue
            if exclude is not None and (determination_id, current) == exclude:
                continue
            row = self.config.acceptance_determinations[
                _record_key(determination_id, current)
            ]
            if row.decision not in ("ACCEPTED", "CONDITIONAL"):
                continue
            live.append(row)
        return live

    def _determination_bod5(self, row: AcceptanceDetermination) -> Optional[int]:
        result = self.config.lab_results.get(
            _record_key(row.lab_result_id, row.lab_result_version)
        )
        if result is None:
            return None
        for reading in result.results:
            if reading.analyte == "BOD5":
                return int(reading.value)
        return None

    @staticmethod
    def _window_touches_day(row: AcceptanceDetermination, day: date) -> bool:
        start = _try_instant(row.valid_from)
        end = _try_instant(row.valid_through)
        if start is None or end is None:
            return False
        return start.astimezone(LOCAL_TZ).date() <= day <= end.astimezone(LOCAL_TZ).date()

    def _capacity_for_day(
        self, day: date, exclude: Optional[Tuple[str, int]]
    ) -> dict:
        program = self.config.discharge_program
        gallons = Decimal(0)
        pounds = Decimal(0)
        determination_ids: List[str] = []
        receipt_ids: List[str] = []

        def _received_on(receipt: DischargeReceipt, target: date) -> bool:
            moment = _try_instant(receipt.received_at)
            return moment is not None and moment.astimezone(LOCAL_TZ).date() == target

        # ACTIVE receipts are aggregated per business determination_id: one physical
        # discharge is consumed exactly once, by the live determination of its
        # determination_id, whatever version of that determination is current. Only
        # receipts actually received on the requested local day take part in that day's
        # balance; a receipt received on another day is counted on its own receipt day.
        receipts_by_id: Dict[str, List[DischargeReceipt]] = {}
        for receipt in self.config.discharge_receipts.values():
            if receipt.status != "ACTIVE":
                continue
            receipts_by_id.setdefault(receipt.determination_id, []).append(receipt)
        for rows in receipts_by_id.values():
            rows.sort(
                key=lambda r: (
                    _try_instant(r.received_at) or _SORT_EPOCH,
                    r.receipt_id,
                )
            )

        live = self._live_determinations(exclude)
        counted_ids = set()

        for row in live:
            if not self._window_touches_day(row, day):
                continue
            authorized = Decimal(str(row.authorized_volume_gallons))
            same_day = [
                receipt
                for receipt in receipts_by_id.get(row.determination_id, [])
                if _received_on(receipt, day)
            ]
            received = sum(
                (Decimal(str(receipt.received_volume_gallons)) for receipt in same_day),
                Decimal(0),
            )
            gallons += max(authorized, received)
            bod5 = self._determination_bod5(row)
            base = Decimal(bod5) if bod5 is not None else Decimal(0)
            mass_mg = Decimal(0)
            authorized_left = authorized
            for receipt in same_day:
                volume = Decimal(str(receipt.received_volume_gallons))
                covered = min(volume, authorized_left)
                mass_mg += base * covered
                authorized_left -= covered
                excess = volume - covered
                if excess > 0:
                    mass_mg += Decimal(receipt.bod5_mg_l) * excess
                    receipt_ids.append(receipt.receipt_id)
            mass_mg += base * authorized_left
            pounds += mass_mg * LB_PER_MG_L_GALLON
            counted_ids.add(row.determination_id)
            determination_ids.append(row.determination_id)

        for determination_id in sorted(receipts_by_id):
            if determination_id in counted_ids:
                continue
            for receipt in receipts_by_id[determination_id]:
                if not _received_on(receipt, day):
                    continue
                volume = Decimal(str(receipt.received_volume_gallons))
                gallons += volume
                pounds += Decimal(receipt.bod5_mg_l) * volume * LB_PER_MG_L_GALLON
                receipt_ids.append(receipt.receipt_id)

        return {
            "local_date": day.isoformat(),
            "timezone": PROGRAM_TIMEZONE,
            "daily_gallons_cap": program.daily_gallons_cap,
            "daily_bod5_lb_cap": program.daily_bod5_lb_cap,
            "gallons": gallons,
            "pounds": pounds,
            "determination_ids": sorted(set(determination_ids)),
            "receipt_ids": sorted(set(receipt_ids)),
        }

    def _occupied_intervals(
        self,
        start: datetime,
        end: datetime,
        exclude: Optional[Tuple[str, int]],
    ) -> List[Tuple[datetime, datetime]]:
        intervals: List[Tuple[datetime, datetime]] = []
        for row in self._live_determinations(exclude):
            window_start = _try_instant(row.valid_from)
            window_end = _try_instant(row.valid_through)
            if window_start is None or window_end is None:
                continue
            clipped_start = max(window_start, start)
            clipped_end = min(window_end, end)
            if clipped_end > clipped_start:
                intervals.append((clipped_start, clipped_end))
        return intervals

    def _feasible_window(
        self,
        request: DischargeRequest,
        now: datetime,
        exclude: Optional[Tuple[str, int]],
    ) -> Optional[Tuple[datetime, datetime]]:
        program = self.config.discharge_program
        requested_start = self._instant(
            request.requested_discharge_start, "requested_discharge_start"
        )
        requested_end = self._instant(request.requested_discharge_end, "requested_discharge_end")
        horizon = now + timedelta(days=program.authorization_horizon_days)
        lower = max(requested_start, now)
        upper = min(requested_end, horizon)

        season_start = datetime.combine(
            date.fromisoformat(program.season_start), clock_time(0, 0), tzinfo=LOCAL_TZ
        )
        season_end = datetime.combine(
            date.fromisoformat(program.season_end) + timedelta(days=1),
            clock_time(0, 0),
            tzinfo=LOCAL_TZ,
        )
        lower = max(lower, season_start)
        upper = min(upper, season_end)
        if upper <= lower:
            return None

        hours_start = clock_time.fromisoformat(program.discharge_hours_start)
        hours_end = clock_time.fromisoformat(program.discharge_hours_end)
        allowed_days = set(program.discharge_days)
        occupied = self._occupied_intervals(lower, upper, exclude)
        max_span = timedelta(hours=program.max_authorization_hours)

        day = lower.astimezone(LOCAL_TZ).date()
        last_day = upper.astimezone(LOCAL_TZ).date()
        guard = 0
        while day <= last_day and guard < 400:
            guard += 1
            if WEEKDAY_NAMES[day.weekday()] in allowed_days:
                slot_start = datetime.combine(day, hours_start, tzinfo=LOCAL_TZ)
                slot_end = datetime.combine(day, hours_end, tzinfo=LOCAL_TZ)
                start = max(slot_start, lower)
                end = min(slot_end, upper, start + max_span)
                if end > start:
                    gaps = _subtract_intervals(start, end, occupied)
                    if gaps:
                        return gaps[0]
            day += timedelta(days=1)
        return None

    # ---------------- evaluation ----------------
    def _evaluate(
        self,
        request: DischargeRequest,
        result: LabResult,
        exclude: Optional[Tuple[str, int]],
    ) -> dict:
        program = self.config.discharge_program
        now = self._now()
        readings = {reading.analyte: reading for reading in result.results}
        bod5 = Decimal(int(readings["BOD5"].value))
        ph = Decimal(str(readings["PH"].value))
        glycol = Decimal(str(readings["GLYCOL_PERCENT"].value))

        reasons: List[str] = []
        if request.airport_id != AIRPORT_ID or result.airport_id != AIRPORT_ID:
            reasons.append("AIRPORT_ID_MISMATCH")
        if request.industrial_user_id != INDUSTRIAL_USER_ID:
            reasons.append("INDUSTRIAL_USER_MISMATCH")
        if request.container_id != result.container_id:
            reasons.append("CONTAINER_MISMATCH")
        for analyte, value in (("BOD5", bod5), ("PH", ph), ("GLYCOL_PERCENT", glycol)):
            reason = self._limit_reason(analyte, value)
            if reason is not None:
                reasons.append(reason)

        requested_start = self._instant(
            request.requested_discharge_start, "requested_discharge_start"
        )
        requested_end = self._instant(request.requested_discharge_end, "requested_discharge_end")
        window = self._feasible_window(request, now, exclude) if not reasons else None
        if not reasons and window is None:
            reasons.append("WINDOW_UNUSABLE")

        if window is not None:
            capacity_day = window[0].astimezone(LOCAL_TZ).date()
        else:
            capacity_day = max(requested_start, now).astimezone(LOCAL_TZ).date()
        capacity = self._capacity_for_day(capacity_day, exclude)
        remaining_gallons = max(
            Decimal(0), Decimal(str(program.daily_gallons_cap)) - capacity["gallons"]
        )
        remaining_pounds = max(
            Decimal(0), Decimal(str(program.daily_bod5_lb_cap)) - capacity["pounds"]
        )

        authorized = Decimal(0)
        surcharge = Decimal("0.00")
        decision = "REJECTED"
        if not reasons:
            candidates = [
                Decimal(str(request.volume_gallons)),
                Decimal(str(program.max_authorization_gallons)),
                remaining_gallons,
            ]
            if bod5 > 0:
                candidates.append(remaining_pounds / (bod5 * LB_PER_MG_L_GALLON))
            volume = _floor_tenth(min(candidates))
            if remaining_gallons <= 0 or volume <= 0:
                reasons.append("CAPACITY_GALLONS_EXHAUSTED")
            elif bod5 > 0 and remaining_pounds <= 0:
                reasons.append("CAPACITY_BOD5_EXHAUSTED")
            else:
                authorized = volume
                decision = "ACCEPTED"
                if window[0] != requested_start or window[1] != requested_end:
                    decision = "CONDITIONAL"
                    reasons.append("WINDOW_NARROWED")
                if authorized < Decimal(str(request.volume_gallons)):
                    decision = "CONDITIONAL"
                    reasons.append("VOLUME_REDUCED")
                surcharge = _surcharge_for(
                    bod5,
                    authorized,
                    Decimal(program.bod5_baseline_mg_l),
                    Decimal(str(program.acceptance_charge_usd)),
                    Decimal(str(program.strength_rate_usd_per_lb)),
                )

        if decision == "REJECTED":
            authorized = Decimal(0)
            surcharge = Decimal("0.00")
            valid_from = request.requested_discharge_start
            valid_through = request.requested_discharge_end
        else:
            valid_from = self._fmt_local(window[0])
            valid_through = self._fmt_local(window[1])

        used_pounds = bod5 * authorized * LB_PER_MG_L_GALLON
        return {
            "decision": decision,
            "authorized_volume_gallons": float(authorized),
            "surcharge_usd": float(surcharge),
            "valid_from": valid_from,
            "valid_through": valid_through,
            "remaining_daily_gallons": float(
                _round2(max(Decimal(0), remaining_gallons - authorized))
            ),
            "remaining_daily_bod5_lb": float(
                _round2(max(Decimal(0), remaining_pounds - used_pounds))
            ),
            "reasons": reasons,
            "computed_at": self._fmt_local(now),
        }

    # ---------------- evidence intake ----------------
    @tool
    def import_discharge_request(
        self,
        discharge_request_id: str,
        discharge_request_version: int,
        airport_id: str,
        industrial_user_id: str,
        container_id: str,
        volume_gallons: float,
        discharge_route: Literal["SEWER"],
        lab_result_id: str,
        lab_result_version: int,
        requested_discharge_start: Annotated[
            str, Field(json_schema_extra={"format": "date-time"})
        ],
        requested_discharge_end: Annotated[
            str, Field(json_schema_extra={"format": "date-time"})
        ],
        status: Literal["SENT", "VOID"],
        supersedes_discharge_request_version: Optional[int],
    ) -> dict:
        """Receive one versioned airport discharge request and store it verbatim.

        Args:
            discharge_request_id: Airport business ID from the wire, an exact string.
            discharge_request_version: Integer version starting at 1; later versions name the
                immediate predecessor.
            airport_id: Airport identifier from the wire, stored unchanged and checked when the
                plant decides.
            industrial_user_id: Industrial-user account from the wire, stored unchanged.
            container_id: Container identifier from the wire, compared with the lab result.
            volume_gallons: Requested volume in decimal gallons (gal), greater than zero.
            discharge_route: Wire enum; only SEWER is accepted.
            lab_result_id: Laboratory result business ID cited by the request.
            lab_result_version: Laboratory result integer version cited by the request.
            requested_discharge_start: Requested start instant, timezone-aware ISO 8601.
            requested_discharge_end: Requested end instant, timezone-aware ISO 8601, after the
                start.
            status: Wire status SENT or VOID; a VOID version is terminal for the business ID.
            supersedes_discharge_request_version: Null on version 1, otherwise the immediate
                predecessor integer version.

        Returns:
            The stored request with every wire field plus is_current and superseded_by_version;
            refusals return an error envelope with code and message.
        """
        try:
            request_id = _require_text(discharge_request_id, "discharge_request_id")
            version = _require_int(discharge_request_version, "discharge_request_version")
            airport = _require_text(airport_id, "airport_id")
            account = _require_text(industrial_user_id, "industrial_user_id")
            container = _require_text(container_id, "container_id")
            cited_result_id = _require_text(lab_result_id, "lab_result_id")
            cited_result_version = _require_int(lab_result_version, "lab_result_version")
            volume = _require_number(volume_gallons, "volume_gallons")
            if volume <= 0:
                raise _Refusal(
                    "invalid_argument",
                    "volume_gallons must be greater than zero.",
                    "volume_gallons",
                )
            if discharge_route != "SEWER":
                raise _Refusal(
                    "out_of_scope_route",
                    "discharge_route must be SEWER; the plant accepts no other route.",
                    "discharge_route",
                )
            if status not in ("SENT", "VOID"):
                raise _Refusal(
                    "out_of_scope_status",
                    "status must be SENT or VOID.",
                    "status",
                )
            if supersedes_discharge_request_version is not None:
                predecessor_version = _require_int(
                    supersedes_discharge_request_version,
                    "supersedes_discharge_request_version",
                )
            else:
                predecessor_version = None
            start = self._instant(requested_discharge_start, "requested_discharge_start")
            end = self._instant(requested_discharge_end, "requested_discharge_end")
            if end <= start:
                raise _Refusal(
                    "invalid_window",
                    "requested_discharge_end must be after requested_discharge_start.",
                    "requested_discharge_end",
                )

            existing = self._requests_for(request_id)
            existing_versions = [r.discharge_request_version for r in existing]
            key = _record_key(request_id, version)
            current = self.config.discharge_requests.get(key)
            candidate = DischargeRequest(
                discharge_request_id=request_id,
                discharge_request_version=version,
                airport_id=airport,
                industrial_user_id=account,
                container_id=container,
                volume_gallons=float(volume),
                discharge_route="SEWER",
                lab_result_id=cited_result_id,
                lab_result_version=cited_result_version,
                requested_discharge_start=requested_discharge_start,
                requested_discharge_end=requested_discharge_end,
                status=status,
                supersedes_discharge_request_version=predecessor_version,
            )
            if current is not None:
                same = (
                    current.airport_id == candidate.airport_id
                    and current.industrial_user_id == candidate.industrial_user_id
                    and current.container_id == candidate.container_id
                    and current.volume_gallons == candidate.volume_gallons
                    and current.lab_result_id == candidate.lab_result_id
                    and current.lab_result_version == candidate.lab_result_version
                    and current.status == candidate.status
                    and current.supersedes_discharge_request_version
                    == candidate.supersedes_discharge_request_version
                    and _try_instant(current.requested_discharge_start)
                    == _try_instant(candidate.requested_discharge_start)
                    and _try_instant(current.requested_discharge_end)
                    == _try_instant(candidate.requested_discharge_end)
                )
                if same:
                    raise _Refusal(
                        "duplicate_import",
                        "This discharge request version has already been received.",
                        "discharge_request_version",
                    )
                raise _Refusal(
                    "version_immutable",
                    "Discharge request {} version {} is already held with different content; versions are immutable.".format(
                        request_id, version
                    ),
                    "discharge_request_version",
                )
            if any(r.status == "VOID" for r in existing):
                raise _Refusal(
                    "request_id_terminated",
                    "A VOID version of discharge request {} is terminal for that business ID; reinstatement needs a new business ID.".format(
                        request_id
                    ),
                    "discharge_request_id",
                )
            if version == 1:
                if predecessor_version is not None:
                    raise _Refusal(
                        "invalid_supersedes",
                        "Version 1 must carry supersedes_discharge_request_version null.",
                        "supersedes_discharge_request_version",
                    )
            else:
                if predecessor_version != version - 1:
                    raise _Refusal(
                        "invalid_supersedes",
                        "Version {} must supersede version {}.".format(version, version - 1),
                        "supersedes_discharge_request_version",
                    )
                predecessor_key = _record_key(request_id, version - 1)
                predecessor = self.config.discharge_requests.get(predecessor_key)
                if predecessor is None:
                    raise _Refusal(
                        "version_gap",
                        "Version {} of discharge request {} requires version {} to be received first.".format(
                            version, request_id, version - 1
                        ),
                        "discharge_request_version",
                    )
                if predecessor.status == "VOID":
                    raise _Refusal(
                        "version_after_void",
                        "Version {} of discharge request {} is VOID and terminal; no later version may be received.".format(
                            version - 1, request_id
                        ),
                        "discharge_request_version",
                    )
            if existing_versions and version != max(existing_versions) + 1:
                raise _Refusal(
                    "version_gap",
                    "Discharge request {} versions must be received in order; the next version is {}.".format(
                        request_id, max(existing_versions) + 1
                    ),
                    "discharge_request_version",
                )
        except _Refusal as refusal:
            return refusal.envelope()
        self.config.discharge_requests[key] = candidate
        return self._request_view(candidate)

    @tool
    def import_lab_result(
        self,
        result_id: str,
        result_version: int,
        lab_id: str,
        sample_order_id: str,
        sample_order_version: int,
        airport_id: str,
        container_id: str,
        results: List[Dict[str, Union[str, int, float]]],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        resulted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        supersedes_result_version: Optional[int],
    ) -> dict:
        """Receive one versioned laboratory result and store it verbatim.

        Args:
            result_id: Laboratory result business ID from the wire, an exact string.
            result_version: Integer version starting at 1; later versions name the immediate
                predecessor.
            lab_id: Laboratory identifier; only LAKEVIEW-LAB-07 is in scope.
            sample_order_id: Sample-order business ID, preserved for traceability without
                verification.
            sample_order_version: Sample-order integer version, preserved unchanged.
            airport_id: Airport identifier from the wire, stored unchanged and checked when the
                plant decides.
            container_id: Container identifier from the wire, compared with the discharge
                request.
            results: Exactly three objects with keys analyte, value and unit:
                GLYCOL_PERCENT in percent, BOD5 as an integer in mg/L, PH in pH units.
            status: Wire status FINAL, CORRECTED or VOID; a VOID version is terminal.
            resulted_at: Original analysis instant, timezone-aware ISO 8601, not after
                current_time and preserved across corrections.
            supersedes_result_version: Null on version 1, otherwise the immediate predecessor
                integer version.

        Returns:
            The stored result with every wire field plus is_current and superseded_by_version;
            refusals return an error envelope with code and message.
        """
        try:
            identifier = _require_text(result_id, "result_id")
            version = _require_int(result_version, "result_version")
            laboratory = _require_text(lab_id, "lab_id")
            order_id = _require_text(sample_order_id, "sample_order_id")
            order_version = _require_int(sample_order_version, "sample_order_version")
            airport = _require_text(airport_id, "airport_id")
            container = _require_text(container_id, "container_id")
            if status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "out_of_scope_status",
                    "status must be FINAL, CORRECTED or VOID.",
                    "status",
                )
            if laboratory != LABORATORY_ID:
                raise _Refusal(
                    "out_of_scope_lab",
                    "lab_id must be LAKEVIEW-LAB-07; the plant accepts no other laboratory.",
                    "lab_id",
                )
            readings = self._validate_readings(results)
            analysis_instant = self._instant(resulted_at, "resulted_at")
            if supersedes_result_version is not None:
                predecessor_version = _require_int(
                    supersedes_result_version, "supersedes_result_version"
                )
            else:
                predecessor_version = None

            existing = self._results_for(identifier)
            existing_versions = [r.result_version for r in existing]
            key = _record_key(identifier, version)
            current = self.config.lab_results.get(key)
            candidate = LabResult(
                result_id=identifier,
                result_version=version,
                lab_id=LABORATORY_ID,
                sample_order_id=order_id,
                sample_order_version=order_version,
                airport_id=airport,
                container_id=container,
                results=readings,
                status=status,
                resulted_at=resulted_at,
                supersedes_result_version=predecessor_version,
            )
            if current is not None:
                same = (
                    current.sample_order_id == candidate.sample_order_id
                    and current.sample_order_version == candidate.sample_order_version
                    and current.airport_id == candidate.airport_id
                    and current.container_id == candidate.container_id
                    and current.status == candidate.status
                    and current.supersedes_result_version == candidate.supersedes_result_version
                    and _try_instant(current.resulted_at) == _try_instant(candidate.resulted_at)
                    and [r.model_dump() for r in current.results]
                    == [r.model_dump() for r in candidate.results]
                )
                if same:
                    raise _Refusal(
                        "duplicate_import",
                        "This laboratory result version has already been received.",
                        "result_version",
                    )
                raise _Refusal(
                    "version_immutable",
                    "Lab result {} version {} is already held with different content; versions are immutable.".format(
                        identifier, version
                    ),
                    "result_version",
                )
            if any(r.status == "VOID" for r in existing):
                raise _Refusal(
                    "result_id_terminated",
                    "A VOID version of lab result {} is terminal for that business ID; reinstatement needs a new business ID.".format(
                        identifier
                    ),
                    "result_id",
                )
            if version == 1:
                if predecessor_version is not None:
                    raise _Refusal(
                        "invalid_supersedes",
                        "Version 1 must carry supersedes_result_version null.",
                        "supersedes_result_version",
                    )
                if status not in ("FINAL", "VOID"):
                    raise _Refusal(
                        "invalid_status",
                        "Version 1 status must be FINAL or VOID.",
                        "status",
                    )
            else:
                if predecessor_version != version - 1:
                    raise _Refusal(
                        "invalid_supersedes",
                        "Version {} must supersede version {}.".format(version, version - 1),
                        "supersedes_result_version",
                    )
                predecessor_key = _record_key(identifier, version - 1)
                predecessor = self.config.lab_results.get(predecessor_key)
                if predecessor is None:
                    raise _Refusal(
                        "version_gap",
                        "Version {} of lab result {} requires version {} to be received first.".format(
                            version, identifier, version - 1
                        ),
                        "result_version",
                    )
                if predecessor.status == "VOID":
                    raise _Refusal(
                        "version_after_void",
                        "Version {} of lab result {} is VOID and terminal; no later version may be received.".format(
                            version - 1, identifier
                        ),
                        "result_version",
                    )
                if status not in ("CORRECTED", "VOID"):
                    raise _Refusal(
                        "invalid_status",
                        "Versions after the first must be CORRECTED or VOID.",
                        "status",
                    )
                if _try_instant(predecessor.resulted_at) != analysis_instant:
                    raise _Refusal(
                        "resulted_at_changed",
                        "A new version must preserve the original resulted_at of version {}.".format(
                            version - 1
                        ),
                        "resulted_at",
                    )
            if existing_versions and version != max(existing_versions) + 1:
                raise _Refusal(
                    "version_gap",
                    "Lab result {} versions must be received in order; the next version is {}.".format(
                        identifier, max(existing_versions) + 1
                    ),
                    "result_version",
                )
            if analysis_instant > self._now():
                raise _Refusal(
                    "future_evidence",
                    "resulted_at is after current_time.",
                    "resulted_at",
                )
        except _Refusal as refusal:
            return refusal.envelope()
        self.config.lab_results[key] = candidate
        return self._result_view(candidate)

    @staticmethod
    def _validate_readings(
        results: List[Dict[str, Union[str, int, float]]]
    ) -> List[AnalyteReading]:
        if not isinstance(results, list) or len(results) != 3:
            raise _Refusal(
                "invalid_results",
                "results must be an array of exactly three objects.",
                "results",
            )
        expected_units = {"GLYCOL_PERCENT": "percent", "BOD5": "mg/L", "PH": "pH"}
        readings: List[AnalyteReading] = []
        seen: List[str] = []
        for item in results:
            if not isinstance(item, dict):
                raise _Refusal(
                    "invalid_results",
                    "Each results entry must be an object with analyte, value and unit.",
                    "results",
                )
            if set(item.keys()) != {"analyte", "value", "unit"}:
                raise _Refusal(
                    "invalid_results",
                    "Each results entry must carry exactly analyte, value and unit.",
                    "results",
                )
            analyte = item["analyte"]
            unit = item["unit"]
            value = item["value"]
            if not isinstance(analyte, str) or analyte not in expected_units:
                raise _Refusal(
                    "unknown_analyte",
                    "analyte must be GLYCOL_PERCENT, BOD5 or PH.",
                    "results",
                )
            if analyte in seen:
                raise _Refusal(
                    "duplicate_analyte",
                    "results repeats analyte {}.".format(analyte),
                    "results",
                )
            if unit != expected_units[analyte]:
                raise _Refusal(
                    "invalid_unit",
                    "{} must use unit {}.".format(analyte, expected_units[analyte]),
                    "results",
                )
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise _Refusal(
                    "invalid_analyte_value",
                    "{} value must be numeric.".format(analyte),
                    "results",
                )
            if not math.isfinite(float(value)):
                raise _Refusal(
                    "invalid_analyte_value",
                    "{} value must be finite.".format(analyte),
                    "results",
                )
            if analyte == "BOD5" and not isinstance(value, int):
                raise _Refusal(
                    "invalid_analyte_value",
                    "BOD5 must be an integer number of mg/L.",
                    "results",
                )
            seen.append(analyte)
            readings.append(AnalyteReading(analyte=analyte, value=value, unit=unit))
        if set(seen) != set(expected_units):
            raise _Refusal(
                "invalid_results",
                "results must carry GLYCOL_PERCENT, BOD5 and PH.",
                "results",
            )
        return readings

    # ---------------- evidence readback ----------------
    @tool
    def list_discharge_requests(
        self,
        discharge_request_id: Optional[str] = None,
        status: Optional[Literal["SENT", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received discharge-request versions with every wire field.

        Args:
            discharge_request_id: Optional exact business-ID filter.
            status: Optional wire-status filter, SENT or VOID.
            current_only: When true, returns only the current non-VOID version of each business
                ID. Defaults to false.
            limit: Maximum rows to return, 1-200. Defaults to 50.
            offset: Number of rows to skip. Defaults to 0.

        Returns:
            An object with items (each carrying every wire field plus is_current and
            superseded_by_version), total, limit and offset; refusals return an error envelope.
        """
        try:
            if discharge_request_id is not None:
                _require_text(discharge_request_id, "discharge_request_id")
            if status is not None and status not in ("SENT", "VOID"):
                raise _Refusal(
                    "invalid_status_filter", "status must be SENT or VOID.", "status"
                )
            _require_bool(current_only, "current_only")
            page_limit = _require_int(limit, "limit", 1)
            if page_limit > 200:
                raise _Refusal(
                    "invalid_limit", "limit must be between 1 and 200.", "limit"
                )
            page_offset = _require_int(offset, "offset", 0)
        except _Refusal as refusal:
            return refusal.envelope()
        rows = sorted(
            self.config.discharge_requests.values(),
            key=lambda r: (r.discharge_request_id, r.discharge_request_version),
        )
        items = [self._request_view(row) for row in rows]
        if discharge_request_id is not None:
            items = [i for i in items if i["discharge_request_id"] == discharge_request_id]
        if status is not None:
            items = [i for i in items if i["status"] == status]
        if current_only:
            items = [i for i in items if i["is_current"]]
        return {
            "items": items[page_offset : page_offset + page_limit],
            "total": len(items),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def list_lab_results(
        self,
        result_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received laboratory-result versions with every wire field.

        Args:
            result_id: Optional exact business-ID filter.
            status: Optional wire-status filter, FINAL, CORRECTED or VOID.
            current_only: When true, returns only the current non-VOID version of each business
                ID. Defaults to false.
            limit: Maximum rows to return, 1-200. Defaults to 50.
            offset: Number of rows to skip. Defaults to 0.

        Returns:
            An object with items (each carrying every wire field plus is_current and
            superseded_by_version), total, limit and offset; refusals return an error envelope.
        """
        try:
            if result_id is not None:
                _require_text(result_id, "result_id")
            if status is not None and status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "invalid_status_filter",
                    "status must be FINAL, CORRECTED or VOID.",
                    "status",
                )
            _require_bool(current_only, "current_only")
            page_limit = _require_int(limit, "limit", 1)
            if page_limit > 200:
                raise _Refusal(
                    "invalid_limit", "limit must be between 1 and 200.", "limit"
                )
            page_offset = _require_int(offset, "offset", 0)
        except _Refusal as refusal:
            return refusal.envelope()
        rows = sorted(
            self.config.lab_results.values(),
            key=lambda r: (r.result_id, r.result_version),
        )
        items = [self._result_view(row) for row in rows]
        if result_id is not None:
            items = [i for i in items if i["result_id"] == result_id]
        if status is not None:
            items = [i for i in items if i["status"] == status]
        if current_only:
            items = [i for i in items if i["is_current"]]
        return {
            "items": items[page_offset : page_offset + page_limit],
            "total": len(items),
            "limit": page_limit,
            "offset": page_offset,
        }

    # ---------------- review and decision ----------------
    @tool
    def preview_acceptance_determination(
        self,
        discharge_request_id: str,
        discharge_request_version: int,
        lab_result_id: str,
        lab_result_version: int,
    ) -> dict:
        """Compute the plant's acceptance result without writing or consuming capacity.

        Args:
            discharge_request_id: Exact received discharge request business ID.
            discharge_request_version: Exact received current non-VOID request version under
                review.
            lab_result_id: Exact received lab result business ID; must equal the request's cited
                lab_result_id.
            lab_result_version: Exact received current non-VOID lab result version to evaluate.

        Returns:
            decision, authorized_volume_gallons, surcharge_usd, valid_from, valid_through, the
            remaining daily gallons and BOD5 pounds after the proposal, local reasons and
            computed_at; nothing is written.
        """
        try:
            request, result = self._load_evidence(
                discharge_request_id,
                discharge_request_version,
                lab_result_id,
                lab_result_version,
            )
            return self._evaluate(request, result, None)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_acceptance_determination(
        self,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        discharge_request_id: str,
        discharge_request_version: int,
        lab_result_id: str,
        lab_result_version: int,
        determination_id: Optional[str] = None,
    ) -> dict:
        """Create, correct or void a versioned acceptance determination and emit the wire.

        Args:
            status: FINAL for a new determination, CORRECTED for a replacement version, VOID
                for a terminal withdrawal.
            discharge_request_id: Exact received discharge request business ID.
            discharge_request_version: Exact received current non-VOID request version to decide.
            lab_result_id: Exact received lab result business ID; must equal the request's cited
                lab_result_id.
            lab_result_version: Exact received current non-VOID lab result version to evaluate.
            determination_id: Omit when creating a new determination; provide the existing ID to
                correct or void it.

        Returns:
            The emitted wire object with determination_id, version, cited request and result,
            decision, authorized_volume_gallons, surcharge_usd, valid_from, valid_through,
            status, determined_at and supersedes_determination_version.
        """
        new_sequence = self.config.determination_seq
        try:
            if status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "out_of_scope_status",
                    "status must be FINAL, CORRECTED or VOID.",
                    "status",
                )
            request_id = _require_text(discharge_request_id, "discharge_request_id")
            request_version = _require_int(
                discharge_request_version, "discharge_request_version"
            )
            result_id = _require_text(lab_result_id, "lab_result_id")
            result_version = _require_int(lab_result_version, "lab_result_version")
            now = self._now()

            if status == "FINAL":
                if determination_id is not None:
                    raise _Refusal(
                        "invalid_determination_id",
                        "A FINAL determination creates a new ID; omit determination_id.",
                        "determination_id",
                    )
                request, result = self._load_evidence(
                    request_id, request_version, result_id, result_version
                )
                evaluation = self._evaluate(request, result, None)
                generated_id, new_sequence = self._allocate_determination_id()
                record = AcceptanceDetermination(
                    determination_id=generated_id,
                    determination_version=1,
                    discharge_request_id=request.discharge_request_id,
                    discharge_request_version=request.discharge_request_version,
                    industrial_user_id=request.industrial_user_id,
                    lab_result_id=result.result_id,
                    lab_result_version=result.result_version,
                    decision=evaluation["decision"],
                    authorized_volume_gallons=evaluation["authorized_volume_gallons"],
                    surcharge_usd=evaluation["surcharge_usd"],
                    valid_from=evaluation["valid_from"],
                    valid_through=evaluation["valid_through"],
                    status="FINAL",
                    determined_at=self._fmt_local(now),
                    supersedes_determination_version=None,
                    review_reasons=evaluation["reasons"],
                )
            else:
                if determination_id is None:
                    raise _Refusal(
                        "missing_determination_id",
                        "A CORRECTED or VOID version needs the existing determination_id.",
                        "determination_id",
                    )
                identifier = _require_text(determination_id, "determination_id")
                current_version = self._determination_current_version(identifier)
                if current_version is None:
                    raise _Refusal(
                        "determination_not_current",
                        "Determination {} has no current non-VOID version to replace; authorizing again needs a new determination_id.".format(
                            identifier
                        ),
                        "determination_id",
                    )
                predecessor = self.config.acceptance_determinations[
                    _record_key(identifier, current_version)
                ]
                if status == "CORRECTED":
                    if (
                        request_id != predecessor.discharge_request_id
                        or request_version != predecessor.discharge_request_version
                    ):
                        raise _Refusal(
                            "scope_mismatch",
                            "A CORRECTED version must keep the predecessor's discharge_request_id and discharge_request_version; a new request version needs a new determination_id.",
                            "discharge_request_id",
                        )
                    request, result = self._load_evidence(
                        request_id, request_version, result_id, result_version
                    )
                    evaluation = self._evaluate(
                        request, result, (identifier, current_version)
                    )
                    record = AcceptanceDetermination(
                        determination_id=identifier,
                        determination_version=current_version + 1,
                        discharge_request_id=predecessor.discharge_request_id,
                        discharge_request_version=predecessor.discharge_request_version,
                        industrial_user_id=predecessor.industrial_user_id,
                        lab_result_id=result.result_id,
                        lab_result_version=result.result_version,
                        decision=evaluation["decision"],
                        authorized_volume_gallons=evaluation["authorized_volume_gallons"],
                        surcharge_usd=evaluation["surcharge_usd"],
                        valid_from=evaluation["valid_from"],
                        valid_through=evaluation["valid_through"],
                        status="CORRECTED",
                        determined_at=self._fmt_local(now),
                        supersedes_determination_version=current_version,
                        review_reasons=evaluation["reasons"],
                    )
                else:
                    if (
                        request_id != predecessor.discharge_request_id
                        or request_version != predecessor.discharge_request_version
                        or result_id != predecessor.lab_result_id
                        or result_version != predecessor.lab_result_version
                    ):
                        raise _Refusal(
                            "scope_mismatch",
                            "A VOID version must repeat the predecessor's discharge_request_id/version and lab_result_id/version.",
                            "discharge_request_id",
                        )
                    peer_void = (
                        self._request_current_version(predecessor.discharge_request_id)
                        != predecessor.discharge_request_version
                        or self._result_current_version(predecessor.lab_result_id)
                        != predecessor.lab_result_version
                    )
                    record = AcceptanceDetermination(
                        determination_id=identifier,
                        determination_version=current_version + 1,
                        discharge_request_id=predecessor.discharge_request_id,
                        discharge_request_version=predecessor.discharge_request_version,
                        industrial_user_id=predecessor.industrial_user_id,
                        lab_result_id=predecessor.lab_result_id,
                        lab_result_version=predecessor.lab_result_version,
                        decision=predecessor.decision,
                        authorized_volume_gallons=predecessor.authorized_volume_gallons,
                        surcharge_usd=predecessor.surcharge_usd,
                        valid_from=predecessor.valid_from,
                        valid_through=predecessor.valid_through,
                        status="VOID",
                        determined_at=self._fmt_local(now),
                        supersedes_determination_version=current_version,
                        review_reasons=["PEER_VOID" if peer_void else "VOIDED_BY_OPERATOR"],
                    )
            key = _record_key(record.determination_id, record.determination_version)
        except _Refusal as refusal:
            return refusal.envelope()
        self.config.acceptance_determinations[key] = record
        self.config.determination_seq = new_sequence
        return self._determination_wire(record)

    @tool
    def list_acceptance_determinations(
        self,
        determination_id: Optional[str] = None,
        discharge_request_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported determination versions with local currentness and review flags.

        Args:
            determination_id: Optional exact determination business-ID filter.
            discharge_request_id: Optional exact discharge request business-ID filter.
            status: Optional wire-status filter, FINAL, CORRECTED or VOID.
            current_only: When true, returns only the current non-VOID version of each business
                ID. Defaults to false.
            limit: Maximum rows to return, 1-200. Defaults to 50.
            offset: Number of rows to skip. Defaults to 0.

        Returns:
            An object with items (each carrying every wire field plus is_current,
            superseded_by_version, evidence_stale and review_reasons), total, limit and offset.
        """
        try:
            if determination_id is not None:
                _require_text(determination_id, "determination_id")
            if discharge_request_id is not None:
                _require_text(discharge_request_id, "discharge_request_id")
            if status is not None and status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "invalid_status_filter",
                    "status must be FINAL, CORRECTED or VOID.",
                    "status",
                )
            _require_bool(current_only, "current_only")
            page_limit = _require_int(limit, "limit", 1)
            if page_limit > 200:
                raise _Refusal(
                    "invalid_limit", "limit must be between 1 and 200.", "limit"
                )
            page_offset = _require_int(offset, "offset", 0)
        except _Refusal as refusal:
            return refusal.envelope()
        rows = sorted(
            self.config.acceptance_determinations.values(),
            key=lambda d: (d.determination_id, d.determination_version),
        )
        items = [self._determination_view(row) for row in rows]
        if determination_id is not None:
            items = [i for i in items if i["determination_id"] == determination_id]
        if discharge_request_id is not None:
            items = [i for i in items if i["discharge_request_id"] == discharge_request_id]
        if status is not None:
            items = [i for i in items if i["status"] == status]
        if current_only:
            items = [i for i in items if i["is_current"]]
        return {
            "items": items[page_offset : page_offset + page_limit],
            "total": len(items),
            "limit": page_limit,
            "offset": page_offset,
        }

    # ---------------- custody ----------------
    @tool
    def record_discharge_receipt(
        self,
        determination_id: str,
        determination_version: int,
        received_volume_gallons: float,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record local custody of an actual physical discharge under a live determination.

        Args:
            determination_id: Exact determination business ID authorizing the discharge.
            determination_version: Exact current non-VOID determination version; its decision
                must be ACCEPTED or CONDITIONAL and its cited evidence still current.
            received_volume_gallons: Actual received volume in decimal gallons, greater than
                zero and within the remaining authorized volume.
            received_at: Actual physical receipt instant, timezone-aware ISO 8601, inside
                valid_from-valid_through inclusive and not after current_time.

        Returns:
            The ACTIVE receipt with receipt_id, determination link, received volume and instant,
            copied bod5_mg_l, status and null void fields; no wire is emitted.
        """
        receipt_id = ""
        new_sequence = self.config.receipt_seq
        try:
            identifier = _require_text(determination_id, "determination_id")
            version = _require_int(determination_version, "determination_version")
            volume = _require_number(received_volume_gallons, "received_volume_gallons")
            if volume <= 0:
                raise _Refusal(
                    "invalid_argument",
                    "received_volume_gallons must be greater than zero.",
                    "received_volume_gallons",
                )
            moment = self._instant(received_at, "received_at")
            determination = self.config.acceptance_determinations.get(
                _record_key(identifier, version)
            )
            if determination is None:
                raise _Refusal(
                    "determination_not_found",
                    "No determination {} version {} has been exported.".format(identifier, version),
                    "determination_version",
                )
            if self._determination_current_version(identifier) != version:
                raise _Refusal(
                    "determination_not_current",
                    "Determination {} version {} is not the current non-VOID version.".format(
                        identifier, version
                    ),
                    "determination_version",
                )
            if determination.decision not in ("ACCEPTED", "CONDITIONAL"):
                raise _Refusal(
                    "not_authorized",
                    "Only an ACCEPTED or CONDITIONAL determination authorizes a discharge receipt.",
                    "determination_id",
                )
            if (
                self._request_current_version(determination.discharge_request_id)
                != determination.discharge_request_version
            ):
                raise _Refusal(
                    "evidence_stale",
                    "The determination's cited discharge request version is no longer current; export a new determination version before recording custody.",
                    "determination_id",
                )
            if (
                self._result_current_version(determination.lab_result_id)
                != determination.lab_result_version
            ):
                raise _Refusal(
                    "evidence_stale",
                    "The determination's cited lab result version is no longer current; export a new determination version before recording custody.",
                    "determination_id",
                )
            valid_from = self._instant(determination.valid_from, "valid_from")
            valid_through = self._instant(determination.valid_through, "valid_through")
            if moment > self._now():
                raise _Refusal(
                    "future_receipt",
                    "received_at is after current_time.",
                    "received_at",
                )
            if moment < valid_from or moment > valid_through:
                raise _Refusal(
                    "outside_authorized_window",
                    "received_at is outside valid_from-valid_through.",
                    "received_at",
                )
            recorded = Decimal(0)
            for receipt in self.config.discharge_receipts.values():
                if (
                    receipt.status == "ACTIVE"
                    and receipt.determination_id == identifier
                    and receipt.determination_version == version
                ):
                    recorded += Decimal(str(receipt.received_volume_gallons))
                    if (
                        _try_instant(receipt.received_at) == moment
                        and Decimal(str(receipt.received_volume_gallons)) == volume
                    ):
                        raise _Refusal(
                            "duplicate_receipt",
                            "An identical ACTIVE receipt already exists for this determination version.",
                            "received_at",
                        )
            authorized = Decimal(str(determination.authorized_volume_gallons))
            if recorded + volume > authorized:
                raise _Refusal(
                    "volume_exceeds_authorization",
                    "Received volume {} gal would bring active receipts to {} gal against {} authorized gal.".format(
                        volume, recorded + volume, authorized
                    ),
                    "received_volume_gallons",
                )
            bod5 = self._determination_bod5(determination)
            if bod5 is None:
                raise _Refusal(
                    "evidence_not_received",
                    "The determination's cited lab result is not held by the plant.",
                    "determination_id",
                )
            receipt_id, new_sequence = self._allocate_receipt_id()
            record = DischargeReceipt(
                receipt_id=receipt_id,
                determination_id=identifier,
                determination_version=version,
                received_volume_gallons=float(volume),
                received_at=received_at,
                bod5_mg_l=bod5,
                status="ACTIVE",
                voided_at=None,
                void_reason=None,
            )
        except _Refusal as refusal:
            return refusal.envelope()
        self.config.discharge_receipts[receipt_id] = record
        self.config.receipt_seq = new_sequence
        return self._receipt_view(record)

    @tool
    def list_discharge_receipts(
        self,
        receipt_id: Optional[str] = None,
        determination_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local custody receipts with volumes, determination links and void status.

        Args:
            receipt_id: Optional exact local receipt ID filter.
            determination_id: Optional exact determination business-ID filter.
            status: Optional local-status filter, ACTIVE or VOID.
            limit: Maximum rows to return, 1-200. Defaults to 50.
            offset: Number of rows to skip. Defaults to 0.

        Returns:
            An object with items (receipt_id, determination link, received volume and instant,
            bod5_mg_l, status, voided_at, void_reason), total, limit and offset.
        """
        try:
            if receipt_id is not None:
                _require_text(receipt_id, "receipt_id")
            if determination_id is not None:
                _require_text(determination_id, "determination_id")
            if status is not None and status not in ("ACTIVE", "VOID"):
                raise _Refusal(
                    "invalid_status_filter", "status must be ACTIVE or VOID.", "status"
                )
            page_limit = _require_int(limit, "limit", 1)
            if page_limit > 200:
                raise _Refusal(
                    "invalid_limit", "limit must be between 1 and 200.", "limit"
                )
            page_offset = _require_int(offset, "offset", 0)
        except _Refusal as refusal:
            return refusal.envelope()
        rows = sorted(
            self.config.discharge_receipts.values(), key=lambda r: r.receipt_id
        )
        items = [self._receipt_view(row) for row in rows]
        if receipt_id is not None:
            items = [i for i in items if i["receipt_id"] == receipt_id]
        if determination_id is not None:
            items = [i for i in items if i["determination_id"] == determination_id]
        if status is not None:
            items = [i for i in items if i["status"] == status]
        return {
            "items": items[page_offset : page_offset + page_limit],
            "total": len(items),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def void_discharge_receipt(
        self,
        receipt_id: str,
        void_reason: Literal["MISTAKEN_ENTRY", "WRONG_DETERMINATION", "VOLUME_ERROR"],
    ) -> dict:
        """Void an ACTIVE local custody receipt so it stops consuming daily capacity.

        Args:
            receipt_id: Exact local receipt ID to void.
            void_reason: Local enum MISTAKEN_ENTRY, WRONG_DETERMINATION or VOLUME_ERROR.

        Returns:
            The updated receipt with status VOID, voided_at set to current_time and the recorded
            void_reason; the exported determination is not changed.
        """
        try:
            identifier = _require_text(receipt_id, "receipt_id")
            if void_reason not in ("MISTAKEN_ENTRY", "WRONG_DETERMINATION", "VOLUME_ERROR"):
                raise _Refusal(
                    "invalid_void_reason",
                    "void_reason must be MISTAKEN_ENTRY, WRONG_DETERMINATION or VOLUME_ERROR.",
                    "void_reason",
                )
            record = self.config.discharge_receipts.get(identifier)
            if record is None or record.status != "ACTIVE":
                raise _Refusal(
                    "receipt_not_active",
                    "The receipt does not exist or is already VOID.",
                    "receipt_id",
                )
            updated = record.model_copy(
                update={
                    "status": "VOID",
                    "voided_at": self._fmt_local(self._now()),
                    "void_reason": void_reason,
                }
            )
        except _Refusal as refusal:
            return refusal.envelope()
        self.config.discharge_receipts[identifier] = updated
        return self._receipt_view(updated)

    # ---------------- reference and capacity reads ----------------
    @tool
    def get_capacity_position(
        self, local_date: Annotated[str, Field(json_schema_extra={"format": "date"})]
    ) -> dict:
        """Read committed and remaining gallons and BOD5 capacity for a local calendar day.

        Args:
            local_date: Calendar date in America/New_York as YYYY-MM-DD.

        Returns:
            local_date, timezone, daily cap and committed and remaining gallons and BOD5 pounds
            for the day, plus the contributing determination and receipt IDs; no writes.
        """
        try:
            if not isinstance(local_date, str) or not _DATE_PATTERN.match(local_date):
                raise _Refusal(
                    "invalid_local_date",
                    "local_date must be a valid YYYY-MM-DD date.",
                    "local_date",
                )
            try:
                day = date.fromisoformat(local_date)
            except ValueError:
                raise _Refusal(
                    "invalid_local_date",
                    "local_date must be a valid YYYY-MM-DD date.",
                    "local_date",
                )
        except _Refusal as refusal:
            return refusal.envelope()
        position = self._capacity_for_day(day, None)
        gallons_cap = Decimal(str(position["daily_gallons_cap"]))
        pounds_cap = Decimal(str(position["daily_bod5_lb_cap"]))
        return {
            "local_date": position["local_date"],
            "timezone": position["timezone"],
            "daily_gallons_cap": float(gallons_cap),
            "committed_gallons": float(_round2(position["gallons"])),
            "remaining_gallons": float(
                _round2(max(Decimal(0), gallons_cap - position["gallons"]))
            ),
            "daily_bod5_lb_cap": float(pounds_cap),
            "committed_bod5_lb": float(_round2(position["pounds"])),
            "remaining_bod5_lb": float(
                _round2(max(Decimal(0), pounds_cap - position["pounds"]))
            ),
            "contributing_determination_ids": position["determination_ids"],
            "contributing_receipt_ids": position["receipt_ids"],
        }

    @tool
    def get_program_rules(self) -> dict:
        """Read the POTW-FRR-0142 airport discharge program and its local limits.

        Args:
            None.

        Returns:
            The designated point, route, season, hours and days, authorization and daily caps,
            BOD5 baseline, acceptance charge, strength rate, authorization horizon and the three
            local limit rows; no writes.
        """
        program = self.config.discharge_program
        limits = sorted(self.config.local_limits.values(), key=lambda l: l.limit_code)
        return {
            "industrial_user_id": program.industrial_user_id,
            "airport_id": program.airport_id,
            "discharge_point": program.discharge_point,
            "discharge_route": program.discharge_route,
            "season_start": program.season_start,
            "season_end": program.season_end,
            "discharge_hours_start": program.discharge_hours_start,
            "discharge_hours_end": program.discharge_hours_end,
            "discharge_days": list(program.discharge_days),
            "max_authorization_gallons": program.max_authorization_gallons,
            "max_authorization_hours": program.max_authorization_hours,
            "daily_gallons_cap": program.daily_gallons_cap,
            "daily_bod5_lb_cap": program.daily_bod5_lb_cap,
            "bod5_baseline_mg_l": program.bod5_baseline_mg_l,
            "acceptance_charge_usd": program.acceptance_charge_usd,
            "strength_rate_usd_per_lb": program.strength_rate_usd_per_lb,
            "authorization_horizon_days": program.authorization_horizon_days,
            "local_limits": [
                {
                    "limit_code": limit.limit_code,
                    "analyte": limit.analyte,
                    "min_value": limit.min_value,
                    "max_value": limit.max_value,
                    "unit": limit.unit,
                }
                for limit in limits
            ],
        }


DATABASE_SCHEMA = [
    AnalyteReading,
    DischargeRequest,
    LabResult,
    AcceptanceDetermination,
    DischargeReceipt,
    DischargeProgram,
    LocalLimit,
    MainModel,
]

TOOL_CLASS = CattaraugusWastewater
