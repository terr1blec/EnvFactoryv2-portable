"""PowerCalc — energy quantitative-analyst console for the GridFlex ecosystem.

Sunbelt CleanGrid & Compute Park (CAMPUS-ATX-01, feeder FDR-ATX-12KV-02, grid zone
ERCOT-SOUTH-AUSTIN, America/Chicago CDT = UTC-5) turns the cited demand-response event
DR-2026-0720-PEAK (2026-07-20 15:00-19:00 local, 20:00Z-00:00Z, 4.0 hours, baseline
18.20 MW, commitment 4.50 MW / 18.00 MWh) into projected MWh and USD outcomes.

The console owns cited interval series, derate evidence, versioned program terms and a
versioned calculation chain.  It never grants permits, stages schedules or allocates
quotas, and it holds no credential, session or impersonation surface.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import zlib
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------

EVENT_DEFAULT = "DR-2026-0720-PEAK"
CAMPUS_ID = "CAMPUS-ATX-01"
FEEDER_ID = "FDR-ATX-12KV-02"
TELEMETRY_ROOT = "/telemetry/2026-07-20/CAMPUS-ATX-01/"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
ANALYST_NAME = "Energy Quantitative Analyst"
LOCAL_TZ = timezone(timedelta(hours=-5), "America/Chicago")

SeriesKind = Literal[
    "load_mw",
    "solar_mw",
    "bess_soc_pct",
    "bess_power_mw",
    "flex_load_mw",
    "curtailment_mw",
]
CalcKind = Literal[
    "formula",
    "load_statistics",
    "bess_dispatch",
    "unit_conversion",
    "dr_settlement",
]
SeriesUnit = Literal["W", "kW", "MW", "Wh", "kWh", "MWh", "percent"]
IntervalQuality = Literal["good", "estimated", "missing", "derated"]

POWER_KINDS = ("load_mw", "solar_mw", "bess_power_mw", "flex_load_mw", "curtailment_mw")
CALC_KINDS = ("formula", "load_statistics", "bess_dispatch", "unit_conversion", "dr_settlement")

POWER_TO_MW = {"W": Decimal("0.000001"), "kW": Decimal("0.001"), "MW": Decimal("1")}


class _ToolError(Exception):
    """Controlled refusal surfaced through the local error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


@contextmanager
def _ctx(prec: int = 28):
    with localcontext() as ctx:
        ctx.prec = prec
        ctx.rounding = ROUND_HALF_EVEN
        yield ctx


def _refusal(exc: _ToolError) -> dict:
    return {"success": False, "error": {"code": exc.code, "message": exc.message, "field": exc.field}}


def _unexpected(exc: Exception) -> dict:
    return {
        "success": False,
        "error": {
            "code": "invalid_argument",
            "message": f"{exc.__class__.__name__}: {exc}",
            "field": None,
        },
    }


# --------------------------------------------------------------------------------------
# Decimal / instant helpers
# --------------------------------------------------------------------------------------

_MAX_ADJUSTED_EXPONENT = 30


def _check_magnitude(value: Decimal, field: str) -> Decimal:
    """Reject non-finite decimals and magnitudes that overflow the supported numeric range."""
    if not value.is_finite():
        raise _ToolError("invalid_argument", f"{field} must be a finite decimal value", field)
    if value != 0 and abs(value.adjusted()) > _MAX_ADJUSTED_EXPONENT:
        raise _ToolError(
            "invalid_argument",
            f"{field} magnitude is outside the supported numeric range (overflow or underflow)",
            field,
        )
    return value


def _dec(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, str):
        raise _ToolError("invalid_argument", f"{field} must be a decimal string", field)
    text = value.strip()
    if not text:
        raise _ToolError("invalid_argument", f"{field} must be a non-empty decimal string", field)
    try:
        parsed = Decimal(text)
    except (InvalidOperation, ValueError):
        raise _ToolError("invalid_argument", f"{field} is not a decimal number: {value!r}", field)
    return _check_magnitude(parsed, field)


