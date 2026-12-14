"""TelemetryCalc: deterministic reliability and SLA calculation engine for CascadePay.

The signed-in reliability & SLA analyst discovers captured checkout-edge telemetry,
computes statistics, SLO error-budget burn, documented unit conversions and
contractual USD service credits, and saves immutable numbered impact calculations
that can be superseded or voided while preserving full lineage.
"""

from __future__ import annotations

import ast
import calendar
import hashlib
import json
import math
from datetime import date, datetime, timedelta
from decimal import (
    ROUND_CEILING,
    ROUND_HALF_UP,
    Decimal,
    InvalidOperation,
    localcontext,
)
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tz data availability differs per host
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


DEFAULT_TIMEZONE = "America/Los_Angeles"
OPENING_TIME = "2026-07-20T16:00:00+00:00"
INCIDENT_REF = "INC-2026-0720-01"

ERROR_429 = "HTTP_429_RATE_LIMIT"
ERROR_503 = "HTTP_503_UPSTREAM_UNAVAILABLE"
ERROR_CLASSES = [ERROR_429, ERROR_503]

DURATION_UNITS = ["us", "ms", "s"]
RATE_UNITS = ["rps", "rpm"]
BYTE_UNITS = ["B", "KB", "MB", "GB", "GiB"]

UNIT_DIMENSION: Dict[str, str] = {
    "us": "duration",
    "ms": "duration",
    "s": "duration",
    "rps": "rate",
    "rpm": "rate",
    "B": "bytes",
    "KB": "bytes",
    "MB": "bytes",
    "GB": "bytes",
    "GiB": "bytes",
}

UNIT_FACTOR: Dict[str, Decimal] = {
    "us": Decimal("0.000001"),
    "ms": Decimal("0.001"),
    "s": Decimal("1"),
    "rps": Decimal("1"),
    "rpm": Decimal("1") / Decimal("60"),
    "B": Decimal("1"),
    "KB": Decimal("1000"),
    "MB": Decimal("1000000"),
    "GB": Decimal("1000000000"),
    "GiB": Decimal("1073741824"),
}

ALL_UNITS = DURATION_UNITS + RATE_UNITS + BYTE_UNITS

SUPERSEDE_REASONS = [
    "LATE_TELEMETRY_BATCH",
    "MISATTRIBUTED_PRINCIPAL",
    "UNIT_MISMATCH",
    "ARITHMETIC_ERROR",
    "PATCH_INVALIDATED",
    "WINDOW_CORRECTION",
    "OTHER",
]

VOID_REASONS = [
    "WRONG_WINDOW",
    "UNIT_MISMATCH",
    "SOURCE_RETRACTED",
    "OPERATOR_ERROR",
    "DUPLICATE",
    "OTHER",
]

BURN_METHOD = (
    "burn_rate=error_ratio/error_budget_ratio; "
    "budget_minutes=rolling_window_minutes*error_budget_ratio"
)