def _int_arg(value, field: str, default: Optional[int] = None, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("invalid_argument", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _ToolError("invalid_argument", f"{field} must be >= {minimum}", field)
    return value


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("invalid_argument", f"{field} must be an ISO-8601 UTC instant string", field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError("invalid_argument", f"{field} is not a valid ISO-8601 instant: {value!r}", field)
    if parsed.tzinfo is None:
        raise _ToolError("invalid_argument", f"{field} must carry a UTC offset", field)
    return parsed.astimezone(timezone.utc)


def _fmt(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _s(value: Decimal) -> str:
    """Canonical plain-notation decimal string; never exponent form.

    Trailing fractional zeros are trimmed but at least one and, when the value carries
    them, two fractional digits are kept so seeded program quantities such as 1.60 MWh
    or 18.00 MWh keep their documented precision.
    """
    if value == 0:
        return "0.0"
    text = format(value, "f")
    if "." not in text:
        return text + ".0"
    whole, frac = text.split(".")
    keep = min(len(frac), 2)
    stripped = frac.rstrip("0")
    if len(stripped) < keep:
        stripped = stripped + "0" * (keep - len(stripped))
    if not stripped:
        stripped = "0"
    return f"{whole}.{stripped}"


def _money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def _quantize(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def _check_telemetry_path(path, field: str) -> str:
    if not isinstance(path, str) or not path.strip():
        raise _ToolError("invalid_argument", f"{field} must be a ScadaBox telemetry path", field)
    text = path.strip()
    if not text.startswith(TELEMETRY_ROOT):
        raise _ToolError("invalid_argument", f"{field} must be under {TELEMETRY_ROOT}", field)
    return text


def _fingerprint(kind: str, event_id: Optional[str], inputs: dict, results: dict) -> str:
    doc = {"kind": kind, "event_id": event_id, "inputs": inputs, "results": results}
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _pack_derivation(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return "der-" + base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode("ascii").rstrip("=")


def _unpack_derivation(handle) -> dict:
    if not isinstance(handle, str) or not handle.startswith("der-") or len(handle) < 10:
        raise _ToolError("not_found", "Unknown or expired derivation_id", "derivation_id")
    body = handle[4:]
    try:
        raw = zlib.decompress(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        raise _ToolError("not_found", "Unknown or expired derivation_id", "derivation_id")
    if not isinstance(payload, dict) or "f" not in payload or "i" not in payload or "r" not in payload:
        raise _ToolError("not_found", "Unknown or expired derivation_id", "derivation_id")
    expected = _fingerprint(payload.get("k"), payload.get("e"), payload["i"], payload["r"])
    if expected != payload["f"]:
        raise _ToolError("not_found", "derivation_id failed its integrity check", "derivation_id")
    return payload


# --------------------------------------------------------------------------------------
# Decimal safe-AST evaluation helpers
# --------------------------------------------------------------------------------------

# factor -> base units (W, Wh, h, K); dimensionless units have an empty dimension map.
_UNIT_CATALOG: Dict[str, Tuple[Dict[str, int], Decimal]] = {
    "W": ({"POWER": 1}, Decimal("1")),
    "kW": ({"POWER": 1}, Decimal("1000")),
    "MW": ({"POWER": 1}, Decimal("1000000")),
    "GW": ({"POWER": 1}, Decimal("1000000000")),
    "Wh": ({"POWER": 1, "TIME": 1}, Decimal("1")),
    "kWh": ({"POWER": 1, "TIME": 1}, Decimal("1000")),
    "MWh": ({"POWER": 1, "TIME": 1}, Decimal("1000000")),
    "GWh": ({"POWER": 1, "TIME": 1}, Decimal("1000000000")),
    "h": ({"TIME": 1}, Decimal("1")),
    "hr": ({"TIME": 1}, Decimal("1")),
    "hour": ({"TIME": 1}, Decimal("1")),
    "percent": ({}, Decimal("1")),
    "%": ({}, Decimal("1")),
    "C": ({"TEMP": 1}, Decimal("1")),
    "F": ({"TEMP": 1}, Decimal("1")),
    "K": ({"TEMP": 1}, Decimal("1")),
}

_ALLOWED_FUNCS = ("abs", "min", "max", "sqrt", "round")


class _Q:
    """A decimal quantity with a dimension map and a factor to base units."""

    __slots__ = ("value", "dims", "factor")

    def __init__(self, value: Decimal, dims: Optional[Dict[str, int]] = None, factor: Decimal = Decimal("1")):
        self.value = value
        self.dims = dict(dims or {})
        self.factor = factor

    @property
    def unit(self) -> str:
        return _unit_name(self.dims, self.factor)


def _unit_name(dims: Dict[str, int], factor: Decimal) -> str:
    clean = {k: v for k, v in dims.items() if v}
    if not clean:
        return ""
    for code, (catalog_dims, catalog_factor) in _UNIT_CATALOG.items():
        if catalog_dims == clean and catalog_factor == factor:
            return code
    parts = []
    for base in sorted(clean):
        exp = clean[base]
        parts.append(base if exp == 1 else f"{base}^{exp}")
    return "*".join(parts)


def _merge_dims(left: Dict[str, int], right: Dict[str, int], sign: int = 1) -> Dict[str, int]:
    out = dict(left)
    for key, value in right.items():
        total = out.get(key, 0) + sign * value
        if total == 0:
            out.pop(key, None)
        else:
            out[key] = total
    return out


def _q_add(left: _Q, right: _Q, sign: int) -> _Q:
    if left.dims != right.dims:
        raise _ToolError(
            "invalid_argument",
            "Dimension mismatch in addition or subtraction; declare compatible variable_units",
            "expression",
        )
    if left.factor == 0:
        raise _ToolError("invalid_argument", "Cannot combine quantities with a zero unit factor", "expression")
    converted = right.value * right.factor / left.factor
    return _Q(left.value + sign * converted, left.dims, left.factor)


def _q_mul(left: _Q, right: _Q) -> _Q:
    return _Q(left.value * right.value, _merge_dims(left.dims, right.dims, 1), left.factor * right.factor)


def _q_div(left: _Q, right: _Q) -> _Q:
    if right.value == 0:
        raise _ToolError("invalid_argument", "Division by zero", "expression")
    if right.factor == 0:
        raise _ToolError("invalid_argument", "Cannot divide by a zero unit factor", "expression")
    return _Q(left.value / right.value, _merge_dims(left.dims, right.dims, -1), left.factor / right.factor)


def _q_pow(base: _Q, exponent: Decimal) -> _Q:
    if exponent != exponent.to_integral_value():
        raise _ToolError("invalid_argument", "Exponent must be an integer", "expression")
    power = int(exponent)
    if abs(power) > 12:
        raise _ToolError("invalid_argument", "Exponent magnitude must be at most 12", "expression")
    if power < 0 and base.value == 0:
        raise _ToolError("invalid_argument", "Division by zero in negative exponent", "expression")
    dims = {k: v * power for k, v in base.dims.items() if v * power}
    try:
        value = base.value ** power
        factor = base.factor ** power
    except (InvalidOperation, OverflowError):
        raise _ToolError("invalid_argument", "Exponentiation overflowed", "expression")
    if not value.is_finite() or not factor.is_finite():
        raise _ToolError("invalid_argument", "Expression result is not finite", "expression")
    return _Q(value, dims, factor)


def _eval_node(node, scope: Dict[str, _Q], source: str, used: List[str], depth: int) -> _Q:
    if depth > 32:
        raise _ToolError("invalid_argument", "Expression nesting exceeds 32 levels", "expression")
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, scope, source, used, depth + 1)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise _ToolError("invalid_argument", "Only decimal numeric literals are allowed", "expression")
        segment = ast.get_source_segment(source, node)
        if segment is None:
            raise _ToolError("invalid_argument", "Numeric literal could not be read", "expression")
        return _Q(_dec(segment, "expression"), {}, Decimal("1"))
    if isinstance(node, ast.Name):
        if node.id in _ALLOWED_FUNCS and node.id not in scope:
            raise _ToolError("invalid_argument", f"{node.id} is a function and cannot be used as a value", "expression")
        if node.id not in scope:
            raise _ToolError("undefined_variable", f"Expression uses undefined variables: {node.id}", "variables")
        if node.id not in used:
            used.append(node.id)
        return scope[node.id]
    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, scope, source, used, depth + 1)
        if isinstance(node.op, ast.USub):
            return _Q(-operand.value, operand.dims, operand.factor)
        if isinstance(node.op, ast.UAdd):
            return operand
        raise _ToolError("invalid_argument", "Only unary plus and minus are allowed", "expression")
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, scope, source, used, depth + 1)
        right = _eval_node(node.right, scope, source, used, depth + 1)
        if isinstance(node.op, ast.Add):
            return _q_add(left, right, 1)
        if isinstance(node.op, ast.Sub):
            return _q_add(left, right, -1)
        if isinstance(node.op, ast.Mult):
            return _q_mul(left, right)
        if isinstance(node.op, ast.Div):
            return _q_div(left, right)
        if isinstance(node.op, ast.Pow):
            return _q_pow(left, right.value)
        raise _ToolError("invalid_argument", "Operator not allowed in an energy formula", "expression")
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
            raise _ToolError("invalid_argument", "Only abs, min, max, sqrt and round may be called", "expression")
        if node.keywords:
            raise _ToolError("invalid_argument", "Keyword arguments are not allowed", "expression")
        name = node.func.id
        args = [_eval_node(arg, scope, source, used, depth + 1) for arg in node.args]
        if not args:
            raise _ToolError("invalid_argument", f"{name} requires at least one argument", "expression")
        if name == "abs":
            if len(args) != 1:
                raise _ToolError("invalid_argument", "abs takes exactly one argument", "expression")
            return _Q(abs(args[0].value), args[0].dims, args[0].factor)
        if name == "sqrt":
            if len(args) != 1:
                raise _ToolError("invalid_argument", "sqrt takes exactly one argument", "expression")
            target = args[0]
            if target.value < 0:
                raise _ToolError("invalid_argument", "sqrt of a negative value", "expression")
            if any(exp % 2 for exp in target.dims.values()):
                raise _ToolError("invalid_argument", "sqrt requires even dimension exponents", "expression")
            dims = {k: v // 2 for k, v in target.dims.items() if v // 2}
            return _Q(target.value.sqrt(), dims, target.factor.sqrt())
        if name == "round":
            if len(args) not in (1, 2):
                raise _ToolError("invalid_argument", "round takes one or two arguments", "expression")
            places = 0
            if len(args) == 2:
                places_dec = args[1].value
                if places_dec != places_dec.to_integral_value() or abs(places_dec) > 12:
                    raise _ToolError("invalid_argument", "round places must be an integer within 12", "expression")
                places = int(places_dec)
            rounded = args[0].value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)
            return _Q(rounded, args[0].dims, args[0].factor)
        if len(args) < 1:
            raise _ToolError("invalid_argument", f"{name} requires arguments", "expression")
        first = args[0]
        converted = [first]
        for other in args[1:]:
            if other.dims != first.dims:
                raise _ToolError("invalid_argument", f"Dimension mismatch inside {name}()", "expression")
            converted.append(_Q(other.value * other.factor / first.factor, first.dims, first.factor))
        picked = min(converted, key=lambda q: q.value) if name == "min" else max(converted, key=lambda q: q.value)
        return picked
    raise _ToolError(
        "invalid_argument",
        f"Expression element {node.__class__.__name__} is not allowed",
        "expression",
    )


# --------------------------------------------------------------------------------------
# Program data models
# --------------------------------------------------------------------------------------

class DrCaseReference(BaseModel):
    event_id: str = Field(description="DR event identifier.")
    campus_id: str = Field(description="Campus scope.")
    feeder_id: str = Field(description="Primary feeder.")
    grid_zone: str = Field(description="Grid settlement zone.")
    window_start_local: str = Field(description="America/Chicago local window start.")
    window_end_local: str = Field(description="America/Chicago local window end.")
    window_start_utc: str = Field(description="UTC window start.")
    window_end_utc: str = Field(description="UTC window end.")
    duration_hours: str = Field(description="Duration in hours as a decimal string.")
    baseline_load_mw: str = Field(description="Baseline campus load in MW.")
    target_curtailment_mw: str = Field(description="Committed curtailment in MW.")
    target_energy_mwh: str = Field(description="Committed energy reduction in MWh.")
    source_owner: str = Field(description="Owning member of the event record.")
    citation_note: str = Field(default="", description="Short citation note for the mirrored schedule.")


class IntervalPoint(BaseModel):
    ts_utc: str = Field(description="Interval start instant in UTC.")
    value: Optional[str] = Field(default=None, description="Decimal-string measurement, null when missing.")
    quality: IntervalQuality = Field(default="good", description="good, estimated, missing or derated.")


class IntervalSeries(BaseModel):
    series_id: str = Field(description="Stable series identifier.")
    revision: int = Field(ge=1, description="Monotonic immutable revision number.")
    name: str = Field(description="Human-readable series name.")
    kind: SeriesKind = Field(description="Series kind.")
    subject_id: str = Field(description="Measured asset or point identifier.")
    unit: SeriesUnit = Field(description="Unit code of the stored values.")
    interval_minutes: Literal[1, 5, 15] = Field(description="Interval width in minutes.")
    start_utc: str = Field(description="Inclusive UTC start of the first interval.")
    end_utc: str = Field(description="Exclusive UTC end after the last interval.")
    interval_count: int = Field(ge=0, default=0, description="Stored interval entries.")
    expected_interval_count: int = Field(ge=0, default=0, description="Slots from start to end.")
    gap_count: int = Field(ge=0, default=0, description="Intervals with quality missing.")
    coverage_complete: bool = Field(default=True, description="True when gap_count is zero.")
    intervals: List[IntervalPoint] = Field(default_factory=list, description="Interval entries.")
    event_id: Optional[str] = Field(default=None, description="Cited DR event, null when unrelated.")
    source: Literal["fixture", "telemetry_read"] = Field(default="fixture", description="Origin of the revision.")
    source_path: Optional[str] = Field(default=None, description="Cited ScadaBox path when telemetry-derived.")
    source_read_at: Optional[str] = Field(default=None, description="UTC instant the source file was read.")
    recorded_at: str = Field(description="UTC instant this revision was recorded.")
    notes: str = Field(default="", description="Free-form note.")


class AssetParameters(BaseModel):
    asset_id: str = Field(description="Asset identifier.")
    asset_kind: Literal["bess", "curtailable_load"] = Field(description="bess or curtailable_load.")
    nameplate_energy_mwh: Optional[str] = Field(default=None, description="BESS nameplate energy in MWh.")
    opening_soc_pct: Optional[str] = Field(default=None, description="Seeded opening state of charge in percent.")
    opening_energy_mwh: Optional[str] = Field(default=None, description="Seeded opening energy in MWh.")
    reserve_soc_pct: Optional[str] = Field(default=None, description="Minimum reserve state of charge in percent.")
    reserve_energy_mwh: Optional[str] = Field(default=None, description="Reserve energy floor in MWh.")
    max_discharge_mw: Optional[str] = Field(default=None, description="Maximum continuous discharge in MW.")
    delivered_efficiency_pct: Optional[str] = Field(default=None, description="Delivered-discharge efficiency in percent.")
    curtailable_mw: Optional[str] = Field(default=None, description="Curtailable capacity in MW.")
    quota_owner: Optional[str] = Field(default=None, description="Owner of allocation authority for the capacity.")
    availability: Literal["available", "derated", "offline"] = Field(default="available", description="Asset availability.")
    effective_window_utc: Optional[str] = Field(default=None, description="UTC window these limits apply to.")
    source_ref: str = Field(default="", description="Program reference note for the seeded basis.")


class AssetDerate(BaseModel):
    derate_id: str = Field(description="Restrictive evidence identifier.")
    asset_id: str = Field(description="Restricted asset.")
    observed_at: str = Field(description="UTC instant the evidence was observed.")
    effective_start_utc: str = Field(description="Inclusive UTC start of the restriction.")
    effective_end_utc: Optional[str] = Field(default=None, description="Exclusive UTC end, null when open-ended.")
    restricted_max_discharge_mw: Optional[str] = Field(default=None, description="Discharge cap in MW.")
    restricted_delivered_efficiency_pct: Optional[str] = Field(default=None, description="Efficiency cap in percent.")
    restricted_available_mwh: Optional[str] = Field(default=None, description="Delivered-energy cap in MWh.")
    restricted_curtailable_mw: Optional[str] = Field(default=None, description="Curtailable capacity cap in MW.")
    evidence_source: str = Field(default="ScadaBox", description="Source member of the evidence.")
    evidence_path: str = Field(description="Cited ScadaBox evidence path.")
    evidence_excerpt: str = Field(default="", description="Short excerpt of the cited evidence.")
    status: Literal["active", "withdrawn"] = Field(default="active", description="active or withdrawn.")
    withdrawn_reason: Optional[str] = Field(default=None, description="Reason recorded when withdrawn.")


class ProgramTerms(BaseModel):
    terms_id: str = Field(description="Program-terms identifier.")
    version: int = Field(ge=1, description="Terms version.")
    effective_from: str = Field(description="Date these terms apply from.")
    currency: str = Field(default="USD", description="Settlement currency.")
    grid_zone: str = Field(description="Applicable grid zone.")
    peak_retail_usd_per_mwh: str = Field(description="Peak retail tariff in USD/MWh.")
    dr_incentive_usd_per_mwh: str = Field(description="DR performance incentive in USD/MWh.")
    shortfall_penalty_usd_per_mwh: str = Field(description="Shortfall penalty in USD/MWh.")
    committed_energy_mwh: str = Field(description="Committed event energy in MWh.")
    settlement_interval_minutes: int = Field(ge=1, description="Settlement interval width in minutes.")
    source_note: str = Field(default="", description="Provenance note for the fixture terms.")


class EvidenceRef(BaseModel):
    evidence_kind: Literal[
        "event_reference",
        "telemetry_file",
        "derate_log",
        "program_terms",
        "calculation",
    ] = Field(description="Kind of cited evidence.")
    ref: str = Field(description="Identifier or path of the cited evidence.")
    cited_at: str = Field(description="UTC instant the evidence was cited.")


class Quantity(BaseModel):
    value: str = Field(description="Canonical decimal string.")
    unit: str = Field(default="", description="Unit code; empty for dimensionless or textual values.")


class CalculationResults(BaseModel):
    values: Dict[str, Quantity] = Field(default_factory=dict, description="Named quantities with units.")
    flags: Dict[str, str] = Field(default_factory=dict, description="Named textual outcomes.")
    booleans: Dict[str, bool] = Field(default_factory=dict, description="Named boolean outcomes.")
    lists: Dict[str, List[str]] = Field(default_factory=dict, description="Named identifier lists.")


class CalculationInputs(BaseModel):
    event_id: Optional[str] = Field(default=None, description="Cited DR event.")
    asset_id: Optional[str] = Field(default=None, description="Asset modelled.")
    series_id: Optional[str] = Field(default=None, description="Cited interval series.")
    series_revision: Optional[int] = Field(default=None, description="Cited immutable revision.")
    terms_id: Optional[str] = Field(default=None, description="Pinned program-terms identifier.")
    terms_version: Optional[int] = Field(default=None, description="Pinned program-terms version.")
    derate_ids: List[str] = Field(default_factory=list, description="Applied derate identifiers.")
    bess_derivation_id: Optional[str] = Field(default=None, description="Cited BESS dispatch derivation.")
    measured_series_id: Optional[str] = Field(default=None, description="Measured evidence series identifier.")
    expression: Optional[str] = Field(default=None, description="Evaluated formula expression.")
    variables: Dict[str, str] = Field(default_factory=dict, description="Formula variables as decimal strings.")
    variable_units: Dict[str, str] = Field(default_factory=dict, description="Formula variable units.")
    output_unit: Optional[str] = Field(default=None, description="Requested formula output unit.")
    source_unit: Optional[str] = Field(default=None, description="Unit-conversion source unit.")
    target_unit: Optional[str] = Field(default=None, description="Unit-conversion target unit.")
    temperature_kind: Optional[str] = Field(default=None, description="absolute or delta for temperatures.")
    interval_minutes: Optional[int] = Field(default=None, description="Interval width used.")
    gap_policy: Optional[str] = Field(default=None, description="Gap handling used for statistics.")
    precision: Optional[int] = Field(default=None, description="Decimal context precision used.")
    scalars: Dict[str, str] = Field(default_factory=dict, description="Scalar parameters as decimal strings.")


class CalculationVersion(BaseModel):
    calculation_id: str = Field(description="Parent calculation head identifier.")
    version: int = Field(ge=1, description="Version number within the chain.")
    status: Literal["active", "superseded", "voided"] = Field(description="Version status.")
    inputs: CalculationInputs = Field(description="Cited inputs of this version.")
    results: CalculationResults = Field(description="Results of this version.")
    basis: Literal["projected", "measured"] = Field(description="projected or measured basis.")
    evidence: List[EvidenceRef] = Field(default_factory=list, description="Cited evidence references.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version replaced, null for version 1.")
    superseded_by_version: Optional[int] = Field(default=None, description="Later version that replaced this one.")
    change_reason: Optional[str] = Field(default=None, description="Reason this version superseded another.")
    void_reason: Optional[str] = Field(default=None, description="Reason this version was voided.")
    content_hash: str = Field(description="Hash over cited inputs and results.")
    derivation_id: str = Field(description="Handle of the compute tool run that produced this version.")
    created_at: str = Field(description="UTC instant this version was saved.")


class EnergyCalculation(BaseModel):
    calculation_id: str = Field(description="Stable calculation identifier.")
    calculation_kind: CalcKind = Field(description="Kind of calculation.")
    title: str = Field(description="Operator-supplied title.")
    event_id: Optional[str] = Field(default=None, description="Cited DR event.")
    status: Literal["active", "superseded", "voided"] = Field(description="Head status derived from the current version.")
    current_version: int = Field(ge=1, description="Current version number.")
    version_count: int = Field(ge=1, description="Number of stored versions.")
    created_at: str = Field(description="UTC instant version 1 was saved.")
    updated_at: str = Field(description="UTC instant the head last changed.")
    created_by: str = Field(description="Display name of the signed-in analyst.")


# --------------------------------------------------------------------------------------
# Seed fixtures
# --------------------------------------------------------------------------------------

def _profile(index: int) -> Decimal:
    peak = max(0, 60 - abs(index - 67) * 2)
    morning = max(0, 30 - abs(index - 30) * 3)
    evening = max(0, 12 - abs(index - 84) * 2)
    return Decimal(100 + peak + morning + evening)


def _scaled(values: List[Decimal]) -> List[Decimal]:
    count = Decimal(len(values))
    mean = sum(values, Decimal("0")) / count
    top = max(values)
    slope = (Decimal("19.42") - Decimal("17.86")) / (top - mean)
    offset = Decimal("17.86") - slope * mean
    return [_quantize(slope * value + offset, "0.01") for value in values]


def _soc_values() -> List[Decimal]:
    out = []
    for index in range(36):
        value = Decimal("71.0") + Decimal("7.0") * Decimal(index) / Decimal("35")
        out.append(_quantize(value, "0.1"))
    return out


def _series_row(
    series_id: str,
    name: str,
    kind: str,
    subject_id: str,
    unit: str,
    interval_minutes: int,
    start: datetime,
    values: List[Decimal],
    event_id: Optional[str],
    source_path: str,
    note: str = "",
) -> IntervalSeries:
    points: List[IntervalPoint] = []
    moment = start
    for value in values:
        points.append(IntervalPoint(ts_utc=_fmt(moment), value=str(value), quality="good"))
        moment = moment + timedelta(minutes=interval_minutes)
    return IntervalSeries(
        series_id=series_id,
        revision=1,
        name=name,
        kind=kind,
        subject_id=subject_id,
        unit=unit,
        interval_minutes=interval_minutes,
        start_utc=_fmt(start),
        end_utc=_fmt(moment),
        interval_count=len(points),
        expected_interval_count=len(points),
        gap_count=0,
        coverage_complete=True,
        intervals=points,
        event_id=event_id,
        source="fixture",
        source_path=source_path,
        source_read_at="2026-07-20T14:00:00Z",
        recorded_at="2026-07-20T14:00:00Z",
        notes=note,
    )


def _seed_dr_cases() -> Dict[str, DrCaseReference]:
    case = DrCaseReference(
        event_id=EVENT_DEFAULT,
        campus_id=CAMPUS_ID,
        feeder_id=FEEDER_ID,
        grid_zone="ERCOT-SOUTH-AUSTIN",
        window_start_local="2026-07-20T15:00:00-05:00",
        window_end_local="2026-07-20T19:00:00-05:00",
        window_start_utc="2026-07-20T20:00:00Z",
        window_end_utc="2026-07-21T00:00:00Z",
        duration_hours="4.0",
        baseline_load_mw="18.20",
        target_curtailment_mw="4.50",
        target_energy_mwh="18.00",
        source_owner="GridOpsHub",
        citation_note=(
            "ERCOT/OpenADR peak demand-response event scheduled 15:00-19:00 CDT on 2026-07-20 for "
            "CAMPUS-ATX-01 on FDR-ATX-12KV-02; mirrored schedule reference only, never a dispatch, "
            "permit or quota authorization."
        ),
    )
    return {case.event_id: case}


def _seed_program_terms() -> Dict[str, ProgramTerms]:
    terms = ProgramTerms(
        terms_id="PT-ERCOT-SOUTH-AUSTIN-2026-07",
        version=1,
        effective_from="2026-07-01",
        currency="USD",
        grid_zone="ERCOT-SOUTH-AUSTIN",
        peak_retail_usd_per_mwh="240.00",
        dr_incentive_usd_per_mwh="180.00",
        shortfall_penalty_usd_per_mwh="95.00",
        committed_energy_mwh="18.00",
        settlement_interval_minutes=15,
        source_note=(
            "Campus retail tariff and demand-response program fixture terms, not ERCOT-published prices; "
            "the compensation cap at the committed quantity is a campus program rule, not ERCOT practice."
        ),
    )
    return {terms.terms_id: terms}


def _seed_assets() -> Dict[str, AssetParameters]:
    rows = [
        AssetParameters(
            asset_id="BESS-ATX-01",
            asset_kind="bess",
            nameplate_energy_mwh="8.00",
            opening_soc_pct="78.0",
            opening_energy_mwh="6.24",
            reserve_soc_pct="20.0",
            reserve_energy_mwh="1.60",
            max_discharge_mw="2.00",
            delivered_efficiency_pct="95.0",
            availability="available",
            effective_window_utc="2026-07-20T20:00:00Z/2026-07-21T00:00:00Z",
            source_ref="Campus BESS nameplate, opening state of charge and 20.0% reserve floor fixture.",
        ),
        AssetParameters(
            asset_id="GPU-POOL-B",
            asset_kind="curtailable_load",
            curtailable_mw="1.80",
            quota_owner="FlexBroker",
            availability="available",
            effective_window_utc="2026-07-20T20:00:00Z/2026-07-21T00:00:00Z",
            source_ref="Deferrable AI training batch pool capacity mirror; allocation authority stays with FlexBroker.",
        ),
        AssetParameters(
            asset_id="DEPOT-EV-01",
            asset_kind="curtailable_load",
            curtailable_mw="1.10",
            quota_owner="FlexBroker",
            availability="available",
            effective_window_utc="2026-07-20T20:00:00Z/2026-07-21T00:00:00Z",
            source_ref="Fleet depot charger bank curtailable capacity mirror; allocation authority stays with FlexBroker.",
        ),
        AssetParameters(
            asset_id="HVAC-ZONE-WEST",
            asset_kind="curtailable_load",
            curtailable_mw="0.50",
            quota_owner="FlexBroker",
            availability="available",
            effective_window_utc="2026-07-20T20:00:00Z/2026-07-21T00:00:00Z",
            source_ref="FlexBroker-held curtailable HVAC capacity mirror; allocation authority stays with FlexBroker.",
        ),
    ]
    return {row.asset_id: row for row in rows}


def _seed_series() -> Dict[str, IntervalSeries]:
    raw = [_profile(index) for index in range(96)]
    day_values = _scaled(raw)
    rows = [
        _series_row(
            "SERIES-CAMPUS-LOAD-20260719",
            "CAMPUS-ATX-01 net load, 2026-07-19 local day",
            "load_mw",
            CAMPUS_ID,
            "MW",
            15,
            datetime(2026, 7, 19, 5, 0, tzinfo=timezone.utc),
            day_values,
            None,
            TELEMETRY_ROOT + "ami/campus-load-15min-20260719.jsonl",
            "Seeded prior-day interval load fixture, complete 96 x 15-minute series.",
        ),
        _series_row(
            "SERIES-CAMPUS-LOAD-20260720-AM",
            "CAMPUS-ATX-01 net load, 2026-07-20 00:00-09:00 local",
            "load_mw",
            CAMPUS_ID,
            "MW",
            15,
            datetime(2026, 7, 20, 5, 0, tzinfo=timezone.utc),
            day_values[:36],
            EVENT_DEFAULT,
            TELEMETRY_ROOT + "ami/campus-load-15min.jsonl",
            "Seeded morning interval load fixture ending at the 09:00 local opening instant.",
        ),
        _series_row(
            "SERIES-BESS-ATX-01-SOC-20260720-AM",
            "BESS-ATX-01 SoC morning",
            "bess_soc_pct",
            "BESS-ATX-01",
            "percent",
            15,
            datetime(2026, 7, 20, 5, 0, tzinfo=timezone.utc),
            _soc_values(),
            EVENT_DEFAULT,
            TELEMETRY_ROOT + "bess/BESS-ATX-01-soc.jsonl",
            "Seeded state-of-charge fixture; last interval 78.0% at 09:00 local.",
        ),
        _series_row(
            "SERIES-GPU-POOL-B-LOAD-20260720-AM",
            "GPU-POOL-B flexible load, 2026-07-20 00:00-09:00 local",
            "flex_load_mw",
            "GPU-POOL-B",
            "MW",
            15,
            datetime(2026, 7, 20, 5, 0, tzinfo=timezone.utc),
            [Decimal("1.80") for _ in range(36)],
            EVENT_DEFAULT,
            TELEMETRY_ROOT + "flex/GPU-POOL-B-manifest.jsonl",
            "Seeded GPU-POOL-B manifest fixture reading 1.80 MW.",
        ),
        _series_row(
            "SERIES-DEPOT-EV-01-LOAD-20260720-AM",
            "DEPOT-EV-01 flexible load, 2026-07-20 00:00-09:00 local",
            "flex_load_mw",
            "DEPOT-EV-01",
            "MW",
            15,
            datetime(2026, 7, 20, 5, 0, tzinfo=timezone.utc),
            [Decimal("1.10") for _ in range(36)],
            EVENT_DEFAULT,
            TELEMETRY_ROOT + "flex/DEPOT-EV-01-manifest.jsonl",
            "Seeded DEPOT-EV-01 charger manifest fixture reading 1.10 MW.",
        ),
    ]
    return {f"{row.series_id}:{row.revision}": row for row in rows}


# --------------------------------------------------------------------------------------
# Main model
# --------------------------------------------------------------------------------------

class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Current instant owned by the runtime.")
    analyst_name: str = Field(default=ANALYST_NAME, description="Display name of the signed-in analyst.")
    dr_cases: Dict[str, DrCaseReference] = Field(default_factory=_seed_dr_cases, description="Cited DR case references.")
    program_terms: Dict[str, ProgramTerms] = Field(default_factory=_seed_program_terms, description="Versioned program terms.")
    asset_parameters: Dict[str, AssetParameters] = Field(default_factory=_seed_assets, description="Asset limit mirrors.")
    series: Dict[str, IntervalSeries] = Field(default_factory=_seed_series, description="Immutable interval series revisions.")
    derates: Dict[str, AssetDerate] = Field(default_factory=dict, description="Restrictive asset evidence.")
    calculations: Dict[str, EnergyCalculation] = Field(default_factory=dict, description="Calculation heads.")
    calculation_versions: Dict[str, CalculationVersion] = Field(default_factory=dict, description="Immutable calculation versions.")
    calculation_seq: int = Field(ge=0, default=0, description="Last issued calculation sequence number.")
    derate_seq: int = Field(ge=0, default=0, description="Last issued derate sequence number.")


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/dr_cases",
        "/program_terms",
        "/asset_parameters",
        "/series",
        "/derates",
        "/calculations",
        "/calculation_versions",
    ],
    "advance": [],
    "protected": [
        "/calculation_seq",
        "/derate_seq",
        "/current_time",
        "/calculations/*/created_at",
        "/calculation_versions/*/content_hash",
    ],
    "collections": {
        "/derates": {
            "key": "derate_id",
            "counter": "/derate_seq",
            "counter_prefix": "DERATE-",
            "counter_offset": 0,
        },
        "/calculations": {
            "key": "calculation_id",
            "counter": "/calculation_seq",
            "counter_prefix": "CALC-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the PowerCalc state."""
    before_series = before.get("series") or {}
    after_series = after.get("series") or {}
    for key, row in before_series.items():
        current = after_series.get(key)
        if current is None:
            raise ValueError(
                f"series revision '{key}' cannot be removed: interval history is append-only"
            )
        if current != row:
            raise ValueError(
                f"series '{row.get('series_id')}' revision {row.get('revision')} is immutable; "
                "append a new revision through record_telemetry_read instead of editing stored intervals"
            )

    before_derates = before.get("derates") or {}
    after_derates = after.get("derates") or {}
    for key, row in before_derates.items():
        current = after_derates.get(key)
        if current is None:
            raise ValueError(f"derate '{key}' cannot be removed: restrictive evidence is retained")
        for field in (
            "asset_id",
            "observed_at",
            "effective_start_utc",
            "effective_end_utc",
            "restricted_max_discharge_mw",
            "restricted_delivered_efficiency_pct",
            "restricted_available_mwh",
            "restricted_curtailable_mw",
            "evidence_path",
        ):
            if current.get(field) != row.get(field):
                raise ValueError(
                    f"derate '{key}' field '{field}' is immutable; withdraw the record and record fresh "
                    "evidence with the accepted values instead"
                )
        if row.get("status") == "withdrawn" and current.get("status") != "withdrawn":
            raise ValueError(f"derate '{key}' was withdrawn and cannot be reactivated")

    before_versions = before.get("calculation_versions") or {}
    after_versions = after.get("calculation_versions") or {}
    immutable_fields = (
        "calculation_id",
        "version",
        "inputs",
        "results",
        "content_hash",
        "derivation_id",
        "basis",
        "evidence",
        "created_at",
        "supersedes_version",
    )
    for key, row in before_versions.items():
        current = after_versions.get(key)
        if current is None:
            raise ValueError(f"calculation version '{key}' cannot be removed; superseded and voided versions stay")
        changed = sorted(f for f in immutable_fields if current.get(f) != row.get(f))
        if changed:
            raise ValueError(
                f"calculation version '{key}' field(s) {changed} are immutable; "
                "supersede with a new version through supersede_energy_calculation instead"
            )

    before_heads = before.get("calculations") or {}
    after_heads = after.get("calculations") or {}
    for key in before_heads:
        if key not in after_heads:
            raise ValueError(f"calculation head '{key}' cannot be removed; void it instead")
    for key, head in after_heads.items():
        rows = [v for v in after_versions.values() if v.get("calculation_id") == key]
        if not rows:
            raise ValueError(f"calculation '{key}' has no stored version; version 1 is required")
        numbers = sorted(int(v.get("version", 0)) for v in rows)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"calculation '{key}' versions must run 1..{len(numbers)} contiguously; got {numbers}")
        if int(head.get("version_count", 0)) != len(rows):
            raise ValueError(
                f"calculation '{key}' version_count {head.get('version_count')} does not match {len(rows)} stored versions"
            )
        if int(head.get("current_version", 0)) not in numbers:
            raise ValueError(f"calculation '{key}' current_version has no stored version; accepted values are {numbers}")


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class PowerCalc:
    """Energy quantitative-analyst console for the GridFlex campus."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- helpers

    def _now(self) -> str:
        return self.config.current_time

    def _event(self, event_id) -> DrCaseReference:
        if not isinstance(event_id, str) or not event_id.strip():
            raise _ToolError("invalid_argument", "event_id must be a non-empty string", "event_id")
        case = self.config.dr_cases.get(event_id.strip())
        if case is None:
            raise _ToolError("not_found", f"Unknown event_id {event_id!r}", "event_id")
        return case

    def _terms_for(self, version: Optional[int]) -> ProgramTerms:
        rows = sorted(
            self.config.program_terms.values(),
            key=lambda term: (term.terms_id, term.version),
        )
        if not rows:
            raise _ToolError("not_found", "No program terms are seeded", "program_terms")
        if version is None:
            return rows[-1]
        for row in rows:
            if row.version == version:
                return row
        accepted = sorted({row.version for row in rows})
        raise _ToolError(
            "not_found",
            f"Unknown terms_version {version}; accepted versions are {accepted}",
            "terms_version",
        )

    def _asset(self, asset_id) -> AssetParameters:
        if not isinstance(asset_id, str) or not asset_id.strip():
            raise _ToolError("invalid_argument", "asset_id must be a non-empty string", "asset_id")
        asset = self.config.asset_parameters.get(asset_id.strip())
        if asset is None:
            accepted = sorted(self.config.asset_parameters)
            raise _ToolError(
                "not_found",
                f"Unknown asset_id {asset_id!r}; accepted values are {accepted}",
                "asset_id",
            )
        return asset

    def _latest_series(self, series_id: str) -> IntervalSeries:
        rows = [row for row in self.config.series.values() if row.series_id == series_id]
        if not rows:
            raise _ToolError("not_found", f"Unknown series_id {series_id!r}", "series_id")
        return max(rows, key=lambda row: row.revision)

    def _series_revision(self, series_id: str, revision: Optional[int]) -> IntervalSeries:
        rows = [row for row in self.config.series.values() if row.series_id == series_id]
        if not rows:
            raise _ToolError("not_found", f"Unknown series_id {series_id!r}", "series_id")
        if revision is None:
            return max(rows, key=lambda row: row.revision)
        for row in rows:
            if row.revision == revision:
                return row
        accepted = sorted(row.revision for row in rows)
        raise _ToolError(
            "not_found",
            f"Unknown series revision {revision} for {series_id}; accepted revisions are {accepted}",
            "revision",
        )

    @staticmethod
    def _event_window(case: DrCaseReference) -> Tuple[datetime, datetime]:
        return (_instant(case.window_start_utc, "window_start_utc"), _instant(case.window_end_utc, "window_end_utc"))

    @staticmethod
    def _derate_window(row: AssetDerate) -> Tuple[datetime, Optional[datetime]]:
        start = _instant(row.effective_start_utc, "effective_start_utc")
        end = None if row.effective_end_utc is None else _instant(row.effective_end_utc, "effective_end_utc")
        return (start, end)

    @staticmethod
    def _overlaps(start: datetime, end: Optional[datetime], window: Tuple[datetime, datetime]) -> bool:
        w_start, w_end = window
        if end is not None and end <= w_start:
            return False
        if start >= w_end:
            return False
        return True

    # ---------------------------------------------------------------- serializers

    @staticmethod
    def _event_dict(case: DrCaseReference) -> dict:
        return {
            "event_id": case.event_id,
            "campus_id": case.campus_id,
            "feeder_id": case.feeder_id,
            "grid_zone": case.grid_zone,
            "window_start_local": case.window_start_local,
            "window_end_local": case.window_end_local,
            "window_start_utc": case.window_start_utc,
            "window_end_utc": case.window_end_utc,
            "duration_hours": case.duration_hours,
            "baseline_load_mw": case.baseline_load_mw,
            "target_curtailment_mw": case.target_curtailment_mw,
            "target_energy_mwh": case.target_energy_mwh,
            "source_owner": case.source_owner,
            "citation_note": case.citation_note,
        }

    @staticmethod
    def _terms_dict(terms: ProgramTerms) -> dict:
        return {
            "terms_id": terms.terms_id,
            "version": terms.version,
            "effective_from": terms.effective_from,
            "currency": terms.currency,
            "grid_zone": terms.grid_zone,
            "peak_retail_usd_per_mwh": terms.peak_retail_usd_per_mwh,
            "dr_incentive_usd_per_mwh": terms.dr_incentive_usd_per_mwh,
            "shortfall_penalty_usd_per_mwh": terms.shortfall_penalty_usd_per_mwh,
            "committed_energy_mwh": terms.committed_energy_mwh,
            "settlement_interval_minutes": terms.settlement_interval_minutes,
            "source_note": terms.source_note,
        }

    @staticmethod
    def _asset_dict(asset: AssetParameters) -> dict:
        return {
            "asset_id": asset.asset_id,
            "asset_kind": asset.asset_kind,
            "nameplate_energy_mwh": asset.nameplate_energy_mwh,
            "opening_soc_pct": asset.opening_soc_pct,
            "opening_energy_mwh": asset.opening_energy_mwh,
            "reserve_soc_pct": asset.reserve_soc_pct,
            "reserve_energy_mwh": asset.reserve_energy_mwh,
            "max_discharge_mw": asset.max_discharge_mw,
            "delivered_efficiency_pct": asset.delivered_efficiency_pct,
            "curtailable_mw": asset.curtailable_mw,
            "quota_owner": asset.quota_owner,
            "availability": asset.availability,
            "effective_window_utc": asset.effective_window_utc,
            "source_ref": asset.source_ref,
        }

    @staticmethod
    def _derate_dict(row: AssetDerate) -> dict:
        return {
            "derate_id": row.derate_id,
            "asset_id": row.asset_id,
            "observed_at": row.observed_at,
            "effective_start_utc": row.effective_start_utc,
            "effective_end_utc": row.effective_end_utc,
            "restricted_max_discharge_mw": row.restricted_max_discharge_mw,
            "restricted_delivered_efficiency_pct": row.restricted_delivered_efficiency_pct,
            "restricted_available_mwh": row.restricted_available_mwh,
            "restricted_curtailable_mw": row.restricted_curtailable_mw,
            "evidence_source": row.evidence_source,
            "evidence_path": row.evidence_path,
            "evidence_excerpt": row.evidence_excerpt,
            "status": row.status,
            "withdrawn_reason": row.withdrawn_reason,
        }

    @staticmethod
    def _series_meta(row: IntervalSeries) -> dict:
        return {
            "series_id": row.series_id,
            "revision": row.revision,
            "name": row.name,
            "kind": row.kind,
            "subject_id": row.subject_id,
            "unit": row.unit,
            "interval_minutes": row.interval_minutes,
            "start_utc": row.start_utc,
            "end_utc": row.end_utc,
            "interval_count": row.interval_count,
            "expected_interval_count": row.expected_interval_count,
            "gap_count": row.gap_count,
            "coverage_complete": row.coverage_complete,
            "event_id": row.event_id,
            "source": row.source,
            "source_path": row.source_path,
            "source_read_at": row.source_read_at,
            "recorded_at": row.recorded_at,
        }

    @staticmethod
    def _head_dict(head: EnergyCalculation) -> dict:
        return {
            "calculation_id": head.calculation_id,
            "calculation_kind": head.calculation_kind,
            "title": head.title,
            "event_id": head.event_id,
            "status": head.status,
            "current_version": head.current_version,
            "version_count": head.version_count,
            "created_at": head.created_at,
            "updated_at": head.updated_at,
            "created_by": head.created_by,
        }

    @staticmethod
    def _version_dict(row: CalculationVersion) -> dict:
        return {
            "version": row.version,
            "status": row.status,
            "basis": row.basis,
            "inputs": row.inputs.model_dump(),
            "results": row.results.model_dump(),
            "evidence": [item.model_dump() for item in row.evidence],
            "supersedes_version": row.supersedes_version,
            "superseded_by_version": row.superseded_by_version,
            "change_reason": row.change_reason,
            "void_reason": row.void_reason,
            "content_hash": row.content_hash,
            "derivation_id": row.derivation_id,
            "created_at": row.created_at,
        }

    # ---------------------------------------------------------------- derivations

    def _make_derivation(
        self,
        kind: str,
        event_id: Optional[str],
        inputs: CalculationInputs,
        results: CalculationResults,
        evidence: List[EvidenceRef],
    ) -> str:
        payload = {
            "k": kind,
            "e": event_id,
            "i": inputs.model_dump(),
            "r": results.model_dump(),
            "v": [item.model_dump() for item in evidence],
            "t": self._now(),
        }
        payload["f"] = _fingerprint(kind, event_id, payload["i"], payload["r"])
        return _pack_derivation(payload)

    def _evidence_event(self, case: DrCaseReference) -> EvidenceRef:
        return EvidenceRef(
            evidence_kind="event_reference",
            ref=f"{case.event_id} ({case.campus_id} / {case.feeder_id})",
            cited_at=self._now(),
        )

    @staticmethod
    def _evidence_series(row: IntervalSeries) -> EvidenceRef:
        if row.source_path:
            ref = f"{row.source_path}#revision={row.revision}"
        else:
            ref = f"fixture:{row.series_id}#revision={row.revision}"
        return EvidenceRef(evidence_kind="telemetry_file", ref=ref, cited_at=row.recorded_at)

    def _evidence_derate(self, row: AssetDerate) -> EvidenceRef:
        return EvidenceRef(
            evidence_kind="derate_log",
            ref=f"{row.derate_id} @ {row.evidence_path}",
            cited_at=self._now(),
        )

    @staticmethod
    def _evidence_terms(terms: ProgramTerms) -> EvidenceRef:
        return EvidenceRef(
            evidence_kind="program_terms",
            ref=f"{terms.terms_id}:{terms.version}",
            cited_at=OPENING_INSTANT,
        )

    # ---------------------------------------------------------------- intestacy helpers

    def _next_derate_id(self) -> str:
        taken = set(self.config.derates)
        candidate = self.config.derate_seq
        while True:
            candidate += 1
            derate_id = f"DERATE-{candidate:06d}"
            if derate_id not in taken:
                break
        self.config.derate_seq = candidate
        return derate_id

    def _next_calculation_id(self) -> str:
        taken = set(self.config.calculations)
        candidate = self.config.calculation_seq
        while True:
            candidate += 1
            calculation_id = f"CALC-{candidate:06d}"
            if calculation_id not in taken:
                break
        self.config.calculation_seq = candidate
        return calculation_id

    def _event_series(self, event_id: str) -> List[IntervalSeries]:
        rows = [row for row in self.config.series.values() if row.event_id == event_id]
        rows.sort(key=lambda row: row.series_id)
        rows.sort(key=lambda row: (row.recorded_at, row.revision), reverse=True)
        return rows

    # ================================================================== tools

    @tool
    def get_case_basis(self, event_id: Optional[str] = None) -> dict:
        """Return the cited DR case basis, pinned terms, asset limits, derate evidence and series revisions.

        Args:
            event_id: DR event identifier to inspect; defaults to DR-2026-0720-PEAK.

        Returns:
            Dict with success, event, program_terms, assets, asset_derates and series metadata (newest revision
            first). Refuses an unknown event_id and never creates or alters a record.
        """
        try:
            case = self._event(event_id or EVENT_DEFAULT)
            terms = self._terms_for(None)
            window = self._event_window(case)
            assets = [self._asset_dict(row) for row in sorted(self.config.asset_parameters.values(), key=lambda a: a.asset_id)]
            derates = [
                self._derate_dict(row)
                for row in sorted(self.config.derates.values(), key=lambda d: d.derate_id)
                if self._overlaps(*self._derate_window(row), window=window)
            ]
            series = [self._series_meta(row) for row in self._event_series(case.event_id)]
            return {
                "success": True,
                "event": self._event_dict(case),
                "program_terms": self._terms_dict(terms),
                "assets": assets,
                "asset_derates": derates,
                "series": series,
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def search_interval_series(
        self,
        kind: Optional[SeriesKind] = None,
        subject_id: Optional[str] = None,
        event_id: Optional[str] = None,
        source: Optional[Literal["fixture", "telemetry_read"]] = None,
        window_start_utc: Optional[str] = None,
        window_end_utc: Optional[str] = None,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Search cited interval series metadata (no interval bodies) before a computation or citation.

        Args:
            kind: Optional series kind filter.
            subject_id: Optional asset or point identifier filter.
            event_id: Optional cited DR event filter.
            source: Optional origin filter, fixture or telemetry_read.
            window_start_utc: Optional inclusive UTC query start; requires window_end_utc.
            window_end_utc: Optional exclusive UTC query end; requires window_start_utc.
            limit: Maximum rows returned; default 50, must be positive.
            offset: Zero-based row offset; default 0.

        Returns:
            Dict with total, limit, offset and items of series metadata sorted newest revision first.
            Refuses malformed windows or invalid pagination.
        """
        try:
            page_limit = _int_arg(limit, "limit", 50, 1)
            page_offset = _int_arg(offset, "offset", 0, 0)
            if (window_start_utc is None) != (window_end_utc is None):
                raise _ToolError(
                    "invalid_argument",
                    "window_start_utc and window_end_utc must be supplied together",
                    "window_end_utc" if window_start_utc is not None else "window_start_utc",
                )
            window = None
            if window_start_utc is not None:
                w_start = _instant(window_start_utc, "window_start_utc")
                w_end = _instant(window_end_utc, "window_end_utc")
                if w_end <= w_start:
                    raise _ToolError("invalid_argument", "window_end_utc must be after window_start_utc", "window_end_utc")
                window = (w_start, w_end)
            rows = list(self.config.series.values())
            if kind is not None:
                if kind not in CALC_KINDS and kind not in POWER_KINDS and kind != "bess_soc_pct":
                    raise _ToolError("invalid_argument", f"Unknown series kind {kind!r}", "kind")
                rows = [row for row in rows if row.kind == kind]
            if subject_id is not None:
                rows = [row for row in rows if row.subject_id == subject_id]
            if event_id is not None:
                rows = [row for row in rows if row.event_id == event_id]
            if source is not None:
                if source not in ("fixture", "telemetry_read"):
                    raise _ToolError("invalid_argument", "source must be fixture or telemetry_read", "source")
                rows = [row for row in rows if row.source == source]
            if window is not None:
                w_start, w_end = window
                kept = []
                for row in rows:
                    s_start = _instant(row.start_utc, "start_utc")
                    s_end = _instant(row.end_utc, "end_utc")
                    if s_start < w_end and s_end > w_start:
                        kept.append(row)
                rows = kept
            rows.sort(key=lambda row: row.series_id)
            rows.sort(key=lambda row: (row.recorded_at, row.revision), reverse=True)
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            return {
                "success": True,
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
                "items": [self._series_meta(row) for row in page],
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def get_interval_series(
        self,
        series_id: str,
        revision: Optional[int] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
        limit: Optional[int] = 1000,
    ) -> dict:
        """Read one immutable interval series revision verbatim, including gap and coverage flags.

        Args:
            series_id: Series identifier from search_interval_series or get_case_basis.
            revision: Optional exact revision; defaults to the latest revision.
            from_utc: Optional inclusive UTC interval slice start.
            to_utc: Optional exclusive UTC interval slice end.
            limit: Maximum interval rows returned after slicing; default 1000, must be positive.

        Returns:
            Dict with series metadata plus intervals (ts_utc, value, quality) truncated to limit. An older
            revision is returned verbatim even when newer revisions exist.
        """
        try:
            page_limit = _int_arg(limit, "limit", 1000, 1)
            if not isinstance(series_id, str) or not series_id.strip():
                raise _ToolError("invalid_argument", "series_id must be a non-empty string", "series_id")
            row = self._series_revision(series_id.strip(), _int_arg(revision, "revision", None, 1))
            points = list(row.intervals)
            if from_utc is not None:
                lower = _instant(from_utc, "from_utc")
                points = [p for p in points if _instant(p.ts_utc, "ts_utc") >= lower]
            if to_utc is not None:
                upper = _instant(to_utc, "to_utc")
                points = [p for p in points if _instant(p.ts_utc, "ts_utc") < upper]
            if from_utc is not None and to_utc is not None:
                if _instant(to_utc, "to_utc") <= _instant(from_utc, "from_utc"):
                    raise _ToolError("invalid_argument", "to_utc must be after from_utc", "to_utc")
            timestamps = [p.ts_utc for p in row.intervals]
            payload = self._series_meta(row)
            payload.update(
                {
                    "success": True,
                    "duplicate_timestamp": len(timestamps) != len(set(timestamps)),
                    "sliced_interval_count": len(points),
                    "intervals": [
                        {"ts_utc": p.ts_utc, "value": p.value, "quality": p.quality}
                        for p in points[:page_limit]
                    ],
                }
            )
            return payload
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def list_energy_calculations(
        self,
        event_id: Optional[str] = None,
        calculation_kind: Optional[CalcKind] = None,
        status: Optional[Literal["active", "superseded", "voided"]] = None,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List saved calculation heads, newest updated first, before reading or correcting a version chain.

        Args:
            event_id: Optional DR event filter.
            calculation_kind: Optional kind filter.
            status: Optional head status filter, active, superseded or voided.
            limit: Maximum heads returned; default 50, must be positive.
            offset: Zero-based row offset; default 0.

        Returns:
            Dict with total, limit, offset and items carrying calculation_id, status, current_version and
            version_count. Refuses an unknown kind, status or invalid pagination.
        """
        try:
            page_limit = _int_arg(limit, "limit", 50, 1)
            page_offset = _int_arg(offset, "offset", 0, 0)
            if calculation_kind is not None and calculation_kind not in CALC_KINDS:
                raise _ToolError("invalid_argument", f"Unknown calculation_kind {calculation_kind!r}", "calculation_kind")
            if status is not None and status not in ("active", "superseded", "voided"):
                raise _ToolError("invalid_argument", f"Unknown status filter {status!r}", "status")
            rows = list(self.config.calculations.values())
            if event_id is not None:
                rows = [row for row in rows if row.event_id == event_id]
            if calculation_kind is not None:
                rows = [row for row in rows if row.calculation_kind == calculation_kind]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            rows.sort(key=lambda row: row.calculation_id)
            rows.sort(key=lambda row: row.updated_at, reverse=True)
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            return {
                "success": True,
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
                "items": [self._head_dict(row) for row in page],
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def get_energy_calculation(self, calculation_id: str) -> dict:
        """Read a calculation head with its full immutable version chain, including prior and revised positions.

        Args:
            calculation_id: Calculation head identifier from list_energy_calculations or save_energy_calculation.

        Returns:
            Dict with the head fields plus versions in ascending order, each with cited inputs, results,
            evidence, status, supersession links, reasons and content_hash. Refuses an unknown identifier.
        """
        try:
            if not isinstance(calculation_id, str) or not calculation_id.strip():
                raise _ToolError("invalid_argument", "calculation_id must be a non-empty string", "calculation_id")
            head = self.config.calculations.get(calculation_id.strip())
            if head is None:
                raise _ToolError("not_found", f"Unknown calculation_id {calculation_id!r}", "calculation_id")
            rows = [row for row in self.config.calculation_versions.values() if row.calculation_id == head.calculation_id]
            rows.sort(key=lambda row: row.version)
            payload = self._head_dict(head)
            payload["success"] = True
            payload["versions"] = [self._version_dict(row) for row in rows]
            return payload
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def record_telemetry_read(
        self,
        kind: SeriesKind,
        subject_id: str,
        unit: SeriesUnit,
        interval_minutes: Literal[1, 5, 15],
        start_utc: str,
        intervals: List[Dict[str, Optional[str]]],
        source_path: str,
        source_read_at: str,
        series_id: Optional[str] = None,
        event_id: Optional[str] = None,
    ) -> dict:
        """Append a cited ScadaBox telemetry read as a new immutable interval-series revision.

        Args:
            kind: Series kind, such as load_mw, bess_soc_pct or flex_load_mw.
            subject_id: Measured point: CAMPUS-ATX-01, BESS-ATX-01, GPU-POOL-B, DEPOT-EV-01 or HVAC-ZONE-WEST.
            unit: W, kW or MW for power kinds; percent for bess_soc_pct.
            interval_minutes: Interval width in minutes; 1, 5 or 15.
            start_utc: Inclusive UTC instant that must equal the first interval timestamp.
            intervals: Objects {ts_utc, value, quality}; a missing quality requires a null value and every
                slot between the first and last timestamp must be present.
            source_path: Cited ScadaBox path under /telemetry/2026-07-20/CAMPUS-ATX-01/.
            source_read_at: UTC instant the source file was read; must not be after current time.
            series_id: Optional existing series to append a revision to; omit to create a new series.
            event_id: Optional cited DR event attaching the series to the case.

        Returns:
            Dict with the stored revision metadata, coverage_complete and gap_count. Gaps are recorded, never
            interpolated, and the previous revision is unaffected.
        """
        try:
            read_at = _instant(source_read_at, "source_read_at")
            if read_at > _instant(self._now(), "current_time"):
                raise _ToolError("invalid_argument", "source_read_at cannot be later than current_time", "source_read_at")
            path = _check_telemetry_path(source_path, "source_path")
            width = _int_arg(interval_minutes, "interval_minutes", None, 1)
            if width not in (1, 5, 15):
                raise _ToolError("invalid_argument", "interval_minutes must be 1, 5 or 15", "interval_minutes")
            if kind not in POWER_KINDS and kind != "bess_soc_pct":
                raise _ToolError("invalid_argument", f"Unknown series kind {kind!r}", "kind")
            if kind == "bess_soc_pct":
                if unit != "percent":
                    raise _ToolError("invalid_argument", "bess_soc_pct requires unit percent", "unit")
            elif unit not in POWER_TO_MW:
                raise _ToolError(
                    "invalid_argument",
                    f"{kind} requires a power unit W, kW or MW; got {unit!r}",
                    "unit",
                )
            if not isinstance(subject_id, str) or not subject_id.strip():
                raise _ToolError("invalid_argument", "subject_id must be a non-empty string", "subject_id")
            subject = subject_id.strip()
            known_subjects = set(self.config.asset_parameters) | {CAMPUS_ID}
            if subject not in known_subjects:
                raise _ToolError(
                    "not_found",
                    f"Unknown subject_id {subject!r}; accepted values are {sorted(known_subjects)}",
                    "subject_id",
                )

            case = None
            event_local_date: Optional[date] = None
            if event_id is not None:
                case = self._event(event_id)
                event_local_date = _instant(case.window_start_local, "window_start_local").astimezone(LOCAL_TZ).date()

            if not isinstance(intervals, list) or not intervals:
                raise _ToolError("invalid_argument", "intervals must be a non-empty array", "intervals")
            parsed: List[Tuple[datetime, Optional[Decimal], str]] = []
            for index, item in enumerate(intervals):
                if not isinstance(item, dict):
                    raise _ToolError("invalid_argument", f"intervals[{index}] must be an object", "intervals")
                ts_raw = item.get("ts_utc")
                value_raw = item.get("value")
                quality = item.get("quality", "good")
                if quality not in ("good", "estimated", "missing", "derated"):
                    raise _ToolError(
                        "invalid_argument",
                        f"intervals[{index}].quality must be good, estimated, missing or derated",
                        "intervals",
                    )
                if quality == "missing":
                    if value_raw is not None:
                        raise _ToolError(
                            "invalid_argument",
                            f"intervals[{index}] has quality missing and must carry a null value",
                            "intervals",
                        )
                    parsed.append((_instant(ts_raw, f"intervals[{index}].ts_utc"), None, quality))
                else:
                    if value_raw is None:
                        raise _ToolError(
                            "invalid_argument",
                            f"intervals[{index}] carries null; use quality missing for an explicit gap",
                            "intervals",
                        )
                    parsed.append((_instant(ts_raw, f"intervals[{index}].ts_utc"), _dec(value_raw, f"intervals[{index}].value"), quality))

            first_start = _instant(start_utc, "start_utc")
            if parsed[0][0] != first_start:
                raise _ToolError("invalid_argument", "start_utc must equal the first interval timestamp", "start_utc")
            seen = set()
            for position, (ts, _value, _quality) in enumerate(parsed):
                if ts in seen:
                    raise _ToolError("invalid_argument", f"Duplicate interval timestamp {_fmt(ts)}", "intervals")
                seen.add(ts)
                if position:
                    expected = parsed[position - 1][0] + timedelta(minutes=width)
                    if ts != expected:
                        raise _ToolError(
                            "invalid_argument",
                            f"Interval grid is not aligned at {width} minutes; expected {_fmt(expected)}",
                            "intervals",
                        )
                if event_local_date is not None and ts.astimezone(LOCAL_TZ).date() != event_local_date:
                    raise _ToolError(
                        "invalid_argument",
                        "Every interval must fall on the cited event's local date (2026-07-20)",
                        "event_id",
                    )

            existing = None
            if series_id is not None:
                existing = self._latest_series(series_id)
                for field_name, supplied, current_value in (
                    ("kind", kind, existing.kind),
                    ("subject_id", subject, existing.subject_id),
                    ("unit", unit, existing.unit),
                    ("interval_minutes", width, existing.interval_minutes),
                ):
                    if supplied != current_value:
                        raise _ToolError(
                            "conflict",
                            f"series {existing.series_id} has {field_name}={current_value!r}; new revision supplied {supplied!r}",
                            field_name,
                        )

            end_utc = parsed[-1][0] + timedelta(minutes=width)
            gap_count = sum(1 for _ts, value, quality in parsed if quality == "missing" or value is None)
            revision = 1 if existing is None else max(
                row.revision for row in self.config.series.values() if row.series_id == existing.series_id
            ) + 1
            row = IntervalSeries(
                series_id=existing.series_id if existing else f"SERIES-{subject}-{kind.upper()}-{_fmt(first_start).replace(':', '').replace('-', '')}",
                revision=revision,
                name=existing.name if existing else f"{subject} {kind} telemetry read",
                kind=kind,
                subject_id=subject,
                unit=unit,
                interval_minutes=width,
                start_utc=_fmt(first_start),
                end_utc=_fmt(end_utc),
                interval_count=len(parsed),
                expected_interval_count=int((end_utc - first_start).total_seconds() // (width * 60)),
                gap_count=gap_count,
                coverage_complete=gap_count == 0,
                intervals=[
                    IntervalPoint(ts_utc=_fmt(ts), value=None if value is None else _s(value), quality=quality)
                    for ts, value, quality in parsed
                ],
                event_id=case.event_id if case else None,
                source="telemetry_read",
                source_path=path,
                source_read_at=_fmt(read_at),
                recorded_at=self._now(),
                notes="",
            )
            self.config.series[f"{row.series_id}:{row.revision}"] = row
            payload = self._series_meta(row)
            payload["success"] = True
            return payload
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def record_asset_derate(
        self,
        asset_id: str,
        observed_at: str,
        effective_start_utc: str,
        evidence_path: str,
        effective_end_utc: Optional[str] = None,
        restricted_max_discharge_mw: Optional[str] = None,
        restricted_delivered_efficiency_pct: Optional[str] = None,
        restricted_available_mwh: Optional[str] = None,
        restricted_curtailable_mw: Optional[str] = None,
        evidence_excerpt: Optional[str] = None,
    ) -> dict:
        """Record restrictive inverter or manifest evidence so later computations apply it and cite its identifier.

        Args:
            asset_id: Existing asset: BESS-ATX-01, GPU-POOL-B, DEPOT-EV-01 or HVAC-ZONE-WEST.
            observed_at: UTC instant the evidence was observed; must not be after current time.
            effective_start_utc: Inclusive UTC start of the restriction.
            evidence_path: ScadaBox evidence path under /telemetry/2026-07-20/CAMPUS-ATX-01/.
            effective_end_utc: Optional exclusive UTC end; null means open-ended.
            restricted_max_discharge_mw: BESS discharge cap in MW, positive decimal string.
            restricted_delivered_efficiency_pct: BESS efficiency cap in percent, greater than 0 and at most 100.
            restricted_available_mwh: BESS delivered-energy cap in MWh, positive decimal string.
            restricted_curtailable_mw: Curtailable-load capacity cap in MW, positive decimal string.
            evidence_excerpt: Optional short excerpt of the cited evidence.

        Returns:
            Dict with derate_id, stored restrictions, status active, binding flag and warnings. The most
            restrictive overlapping active derate wins in later computations.
        """
        try:
            asset = self._asset(asset_id)
            if asset.availability == "offline":
                raise _ToolError("conflict", f"Asset {asset.asset_id} is offline; no derate can be recorded", "asset_id")
            observed = _instant(observed_at, "observed_at")
            if observed > _instant(self._now(), "current_time"):
                raise _ToolError("invalid_argument", "observed_at cannot be later than current_time", "observed_at")
            start = _instant(effective_start_utc, "effective_start_utc")
            end = None
            if effective_end_utc is not None:
                end = _instant(effective_end_utc, "effective_end_utc")
                if end <= start:
                    raise _ToolError("invalid_argument", "effective_end_utc must be after effective_start_utc", "effective_end_utc")
            path = _check_telemetry_path(evidence_path, "evidence_path")

            supplied = {
                "restricted_max_discharge_mw": restricted_max_discharge_mw,
                "restricted_delivered_efficiency_pct": restricted_delivered_efficiency_pct,
                "restricted_available_mwh": restricted_available_mwh,
                "restricted_curtailable_mw": restricted_curtailable_mw,
            }
            provided = {name: value for name, value in supplied.items() if value is not None}
            if not provided:
                raise _ToolError(
                    "invalid_argument",
                    "At least one restricted attribute is required",
                    "restricted_max_discharge_mw",
                )
            bess_fields = ("restricted_max_discharge_mw", "restricted_delivered_efficiency_pct", "restricted_available_mwh")
            for name, raw in provided.items():
                value = _dec(raw, name)
                if value <= 0:
                    raise _ToolError("invalid_argument", f"{name} must be positive", name)
                if name == "restricted_delivered_efficiency_pct" and value > 100:
                    raise _ToolError("invalid_argument", "restricted_delivered_efficiency_pct must be at most 100", name)
                if asset.asset_kind == "bess" and name not in bess_fields:
                    raise _ToolError(
                        "invalid_argument",
                        f"{name} applies only to curtailable_load assets, not to {asset.asset_id}",
                        name,
                    )
                if asset.asset_kind == "curtailable_load" and name in bess_fields:
                    raise _ToolError(
                        "invalid_argument",
                        f"restricted_curtailable_mw is the attribute for {asset.asset_id}",
                        name,
                    )

            case = self._event(EVENT_DEFAULT)
            window = self._event_window(case)
            if not self._overlaps(start, end, window):
                raise _ToolError(
                    "invalid_argument",
                    "The effective window must intersect the DR event window "
                    f"{case.window_start_utc} to {case.window_end_utc}",
                    "effective_start_utc",
                )

            warnings: List[str] = []
            binding = False
            if asset.asset_kind == "bess":
                basis_mw = _dec(asset.max_discharge_mw, "max_discharge_mw")
                basis_eff = _dec(asset.delivered_efficiency_pct, "delivered_efficiency_pct")
                if restricted_max_discharge_mw is not None:
                    binding = binding or _dec(restricted_max_discharge_mw, "restricted_max_discharge_mw") < basis_mw
                if restricted_delivered_efficiency_pct is not None:
                    binding = binding or _dec(restricted_delivered_efficiency_pct, "restricted_delivered_efficiency_pct") < basis_eff
                if restricted_available_mwh is not None:
                    binding = True
            else:
                basis_cap = _dec(asset.curtailable_mw, "curtailable_mw")
                binding = _dec(restricted_curtailable_mw, "restricted_curtailable_mw") < basis_cap
            if not binding:
                warnings.append(
                    f"Restriction does not reduce the seeded basis of {asset.asset_id}; recorded but not binding"
                )

            derate_id = self._next_derate_id()
            row = AssetDerate(
                derate_id=derate_id,
                asset_id=asset.asset_id,
                observed_at=_fmt(observed),
                effective_start_utc=_fmt(start),
                effective_end_utc=None if end is None else _fmt(end),
                restricted_max_discharge_mw=restricted_max_discharge_mw,
                restricted_delivered_efficiency_pct=restricted_delivered_efficiency_pct,
                restricted_available_mwh=restricted_available_mwh,
                restricted_curtailable_mw=restricted_curtailable_mw,
                evidence_source="ScadaBox",
                evidence_path=path,
                evidence_excerpt=evidence_excerpt or "",
                status="active",
                withdrawn_reason=None,
            )
            self.config.derates[row.derate_id] = row
            payload = self._derate_dict(row)
            payload["success"] = True
            payload["binding"] = binding
            payload["warnings"] = warnings
            return payload
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def withdraw_asset_derate(self, derate_id: str, withdraw_reason: str) -> dict:
        """Retire restrictive evidence with a reason while preserving the original record and its citations.

        Args:
            derate_id: Derate record from record_asset_derate or get_case_basis.
            withdraw_reason: Reason the restriction no longer applies; at least 10 characters.

        Returns:
            Dict with derate_id, asset_id, status withdrawn, the reason and the retained restrictions. Later
            computations ignore the derate; earlier saved versions keep citing it.
        """
        try:
            if not isinstance(derate_id, str) or not derate_id.strip():
                raise _ToolError("invalid_argument", "derate_id must be a non-empty string", "derate_id")
            row = self.config.derates.get(derate_id.strip())
            if row is None:
                raise _ToolError("not_found", f"Unknown derate_id {derate_id!r}", "derate_id")
            if row.status == "withdrawn":
                raise _ToolError("conflict", "Derate is already withdrawn", "derate_id")
            if not isinstance(withdraw_reason, str) or len(withdraw_reason.strip()) < 10:
                raise _ToolError(
                    "invalid_argument",
                    "withdraw_reason must be at least 10 characters",
                    "withdraw_reason",
                )
            row.status = "withdrawn"
            row.withdrawn_reason = withdraw_reason.strip()
            payload = self._derate_dict(row)
            payload["success"] = True
            return payload
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def evaluate_energy_formula(
        self,
        expression: str,
        variables: Dict[str, str],
        variable_units: Optional[Dict[str, str]] = None,
        output_unit: Optional[str] = None,
        precision: Optional[int] = 28,
    ) -> dict:
        """Evaluate a Decimal-only arithmetic expression with optional units and return a savable derivation handle.

        Args:
            expression: Arithmetic expression of at most 512 characters using decimal literals, variables,
                parentheses, unary minus, + - * / ** and abs, min, max, sqrt, round.
            variables: Map of every variable name used to its decimal string value.
            variable_units: Optional map of variable name to unit code for dimension checking and inference.
            output_unit: Optional result unit; must be dimension-compatible with the inferred unit.
            precision: Decimal context precision in significant digits; default 28, valid 1-50.

        Returns:
            Dict with value, unit, variables_used and derivation_id for save_energy_calculation. Nothing is
            persisted; undefined variables, non-integer exponents and dimension clashes are refused.
        """
        try:
            if not isinstance(expression, str) or not expression.strip():
                raise _ToolError("invalid_argument", "expression must be a non-empty string", "expression")
            text = expression.strip()
            if len(text) > 512:
                raise _ToolError("invalid_argument", "expression must be at most 512 characters", "expression")
            prec = _int_arg(precision, "precision", 28, 1)
            if prec > 50:
                raise _ToolError("invalid_argument", "precision must be at most 50", "precision")
            if not isinstance(variables, dict):
                raise _ToolError("invalid_argument", "variables must be an object of decimal strings", "variables")
            units = variable_units or {}
            if not isinstance(units, dict):
                raise _ToolError("invalid_argument", "variable_units must be an object of unit codes", "variable_units")
            lowered = text.lower()
            for banned in ("nan", "inf"):
                if banned in lowered:
                    raise _ToolError("invalid_argument", f"{banned} literals are not allowed", "expression")
            import re as _re

            if _re.search(r"0[xXbBoO]", text) or _re.search(r"\d[eE][-+]?\d", text):
                raise _ToolError("invalid_argument", "Hexadecimal, binary and exponent literals are not allowed", "expression")
            if any(ch in text for ch in "[]{}'\"`;:!=<>&|^%~@\\\n\r"):
                raise _ToolError("invalid_argument", "Only arithmetic operators, names and parentheses are allowed", "expression")
            try:
                tree = ast.parse(text, mode="eval")
            except SyntaxError:
                raise _ToolError("invalid_argument", "expression is not valid arithmetic syntax", "expression")

            known = set(_ALLOWED_FUNCS)
            call_names = {
                node.func.id
                for node in ast.walk(tree)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            }
            missing = sorted(
                {
                    node.id
                    for node in ast.walk(tree)
                    if isinstance(node, ast.Name) and node.id not in variables and node.id not in known
                }
            )
            if missing:
                raise _ToolError(
                    "undefined_variable",
                    "Expression uses undefined variables: " + ", ".join(missing),
                    "variables",
                )
            if call_names - known:
                raise _ToolError(
                    "invalid_argument",
                    "Only abs, min, max, sqrt and round may be called",
                    "expression",
                )

            scope: Dict[str, _Q] = {}
            clean_units: Dict[str, str] = {}
            with _ctx(prec):
                for name, raw in variables.items():
                    if not isinstance(name, str) or not name.strip():
                        raise _ToolError("invalid_argument", "Variable names must be non-empty strings", "variables")
                    if name in known:
                        raise _ToolError(
                            "invalid_argument",
                            f"Variable name {name!r} shadows a whitelisted function",
                            "variables",
                        )
                    value = _dec(raw, f"variables.{name}")
                    unit = units.get(name)
                    if unit is None:
                        scope[name] = _Q(value, {}, Decimal("1"))
                    else:
                        if not isinstance(unit, str) or unit not in _UNIT_CATALOG:
                            accepted = sorted(_UNIT_CATALOG)
                            raise _ToolError(
                                "invalid_argument",
                                f"Unknown unit {unit!r} for variable {name}; accepted units are {accepted}",
                                "variable_units",
                            )
                        dims, factor = _UNIT_CATALOG[unit]
                        scope[name] = _Q(value, dims, factor)
                        clean_units[name] = unit
                used: List[str] = []
                quantity = _eval_node(tree, scope, text, used, 0)
                unit_name = quantity.unit
                value = quantity.value
                if output_unit is not None:
                    if not isinstance(output_unit, str) or output_unit not in _UNIT_CATALOG:
                        accepted = sorted(_UNIT_CATALOG)
                        raise _ToolError(
                            "invalid_argument",
                            f"Unknown output_unit {output_unit!r}; accepted units are {accepted}",
                            "output_unit",
                        )
                    target_dims, target_factor = _UNIT_CATALOG[output_unit]
                    if target_dims != quantity.dims:
                        raise _ToolError(
                            "invalid_argument",
                            f"output_unit {output_unit} is not dimension-compatible with the inferred unit {unit_name or 'dimensionless'}",
                            "output_unit",
                        )
                    value = value * quantity.factor / target_factor
                    unit_name = output_unit
                _check_magnitude(value, "expression")

            inputs = CalculationInputs(
                expression=text,
                variables={name: _s(_dec(raw, f"variables.{name}")) for name, raw in variables.items()},
                variable_units=clean_units,
                output_unit=output_unit,
                precision=prec,
            )
            results = CalculationResults(
                values={"value": Quantity(value=_s(value), unit=unit_name)},
                lists={"variables_used": list(used)},
            )
            evidence = [
                EvidenceRef(evidence_kind="calculation", ref=f"formula:{text}", cited_at=self._now())
            ]
            handle = self._make_derivation("formula", None, inputs, results, evidence)
            return {
                "success": True,
                "value": _s(value),
                "unit": unit_name,
                "variables_used": list(used),
                "derivation_id": handle,
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def compute_load_statistics(
        self,
        series_id: Optional[str] = None,
        intervals: Optional[List[Dict[str, Optional[str]]]] = None,
        unit: Optional[Literal["W", "kW", "MW"]] = None,
        interval_minutes: Optional[Literal[1, 5, 15]] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
        gap_policy: Literal["refuse", "report"] = "refuse",
    ) -> dict:
        """Compute interval load statistics from a cited series or inline intervals.

        Args:
            series_id: Existing power series to summarize; mutually exclusive with intervals.
            intervals: Inline objects {ts_utc, value, quality}; requires unit and interval_minutes.
            unit: Inline power unit W, kW or MW; required with intervals.
            interval_minutes: Inline interval width 1, 5 or 15; required with intervals.
            from_utc: Optional inclusive UTC slice start.
            to_utc: Optional exclusive UTC slice end.
            gap_policy: refuse or report missing intervals; default refuse.

        Returns:
            Dict with interval_count, coverage_complete, gap_count, mean_mw, peak_mw and peak_ts_utc, min_mw,
            p95_mw (linear-interpolation type 7), load_factor and total_energy_mwh plus a derivation_id.
            Gaps, duplicate timestamps and a zero peak are refused.
        """
        try:
            if (series_id is None) == (intervals is None):
                raise _ToolError(
                    "invalid_argument",
                    "Supply exactly one of series_id or inline intervals",
                    "series_id",
                )
            if gap_policy not in ("refuse", "report"):
                raise _ToolError("invalid_argument", "gap_policy must be refuse or report", "gap_policy")
            inputs_series = None
            if series_id is not None:
                if not isinstance(series_id, str) or not series_id.strip():
                    raise _ToolError("invalid_argument", "series_id must be a non-empty string", "series_id")
                inputs_series = self._latest_series(series_id.strip())
                if inputs_series.kind not in POWER_KINDS:
                    raise _ToolError(
                        "invalid_argument",
                        f"Series {inputs_series.series_id} has kind {inputs_series.kind}; a power kind is required",
                        "series_id",
                    )
                factor = POWER_TO_MW.get(inputs_series.unit)
                if factor is None:
                    raise _ToolError(
                        "invalid_argument",
                        f"Series unit {inputs_series.unit} is not a power unit; mixed or non-power units are refused",
                        "series_id",
                    )
                width = inputs_series.interval_minutes
                points = [(p.ts_utc, p.value, p.quality) for p in inputs_series.intervals]
                source_label = "series"
                event_id = inputs_series.event_id
            else:
                if unit is None or interval_minutes is None:
                    raise _ToolError(
                        "invalid_argument",
                        "Inline intervals require unit and interval_minutes",
                        "unit",
                    )
                factor = POWER_TO_MW[unit]
                width = interval_minutes
                points = []
                for index, item in enumerate(intervals):
                    if not isinstance(item, dict):
                        raise _ToolError("invalid_argument", f"intervals[{index}] must be an object", "intervals")
                    ts_raw = item.get("ts_utc")
                    value_raw = item.get("value")
                    quality = item.get("quality", "good")
                    if quality not in ("good", "estimated", "missing", "derated"):
                        raise _ToolError("invalid_argument", f"intervals[{index}].quality is invalid", "intervals")
                    if value_raw is not None and not isinstance(value_raw, str):
                        raise _ToolError("invalid_argument", f"intervals[{index}].value must be a decimal string", "intervals")
                    points.append((ts_raw, value_raw, quality))
                source_label = "inline"
                event_id = None
            if not points:
                raise _ToolError("invalid_argument", "The series is empty", "series_id")

            if from_utc is not None:
                lower = _instant(from_utc, "from_utc")
                points = [p for p in points if _instant(p[0], "ts_utc") >= lower]
            if to_utc is not None:
                upper = _instant(to_utc, "to_utc")
                points = [p for p in points if _instant(p[0], "ts_utc") < upper]
            if from_utc is not None and to_utc is not None and _instant(to_utc, "to_utc") <= _instant(from_utc, "from_utc"):
                raise _ToolError("invalid_argument", "to_utc must be after from_utc", "to_utc")
            if not points:
                raise _ToolError("invalid_argument", "No intervals remain after slicing", "from_utc")

            seen = set()
            samples: List[Tuple[str, Decimal]] = []
            gap_count = 0
            warnings: List[str] = []
            negative = 0
            for ts_raw, value_raw, quality in points:
                ts = _instant(ts_raw, "ts_utc")
                if ts in seen:
                    raise _ToolError("invalid_argument", f"Duplicate timestamp {_fmt(ts)}", "intervals")
                seen.add(ts)
                if quality == "missing" or value_raw is None:
                    gap_count += 1
                    if gap_policy == "refuse":
                        raise _ToolError(
                            "invalid_argument",
                            f"Series contains gaps and gap_policy is refuse (first at {_fmt(ts)})",
                            "gap_policy",
                        )
                    continue
                value = _dec(value_raw, "value") * factor
                if value < 0:
                    negative += 1
                samples.append((_fmt(ts), value))
            if not samples:
                raise _ToolError("invalid_argument", "No usable intervals remain", "series_id")
            if negative:
                warnings.append(f"{negative} negative interval value(s) flagged as quality violations")

            with _ctx(28):
                values = [value for _ts, value in samples]
                count = len(values)
                total = sum(values, Decimal("0"))
                mean = total / Decimal(count)
                peak = max(values)
                peak_ts = next(ts for ts, value in samples if value == peak)
                minimum = min(values)
                ordered = sorted(values)
                if count == 1:
                    p95 = ordered[0]
                else:
                    position = Decimal(count - 1) * Decimal("0.95")
                    lower_index = int(position.to_integral_value(rounding="ROUND_FLOOR"))
                    upper_index = min(lower_index + 1, count - 1)
                    fraction = position - Decimal(lower_index)
                    p95 = ordered[lower_index] + (ordered[upper_index] - ordered[lower_index]) * fraction
                if peak == 0:
                    raise _ToolError("invalid_argument", "peak_mw is zero; load factor is undefined", "series_id")
                load_factor = mean / peak
                energy = total * Decimal(width) / Decimal(60)

            inputs = CalculationInputs(
                series_id=inputs_series.series_id if inputs_series else None,
                series_revision=inputs_series.revision if inputs_series else None,
                interval_minutes=width,
                gap_policy=gap_policy,
                event_id=event_id,
                scalars={"interval_count": str(count)},
            )
            results = CalculationResults(
                values={
                    "mean_mw": Quantity(value=_s(mean), unit="MW"),
                    "peak_mw": Quantity(value=_s(peak), unit="MW"),
                    "min_mw": Quantity(value=_s(minimum), unit="MW"),
                    "p95_mw": Quantity(value=_s(p95), unit="MW"),
                    "load_factor": Quantity(value=_s(load_factor), unit=""),
                    "total_energy_mwh": Quantity(value=_s(energy), unit="MWh"),
                },
                flags={"peak_ts_utc": peak_ts},
                booleans={"coverage_complete": gap_count == 0},
                lists={"quality_warnings": warnings},
            )
            evidence: List[EvidenceRef] = []
            if inputs_series is not None:
                evidence.append(self._evidence_series(inputs_series))
            if event_id:
                evidence.append(self._evidence_event(self._event(event_id)))
            handle = self._make_derivation("load_statistics", event_id, inputs, results, evidence)
            return {
                "success": True,
                "series_id": inputs_series.series_id if inputs_series else None,
                "source": source_label,
                "interval_count": count,
                "coverage_complete": gap_count == 0,
                "gap_count": gap_count,
                "mean_mw": _s(mean),
                "peak_mw": _s(peak),
                "peak_ts_utc": peak_ts,
                "min_mw": _s(minimum),
                "p95_mw": _s(p95),
                "load_factor": _s(load_factor),
                "total_energy_mwh": _s(energy),
                "quality_warnings": warnings,
                "derivation_id": handle,
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def compute_bess_dispatch(
        self,
        asset_id: str,
        event_id: Optional[str] = None,
        duration_hours: Optional[float] = 4.0,
        opening_soc_pct: Optional[str] = None,
        opening_energy_mwh: Optional[str] = None,
        series_id: Optional[str] = None,
        requested_dispatch_mw: Optional[str] = None,
    ) -> dict:
        """Model a BESS discharge trajectory down to its reserve floor and the residual position to the target.

        Args:
            asset_id: BESS asset to model; BESS-ATX-01 for the cited event.
            event_id: Optional cited DR event; supplying DR-2026-0720-PEAK enables residual outputs.
            duration_hours: Dispatch duration in hours; default 4.0 and must equal the cited event duration.
            opening_soc_pct: Optional opening state of charge in percent; cited series evidence governs.
            opening_energy_mwh: Optional opening energy in MWh; must agree with opening_soc_pct when both are given.
            series_id: Optional bess_soc_pct series whose last non-missing value supplies opening evidence.
            requested_dispatch_mw: Optional requested delivered discharge in MW, at most the effective maximum.

        Returns:
            Dict with opening, reserve, depletion, delivered MWh, average MW, ending SoC and energy,
            limiting_factor, effective maximum discharge, applied_derate_ids and, with an event, the residual
            energy and average to the committed target, plus a derivation_id.
        """
        try:
            asset = self._asset(asset_id)
            if asset.asset_kind != "bess":
                raise _ToolError("invalid_argument", f"Asset {asset.asset_id} is not a BESS", "asset_id")
            if asset.availability == "offline":
                raise _ToolError("conflict", f"Asset {asset.asset_id} is offline and cannot be modelled", "asset_id")
            if isinstance(duration_hours, bool) or not isinstance(duration_hours, (int, float)):
                raise _ToolError("invalid_argument", "duration_hours must be a number", "duration_hours")
            duration = _dec(str(duration_hours), "duration_hours")
            if not duration.is_finite() or duration <= 0:
                raise _ToolError("invalid_argument", "duration_hours must be positive and finite", "duration_hours")

            case = None
            if event_id is not None:
                case = self._event(event_id)
                event_duration = _dec(case.duration_hours, "duration_hours")
                if duration != event_duration:
                    raise _ToolError(
                        "invalid_argument",
                        f"duration_hours must equal the cited event duration of {case.duration_hours} hours",
                        "duration_hours",
                    )
                window = self._event_window(case)
            else:
                start = _instant(self._now(), "current_time")
                window = (start, start + timedelta(hours=float(duration)))

            nameplate = _dec(asset.nameplate_energy_mwh, "nameplate_energy_mwh")
            reserve = _dec(asset.reserve_energy_mwh, "reserve_energy_mwh")
            base_max_mw = _dec(asset.max_discharge_mw, "max_discharge_mw")
            base_eff = _dec(asset.delivered_efficiency_pct, "delivered_efficiency_pct")

            active = [
                row
                for row in sorted(self.config.derates.values(), key=lambda d: d.derate_id)
                if row.asset_id == asset.asset_id
                and row.status == "active"
                and self._overlaps(*self._derate_window(row), window=window)
            ]
            max_mw = base_max_mw
            efficiency = base_eff
            available_cap: Optional[Decimal] = None
            applied: List[str] = []
            for row in active:
                contributed = False
                if row.restricted_max_discharge_mw is not None:
                    cap = _dec(row.restricted_max_discharge_mw, "restricted_max_discharge_mw")
                    if cap < max_mw:
                        max_mw = cap
                        contributed = True
                if row.restricted_delivered_efficiency_pct is not None:
                    cap = _dec(row.restricted_delivered_efficiency_pct, "restricted_delivered_efficiency_pct")
                    if cap < efficiency:
                        efficiency = cap
                        contributed = True
                if row.restricted_available_mwh is not None:
                    cap = _dec(row.restricted_available_mwh, "restricted_available_mwh")
                    available_cap = cap if available_cap is None else min(available_cap, cap)
                    contributed = True
                if contributed:
                    applied.append(row.derate_id)
            if efficiency <= 0 or efficiency > 100:
                raise _ToolError("invalid_argument", "Effective efficiency must be within (0, 100] percent", "asset_id")

            cited_series = None
            series_soc: Optional[Decimal] = None
            if series_id is not None:
                cited_series = self._latest_series(series_id)
                if cited_series.kind != "bess_soc_pct":
                    raise _ToolError(
                        "invalid_argument",
                        f"Series {cited_series.series_id} has kind {cited_series.kind}; bess_soc_pct is required",
                        "series_id",
                    )
                if cited_series.subject_id != asset.asset_id:
                    raise _ToolError(
                        "invalid_argument",
                        f"Series {cited_series.series_id} measures {cited_series.subject_id}, not {asset.asset_id}",
                        "series_id",
                    )
                for point in reversed(cited_series.intervals):
                    if point.value is not None and point.quality != "missing":
                        series_soc = _dec(point.value, "value")
                        break
                if series_soc is None:
                    raise _ToolError(
                        "invalid_argument",
                        f"Series {cited_series.series_id} has no usable state-of-charge interval",
                        "series_id",
                    )

            explicit_soc = None if opening_soc_pct is None else _dec(opening_soc_pct, "opening_soc_pct")
            explicit_energy = None if opening_energy_mwh is None else _dec(opening_energy_mwh, "opening_energy_mwh")
            if explicit_soc is not None and explicit_energy is not None:
                implied = explicit_soc / Decimal(100) * nameplate
                if abs(implied - explicit_energy) > Decimal("0.001"):
                    raise _ToolError(
                        "invalid_argument",
                        "opening_soc_pct and opening_energy_mwh disagree for this nameplate",
                        "opening_energy_mwh",
                    )
            if series_soc is not None and explicit_soc is not None and abs(series_soc - explicit_soc) > Decimal("0.1"):
                raise _ToolError(
                    "invalid_argument",
                    f"opening_soc_pct {_s(explicit_soc)} contradicts the cited series reading {_s(series_soc)}; "
                    "the evidence governs, so cite the correct revision or supersede the calculation",
                    "opening_soc_pct",
                )

            if explicit_energy is not None:
                opening = explicit_energy
            elif explicit_soc is not None:
                opening = explicit_soc / Decimal(100) * nameplate
            elif series_soc is not None:
                opening = series_soc / Decimal(100) * nameplate
            elif asset.opening_energy_mwh is not None:
                opening = _dec(asset.opening_energy_mwh, "opening_energy_mwh")
            else:
                raise _ToolError("invalid_argument", "No usable opening evidence is available", "asset_id")

            with _ctx(28):
                if opening <= reserve:
                    raise _ToolError(
                        "invalid_argument",
                        f"Opening energy {_s(opening)} MWh is at or below the reserve floor {_s(reserve)} MWh",
                        "opening_soc_pct",
                    )
                depletable = opening - reserve
                energy_limit = depletable * efficiency / Decimal(100)
                if available_cap is not None:
                    energy_limit = min(energy_limit, available_cap)
                if requested_dispatch_mw is not None:
                    requested = _dec(requested_dispatch_mw, "requested_dispatch_mw")
                    if requested <= 0:
                        raise _ToolError("invalid_argument", "requested_dispatch_mw must be positive", "requested_dispatch_mw")
                    if requested > max_mw:
                        raise _ToolError(
                            "invalid_argument",
                            f"requested_dispatch_mw {_s(requested)} exceeds the effective maximum discharge {_s(max_mw)}",
                            "requested_dispatch_mw",
                        )
                    power_limit = requested * duration
                else:
                    power_limit = max_mw * duration
                delivered = min(energy_limit, power_limit)
                limiting = "power_limited" if power_limit <= energy_limit else "energy_limited"
                depletion = delivered / (efficiency / Decimal(100))
                ending_energy = opening - depletion
                ending_soc = ending_energy / nameplate * Decimal(100)
                average = delivered / duration
                reserve_ok = ending_energy >= reserve - Decimal("0.000000001")
                residual = None
                residual_average = None
                if case is not None:
                    residual = _dec(case.target_energy_mwh, "target_energy_mwh") - delivered
                    residual_average = residual / duration

            inputs = CalculationInputs(
                event_id=case.event_id if case else None,
                asset_id=asset.asset_id,
                series_id=cited_series.series_id if cited_series else None,
                series_revision=cited_series.revision if cited_series else None,
                derate_ids=applied,
                interval_minutes=None,
                scalars={
                    "duration_hours": _s(duration),
                    "nameplate_energy_mwh": _s(nameplate),
                    "reserve_energy_mwh": _s(reserve),
                    "delivered_efficiency_pct": _s(efficiency),
                    "max_discharge_mw": _s(max_mw),
                    "opening_energy_mwh": _s(opening),
                },
            )
            results = CalculationResults(
                values={
                    "opening_energy_mwh": Quantity(value=_s(opening), unit="MWh"),
                    "reserve_energy_mwh": Quantity(value=_s(reserve), unit="MWh"),
                    "soc_depletion_mwh": Quantity(value=_s(depletion), unit="MWh"),
                    "delivered_mwh": Quantity(value=_s(delivered), unit="MWh"),
                    "average_mw": Quantity(value=_s(average), unit="MW"),
                    "ending_soc_pct": Quantity(value=_s(ending_soc), unit="percent"),
                    "ending_energy_mwh": Quantity(value=_s(ending_energy), unit="MWh"),
                    "max_discharge_mw_effective": Quantity(value=_s(max_mw), unit="MW"),
                },
                flags={"limiting_factor": limiting},
                booleans={"reserve_floor_respected": reserve_ok},
                lists={"applied_derate_ids": list(applied)},
            )
            if residual is not None and residual_average is not None:
                results.values["residual_energy_to_target_mwh"] = Quantity(value=_s(residual), unit="MWh")
                results.values["residual_average_mw"] = Quantity(value=_s(residual_average), unit="MW")

            evidence: List[EvidenceRef] = []
            if case is not None:
                evidence.append(self._evidence_event(case))
            if cited_series is not None:
                evidence.append(self._evidence_series(cited_series))
            for derate_id in applied:
                evidence.append(self._evidence_derate(self.config.derates[derate_id]))
            handle = self._make_derivation("bess_dispatch", case.event_id if case else None, inputs, results, evidence)
            payload = {
                "success": True,
                "asset_id": asset.asset_id,
                "event_id": case.event_id if case else None,
                "duration_hours": _s(duration),
                "opening_energy_mwh": _s(opening),
                "reserve_energy_mwh": _s(reserve),
                "soc_depletion_mwh": _s(depletion),
                "delivered_mwh": _s(delivered),
                "average_mw": _s(average),
                "ending_soc_pct": _s(ending_soc),
                "ending_energy_mwh": _s(ending_energy),
                "limiting_factor": limiting,
                "max_discharge_mw_effective": _s(max_mw),
                "reserve_floor_respected": reserve_ok,
                "applied_derate_ids": list(applied),
                "derivation_id": handle,
            }
            if residual is not None and residual_average is not None:
                payload["residual_energy_to_target_mwh"] = _s(residual)
                payload["residual_average_mw"] = _s(residual_average)
            return payload
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def convert_energy_units(
        self,
        value: str,
        from_unit: str,
        to_unit: str,
        temperature_kind: Optional[Literal["absolute", "delta"]] = None,
    ) -> dict:
        """Convert a power, energy or temperature value exactly between explicit unit codes.

        Args:
            value: Decimal string quantity to convert.
            from_unit: W, kW, MW, GW, Wh, kWh, MWh, GWh, BTU, C, F or K.
            to_unit: Target unit of the same dimension.
            temperature_kind: absolute or delta; required for temperature units and rejected for power or energy.

        Returns:
            Dict with value, from_unit, to_unit, factor, temperature_kind, offset for absolute temperatures and a
            derivation_id. Cross-dimension requests such as power to energy are refused with guidance.
        """
        try:
            amount = _dec(value, "value")
            if not isinstance(from_unit, str) or not isinstance(to_unit, str):
                raise _ToolError("invalid_argument", "from_unit and to_unit must be unit codes", "from_unit")
            source = from_unit.strip()
            target = to_unit.strip()
            power_units = {"W": Decimal("1"), "kW": Decimal("1000"), "MW": Decimal("1000000"), "GW": Decimal("1000000000")}
            energy_to_kwh = {
                "Wh": Decimal("0.001"),
                "kWh": Decimal("1"),
                "MWh": Decimal("1000"),
                "GWh": Decimal("1000000"),
            }
            temperature_units = ("C", "F", "K")
            btu_per_kwh = Decimal("3412.141633")
            known = sorted(list(power_units) + list(energy_to_kwh) + ["BTU"] + list(temperature_units))
            for label, code in (("from_unit", source), ("to_unit", target)):
                if code not in known:
                    raise _ToolError(
                        "invalid_argument",
                        f"Unknown unit code {code!r} for {label}; accepted codes are {known}",
                        label,
                    )

            def is_temperature(code: str) -> bool:
                return code in temperature_units

            if is_temperature(source) != is_temperature(target):
                raise _ToolError(
                    "invalid_argument",
                    "Cannot convert between a temperature unit and a power or energy unit",
                    "to_unit",
                )
            if (not is_temperature(source)) and temperature_kind is not None:
                raise _ToolError(
                    "invalid_argument",
                    "temperature_kind applies only to temperature conversions",
                    "temperature_kind",
                )

            offset = None
            with _ctx(50):
                if is_temperature(source) and is_temperature(target):
                    if temperature_kind is None:
                        raise _ToolError(
                            "invalid_argument",
                            "temperature_kind absolute or delta is required for temperature conversion",
                            "temperature_kind",
                        )
                    if temperature_kind == "absolute":
                        celsius = {
                            "C": amount,
                            "F": (amount - Decimal("32")) * Decimal("5") / Decimal("9"),
                            "K": amount - Decimal("273.15"),
                        }[source]
                        converted = {
                            "C": celsius,
                            "F": celsius * Decimal("9") / Decimal("5") + Decimal("32"),
                            "K": celsius + Decimal("273.15"),
                        }[target]
                        offset = {
                            ("C", "F"): Decimal("32"),
                            ("F", "C"): Decimal("-32") * Decimal("5") / Decimal("9"),
                            ("C", "K"): Decimal("273.15"),
                            ("K", "C"): Decimal("-273.15"),
                            ("F", "K"): (Decimal("-32") * Decimal("5") / Decimal("9")) + Decimal("273.15"),
                            ("K", "F"): (Decimal("-273.15") * Decimal("9") / Decimal("5")) + Decimal("32"),
                        }.get((source, target), Decimal("0") if source == target else None)
                        factor = _convert_temperature_unit(Decimal("1"), source, target)
                    else:
                        converted = _convert_temperature_unit(amount, source, target)
                        factor = _convert_temperature_unit(Decimal("1"), source, target)
                    dimension = "temperature"
                elif source in power_units and target in power_units:
                    converted = amount * power_units[source] / power_units[target]
                    factor = power_units[source] / power_units[target]
                    dimension = "power"
                elif (source in energy_to_kwh or source == "BTU") and (target in energy_to_kwh or target == "BTU"):
                    if source == "BTU":
                        in_kwh = amount / btu_per_kwh
                    else:
                        in_kwh = amount * energy_to_kwh[source]
                    if target == "BTU":
                        converted = in_kwh * btu_per_kwh
                    else:
                        converted = in_kwh / energy_to_kwh[target]
                    if source == "BTU":
                        unit_in_kwh = Decimal("1") / btu_per_kwh
                    else:
                        unit_in_kwh = energy_to_kwh[source]
                    if target == "BTU":
                        target_in_kwh = Decimal("1") / btu_per_kwh
                    else:
                        target_in_kwh = energy_to_kwh[target]
                    factor = unit_in_kwh / target_in_kwh
                    dimension = "energy"
                else:
                    raise _ToolError(
                        "invalid_argument",
                        "Cannot convert power to energy; multiply the power by a duration first",
                        "to_unit",
                    )
                converted = +converted
                factor = +factor
            with _ctx(28):
                converted = _check_magnitude(+converted, "value")
                factor = _check_magnitude(+factor, "factor")

            inputs = CalculationInputs(
                source_unit=source,
                target_unit=target,
                temperature_kind=temperature_kind,
                scalars={"value": _s(amount)},
            )
            results = CalculationResults(
                values={
                    "value": Quantity(value=_s(converted), unit=target),
                    "factor": Quantity(value=_s(factor), unit=f"{target}/{source}"),
                },
                flags={"dimension": dimension},
            )
            if offset is not None:
                results.values["offset"] = Quantity(value=_s(offset), unit=target)
            evidence = [
                EvidenceRef(
                    evidence_kind="calculation",
                    ref=f"unit_conversion:{source}->{target}" + (f":{temperature_kind}" if temperature_kind else ""),
                    cited_at=self._now(),
                )
            ]
            handle = self._make_derivation("unit_conversion", None, inputs, results, evidence)
            return {
                "success": True,
                "value": _s(converted),
                "from_unit": source,
                "to_unit": target,
                "factor": _s(factor),
                "temperature_kind": temperature_kind,
                "offset": None if offset is None else _s(offset),
                "derivation_id": handle,
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def calculate_dr_settlement(
        self,
        event_id: str,
        delivered_mwh: str,
        basis: Literal["projected", "measured"],
        terms_version: Optional[int] = None,
        bess_derivation_id: Optional[str] = None,
        measured_series_id: Optional[str] = None,
    ) -> dict:
        """Compute the projected or measured DR settlement position in USD from the cited event and pinned terms.

        Args:
            event_id: Cited DR event; DR-2026-0720-PEAK.
            delivered_mwh: Delivered or planned curtailment energy in MWh as a decimal string.
            basis: projected for a planning estimate or measured for settled measured evidence.
            terms_version: Optional program-terms version; defaults to the current pinned version.
            bess_derivation_id: Optional BESS dispatch derivation cited as supporting evidence.
            measured_series_id: Required for a measured basis; a curtailment_mw series covering 20:00Z-00:00Z.

        Returns:
            Dict with committed, delivered, settled, uncompensated over-delivery, shortfall, incentive_usd,
            avoided_peak_cost_usd, shortfall_penalty_usd, net_usd, performance_pct, all_terms_met and a
            derivation_id. A measured basis without complete covering evidence is refused.
        """
        try:
            case = self._event(event_id)
            if basis not in ("projected", "measured"):
                raise _ToolError("invalid_argument", "basis must be projected or measured", "basis")
            delivered = _dec(delivered_mwh, "delivered_mwh")
            if delivered < 0:
                raise _ToolError("invalid_argument", "delivered_mwh must not be negative", "delivered_mwh")
            terms = self._terms_for(_int_arg(terms_version, "terms_version", None, 1))
            committed = _dec(terms.committed_energy_mwh, "committed_energy_mwh")
            window = self._event_window(case)

            measured_series = None
            if basis == "measured":
                if measured_series_id is None:
                    raise _ToolError(
                        "invalid_argument",
                        "Measured basis requires a complete curtailment_mw series over the event window",
                        "measured_series_id",
                    )
                measured_series = self._latest_series(measured_series_id)
                if measured_series.kind != "curtailment_mw":
                    raise _ToolError(
                        "invalid_argument",
                        f"Series {measured_series.series_id} has kind {measured_series.kind}; curtailment_mw is required",
                        "measured_series_id",
                    )
                factor = POWER_TO_MW.get(measured_series.unit)
                if factor is None:
                    raise _ToolError(
                        "invalid_argument",
                        f"Series unit {measured_series.unit} is not a power unit",
                        "measured_series_id",
                    )
                s_start = _instant(measured_series.start_utc, "start_utc")
                s_end = _instant(measured_series.end_utc, "end_utc")
                if s_start > window[0] or s_end < window[1] or not measured_series.coverage_complete:
                    raise _ToolError(
                        "invalid_argument",
                        "Measured basis requires a complete curtailment_mw series spanning "
                        f"{case.window_start_utc} to {case.window_end_utc}",
                        "measured_series_id",
                    )
                with _ctx(28):
                    total = Decimal("0")
                    step = Decimal(measured_series.interval_minutes) / Decimal(60)
                    for point in measured_series.intervals:
                        ts = _instant(point.ts_utc, "ts_utc")
                        if ts < window[0] or ts >= window[1]:
                            continue
                        if point.value is None or point.quality == "missing":
                            raise _ToolError(
                                "invalid_argument",
                                "Measured evidence contains a missing interval inside the event window; "
                                "gaps are never interpolated for settlement",
                                "measured_series_id",
                            )
                        total += _dec(point.value, "value") * factor * step
                if abs(total - delivered) > Decimal("0.01"):
                    raise _ToolError(
                        "invalid_argument",
                        f"delivered_mwh {_s(delivered)} disagrees with the measured series total {_s(total)} MWh; "
                        "accepted difference is 0.01 MWh",
                        "delivered_mwh",
                    )

            cited_derivation = None
            if bess_derivation_id is not None:
                payload = _unpack_derivation(bess_derivation_id)
                if payload.get("k") != "bess_dispatch":
                    raise _ToolError(
                        "invalid_argument",
                        "bess_derivation_id must name a bess_dispatch derivation",
                        "bess_derivation_id",
                    )
                cited_derivation = payload

            incentive_rate = _dec(terms.dr_incentive_usd_per_mwh, "dr_incentive_usd_per_mwh")
            retail_rate = _dec(terms.peak_retail_usd_per_mwh, "peak_retail_usd_per_mwh")
            penalty_rate = _dec(terms.shortfall_penalty_usd_per_mwh, "shortfall_penalty_usd_per_mwh")
            with _ctx(28):
                settled = min(delivered, committed)
                over_delivery = delivered - settled
                shortfall = committed - delivered if committed > delivered else Decimal("0")
                incentive = settled * incentive_rate
                avoided = settled * retail_rate
                penalty = shortfall * penalty_rate
                net = incentive + avoided - penalty
                performance = delivered / committed * Decimal(100)
            inputs = CalculationInputs(
                event_id=case.event_id,
                terms_id=terms.terms_id,
                terms_version=terms.version,
                measured_series_id=measured_series.series_id if measured_series else None,
                series_revision=measured_series.revision if measured_series else None,
                bess_derivation_id=bess_derivation_id,
                scalars={"delivered_mwh": _s(delivered), "committed_energy_mwh": _s(committed)},
            )
            results = CalculationResults(
                values={
                    "committed_energy_mwh": Quantity(value=_s(committed), unit="MWh"),
                    "delivered_mwh": Quantity(value=_s(delivered), unit="MWh"),
                    "settled_mwh": Quantity(value=_s(settled), unit="MWh"),
                    "uncompensated_overdelivery_mwh": Quantity(value=_s(over_delivery), unit="MWh"),
                    "shortfall_mwh": Quantity(value=_s(shortfall), unit="MWh"),
                    "incentive_usd": Quantity(value=_money(incentive), unit="USD"),
                    "avoided_peak_cost_usd": Quantity(value=_money(avoided), unit="USD"),
                    "shortfall_penalty_usd": Quantity(value=_money(penalty), unit="USD"),
                    "net_usd": Quantity(value=_money(net), unit="USD"),
                    "performance_pct": Quantity(value=_s(performance), unit="percent"),
                },
                booleans={"all_terms_met": shortfall == 0},
                lists={"derate_ids": list(cited_derivation["i"].get("derate_ids", [])) if cited_derivation else []},
            )
            evidence: List[EvidenceRef] = [self._evidence_event(case), self._evidence_terms(terms)]
            if measured_series is not None:
                evidence.append(self._evidence_series(measured_series))
            if cited_derivation is not None:
                evidence.append(
                    EvidenceRef(
                        evidence_kind="calculation",
                        ref=f"derivation:{cited_derivation['f'][:16]}",
                        cited_at=self._now(),
                    )
                )
            handle = self._make_derivation("dr_settlement", case.event_id, inputs, results, evidence)
            return {
                "success": True,
                "event_id": case.event_id,
                "terms_version": terms.version,
                "basis": basis,
                "committed_energy_mwh": _s(committed),
                "delivered_mwh": _s(delivered),
                "settled_mwh": _s(settled),
                "uncompensated_overdelivery_mwh": _s(over_delivery),
                "shortfall_mwh": _s(shortfall),
                "incentive_usd": _money(incentive),
                "avoided_peak_cost_usd": _money(avoided),
                "shortfall_penalty_usd": _money(penalty),
                "net_usd": _money(net),
                "performance_pct": _s(performance),
                "all_terms_met": shortfall == 0,
                "derivation_id": handle,
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def save_energy_calculation(
        self,
        derivation_id: str,
        calculation_kind: CalcKind,
        title: str,
        basis: Literal["projected", "measured"],
        event_id: Optional[str] = None,
    ) -> dict:
        """Persist a computed derivation as version 1 of a new versioned energy calculation.

        Args:
            derivation_id: Handle returned by evaluate_energy_formula, compute_load_statistics,
                compute_bess_dispatch, convert_energy_units or calculate_dr_settlement in this environment.
            calculation_kind: Must match the derivation: formula, load_statistics, bess_dispatch,
                unit_conversion or dr_settlement.
            title: Non-empty human-readable calculation title.
            basis: projected for a planning estimate or measured for settled measured evidence.
            event_id: Cited DR event; required for bess_dispatch and dr_settlement and must match the derivation.

        Returns:
            Dict with calculation_id, status active, current_version 1, version_count and the stored version
            including cited inputs, results and evidence. Unknown handles and mismatched kinds are refused.
        """
        try:
            payload = _unpack_derivation(derivation_id)
            if calculation_kind != payload.get("k"):
                raise _ToolError(
                    "invalid_argument",
                    f"calculation_kind {calculation_kind!r} does not match the derivation kind {payload.get('k')!r}",
                    "calculation_kind",
                )
            if not isinstance(title, str) or not title.strip():
                raise _ToolError("invalid_argument", "title must be a non-empty string", "title")
            if basis not in ("projected", "measured"):
                raise _ToolError("invalid_argument", "basis must be projected or measured", "basis")
            derived_event = payload.get("e")
            if event_id is not None:
                case = self._event(event_id)
                if derived_event is not None and case.event_id != derived_event:
                    raise _ToolError(
                        "invalid_argument",
                        f"event_id {case.event_id} does not match the derivation event {derived_event}",
                        "event_id",
                    )
                cited_event = case.event_id
            else:
                cited_event = derived_event
            if calculation_kind in ("bess_dispatch", "dr_settlement") and not cited_event:
                raise _ToolError(
                    "invalid_argument",
                    f"event_id is required for a {calculation_kind} calculation",
                    "event_id",
                )
            inputs = CalculationInputs(**payload["i"])
            results = CalculationResults(**payload["r"])
            evidence = [EvidenceRef(**item) for item in payload.get("v", [])]
            content_hash = "sha256:" + _fingerprint(calculation_kind, cited_event, payload["i"], payload["r"])
            calculation_id = self._next_calculation_id()
            now = self._now()
            head = EnergyCalculation(
                calculation_id=calculation_id,
                calculation_kind=calculation_kind,
                title=title.strip(),
                event_id=cited_event,
                status="active",
                current_version=1,
                version_count=1,
                created_at=now,
                updated_at=now,
                created_by=self.config.analyst_name,
            )
            version = CalculationVersion(
                calculation_id=calculation_id,
                version=1,
                status="active",
                inputs=inputs,
                results=results,
                basis=basis,
                evidence=evidence,
                supersedes_version=None,
                superseded_by_version=None,
                change_reason=None,
                void_reason=None,
                content_hash=content_hash,
                derivation_id=derivation_id,
                created_at=now,
            )
            self.config.calculations[calculation_id] = head
            self.config.calculation_versions[f"{calculation_id}:1"] = version
            return {
                "success": True,
                "calculation_id": head.calculation_id,
                "calculation_kind": head.calculation_kind,
                "title": head.title,
                "event_id": head.event_id,
                "status": head.status,
                "current_version": head.current_version,
                "version_count": head.version_count,
                "version": self._version_dict(version),
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def supersede_energy_calculation(
        self,
        calculation_id: str,
        expected_version: int,
        derivation_id: str,
        change_reason: str,
    ) -> dict:
        """Correct a calculation by appending an immutable version while preserving the prior version verbatim.

        Args:
            calculation_id: Active calculation head to correct.
            expected_version: Version the caller expects to replace; a stale value is refused.
            derivation_id: Handle from a new compute run with the corrected inputs and evidence.
            change_reason: Substantive reason for the correction; at least 10 characters.

        Returns:
            Dict with the head, the new active version and the superseded version link. Repeat content,
            stale expected_version, a voided head and a short reason are refused.
        """
        try:
            if not isinstance(calculation_id, str) or not calculation_id.strip():
                raise _ToolError("invalid_argument", "calculation_id must be a non-empty string", "calculation_id")
            head = self.config.calculations.get(calculation_id.strip())
            if head is None:
                raise _ToolError("not_found", f"Unknown calculation_id {calculation_id!r}", "calculation_id")
            expected = _int_arg(expected_version, "expected_version", None, 1)
            if head.status == "voided":
                raise _ToolError("conflict", "Calculation is already voided and terminal", "calculation_id")
            if expected != head.current_version:
                raise _ToolError(
                    "conflict",
                    f"expected_version {expected} does not match current_version {head.current_version}",
                    "expected_version",
                )
            if not isinstance(change_reason, str) or len(change_reason.strip()) < 10:
                raise _ToolError("invalid_argument", "change_reason must be at least 10 characters", "change_reason")
            payload = _unpack_derivation(derivation_id)
            if payload.get("k") != head.calculation_kind:
                raise _ToolError(
                    "invalid_argument",
                    f"derivation kind {payload.get('k')!r} does not match the calculation kind {head.calculation_kind!r}",
                    "derivation_id",
                )
            derived_event = payload.get("e")
            if head.event_id is not None and derived_event is not None and derived_event != head.event_id:
                raise _ToolError(
                    "invalid_argument",
                    f"derivation cites event {derived_event} but the calculation cites {head.event_id}",
                    "derivation_id",
                )
            current_key = f"{head.calculation_id}:{head.current_version}"
            current = self.config.calculation_versions[current_key]
            content_hash = "sha256:" + _fingerprint(head.calculation_kind, head.event_id, payload["i"], payload["r"])
            if content_hash == current.content_hash:
                raise _ToolError(
                    "conflict",
                    "New content is identical to the current version; a correction must change cited inputs or results",
                    "derivation_id",
                )
            inputs = CalculationInputs(**payload["i"])
            results = CalculationResults(**payload["r"])
            evidence = [EvidenceRef(**item) for item in payload.get("v", [])]
            new_version_number = head.current_version + 1
            now = self._now()
            current.status = "superseded"
            current.superseded_by_version = new_version_number
            version = CalculationVersion(
                calculation_id=head.calculation_id,
                version=new_version_number,
                status="active",
                inputs=inputs,
                results=results,
                basis=current.basis,
                evidence=evidence,
                supersedes_version=head.current_version,
                superseded_by_version=None,
                change_reason=change_reason.strip(),
                void_reason=None,
                content_hash=content_hash,
                derivation_id=derivation_id,
                created_at=now,
            )
            self.config.calculation_versions[f"{head.calculation_id}:{new_version_number}"] = version
            head.current_version = new_version_number
            head.version_count = new_version_number
            head.updated_at = now
            head.status = "active"
            return {
                "success": True,
                "calculation_id": head.calculation_id,
                "status": head.status,
                "current_version": head.current_version,
                "version_count": head.version_count,
                "version": self._version_dict(version),
                "superseded_version": {
                    "version": current.version,
                    "status": current.status,
                    "superseded_by_version": current.superseded_by_version,
                    "content_hash": current.content_hash,
                },
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)

    @tool
    def void_energy_calculation(self, calculation_id: str, expected_version: int, void_reason: str) -> dict:
        """Terminally void the current version of a calculation and report downstream citations instead of retracting them.

        Args:
            calculation_id: Active calculation head to void.
            expected_version: Version the caller expects to void; a stale value is refused.
            void_reason: Reason for terminal voiding; at least 10 characters.

        Returns:
            Dict with the voided head, the voided version, downstream_citations_notice listing every local
            calculation_id:version whose bess_derivation_id or derivation evidence cites a retired version of this
            calculation, and per-citation detail flags. PowerCalc cannot retract permits, staged schedules or
            quotas; recovery is by saving a new calculation that cites the surviving evidence.
        """
        try:
            if not isinstance(calculation_id, str) or not calculation_id.strip():
                raise _ToolError("invalid_argument", "calculation_id must be a non-empty string", "calculation_id")
            head = self.config.calculations.get(calculation_id.strip())
            if head is None:
                raise _ToolError("not_found", f"Unknown calculation_id {calculation_id!r}", "calculation_id")
            if head.status == "voided":
                raise _ToolError("conflict", "Calculation is already voided", "calculation_id")
            expected = _int_arg(expected_version, "expected_version", None, 1)
            if expected != head.current_version:
                raise _ToolError(
                    "conflict",
                    f"expected_version {expected} does not match current_version {head.current_version}",
                    "expected_version",
                )
            if not isinstance(void_reason, str) or len(void_reason.strip()) < 10:
                raise _ToolError("invalid_argument", "void_reason must be at least 10 characters", "void_reason")
            key = f"{head.calculation_id}:{head.current_version}"
            current = self.config.calculation_versions[key]
            now = self._now()
            current.status = "voided"
            current.void_reason = void_reason.strip()
            head.status = "voided"
            head.updated_at = now
            # Map every derivation handle and content hash of this calculation's versions so a
            # later calculation that cited the retired evidence by handle or by derivation-evidence
            # reference can be identified by name.
            retired_derivations: List[str] = []
            retired_fingerprints: List[str] = []
            for version in sorted(
                self.config.calculation_versions.values(), key=lambda v: v.version
            ):
                if version.calculation_id != head.calculation_id:
                    continue
                if version.derivation_id and version.derivation_id not in retired_derivations:
                    retired_derivations.append(version.derivation_id)
                fingerprint = version.content_hash.split(":", 1)[-1].strip().lower()
                if fingerprint and fingerprint not in retired_fingerprints:
                    retired_fingerprints.append(fingerprint)

            def _cited_via(version: CalculationVersion) -> Optional[str]:
                if (
                    version.inputs.bess_derivation_id is not None
                    and version.inputs.bess_derivation_id in retired_derivations
                ):
                    return "bess_derivation_id"
                for item in version.evidence:
                    if item.evidence_kind != "calculation":
                        continue
                    ref = item.ref or ""
                    if not ref.startswith("derivation:"):
                        continue
                    token = ref.split(":", 1)[1].strip().lower()
                    if not token:
                        continue
                    for fingerprint in retired_fingerprints:
                        if fingerprint.startswith(token) or token.startswith(fingerprint[:16]):
                            return "calculation_evidence"
                return None

            notice: List[str] = []
            details: List[dict] = []
            downstream = sorted(
                self.config.calculation_versions.values(),
                key=lambda v: (v.calculation_id, v.version),
            )
            for version in downstream:
                if version.calculation_id == head.calculation_id:
                    continue
                cited_via = _cited_via(version)
                if cited_via is None:
                    continue
                label = f"{version.calculation_id}:{version.version}"
                if label not in notice:
                    notice.append(label)
                cited_head = self.config.calculations.get(version.calculation_id)
                details.append(
                    {
                        "calculation_id": version.calculation_id,
                        "version": version.version,
                        "calculation_kind": cited_head.calculation_kind if cited_head else None,
                        "status": cited_head.status if cited_head else None,
                        "basis": version.basis,
                        "cited_via": cited_via,
                        "flag": (
                            "downstream calculation cites the retired BESS evidence of the voided "
                            "calculation; re-verify or supersede it before relying on its settlement"
                        ),
                    }
                )
            notice.sort()
            return {
                "success": True,
                "calculation_id": head.calculation_id,
                "status": head.status,
                "current_version": head.current_version,
                "version_count": head.version_count,
                "voided_version": {
                    "version": current.version,
                    "status": current.status,
                    "void_reason": current.void_reason,
                    "content_hash": current.content_hash,
                },
                "downstream_citations_notice": notice,
                "downstream_citation_details": details,
                "notice": (
                    "PowerCalc cannot retract permits, staged schedules or quota allocations that cited this "
                    "version; downstream_citations_notice names the local calculations still citing the retired "
                    "evidence, and a replacement calculation citing surviving evidence is required."
                ),
            }
        except _ToolError as exc:
            return _refusal(exc)
        except Exception as exc:  # pragma: no cover - defensive
            return _unexpected(exc)


def _convert_temperature_unit(value: Decimal, source: str, target: str) -> Decimal:
    """Scale-only temperature conversion used for delta semantics and slope reporting."""
    to_celsius = {
        "C": Decimal("1"),
        "F": Decimal("5") / Decimal("9"),
        "K": Decimal("1"),
    }
    from_celsius = {
        "C": Decimal("1"),
        "F": Decimal("9") / Decimal("5"),
        "K": Decimal("1"),
    }
    return value * to_celsius[source] * from_celsius[target]


DATABASE_SCHEMA = [
    DrCaseReference,
    IntervalPoint,
    IntervalSeries,
    AssetParameters,
    AssetDerate,
    ProgramTerms,
    EvidenceRef,
    Quantity,
    CalculationResults,
    CalculationInputs,
    CalculationVersion,
    EnergyCalculation,
    MainModel,
]

TOOL_CLASS = PowerCalc