class _Refusal(Exception):
    """Internal control-flow exception carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


_MISSING = object()


# --------------------------------------------------------------------------------------
# generic helpers
# --------------------------------------------------------------------------------------
def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _digest(value) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _run_ref(prefix: str, body: dict) -> str:
    payload = dict(body)
    payload.pop("run_ref", None)
    payload.pop("computed_at", None)
    return prefix + hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:16]


def _f(value, places: int = 10) -> float:
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    try:
        q = d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return float(d)
    return float(q)


def _decimal_str(value) -> str:
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if d == 0:
        return "0"
    text = format(d.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _sig(value: Decimal, digits: int = 12) -> Decimal:
    if value == 0:
        return Decimal("0")
    exponent = value.adjusted() - digits + 1
    return value.quantize(Decimal(1).scaleb(exponent), rounding=ROUND_HALF_UP)


def _parse_instant(text, field: str = "instant") -> datetime:
    raw = text.strip() if isinstance(text, str) else text
    if not isinstance(raw, str) or not raw:
        raise _Refusal(
            "INVALID_INSTANT",
            f"{field} must be a non-empty ISO 8601 instant with an explicit UTC offset",
            field,
        )
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("INVALID_INSTANT", f"{field} is not a valid ISO 8601 instant: {text}", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal("INVALID_INSTANT", f"{field} must include an explicit UTC offset", field)
    return parsed


def _fmt_instant(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _model_instant(text, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except Exception as exc:  # noqa: BLE001 - schema level message
        raise ValueError(f"{field} must be an ISO 8601 instant with an explicit offset: {text!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include an explicit UTC offset")
    return parsed


def _to_zone(value: datetime, zone_name: str) -> datetime:
    if ZoneInfo is None:
        return value
    try:
        return value.astimezone(ZoneInfo(zone_name))
    except Exception:  # noqa: BLE001 - fall back to the recorded offset
        return value


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_TEXT", f"{field} must be a non-empty string", field)
    return value


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_TEXT", f"{field} must be a non-empty string when supplied", field)
    return value


def _as_decimal(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_NUMBER", f"{field} must be a JSON number", field)
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal("INVALID_NUMBER", f"{field} must be finite", field)
    return Decimal(str(value))


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_INTEGER", f"{field} must be a JSON integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_INTEGER", f"{field} must be at least {minimum}", field)
    return value


def _same_number(left: Decimal, right: Decimal, places: int) -> bool:
    quantum = Decimal(1).scaleb(-places)
    return left.quantize(quantum, rounding=ROUND_HALF_UP) == right.quantize(quantum, rounding=ROUND_HALF_UP)


def _assert_match(supplied, computed, field: str, places: Optional[int] = None) -> None:
    if supplied is _MISSING:
        raise _Refusal("INCONSISTENT_DERIVATION", f"{field} is required in the supplied findings", field)
    if computed is None:
        if supplied is not None:
            raise _Refusal(
                "INCONSISTENT_DERIVATION",
                f"{field} must be null to match recomputation from the cited evidence",
                field,
            )
        return
    if isinstance(computed, bool):
        if not isinstance(supplied, bool) or supplied is not computed:
            raise _Refusal("INCONSISTENT_DERIVATION", f"{field} does not match recomputation ({computed})", field)
        return
    if isinstance(computed, int):
        if isinstance(supplied, bool) or not isinstance(supplied, int) or supplied != computed:
            raise _Refusal("INCONSISTENT_DERIVATION", f"{field} does not match recomputation ({computed})", field)
        return
    if isinstance(computed, (int, float, Decimal)):
        if isinstance(supplied, bool) or not isinstance(supplied, (int, float)):
            raise _Refusal("INCONSISTENT_DERIVATION", f"{field} must be numeric and match recomputation", field)
        if not _same_number(Decimal(str(supplied)), Decimal(str(computed)), places if places is not None else 6):
            raise _Refusal(
                "INCONSISTENT_DERIVATION",
                f"{field} does not match recomputation ({computed})",
                field,
            )
        return
    if isinstance(computed, list):
        if not isinstance(supplied, list) or sorted(str(x) for x in supplied) != sorted(str(x) for x in computed):
            raise _Refusal("INCONSISTENT_DERIVATION", f"{field} does not match recomputation", field)
        return
    if isinstance(computed, dict):
        if not isinstance(supplied, dict):
            raise _Refusal("INCONSISTENT_DERIVATION", f"{field} must be an object matching recomputation", field)
        for key, expected in computed.items():
            _assert_match(supplied.get(key, _MISSING), expected, f"{field}.{key}", places)
        return
    if supplied != computed:
        raise _Refusal("INCONSISTENT_DERIVATION", f"{field} does not match recomputation ({computed})", field)


def _statistics_body(values: List[Decimal], unit: Optional[str], percentiles: List[Decimal]) -> dict:
    count = len(values)
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_UP
        total = sum(values, Decimal(0))
        mean = total / Decimal(count)
        if count > 1:
            squared = sum(((item - mean) * (item - mean) for item in values), Decimal(0))
            stddev = _f((squared / Decimal(count - 1)).sqrt(), 6)
        else:
            stddev = None
        ordered = sorted(values)
        percentile_values: Dict[str, float] = {}
        for percentile in percentiles:
            rank = int((percentile * Decimal(count) / Decimal(100)).to_integral_value(rounding=ROUND_CEILING))
            if rank < 1:
                rank = 1
            if rank > count:
                rank = count
            percentile_values["p" + _decimal_str(percentile)] = _f(ordered[rank - 1], 6)
    return {
        "count": count,
        "sum": _f(total, 6),
        "mean": _f(mean, 6),
        "stddev": stddev,
        "min": _f(min(values), 6),
        "max": _f(max(values), 6),
        "percentiles": percentile_values,
        "unit": unit,
        "percentile_method": "nearest_rank",
        "stddev_method": "sample_n_minus_1",
    }


# --------------------------------------------------------------------------------------
# schema
# --------------------------------------------------------------------------------------
class MetricSample(BaseModel):
    value: float = Field(description="Observed sample value.")
    unit: Literal["us", "ms", "s", "rps", "rpm", "B", "KB", "MB", "GB", "GiB"] = Field(
        description="Unit from the closed TelemetryCalc catalog."
    )


class TelemetryWindow(BaseModel):
    window_id: str = Field(description="Unique capture identifier, e.g. WIN-2026-0720-0842-01.")
    capture_sequence: int = Field(ge=1, description="Monotonic capture sequence for the nominal range.")
    capture_status: Literal["CURRENT", "SUPERSEDED"] = Field(
        default="CURRENT", description="Only CURRENT captures may be cited by a saved impact calculation."
    )
    superseded_by_window_id: Optional[str] = Field(
        default=None, description="Later capture that replaced this one, or null while CURRENT."
    )
    received_at: str = Field(description="ISO 8601 instant TelemetryCalc received the capture.")
    service: str = Field(description="Service name, e.g. checkout-edge.")
    cluster: str = Field(description="Cluster name, e.g. usw2-prod-01.")
    principal_scope: Optional[str] = Field(
        default=None, description="Merchant integration principal for a principal-scoped aggregate."
    )
    aggregate_kind: Literal["INCIDENT_WINDOW", "MONTHLY_AVAILABILITY_AGGREGATE"] = Field(
        description="Nominal capture kind."
    )
    window_start: str = Field(description="Inclusive start instant with explicit offset, minute-aligned.")
    window_end: str = Field(description="Exclusive end instant with explicit offset, minute-aligned.")
    window_timezone: str = Field(default=DEFAULT_TIMEZONE, description="IANA time zone for the local label.")
    resolution_seconds: int = Field(gt=0, description="Capture resolution in seconds.")
    request_count: int = Field(ge=0, description="Total requests observed in the window.")
    error_counts: Dict[str, int] = Field(default_factory=dict, description="Closed error-class counts.")
    error_counts_by_principal: Dict[str, Dict[str, int]] = Field(
        default_factory=dict, description="Per-principal breakdown of the error-class counts."
    )
    latency_samples: List[MetricSample] = Field(default_factory=list, description="Raw latency samples.")
    throughput_samples: List[MetricSample] = Field(default_factory=list, description="Raw throughput samples.")
    payload_samples: List[MetricSample] = Field(default_factory=list, description="Raw payload-size samples.")

    @field_validator("error_counts")
    @classmethod
    def _validate_error_counts(cls, value: Dict[str, int]) -> Dict[str, int]:
        for klass, count in value.items():
            if klass not in ERROR_CLASSES:
                raise ValueError(f"error_counts has unknown class {klass!r}; accepted: {ERROR_CLASSES}")
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError(f"error_counts[{klass!r}] must be a nonnegative integer")
        return value

    @field_validator("error_counts_by_principal")
    @classmethod
    def _validate_principal_counts(cls, value: Dict[str, Dict[str, int]]) -> Dict[str, Dict[str, int]]:
        for principal, classes in value.items():
            if not principal or not principal.strip():
                raise ValueError("error_counts_by_principal keys must be non-empty principal identifiers")
            for klass, count in classes.items():
                if klass not in ERROR_CLASSES:
                    raise ValueError(
                        f"error_counts_by_principal[{principal!r}] has unknown class {klass!r}; accepted: {ERROR_CLASSES}"
                    )
                if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                    raise ValueError(f"error_counts_by_principal[{principal!r}][{klass!r}] must be a nonnegative integer")
        return value

    @model_validator(mode="after")
    def _validate_window(self):
        start = _model_instant(self.window_start, "window_start")
        end = _model_instant(self.window_end, "window_end")
        if end <= start:
            raise ValueError("window_end must be after window_start")
        if start.second or start.microsecond or end.second or end.microsecond:
            raise ValueError("window_start and window_end must be minute-aligned")
        duration = int((end - start).total_seconds())
        if self.resolution_seconds <= 0 or duration % self.resolution_seconds != 0:
            raise ValueError("resolution_seconds must be positive and divide the window duration")
        if sum(self.error_counts.values()) > self.request_count:
            raise ValueError("the sum of error_counts must not exceed request_count")
        classes = [ERROR_429, ERROR_503]
        for klass in classes:
            total = 0
            for principal, counts in self.error_counts_by_principal.items():
                total += counts.get(klass, 0)
            if self.error_counts_by_principal and total != self.error_counts.get(klass, 0):
                raise ValueError(
                    f"error_counts_by_principal totals for {klass} ({total}) must equal "
                    f"error_counts[{klass}] ({self.error_counts.get(klass, 0)})"
                )
        for name, allowed in (
            ("latency_samples", DURATION_UNITS),
            ("throughput_samples", RATE_UNITS),
            ("payload_samples", BYTE_UNITS),
        ):
            seen: List[str] = []
            for sample in getattr(self, name):
                if sample.unit not in seen:
                    seen.append(sample.unit)
            if len(seen) > 1:
                raise ValueError(f"{name} must share one unit")
            if seen and seen[0] not in allowed:
                raise ValueError(f"{name} unit {seen[0]!r} is not admissible; accepted: {allowed}")
        if self.aggregate_kind == "MONTHLY_AVAILABILITY_AGGREGATE":
            if not self.principal_scope:
                raise ValueError("MONTHLY_AVAILABILITY_AGGREGATE requires principal_scope")
            if not (28 * 86400 <= duration <= 31 * 86400):
                raise ValueError("MONTHLY_AVAILABILITY_AGGREGATE must span 28 to 31 days")
        if self.capture_status == "CURRENT" and self.superseded_by_window_id:
            raise ValueError("a CURRENT capture cannot name superseded_by_window_id")
        if self.capture_status == "SUPERSEDED" and not self.superseded_by_window_id:
            raise ValueError("a SUPERSEDED capture must name superseded_by_window_id")
        return self


class SloDefinition(BaseModel):
    slo_id: str = Field(description="SLO identifier.")
    service: str = Field(description="Service the SLO applies to.")
    metric_kind: Literal["availability"] = Field(description="Metric kind.")
    objective_ratio: float = Field(description="Target availability ratio.")
    error_budget_ratio: float = Field(description="Allowed bad-request ratio.")
    rolling_window_days: int = Field(description="Rolling SLO window length in days.")
    window_minutes: int = Field(description="Rolling window in minutes.")
    budget_minutes_total: float = Field(description="Error-budget minutes over the rolling window.")
    counted_error_classes: List[str] = Field(description="Closed list of counted error classes.")
    effective_from: str = Field(description="Instant from which this SLO version applies.")
    version: str = Field(description="SLO definition version.")

    @field_validator("counted_error_classes")
    @classmethod
    def _validate_classes(cls, value: List[str]) -> List[str]:
        if not value:
            raise ValueError("counted_error_classes must not be empty")
        for klass in value:
            if klass not in ERROR_CLASSES:
                raise ValueError(f"counted_error_classes has unknown class {klass!r}; accepted: {ERROR_CLASSES}")
        return value

    @model_validator(mode="after")
    def _validate_math(self):
        if not (0 < self.objective_ratio < 1):
            raise ValueError("objective_ratio must be between 0 and 1")
        if abs(self.error_budget_ratio - (1 - self.objective_ratio)) > 1e-12:
            raise ValueError("error_budget_ratio must equal 1 - objective_ratio")
        if self.window_minutes != self.rolling_window_days * 1440:
            raise ValueError("window_minutes must equal rolling_window_days * 1440")
        if abs(self.budget_minutes_total - self.window_minutes * self.error_budget_ratio) > 1e-9:
            raise ValueError("budget_minutes_total must equal window_minutes * error_budget_ratio")
        return self


class CreditTier(BaseModel):
    min_uptime_percent: float = Field(description="Inclusive lower uptime bound.")
    max_uptime_percent_exclusive: Optional[float] = Field(
        default=None, description="Exclusive upper uptime bound, or null for the top tier."
    )
    credit_percent: float = Field(ge=0, description="Credit percentage of the monthly recurring fee.")
    label: Optional[str] = Field(default=None, description="Human label for the tier.")


class SlaTerms(BaseModel):
    terms_code: Literal["ENT-2026", "GRW-2026", "STD-2026"] = Field(description="Contractual terms code.")
    tier_name: str = Field(description="Human tier name.")
    service: str = Field(description="Service covered by the terms.")
    objective_percent: float = Field(description="Monthly availability objective percentage.")
    measurement_basis: Literal["calendar_month"] = Field(description="Contractual measurement basis.")
    credit_tiers: List[CreditTier] = Field(description="Ordered credit tiers, descending by uptime.")
    credit_currency: Literal["USD"] = Field(description="Credit currency.")
    rounding: str = Field(description="Credit rounding rule.")
    claim_deadline_days_after_month_end: int = Field(ge=0, description="Claim window in days.")
    sole_remedy: bool = Field(description="Whether credits are the sole contractual remedy.")
    max_credit_percent: float = Field(description="Cap on any credit percentage.")
    version: str = Field(description="Terms version.")
    local_adaptation: bool = Field(description="True for CascadePay-local step-table adaptation.")

    @model_validator(mode="after")
    def _validate_tiers(self):
        if not self.credit_tiers:
            raise ValueError("credit_tiers must not be empty")
        previous_min: Optional[float] = None
        zero_tier_min: Optional[float] = None
        for tier in self.credit_tiers:
            if previous_min is not None and tier.min_uptime_percent >= previous_min:
                raise ValueError("credit_tiers must be ordered descending by min_uptime_percent")
            if tier.max_uptime_percent_exclusive is not None:
                if tier.max_uptime_percent_exclusive <= tier.min_uptime_percent:
                    raise ValueError("credit tier upper bound must exceed its lower bound")
            if tier.credit_percent == 0 and zero_tier_min is None:
                zero_tier_min = tier.min_uptime_percent
            previous_min = tier.min_uptime_percent
        if zero_tier_min is None or abs(zero_tier_min - self.objective_percent) > 1e-9:
            raise ValueError("the zero-credit tier lower bound must equal objective_percent")
        return self


class StatisticsSnapshot(BaseModel):
    count: int = Field(ge=1)
    sum: float
    mean: float
    stddev: Optional[float] = None
    min: float
    max: float
    percentiles: Dict[str, float] = Field(default_factory=dict)
    unit: Optional[str] = None
    percentile_method: Literal["nearest_rank"] = "nearest_rank"
    stddev_method: Literal["sample_n_minus_1"] = "sample_n_minus_1"
    run_ref: Optional[str] = None
    computed_at: Optional[str] = None


class BurnRateResult(BaseModel):
    slo_id: Optional[str] = None
    slo_version: Optional[str] = None
    objective_ratio: float
    error_budget_ratio: float
    rolling_window_days: int
    window_id: Optional[str] = None
    window_start: str
    window_end: str
    window_minutes: float
    request_count: int
    error_count: int
    error_ratio: float
    availability_ratio: float
    burn_rate: float
    rolling_window_minutes: int
    budget_minutes_total: float
    budget_minutes_consumed_before: float = 0.0
    budget_minutes_consumed_in_window: float
    budget_minutes_remaining: float
    projected_exhaustion_minutes: Optional[float] = None
    projected_exhaustion_at: Optional[str] = None
    will_exhaust_before_window_end: bool
    exhausted_within_analysis_window: bool
    counted_error_classes: List[str]
    method: str = BURN_METHOD
    run_ref: Optional[str] = None
    computed_at: Optional[str] = None


class ServiceCredit(BaseModel):
    terms_code: str
    terms_version: str
    monthly_uptime_percent: float
    monthly_recurring_fee_usd: float
    matched_tier: Optional[CreditTier] = None
    credit_percent: float
    credit_usd: float
    objective_percent: float
    claim_deadline: str
    sole_remedy: bool
    max_credit_percent: float
    no_credit_basis: bool
    basis_verified: bool
    basis_window_id: Optional[str] = None
    observed_monthly_uptime_percent: Optional[float] = None
    warning: Optional[str] = None
    run_ref: Optional[str] = None
    computed_at: Optional[str] = None


class ImpactCalculation(BaseModel):
    calc_ref: str
    sequence: int = Field(ge=1)
    status: Literal["ACTIVE", "SUPERSEDED", "VOIDED"]
    incident_ref: str
    service: str
    cluster: str
    window_id: str
    window_start: str
    window_end: str
    window_timezone: str
    window_local_label: str
    slo_id: str
    slo_version: str
    request_count: int
    error_count: int
    error_classes: List[str]
    error_ratio: float
    latency_p99: MetricSample
    statistics_snapshot: StatisticsSnapshot
    burn_rate_result: BurnRateResult
    service_credit: Optional[ServiceCredit] = None
    derivation_refs: List[str] = Field(default_factory=list)
    analysis_notes: str
    saved_at: str
    superseded_by_calc_ref: Optional[str] = None
    supersedes_calc_ref: Optional[str] = None
    void_reason_code: Optional[
        Literal["WRONG_WINDOW", "UNIT_MISMATCH", "SOURCE_RETRACTED", "OPERATOR_ERROR", "DUPLICATE", "OTHER"]
    ] = None
    void_note: Optional[str] = None
    downstream_refs_affected: List[str] = Field(default_factory=list)
    content_digest: str

    @field_validator("error_classes")
    @classmethod
    def _validate_error_classes(cls, value: List[str]) -> List[str]:
        if not value:
            raise ValueError("error_classes must not be empty")
        for klass in value:
            if klass not in ERROR_CLASSES:
                raise ValueError(f"error_classes has unknown class {klass!r}; accepted: {ERROR_CLASSES}")
        return value

    @model_validator(mode="after")
    def _validate_status(self):
        if self.error_count < 0 or self.error_count > self.request_count:
            raise ValueError("error_count must be between 0 and request_count")
        if self.status == "ACTIVE":
            if self.superseded_by_calc_ref:
                raise ValueError("an ACTIVE calculation cannot name superseded_by_calc_ref")
            if self.void_reason_code or self.void_note:
                raise ValueError("an ACTIVE calculation cannot carry void fields")
        elif self.status == "SUPERSEDED":
            if not self.superseded_by_calc_ref:
                raise ValueError("a SUPERSEDED calculation must name superseded_by_calc_ref")
        else:
            if not self.void_reason_code or not self.void_note:
                raise ValueError("a VOIDED calculation must carry void_reason_code and void_note")
        return self


class CalculationStatusEvent(BaseModel):
    event_id: str
    calc_ref: str
    transition: Literal["SAVED", "SUPERSEDED", "VOIDED"]
    reason_code: Optional[str] = None
    note: Optional[str] = None
    at: str
    related_calc_ref: Optional[str] = None

    @field_validator("reason_code")
    @classmethod
    def _validate_reason(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        if value not in SUPERSEDE_REASONS and value not in VOID_REASONS:
            raise ValueError(f"unknown lineage reason code {value!r}")
        return value


def _seed_windows() -> Dict[str, TelemetryWindow]:
    latency = [420, 430, 455, 480, 510, 545, 580, 610, 650, 700, 760, 820, 900, 1040, 1260, 1490, 1720, 1840]
    throughput = [95, 96, 97, 98, 99, 100, 101, 100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90]
    payload = [1.2, 1.4, 1.1, 1.6, 1.3]
    incident = TelemetryWindow(
        window_id="WIN-2026-0720-0842-01",
        capture_sequence=1,
        capture_status="CURRENT",
        superseded_by_window_id=None,
        received_at="2026-07-20T15:59:00+00:00",
        service="checkout-edge",
        cluster="usw2-prod-01",
        principal_scope=None,
        aggregate_kind="INCIDENT_WINDOW",
        window_start="2026-07-20T08:42:00-07:00",
        window_end="2026-07-20T09:00:00-07:00",
        window_timezone=DEFAULT_TIMEZONE,
        resolution_seconds=60,
        request_count=108000,
        error_counts={ERROR_429: 2400, ERROR_503: 3600},
        error_counts_by_principal={
            "MRC-API-0419": {ERROR_429: 2000, ERROR_503: 3000},
            "MRC-API-0102": {ERROR_429: 400, ERROR_503: 600},
        },
        latency_samples=[MetricSample(value=value, unit="ms") for value in latency],
        throughput_samples=[MetricSample(value=value, unit="rps") for value in throughput],
        payload_samples=[MetricSample(value=value, unit="KB") for value in payload],
    )
    monthly = TelemetryWindow(
        window_id="WIN-2026-0620-HARBORLINE-01",
        capture_sequence=1,
        capture_status="CURRENT",
        superseded_by_window_id=None,
        received_at="2026-07-20T07:05:00+00:00",
        service="checkout-edge",
        cluster="usw2-prod-01",
        principal_scope="MRC-API-0419",
        aggregate_kind="MONTHLY_AVAILABILITY_AGGREGATE",
        window_start="2026-06-20T00:00:00-07:00",
        window_end="2026-07-20T00:00:00-07:00",
        window_timezone=DEFAULT_TIMEZONE,
        resolution_seconds=86400,
        request_count=5000000,
        error_counts={ERROR_429: 4000, ERROR_503: 5760},
        error_counts_by_principal={"MRC-API-0419": {ERROR_429: 4000, ERROR_503: 5760}},
        latency_samples=[],
        throughput_samples=[],
        payload_samples=[],
    )
    return {incident.window_id: incident, monthly.window_id: monthly}


def _seed_slos() -> Dict[str, SloDefinition]:
    slo = SloDefinition(
        slo_id="checkout-edge-availability-99.9",
        service="checkout-edge",
        metric_kind="availability",
        objective_ratio=0.999,
        error_budget_ratio=0.001,
        rolling_window_days=30,
        window_minutes=43200,
        budget_minutes_total=43.2,
        counted_error_classes=[ERROR_429, ERROR_503],
        effective_from="2026-01-01T00:00:00-08:00",
        version="2026.1",
    )
    return {slo.slo_id: slo}


def _seed_terms() -> Dict[str, SlaTerms]:
    enterprise = SlaTerms(
        terms_code="ENT-2026",
        tier_name="Enterprise",
        service="checkout-edge",
        objective_percent=99.9,
        measurement_basis="calendar_month",
        credit_tiers=[
            CreditTier(min_uptime_percent=99.9, max_uptime_percent_exclusive=None, credit_percent=0, label="meets objective"),
            CreditTier(min_uptime_percent=99.0, max_uptime_percent_exclusive=99.9, credit_percent=10, label="1x credit"),
            CreditTier(min_uptime_percent=95.0, max_uptime_percent_exclusive=99.0, credit_percent=25, label="2x credit"),
            CreditTier(min_uptime_percent=0.0, max_uptime_percent_exclusive=95.0, credit_percent=50, label="3x credit"),
        ],
        credit_currency="USD",
        rounding="ROUND_HALF_UP to cents",
        claim_deadline_days_after_month_end=30,
        sole_remedy=True,
        max_credit_percent=100,
        version="2026.1",
        local_adaptation=True,
    )
    growth = SlaTerms(
        terms_code="GRW-2026",
        tier_name="Growth",
        service="checkout-edge",
        objective_percent=99.5,
        measurement_basis="calendar_month",
        credit_tiers=[
            CreditTier(min_uptime_percent=99.5, max_uptime_percent_exclusive=None, credit_percent=0, label="meets objective"),
            CreditTier(min_uptime_percent=99.0, max_uptime_percent_exclusive=99.5, credit_percent=10, label="1x credit"),
            CreditTier(min_uptime_percent=0.0, max_uptime_percent_exclusive=99.0, credit_percent=25, label="2x credit"),
        ],
        credit_currency="USD",
        rounding="ROUND_HALF_UP to cents",
        claim_deadline_days_after_month_end=30,
        sole_remedy=True,
        max_credit_percent=100,
        version="2026.1",
        local_adaptation=True,
    )
    standard = SlaTerms(
        terms_code="STD-2026",
        tier_name="Standard",
        service="checkout-edge",
        objective_percent=99.0,
        measurement_basis="calendar_month",
        credit_tiers=[
            CreditTier(min_uptime_percent=99.0, max_uptime_percent_exclusive=None, credit_percent=0, label="meets objective"),
            CreditTier(min_uptime_percent=95.0, max_uptime_percent_exclusive=99.0, credit_percent=5, label="1x credit"),
            CreditTier(min_uptime_percent=0.0, max_uptime_percent_exclusive=95.0, credit_percent=10, label="2x credit"),
        ],
        credit_currency="USD",
        rounding="ROUND_HALF_UP to cents",
        claim_deadline_days_after_month_end=30,
        sole_remedy=True,
        max_credit_percent=100,
        version="2026.1",
        local_adaptation=True,
    )
    return {terms.terms_code: terms for terms in (enterprise, growth, standard)}


class TelemetryCalcModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned instant every tool reads as now.")
    telemetry_windows: Dict[str, TelemetryWindow] = Field(default_factory=_seed_windows)
    slo_definitions: Dict[str, SloDefinition] = Field(default_factory=_seed_slos)
    sla_terms: Dict[str, SlaTerms] = Field(default_factory=_seed_terms)
    impact_calculations: Dict[str, ImpactCalculation] = Field(default_factory=dict)
    calculation_events: Dict[str, CalculationStatusEvent] = Field(default_factory=dict)
    event_seq: int = Field(default=0, description="Monotonic lineage event counter.")


AUTHORING_POLICY = {
    "seed": ["/telemetry_windows", "/slo_definitions", "/sla_terms"],
    "advance": ["/telemetry_windows"],
    "protected": ["/impact_calculations", "/calculation_events", "/event_seq"],
    "collections": {
        "/telemetry_windows": {"key": "window_id"},
        "/slo_definitions": {"key": "slo_id"},
        "/sla_terms": {"key": "terms_code"},
        "/impact_calculations": {"key": "calc_ref"},
        "/calculation_events": {"key": "event_id"},
    },
}


def _nominal_range(window: TelemetryWindow):
    return (
        window.service,
        window.cluster,
        window.aggregate_kind,
        window.principal_scope,
        window.window_start,
        window.window_end,
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate TelemetryCalc domain invariants for a Seed/Advance edit."""
    try:
        state = TelemetryCalcModel(**after)
    except Exception as exc:  # noqa: BLE001 - surface as ValueError for the author
        raise ValueError(f"TelemetryCalc state is invalid: {exc}") from exc

    current: Dict[tuple, str] = {}
    by_range: Dict[tuple, List[TelemetryWindow]] = {}
    for window_id, window in state.telemetry_windows.items():
        by_range.setdefault(_nominal_range(window), []).append(window)
        if window.capture_status == "CURRENT":
            if _nominal_range(window) in current:
                raise ValueError(
                    f"telemetry_windows[{window_id}] is a second CURRENT capture for the same nominal range; "
                    "only one CURRENT capture is accepted"
                )
            current[_nominal_range(window)] = window_id
        if window.superseded_by_window_id:
            target = state.telemetry_windows.get(window.superseded_by_window_id)
            if target is None:
                raise ValueError(
                    f"telemetry_windows[{window_id}].superseded_by_window_id "
                    f"{window.superseded_by_window_id!r} does not exist"
                )
            if target.capture_sequence <= window.capture_sequence:
                raise ValueError(
                    f"telemetry_windows[{window_id}].superseded_by_window_id must name a capture with a higher sequence"
                )
            if _nominal_range(target) != _nominal_range(window):
                raise ValueError(
                    f"telemetry_windows[{window_id}].superseded_by_window_id must share the same nominal range"
                )
    for nominal, windows in by_range.items():
        sequences = [window.capture_sequence for window in windows]
        if len(sequences) != len(set(sequences)):
            raise ValueError(f"telemetry_windows capture_sequence must be unique for nominal range {nominal}")

    for calc_ref, calc in state.impact_calculations.items():
        window = state.telemetry_windows.get(calc.window_id)
        if window is None:
            raise ValueError(f"impact_calculations[{calc_ref}].window_id {calc.window_id!r} does not exist")
        slo = state.slo_definitions.get(calc.slo_id)
        if slo is None:
            raise ValueError(f"impact_calculations[{calc_ref}].slo_id {calc.slo_id!r} does not exist")
        for klass in calc.error_classes:
            if klass not in slo.counted_error_classes:
                raise ValueError(
                    f"impact_calculations[{calc_ref}].error_classes includes {klass!r}, "
                    f"which is not counted by {calc.slo_id}"
                )
        if calc.service_credit and calc.service_credit.terms_code not in state.sla_terms:
            raise ValueError(
                f"impact_calculations[{calc_ref}].service_credit.terms_code "
                f"{calc.service_credit.terms_code!r} does not exist"
            )
        if calc.supersedes_calc_ref:
            predecessor = state.impact_calculations.get(calc.supersedes_calc_ref)
            if predecessor is None:
                raise ValueError(
                    f"impact_calculations[{calc_ref}].supersedes_calc_ref {calc.supersedes_calc_ref!r} does not exist"
                )
            if predecessor.superseded_by_calc_ref != calc_ref:
                raise ValueError(
                    f"impact_calculations[{calc_ref}].supersedes_calc_ref must point back through "
                    "superseded_by_calc_ref"
                )
        if calc.superseded_by_calc_ref and calc.superseded_by_calc_ref not in state.impact_calculations:
            raise ValueError(
                f"impact_calculations[{calc_ref}].superseded_by_calc_ref {calc.superseded_by_calc_ref!r} does not exist"
            )

    active_by_incident: Dict[str, str] = {}
    sequences_by_incident: Dict[str, List[int]] = {}
    for calc_ref, calc in state.impact_calculations.items():
        sequences_by_incident.setdefault(calc.incident_ref, []).append(calc.sequence)
        if calc.status == "ACTIVE":
            if calc.incident_ref in active_by_incident:
                raise ValueError(
                    f"impact_calculations[{calc_ref}] would be a second ACTIVE calculation for {calc.incident_ref}; "
                    f"{active_by_incident[calc.incident_ref]} is already ACTIVE"
                )
            active_by_incident[calc.incident_ref] = calc_ref
    for incident_ref, sequences in sequences_by_incident.items():
        if len(sequences) != len(set(sequences)):
            raise ValueError(f"impact_calculations sequence must be unique per incident {incident_ref}")

    last_event: Dict[str, CalculationStatusEvent] = {}
    for event_id, event in state.calculation_events.items():
        if event.calc_ref not in state.impact_calculations:
            raise ValueError(f"calculation_events[{event_id}].calc_ref {event.calc_ref!r} does not exist")
        if event.related_calc_ref and event.related_calc_ref not in state.impact_calculations:
            raise ValueError(f"calculation_events[{event_id}].related_calc_ref {event.related_calc_ref!r} does not exist")
        last_event[event.calc_ref] = event
    expected = {"ACTIVE": "SAVED", "SUPERSEDED": "SUPERSEDED", "VOIDED": "VOIDED"}
    for calc_ref, calc in state.impact_calculations.items():
        event = last_event.get(calc_ref)
        if event is None:
            raise ValueError(f"impact_calculations[{calc_ref}] has no lineage event")
        if event.transition != expected[calc.status]:
            raise ValueError(
                f"impact_calculations[{calc_ref}] status {calc.status} requires its latest lineage "
                f"transition to be {expected[calc.status]}, found {event.transition}"
            )


class TelemetryCalc:
    """Deterministic reliability and SLA quantitative engine for CascadePay Cloud Operations."""

    def __init__(self, config: dict):
        self.config = TelemetryCalcModel(**config)

    # ------------------------------------------------------------------ internals
    def _now(self) -> str:
        return self.config.current_time

    def _current_dt(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time, "current_time")
        except _Refusal:
            return _parse_instant(OPENING_TIME, "current_time")

    def _window(self, window_id: str) -> TelemetryWindow:
        window = self.config.telemetry_windows.get(window_id)
        if window is None:
            raise _Refusal("UNKNOWN_WINDOW", "No telemetry window exists for the supplied window_id", "window_id")
        return window

    def _slo(self, slo_id: str) -> SloDefinition:
        slo = self.config.slo_definitions.get(slo_id)
        if slo is None:
            raise _Refusal("UNKNOWN_SLO", "No SLO definition exists for the supplied slo_id", "slo_id")
        return slo

    def _terms(self, terms_code: str) -> SlaTerms:
        terms = self.config.sla_terms.get(terms_code)
        if terms is None:
            raise _Refusal("UNKNOWN_TERMS", "No SLA terms exist for the supplied terms_code", "terms_code")
        return terms

    def _local_label(self, window: TelemetryWindow) -> str:
        start = _to_zone(_parse_instant(window.window_start, "window_start"), window.window_timezone)
        end = _to_zone(_parse_instant(window.window_end, "window_end"), window.window_timezone)
        if start.date() == end.date():
            return f"{start:%Y-%m-%d %H:%M}-{end:%H:%M} {window.window_timezone}"
        return f"{start:%Y-%m-%d %H:%M} - {end:%Y-%m-%d %H:%M} {window.window_timezone}"

    def _available_metrics(self, window: TelemetryWindow) -> List[str]:
        metrics = ["error_counts"]
        if window.error_counts_by_principal:
            metrics.append("error_counts_by_principal")
        if window.latency_samples:
            metrics.append("latency_samples")
        if window.throughput_samples:
            metrics.append("throughput_samples")
        if window.payload_samples:
            metrics.append("payload_samples")
        return metrics

    def _window_summary(self, window: TelemetryWindow) -> dict:
        return {
            "window_id": window.window_id,
            "capture_sequence": window.capture_sequence,
            "capture_status": window.capture_status,
            "service": window.service,
            "cluster": window.cluster,
            "principal_scope": window.principal_scope,
            "aggregate_kind": window.aggregate_kind,
            "window_start": window.window_start,
            "window_end": window.window_end,
            "window_local_label": self._local_label(window),
            "resolution_seconds": window.resolution_seconds,
            "request_count": window.request_count,
            "available_metrics": self._available_metrics(window),
            "has_principal_breakdown": bool(window.error_counts_by_principal),
            "superseded_by_window_id": window.superseded_by_window_id,
        }

    def _burn_body(
        self,
        *,
        slo: Optional[SloDefinition],
        objective: Decimal,
        rolling_days: int,
        window_id: Optional[str],
        window_start: str,
        window_end: str,
        window_minutes: Decimal,
        request_count: int,
        error_count: int,
        counted_classes: List[str],
        consumed_before: Decimal,
        slo_version: Optional[str],
    ) -> dict:
        with localcontext() as ctx:
            ctx.prec = 28
            ctx.rounding = ROUND_HALF_UP
            budget_ratio = Decimal(1) - objective
            if budget_ratio <= 0:
                raise _Refusal("INVALID_BURN_INPUT", "objective_ratio must be below 1 so an error budget exists", "objective_ratio")
            requests = Decimal(request_count)
            errors = Decimal(error_count)
            error_ratio = errors / requests
            availability = Decimal(1) - error_ratio
            burn_rate = error_ratio / budget_ratio
            rolling_minutes = Decimal(rolling_days * 1440)
            budget_total = rolling_minutes * budget_ratio
            consumed_in_window = window_minutes * burn_rate
            remaining_raw = budget_total - consumed_before - consumed_in_window
            remaining = remaining_raw if remaining_raw > 0 else Decimal(0)
            start_dt = _parse_instant(window_start, "window_start")
            end_dt = _parse_instant(window_end, "window_end")
            exhausted = remaining == 0
            if exhausted:
                projected_minutes: Optional[Decimal] = Decimal(0)
                projected_at: Optional[str] = _fmt_instant(end_dt)
            elif burn_rate == 0:
                projected_minutes = None
                projected_at = None
            else:
                projected_minutes = remaining / burn_rate
                projected_at = _fmt_instant(end_dt + timedelta(seconds=float(projected_minutes * Decimal(60))))
            horizon = start_dt + timedelta(days=rolling_days)
            will_exhaust = projected_at is not None and _parse_instant(projected_at, "projected_exhaustion_at") <= horizon
        return {
            "slo_id": slo.slo_id if slo is not None else None,
            "slo_version": slo_version,
            "objective_ratio": _f(objective, 10),
            "error_budget_ratio": _f(budget_ratio, 10),
            "rolling_window_days": rolling_days,
            "window_id": window_id,
            "window_start": window_start,
            "window_end": window_end,
            "window_minutes": _f(window_minutes, 6),
            "request_count": request_count,
            "error_count": error_count,
            "error_ratio": _f(error_ratio, 10),
            "availability_ratio": _f(availability, 10),
            "burn_rate": _f(burn_rate, 10),
            "rolling_window_minutes": rolling_days * 1440,
            "budget_minutes_total": _f(budget_total, 6),
            "budget_minutes_consumed_before": _f(consumed_before, 6),
            "budget_minutes_consumed_in_window": _f(consumed_in_window, 6),
            "budget_minutes_remaining": _f(remaining, 6),
            "projected_exhaustion_minutes": None if projected_minutes is None else _f(projected_minutes, 6),
            "projected_exhaustion_at": projected_at,
            "will_exhaust_before_window_end": bool(will_exhaust),
            "exhausted_within_analysis_window": bool(exhausted),
            "counted_error_classes": list(counted_classes),
            "method": BURN_METHOD,
        }

    def _resolve_burn_scope(
        self,
        slo_id: Optional[str],
        objective_ratio: Optional[float],
        rolling_window_days: Optional[int],
        counted_error_classes: Optional[List[str]],
    ):
        slo: Optional[SloDefinition] = None
        if slo_id is not None:
            slo_id = _require_text(slo_id, "slo_id")
            slo = self._slo(slo_id)
            objective = Decimal(str(slo.objective_ratio))
            if objective_ratio is not None:
                explicit = _as_decimal(objective_ratio, "objective_ratio")
                if explicit != objective:
                    raise _Refusal(
                        "CONFLICTING_OBJECTIVE",
                        f"objective_ratio {objective_ratio} disagrees with {slo_id} objective {slo.objective_ratio}",
                        "objective_ratio",
                    )
            if rolling_window_days is not None:
                supplied_days = _as_int(rolling_window_days, "rolling_window_days", 1)
                if supplied_days != slo.rolling_window_days:
                    raise _Refusal(
                        "CONFLICTING_ROLLING_WINDOW",
                        f"rolling_window_days {supplied_days} disagrees with {slo_id} rolling window "
                        f"{slo.rolling_window_days}",
                        "rolling_window_days",
                    )
            rolling = slo.rolling_window_days
            default_classes = list(slo.counted_error_classes)
        else:
            if objective_ratio is None:
                raise _Refusal(
                    "INVALID_BURN_INPUT",
                    "supply slo_id or an explicit objective_ratio between 0 and 1",
                    "slo_id",
                )
            objective = _as_decimal(objective_ratio, "objective_ratio")
            if not (Decimal(0) < objective < Decimal(1)):
                raise _Refusal("INVALID_BURN_INPUT", "objective_ratio must be between 0 and 1", "objective_ratio")
            rolling = _as_int(rolling_window_days, "rolling_window_days", 1) if rolling_window_days is not None else 30
            default_classes = list(ERROR_CLASSES)
        if counted_error_classes is None:
            classes = default_classes
        else:
            if not isinstance(counted_error_classes, list) or not counted_error_classes:
                raise _Refusal(
                    "INVALID_BURN_INPUT",
                    "counted_error_classes must be a non-empty list of counted classes",
                    "counted_error_classes",
                )
            classes = []
            for klass in counted_error_classes:
                if not isinstance(klass, str) or klass not in ERROR_CLASSES:
                    raise _Refusal(
                        "INVALID_ERROR_CLASS",
                        f"unknown error class {klass!r}; accepted: {ERROR_CLASSES}",
                        "counted_error_classes",
                    )
                if klass not in default_classes:
                    raise _Refusal(
                        "INVALID_ERROR_CLASS",
                        f"{klass!r} is not counted by the selected SLO",
                        "counted_error_classes",
                    )
                if klass not in classes:
                    classes.append(klass)
        return slo, objective, rolling, classes

    def _credit_result(
        self,
        terms: SlaTerms,
        uptime: Decimal,
        fee: Decimal,
        basis_window: Optional[TelemetryWindow],
    ) -> dict:
        objective = Decimal(str(terms.objective_percent))
        matched: Optional[CreditTier] = None
        for tier in terms.credit_tiers:
            low = Decimal(str(tier.min_uptime_percent))
            high = None if tier.max_uptime_percent_exclusive is None else Decimal(str(tier.max_uptime_percent_exclusive))
            if uptime >= low and (high is None or uptime < high):
                matched = tier
                break
        if matched is None:
            raise _Refusal("NO_MATCHING_TIER", "No credit tier matches the supplied uptime percentage", "monthly_uptime_percent")
        no_credit = uptime >= objective
        credit_percent = Decimal(0) if no_credit else Decimal(str(matched.credit_percent))
        credit_usd = (fee * credit_percent / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        now_local = _to_zone(self._current_dt(), DEFAULT_TIMEZONE)
        last_day = calendar.monthrange(now_local.year, now_local.month)[1]
        deadline = date(now_local.year, now_local.month, last_day) + timedelta(
            days=terms.claim_deadline_days_after_month_end
        )

        basis_verified = False
        observed: Optional[float] = None
        warning = "Monthly availability basis not substantiated; supply availability_basis_window_id."
        if basis_window is not None:
            if basis_window.request_count <= 0:
                raise _Refusal(
                    "INVALID_BASIS",
                    "the cited monthly availability basis window has no requests and cannot substantiate uptime",
                    "availability_basis_window_id",
                )
            observed_decimal = (
                Decimal(1) - Decimal(sum(basis_window.error_counts.values())) / Decimal(basis_window.request_count)
            ) * Decimal(100)
            observed = _f(observed_decimal, 6)
            if not _same_number(observed_decimal, uptime, 4):
                raise _Refusal(
                    "BASIS_MISMATCH",
                    "monthly_uptime_percent does not match the cited monthly availability window",
                    "monthly_uptime_percent",
                )
            basis_verified = True
            warning = None

        return {
            "terms_code": terms.terms_code,
            "terms_version": terms.version,
            "monthly_uptime_percent": _f(uptime, 6),
            "monthly_recurring_fee_usd": _f(fee, 2),
            "matched_tier": None
            if matched is None
            else {
                "min_uptime_percent": matched.min_uptime_percent,
                "max_uptime_percent_exclusive": matched.max_uptime_percent_exclusive,
                "credit_percent": matched.credit_percent,
                "label": matched.label,
            },
            "credit_percent": _f(credit_percent, 6),
            "credit_usd": float(credit_usd),
            "objective_percent": terms.objective_percent,
            "claim_deadline": deadline.isoformat(),
            "sole_remedy": terms.sole_remedy,
            "max_credit_percent": terms.max_credit_percent,
            "no_credit_basis": bool(no_credit),
            "basis_verified": basis_verified,
            "basis_window_id": basis_window.window_id if basis_window is not None else None,
            "observed_monthly_uptime_percent": observed,
            "warning": warning,
        }

    def _validate_credit_basis(self, window: TelemetryWindow, terms: SlaTerms) -> None:
        if window.capture_status != "CURRENT":
            raise _Refusal(
                "STALE_WINDOW",
                "the cited availability basis window is SUPERSEDED; cite the current monthly capture",
                "availability_basis_window_id",
            )
        if window.aggregate_kind != "MONTHLY_AVAILABILITY_AGGREGATE":
            raise _Refusal(
                "INVALID_BASIS",
                "the cited basis window must be a MONTHLY_AVAILABILITY_AGGREGATE, not the incident window",
                "availability_basis_window_id",
            )
        start = _parse_instant(window.window_start, "window_start")
        end = _parse_instant(window.window_end, "window_end")
        days = (end - start).total_seconds() / 86400.0
        if not (28 <= days <= 31):
            raise _Refusal(
                "INVALID_BASIS",
                "the cited basis window must span 28 to 31 days",
                "availability_basis_window_id",
            )
        if window.service != terms.service:
            raise _Refusal(
                "BASIS_MISMATCH",
                f"the cited basis window service {window.service!r} does not match terms service {terms.service!r}",
                "availability_basis_window_id",
            )

    def _next_calc_identity(self, incident_ref: str, start_sequence: int = 1):
        base = "CALC-" + incident_ref[4:]
        sequence = start_sequence
        existing = [calc.sequence for calc in self.config.impact_calculations.values() if calc.incident_ref == incident_ref]
        if existing:
            sequence = max(sequence, max(existing) + 1)
        while True:
            calc_ref = base if sequence == 1 else f"{base}-{sequence:02d}"
            if calc_ref not in self.config.impact_calculations:
                return sequence, calc_ref
            sequence += 1

    def _next_event(self, offset: int = 0):
        number = self.config.event_seq + 1 + offset
        while f"EVT-{number:04d}" in self.config.calculation_events:
            number += 1
        return number, f"EVT-{number:04d}"

    def _prepare_calculation(self, findings: dict, incident_ref: str, service: str, cluster: str) -> dict:
        if not isinstance(findings, dict):
            raise _Refusal("INVALID_FINDINGS", "findings must be a JSON object", "findings")
        window_id = _require_text(findings.get("window_id"), "findings.window_id")
        window = self._window(window_id)
        if window.capture_status != "CURRENT":
            raise _Refusal(
                "STALE_WINDOW",
                "The cited telemetry window is SUPERSEDED; cite the current capture and recompute",
                "findings.window_id",
            )
        if _parse_instant(window.window_end, "window_end") > self._current_dt():
            raise _Refusal("INVALID_WINDOW", "the cited telemetry window has not closed yet", "findings.window_id")
        if service != window.service or cluster != window.cluster:
            raise _Refusal(
                "WINDOW_MISMATCH",
                f"service/cluster {service}/{cluster} do not match the cited window "
                f"{window.service}/{window.cluster}",
                "findings.service",
            )
        supplied_start = findings.get("window_start")
        supplied_end = findings.get("window_end")
        supplied_label = findings.get("window_local_label")
        if supplied_start is not None and supplied_start != window.window_start:
            raise _Refusal("WINDOW_MISMATCH", "window_start does not match the cited telemetry window", "findings.window_start")
        if supplied_end is not None and supplied_end != window.window_end:
            raise _Refusal("WINDOW_MISMATCH", "window_end does not match the cited telemetry window", "findings.window_end")
        if supplied_label is not None and supplied_label != self._local_label(window):
            raise _Refusal(
                "WINDOW_MISMATCH",
                "window_local_label does not match the cited telemetry window",
                "findings.window_local_label",
            )
        slo_id = _require_text(findings.get("slo_id"), "findings.slo_id")
        slo = self._slo(slo_id)
        if slo.service != window.service:
            raise _Refusal("SLO_MISMATCH", "the selected SLO does not cover the cited window service", "findings.slo_id")

        error_classes = findings.get("error_classes")
        if not isinstance(error_classes, list) or not error_classes:
            raise _Refusal(
                "INVALID_ERROR_CLASS",
                "error_classes must be a non-empty array of counted error classes",
                "findings.error_classes",
            )
        selected: List[str] = []
        for klass in error_classes:
            if not isinstance(klass, str) or klass not in ERROR_CLASSES:
                raise _Refusal("INVALID_ERROR_CLASS", f"unknown error class {klass!r}; accepted: {ERROR_CLASSES}", "findings.error_classes")
            if klass not in slo.counted_error_classes:
                raise _Refusal(
                    "INVALID_ERROR_CLASS",
                    f"{klass!r} is not counted by {slo.slo_id}",
                    "findings.error_classes",
                )
            if klass not in selected:
                selected.append(klass)

        supplied_burn = findings.get("burn_rate_result")
        if not isinstance(supplied_burn, dict):
            raise _Refusal(
                "INCONSISTENT_DERIVATION",
                "burn_rate_result must be the object returned by compute_burn_rate",
                "findings.burn_rate_result",
            )
        raw_before = supplied_burn.get("budget_minutes_consumed_before", 0)
        consumed_before = _as_decimal(raw_before, "findings.burn_rate_result.budget_minutes_consumed_before")
        if consumed_before < 0:
            raise _Refusal(
                "INVALID_BURN_INPUT",
                "budget_minutes_consumed_before must not be negative",
                "findings.burn_rate_result.budget_minutes_consumed_before",
            )

        start = _parse_instant(window.window_start, "window_start")
        end = _parse_instant(window.window_end, "window_end")
        window_minutes = Decimal(int((end - start).total_seconds())) / Decimal(60)
        error_count = sum(window.error_counts.get(klass, 0) for klass in selected)
        burn_body = self._burn_body(
            slo=slo,
            objective=Decimal(str(slo.objective_ratio)),
            rolling_days=slo.rolling_window_days,
            window_id=window.window_id,
            window_start=window.window_start,
            window_end=window.window_end,
            window_minutes=window_minutes,
            request_count=window.request_count,
            error_count=error_count,
            counted_classes=selected,
            consumed_before=consumed_before,
            slo_version=slo.version,
        )
        burn_fields = [
            ("slo_id", None),
            ("slo_version", None),
            ("objective_ratio", 10),
            ("error_budget_ratio", 10),
            ("rolling_window_days", None),
            ("window_id", None),
            ("window_start", None),
            ("window_end", None),
            ("window_minutes", 6),
            ("request_count", None),
            ("error_count", None),
            ("error_ratio", 10),
            ("availability_ratio", 10),
            ("burn_rate", 10),
            ("rolling_window_minutes", None),
            ("budget_minutes_total", 6),
            ("budget_minutes_consumed_before", 6),
            ("budget_minutes_consumed_in_window", 6),
            ("budget_minutes_remaining", 6),
            ("projected_exhaustion_minutes", 6),
            ("projected_exhaustion_at", None),
            ("will_exhaust_before_window_end", None),
            ("exhausted_within_analysis_window", None),
            ("counted_error_classes", None),
        ]
        for field_name, places in burn_fields:
            _assert_match(
                supplied_burn.get(field_name, _MISSING),
                burn_body[field_name],
                f"findings.burn_rate_result.{field_name}",
                places,
            )

        if not window.latency_samples:
            raise _Refusal(
                "NO_LATENCY_SAMPLES",
                "the cited telemetry window has no latency samples to derive statistics from",
                "findings.window_id",
            )
        latency_unit = window.latency_samples[0].unit
        values = [Decimal(str(sample.value)) for sample in window.latency_samples]
        stats_body = _statistics_body(values, latency_unit, [Decimal(50), Decimal(95), Decimal(99)])

        supplied_stats = findings.get("statistics_snapshot")
        if not isinstance(supplied_stats, dict):
            raise _Refusal(
                "INCONSISTENT_DERIVATION",
                "statistics_snapshot must be the object returned by compute_series_statistics",
                "findings.statistics_snapshot",
            )
        for field_name, places in (
            ("count", None),
            ("sum", 6),
            ("mean", 6),
            ("stddev", 6),
            ("min", 6),
            ("max", 6),
            ("unit", None),
            ("percentile_method", None),
            ("stddev_method", None),
        ):
            _assert_match(
                supplied_stats.get(field_name, _MISSING),
                stats_body[field_name],
                f"findings.statistics_snapshot.{field_name}",
                places,
            )
        supplied_percentiles = supplied_stats.get("percentiles")
        if not isinstance(supplied_percentiles, dict):
            raise _Refusal(
                "INCONSISTENT_DERIVATION",
                "statistics_snapshot.percentiles must be an object keyed p50, p95, p99",
                "findings.statistics_snapshot.percentiles",
            )
        for key in ("p50", "p95", "p99"):
            _assert_match(
                supplied_percentiles.get(key, _MISSING),
                stats_body["percentiles"][key],
                f"findings.statistics_snapshot.percentiles.{key}",
                6,
            )
        if supplied_stats.get("run_ref") not in (None, _run_ref("RUN-STAT-", stats_body)):
            raise _Refusal(
                "INCONSISTENT_DERIVATION",
                "statistics_snapshot.run_ref does not match recomputation from the cited window",
                "findings.statistics_snapshot.run_ref",
            )

        supplied_p99 = findings.get("latency_p99")
        if not isinstance(supplied_p99, dict):
            raise _Refusal(
                "INVALID_LATENCY",
                "latency_p99 must be an object with value and unit",
                "findings.latency_p99",
            )
        if supplied_p99.get("unit") != latency_unit:
            raise _Refusal(
                "UNIT_MISMATCH",
                f"latency_p99.unit must equal the cited window sample unit {latency_unit!r}",
                "findings.latency_p99.unit",
            )
        p99_value = _as_decimal(supplied_p99.get("value"), "findings.latency_p99.value")
        if not _same_number(p99_value, Decimal(str(stats_body["percentiles"]["p99"])), 6):
            raise _Refusal(
                "INCONSISTENT_DERIVATION",
                "latency_p99.value does not match the recomputed p99 from the cited window",
                "findings.latency_p99.value",
            )

        refs = findings.get("derivation_refs")
        if not isinstance(refs, list) or not refs:
            raise _Refusal(
                "MISSING_DERIVATION",
                "derivation_refs must cite at least one run_ref emitted by a computation tool",
                "findings.derivation_refs",
            )
        clean_refs: List[str] = []
        for ref in refs:
            if not isinstance(ref, str) or not ref.strip():
                raise _Refusal(
                    "MISSING_DERIVATION",
                    "derivation_refs entries must be non-empty run_ref strings",
                    "findings.derivation_refs",
                )
            clean_refs.append(ref)
        stats_ref = _run_ref("RUN-STAT-", stats_body)
        burn_ref = _run_ref("RUN-BURN-", burn_body)
        if stats_ref not in clean_refs:
            raise _Refusal(
                "MISSING_DERIVATION",
                f"derivation_refs must include the compute_series_statistics run_ref {stats_ref}",
                "findings.derivation_refs",
            )
        if burn_ref not in clean_refs:
            raise _Refusal(
                "MISSING_DERIVATION",
                f"derivation_refs must include the compute_burn_rate run_ref {burn_ref}",
                "findings.derivation_refs",
            )

        credit_body = None
        supplied_credit = findings.get("service_credit")
        if supplied_credit is not None:
            if not isinstance(supplied_credit, dict):
                raise _Refusal(
                    "INVALID_CREDIT",
                    "service_credit must be the object returned by calculate_sla_credit",
                    "findings.service_credit",
                )
            terms_code = _require_text(supplied_credit.get("terms_code"), "findings.service_credit.terms_code")
            terms = self._terms(terms_code)
            uptime = _as_decimal(
                supplied_credit.get("monthly_uptime_percent"),
                "findings.service_credit.monthly_uptime_percent",
            )
            if not (Decimal(0) <= uptime <= Decimal(100)):
                raise _Refusal(
                    "INVALID_CREDIT",
                    "monthly_uptime_percent must be between 0 and 100",
                    "findings.service_credit.monthly_uptime_percent",
                )
            fee = _as_decimal(
                supplied_credit.get("monthly_recurring_fee_usd"),
                "findings.service_credit.monthly_recurring_fee_usd",
            )
            if fee <= 0:
                raise _Refusal(
                    "INVALID_CREDIT",
                    "monthly_recurring_fee_usd must be greater than zero",
                    "findings.service_credit.monthly_recurring_fee_usd",
                )
            basis_id = supplied_credit.get("basis_window_id")
            basis_window = None
            if basis_id is not None:
                basis_id = _require_text(basis_id, "findings.service_credit.basis_window_id")
                basis_window = self._window(basis_id)
                self._validate_credit_basis(basis_window, terms)
            credit_body = self._credit_result(terms, uptime, fee, basis_window)
            for field_name, places in (
                ("terms_code", None),
                ("terms_version", None),
                ("monthly_uptime_percent", 6),
                ("monthly_recurring_fee_usd", 2),
                ("credit_percent", 6),
                ("credit_usd", 2),
                ("objective_percent", 6),
                ("claim_deadline", None),
                ("sole_remedy", None),
                ("max_credit_percent", 6),
                ("no_credit_basis", None),
                ("basis_verified", None),
                ("basis_window_id", None),
                ("observed_monthly_uptime_percent", 6),
                ("warning", None),
            ):
                _assert_match(
                    supplied_credit.get(field_name, _MISSING),
                    credit_body[field_name],
                    f"findings.service_credit.{field_name}",
                    places,
                )
            if supplied_credit.get("matched_tier") is not None:
                _assert_match(
                    supplied_credit.get("matched_tier"),
                    credit_body["matched_tier"],
                    "findings.service_credit.matched_tier",
                )
            credit_ref = _run_ref("RUN-CREDIT-", credit_body)
            if credit_ref not in clean_refs:
                raise _Refusal(
                    "MISSING_DERIVATION",
                    f"derivation_refs must include the calculate_sla_credit run_ref {credit_ref}",
                    "findings.derivation_refs",
                )

        notes = findings.get("analysis_notes")
        if not isinstance(notes, str) or not notes.strip():
            raise _Refusal(
                "INVALID_NOTES",
                "analysis_notes must be a non-empty analyst explanation",
                "findings.analysis_notes",
            )

        return {
            "incident_ref": incident_ref,
            "service": window.service,
            "cluster": window.cluster,
            "window_id": window.window_id,
            "window_start": window.window_start,
            "window_end": window.window_end,
            "window_timezone": window.window_timezone,
            "window_local_label": self._local_label(window),
            "slo_id": slo.slo_id,
            "slo_version": slo.version,
            "request_count": window.request_count,
            "error_count": error_count,
            "error_classes": selected,
            "error_ratio": burn_body["error_ratio"],
            "latency_p99": {"value": stats_body["percentiles"]["p99"], "unit": latency_unit},
            "statistics_snapshot": stats_body,
            "burn_rate_result": burn_body,
            "service_credit": credit_body,
            "derivation_refs": clean_refs,
            "analysis_notes": notes,
        }

    def _finalize(self, payload: dict, calc_ref: str, sequence: int, prior_ref: Optional[str]) -> ImpactCalculation:
        record = ImpactCalculation(
            calc_ref=calc_ref,
            sequence=sequence,
            status="ACTIVE",
            saved_at=self._now(),
            superseded_by_calc_ref=None,
            supersedes_calc_ref=prior_ref,
            content_digest="",
            **payload,
        )
        digest_payload = record.model_dump()
        for key in (
            "content_digest",
            "status",
            "superseded_by_calc_ref",
            "supersedes_calc_ref",
            "void_reason_code",
            "void_note",
            "downstream_refs_affected",
        ):
            digest_payload.pop(key, None)
        record.content_digest = _digest(digest_payload)
        return record

    def _install(self, calculations: Dict[str, ImpactCalculation], events: Dict[str, CalculationStatusEvent], event_seq: int):
        self.config = self.config.model_copy(
            update={
                "impact_calculations": calculations,
                "calculation_events": events,
                "event_seq": event_seq,
            }
        )

    def _lineage(self, calc_ref: str) -> List[dict]:
        events = [
            event
            for event in self.config.calculation_events.values()
            if event.calc_ref == calc_ref
        ]
        events.sort(key=lambda event: event.event_id)
        return [event.model_dump() for event in events]

    def _basis_standing(self, calc: ImpactCalculation) -> str:
        if calc.status == "VOIDED":
            return "VOIDED"
        if calc.status == "SUPERSEDED":
            return "SUPERSEDED"
        window = self.config.telemetry_windows.get(calc.window_id)
        if window is None or window.capture_status != "CURRENT":
            return "STALE_SUPERSEDED_WINDOW"
        return "CURRENT"

    def _credit_basis_standing(self, calc: ImpactCalculation) -> Optional[str]:
        if calc.service_credit is None:
            return None
        basis_id = calc.service_credit.basis_window_id
        if not basis_id:
            return "UNVERIFIED"
        window = self.config.telemetry_windows.get(basis_id)
        if window is None or window.capture_status != "CURRENT":
            return "STALE_SUPERSEDED_WINDOW"
        return "CURRENT"

    # ------------------------------------------------------------------ discovery tools
    @tool
    def list_telemetry_windows(
        self,
        service: Optional[str] = None,
        cluster: Optional[str] = None,
        overlaps_start: Optional[str] = None,
        overlaps_end: Optional[str] = None,
        capture_status: Optional[Literal["CURRENT", "SUPERSEDED"]] = None,
        aggregate_kind: Optional[Literal["INCIDENT_WINDOW", "MONTHLY_AVAILABILITY_AGGREGATE"]] = None,
    ) -> dict:
        """List captured telemetry windows, newest first, so the analyst can find incident and monthly evidence.

        Args:
            service: Optional exact service filter, for example checkout-edge.
            cluster: Optional exact cluster filter, for example usw2-prod-01.
            overlaps_start: Optional ISO 8601 instant with offset; requires overlaps_end.
            overlaps_end: Optional ISO 8601 instant with offset; requires overlaps_start.
            capture_status: Optional CURRENT or SUPERSEDED filter.
            aggregate_kind: Optional INCIDENT_WINDOW or MONTHLY_AVAILABILITY_AGGREGATE filter.

        Returns:
            count plus windows rows with window_id, capture_sequence, capture_status, local window label,
            resolution, request_count, available metrics and supersession pointer.
        """
        try:
            if service is not None:
                service = _require_text(service, "service")
            if cluster is not None:
                cluster = _require_text(cluster, "cluster")
            if capture_status is not None and capture_status not in ("CURRENT", "SUPERSEDED"):
                raise _Refusal("INVALID_FILTER", "capture_status must be CURRENT or SUPERSEDED", "capture_status")
            if aggregate_kind is not None and aggregate_kind not in (
                "INCIDENT_WINDOW",
                "MONTHLY_AVAILABILITY_AGGREGATE",
            ):
                raise _Refusal(
                    "INVALID_FILTER",
                    "aggregate_kind must be INCIDENT_WINDOW or MONTHLY_AVAILABILITY_AGGREGATE",
                    "aggregate_kind",
                )
            if (overlaps_start is None) != (overlaps_end is None):
                raise _Refusal(
                    "INVALID_FILTER",
                    "overlaps_start and overlaps_end must be supplied together and start must be before end",
                    "overlaps_start",
                )
            query_start = query_end = None
            if overlaps_start is not None:
                query_start = _parse_instant(overlaps_start, "overlaps_start")
                query_end = _parse_instant(overlaps_end, "overlaps_end")
                if not query_start < query_end:
                    raise _Refusal(
                        "INVALID_FILTER",
                        "overlaps_start and overlaps_end must be supplied together and start must be before end",
                        "overlaps_start",
                    )
            rows = []
            for window in self.config.telemetry_windows.values():
                if service is not None and window.service != service:
                    continue
                if cluster is not None and window.cluster != cluster:
                    continue
                if capture_status is not None and window.capture_status != capture_status:
                    continue
                if aggregate_kind is not None and window.aggregate_kind != aggregate_kind:
                    continue
                if query_start is not None:
                    start = _parse_instant(window.window_start, "window_start")
                    end = _parse_instant(window.window_end, "window_end")
                    if not (start < query_end and end > query_start):
                        continue
                rows.append(
                    (
                        _parse_instant(window.window_start, "window_start"),
                        window.capture_sequence,
                        self._window_summary(window),
                    )
                )
            rows.sort(key=lambda row: (row[0], row[1]), reverse=True)
            return {"count": len(rows), "windows": [row[2] for row in rows]}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_telemetry_window(self, window_id: str) -> dict:
        """Read one captured telemetry window with request/error counts, principal breakdown and raw samples.

        Args:
            window_id: Telemetry window identifier from list_telemetry_windows or record_telemetry_capture.

        Returns:
            The complete window record including counts, per-principal breakdown and raw latency, throughput
            and payload samples with units. Superseded captures stay readable for history.
        """
        try:
            window_id = _require_text(window_id, "window_id")
            window = self._window(window_id)
            body = window.model_dump()
            body["window_local_label"] = self._local_label(window)
            body["available_metrics"] = self._available_metrics(window)
            return body
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def record_telemetry_capture(
        self,
        service: str,
        cluster: str,
        aggregate_kind: Literal["INCIDENT_WINDOW", "MONTHLY_AVAILABILITY_AGGREGATE"],
        window_start: str,
        window_end: str,
        resolution_seconds: int,
        request_count: int,
        error_counts: Dict[str, int],
        principal_scope: Optional[str] = None,
        error_counts_by_principal: Optional[Dict[str, Dict[str, int]]] = None,
        latency_samples: Optional[List[Dict[str, Union[float, str]]]] = None,
        throughput_samples: Optional[List[Dict[str, Union[float, str]]]] = None,
        payload_samples: Optional[List[Dict[str, Union[float, str]]]] = None,
    ) -> dict:
        """Receive an already captured telemetry batch, superseding the prior capture of the same nominal range.

        Args:
            service: Service name, for example checkout-edge.
            cluster: Cluster name, for example usw2-prod-01.
            aggregate_kind: INCIDENT_WINDOW or MONTHLY_AVAILABILITY_AGGREGATE.
            window_start: Inclusive start instant with explicit offset, minute-aligned.
            window_end: Exclusive end instant with explicit offset, minute-aligned, not after current_time.
            resolution_seconds: Positive resolution in seconds that divides the window duration.
            request_count: Total requests observed, zero or greater.
            error_counts: Map from HTTP_429_RATE_LIMIT or HTTP_503_UPSTREAM_UNAVAILABLE to a nonnegative count.
            principal_scope: Merchant principal for a monthly aggregate, for example MRC-API-0419.
            error_counts_by_principal: Optional principal to per-class counts; class totals must match error_counts.
            latency_samples: Optional {value, unit} samples sharing one unit from us, ms or s.
            throughput_samples: Optional {value, unit} samples sharing one unit from rps or rpm.
            payload_samples: Optional {value, unit} samples sharing one unit from B, KB, MB, GB or GiB.

        Returns:
            The new window with server-assigned window_id, capture_sequence and received_at, plus
            superseded_window_id for the capture it replaced. No impact calculation is created.
        """
        try:
            service = _require_text(service, "service")
            cluster = _require_text(cluster, "cluster")
            if aggregate_kind not in ("INCIDENT_WINDOW", "MONTHLY_AVAILABILITY_AGGREGATE"):
                raise _Refusal(
                    "INVALID_AGGREGATE_KIND",
                    "aggregate_kind must be INCIDENT_WINDOW or MONTHLY_AVAILABILITY_AGGREGATE",
                    "aggregate_kind",
                )
            principal_scope = _optional_text(principal_scope, "principal_scope")
            if aggregate_kind == "MONTHLY_AVAILABILITY_AGGREGATE" and principal_scope is None:
                raise _Refusal(
                    "INVALID_WINDOW",
                    "MONTHLY_AVAILABILITY_AGGREGATE requires principal_scope",
                    "principal_scope",
                )
            start = _parse_instant(window_start, "window_start")
            end = _parse_instant(window_end, "window_end")
            if end <= start:
                raise _Refusal("INVALID_WINDOW", "window_end must be after window_start", "window_end")
            if start.second or start.microsecond or end.second or end.microsecond:
                raise _Refusal(
                    "INVALID_WINDOW",
                    "window_end must not be after current_time and the window must be minute-aligned",
                    "window_end",
                )
            if end > self._current_dt():
                raise _Refusal(
                    "INVALID_WINDOW",
                    "window_end must not be after current_time and the window must be minute-aligned",
                    "window_end",
                )
            duration = int((end - start).total_seconds())
            resolution_seconds = _as_int(resolution_seconds, "resolution_seconds", 1)
            if duration % resolution_seconds != 0:
                raise _Refusal(
                    "INVALID_WINDOW",
                    "resolution_seconds must divide the window duration exactly",
                    "resolution_seconds",
                )
            if aggregate_kind == "MONTHLY_AVAILABILITY_AGGREGATE" and not (28 * 86400 <= duration <= 31 * 86400):
                raise _Refusal(
                    "INVALID_WINDOW",
                    "MONTHLY_AVAILABILITY_AGGREGATE must span 28 to 31 days",
                    "window_start",
                )
            request_count = _as_int(request_count, "request_count", 0)
            if not isinstance(error_counts, dict):
                raise _Refusal("INVALID_ERROR_COUNTS", "error_counts must be an object of class to count", "error_counts")
            clean_errors: Dict[str, int] = {}
            for klass, count in error_counts.items():
                if not isinstance(klass, str) or klass not in ERROR_CLASSES:
                    raise _Refusal(
                        "INVALID_ERROR_CLASS",
                        f"unknown error class {klass!r}; accepted: {ERROR_CLASSES}",
                        "error_counts",
                    )
                clean_errors[klass] = _as_int(count, f"error_counts.{klass}", 0)
            if sum(clean_errors.values()) > request_count:
                raise _Refusal(
                    "INVALID_ERROR_COUNTS",
                    "the sum of error_counts must not exceed request_count",
                    "error_counts",
                )
            clean_breakdown: Dict[str, Dict[str, int]] = {}
            if error_counts_by_principal is not None:
                if not isinstance(error_counts_by_principal, dict):
                    raise _Refusal(
                        "INVALID_ERROR_COUNTS",
                        "error_counts_by_principal must be an object of principal to per-class counts",
                        "error_counts_by_principal",
                    )
                for principal, counts in error_counts_by_principal.items():
                    if not isinstance(principal, str) or not principal.strip():
                        raise _Refusal(
                            "INVALID_ERROR_COUNTS",
                            "error_counts_by_principal keys must be non-empty principal identifiers",
                            "error_counts_by_principal",
                        )
                    if not isinstance(counts, dict):
                        raise _Refusal(
                            "INVALID_ERROR_COUNTS",
                            f"error_counts_by_principal[{principal!r}] must be an object of class to count",
                            "error_counts_by_principal",
                        )
                    clean_breakdown[principal] = {}
                    for klass, count in counts.items():
                        if not isinstance(klass, str) or klass not in ERROR_CLASSES:
                            raise _Refusal(
                                "INVALID_ERROR_CLASS",
                                f"unknown error class {klass!r}; accepted: {ERROR_CLASSES}",
                                "error_counts_by_principal",
                            )
                        clean_breakdown[principal][klass] = _as_int(
                            count, f"error_counts_by_principal.{principal}.{klass}", 0
                        )
                for klass in ERROR_CLASSES:
                    total = sum(counts.get(klass, 0) for counts in clean_breakdown.values())
                    if total != clean_errors.get(klass, 0):
                        raise _Refusal(
                            "INVALID_ERROR_COUNTS",
                            f"per-principal totals for {klass} ({total}) must equal error_counts[{klass}] "
                            f"({clean_errors.get(klass, 0)})",
                            "error_counts_by_principal",
                        )
            latency = self._parse_samples(latency_samples, "latency_samples", DURATION_UNITS)
            throughput = self._parse_samples(throughput_samples, "throughput_samples", RATE_UNITS)
            payload = self._parse_samples(payload_samples, "payload_samples", BYTE_UNITS)

            nominal = (service, cluster, aggregate_kind, principal_scope, window_start, window_end)
            prior_windows = [
                window for window in self.config.telemetry_windows.values() if _nominal_range(window) == nominal
            ]
            sequence = max([window.capture_sequence for window in prior_windows], default=0) + 1
            timezone_name = prior_windows[0].window_timezone if prior_windows else DEFAULT_TIMEZONE
            local_start = _to_zone(start, timezone_name)
            base_id = f"WIN-{local_start:%Y-%m%d}-{local_start:%H%M}-{sequence:02d}"
            window_id = base_id
            suffix = 1
            while window_id in self.config.telemetry_windows:
                window_id = f"{base_id}-{suffix}"
                suffix += 1

            new_window = TelemetryWindow(
                window_id=window_id,
                capture_sequence=sequence,
                capture_status="CURRENT",
                superseded_by_window_id=None,
                received_at=self._now(),
                service=service,
                cluster=cluster,
                principal_scope=principal_scope,
                aggregate_kind=aggregate_kind,
                window_start=window_start,
                window_end=window_end,
                window_timezone=timezone_name,
                resolution_seconds=resolution_seconds,
                request_count=request_count,
                error_counts=clean_errors,
                error_counts_by_principal=clean_breakdown,
                latency_samples=latency,
                throughput_samples=throughput,
                payload_samples=payload,
            )
            windows = dict(self.config.telemetry_windows)
            superseded_id = None
            for window in prior_windows:
                if window.capture_status == "CURRENT":
                    superseded_id = window.window_id
                    windows[window.window_id] = window.model_copy(
                        update={
                            "capture_status": "SUPERSEDED",
                            "superseded_by_window_id": window_id,
                        }
                    )
            windows[window_id] = new_window
            self.config = self.config.model_copy(update={"telemetry_windows": windows})
            body = new_window.model_dump()
            body["window_local_label"] = self._local_label(new_window)
            body["available_metrics"] = self._available_metrics(new_window)
            return {"window": body, "superseded_window_id": superseded_id}
        except _Refusal as refusal:
            return refusal.envelope()

    def _parse_samples(self, raw, field: str, allowed: List[str]) -> List[MetricSample]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise _Refusal("INVALID_SAMPLES", f"{field} must be an array of {{value, unit}} objects", field)
        if len(raw) > 100000:
            raise _Refusal("INVALID_SAMPLES", f"{field} must contain at most 100000 samples", field)
        out: List[MetricSample] = []
        seen_unit: Optional[str] = None
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal("INVALID_SAMPLES", f"{field}[{index}] must be a {{value, unit}} object", field)
            if "value" not in item or "unit" not in item:
                raise _Refusal("INVALID_SAMPLES", f"{field}[{index}] requires value and unit", field)
            value = _as_decimal(item["value"], f"{field}[{index}].value")
            unit = item["unit"]
            if not isinstance(unit, str) or unit not in UNIT_DIMENSION:
                raise _Refusal("UNKNOWN_UNIT", f"{field}[{index}].unit must be one of {ALL_UNITS}", field)
            if unit not in allowed:
                raise _Refusal(
                    "UNIT_FAMILY_MISMATCH",
                    f"{field}[{index}].unit {unit!r} is not admissible; accepted: {allowed}",
                    field,
                )
            if seen_unit is None:
                seen_unit = unit
            elif unit != seen_unit:
                raise _Refusal("INVALID_SAMPLES", f"{field} must share one unit", field)
            out.append(MetricSample(value=float(value), unit=unit))
        return out

    @tool
    def get_slo_definition(self, slo_id: str) -> dict:
        """Read the checkout-edge availability SLO definition that drives burn and availability interpretation.

        Args:
            slo_id: SLO identifier; the seeded value is checkout-edge-availability-99.9.

        Returns:
            objective_ratio, error_budget_ratio, rolling window and budget minutes, counted error classes,
            effective_from and version. Use slo_id and version in compute_burn_rate and save tools.
        """
        try:
            slo_id = _require_text(slo_id, "slo_id")
            return self._slo(slo_id).model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_sla_term(self, terms_code: str) -> dict:
        """Read a CascadePay SLA terms record with ordered USD credit tiers and claim terms.

        Args:
            terms_code: Contractual terms code: ENT-2026, GRW-2026 or STD-2026. Harborline Wholesale uses ENT-2026.

        Returns:
            tier_name, objective_percent, measurement basis, ordered credit_tiers with inclusive lower and
            exclusive upper uptime bounds, rounding, claim deadline, sole_remedy and version.
        """
        try:
            terms_code = _require_text(terms_code, "terms_code")
            return self._terms(terms_code).model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ computation tools
    @tool
    def evaluate_formula(
        self,
        expression: str,
        variables: Optional[Dict[str, Union[str, float]]] = None,
        output_unit: Optional[str] = None,
        decimal_places: int = 10,
    ) -> dict:
        """Safely evaluate a caller-supplied arithmetic expression with 28-digit Decimal precision.

        Args:
            expression: Arithmetic expression using numbers, bound variables, parentheses, unary signs and
                +, -, *, /, //, %, ** only. Calls, attributes, subscripts and comparisons are refused.
            variables: Optional map from identifier to a finite decimal value supplied as a string or number.
            output_unit: Optional display label attached to the result; no dimensional analysis is performed.
            decimal_places: Decimal places used to round the result, 0 to 28; default 10.

        Returns:
            run_ref, the value as a decimal string, expression, variables_used, decimal_places and rounding.
            Cite run_ref in save_impact_calculation derivations when the value supports the analysis.
        """
        try:
            expression = _require_text(expression, "expression")
            if len(expression) > 2000:
                raise _Refusal("UNSAFE_EXPRESSION", "expression must be at most 2000 characters", "expression")
            decimal_places = _as_int(decimal_places, "decimal_places", 0)
            if decimal_places > 28:
                raise _Refusal("INVALID_PRECISION", "decimal_places must be between 0 and 28", "decimal_places")
            output_unit = _optional_text(output_unit, "output_unit")
            bound: Dict[str, Decimal] = {}
            if variables is not None:
                if not isinstance(variables, dict):
                    raise _Refusal("INVALID_VARIABLES", "variables must be an object of identifier to number", "variables")
                for name, value in variables.items():
                    if not isinstance(name, str) or not name.isidentifier():
                        raise _Refusal("INVALID_VARIABLES", f"variable name {name!r} is not a valid identifier", "variables")
                    if isinstance(value, str):
                        try:
                            parsed = Decimal(value.strip())
                        except InvalidOperation:
                            raise _Refusal(
                                "INVALID_VARIABLES",
                                f"variable {name!r} must hold a decimal number",
                                "variables",
                            )
                        if not parsed.is_finite():
                            raise _Refusal("INVALID_VARIABLES", f"variable {name!r} must be finite", "variables")
                        bound[name] = parsed
                    else:
                        bound[name] = _as_decimal(value, f"variables.{name}")
            try:
                tree = ast.parse(expression, mode="eval")
            except SyntaxError:
                raise _Refusal("UNSAFE_EXPRESSION", "expression is not a valid arithmetic expression", "expression")
            used: List[str] = []
            counter = [0]

            def evaluate(node) -> Decimal:
                counter[0] += 1
                if counter[0] > 400:
                    raise _Refusal("UNSAFE_EXPRESSION", "expression is too complex", "expression")
                if isinstance(node, ast.Expression):
                    return evaluate(node.body)
                if isinstance(node, ast.Constant):
                    if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                        raise _Refusal(
                            "UNSAFE_EXPRESSION",
                            "Only arithmetic nodes over numeric literals and bound variables are supported",
                            "expression",
                        )
                    return Decimal(str(node.value))
                if isinstance(node, ast.Name):
                    if node.id not in bound:
                        raise _Refusal("UNBOUND_VARIABLE", f"variable {node.id!r} is not bound", "variables")
                    if node.id not in used:
                        used.append(node.id)
                    return bound[node.id]
                if isinstance(node, ast.UnaryOp):
                    operand = evaluate(node.operand)
                    if isinstance(node.op, ast.USub):
                        return -operand
                    if isinstance(node.op, ast.UAdd):
                        return operand
                    raise _Refusal(
                        "UNSAFE_EXPRESSION",
                        "Only arithmetic nodes over numeric literals and bound variables are supported",
                        "expression",
                    )
                if isinstance(node, ast.BinOp):
                    left = evaluate(node.left)
                    right = evaluate(node.right)
                    if isinstance(node.op, ast.Add):
                        result = left + right
                    elif isinstance(node.op, ast.Sub):
                        result = left - right
                    elif isinstance(node.op, ast.Mult):
                        result = left * right
                    elif isinstance(node.op, ast.Div):
                        if right == 0:
                            raise _Refusal("DIVISION_BY_ZERO", "division by zero is not defined", "expression")
                        result = left / right
                    elif isinstance(node.op, ast.FloorDiv):
                        if right == 0:
                            raise _Refusal("DIVISION_BY_ZERO", "floor division by zero is not defined", "expression")
                        result = left // right
                    elif isinstance(node.op, ast.Mod):
                        if right == 0:
                            raise _Refusal("DIVISION_BY_ZERO", "modulo by zero is not defined", "expression")
                        result = left % right
                    elif isinstance(node.op, ast.Pow):
                        if right != right.to_integral_value():
                            raise _Refusal("UNSAFE_EXPONENT", "power exponents must be integers", "expression")
                        exponent = int(right)
                        if exponent < -12 or exponent > 12:
                            raise _Refusal("UNSAFE_EXPONENT", "power exponents must be between -12 and 12", "expression")
                        if exponent < 0 and left == 0:
                            raise _Refusal("DIVISION_BY_ZERO", "zero cannot be raised to a negative power", "expression")
                        result = left ** exponent
                    else:
                        raise _Refusal(
                            "UNSAFE_EXPRESSION",
                            "Only arithmetic nodes over numeric literals and bound variables are supported",
                            "expression",
                        )
                    if not result.is_finite():
                        raise _Refusal("NON_FINITE_RESULT", "the expression produced a non-finite result", "expression")
                    if result != 0 and abs(result) > Decimal("1e30"):
                        raise _Refusal("MAGNITUDE_LIMIT", "the expression magnitude exceeds 1e30", "expression")
                    return result
                raise _Refusal(
                    "UNSAFE_EXPRESSION",
                    "Only arithmetic nodes over numeric literals and bound variables are supported",
                    "expression",
                )

            with localcontext() as ctx:
                ctx.prec = 28
                ctx.rounding = ROUND_HALF_UP
                try:
                    value = evaluate(tree)
                    quantized = value.quantize(Decimal(1).scaleb(-decimal_places), rounding=ROUND_HALF_UP)
                except InvalidOperation:
                    raise _Refusal("INVALID_RESULT", "the expression cannot be rounded to the requested precision", "expression")
            body = {
                "value": _decimal_str(quantized),
                "variables_used": sorted(used),
                "expression": expression,
                "output_unit": output_unit,
                "decimal_places": decimal_places,
                "rounding": "ROUND_HALF_UP",
            }
            return {**body, "run_ref": _run_ref("RUN-FORMULA-", body), "computed_at": self._now()}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def compute_series_statistics(
        self,
        values: List[Union[float, Dict[str, Union[float, str]]]],
        unit: Optional[str] = None,
        percentiles: Optional[List[float]] = None,
    ) -> dict:
        """Compute descriptive statistics and nearest-rank percentiles over numeric samples, preserving units.

        Args:
            values: Nonempty array of numbers or {value, unit} objects; all samples must share one unit.
            unit: Optional unit for bare numbers or the required matching unit for object samples.
            percentiles: Percentiles greater than 0 and at most 100; default [50, 95, 99].

        Returns:
            run_ref, count, sum, mean, sample stddev (n-1, null when n=1), min, max, percentiles keyed
            p50/p95/p99, unit and the stated percentile and stddev methods.
        """
        try:
            if not isinstance(values, list) or not values:
                raise _Refusal("INVALID_SAMPLES", "Samples must be nonempty, finite, and share one supported unit", "values")
            if len(values) > 100000:
                raise _Refusal("INVALID_SAMPLES", "values must contain at most 100000 samples", "values")
            declared_unit = None
            if unit is not None:
                declared_unit = _require_text(unit, "unit")
                if declared_unit not in UNIT_DIMENSION:
                    raise _Refusal("UNKNOWN_UNIT", f"unit must be one of {ALL_UNITS}", "unit")
            parsed: List[Decimal] = []
            observed_unit: Optional[str] = None
            for index, item in enumerate(values):
                if isinstance(item, bool):
                    raise _Refusal("INVALID_SAMPLES", f"values[{index}] must be a finite number", "values")
                if isinstance(item, dict):
                    if "value" not in item or "unit" not in item:
                        raise _Refusal("INVALID_SAMPLES", f"values[{index}] requires value and unit", "values")
                    item_unit = item["unit"]
                    if not isinstance(item_unit, str) or item_unit not in UNIT_DIMENSION:
                        raise _Refusal("UNKNOWN_UNIT", f"values[{index}].unit must be one of {ALL_UNITS}", "values")
                    if observed_unit is None:
                        observed_unit = item_unit
                    elif observed_unit != item_unit:
                        raise _Refusal("INVALID_SAMPLES", "Samples must be nonempty, finite, and share one supported unit", "values")
                    if declared_unit is not None and declared_unit != item_unit:
                        raise _Refusal("INVALID_SAMPLES", "unit must match the unit carried by the samples", "unit")
                    parsed.append(_as_decimal(item["value"], f"values[{index}].value"))
                else:
                    parsed.append(_as_decimal(item, f"values[{index}]"))
            effective_unit = declared_unit if declared_unit is not None else observed_unit
            if observed_unit is not None and declared_unit is not None and observed_unit != declared_unit:
                raise _Refusal("INVALID_SAMPLES", "unit must match the unit carried by the samples", "unit")
            requested = [Decimal(50), Decimal(95), Decimal(99)]
            if percentiles is not None:
                if not isinstance(percentiles, list) or not percentiles:
                    raise _Refusal("INVALID_PERCENTILES", "percentiles must be a non-empty array", "percentiles")
                requested = []
                for index, raw in enumerate(percentiles):
                    value = _as_decimal(raw, f"percentiles[{index}]")
                    if not (Decimal(0) < value <= Decimal(100)):
                        raise _Refusal(
                            "INVALID_PERCENTILES",
                            "each percentile must be greater than 0 and at most 100",
                            "percentiles",
                        )
                    requested.append(value)
            body = _statistics_body(parsed, effective_unit, requested)
            return {**body, "run_ref": _run_ref("RUN-STAT-", body), "computed_at": self._now()}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def compute_burn_rate(
        self,
        slo_id: Optional[str] = None,
        objective_ratio: Optional[float] = None,
        rolling_window_days: int = 30,
        window_id: Optional[str] = None,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
        request_count: Optional[int] = None,
        error_count: Optional[int] = None,
        counted_error_classes: Optional[List[str]] = None,
        budget_minutes_consumed_before: float = 0,
    ) -> dict:
        """Compute SLO error-budget burn, budget consumption and projected exhaustion for checkout-edge.

        Args:
            slo_id: SLO identifier, normally checkout-edge-availability-99.9.
            objective_ratio: Explicit availability objective between 0 and 1 when slo_id is omitted.
            rolling_window_days: Rolling budget window in days when no SLO is supplied; default 30.
            window_id: CURRENT telemetry window ID; mutually exclusive with explicit bounds and counts.
            window_start: Inclusive start instant for explicit mode; required when window_id is omitted.
            window_end: Exclusive end instant for explicit mode; not after current_time.
            request_count: Explicit request count for explicit mode.
            error_count: Explicit error count for the selected classes in explicit mode.
            counted_error_classes: Optional non-empty subset of HTTP_429_RATE_LIMIT and
                HTTP_503_UPSTREAM_UNAVAILABLE; defaults to the SLO counted classes.
            budget_minutes_consumed_before: Error-budget minutes already consumed before this window; default 0.

        Returns:
            run_ref, error and availability ratios, burn_rate, budget minutes consumed and remaining,
            projected exhaustion minutes and instant, will_exhaust and exhausted flags. Cite run_ref at save.
        """
        try:
            explicit = [window_start, window_end, request_count, error_count]
            if window_id is not None:
                if any(value is not None for value in explicit):
                    raise _Refusal(
                        "INVALID_BURN_INPUT",
                        "window_id is mutually exclusive with explicit window bounds and counts",
                        "window_id",
                    )
                window_id = _require_text(window_id, "window_id")
                window = self._window(window_id)
                if window.capture_status != "CURRENT":
                    raise _Refusal(
                        "STALE_WINDOW",
                        "The cited telemetry window is SUPERSEDED; cite the current capture and recompute",
                        "window_id",
                    )
                if _parse_instant(window.window_end, "window_end") > self._current_dt():
                    raise _Refusal("INVALID_BURN_INPUT", "the cited window has not closed yet", "window_id")
                slo, objective, rolling, classes = self._resolve_burn_scope(
                    slo_id, objective_ratio, rolling_window_days, counted_error_classes
                )
                start_text = window.window_start
                end_text = window.window_end
                start = _parse_instant(start_text, "window_start")
                end = _parse_instant(end_text, "window_end")
                window_minutes = Decimal(int((end - start).total_seconds())) / Decimal(60)
                requests = window.request_count
                total_errors = sum(window.error_counts.get(klass, 0) for klass in classes)
            else:
                if any(value is None for value in explicit):
                    raise _Refusal(
                        "INVALID_BURN_INPUT",
                        "without window_id, window_start, window_end, request_count and error_count are all required",
                        "window_start",
                    )
                start_text = _require_text(window_start, "window_start")
                end_text = _require_text(window_end, "window_end")
                start = _parse_instant(start_text, "window_start")
                end = _parse_instant(end_text, "window_end")
                if start.second or start.microsecond or end.second or end.microsecond:
                    raise _Refusal("INVALID_BURN_INPUT", "window bounds must be minute-aligned", "window_start")
                if end <= start:
                    raise _Refusal("INVALID_BURN_INPUT", "window_end must be after window_start", "window_end")
                if end > self._current_dt():
                    raise _Refusal("INVALID_BURN_INPUT", "window_end must not be after current_time", "window_end")
                requests = _as_int(request_count, "request_count", 1)
                total_errors = _as_int(error_count, "error_count", 0)
                if total_errors > requests:
                    raise _Refusal(
                        "INVALID_BURN_INPUT",
                        "request_count must be positive and error_count must not exceed request_count",
                        "error_count",
                    )
                window_minutes = Decimal(int((end - start).total_seconds())) / Decimal(60)
                slo, objective, rolling, classes = self._resolve_burn_scope(
                    slo_id, objective_ratio, rolling_window_days, counted_error_classes
                )
            if slo is not None:
                effective = _parse_instant(slo.effective_from, "effective_from")
                if start < effective:
                    raise _Refusal(
                        "INVALID_BURN_INPUT",
                        f"window_start must not precede the SLO effective_from {slo.effective_from}",
                        "window_start",
                    )
            if window_minutes > Decimal(rolling * 1440):
                raise _Refusal(
                    "INVALID_BURN_INPUT",
                    "the analysis window must not exceed the rolling SLO window",
                    "window_end",
                )
            if requests <= 0:
                raise _Refusal("INVALID_BURN_INPUT", "request_count must be positive", "request_count")
            consumed_before = _as_decimal(budget_minutes_consumed_before, "budget_minutes_consumed_before")
            if consumed_before < 0:
                raise _Refusal(
                    "INVALID_BURN_INPUT",
                    "budget_minutes_consumed_before must not be negative",
                    "budget_minutes_consumed_before",
                )
            body = self._burn_body(
                slo=slo,
                objective=objective,
                rolling_days=rolling,
                window_id=window_id,
                window_start=start_text,
                window_end=end_text,
                window_minutes=window_minutes,
                request_count=requests,
                error_count=total_errors,
                counted_classes=classes,
                consumed_before=consumed_before,
                slo_version=slo.version if slo is not None else None,
            )
            return {**body, "run_ref": _run_ref("RUN-BURN-", body), "computed_at": self._now()}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def convert_units(self, value: float, from_unit: str, to_unit: str) -> dict:
        """Convert a numeric value exactly within one engineering dimension, never across dimensions.

        Args:
            value: Finite numeric value to convert.
            from_unit: Source unit: us, ms, s, rps, rpm, B, KB, MB, GB or GiB.
            to_unit: Target unit in the same dimension as from_unit.

        Returns:
            run_ref, converted_value rounded to 12 significant digits, both unit labels, family, the decimal
            factor, prefix_system_change for decimal/binary byte prefixes and note. Display-only.
        """
        try:
            from_unit = _require_text(from_unit, "from_unit")
            to_unit = _require_text(to_unit, "to_unit")
            for name, unit in (("from_unit", from_unit), ("to_unit", to_unit)):
                if unit not in UNIT_DIMENSION:
                    raise _Refusal("UNKNOWN_UNIT", f"{name} must be one of {ALL_UNITS}", name)
            if UNIT_DIMENSION[from_unit] != UNIT_DIMENSION[to_unit]:
                raise _Refusal(
                    "UNIT_FAMILY_MISMATCH",
                    "from_unit and to_unit must belong to the same dimension",
                    "to_unit",
                )
            amount = _as_decimal(value, "value")
            with localcontext() as ctx:
                ctx.prec = 28
                ctx.rounding = ROUND_HALF_UP
                factor = UNIT_FACTOR[from_unit] / UNIT_FACTOR[to_unit]
                converted = _sig(amount * factor, 12)
            decimal_prefix = {"B", "KB", "MB", "GB"}
            binary_prefix = {"GiB"}
            prefix_change = (
                UNIT_DIMENSION[from_unit] == "bytes"
                and from_unit != to_unit
                and ((from_unit in decimal_prefix and to_unit in binary_prefix) or (from_unit in binary_prefix and to_unit in decimal_prefix))
            )
            note = None
            if prefix_change:
                note = (
                    "Crosses decimal (NIST SP 811) and binary (IEC 80000-13) byte prefixes; "
                    "KB, MB and GB use powers of 1000 while GiB uses powers of 1024."
                )
            body = {
                "converted_value": float(converted),
                "from_unit": from_unit,
                "to_unit": to_unit,
                "family": UNIT_DIMENSION[from_unit],
                "factor": _decimal_str(_sig(factor, 15)),
                "prefix_system_change": prefix_change,
                "rounding": "12 significant digits, ROUND_HALF_UP",
                "note": note,
            }
            return {**body, "run_ref": _run_ref("RUN-UNIT-", body), "computed_at": self._now()}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def calculate_sla_credit(
        self,
        terms_code: str,
        monthly_uptime_percent: float,
        monthly_recurring_fee_usd: float,
        availability_basis_window_id: Optional[str] = None,
    ) -> dict:
        """Calculate a contractual USD service credit from measured monthly availability and the monthly fee.

        Args:
            terms_code: Contractual terms code: ENT-2026, GRW-2026 or STD-2026. Harborline uses ENT-2026.
            monthly_uptime_percent: Caller-measured calendar-month availability percentage, 0 to 100.
            monthly_recurring_fee_usd: Monthly recurring fee in USD, above zero with at most two decimals.
            availability_basis_window_id: Optional CURRENT MONTHLY_AVAILABILITY_AGGREGATE window substan-
                tiating the monthly figure; without it basis_verified is false and a warning is returned.

        Returns:
            run_ref, matched_tier bounds, credit_percent, credit_usd rounded HALF_UP to cents, objective,
            claim_deadline, sole_remedy, no_credit_basis, basis_verified and observed monthly uptime.
        """
        try:
            terms_code = _require_text(terms_code, "terms_code")
            terms = self._terms(terms_code)
            uptime = _as_decimal(monthly_uptime_percent, "monthly_uptime_percent")
            if not (Decimal(0) <= uptime <= Decimal(100)):
                raise _Refusal(
                    "INVALID_UPTIME",
                    "monthly_uptime_percent must be between 0 and 100",
                    "monthly_uptime_percent",
                )
            if uptime != uptime.quantize(Decimal("0.000001")):
                raise _Refusal(
                    "INVALID_UPTIME",
                    "monthly_uptime_percent must carry at most 6 decimal places",
                    "monthly_uptime_percent",
                )
            fee = _as_decimal(monthly_recurring_fee_usd, "monthly_recurring_fee_usd")
            if fee <= 0:
                raise _Refusal(
                    "INVALID_FEE",
                    "monthly_recurring_fee_usd must be greater than zero",
                    "monthly_recurring_fee_usd",
                )
            if fee != fee.quantize(Decimal("0.01")):
                raise _Refusal(
                    "INVALID_FEE",
                    "monthly_recurring_fee_usd must carry at most 2 decimal places",
                    "monthly_recurring_fee_usd",
                )
            basis_window = None
            if availability_basis_window_id is not None:
                basis_id = _require_text(availability_basis_window_id, "availability_basis_window_id")
                basis_window = self._window(basis_id)
                self._validate_credit_basis(basis_window, terms)
            body = self._credit_result(terms, uptime, fee, basis_window)
            return {**body, "run_ref": _run_ref("RUN-CREDIT-", body), "computed_at": self._now()}
        except _Refusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ persistence tools
    @tool
    def save_impact_calculation(
        self,
        findings: Dict[str, Union[str, int, float, bool, None, List[str], Dict[str, Union[str, int, float, bool, None]]]],
    ) -> dict:
        """Save one immutable numbered impact calculation from validated telemetry, statistics, burn and credit.

        Args:
            findings: Object with incident_ref (INC-YYYY-MMDD-NN), service, cluster, window_id, slo_id,
                error_classes, latency_p99 {value, unit}, statistics_snapshot, burn_rate_result,
                optional service_credit, derivation_refs (must include the run_refs returned by
                compute_series_statistics, compute_burn_rate and, when a credit is included, calculate_sla_credit),
                and a non-empty analysis_notes string.

        Returns:
            The saved ACTIVE calculation with calc_ref, sequence, window basis, p99 with unit, digest and the
            SAVED lineage event. Refuses a superseded window, mismatched derivation or an existing ACTIVE record.
        """
        try:
            if not isinstance(findings, dict):
                raise _Refusal("INVALID_FINDINGS", "findings must be a JSON object", "findings")
            incident_ref = _require_text(findings.get("incident_ref"), "findings.incident_ref")
            self._validate_incident_ref(incident_ref)
            service = _require_text(findings.get("service"), "findings.service")
            cluster = _require_text(findings.get("cluster"), "findings.cluster")
            for calc in self.config.impact_calculations.values():
                if calc.incident_ref == incident_ref and calc.status == "ACTIVE":
                    raise _Refusal(
                        "ACTIVE_CALCULATION_EXISTS",
                        f"{calc.calc_ref} is already ACTIVE for {incident_ref}; use supersede_impact_calculation",
                        "findings.incident_ref",
                    )
            payload = self._prepare_calculation(findings, incident_ref, service, cluster)
            sequence, calc_ref = self._next_calc_identity(incident_ref)
            record = self._finalize(payload, calc_ref, sequence, None)
            event_number, event_id = self._next_event()
            event = CalculationStatusEvent(
                event_id=event_id,
                calc_ref=calc_ref,
                transition="SAVED",
                reason_code=None,
                note=None,
                at=self._now(),
                related_calc_ref=None,
            )
            calculations = dict(self.config.impact_calculations)
            calculations[calc_ref] = record
            events = dict(self.config.calculation_events)
            events[event_id] = event
            self._install(calculations, events, event_number)
            return {"calculation": record.model_dump(), "lineage": self._lineage(calc_ref)}
        except _Refusal as refusal:
            return refusal.envelope()

    def _validate_incident_ref(self, incident_ref: str) -> None:
        parts = incident_ref.split("-")
        if (
            len(parts) != 4
            or parts[0] != "INC"
            or len(parts[1]) != 4
            or not parts[1].isdigit()
            or len(parts[2]) != 4
            or not parts[2].isdigit()
            or len(parts[3]) != 2
            or not parts[3].isdigit()
        ):
            raise _Refusal(
                "INVALID_INCIDENT_REF",
                "incident_ref must match INC-YYYY-MMDD-NN, for example INC-2026-0720-01",
                "findings.incident_ref",
            )

    @tool
    def supersede_impact_calculation(
        self,
        calc_ref: str,
        reason_code: Literal[
            "LATE_TELEMETRY_BATCH",
            "MISATTRIBUTED_PRINCIPAL",
            "UNIT_MISMATCH",
            "ARITHMETIC_ERROR",
            "PATCH_INVALIDATED",
            "WINDOW_CORRECTION",
            "OTHER",
        ],
        findings: Dict[str, Union[str, int, float, bool, None, List[str], Dict[str, Union[str, int, float, bool, None]]]],
        note: Optional[str] = None,
    ) -> dict:
        """Replace an ACTIVE impact calculation with the next numbered ACTIVE version, preserving the prior one.

        Args:
            calc_ref: ACTIVE calculation to supersede, from save_impact_calculation or list_impact_calculations.
            reason_code: LATE_TELEMETRY_BATCH, MISATTRIBUTED_PRINCIPAL, UNIT_MISMATCH, ARITHMETIC_ERROR,
                PATCH_INVALIDATED, WINDOW_CORRECTION or OTHER; note is required for OTHER.
            findings: Replacement findings with the same keys as save_impact_calculation except incident_ref,
                service and cluster, which are inherited and cannot change.
            note: Optional explanation of the correction; required when reason_code is OTHER.

        Returns:
            The superseded predecessor summary, the new full calculation with supersedes_calc_ref and the
            combined lineage events. A late batch must cite a higher-sequence capture of the same range.
        """
        try:
            calc_ref = _require_text(calc_ref, "calc_ref")
            prior = self.config.impact_calculations.get(calc_ref)
            if prior is None:
                raise _Refusal("UNKNOWN_CALCULATION", "No impact calculation exists for the supplied calc_ref", "calc_ref")
            if prior.status != "ACTIVE":
                raise _Refusal("NOT_ACTIVE", "Only an ACTIVE calculation can be superseded", "calc_ref")
            if reason_code not in SUPERSEDE_REASONS:
                raise _Refusal("INVALID_REASON", "unknown supersede reason_code", "reason_code")
            note = _optional_text(note, "note")
            if reason_code == "OTHER" and note is None:
                raise _Refusal("INVALID_REASON", "note is required when reason_code is OTHER", "note")
            if not isinstance(findings, dict):
                raise _Refusal("INVALID_FINDINGS", "findings must be a JSON object", "findings")
            if "incident_ref" in findings and findings["incident_ref"] != prior.incident_ref:
                raise _Refusal(
                    "INCIDENT_MISMATCH",
                    "a superseding calculation cannot change incident_ref",
                    "findings.incident_ref",
                )
            if "service" in findings and findings["service"] != prior.service:
                raise _Refusal("SERVICE_MISMATCH", "a superseding calculation cannot change service", "findings.service")
            if "cluster" in findings and findings["cluster"] != prior.cluster:
                raise _Refusal("SERVICE_MISMATCH", "a superseding calculation cannot change cluster", "findings.cluster")
            window_id = _require_text(findings.get("window_id"), "findings.window_id")
            new_window = self._window(window_id)
            old_window = self.config.telemetry_windows.get(prior.window_id)
            if reason_code == "LATE_TELEMETRY_BATCH":
                if new_window.window_id == prior.window_id:
                    raise _Refusal(
                        "INVALID_WINDOW",
                        "LATE_TELEMETRY_BATCH must cite the new higher-sequence capture",
                        "findings.window_id",
                    )
                if old_window is None or _nominal_range(new_window) != _nominal_range(old_window):
                    raise _Refusal(
                        "INVALID_WINDOW",
                        "LATE_TELEMETRY_BATCH must cite a capture of the same nominal range",
                        "findings.window_id",
                    )
                if new_window.capture_sequence <= old_window.capture_sequence:
                    raise _Refusal(
                        "INVALID_WINDOW",
                        "LATE_TELEMETRY_BATCH must cite a higher capture_sequence than the prior basis",
                        "findings.window_id",
                    )
            payload = self._prepare_calculation(findings, prior.incident_ref, prior.service, prior.cluster)
            sequence, new_ref = self._next_calc_identity(prior.incident_ref, prior.sequence + 1)
            record = self._finalize(payload, new_ref, sequence, prior.calc_ref)
            updated_prior = prior.model_copy(
                update={"status": "SUPERSEDED", "superseded_by_calc_ref": new_ref}
            )
            first_number, first_id = self._next_event()
            second_number, second_id = self._next_event(offset=1)
            if second_id == first_id:
                second_number, second_id = self._next_event(offset=2)
            superseded_event = CalculationStatusEvent(
                event_id=first_id,
                calc_ref=prior.calc_ref,
                transition="SUPERSEDED",
                reason_code=reason_code,
                note=note,
                at=self._now(),
                related_calc_ref=new_ref,
            )
            saved_event = CalculationStatusEvent(
                event_id=second_id,
                calc_ref=new_ref,
                transition="SAVED",
                reason_code=reason_code,
                note=note,
                at=self._now(),
                related_calc_ref=prior.calc_ref,
            )
            calculations = dict(self.config.impact_calculations)
            calculations[prior.calc_ref] = updated_prior
            calculations[new_ref] = record
            events = dict(self.config.calculation_events)
            events[first_id] = superseded_event
            events[second_id] = saved_event
            self._install(calculations, events, max(first_number, second_number))
            return {
                "superseded_calculation": {
                    "calc_ref": updated_prior.calc_ref,
                    "sequence": updated_prior.sequence,
                    "status": updated_prior.status,
                    "superseded_by_calc_ref": updated_prior.superseded_by_calc_ref,
                },
                "calculation": record.model_dump(),
                "lineage": self._lineage(prior.calc_ref) + self._lineage(new_ref),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def void_impact_calculation(
        self,
        calc_ref: str,
        void_reason_code: Literal[
            "WRONG_WINDOW", "UNIT_MISMATCH", "SOURCE_RETRACTED", "OPERATOR_ERROR", "DUPLICATE", "OTHER"
        ],
        note: str,
        downstream_refs_affected: List[str],
    ) -> dict:
        """Terminally void an ACTIVE impact calculation, retaining all values and listing affected references.

        Args:
            calc_ref: ACTIVE calculation to void.
            void_reason_code: WRONG_WINDOW, UNIT_MISMATCH, SOURCE_RETRACTED, OPERATOR_ERROR, DUPLICATE or OTHER.
            note: Non-empty explanation of why the calculation is voided.
            downstream_refs_affected: Required array of free-text advisory or notice references; may be empty
                for a never-cited draft-stage version.

        Returns:
            The VOIDED calculation with retained values, void fields and downstream references, plus its
            lineage events. No replacement calculation is created and no external contact is made.
        """
        try:
            calc_ref = _require_text(calc_ref, "calc_ref")
            calc = self.config.impact_calculations.get(calc_ref)
            if calc is None:
                raise _Refusal("UNKNOWN_CALCULATION", "No impact calculation exists for the supplied calc_ref", "calc_ref")
            if calc.status != "ACTIVE":
                raise _Refusal("INVALID_STATUS", "A SUPERSEDED or VOIDED calculation cannot be voided", "calc_ref")
            if void_reason_code not in VOID_REASONS:
                raise _Refusal("INVALID_REASON", "unknown void_reason_code", "void_reason_code")
            note = _require_text(note, "note")
            if not isinstance(downstream_refs_affected, list):
                raise _Refusal(
                    "INVALID_DOWNSTREAM_REFS",
                    "downstream_refs_affected must be an array of business reference strings",
                    "downstream_refs_affected",
                )
            clean_refs: List[str] = []
            for index, ref in enumerate(downstream_refs_affected):
                if not isinstance(ref, str) or not ref.strip():
                    raise _Refusal(
                        "INVALID_DOWNSTREAM_REFS",
                        f"downstream_refs_affected[{index}] must be a non-empty string",
                        "downstream_refs_affected",
                    )
                clean_refs.append(ref)
            voided = calc.model_copy(
                update={
                    "status": "VOIDED",
                    "void_reason_code": void_reason_code,
                    "void_note": note,
                    "downstream_refs_affected": clean_refs,
                }
            )
            event_number, event_id = self._next_event()
            event = CalculationStatusEvent(
                event_id=event_id,
                calc_ref=calc_ref,
                transition="VOIDED",
                reason_code=void_reason_code,
                note=note,
                at=self._now(),
                related_calc_ref=None,
            )
            calculations = dict(self.config.impact_calculations)
            calculations[calc_ref] = voided
            events = dict(self.config.calculation_events)
            events[event_id] = event
            self._install(calculations, events, event_number)
            return {"calculation": voided.model_dump(), "lineage": self._lineage(calc_ref)}
        except _Refusal as refusal:
            return refusal.envelope()

    # ------------------------------------------------------------------ retrieval tools
    @tool
    def list_impact_calculations(
        self,
        incident_ref: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "SUPERSEDED", "VOIDED"]] = None,
        service: Optional[str] = None,
    ) -> dict:
        """List impact calculation versions so the analyst can find the standing record and its history.

        Args:
            incident_ref: Optional exact incident reference, for example INC-2026-0720-01.
            status: Optional status filter: ACTIVE, SUPERSEDED or VOIDED.
            service: Optional exact service filter, for example checkout-edge.

        Returns:
            count plus compact rows with calc_ref, sequence, status, window, p99 with unit, credit_usd,
            saved_at, successor pointer and basis_standing CURRENT, STALE_SUPERSEDED_WINDOW, SUPERSEDED or VOIDED.
        """
        try:
            if incident_ref is not None:
                incident_ref = _require_text(incident_ref, "incident_ref")
            if service is not None:
                service = _require_text(service, "service")
            if status is not None and status not in ("ACTIVE", "SUPERSEDED", "VOIDED"):
                raise _Refusal("INVALID_STATUS_FILTER", "status must be ACTIVE, SUPERSEDED, or VOIDED", "status")
            rows = []
            for calc in self.config.impact_calculations.values():
                if incident_ref is not None and calc.incident_ref != incident_ref:
                    continue
                if status is not None and calc.status != status:
                    continue
                if service is not None and calc.service != service:
                    continue
                rows.append(
                    {
                        "calc_ref": calc.calc_ref,
                        "sequence": calc.sequence,
                        "status": calc.status,
                        "incident_ref": calc.incident_ref,
                        "service": calc.service,
                        "cluster": calc.cluster,
                        "window_id": calc.window_id,
                        "window_start": calc.window_start,
                        "window_end": calc.window_end,
                        "latency_p99": calc.latency_p99.model_dump(),
                        "credit_usd": calc.service_credit.credit_usd if calc.service_credit else None,
                        "saved_at": calc.saved_at,
                        "superseded_by_calc_ref": calc.superseded_by_calc_ref,
                        "basis_standing": self._basis_standing(calc),
                    }
                )
            rows.sort(key=lambda row: (row["incident_ref"], -row["sequence"], row["calc_ref"]))
            return {"count": len(rows), "calculations": rows}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_impact_calculation(self, calc_ref: str) -> dict:
        """Read one full impact calculation with its telemetry basis, derivation refs, lineage and standing.

        Args:
            calc_ref: Impact calculation identifier from save, list, or a peer reference.

        Returns:
            The complete record plus lineage events, basis_standing from the cited capture and
            credit_basis_standing for the monthly credit basis. Superseded and voided versions stay readable.
        """
        try:
            calc_ref = _require_text(calc_ref, "calc_ref")
            calc = self.config.impact_calculations.get(calc_ref)
            if calc is None:
                raise _Refusal("UNKNOWN_CALCULATION", "No impact calculation exists for the supplied calc_ref", "calc_ref")
            return {
                "calculation": calc.model_dump(),
                "lineage": self._lineage(calc_ref),
                "basis_standing": self._basis_standing(calc),
                "credit_basis_standing": self._credit_basis_standing(calc),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def compare_impact_calculations(self, calc_ref_a: str, calc_ref_b: str) -> dict:
        """Compare two impact calculation versions of the same incident to explain a correction.

        Args:
            calc_ref_a: Base impact calculation reference.
            calc_ref_b: Comparison impact calculation reference for the same incident.

        Returns:
            Base and comparison summaries with field deltas for counts, error ratio in points, p99 only when
            units match, burn rate, consumed budget and credit USD, plus changed window, classes, SLO,
            terms and status flags. Read-only.
        """
        try:
            calc_ref_a = _require_text(calc_ref_a, "calc_ref_a")
            calc_ref_b = _require_text(calc_ref_b, "calc_ref_b")
            base = self.config.impact_calculations.get(calc_ref_a)
            comparison = self.config.impact_calculations.get(calc_ref_b)
            if base is None:
                raise _Refusal("UNKNOWN_CALCULATION", "No impact calculation exists for the supplied calc_ref", "calc_ref_a")
            if comparison is None:
                raise _Refusal("UNKNOWN_CALCULATION", "No impact calculation exists for the supplied calc_ref", "calc_ref_b")
            if base.incident_ref != comparison.incident_ref:
                raise _Refusal(
                    "INCIDENT_MISMATCH",
                    "Both calculations must belong to the same incident_ref",
                    "calc_ref_b",
                )
            error_ratio_delta = Decimal(str(comparison.error_ratio)) - Decimal(str(base.error_ratio))
            if base.latency_p99.unit == comparison.latency_p99.unit:
                p99_delta = {
                    "unit_changed": False,
                    "value": _f(Decimal(str(comparison.latency_p99.value)) - Decimal(str(base.latency_p99.value)), 6),
                    "unit": comparison.latency_p99.unit,
                }
            else:
                p99_delta = {
                    "unit_changed": True,
                    "from_unit": base.latency_p99.unit,
                    "to_unit": comparison.latency_p99.unit,
                }
            credit_a = base.service_credit.credit_usd if base.service_credit else None
            credit_b = comparison.service_credit.credit_usd if comparison.service_credit else None
            if credit_a is None and credit_b is None:
                credit_delta = None
            else:
                credit_delta = _f(Decimal(str(credit_b or 0)) - Decimal(str(credit_a or 0)), 2)
            terms_a = base.service_credit.terms_code if base.service_credit else None
            terms_b = comparison.service_credit.terms_code if comparison.service_credit else None
            return {
                "incident_ref": base.incident_ref,
                "base": {"calc_ref": base.calc_ref, "sequence": base.sequence, "status": base.status},
                "comparison": {
                    "calc_ref": comparison.calc_ref,
                    "sequence": comparison.sequence,
                    "status": comparison.status,
                },
                "deltas": {
                    "request_count": comparison.request_count - base.request_count,
                    "error_count": comparison.error_count - base.error_count,
                    "error_ratio": _f(error_ratio_delta, 10),
                    "error_ratio_percentage_points": _f(error_ratio_delta * Decimal(100), 6),
                    "p99": p99_delta,
                    "burn_rate": _f(
                        Decimal(str(comparison.burn_rate_result.burn_rate))
                        - Decimal(str(base.burn_rate_result.burn_rate)),
                        10,
                    ),
                    "budget_minutes_consumed_in_window": _f(
                        Decimal(str(comparison.burn_rate_result.budget_minutes_consumed_in_window))
                        - Decimal(str(base.burn_rate_result.budget_minutes_consumed_in_window)),
                        6,
                    ),
                    "credit_usd": credit_delta,
                    "sequence": comparison.sequence - base.sequence,
                },
                "changed": {
                    "window": base.window_id != comparison.window_id,
                    "error_classes": sorted(base.error_classes) != sorted(comparison.error_classes),
                    "slo": base.slo_id != comparison.slo_id,
                    "terms": terms_a != terms_b,
                    "status": base.status != comparison.status,
                },
            }
        except _Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [
    MetricSample,
    TelemetryWindow,
    SloDefinition,
    CreditTier,
    SlaTerms,
    StatisticsSnapshot,
    BurnRateResult,
    ServiceCredit,
    ImpactCalculation,
    CalculationStatusEvent,
    TelemetryCalcModel,
]

TOOL_CLASS = TelemetryCalc
